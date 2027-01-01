"""Retention per entity: applying it, its preview and the scheduled runs."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock, patch

from homeassistant.components.recorder.db_schema import MAX_EVENT_DATA_BYTES
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.json import json_bytes
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.storage_manager import (
    database,
    safety,
)
from custom_components.storage_manager import database as database_mod
from custom_components.storage_manager import safety as safety_mod
from custom_components.storage_manager.const import DOMAIN

from .conftest import setup_entry
from .helpers import Q_STATES, _query, _ws

pytestmark = pytest.mark.usefixtures("prepared_hass")


def _analysis(entities: dict, statistics: dict | None = None, freelist: int = 0) -> dict:
    return {
        "generated_at": dt_util.utcnow().timestamp(),
        "dialect": "sqlite",
        "entities": entities,
        "statistics": statistics or {},
        "events": [],
        "table_sizes": {"states": 1},
        "freelist_bytes": freelist,
        "totals": {"calibrated": True},
    }


def _info(rows: int, est: int, rows_24h: int = 0) -> dict:
    return {
        "rows": rows,
        "rows_24h": rows_24h,
        "state_len": 0,
        "attr_len": 0,
        "oldest": None,
        "stat_rows": 0,
        "est_state_bytes": est,
        "est_bytes": est,
    }


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, title="Storage Manager", data={}, options={"backup_before_delete": False}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    # the first analysis starts in the background; let it finish
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


async def _record(hass: HomeAssistant) -> None:
    for i in range(40):
        hass.states.async_set("sensor.noisy", str(i), {"big": "x" * 400, "n": i})
    for i in range(3):
        hass.states.async_set("sensor.quiet", str(i))
    hass.states.async_set("sensor.gone", "1")
    await async_wait_recording_done(hass)
    hass.states.async_remove("sensor.gone")
    await hass.async_block_till_done()


async def test_apply_rejects_unknown_tier(hass: HomeAssistant) -> None:
    """Invalid tiers raise."""
    entry = await setup_entry(hass)
    with pytest.raises(HomeAssistantError):
        await entry.runtime_data.retention.async_apply_recorder_changes(
            retention={"sensor.a": "forever"}
        )


# a fixed time: the hour this test moves on must not take in the daily run at 04:37
@pytest.mark.freeze_time("2026-12-30 20:00:00")
async def test_retention_scheduler_and_estimate(hass: HomeAssistant) -> None:
    """Hourly runs purge 'drop', daily runs the day tiers; estimates scale."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.analysis = _analysis(
        {
            "sensor.a": _info(100, 1000, rows_24h=10),
            "sensor.b": _info(10, 100, rows_24h=10),
            "sensor.e": _info(0, 0),
        }
    )
    calls: list[tuple[list[str], int]] = []

    async def _purge(hass, entity_ids, keep_days):
        calls.append((sorted(entity_ids), keep_days))
        return 0  # no rows left

    # no re-analysis: it would replace the hand-made analysis checked below
    with (
        patch.object(database_mod, "async_purge_entities", _purge),
        patch.object(coordinator, "schedule_reanalysis"),
    ):
        result = await coordinator.retention.async_apply_recorder_changes(
            retention={"sensor.a": "7", "sensor.b": "drop", "sensor.e": "1", "sensor.unknown": "3"}
        )
        assert result["restart_required"] is False
        calls.clear()
        await coordinator.retention.async_run_retention(include_drop=True, include_daily=False)
        assert calls == [(["sensor.b"], 0)]
        calls.clear()
        await coordinator.retention.async_run_retention(include_drop=False, include_daily=True)
        assert sorted(calls) == [(["sensor.a"], 7), (["sensor.e"], 1), (["sensor.unknown"], 3)]
        # scheduler wiring
        calls.clear()
        async_fire_time_changed(
            hass, dt_util.utcnow().replace(minute=17, second=0) + timedelta(hours=1)
        )
        await hass.async_block_till_done()
    history = coordinator.store.data.history
    assert any(h["action"] == "purge_entities" for h in history)
    # the nightly run (with the daily tiers) is in the activity too
    nightly = [h for h in history if h["action"] == "retention_run"]
    assert [h["details"]["entities"] for h in nightly] == [3]
    # 'drop' removed b entirely, a kept 7 days of 10/day -> 70 of 100 rows
    assert coordinator.store.data.analysis["entities"]["sensor.b"]["rows"] == 0
    assert coordinator.store.data.analysis["entities"]["sensor.a"]["rows"] == 70


async def test_retention_purges(hass: HomeAssistant, setup_hass, hass_ws_client) -> None:
    """Setting 'keep nothing' purges an entity's history immediately."""
    entry = await _setup(hass)
    await _record(hass)
    client = await hass_ws_client(hass)
    await client.send_json(
        {"id": 1, "type": f"{DOMAIN}/apply", "retention": {"sensor.noisy": "drop"}}
    )
    msg = await client.receive_json()
    assert msg["success"], msg
    assert entry.runtime_data.store.data.retention == {"sensor.noisy": "drop"}
    await async_wait_recording_done(hass)
    result = await entry.runtime_data.async_run_analysis()
    assert result["entities"].get("sensor.noisy", {}).get("rows", 0) <= 1

    # back to default removes the tier
    await client.send_json(
        {"id": 2, "type": f"{DOMAIN}/apply", "retention": {"sensor.noisy": "default"}}
    )
    msg = await client.receive_json()
    assert msg["success"]
    assert entry.runtime_data.store.data.retention == {}


async def test_apply_runs_chain(hass: HomeAssistant) -> None:
    """Immediate purges from the panel wait for the chain; settings stay saved."""
    entry = await setup_entry(hass, {"backup_before_delete": True, "targeted_backup": False})
    coordinator = entry.runtime_data
    with (
        patch.object(
            safety_mod,
            "async_run",
            AsyncMock(side_effect=safety.SafetyError("backup_failed", "agent down")),
        ),
        patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)) as purge,
    ):
        result = await coordinator.retention.async_apply_recorder_changes(
            retention={"sensor.a": "1"}
        )
    assert result["blocked"] == {"reason": "backup_failed", "detail": "agent down"}
    purge.assert_not_awaited()
    # nothing changed: a saved tier would be purged later by the nightly run, without the backup
    assert coordinator.store.data.retention == {}
    assert coordinator.store.data.history[-1]["details"]["blocked"] == "backup_failed"

    backup = {"name": "Safety", "backup_id": "s"}
    coordinator.store.data.analysis = {
        "entities": {
            "sensor.a": {"rows": 100, "rows_24h": 10, "est_bytes": 1000, "est_state_bytes": 1000}
        }
    }
    with (
        patch.object(safety_mod, "async_run", AsyncMock(return_value={"backup": backup})),
        patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)) as purge,
        patch.object(coordinator, "schedule_reanalysis"),
    ):
        result = await coordinator.retention.async_apply_recorder_changes(
            retention={"sensor.a": "drop"}
        )
    assert result["blocked"] is None
    purge.assert_awaited_once()
    log = coordinator.store.data.history[-1]
    assert log["action"] == "purge_entities"
    assert log["details"]["backup"] == "Safety"
    assert log["details"]["deleted"] == {"0": ["sensor.a"]}
    assert "rows_left" not in result

    # Home Assistant not done within the wait: said, not shown as done
    coordinator.store.data.retention = {}
    with (
        patch.object(safety_mod, "async_run", AsyncMock(return_value={"backup": backup})),
        patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=5)),
        patch.object(coordinator, "schedule_reanalysis"),
    ):
        result = await coordinator.retention.async_apply_recorder_changes(
            retention={"sensor.a": "drop"}
        )
        assert result["rows_left"] == 5
        assert coordinator.store.data.history[-1]["details"]["rows_left"] == 5
        await coordinator.retention.async_run_retention(include_drop=True, include_daily=True)
    assert coordinator.store.data.history[-1]["details"]["rows_left"] == 5


async def test_apply_is_logged_when_nothing_older_is_expected(hass: HomeAssistant) -> None:
    """A purge the analysis expects to free nothing still lands in the activity, with its undo."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    coordinator.store.data.analysis = {"entities": {}}
    undo_info = {"id": "1-abc", "bytes": 10, "rows": {"states": 0}}
    with (
        patch.object(
            safety_mod, "async_run", AsyncMock(return_value={"steps": [], "backup": None})
        ),
        patch.object(coordinator.undo_files, "planned", return_value=True),
        patch.object(coordinator.undo_files, "async_protect", AsyncMock(return_value=undo_info)),
        patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)) as purge,
        patch.object(coordinator, "schedule_reanalysis"),
    ):
        result = await coordinator.retention.async_apply_recorder_changes(
            retention={"sensor.new": "1"}
        )
    purge.assert_awaited_once()
    assert result["undo"] == undo_info
    log = coordinator.store.data.history[-1]
    assert log["action"] == "purge_entities"
    assert log["freed_bytes"] == 0
    assert log["details"]["undo"] == undo_info
    assert log["details"]["deleted"] == {"1": ["sensor.new"]}


async def test_the_hourly_run_is_one_entry_a_day(hass: HomeAssistant) -> None:
    """The activity names it once a day, with how often it ran."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.retention = {"sensor.noisy": "drop"}
    with patch.object(database, "async_purge_entities", AsyncMock(return_value=0)):
        await coordinator.retention.async_run_retention(include_drop=True, include_daily=False)
        # still one entry when there are more entities the next time
        coordinator.store.data.retention["sensor.other"] = "drop"
        await coordinator.retention.async_run_retention(include_drop=True, include_daily=False)
    logged = [e for e in coordinator.store.data.history if e["action"] == "retention_hourly"]
    assert [e["details"] for e in logged] == [{"count": 2, "automatic": True, "entities": 2}]


@pytest.mark.parametrize(
    ("daily", "action"), [(False, "retention_hourly"), (True, "retention_run")]
)
async def test_a_run_cut_short_is_in_the_activity(
    hass: HomeAssistant, daily: bool, action: str
) -> None:
    """What went before it broke off is gone: the activity says that the run failed."""
    coordinator = (await setup_entry(hass)).runtime_data
    coordinator.store.data.retention = {"sensor.a": "drop", "sensor.b": "1"}
    purge = AsyncMock(side_effect=[0, OSError("disk full")])
    if not daily:
        purge.side_effect = OSError("disk full")
    with patch.object(database, "async_purge_entities", purge), pytest.raises(OSError):
        await coordinator.retention.async_run_retention(include_drop=True, include_daily=daily)
    logged = coordinator.store.data.history[-1]
    assert logged["action"] == action
    assert logged["details"]["failed"] == "disk full"
    assert coordinator.store.data.running is None


async def test_retention_skipped_on_damaged_database(hass: HomeAssistant) -> None:
    """The nightly purge does not run on a database that failed its check."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.retention = {"sensor.a": "1"}
    coordinator.store.data.integrity = {"result": "corrupt", "at": 0}
    with patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)) as purge:
        await coordinator.retention.async_run_retention(include_drop=True, include_daily=True)
    purge.assert_not_awaited()


async def test_apply_preview(hass: HomeAssistant, hass_ws_client) -> None:
    """The confirmation knows what applying deletes and the safety chain before it."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    for value in ("1", "2"):
        hass.states.async_set("sensor.p", value)
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    preview = await coordinator.retention.async_apply_preview(
        retention={"sensor.p": "drop"}, excluded={"sensor.q": True}
    )
    assert preview["entities"] == 2
    # named in the confirmation
    assert preview["entity_ids"] == ["sensor.p", "sensor.q"]
    assert preview["bytes"] > 0
    assert preview["safety"]["backup"]["action"] == "undo"
    nothing = await coordinator.retention.async_apply_preview(
        retention={"sensor.p": "default"}, excluded={"sensor.q": False}
    )
    assert nothing == {
        "overrides": [],
        "entities": 0,
        "entity_ids": [],
        "bytes": 0,
        "grows": 0,
        "archived": None,
        "safety": None,
    }
    with pytest.raises(HomeAssistantError):
        await coordinator.retention.async_apply_preview(retention={"sensor.p": "x"}, excluded={})

    client = await hass_ws_client(hass)
    msg = await _ws(client, {"type": f"{DOMAIN}/apply_preview", "retention": {"sensor.p": "1"}})
    assert msg["success"]
    assert msg["result"]["entities"] == 1


async def test_scheduled_runs_wait_for_a_cleanup(hass: HomeAssistant) -> None:
    """Retention and statistics runs never delete next to a cleanup."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.retention = {"sensor.a": "drop"}
    order: list[str] = []

    async def purge(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202 - spy
        order.append(f"purge:{coordinator.store.data.running['action']}")
        return 0

    with patch.object(database, "async_purge_entities", purge):
        await coordinator._lock.acquire()
        run = asyncio.ensure_future(
            coordinator.retention.async_run_retention(include_drop=True, include_daily=False)
        )
        await asyncio.sleep(0.05)
        assert order == []  # waits for the lock
        order.append("cleanup done")
        coordinator._lock.release()
        assert await run == 1
    assert order == ["cleanup done", "purge:retention"]
    assert coordinator.store.data.running is None
    # nothing to do: no lock, no marker
    coordinator.store.data.retention = {}
    assert (
        await coordinator.retention.async_run_retention(include_drop=True, include_daily=True) == 0
    )


async def test_apply_does_not_purge_entities_excluded_before(hass: HomeAssistant) -> None:
    """A raw apply counts exclusions like its preview: only new ones are purged."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.excluded = ["sensor.old"]
    purge = AsyncMock(return_value=0)
    with (
        patch.object(coordinator, "async_sync_package", AsyncMock(return_value=True)),
        patch.object(
            coordinator.safety,
            "async_safety",
            AsyncMock(return_value={"steps": [], "backup": None}),
        ),
        patch.object(coordinator.undo_files, "async_protect", AsyncMock(return_value=None)),
        patch.object(database, "async_purge_entities", purge),
    ):
        await coordinator.retention.async_apply_recorder_changes(
            excluded={"sensor.old": True, "sensor.new": True}
        )
    purged = {e for call in purge.await_args_list for e in call.args[1]}
    assert purged == {"sensor.new"}


async def test_apply_while_a_cleanup_runs_changes_nothing(hass: HomeAssistant) -> None:
    """The busy error comes before the settings are saved."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    async with coordinator._lock:
        with pytest.raises(HomeAssistantError, match="Another cleanup"):
            await coordinator.retention.async_apply_recorder_changes(retention={"sensor.a": "1"})
    assert "sensor.a" not in coordinator.store.data.retention


async def test_the_action_says_when_a_safety_step_stopped_it(hass: HomeAssistant) -> None:
    """An automation must not take a stopped change for done: the action raises."""
    entry = await setup_entry(hass, {"backup_before_delete": True, "targeted_backup": False})
    coordinator = entry.runtime_data
    with (
        patch.object(
            safety_mod, "async_run", AsyncMock(side_effect=safety.SafetyError("no_space", "1"))
        ),
        pytest.raises(HomeAssistantError, match="need about 1 B of free space"),
    ):
        await hass.services.async_call(
            DOMAIN, "set_retention", {"entity_id": ["sensor.a"], "tier": "1"}, blocking=True
        )
    assert coordinator.store.data.retention == {}


async def test_an_entity_both_excluded_and_tiered_is_saved_whole(hass: HomeAssistant) -> None:
    """The shortest keep wins in the targeted backup: what goes is all saved."""
    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    for value in ("1", "2", "3"):
        hass.states.async_set("sensor.both", value)
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    res = await coordinator.retention.async_apply_recorder_changes(
        retention={"sensor.both": "7"}, excluded={"sensor.both": True}
    )
    await async_wait_recording_done(hass)
    await coordinator.undo.async_undo(res["undo"]["id"])
    await async_wait_recording_done(hass)
    assert len(await _query(hass, Q_STATES, "sensor.both")) == 3


async def test_apply_purges_only_what_the_preview_named(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """An entity whose protection changed between preview and yes is not purged at
    once; its tier is saved and the nightly run follows."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    for value in ("1", "2"):
        hass.states.async_set("sensor.p", value)
        hass.states.async_set("sensor.q", value)
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    with patch.object(database, "async_purge_entities", AsyncMock(return_value=0)) as purge:
        await coordinator.retention.async_apply_recorder_changes(
            retention={"sensor.p": "drop", "sensor.q": "drop"}, expect=["sensor.p"]
        )
    purged = {e for call in purge.await_args_list for e in call.args[1]}
    assert purged == {"sensor.p"}
    assert coordinator.rules.tier_of("sensor.q") == "drop"

    # the same through the panel's command: "expect" reaches the coordinator
    client = await hass_ws_client(hass)
    for value in ("3", "4"):
        hass.states.async_set("sensor.r", value)
        hass.states.async_set("sensor.s", value)
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    with patch.object(database, "async_purge_entities", AsyncMock(return_value=0)) as purge:
        msg = await _ws(
            client,
            {
                "type": f"{DOMAIN}/apply",
                "retention": {"sensor.r": "drop", "sensor.s": "drop"},
                "expect": ["sensor.r"],
            },
        )
    assert msg["success"], msg
    assert {e for call in purge.await_args_list for e in call.args[1]} == {"sensor.r"}


async def test_saving_rules_without_deleting_does_not_wait_for_a_running_change(
    hass: HomeAssistant,
) -> None:
    """purge_now off saves the settings even while a change runs (only deleting waits)."""
    coordinator = (await setup_entry(hass)).runtime_data
    async with coordinator.lock:
        await coordinator.retention.async_apply_recorder_changes(
            retention={"sensor.b": "3"}, purge_now=False
        )
        assert coordinator.rules.tier_of("sensor.b") == "3"
        with pytest.raises(HomeAssistantError, match="Another cleanup is running"):
            await coordinator.retention.async_apply_recorder_changes(retention={"sensor.c": "3"})


async def test_many_entities_fit_into_the_recorders_events(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """The recorder refuses the data of an event over its limit with a warning: the
    nightly run hands over many entities in several calls, each of them once (#49)."""
    coordinator = (await _setup(hass)).runtime_data
    ids = [f"sensor.{'long_name_' * 4}{i:04}" for i in range(1500)]
    coordinator.store.data.retention = dict.fromkeys(ids, "3")
    calls: list[Event] = []
    hass.bus.async_listen(EVENT_CALL_SERVICE, callback(lambda event: calls.append(event)))
    assert (
        await coordinator.retention.async_run_retention(include_drop=True, include_daily=True)
        == 1500
    )
    await async_wait_recording_done(hass)
    purges = [e.data for e in calls if e.data["service"] == "purge_entities"]
    assert len(purges) > 1
    assert all(len(json_bytes(data)) <= MAX_EVENT_DATA_BYTES for data in purges)
    assert [e for data in purges for e in data["service_data"]["entity_id"]] == sorted(ids)
    assert "exceed maximum size" not in caplog.text
