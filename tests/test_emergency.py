"""The emergency path when the disk is nearly full."""

from __future__ import annotations

from pathlib import Path
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.storage_manager import database, safety
from custom_components.storage_manager import disk as disk_mod
from custom_components.storage_manager.const import DOMAIN

from .conftest import setup_entry
from .helpers import full_disk

pytestmark = pytest.mark.usefixtures("prepared_hass")


async def _two_orphans(hass: HomeAssistant, coordinator) -> None:
    for entity_id, n in (("sensor.gone_big", 5), ("sensor.gone_small", 2)):
        for value in range(n):
            hass.states.async_set(entity_id, str(value), {"blob": "x" * 200})
    await async_wait_recording_done(hass)
    hass.states.async_remove("sensor.gone_big")
    hass.states.async_remove("sensor.gone_small")
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()


def _free(megabytes: int) -> dict[str, int]:
    total = 32 * 1024**3
    free = megabytes * 1024**2
    return {"total": total, "used": total - free, "free": free}


async def test_emergency_plan_lists_the_steps(hass: HomeAssistant) -> None:
    """Outside the database first, then the biggest causes, then the repack."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _two_orphans(hass, coordinator)
    coordinator.store.data.filters = {"event_types": ["noisy_event"]}
    refresh = AsyncMock()
    with patch.object(disk_mod, "local_disk_usage", return_value=_free(300)):
        await coordinator.async_refresh()
        # built from the last refresh: no refresh of its own (the panel asks after every update)
        with patch.object(coordinator, "async_refresh", refresh):
            plan = await coordinator.emergency.async_emergency_plan()
    refresh.assert_not_awaited()
    assert plan["active"] is True
    assert coordinator.data["emergency"] is True
    assert [o["entity_id"] for o in plan["orphans"]][:2] == ["sensor.gone_big", "sensor.gone_small"]
    assert plan["orphan_bytes"] == sum(o["bytes"] for o in plan["orphans"])
    assert plan["step_floor"] == safety.EMERGENCY_MIN_FREE
    # what the rotation would free if it were on: the panel names it instead of
    # promising backups step 1 does not delete
    assert plan["backups"] == 0 and plan["rotation"] is False
    coordinator.data["backups"]["deletable_bytes"] = 7
    with patch.object(disk_mod, "local_disk_usage", return_value=_free(300)):
        assert (await coordinator.emergency.async_emergency_plan())["backups_if_on"] == 7
    with patch.object(disk_mod, "local_disk_usage", return_value=_free(4096)):
        await coordinator.async_refresh()
        assert (await coordinator.emergency.async_emergency_plan())["active"] is False


async def test_emergency_deletes_in_steps_without_backup(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """One entity per step, no backup and no undo, and only when the disk is nearly full."""
    entry = await setup_entry(hass, {"backup_before_delete": True})
    coordinator = entry.runtime_data
    await _two_orphans(hass, coordinator)
    ids = ["sensor.gone_big", "sensor.gone_small"]

    with (
        patch.object(disk_mod, "local_disk_usage", return_value=_free(4096)),
        pytest.raises(HomeAssistantError, match="emergency_not_needed"),
    ):
        await coordinator.cleanup.async_clean(["orphans"], entity_ids=ids, emergency=True)
    with pytest.raises(HomeAssistantError, match="emergency_targets"):
        await coordinator.cleanup.async_clean(["files"], emergency=True)

    purge = AsyncMock(return_value=0)  # rows left after the wait
    backup = AsyncMock(side_effect=AssertionError("no backup in an emergency"))
    with (
        patch.object(disk_mod, "local_disk_usage", return_value=_free(300)),
        patch.object(database, "async_purge_entities", purge),
        patch.object(safety, "async_create_backup", backup),
    ):
        client = await hass_ws_client(hass)
        await client.send_json(
            {
                "id": 1,
                "type": f"{DOMAIN}/clean",
                "targets": ["orphans"],
                "entity_ids": ids,
                "emergency": True,
            }
        )
        msg = await client.receive_json()
    assert msg["success"], msg
    assert msg["result"]["blocked"] is None
    assert msg["result"]["undo"] is None
    assert [call.args[1] for call in purge.await_args_list] == [[i] for i in ids]
    last = coordinator.store.data.history[-1]
    assert last["details"]["emergency"] is True

    # the normal chain at the same free space would have stopped (on SQLite:
    # a database server needs its room there, which is not checked here)
    with (
        patch.object(disk_mod, "local_disk_usage", return_value=_free(300)),
        patch.object(database, "on_server", return_value=False),
    ):
        result = await coordinator.cleanup.async_clean(
            ["orphans"], entity_ids=ids, skip_backup=True
        )
    assert result["blocked"]["reason"] == "no_space"


async def test_emergency_step_needs_only_its_own_room(hass: HomeAssistant) -> None:
    """The floor of one step is EMERGENCY_MIN_FREE, not MIN_FREE."""
    store = SimpleNamespace(data=SimpleNamespace(integrity=None))
    args = {
        "path": None,
        "store": store,
        "db_size": 10**9,
        "live_bytes": 10**9,
        "delete_bytes": 1024,
        "disk_free": 100 * 1024**2,
        "backup": False,
    }
    with pytest.raises(safety.SafetyError):
        await safety.async_run(hass, **args)
    with patch.object(safety, "async_integrity", AsyncMock(return_value={"result": "ok"})):
        result = await safety.async_run(hass, **args, emergency=True)
    assert result["steps"][0]["need"] == safety.EMERGENCY_MIN_FREE
    assert result["steps"][0]["emergency"] is True


async def test_emergency_stops_before_a_step_without_room(hass: HomeAssistant) -> None:
    """Free space is read before every step; below the floor the run stops with what it did."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _two_orphans(hass, coordinator)
    ids = ["sensor.gone_big", "sensor.gone_small"]
    free = {"mb": 300}

    async def purge(_hass, entity_ids, _keep):
        free["mb"] = 10  # the first step used up the room

    with (
        patch.object(disk_mod, "local_disk_usage", side_effect=lambda _p: _free(free["mb"])),
        patch.object(database, "async_purge_entities", AsyncMock(side_effect=purge)) as purged,
    ):
        result = await coordinator.cleanup.async_clean(["orphans"], entity_ids=ids, emergency=True)
    assert [c.args[1] for c in purged.await_args_list] == [["sensor.gone_big"]]
    assert result["errors"] == ["stopped: too little free space for the next step"]
    last = coordinator.store.data.history[-1]["details"]
    assert last["deleted"]["entities"] == ["sensor.gone_big"]
    assert result["results"]["orphans"] > 0
    assert "sensor.gone_small" in coordinator.findings.orphans()["entities"]


async def test_emergency_refuses_a_database_server_and_recorded_events(hass: HomeAssistant) -> None:
    """Nothing to gain here from deleting on a server; only excluded event types go."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    with (
        patch.object(database, "on_server", return_value=True),
        pytest.raises(HomeAssistantError, match="emergency_server"),
    ):
        await coordinator.cleanup.async_clean(["orphans"], emergency=True)
    # an SQLite file on another disk: deleting there frees nothing here either
    other_disk = Path(hass.config.config_dir).parent / "elsewhere.db"
    with (
        patch.object(database, "sqlite_path", return_value=other_disk),
        patch.object(database, "_same_device", return_value=False),
        pytest.raises(HomeAssistantError, match="emergency_server"),
    ):
        await coordinator.cleanup.async_clean(["orphans"], emergency=True)
    with (
        patch.object(database, "sqlite_path", return_value=other_disk),
        patch.object(database, "_same_device", return_value=False),
    ):
        assert (await coordinator.emergency.async_emergency_plan())["server"] is True
    assert database._same_device(other_disk, hass.config.config_dir)  # missing: unknown

    for n in range(3):
        hass.bus.async_fire("noisy_event", {"n": n})
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    delete = AsyncMock(return_value=0)
    with (
        patch.object(disk_mod, "local_disk_usage", return_value=_free(300)),
        patch.object(database, "async_delete_events", delete),
    ):
        await coordinator.cleanup.async_clean(
            ["events"], event_types=["noisy_event"], emergency=True
        )
    delete.assert_not_awaited()
    coordinator.store.data.filters = {"event_types": ["noisy_event"]}
    with (
        patch.object(disk_mod, "local_disk_usage", return_value=_free(300)),
        patch.object(database, "async_delete_events", delete),
    ):
        await coordinator.cleanup.async_clean(
            ["events"], event_types=["noisy_event"], emergency=True
        )
    delete.assert_awaited_once()
    # the free space is read before the events too: below the floor they wait
    delete.reset_mock()
    free = {"mb": 300}

    async def purge(_hass, _ids, _keep):
        free["mb"] = 10  # the entities used up the room

    await _two_orphans(hass, coordinator)
    with (
        patch.object(disk_mod, "local_disk_usage", side_effect=lambda _p: _free(free["mb"])),
        patch.object(database, "async_purge_entities", AsyncMock(side_effect=purge)),
        patch.object(database, "async_delete_events", delete),
    ):
        result = await coordinator.cleanup.async_clean(
            ["orphans", "events"],
            entity_ids=["sensor.gone_big"],
            event_types=["noisy_event"],
            emergency=True,
        )
    delete.assert_not_awaited()
    assert "stopped: too little free space for the next step" in result["errors"]


@pytest.mark.orphan_quiet_day
async def test_an_entity_recorded_lately_is_not_taken_for_deleted(hass: HomeAssistant) -> None:
    """recorded_lately: no entity now, but it recorded within a day: not an orphan.

    Before, an integration that retried its setup (a device offline at the
    start, no entity) had its history offered for deletion as "deleted".
    """
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _two_orphans(hass, coordinator)
    assert coordinator.findings.orphans()["entities"] == []
    analysis = coordinator.store.data.analysis
    analysis["entities"]["sensor.gone_small"]["newest"] = time.time() - 2 * 86400
    analysis["generated_at"] = time.time()
    assert coordinator.findings.orphans()["entities"] == ["sensor.gone_small"]
    # an analysis of yesterday saw it write just before: still not gone,
    # although that last row is now more than a day old
    analysis["generated_at"] = time.time() - 30 * 3600
    analysis["entities"]["sensor.gone_small"]["newest"] = time.time() - 31 * 3600
    assert coordinator.findings.orphans()["entities"] == []
    # the same for a statistic: compiled lately, its sensor may only be late
    analysis["generated_at"] = time.time()
    analysis["statistics"] = {
        "sensor.meter_late": {"source": "recorder", "last": time.time() - 3600},
        "sensor.meter_gone": {"source": "recorder", "last": time.time() - 3 * 86400},
    }
    assert coordinator.findings.orphans()["statistics"] == ["sensor.meter_gone"]
    # a long analysis read "newest" at its start: counted from then
    analysis["generated_at"] = time.time()
    analysis["duration_s"] = 2 * 3600
    analysis["entities"]["sensor.gone_small"]["newest"] = time.time() - 25 * 3600
    assert "sensor.gone_small" not in coordinator.findings.orphans()["entities"]


async def test_emergency_stops_when_a_purge_outlasts_the_wait(hass: HomeAssistant) -> None:
    """Rows still there after a step: the next step waits for room it does not have yet."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _two_orphans(hass, coordinator)
    ids = ["sensor.gone_big", "sensor.gone_small"]
    with (
        patch.object(disk_mod, "local_disk_usage", side_effect=lambda _p: _free(300)),
        patch.object(database, "async_purge_entities", AsyncMock(return_value=7)) as purged,
    ):
        result = await coordinator.cleanup.async_clean(["orphans"], entity_ids=ids, emergency=True)
    assert purged.await_count == 1
    assert result["errors"] == ["purge still running: 7 rows left"]


async def test_emergency_on_a_disk_that_takes_no_file(hass: HomeAssistant) -> None:
    """Our own note cannot be saved on the full disk: the way that frees it goes on."""
    coordinator = (await setup_entry(hass, {"backup_before_delete": True})).runtime_data
    await _two_orphans(hass, coordinator)
    ids = ["sensor.gone_big", "sensor.gone_small"]
    purge = AsyncMock(return_value=0)
    with (
        patch.object(disk_mod, "local_disk_usage", return_value=_free(300)),
        patch.object(database, "async_purge_entities", purge),
        full_disk() as failed,
    ):
        result = await coordinator.cleanup.async_clean(["orphans"], entity_ids=ids, emergency=True)
    assert failed
    assert [call.args[1] for call in purge.await_args_list] == [[i] for i in ids]
    assert result["blocked"] is None and result["errors"] == []
    assert "failed" not in coordinator.store.data.history[-1]["details"]
