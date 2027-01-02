"""Database cleanups: targets, the plan from the preview, orphans, events, obsolete rows."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.recorder import get_instance
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.storage_manager import backups as backup_mod
from custom_components.storage_manager import (
    cleanup,
    database,
    safety,
    undo,
)
from custom_components.storage_manager import cleanup as cleanup_mod
from custom_components.storage_manager import database as database_mod
from custom_components.storage_manager import disk as disk_mod
from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.store import ManagerData
from custom_components.storage_manager.targets import Target, chosen, needs_backup
from custom_components.storage_manager.unused_statistics import UnusedStatistics
from custom_components.storage_manager.usage import EntityUsage

from .conftest import setup_entry
from .helpers import Q_STATES, _event_rows, _query, _ws, full_disk

pytestmark = pytest.mark.usefixtures("prepared_hass")


GB = 1024**3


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


def _plan_item(i: int, action: str, reason: str, remote: bool = True) -> dict:
    return {
        "backup_id": f"b{i}",
        "name": f"B{i}",
        "date": "2026-11-13T00:00:00+00:00",
        "local_agents": ["hassio.local"],
        "remote_agents": ["hassio.nas"] if remote else [],
        "local_size": GB,
        "action": action,
        "reason": reason,
    }


MB = 1024 * 1024


DAY = 86400


async def _dead_setup(hass: HomeAssistant):
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    loaded = MockConfigEntry(domain="test", state=ConfigEntryState.LOADED)
    loaded.add_to_hass(hass)
    stopped = MockConfigEntry(domain="test2", state=ConfigEntryState.SETUP_RETRY)
    stopped.add_to_hass(hass)
    reg = er.async_get(hass)
    ids = {}
    for key, cfg in (
        ("old", loaded),
        ("fresh", loaded),
        ("gone", loaded),
        ("used", loaded),
        ("never", loaded),
        ("unrecorded", loaded),
        ("retry", stopped),
        ("free", None),
    ):
        ids[key] = reg.async_get_or_create(
            "sensor", "test", key, suggested_object_id=f"dead_{key}", config_entry=cfg
        ).entity_id
    now = time.time()
    for key, entity_id in ids.items():
        attrs = {"restored": True} if key == "gone" else {}
        stamp = now - 20 * DAY if key == "unrecorded" else None
        hass.states.async_set(entity_id, "unavailable", attrs, timestamp=stamp)
    hass.states.async_set("sensor.yaml_dead", "unavailable")
    hass.states.async_set("sensor.alive", "3")
    values = {
        ids["old"]: {"last": now - 10 * DAY, "oldest": now - 30 * DAY},
        ids["fresh"]: {"last": now - 1 * DAY, "oldest": now - 30 * DAY},
        ids["gone"]: {"last": now - 1 * DAY, "oldest": now - 30 * DAY},
        ids["used"]: {"last": now - 10 * DAY, "oldest": now - 30 * DAY},
        ids["never"]: {"last": None, "oldest": now - 9 * DAY},
        ids["retry"]: {"last": now - 10 * DAY, "oldest": now - 30 * DAY},
        ids["free"]: {"last": now - 10 * DAY, "oldest": now - 30 * DAY},
        "sensor.yaml_dead": {"last": now - 10 * DAY, "oldest": now - 30 * DAY},
    }
    coordinator.store.data.analysis = {
        "generated_at": now,
        "entities": {ids["old"]: {"est_bytes": 5000}, ids["never"]: {"est_bytes": 100}},
        "statistics": {ids["old"]: {"source": "recorder", "est_bytes": 700}},
    }
    usage = {ids["used"]: EntityUsage(automations=["automation.x"])}
    # placeholders count only some time after the start
    coordinator.setup_at = now - 2 * 3600
    return coordinator, ids, values, usage


async def _states(hass: HomeAssistant, entity_id: str) -> int:
    return len(await _query(hass, Q_STATES, entity_id))


async def _orphan(hass: HomeAssistant, entity_id: str) -> None:
    for value in ("1", "2"):
        hass.states.async_set(entity_id, value)
    await async_wait_recording_done(hass)
    hass.states.async_remove(entity_id)


async def _noisy(hass: HomeAssistant, n: int) -> None:
    for i in range(n):
        hass.bus.async_fire("noisy_event", {"n": i})
    await async_wait_recording_done(hass)


async def test_preview_and_clean_all_targets(hass: HomeAssistant) -> None:
    """Preview covers every target; cleaning runs each one."""
    entry = await setup_entry(hass, {"backup_rotation": True})
    coordinator = entry.runtime_data
    hass.states.async_set("sensor.alive", "1")
    await async_wait_recording_done(hass)
    coordinator.store.data.analysis = _analysis(
        {"sensor.alive": _info(1, 10), "sensor.gone": _info(5, 500)},
        statistics={"sensor.gone": {"source": "recorder", "rows": 3}},
    )
    build = Path(hass.config.config_dir) / "esphome" / ".esphome" / "build"
    build.mkdir(parents=True)
    (build / "fw.bin").write_bytes(b"x" * 100)
    coordinator.invalidate("files")
    plan = [_plan_item(1, "delete_local", "rotated")]

    with (
        patch.object(
            backup_mod,
            "async_list",
            AsyncMock(
                return_value={
                    "backups": plan,
                    "local_total": GB,
                    "agent_errors": [],
                    "small": {},
                    "damaged": [],
                }
            ),
        ),
        patch.object(backup_mod, "plan_rotation", return_value=plan),
        patch.object(
            backup_mod, "async_apply_rotation", AsyncMock(return_value=(GB, []))
        ) as rotate,
        patch.object(cleanup_mod, "is_hassio", return_value=True),
        patch.object(disk_mod, "async_supervisor_repair", AsyncMock()) as repair,
        patch.object(database_mod, "async_wait_idle", AsyncMock(return_value=True)),
        patch.object(database_mod, "async_clear_statistics", AsyncMock()) as clear,
    ):
        coordinator.invalidate("backups")
        targets = ["backups", "files", "orphans", "statistics", "repack", "docker"]
        preview = await coordinator.cleanup.async_preview(targets)
        assert set(targets) <= set(preview)
        assert preview["backups"]["bytes"] == GB
        assert [i["only_here"] for i in preview["backups"]["items"]] == [False]
        assert preview["statistics"]["items"] == ["sensor.gone"]
        result = await coordinator.cleanup.async_clean(targets)
    rotate.assert_awaited_once()
    repair.assert_awaited_once()
    clear.assert_awaited_once_with(hass, ["sensor.gone"])
    assert result["results"]["backups"] == GB
    assert result["results"]["files"] == 100
    assert result["freed"] >= GB
    assert coordinator.store.data.freed_total >= GB


async def test_clean_errors(hass: HomeAssistant) -> None:
    """Unknown targets, a running cleanup and impossible operations."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    with pytest.raises(HomeAssistantError):
        await coordinator.cleanup.async_clean(["nonsense"])
    async with coordinator._lock:
        with pytest.raises(HomeAssistantError):
            await coordinator.cleanup.async_clean(["files"])
    with patch.object(coordinator.findings, "repack_possible", return_value=False):
        result = await coordinator.cleanup.async_clean(["repack", "docker"], hog_keys=["bogus"])
    assert "not enough free space for repack" in result["errors"]
    assert "docker cleanup needs the Supervisor" in result["errors"]
    result = await coordinator.cleanup.async_clean(["files"], hog_keys=["bogus"])
    assert "unknown file category bogus" in result["errors"]


async def test_clean_specific_orphans(hass: HomeAssistant) -> None:
    """Explicit entity ids are purged and dropped from the cached analysis."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.analysis = _analysis({"sensor.gone": _info(5, 500)})
    with patch.object(database_mod, "async_wait_idle", AsyncMock(return_value=True)):
        result = await coordinator.cleanup.async_clean(["orphans"], entity_ids=["sensor.gone"])
    assert result["results"]["orphans"] == 500  # the size of exactly these entities
    assert "sensor.gone" not in coordinator.store.data.analysis["entities"]
    coordinator.store.data.analysis = None
    coordinator.drop_from_analysis(["x"])
    coordinator.adjust_analysis({0: ["x"]})


async def test_a_purge_that_outlasts_the_wait_is_reported(hass: HomeAssistant) -> None:
    """Rows still there after the wait: the result says so instead of looking done."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.analysis = _analysis({"sensor.gone": _info(5, 500)})
    with (
        patch.object(database_mod, "async_wait_idle", AsyncMock(return_value=True)),
        patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=7)),
    ):
        result = await coordinator.cleanup.async_clean(["orphans"], entity_ids=["sensor.gone"])
    assert "purge still running: 7 rows left" in result["errors"]


async def test_deleted_entities_wait_for_the_start_and_keep_what_energy_shows(
    hass: HomeAssistant,
) -> None:
    """While integrations load their entities look deleted; the Energy dashboard keeps its statistics.

    Before, a sensor that had not loaded yet was offered as deleted, and its
    statistic went although the Energy dashboard still showed it.
    """
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    stats = {
        "sensor.meter": {"source": "recorder", "rows": 9, "est_bytes": 900},
        "sensor.gone": {"source": "recorder", "rows": 9, "est_bytes": 100},
    }
    coordinator.store.data.analysis = {
        **_analysis({"sensor.gone": _info(5, 500)}),
        "statistics": stats,
    }
    hass.set_state(CoreState.starting)
    try:
        with pytest.raises(HomeAssistantError, match="orphans_not_ready"):
            await coordinator.cleanup.async_preview(["orphans"])
        with pytest.raises(HomeAssistantError, match="orphans_not_ready"):
            await coordinator.cleanup.async_clean(["statistics"])
    finally:
        hass.set_state(CoreState.running)
    used = {"sensor.meter": EntityUsage(energy=True)}
    with patch.object(coordinator.usage, "async_get", AsyncMock(return_value=used)):
        preview = await coordinator.cleanup.async_preview(["statistics"])
    assert preview["statistics"]["items"] == ["sensor.gone"]


async def test_obsolete_and_purge(hass: HomeAssistant) -> None:
    """The analysis counts outdated rows; the purge target clears them."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    result = await coordinator.async_run_analysis()
    assert result["obsolete"]["states"] == 0
    coordinator.store.data.analysis["obsolete"] = {
        "states": 10,
        "events": 2,
        "bytes": 5000,
        "keep_days": 10,
    }
    preview = await coordinator.cleanup.async_preview(["purge"])
    assert preview["purge"] == {"bytes": 5000, "rows": 12, "archived": None}
    with (
        patch.object(database_mod, "async_purge", AsyncMock()) as purge,
        patch.object(database_mod, "async_wait_idle", AsyncMock(return_value=True)),
        patch.object(coordinator, "schedule_reanalysis"),
    ):
        result = await coordinator.cleanup.async_clean(["purge"])
    purge.assert_awaited_once()
    assert result["results"]["purge"] == 5000
    assert coordinator.store.data.analysis["obsolete"]["states"] == 0
    await database.async_purge(hass)
    await async_wait_recording_done(hass)


async def test_delete_events(hass: HomeAssistant, hass_ws_client) -> None:
    """Old events of a type are deleted in chunks; state_changed never."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    for i in range(7):
        hass.bus.async_fire("noisy_event", {"n": i})
    hass.bus.async_fire("kept_event", {"n": 1})
    await async_wait_recording_done(hass)
    instance = get_instance(hass)
    assert await instance.async_add_executor_job(_event_rows, hass, "noisy_event") == 7

    assert await database.async_delete_events(hass, ["state_changed"]) == 0
    assert await database.async_delete_events(hass, ["no_such_type"]) == 0
    deleted = await database.async_delete_events(hass, ["noisy_event"], chunk=3)
    # the events alone: their data rows are not counted as events
    assert deleted == 7
    assert await instance.async_add_executor_job(_event_rows, hass, "noisy_event") == 0
    assert await instance.async_add_executor_job(_event_rows, hass, "kept_event") == 1

    # through the cleanup: by default the excluded types
    for _ in range(3):
        hass.bus.async_fire("noisy_event", {"x": 1})
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    coordinator.store.data.filters = {"event_types": ["noisy_event"]}
    overview = {e["event_type"]: e for e in coordinator.findings.events_overview()}
    assert overview["noisy_event"]["excluded"] and overview["noisy_event"]["deletable"]
    assert not overview.get("state_changed", {"deletable": False})["deletable"]
    preview = await coordinator.cleanup.async_preview(["events"])
    assert [e["event_type"] for e in preview["events"]["items"]] == ["noisy_event"]
    client = await hass_ws_client(hass)
    res = await _ws(client, {"type": f"{DOMAIN}/clean", "targets": ["events"]})
    assert res["success"] and res["result"]["blocked"] is None
    assert await instance.async_add_executor_job(_event_rows, hass, "noisy_event") == 0
    assert "noisy_event" not in [e["event_type"] for e in coordinator.store.data.analysis["events"]]
    log = coordinator.store.data.history[-1]
    assert log["details"]["deleted"]["event_types"] == ["noisy_event"]

    res = await _ws(
        client, {"type": f"{DOMAIN}/preview", "targets": ["events"], "event_types": ["kept_event"]}
    )
    assert [e["event_type"] for e in res["result"]["events"]["items"]] == ["kept_event"]


async def test_wait_for_purge(hass: HomeAssistant) -> None:
    """A purge that never finishes is given up after the timeout."""
    with (
        patch.object(database, "PURGE_WAIT_TIMEOUT", 0),
        patch.object(database, "_any_older", return_value=True),
        patch.object(database, "_rows_older", return_value=5),
    ):
        assert await database.async_purge_entities(hass, ["sensor.x"], 0) == 5
    assert await database.async_purge_entities(hass, ["sensor.x"], 0, wait=False) == 0
    assert await database.async_purge_entities(hass, [], 0) == 0
    # polled with a cheap check; the rows are counted only for the warning
    with (
        patch.object(database, "PURGE_POLL_INTERVAL", 0),
        patch.object(database, "_any_older", side_effect=[True, False]) as polled,
        patch.object(database, "_rows_older", side_effect=AssertionError("no count")),
    ):
        assert await database.async_purge_entities(hass, ["sensor.x"], 0) == 0
    assert polled.call_count == 2


async def test_the_purge_poll_finds_what_is_left(hass: HomeAssistant) -> None:
    """The cheap check and the count agree on recorded rows, chunk by chunk."""
    entry = await setup_entry(hass)
    hass.states.async_set("sensor.polled", "1")
    await async_wait_recording_done(hass)
    instance = get_instance(hass)
    later, earlier = time.time() + 60, 0.0
    many = [f"sensor.other_{i}" for i in range(database._IDS_PER_QUERY)] + ["sensor.polled"]
    for ids, before, left in (
        (many, later, True),
        (many, earlier, False),
        (["sensor.none"], later, False),
    ):
        assert await instance.async_add_executor_job(database._any_older, hass, ids, before) is left
        assert (
            bool(await instance.async_add_executor_job(database._rows_older, hass, ids, before))
            is left
        )
    await hass.config_entries.async_unload(entry.entry_id)


async def test_startup_sweep_registered(hass: HomeAssistant) -> None:
    """The sweep runs once Home Assistant has started."""
    with patch.object(
        UnusedStatistics, "async_sweep_statistics_off", AsyncMock(return_value=[])
    ) as sweep:
        await setup_entry(hass)
        await hass.async_block_till_done()
    sweep.assert_called()


async def test_effect_samples_and_markers(hass: HomeAssistant, hass_ws_client) -> None:
    """Samples carry the bytes in use; cleanups that touch the database are markers."""
    from custom_components.storage_manager.targets import changes_database

    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    with (
        patch.object(database, "async_database_size", AsyncMock(return_value=10 * MB)),
        patch.object(
            database,
            "async_analyze",
            AsyncMock(
                return_value={
                    "generated_at": time.time(),
                    "entities": {},
                    "statistics": {},
                    "events": [],
                    "freelist_bytes": 4 * MB,
                    "table_sizes": {"states": 9 * MB},
                }
            ),
        ),
    ):
        await coordinator.async_run_analysis()
    assert coordinator.store.data.db_samples[-1][1:] == [10 * MB, 6 * MB, 1.0]
    with (
        patch.object(database, "async_database_size", AsyncMock(return_value=10 * MB)),
        patch.object(
            database,
            "async_analyze",
            AsyncMock(
                return_value={
                    "generated_at": time.time(),
                    "entities": {},
                    "statistics": {},
                    "events": [],
                    "freelist_bytes": None,
                    "table_sizes": {"states": 7 * MB},
                }
            ),
        ),
    ):
        await coordinator.async_run_analysis()
    assert coordinator.store.data.db_samples[-1][1:] == [10 * MB, 7 * MB]

    assert changes_database({"action": "purge_entities"})
    assert changes_database({"action": "cleanup", "details": {"targets": ["repack"]}})
    assert changes_database({"action": "cleanup", "details": {"targets": ["events"]}})
    assert not changes_database({"action": "cleanup", "details": {"targets": ["files"]}})
    assert not changes_database(
        {"action": "cleanup", "details": {"targets": ["orphans"], "blocked": "no_space"}}
    )
    assert not changes_database({"action": "statistics_off_unknown"})

    with patch.object(coordinator, "schedule_reanalysis") as again:
        await coordinator.cleanup.async_clean(["orphans"])
    again.assert_called_once()


async def test_orphans_ignore_dead_selection(hass: HomeAssistant) -> None:
    """With both targets, the entity selection belongs to the dead entities."""
    coordinator, ids, values, usage = await _dead_setup(hass)
    coordinator.store.data.analysis["entities"]["sensor.removed"] = {"est_bytes": 10}
    with (
        patch.object(database, "async_last_values", AsyncMock(return_value=values)),
        patch.object(coordinator.usage, "async_get", AsyncMock(return_value=usage)),
        patch.object(database, "async_purge_entities", AsyncMock(return_value=0)) as purge,
        patch.object(database, "async_clear_statistics", AsyncMock()),
        patch.object(database, "async_wait_idle", AsyncMock(return_value=True)),
    ):
        await coordinator.cleanup.async_clean(["orphans", "dead"], entity_ids=[ids["old"]])
    assert purge.await_args_list[0].args[1] == ["sensor.removed"]
    assert purge.await_args_list[1].args[1] == [ids["old"]]


async def test_deleting_events_keeps_the_recorder_writing(hass: HomeAssistant, caplog) -> None:
    """The next event with the same data is recorded, not lost with a database error."""
    await setup_entry(hass)
    instance = get_instance(hass)
    own = {"name": "Light", "entity_id": "automation.x"}
    shared = {"shared": True}
    hass.bus.async_fire("automation_triggered", own)
    hass.bus.async_fire("automation_triggered", shared)
    hass.bus.async_fire("other_event", shared)
    await async_wait_recording_done(hass)
    assert await database.async_delete_events(hass, ["automation_triggered"]) >= 2
    caplog.set_level(logging.ERROR)
    hass.bus.async_fire("automation_triggered", own)
    await async_wait_recording_done(hass)
    rows = await instance.async_add_executor_job(_event_rows, hass, "automation_triggered")
    assert rows == 1
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    # the data row shared with another event type stayed
    hass.bus.async_fire("other_event", shared)
    await async_wait_recording_done(hass)
    assert await instance.async_add_executor_job(_event_rows, hass, "other_event") == 2
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


def test_evict_event_data_fallbacks() -> None:
    """No manager, nothing to evict, or an old recorder without evict_purged."""
    database.evict_event_data(SimpleNamespace(), {1})
    manager = MagicMock()
    database.evict_event_data(SimpleNamespace(event_data_manager=manager), set())
    manager.evict_purged.assert_not_called()
    manager.evict_purged.side_effect = AttributeError
    database.evict_event_data(SimpleNamespace(event_data_manager=manager), {1, 2})
    manager.reset.assert_called_once()


async def test_orphan_ids_are_checked(hass: HomeAssistant) -> None:
    """Ids passed in that are no orphans are left alone."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    for value in ("1", "2", "3"):
        hass.states.async_set("sensor.live", value)
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    result = await coordinator.cleanup.async_clean(["orphans"], entity_ids=["sensor.live"])
    await async_wait_recording_done(hass)
    assert result["blocked"] is None
    assert await _states(hass, "sensor.live") == 3


async def test_orphan_statistics_bytes(hass: HomeAssistant) -> None:
    """Preview and result name the size of orphaned statistics."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await coordinator.async_run_analysis()
    coordinator.store.data.analysis["statistics"]["sensor.removed"] = {
        "source": "recorder",
        "rows": 5,
        "est_bytes": 500,
    }
    with patch.object(
        coordinator.findings,
        "orphans",
        return_value={
            "entities": [],
            "entity_bytes": 0,
            "statistics": ["sensor.removed"],
        },
    ):
        preview = await coordinator.cleanup.async_preview(["statistics"])
        assert preview["statistics"]["bytes"] == 500
        coordinator.store._analysis()  # written: clean  # noqa: SLF001
        with patch.object(database, "async_clear_statistics", AsyncMock()):
            result = await coordinator.cleanup.async_clean(["statistics"])
    assert result["results"]["statistics"] == 500
    # the statistics left the analysis: its file is written again
    assert coordinator.store._analysis_dirty or coordinator.store._analysis_due is not None  # noqa: SLF001


async def test_cleanup_deletes_only_what_the_preview_showed(hass: HomeAssistant) -> None:
    """An entity that becomes an orphan after the preview is not deleted with it."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    await _orphan(hass, "sensor.first")
    await coordinator.async_run_analysis()
    preview = await coordinator.cleanup.async_preview(["orphans"])
    assert preview["orphans"]["items"] == ["sensor.first"]
    plan_id = preview["plan_id"]

    # between preview and confirmation another entity goes away
    await _orphan(hass, "sensor.later")
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    assert "sensor.later" in coordinator.findings.orphans()["entities"]
    later = await _states(hass, "sensor.later")
    first = await _states(hass, "sensor.first")

    result = await coordinator.cleanup.async_clean(["orphans"], plan_id=plan_id)
    await async_wait_recording_done(hass)
    assert result["blocked"] is None
    assert await _states(hass, "sensor.first") == 0
    assert await _states(hass, "sensor.later") == later
    # the targeted backup saved exactly the deleted rows
    assert result["undo"]["rows"]["states"] == first


async def test_plan_keeps_only_what_is_still_valid(hass: HomeAssistant) -> None:
    """An entity that came back is no orphan any more and stays."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    await _orphan(hass, "sensor.back")
    await coordinator.async_run_analysis()
    plan_id = (await coordinator.cleanup.async_preview(["orphans"]))["plan_id"]
    hass.states.async_set("sensor.back", "3")
    await async_wait_recording_done(hass)
    before = await _states(hass, "sensor.back")
    result = await coordinator.cleanup.async_clean(["orphans"], plan_id=plan_id)
    await async_wait_recording_done(hass)
    assert result["results"]["orphans"] == 0
    assert await _states(hass, "sensor.back") == before


async def test_plan_rules(hass: HomeAssistant, hass_ws_client) -> None:
    """Expired or unknown plans and other targets are refused; empty stays empty."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    with pytest.raises(HomeAssistantError, match="plan_expired"):
        await coordinator.cleanup.async_clean(["orphans"], plan_id="nope")
    plan_id = (await coordinator.cleanup.async_preview(["files", "events"]))["plan_id"]
    with pytest.raises(HomeAssistantError, match="plan_targets"):
        await coordinator.cleanup.async_clean(["orphans"], plan_id=plan_id)
    # a blocked safety chain keeps the plan for the retry
    blocked = AsyncMock(side_effect=safety.SafetyError("no_space", "1"))
    with patch.object(coordinator.safety, "async_safety", blocked):
        result = await coordinator.cleanup.async_clean(["events"], plan_id=plan_id)
    assert result["blocked"]["reason"] == "no_space"
    assert plan_id in coordinator.cleanup._plans
    # nothing to delete in the preview: nothing is deleted, not "everything"
    hass.bus.async_fire("late_event")
    with patch.object(database, "async_delete_events", AsyncMock(return_value=0)) as delete:
        await coordinator.cleanup.async_clean(["events"], plan_id=plan_id)
        delete.assert_not_awaited()
    # used up: running it again would delete rows an undo brought back
    with pytest.raises(HomeAssistantError, match="plan_expired"):
        await coordinator.cleanup.async_clean(["files"], plan_id=plan_id)
    plan_id = (await coordinator.cleanup.async_preview(["files"]))["plan_id"]
    with patch.object(cleanup.time, "monotonic", return_value=time.monotonic() + 3600):
        with pytest.raises(HomeAssistantError, match="plan_expired"):
            await coordinator.cleanup.async_clean(["files"], plan_id=plan_id)
        # an old plan is dropped when the next preview keeps its own
        await coordinator.cleanup.async_preview(["files"])
    assert plan_id not in coordinator.cleanup._plans

    client = await hass_ws_client(hass)
    preview = await _ws(client, {"type": f"{DOMAIN}/preview", "targets": ["files"]})
    msg = await _ws(
        client,
        {"type": f"{DOMAIN}/clean", "targets": ["files"], "plan_id": preview["result"]["plan_id"]},
    )
    assert msg["success"]


async def test_selection_from_a_plan(hass: HomeAssistant) -> None:
    """Every target takes its ids from the plan."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    unused = AsyncMock(return_value=[{"statistic_id": "sensor.u", "bytes": 5, "kind": "imported"}])
    dead = AsyncMock(return_value=[{"entity_id": "sensor.d", "bytes": 7}])
    with (
        patch.object(coordinator.unused, "async_unused_selection", unused),
        patch.object(coordinator.dead, "async_selection", dead),
        patch.object(
            coordinator.findings,
            "events_selection",
            return_value=[{"event_type": "e", "est_bytes": 3, "rows": 1}],
        ),
        patch.object(
            coordinator.findings,
            "orphans",
            return_value={"entities": ["sensor.o"], "statistics": ["sensor.s"], "entity_bytes": 0},
        ),
    ):
        plan = {
            "orphans": ["sensor.o", "sensor.x"],
            "statistics": [],
            "unused_statistics": ["sensor.u"],
            "dead": ["sensor.d"],
            "events": ["e"],
        }
        sel = await coordinator.cleanup.async_select(
            ["orphans", "statistics", "unused_statistics", "dead", "events"], plan=plan
        )
    assert sel.orphans == ["sensor.o"]
    assert sel.statistics == []
    unused.assert_awaited_with(["sensor.u"])
    dead.assert_awaited_with(["sensor.d"])
    assert sel.ids()["events"] == ["e"]
    assert coordinator.cleanup._delete_estimate(["events"], sel) == 15


def test_targets() -> None:
    """Targets are plain strings to the outside; the shared rules."""
    assert Target.ORPHANS == "orphans"
    assert "orphans" in [Target.ORPHANS]
    assert chosen(None, ["a"]) == ["a"]
    assert chosen(["b", "a"], ["a"]) == ["a"]
    assert needs_backup([Target.PURGE]) is False
    assert needs_backup(["purge", "orphans"]) is True
    # an empty list names nothing (before: everything, for direct callers)
    assert chosen([], ["a"]) == []
    # with the nightly purge off, outdated rows would stay: they get a backup
    assert needs_backup([Target.PURGE], purges_nightly=False) is True


async def test_outdated_rows_kept_by_a_switched_off_purge_get_a_backup(
    hass: HomeAssistant,
) -> None:
    """Clean up now with the nightly cleanup off: a full backup comes first.

    Before, the rows the person kept on purpose went without any copy.
    """
    entry = await setup_entry(hass, {"backup_before_delete": True})
    coordinator = entry.runtime_data
    # the run itself asks the safety chain for the backup, not only the preview
    chain = AsyncMock(side_effect=safety.SafetyError("no_space"))
    for nightly, needed in ((False, True), (True, False)):
        with (
            patch.object(database_mod, "purges_nightly", return_value=nightly),
            patch.object(coordinator.safety, "async_safety", chain),
        ):
            preview = await coordinator.cleanup.async_preview(["purge"])
            result = await coordinator.cleanup.async_clean(["purge"])
        assert (preview["safety"]["backup"]["action"] != "not_needed") is needed
        assert result["blocked"]["reason"] == "no_space"
        assert chain.await_args.kwargs["backup_needed"] is needed


async def test_outdated_rows_that_cannot_be_saved_stop_without_a_full_backup(
    hass: HomeAssistant,
) -> None:
    """Outdated rows never go into an undo file. With the nightly purge off they
    need a copy; with "Back up before deleting" off there is none: stop, as when
    an undo file fails (before, they went without any copy, the rest too)."""
    entry = await setup_entry(hass)  # backup before deleting: off
    coordinator = entry.runtime_data
    purge = AsyncMock(return_value=0)
    with (
        patch.object(database_mod, "purges_nightly", return_value=False),
        patch.object(database_mod, "async_purge", purge),
    ):
        # the preview says so before: the run stops and asks; no Undo is promised
        preview = await coordinator.cleanup.async_preview(["purge"])
        assert preview["safety"]["backup"] == {"action": "stop_no_copy"}
        mixed = await coordinator.cleanup.async_preview(["orphans", "purge"])
        assert mixed["safety"]["backup"] == {"action": "stop_no_copy"}
    # with the nightly purge on, the other steps keep their Undo, also in the preview
    with patch.object(database_mod, "purges_nightly", return_value=True):
        mixed = await coordinator.cleanup.async_preview(["orphans", "purge"])
    assert mixed["safety"]["backup"]["action"] == "undo"
    with (
        patch.object(database_mod, "purges_nightly", return_value=False),
        patch.object(database_mod, "async_purge", purge),
    ):
        result = await coordinator.cleanup.async_clean(["orphans", "purge"])
        assert result["blocked"] == {"reason": "undo_failed", "detail": "purge"}
        purge.assert_not_awaited()
        # "continue without a backup" is the person's choice
        chain = AsyncMock(side_effect=safety.SafetyError("no_space"))
        with patch.object(coordinator.safety, "async_safety", chain):
            again = await coordinator.cleanup.async_clean(["orphans", "purge"], skip_backup=True)
        assert again["blocked"]["reason"] == "no_space"


async def test_outdated_rows_go_without_a_copy_when_targeted_backup_is_off(
    hass: HomeAssistant,
) -> None:
    """With no copy of any kind chosen, the preview does not promise a stop:
    the run deletes, and the preview says no backup is made."""
    entry = await setup_entry(hass, {"targeted_backup": False})
    coordinator = entry.runtime_data
    purge = AsyncMock(return_value=0)
    with (
        patch.object(database_mod, "purges_nightly", return_value=False),
        patch.object(database_mod, "async_purge", purge),
    ):
        preview = await coordinator.cleanup.async_preview(["purge"])
        assert preview["safety"]["backup"]["action"] == "disabled"
        result = await coordinator.cleanup.async_clean(["purge"])
    assert result["blocked"] is None
    purge.assert_awaited()


async def test_events_written_during_the_cleanup_stay(hass: HomeAssistant) -> None:
    """Events after the selection are neither in the undo file nor deleted."""
    entry = await setup_entry(hass, {"backup_before_delete": True})
    coordinator = entry.runtime_data
    await _noisy(hass, 4)
    await coordinator.async_run_analysis()
    coordinator.store.data.filters = {"event_types": ["noisy_event"]}

    protect = coordinator.undo_files.async_protect

    async def protect_then_write(*args):
        info = await protect(*args)
        # the type is still recorded: new rows arrive while the cleanup runs
        await _noisy(hass, 2)
        return info

    with patch.object(coordinator.undo_files, "async_protect", protect_then_write):
        result = await coordinator.cleanup.async_clean(["events"], event_types=["noisy_event"])
    assert result["blocked"] is None
    assert result["undo"]["rows"]["events"] == 4
    instance = get_instance(hass)
    assert await instance.async_add_executor_job(_event_rows, hass, "noisy_event") == 2

    # the bound itself
    newest = await database.async_max_event_id(hass)
    await _noisy(hass, 1)
    assert await database.async_delete_events(hass, ["noisy_event"], max_id=newest) > 0
    assert await instance.async_add_executor_job(_event_rows, hass, "noisy_event") == 1

    spec = undo.Spec(event_types=["noisy_event"], events_max_id=newest)
    assert await database.async_read(hass, lambda s: undo.count(s, spec)) == 0
    spec.events_max_id = None
    assert await database.async_read(hass, lambda s: undo.count(s, spec)) == 1


async def test_failed_cleanup_keeps_history_and_undo(hass: HomeAssistant) -> None:
    """An error during the deletion is logged with the backup for undo, then raised."""
    entry = await setup_entry(hass, {"backup_before_delete": True})
    coordinator = entry.runtime_data
    await _noisy(hass, 3)
    await coordinator.async_run_analysis()
    coordinator.store.data.filters = {"event_types": ["noisy_event"]}
    fail = AsyncMock(side_effect=RuntimeError("database went away"))
    with (
        patch.object(cleanup.CleanupService, "_clean_events", fail),
        pytest.raises(RuntimeError),
    ):
        await coordinator.cleanup.async_clean(["events"], event_types=["noisy_event"])
    last = coordinator.store.data.history[-1]
    assert last["details"]["failed"] == "database went away"
    undo_id = last["details"]["undo"]["id"]
    assert coordinator.store.data.undo_meta[undo_id] is last
    assert coordinator.store.data.running is None
    assert coordinator.busy is None


async def test_a_cleanup_cut_short_keeps_its_undo(hass: HomeAssistant) -> None:
    """Running note and history carry the Undo when a cleanup does not end normally.

    Before, the running note had only the targets (an "interrupted" entry
    after a crash had no Undo), and a cancellation (Home Assistant stopping)
    cleared the note without writing any entry: the rows were gone and the
    panel never offered the Undo file that held them.
    """
    entry = await setup_entry(hass, {"backup_before_delete": True})
    coordinator = entry.runtime_data
    await _noisy(hass, 3)
    await coordinator.async_run_analysis()
    coordinator.store.data.filters = {"event_types": ["noisy_event"]}
    entered = asyncio.Event()
    notes: list[dict] = []

    async def hang(*_args, **_kwargs) -> None:
        notes.append(dict(coordinator.store.data.running or {}))
        entered.set()
        await asyncio.Event().wait()  # until cancelled

    with patch.object(cleanup.CleanupService, "_clean_events", hang):
        task = asyncio.ensure_future(
            coordinator.cleanup.async_clean(["events"], event_types=["noisy_event"])
        )
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    undo_id = notes[0]["details"]["undo"]["id"]
    last = coordinator.store.data.history[-1]
    assert last["action"] == "cleanup"
    assert last["details"]["failed"] == "CancelledError"
    assert last["details"]["undo"]["id"] == undo_id
    assert coordinator.store.data.undo_meta[undo_id] is last
    assert coordinator.store.data.running is None


async def test_what_was_disabled_or_switched_off_is_in_the_entry_at_once(
    hass: HomeAssistant,
) -> None:
    """Cut short after disabling: the entry names them, so Undo enables them again.

    Before, "dead" and "statistics_off" were written only after the step ended.
    """
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    service = coordinator.cleanup
    sel = cleanup.Selection()
    sel.dead = [{"entity_id": "sensor.dead_a", "bytes": 10}]
    sel.unused = [{"statistic_id": "sensor.rssi", "kind": "noise", "bytes": 5}]
    deleted: dict = {}
    reached = asyncio.Event()

    async def hang(*_args, **_kwargs) -> None:
        reached.set()  # the deletion itself began: cut short there, not in the flush before
        await asyncio.Event().wait()

    with (
        patch.object(coordinator.dead, "disable"),
        patch.object(database, "async_purge_entities", hang),
        patch.object(database, "async_clear_statistics", hang),
        patch.object(coordinator, "async_sync_package", AsyncMock(return_value=True)),
    ):
        for step in (
            service._clean_dead(sel, {}, deleted),
            service._clean_unused_statistics(sel, {}, deleted, []),
        ):  # noqa: SLF001
            reached.clear()
            task = asyncio.ensure_future(step)
            try:
                await asyncio.wait_for(reached.wait(), 10)
            finally:
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
    assert deleted["dead"] == ["sensor.dead_a"]
    assert deleted["statistics_off"] == ["sensor.rssi"]


async def test_a_cleanup_cut_short_after_disabling_logs_what_it_disabled(
    hass: HomeAssistant,
) -> None:
    """Through the real run: the running note carries "dead", on disk at once.

    The interrupted entry is what Undo reads after a restart.
    """
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    sel = cleanup.Selection()
    sel.dead = [{"entity_id": "sensor.dead_a", "bytes": 10}]
    purging = asyncio.Event()

    async def hang(*_args, **_kwargs) -> None:
        purging.set()
        await asyncio.Event().wait()

    flush = AsyncMock()
    with (
        patch.object(coordinator.cleanup, "async_select", AsyncMock(return_value=sel)),
        patch.object(
            coordinator.safety,
            "async_safety",
            AsyncMock(return_value={"steps": [], "backup": None}),
        ),
        patch.object(coordinator.undo_files, "async_protect", AsyncMock(return_value=None)),
        patch.object(coordinator.dead, "disable"),
        patch.object(coordinator.store, "async_flush", flush),
        patch.object(database, "async_purge_entities", hang),
    ):
        run = asyncio.ensure_future(
            coordinator.cleanup.async_clean(["dead"], entity_ids=["sensor.dead_a"])
        )
        try:
            await purging.wait()
            assert coordinator.store.data.running["details"]["deleted"]["dead"] == ["sensor.dead_a"]
            flush.assert_awaited()  # written before the purge began
        finally:
            # a failed check must not leave the run waiting for ever (a hanging CI job)
            run.cancel()
            with pytest.raises(asyncio.CancelledError):
                await run
    last = coordinator.store.data.history[-1]
    assert last["details"]["deleted"]["dead"] == ["sensor.dead_a"]


async def test_backups_stay_when_the_rotation_is_off(hass: HomeAssistant) -> None:
    """The action asking for backups directly deletes none with the rotation off."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    with patch.object(backup_mod, "async_apply_rotation", AsyncMock(return_value=(9, []))) as apply:
        result = await coordinator.cleanup.async_clean(["backups"])
    apply.assert_not_awaited()
    assert result["errors"] == ["backup rotation is off"]


async def test_backups_and_files_follow_the_plan(hass: HomeAssistant) -> None:
    """A backup or a file category that turned up after the preview is left alone."""
    entry = await setup_entry(hass, {"backup_rotation": True})
    coordinator = entry.runtime_data
    copy = {"action": "delete_local", "name": "a", "date": "", "local_size": 5}
    shown = [{**copy, "backup_id": "a"}]
    later = [*shown, {**copy, "name": "b", "backup_id": "b"}]
    coordinator.data["files"] = {
        "scanned_at": 1.0,
        "hogs": [{"key": "tts_cache", "safety": "safe", "size_bytes": 3, "paths": []}],
    }
    rotation = AsyncMock(return_value=(5, []))
    hog = AsyncMock(return_value=3)
    with (
        patch.object(coordinator.findings, "backup_plan", side_effect=[shown, later]),
        patch.object(
            cleanup.backup_mod,
            "async_list",
            AsyncMock(
                return_value={
                    "backups": [],
                    "local_total": 0,
                    "agent_errors": [],
                    "small": {},
                    "damaged": [],
                }
            ),
        ),
        patch.object(cleanup.backup_mod, "async_apply_rotation", rotation),
        patch.object(cleanup.files, "async_clean_hog", hog),
        patch.object(coordinator, "async_refresh", AsyncMock()),
    ):
        plan_id = (await coordinator.cleanup.async_preview(["backups", "files"]))["plan_id"]
        coordinator.data["files"]["hogs"].append(
            {"key": "rotated_logs", "safety": "safe", "size_bytes": 9, "paths": []}
        )
        await coordinator.cleanup.async_clean(["backups", "files"], plan_id=plan_id)
    assert [p["backup_id"] for p in rotation.await_args.args[1]] == ["a"]
    assert [c.args[1] for c in hog.await_args_list] == ["tts_cache"]


async def test_a_kept_file_category_is_left_alone(hass: HomeAssistant, hass_ws_client) -> None:
    """Out of the recommendations, the preview and every cleanup, across a restart,
    until the person lets it go again (#50)."""
    coordinator = (await setup_entry(hass)).runtime_data
    clip = Path(hass.config.config_dir) / "tts" / "a.mp3"
    clip.parent.mkdir()
    clip.write_bytes(b"s" * 30)
    coordinator.invalidate("files")
    await coordinator.async_refresh()
    client = await hass_ws_client(hass)

    async def keep(key: str, on: bool) -> dict:
        return await _ws(client, {"type": f"{DOMAIN}/keep_files", "key": key, "keep": on})

    def recommended() -> bool:
        return "files" in [r["id"] for r in coordinator.advice.recommendations()]

    assert recommended()
    before = await coordinator.cleanup.async_preview(["files"])
    assert (await keep("tts_cache", True))["result"] == {"kept": ["tts_cache"]}
    assert not recommended()
    assert coordinator.data["reclaimable"]["files"] == 0
    assert (await coordinator.cleanup.async_preview(["files"]))["files"] == {
        "bytes": 0,
        "items": [],
    }
    saved = ManagerData.from_dict(coordinator.store.data.as_dict())
    assert saved.kept_files == ["tts_cache"]

    # not by the action, not with a preview from before, not when it is named
    assert (await coordinator.cleanup.async_clean(["files"]))["errors"] == []
    await coordinator.cleanup.async_clean(["files"], plan_id=before["plan_id"])
    result = await coordinator.cleanup.async_clean(["files"], hog_keys=["tts_cache"])
    assert result["errors"] == ["file category kept: tts_cache"]
    assert clip.exists()

    assert not (await keep("rotated_logs", True))["success"]
    with pytest.raises(HomeAssistantError):
        await coordinator.cleanup.async_keep_files("rotated_logs", True)

    assert (await keep("tts_cache", False))["result"] == {"kept": []}
    assert recommended()
    await coordinator.cleanup.async_clean(["files"])
    assert not clip.exists()


async def test_an_empty_list_selects_no_statistics_and_no_events(hass: HomeAssistant) -> None:
    """Like every other target: a raw call with [] names nothing (before: every
    unused statistic, every excluded event type)."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    items = [{"statistic_id": "sensor.u", "kind": "stale", "bytes": 1}]
    with patch.object(
        coordinator.unused, "async_unused_statistics", AsyncMock(return_value={"items": items})
    ):
        assert await coordinator.unused.async_unused_selection([]) == []
        assert await coordinator.unused.async_unused_selection(None) == items
    events = [{"event_type": "e", "deletable": True, "excluded": True}]
    with patch.object(coordinator.findings, "events_overview", return_value=events):
        assert coordinator.findings.events_selection([]) == []
        assert coordinator.findings.events_selection(None) == events


async def test_the_entry_with_its_undo_is_on_disk_when_the_cleanup_returns(
    hass: HomeAssistant, hass_storage
) -> None:
    """The running note stays until the entry replaces it, and that entry is written
    at once: a power cut right after a cleanup never loses the way back."""
    from custom_components.storage_manager.const import STORAGE_KEY

    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    await _noisy(hass, 3)
    await coordinator.async_run_analysis()
    coordinator.store.data.filters = {"event_types": ["noisy_event"]}
    on_disk_during_refresh: list = []
    refresh = coordinator.async_refresh

    async def watch_refresh() -> None:
        saved = (hass_storage.get(STORAGE_KEY) or {}).get("data") or {}
        on_disk_during_refresh.append(saved.get("running"))
        await refresh()

    with patch.object(coordinator, "async_refresh", watch_refresh):
        result = await coordinator.cleanup.async_clean(["events"], event_types=["noisy_event"])
    # the write without delay runs at the loop's next turn, not ten seconds later
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    undo_id = result["undo"]["id"]
    assert on_disk_during_refresh[-1]["details"]["undo"]["id"] == undo_id  # the note, until logged
    saved = hass_storage[STORAGE_KEY]["data"]
    assert saved["running"] is None
    assert undo_id in saved["undo_meta"]


async def test_a_cut_in_the_last_refresh_still_logs_the_way_back(hass: HomeAssistant) -> None:
    """Cancelled after the deletion, during the refresh (an automation stopped while
    Home Assistant runs on): the entry with its Undo is logged, not lost."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    await _noisy(hass, 3)
    await coordinator.async_run_analysis()
    coordinator.store.data.filters = {"event_types": ["noisy_event"]}
    deleted = asyncio.Event()
    delete_events = database_mod.async_delete_events
    refresh = coordinator.async_refresh

    async def delete_then_mark(*args, **kwargs):
        result = await delete_events(*args, **kwargs)
        deleted.set()
        return result

    async def cut_after_the_deletion() -> None:
        if deleted.is_set():
            raise asyncio.CancelledError
        await refresh()

    with (
        patch.object(database_mod, "async_delete_events", delete_then_mark),
        patch.object(coordinator, "async_refresh", cut_after_the_deletion),
        pytest.raises(asyncio.CancelledError),
    ):
        await coordinator.cleanup.async_clean(["events"], event_types=["noisy_event"])
    assert deleted.is_set()
    last = coordinator.store.data.history[-1]
    assert last["action"] == "cleanup"
    assert last["details"]["failed"] == "CancelledError"
    assert last["details"]["undo"]["id"] in coordinator.store.data.undo_meta
    assert coordinator.store.data.running is None


async def test_every_change_of_the_analysis_is_written(hass: HomeAssistant) -> None:
    """Deleted entities and statistics leave the analysis file too, not only the memory:
    after a restart the old analysis would list them again (and the emergency path
    would count their space as freeable)."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    service = coordinator.cleanup
    store = coordinator.store
    store.data.analysis = {"entities": {"sensor.dead_a": {"rows": 1}}, "statistics": {}}
    sel = cleanup.Selection()
    sel.dead = [{"entity_id": "sensor.dead_a", "bytes": 10}]
    sel.unused = [{"statistic_id": "sensor.rssi", "kind": "noise", "bytes": 5}]
    with (
        patch.object(coordinator.dead, "disable"),
        patch.object(database, "async_purge_entities", AsyncMock(return_value=0)),
        patch.object(database, "async_clear_statistics", AsyncMock()),
        patch.object(database, "async_wait_idle", AsyncMock(return_value=True)),
        patch.object(coordinator, "async_sync_package", AsyncMock(return_value=True)),
    ):
        for step in (
            lambda: service._clean_dead(sel, {}, {}),  # noqa: SLF001
            lambda: service._clean_unused_statistics(sel, {}, {}, []),  # noqa: SLF001
        ):
            store._analysis()  # written: clean
            await step()
            assert store._analysis_dirty
    for change in (
        lambda: coordinator.drop_from_analysis(["sensor.x"]),
        lambda: coordinator.adjust_analysis({1: ["sensor.x"]}),
    ):
        store._analysis()
        change()
        assert store._analysis_dirty


async def test_the_undo_preview_names_event_types_a_rule_keeps_shorter(
    hass: HomeAssistant,
) -> None:
    """Restored events of a type with a rule in force go again with the nightly
    run: the Undo dialog names the type; without such a rule it names none."""
    entry = await setup_entry(hass, {"backup_before_delete": True})
    coordinator = entry.runtime_data
    await _noisy(hass, 4)
    await coordinator.async_run_analysis()
    coordinator.store.data.filters = {"event_types": ["noisy_event"]}
    result = await coordinator.cleanup.async_clean(["events"], event_types=["noisy_event"])
    undo_id = result["undo"]["id"]
    assert (await coordinator.undo.async_preview(undo_id))["events_go_again"] == []
    # a rule for the type, set after the cleanup: the Undo leaves it in force
    coordinator.store.data.event_retention["noisy_event"] = 1
    coordinator.store.data.event_retention["other_event"] = 3
    preview = await coordinator.undo.async_preview(undo_id)
    assert preview["events_go_again"] == ["noisy_event"]
    # a rule the Undo itself takes back does not count
    coordinator.undo_files.entry(undo_id)["details"].setdefault("revert", {})["event_retention"] = {
        "noisy_event": [None, 1]
    }
    assert (await coordinator.undo.async_preview(undo_id))["events_go_again"] == []
    # one it puts back does
    coordinator.undo_files.entry(undo_id)["details"]["revert"]["event_retention"] = {
        "noisy_event": [7, 1]
    }
    assert (await coordinator.undo.async_preview(undo_id))["events_go_again"] == ["noisy_event"]
    # also when the change had removed it and no rule is in force now
    coordinator.store.data.event_retention.pop("noisy_event")
    coordinator.undo_files.entry(undo_id)["details"]["revert"]["event_retention"] = {
        "noisy_event": [7, None]
    }
    assert (await coordinator.undo.async_preview(undo_id))["events_go_again"] == ["noisy_event"]


async def test_a_running_cleanup_is_named_for_a_page_loaded_meanwhile(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """Loaded again, the panel shows the steps; the end clears it, also after an error."""
    coordinator = (await setup_entry(hass)).runtime_data
    client = await hass_ws_client(hass)

    async def cleaning() -> dict | None:
        return (await _ws(client, {"type": f"{DOMAIN}/overview"}))["result"]["cleaning"]

    assert await cleaning() is None
    entered, release = asyncio.Event(), asyncio.Event()

    async def held(*_args, **_kwargs) -> None:  # noqa: ANN002, ANN003
        entered.set()
        await release.wait()
        raise HomeAssistantError("no")

    with patch.object(coordinator.cleanup, "async_select", held):
        run = asyncio.ensure_future(coordinator.cleanup.async_clean(["orphans"]))
        await entered.wait()
        now = await cleaning()
        assert now is not None
        assert now["targets"] == ["orphans"]
        release.set()
        with pytest.raises(HomeAssistantError):
            await run
    assert await cleaning() is None
    # the entry of the activity is there by then, and not older than the start
    assert coordinator.store.data.history[-1]["time"] >= now["since"]


async def test_what_undo_switches_back_is_on_disk_before_anything_goes(hass: HomeAssistant) -> None:
    """The list of disabled entities or statistics cannot be saved: no row is deleted."""
    coordinator = (await setup_entry(hass)).runtime_data
    service = coordinator.cleanup
    sel = cleanup.Selection()
    sel.dead = [{"entity_id": "sensor.dead_a", "bytes": 10}]
    sel.unused = [{"statistic_id": "sensor.rssi", "kind": "noise", "bytes": 5}]
    never = AsyncMock(side_effect=AssertionError("nothing may be deleted"))
    with (
        patch.object(coordinator.dead, "disable"),
        patch.object(database, "async_purge_entities", never),
        patch.object(database, "async_clear_statistics", never),
        full_disk(),
    ):
        for step in (
            service._clean_dead(sel, {}, {}),
            service._clean_unused_statistics(sel, {}, {}, []),
        ):
            with pytest.raises(HomeAssistantError, match="not_saved"):
                await step
