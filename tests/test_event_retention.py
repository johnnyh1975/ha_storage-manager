"""Tests for the retention per event type."""

from __future__ import annotations

import asyncio
import time
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.recorder import get_instance, session_scope
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from sqlalchemy import text

from custom_components.storage_manager import database, undo
from custom_components.storage_manager import safety as safety_mod
from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.store import ManagerData

from .conftest import setup_entry
from .helpers import _event_rows, _ws, full_disk

pytestmark = pytest.mark.usefixtures("prepared_hass")


async def test_rules_are_set_and_removed(hass: HomeAssistant, hass_ws_client) -> None:
    """A rule is set per event type over the WebSocket; state_changed and odd days are refused."""
    coordinator = (await setup_entry(hass)).runtime_data
    client = await hass_ws_client(hass)
    res = await _ws(
        client, {"type": f"{DOMAIN}/event_retention", "event_type": "call_service", "days": 3}
    )
    assert res["result"]["event_retention"] == {"call_service": 3}
    assert res["result"]["rows"] == 0
    assert res["result"]["safety"] is None
    assert coordinator.store.data.history[-1]["details"] == {
        "event_type": "call_service",
        "days": 3,
        "previous": None,
        "rows": 0,
    }
    res = await _ws(client, {"type": f"{DOMAIN}/event_retention", "event_type": "call_service"})
    assert res["result"]["event_retention"] == {}
    with pytest.raises(HomeAssistantError):
        await coordinator.event_retention.async_set("state_changed", 1)
    with pytest.raises(HomeAssistantError):
        await coordinator.event_retention.async_set("call_service", 2)
    data = ManagerData.from_dict({"event_retention": {"a": 3, "b": 30, "c": "1"}})
    assert data.event_retention == {"a": 3}
    assert ManagerData.from_dict(data.as_dict()).event_retention == {"a": 3}


async def _fire(hass: HomeAssistant) -> None:
    """Four noisy events and one other; two noisy ones and the other one five days old."""
    for n in range(4):
        hass.bus.async_fire("noisy_event", {"n": n})
    hass.bus.async_fire("other_event", {"n": 1})
    await async_wait_recording_done(hass)
    old = time.time() - 5 * 86400

    def _age() -> None:
        with session_scope(hass=hass) as session:
            for event_type, count in (("noisy_event", 2), ("other_event", 1)):
                # each a little older than the one before (Undo tells rows apart by
                # time); the ids read first: MySQL and MariaDB take no LIMIT in an
                # IN subquery, nor a subquery on the table they update
                ids = [
                    row[0]
                    for row in session.execute(
                        text(
                            "SELECT e.event_id FROM events e JOIN event_types t "
                            "ON t.event_type_id = e.event_type_id "
                            "WHERE t.event_type = :type ORDER BY e.event_id LIMIT :n"
                        ),
                        {"type": event_type, "n": count},
                    )
                ]
                for event_id in ids:
                    session.execute(
                        text("UPDATE events SET time_fired_ts = :ts WHERE event_id = :id"),
                        {"ts": old - event_id, "id": event_id},
                    )

    await get_instance(hass).async_add_executor_job(_age)


async def test_nightly_run_deletes_only_older_events(hass: HomeAssistant) -> None:
    """Events of a type with a rule go when older than the rule; newer ones and other types stay."""
    coordinator = (await setup_entry(hass)).runtime_data
    # the rule exists before the events age: the nightly run deletes them
    await coordinator.event_retention.async_set("noisy_event", 3)
    await _fire(hass)
    instance = get_instance(hass)
    with patch.object(coordinator, "schedule_reanalysis") as again:
        summary = await coordinator.async_nightly("schedule")
    assert summary["event_rows"] == 2
    assert await instance.async_add_executor_job(_event_rows, hass, "noisy_event") == 2
    # an old event of another type stays
    assert await instance.async_add_executor_job(_event_rows, hass, "other_event") == 1
    again.assert_called_once()
    assert coordinator.store.data.history[-1]["action"] == "event_retention_run"


async def test_a_nightly_run_cut_short_is_in_the_activity(hass: HomeAssistant) -> None:
    """The events of the first rule are gone when the second fails: the activity says so."""
    coordinator = (await setup_entry(hass)).runtime_data
    coordinator.store.data.event_retention = {"noisy_event": 3, "other_event": 7}
    delete = AsyncMock(side_effect=[2, OSError("disk full")])
    with patch.object(database, "async_delete_events", delete), pytest.raises(OSError):
        await coordinator.event_retention.async_run()
    logged = coordinator.store.data.history[-1]
    assert logged["action"] == "event_retention_run"
    assert logged["details"] == {
        "rows": 2,
        "by_days": {"3": ["noisy_event"]},
        "failed": "disk full",
    }
    assert coordinator.store.data.running is None


async def test_a_rule_removed_while_the_nightly_run_waits_holds(hass: HomeAssistant) -> None:
    """The run reads the rules once it is its turn.

    Before, it read them before waiting for the lock: a rule removed in the
    meantime still deleted that night.
    """
    coordinator = (await setup_entry(hass)).runtime_data
    await coordinator.event_retention.async_set("noisy_event", 3)
    await _fire(hass)
    instance = get_instance(hass)
    async with coordinator.lock:
        run = asyncio.ensure_future(coordinator.event_retention.async_run())
        await asyncio.sleep(0)
        coordinator.store.data.event_retention = {}
    assert await run == 0
    assert await instance.async_add_executor_job(_event_rows, hass, "noisy_event") == 4


async def test_a_new_rule_deletes_now_with_undo(hass: HomeAssistant) -> None:
    """Setting a rule previews, deletes the older events after the safety chain, and Undo
    returns the events and the rule."""
    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    await _fire(hass)
    instance = get_instance(hass)
    preview = await coordinator.event_retention.async_set("noisy_event", 3, dry_run=True)
    assert preview["rows"] == 2
    assert preview["safety"] is not None
    assert coordinator.store.data.event_retention == {}
    # the running note is replaced by the entry, never cleared on its own before
    # (a write with neither on disk would hide the Undo after a crash)
    with (
        patch.object(coordinator, "schedule_reanalysis"),
        patch.object(coordinator.store, "async_clear_running", AsyncMock()) as cleared,
    ):
        res = await coordinator.event_retention.async_set("noisy_event", 3)
    cleared.assert_not_awaited()
    assert coordinator.store.data.running is None
    assert res["blocked"] is None
    assert await instance.async_add_executor_job(_event_rows, hass, "noisy_event") == 2
    assert await instance.async_add_executor_job(_event_rows, hass, "other_event") == 1
    log = coordinator.store.data.history[-1]
    assert log["details"]["rows"] == 2
    assert log["details"]["revert"] == {"event_retention": {"noisy_event": [None, 3]}}
    undo_preview = await coordinator.undo.async_preview(res["undo"]["id"])
    assert undo_preview["event_retention"] == {"noisy_event": None}
    await coordinator.undo.async_undo(res["undo"]["id"])
    await async_wait_recording_done(hass)
    assert await instance.async_add_executor_job(_event_rows, hass, "noisy_event") == 4
    assert coordinator.store.data.event_retention == {}


async def test_a_stopped_safety_chain_sets_no_rule(hass: HomeAssistant) -> None:
    """When the chain stops or the database is damaged, nothing goes and no rule is set."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _fire(hass)
    with patch.object(
        safety_mod, "async_run", AsyncMock(side_effect=safety_mod.SafetyError("disk_low"))
    ):
        res = await coordinator.event_retention.async_set("noisy_event", 1)
    assert res["blocked"]["reason"] == "disk_low"
    coordinator.store.data.integrity = {"at": 0.0, "result": "corrupt", "details": []}
    res = await coordinator.event_retention.async_set("noisy_event", 1)
    assert res["blocked"]["reason"] == "corrupt"
    assert coordinator.store.data.event_retention == {}
    count = await get_instance(hass).async_add_executor_job(_event_rows, hass, "noisy_event")
    assert count == 4


async def test_damaged_database_holds_the_run(hass: HomeAssistant) -> None:
    """Nothing runs while the integrity check found errors; a failure is reported in the event."""
    coordinator = (await setup_entry(hass)).runtime_data
    coordinator.store.data.event_retention = {"noisy_event": 1}
    coordinator.store.data.integrity = {"at": 0.0, "result": "corrupt", "details": []}
    assert await coordinator.event_retention.async_run() == 0
    coordinator.store.data.integrity = None
    with patch.object(
        coordinator.event_retention, "async_run", AsyncMock(side_effect=RuntimeError("e"))
    ):
        summary = await coordinator.async_nightly("schedule")
    assert "events: e" in summary["errors"]


async def test_an_unknown_schema_stops_event_retention(hass: HomeAssistant) -> None:
    """Own SQL on a recorder layout it does not know: neither the rule nor the night deletes."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _fire(hass)
    with patch.object(coordinator, "async_schema", AsyncMock(return_value={"ok": False})):
        res = await coordinator.event_retention.async_set("noisy_event", 1)
        assert res["blocked"]["reason"] == "schema_unknown"
        assert coordinator.store.data.event_retention == {}
        coordinator.store.data.event_retention = {"noisy_event": 1}
        assert await coordinator.event_retention.async_run() == 0
    count = await get_instance(hass).async_add_executor_job(_event_rows, hass, "noisy_event")
    assert count == 4


async def test_a_deletion_that_fails_keeps_its_undo(hass: HomeAssistant) -> None:
    """The entry with its Undo is written also when the deletion fails half way."""
    from custom_components.storage_manager import database as database_mod  # noqa: PLC0415

    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    await _fire(hass)
    with (
        patch.object(
            database_mod, "async_delete_events", AsyncMock(side_effect=HomeAssistantError("x"))
        ),
        pytest.raises(HomeAssistantError),
    ):
        await coordinator.event_retention.async_set("noisy_event", 3)
    log = coordinator.store.data.history[-1]
    assert log["action"] == "event_retention"
    assert log["details"]["failed"] == "x"
    assert log["details"]["undo"]["id"] in coordinator.store.data.undo_meta


async def test_a_rule_set_while_undo_restores_stays(hass: HomeAssistant) -> None:
    """Someone sets another retention for the event type while the rows come back: Undo keeps it."""
    from custom_components.storage_manager import undo_service as undo_service_mod
    from custom_components.storage_manager.recorder_tasks import async_run_on_recorder

    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    await _fire(hass)
    with patch.object(coordinator, "schedule_reanalysis"):
        res = await coordinator.event_retention.async_set("noisy_event", 3)
    real = async_run_on_recorder

    async def meanwhile(*args, **kwargs):
        coordinator.store.data.event_retention["noisy_event"] = 30
        return await real(*args, **kwargs)

    with (
        patch.object(undo_service_mod, "async_run_on_recorder", meanwhile),
        patch.object(coordinator, "schedule_reanalysis"),
    ):
        await coordinator.undo.async_undo(res["undo"]["id"])
    assert coordinator.store.data.event_retention == {"noisy_event": 30}


async def test_a_rule_asked_for_while_the_entry_unloads_says_so(hass: HomeAssistant) -> None:
    """Not "another cleanup is running" while the entry is going: not loaded."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _fire(hass)
    coordinator.lock.closing = True
    try:
        with pytest.raises(HomeAssistantError) as err:
            await coordinator.event_retention.async_set("noisy_event", 3)
    finally:
        coordinator.lock.closing = False
    assert err.value.translation_key == "not_loaded"
    assert coordinator.store.data.event_retention == {}


async def test_no_rule_whose_undo_cannot_be_noted(hass: HomeAssistant) -> None:
    """Asked before the rule is set: else the night would delete without an Undo."""
    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    await _fire(hass)
    with full_disk(), pytest.raises(HomeAssistantError, match="not_saved"):
        await coordinator.event_retention.async_set("noisy_event", 3)
    rows = get_instance(hass).async_add_executor_job(_event_rows, hass, "noisy_event")
    assert await rows == 4
    assert coordinator.store.data.event_retention == {}
    assert not list(undo.undo_dir(hass.config.config_dir).glob("*"))
