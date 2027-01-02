"""Undo files: export, restore, refusals and pruning."""

from __future__ import annotations

import asyncio
import copy
from datetime import timedelta
import gzip
import json
import os
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.recorder import get_instance, session_scope
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
    do_adhoc_statistics,
)
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from custom_components.storage_manager import (
    database,
    recorder_config,
    safety,
    undo,
)
from custom_components.storage_manager import undo_service as undo_service_mod
from custom_components.storage_manager.const import DOMAIN, HISTORY_MAX
from custom_components.storage_manager.recorder_tasks import async_run_on_recorder

from .conftest import setup_entry
from .helpers import (
    Q_STATES,
    Q_STATS,
    _delete,
    _query,
    _restore,
    _seed_undo,
    _snapshot,
    _ws,
    full_disk,
)

pytestmark = pytest.mark.usefixtures("prepared_hass")


async def _stat_count(hass: HomeAssistant, statistic_id: str, before: float | None = None) -> int:
    """Long-term rows of one statistic (only those starting before ``before``)."""

    def job(session) -> int:
        return int(
            session.execute(
                text(
                    "SELECT COUNT(*) FROM statistics s JOIN statistics_meta m "
                    "ON m.id = s.metadata_id WHERE m.statistic_id = :e AND s.start_ts < :b"
                ),
                # MySQL takes no infinity: a time far ahead instead
                {"e": statistic_id, "b": before if before is not None else 1e12},
            ).scalar()
        )

    return await database.async_read(hass, job)


async def _states(hass: HomeAssistant, entity_id: str) -> int:
    return len(await _query(hass, Q_STATES, entity_id))


async def _orphan(hass: HomeAssistant, entity_id: str) -> None:
    for value in ("1", "2"):
        hass.states.async_set(entity_id, value)
    await async_wait_recording_done(hass)
    hass.states.async_remove(entity_id)


async def test_roundtrip(hass: HomeAssistant) -> None:
    """States, statistics and events come back as they were; twice adds nothing."""
    await setup_entry(hass)
    await _seed_undo(hass)
    before = await _snapshot(hass)
    assert len(before[0]) == 3 and len(before[1]) == 4 and len(before[2]) == 3
    spec = undo.Spec(
        states={"sensor.gone": None}, statistics=["demo:import"], event_types=["noisy_event"]
    )
    assert await database.async_read(hass, lambda s: undo.count(s, spec)) == 10
    path = undo.path_for(hass.config.config_dir, undo.new_id())
    info = await database.async_read(hass, lambda s: undo.export(s, path, spec))
    assert info["rows"] == {"states": 3, "statistics": 4, "events": 3}
    assert info["bytes"] > 0

    await _delete(hass)
    assert await _snapshot(hass) == ([], [], [])
    result = await _restore(hass, path)
    assert result["added"] == {"states": 3, "statistics": 4, "events": 3}
    assert await _snapshot(hass) == before
    assert await _query(hass, Q_STATES, "sensor.keep") != []

    again = await _restore(hass, path)
    assert again["added"] == {"states": 0, "statistics": 0, "events": 0}
    assert again["skipped"] == {"states": 3, "statistics": 4, "events": 3}
    assert await _snapshot(hass) == before

    # the recorder keeps writing for the entity after its rows came back
    hass.states.async_set("sensor.gone", "4")
    await async_wait_recording_done(hass)
    assert len(await _query(hass, Q_STATES, "sensor.gone")) == 4


async def test_partial_states_and_values() -> None:
    """Binary and date values survive; the cutoff keeps newer rows out."""
    raw = b"\x01\x02"
    stamp = dt_util.utcnow()
    assert undo._decode(undo._encode(raw)) == raw
    assert undo._decode(undo._encode(stamp)) == stamp
    assert undo._decode({"x": 1}) == {"x": 1}
    spec = undo.Spec(states={"sensor.a": 5.0})
    assert not spec.empty()
    assert undo.Spec().empty()
    assert spec.as_dict()["entities"] == ["sensor.a"]


async def test_cutoff(hass: HomeAssistant) -> None:
    """Only rows older than the cutoff are saved."""
    await setup_entry(hass)
    hass.states.async_set("sensor.part", "old")
    await async_wait_recording_done(hass)
    cutoff = time.time()
    time.sleep(0.01)
    hass.states.async_set("sensor.part", "new")
    await async_wait_recording_done(hass)
    spec = undo.Spec(states={"sensor.part": cutoff})
    path = undo.path_for(hass.config.config_dir, undo.new_id())
    info = await database.async_read(hass, lambda s: undo.export(s, path, spec))
    assert info["rows"]["states"] == 1


async def test_refusals(hass: HomeAssistant, tmp_path) -> None:
    """Truncated, foreign-format and other-schema files are refused."""
    await setup_entry(hass)
    await _seed_undo(hass)
    spec = undo.Spec(states={"sensor.gone": None})
    path = undo.path_for(hass.config.config_dir, undo.new_id())
    await database.async_read(hass, lambda s: undo.export(s, path, spec))
    lines = gzip.decompress(path.read_bytes()).splitlines()

    def write(name: str, content: list[bytes]):
        target = tmp_path / name
        target.write_bytes(gzip.compress(b"\n".join(content) + b"\n"))
        return target

    with pytest.raises(undo.UndoError) as err:
        undo.read_header(write("cut.gz", lines[:-1]))
    assert err.value.reason == "incomplete"
    with pytest.raises(undo.UndoError) as err:
        undo.read_header(write("tail.gz", [*lines, lines[1]]))
    assert err.value.reason == "damaged"
    header = json.loads(lines[0])
    foreign = write("format.gz", [json.dumps({**header, "format": 99}).encode(), *lines[1:]])
    with pytest.raises(undo.UndoError) as err:
        undo.read_header(foreign)
    assert err.value.reason == "format"
    # an older schema with every needed column: restored, extra columns dropped
    old_rows = []
    for raw in lines[1:]:
        line = json.loads(raw)
        if line.get("t") == "state":
            line["r"]["column_of_the_past"] = 1
        old_rows.append(json.dumps(line).encode())
    other = write("schema.gz", [json.dumps({**header, "schema": 1}).encode(), *old_rows])
    info = undo.describe(other)
    assert (info["schema_ok"], info["schema_changed"], info["missing"]) == (True, True, [])
    await database.async_purge_entities(hass, ["sensor.gone"], 0)
    await async_wait_recording_done(hass)
    assert (await _restore(hass, other))["added"]["states"] == 3
    # a file without a column the restore needs is refused
    stripped = []
    for raw in lines[1:]:
        line = json.loads(raw)
        if line.get("t") == "state":
            line["r"].pop("last_updated_ts", None)
        stripped.append(json.dumps(line).encode())
    # a schema without the column: its header does not list it either
    old_header = {
        **header,
        "columns": {
            **header["columns"],
            "state": [c for c in header["columns"]["state"] if c != "last_updated_ts"],
        },
    }
    broken_columns = write("columns.gz", [json.dumps(old_header).encode(), *stripped])
    info = undo.describe(broken_columns)
    assert info["schema_ok"] is False
    assert info["missing"] == ["states.last_updated_ts"]
    with pytest.raises(HomeAssistantError, match="schema"):
        await _restore(hass, broken_columns)
    assert undo.missing_columns({"unknown": {"x"}}) == []
    broken = tmp_path / "broken.gz"
    broken.write_bytes(b"not gzip")
    with pytest.raises(undo.UndoError) as err:
        undo.read_header(broken)
    assert err.value.reason == "damaged"
    with pytest.raises(undo.UndoError) as err:
        undo.read_header(tmp_path / "missing.gz")
    assert err.value.reason == "missing"
    for bad in ("", "../x", "1/2", "ABC"):
        with pytest.raises(undo.UndoError):
            undo.path_for(hass.config.config_dir, bad)
    err = undo.UndoError("no_space", "12")
    assert str(err) == "no_space: 12"


def test_prune(tmp_path) -> None:
    """Old files and the oldest beyond the size limit go; others stay."""
    config = str(tmp_path)
    assert undo.prune(config) == []
    assert undo.existing(config) == set()
    folder = undo.undo_dir(config)
    folder.mkdir(parents=True)
    now = time.time()
    for name, age, size in (("1-a", 20, 10), ("2-b", 3, 600), ("3-c", 2, 600), ("4-d", 1, 10)):
        p = folder / f"{name}{undo.SUFFIX}"
        p.write_bytes(b"x" * size)
        os.utime(p, (now - age * 86400, now - age * 86400))
    tmp = folder / "x.tmp"
    tmp.write_bytes(b"x")
    os.utime(tmp, (now - 2 * 86400, now - 2 * 86400))
    removed = undo.prune(config, keep_days=14, max_bytes=1000)
    assert sorted(removed) == ["1-a", "2-b"]
    assert undo.existing(config) == {"3-c", "4-d"}
    assert not tmp.exists()


async def test_clean_with_undo(hass: HomeAssistant, hass_ws_client) -> None:
    """A cleanup writes the targeted backup instead of the full one; undo brings it back."""
    entry = await setup_entry(hass, {"backup_before_delete": True})
    coordinator = entry.runtime_data
    await _seed_undo(hass)
    hass.states.async_remove("sensor.gone")
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    before = await _query(hass, Q_STATES, "sensor.gone")
    assert "sensor.gone" in coordinator.findings.orphans()["entities"]

    preview = await coordinator.cleanup.async_preview(["orphans"], entity_ids=["sensor.gone"])
    assert preview["safety"]["backup"] == {"action": "undo", "fallback": True}
    assert preview["safety"]["space"]["undo"] > 0

    create = AsyncMock(side_effect=AssertionError("no full backup expected"))
    with patch.object(safety, "async_create_backup", create):
        result = await coordinator.cleanup.async_clean(["orphans"], entity_ids=["sensor.gone"])
    assert result["blocked"] is None
    assert result["backup"] is None
    undo_id = result["undo"]["id"]
    assert result["undo"]["rows"]["states"] >= 3
    await database.async_wait_idle(hass)
    await async_wait_recording_done(hass)
    assert await _query(hass, Q_STATES, "sensor.gone") == []
    assert await coordinator.undo_files.async_available() == [undo_id]
    assert coordinator.store.data.history[-1]["details"]["undo"]["id"] == undo_id

    client = await hass_ws_client(hass)
    overview = await _ws(client, {"type": f"{DOMAIN}/overview"})
    assert overview["result"]["undo_available"] == [undo_id]
    msg = await _ws(client, {"type": f"{DOMAIN}/undo_preview", "undo_id": undo_id})
    assert msg["result"]["rows"]["states"] >= 3
    assert msg["result"]["undone"] is None
    msg = await _ws(client, {"type": f"{DOMAIN}/undo_preview", "undo_id": "../etc"})
    assert not msg["success"]
    msg = await _ws(client, {"type": f"{DOMAIN}/undo_preview", "undo_id": "123-abc"})
    assert not msg["success"]
    assert msg["error"]["message"] == "undo_missing"

    total = coordinator.store.data.freed_total
    freed = coordinator.store.data.history[-1]["freed_bytes"]
    msg = await _ws(client, {"type": f"{DOMAIN}/undo", "undo_id": undo_id})
    assert msg["success"], msg
    assert coordinator.store.data.freed_total == max(total - freed, 0)
    # the sensor goes down with it: Home Assistant must not take that for a new count
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{DOMAIN}_freed_total")
    assert hass.states.get(entity_id).attributes["state_class"] == "total"
    assert msg["result"]["added"]["states"] >= 3
    await async_wait_recording_done(hass)
    assert await _query(hass, Q_STATES, "sensor.gone") == before
    assert coordinator.store.data.history[-1]["action"] == "undo"
    assert (await coordinator.undo.async_preview(undo_id))["undone"]


async def test_undo_reverts_side_effects(hass: HomeAssistant) -> None:
    """Undo enables dead entities again and switches statistics back on."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    reg = er.async_get(hass)
    reg.async_get_or_create("sensor", "test", "x", suggested_object_id="dead_x")
    hass.states.async_set("sensor.dead_x", "unavailable")
    await async_wait_recording_done(hass)
    coordinator.store.data.stats_off = ["sensor.noise"]
    coordinator.dead.disable(["sensor.dead_x"])
    path = undo.path_for(hass.config.config_dir, "1-ab")
    await database.async_read(
        hass, lambda s: undo.export(s, path, undo.Spec(states={"sensor.dead_x": None}))
    )
    coordinator.store.log(
        "cleanup",
        0,
        {
            "deleted": {"dead": ["sensor.dead_x"], "statistics_off": ["sensor.noise"]},
            "undo": {"id": "1-ab"},
        },
    )
    with patch.object(coordinator, "async_sync_package", AsyncMock(return_value=True)):
        result = await coordinator.undo.async_undo("1-ab")
    assert result["enabled"] == ["sensor.dead_x"]
    assert result["statistics_on"] == ["sensor.noise"]
    assert reg.async_get("sensor.dead_x").disabled_by is None
    assert coordinator.store.data.stats_off == []


async def test_undo_refused(hass: HomeAssistant) -> None:
    """Other schema, too little space or a running cleanup stop the undo."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    preview = {"schema_ok": False, "free": 10, "need": 1, "enable": [], "statistics_on": []}
    with (
        patch.object(coordinator.undo, "async_preview", AsyncMock(return_value=preview)),
        pytest.raises(HomeAssistantError, match="undo_schema"),
    ):
        await coordinator.undo.async_undo("1-a")
    preview = {**preview, "schema_ok": True, "free": 1, "need": 10}
    with (
        patch.object(coordinator.undo, "async_preview", AsyncMock(return_value=preview)),
        pytest.raises(HomeAssistantError, match="undo_no_space"),
    ):
        await coordinator.undo.async_undo("1-a")
    preview = {**preview, "free": 10, "need": 1}
    async with coordinator._lock:
        with (
            patch.object(coordinator.undo, "async_preview", AsyncMock(return_value=preview)),
            pytest.raises(HomeAssistantError, match="running"),
        ):
            await coordinator.undo.async_undo("1-a")


async def test_fallback_to_full_backup(hass: HomeAssistant) -> None:
    """Too many rows or no space: the full backup runs as before."""
    entry = await setup_entry(hass, {"backup_before_delete": True})
    coordinator = entry.runtime_data
    await _seed_undo(hass)
    hass.states.async_remove("sensor.gone")
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    backup = {"name": "Safety", "backup_id": "b1"}
    with (
        patch.object(undo, "MAX_ROWS", 0),
        patch.object(safety, "async_recent_backup", AsyncMock(return_value=None)),
        patch.object(safety, "async_create_backup", AsyncMock(return_value=backup)) as create,
        patch.object(database, "async_purge_entities", AsyncMock(return_value=0)),
    ):
        result = await coordinator.cleanup.async_clean(["orphans"], entity_ids=["sensor.gone"])
    create.assert_awaited_once()
    assert result["undo"] is None
    assert result["backup"] == backup

    # no space: blocked when the full backup is not possible either
    # the mocked purge left the rows; the analysis after the cleanup finds them again
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_run_analysis()
    with (
        patch("custom_components.storage_manager.undo_files.UNDO_SPACE_MARGIN", 1 << 60),
        patch.object(
            safety,
            "async_recent_backup",
            AsyncMock(side_effect=safety.SafetyError("backup_failed")),
        ),
        patch.object(database, "async_purge_entities", AsyncMock(return_value=0)) as purge,
    ):
        result = await coordinator.cleanup.async_clean(["orphans"], entity_ids=["sensor.gone"])
    assert result["blocked"]["reason"] == "backup_failed"
    purge.assert_not_awaited()

    # an unexpected error is logged and the backup is off: the preview promised
    # Undo, so nothing is deleted without it (before, the cleanup went on)
    coordinator.config_entry.runtime_data  # noqa: B018
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "backup_before_delete": False}
    )
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_run_analysis()
    with (
        patch.object(undo, "export", side_effect=RuntimeError("boom")),
        patch.object(database, "async_purge_entities", AsyncMock(return_value=0)) as purge,
    ):
        result = await coordinator.cleanup.async_clean(["orphans"], entity_ids=["sensor.gone"])
    assert result["blocked"] == {"reason": "undo_failed", "detail": "RuntimeError"}
    purge.assert_not_awaited()
    # going on without the copy is the person's choice: it deletes without Undo
    with (
        patch.object(undo, "export", side_effect=RuntimeError("boom")),
        patch.object(database, "async_purge_entities", AsyncMock(return_value=0)) as purge,
    ):
        result = await coordinator.cleanup.async_clean(
            ["orphans"], entity_ids=["sensor.gone"], skip_backup=True
        )
    assert result["blocked"] is None
    purge.assert_awaited()

    # a database no backup holds (a server): the fallback would protect nothing
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "backup_before_delete": True}
    )
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_run_analysis()
    create = AsyncMock()
    with (
        patch.object(undo, "export", side_effect=undo.UndoError("too_large", "1")),
        patch.object(database, "in_backup", return_value=False),
        patch.object(safety, "async_create_backup", create),
        patch.object(safety, "async_recent_backup", AsyncMock(return_value={"name": "x"})),
        patch.object(database, "async_purge_entities", AsyncMock(return_value=0)) as purge,
    ):
        plan = await coordinator.safety.async_safety_plan(delete_bytes=10, undo=True)
        result = await coordinator.cleanup.async_clean(["orphans"], entity_ids=["sensor.gone"])
    assert plan["backup"] == {"action": "undo", "fallback": False}
    assert result["blocked"] == {"reason": "backup_without_database", "detail": "too_large: 1"}
    purge.assert_not_awaited()
    create.assert_not_awaited()


async def test_targeted_backup_off_and_unsupported(hass: HomeAssistant) -> None:
    """Without the option, or for the global purge, the plan shows the full backup."""
    entry = await setup_entry(hass, {"backup_before_delete": True, "targeted_backup": False})
    coordinator = entry.runtime_data
    assert not coordinator.undo_files.planned(["orphans"])
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "targeted_backup": True}
    )
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    assert coordinator.undo_files.planned(["orphans", "events"])
    # outdated rows the nightly purge deletes anyway need no copy: the rest keeps Undo
    assert coordinator.undo_files.planned(["orphans", "purge"])
    assert not coordinator.undo_files.planned(["purge"])
    # with that purge off they need the full backup, and so does the selection
    assert not coordinator.undo_files.planned(["orphans", "purge"], purges_nightly=False)
    assert not coordinator.undo_files.planned([])
    # only orphaned statistics, even when other ids are passed in
    spec = await coordinator.undo.async_spec(["statistics"], None, ["demo:x"], None)
    assert spec.statistics == []
    assert await coordinator.undo_files.async_protect(undo.Spec(), 0, False, {}) is None


async def test_retention_now_with_undo(hass: HomeAssistant) -> None:
    """Shortening a history right away is saved too."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    hass.states.async_set("sensor.short", "1")
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    with (
        patch.object(database, "async_purge_entities", AsyncMock(return_value=0)),
        # the note is replaced by the entry, never cleared on its own before it
        patch.object(coordinator.store, "async_clear_running", AsyncMock()) as cleared,
    ):
        result = await coordinator.retention.async_apply_recorder_changes(
            retention={"sensor.short": "drop", "sensor.week": "7"}, purge_now=True
        )
    cleared.assert_not_awaited()
    assert coordinator.store.data.running is None
    assert result["undo"]["rows"]["states"] >= 1
    entry_log = coordinator.store.data.history[-1]
    assert entry_log["details"]["undo"]["id"] == result["undo"]["id"]


async def test_daily_prune(hass: HomeAssistant) -> None:
    """The daily run removes old undo files."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    folder = undo.undo_dir(hass.config.config_dir)
    folder.mkdir(parents=True)
    old = folder / f"1-a{undo.SUFFIX}"
    old.write_bytes(b"x")
    os.utime(old, (0, 0))
    await coordinator.undo_files.async_prune()
    assert not old.exists()
    await coordinator.undo_files.async_prune()


async def test_an_undo_that_left_rows_in_its_file_keeps_the_file(hass: HomeAssistant) -> None:
    """A statistic created anew kept its old rows out: the file stays no spare."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    for value in ("1", "2", "3"):
        hass.states.async_set("sensor.noisy", value)
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    result = await coordinator.retention.async_apply_recorder_changes(
        retention={"sensor.noisy": "drop"}
    )
    await async_wait_recording_done(hass)
    undo_id = result["undo"]["id"]
    partial = {"added": {"states": 3}, "skipped": {}, "recreated": ["sensor.noisy"]}
    with patch.object(undo, "restore", return_value=partial):
        await coordinator.undo.async_undo(undo_id)
    assert coordinator.undo_files.entry(undo_id)["details"]["partly"] is True
    assert undo_id not in coordinator.undo_files.undone_ids()


async def test_an_undo_that_fails_half_way_is_in_the_activity(hass: HomeAssistant) -> None:
    """Rows committed before the failure stay; the activity says it failed."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    hass.states.async_set("sensor.noisy", "1")
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    result = await coordinator.retention.async_apply_recorder_changes(
        retention={"sensor.noisy": "drop"}
    )
    await async_wait_recording_done(hass)
    with (
        patch.object(undo, "restore", side_effect=RuntimeError("disk")),
        pytest.raises(HomeAssistantError),
    ):
        await coordinator.undo.async_undo(result["undo"]["id"])
    last = coordinator.store.data.history[-1]
    assert last["action"] == "undo"
    assert "disk" in last["details"]["failed"]


async def test_undo_reverts_retention_tier(hass: HomeAssistant) -> None:
    """After undo the tier is back, so the next run keeps the restored rows."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    for value in ("1", "2", "3"):
        hass.states.async_set("sensor.noisy", value)
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    result = await coordinator.retention.async_apply_recorder_changes(
        retention={"sensor.noisy": "drop"}
    )
    await async_wait_recording_done(hass)
    assert await _states(hass, "sensor.noisy") == 0

    preview = await coordinator.undo.async_preview(result["undo"]["id"])
    assert preview["retention"] == {"sensor.noisy": "default"}
    # on a database server the rows grow there: here only the margin is needed
    with patch.object(database, "on_server", return_value=True):
        on_server = await coordinator.undo.async_preview(result["undo"]["id"])
    assert on_server["need"] < preview["need"]
    restored = await coordinator.undo.async_undo(result["undo"]["id"])
    await async_wait_recording_done(hass)
    assert restored["retention"] == {"sensor.noisy": "default"}
    assert "sensor.noisy" not in coordinator.store.data.retention
    assert await _states(hass, "sensor.noisy") == 3

    # the hourly run of "last hour only" leaves them alone now
    await coordinator.retention.async_run_retention(include_drop=True, include_daily=False)
    await async_wait_recording_done(hass)
    assert await _states(hass, "sensor.noisy") == 3


async def test_undo_reverts_exclusion_but_not_later_choices(hass: HomeAssistant) -> None:
    """Undo records the entity again; a tier the user changed since stays."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    for entity_id in ("sensor.a", "sensor.b"):
        hass.states.async_set(entity_id, "1")
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    coordinator.store.data.retention["sensor.b"] = "7"
    with patch.object(coordinator, "async_sync_package", AsyncMock(return_value=True)):
        result = await coordinator.retention.async_apply_recorder_changes(
            retention={"sensor.b": "drop"}, excluded={"sensor.a": True}
        )
        await async_wait_recording_done(hass)
        assert "sensor.a" in coordinator.store.data.excluded
        # the user picks another tier for sensor.b afterwards
        coordinator.store.data.retention["sensor.b"] = "3"
        preview = await coordinator.undo.async_preview(result["undo"]["id"])
        assert preview["include"] == ["sensor.a"]
        assert preview["retention"] == {}
        await coordinator.undo.async_undo(result["undo"]["id"])
    assert "sensor.a" not in coordinator.store.data.excluded
    assert coordinator.store.data.retention["sensor.b"] == "3"
    entry_log = next(
        e for e in reversed(coordinator.store.data.history) if e["action"] == "purge_entities"
    )
    assert entry_log["details"]["revert"]["retention"] == {"sensor.b": ["7", "drop"]}


async def test_undo_survives_a_long_history(hass: HomeAssistant) -> None:
    """After the history rolled over, Undo still sets the retention back."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    for value in ("1", "2", "3"):
        hass.states.async_set("sensor.noisy", value)
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    result = await coordinator.retention.async_apply_recorder_changes(
        retention={"sensor.noisy": "drop"}
    )
    await async_wait_recording_done(hass)
    undo_id = result["undo"]["id"]
    for n in range(HISTORY_MAX + 10):
        coordinator.store.log("statistics_retention", 0, {"n": n})
    assert all((h.get("details") or {}).get("undo") is None for h in coordinator.store.data.history)
    # as after a restart: the history and the kept entry are separate objects
    coordinator.store.data.undo_meta[undo_id] = copy.deepcopy(
        coordinator.store.data.undo_meta[undo_id]
    )
    preview = await coordinator.undo.async_preview(undo_id)
    assert preview["retention"] == {"sensor.noisy": "default"}
    await coordinator.undo.async_undo(undo_id)
    await async_wait_recording_done(hass)
    assert "sensor.noisy" not in coordinator.store.data.retention
    assert coordinator.store.data.undo_meta[undo_id]["details"]["undone"]

    # the store keeps it across a reload
    data = coordinator.store.data.as_dict()
    again = type(coordinator.store.data).from_dict(data)
    assert undo_id in again.undo_meta
    assert type(coordinator.store.data).from_dict({"undo_meta": "x"}).undo_meta == {}

    # when the file is gone, so is what Undo knew about it
    with patch("custom_components.storage_manager.undo_service.undo.existing", return_value=[]):
        await coordinator.undo_files.async_prune()
    assert coordinator.store.data.undo_meta == {}


async def test_history_copy_is_marked_undone(hass: HomeAssistant) -> None:
    """The history line of a cleanup shows it was undone, also after a restart."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    await _orphan(hass, "sensor.gone")
    await coordinator.async_run_analysis()
    result = await coordinator.cleanup.async_clean(["orphans"])
    undo_id = result["undo"]["id"]
    meta = coordinator.store.data.undo_meta
    meta[undo_id] = copy.deepcopy(meta[undo_id])
    await coordinator.undo.async_undo(undo_id)
    logged = next(
        h
        for h in coordinator.store.data.history
        if isinstance((h.get("details") or {}).get("undo"), dict)
    )
    assert logged["details"]["undone"] == meta[undo_id]["details"]["undone"]


async def test_export_in_short_sessions(hass: HomeAssistant) -> None:
    """The export through one session per query writes the same rows."""
    from custom_components.storage_manager import undo

    from .helpers import _seed_undo

    await setup_entry(hass)
    await _seed_undo(hass)
    spec = undo.Spec(
        states={"sensor.gone": None}, statistics=["demo:import"], event_types=["noisy_event"]
    )
    one = undo.path_for(hass.config.config_dir, undo.new_id())
    many = undo.path_for(hass.config.config_dir, undo.new_id())
    a = await database.async_read(hass, lambda s: undo.export(s, one, spec))
    b = await database.async_read_short(hass, lambda s: undo.export(s, many, spec))
    assert a["rows"] == b["rows"] == {"states": 3, "statistics": 4, "events": 3}
    rows = await database.async_read_short(
        hass, lambda s: s.execute(database.text("SELECT 1 AS one")).mappings().all()
    )
    assert rows[0]["one"] == 1


async def test_undo_finds_an_entry_from_before_13(hass: HomeAssistant) -> None:
    """Files written by 1.2 have no separate entry: the history is used."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    old = {"action": "cleanup", "details": {"undo": {"id": "1-abc"}}}
    coordinator.store.data.history = [old, {"action": "cleanup", "details": {}}]
    coordinator.store.data.undo_meta = {}
    assert coordinator.undo_files.entry("1-abc") is old
    assert coordinator.undo_files.entry("2-def") is None


async def test_undo_export_space_on_a_server(hass: HomeAssistant) -> None:
    """The undo file needs room here; the deletion's work space does not."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.data["disk"]["free"] = 300 * 1024 * 1024  # 300 MB
    spec = SimpleNamespace()
    with (
        patch.object(database, "on_server", return_value=False),
        pytest.raises(Exception, match="no_space"),
    ):
        await coordinator.undo_files._async_export(spec, 1024)
    with (
        patch.object(database, "on_server", return_value=True),
        patch.object(database, "async_read", AsyncMock(return_value=10**9)),
        pytest.raises(Exception, match="too_many"),
    ):
        # past the space check: the row count is the next step
        await coordinator.undo_files._async_export(spec, 1024)


async def test_undo_files_leave_nulls_out_and_format_1_still_restores(hass: HomeAssistant) -> None:
    """Format 2 leaves NULL columns out; a format 1 file with them restores the same."""
    import gzip  # noqa: PLC0415
    import json  # noqa: PLC0415

    from custom_components.storage_manager import undo  # noqa: PLC0415

    from .helpers import _delete, _restore, _seed_undo, _snapshot  # noqa: PLC0415

    await setup_entry(hass)
    await _seed_undo(hass)
    before = await _snapshot(hass)
    spec = undo.Spec(
        states={"sensor.gone": None}, statistics=["demo:import"], event_types=["noisy_event"]
    )
    path = undo.path_for(hass.config.config_dir, undo.new_id())
    await database.async_read(hass, lambda s: undo.export(s, path, spec))
    with gzip.open(path) as handle:
        lines = [json.loads(x) for x in handle.read().splitlines()]
    assert lines[0]["format"] == 2
    rows = [x["r"] for x in lines if x.get("t") == "state"]
    assert rows and all(None not in r.values() for r in rows)

    # the same file as 1.4 wrote it: format 1, every column, NULLs included
    from homeassistant.components.recorder.db_schema import States  # noqa: PLC0415

    states = States.__table__
    old = []
    for x in lines:
        if x.get("kind") == "header":
            x = {**x, "format": 1}
        elif x.get("t") == "state":
            full = {c.name: None for c in states.c if c.name not in ("state_id", "metadata_id")}
            x = {**x, "r": {**full, **x["r"]}}
        old.append(json.dumps(x).encode())
    path_1 = path.with_name("format1.undo.ndjson.gz")
    with gzip.open(path_1, "wb") as out:
        out.write(b"\n".join(old) + b"\n")

    await _delete(hass)
    result = await _restore(hass, path_1)
    assert result["added"] == {"states": 3, "statistics": 4, "events": 3}
    assert await _snapshot(hass) == before
    await _delete(hass)
    result = await _restore(hass, path)
    assert result["added"] == {"states": 3, "statistics": 4, "events": 3}
    assert await _snapshot(hass) == before


async def test_restore_keeps_defaults_of_columns_the_file_did_not_know(hass: HomeAssistant) -> None:
    """A column added after the export gets its default, not NULL (statistics_meta.mean_type)."""
    import gzip  # noqa: PLC0415
    import json  # noqa: PLC0415

    from custom_components.storage_manager import undo  # noqa: PLC0415

    from .helpers import Q_STATS, _query, _restore, _seed_undo  # noqa: PLC0415

    await setup_entry(hass)
    await _seed_undo(hass)
    spec = undo.Spec(statistics=["demo:import"])
    path = undo.path_for(hass.config.config_dir, undo.new_id())
    await database.async_read(hass, lambda s: undo.export(s, path, spec))
    with gzip.open(path) as handle:
        lines = [json.loads(x) for x in handle.read().splitlines()]
    header = lines[0]
    assert "mean_type" in header["columns"]["smeta"]

    # the same file from a schema before mean_type existed (NOT NULL, default 0)
    older = []
    for x in lines:
        if x.get("kind") == "header":
            x = {
                **x,
                "columns": {
                    **x["columns"],
                    "smeta": [c for c in x["columns"]["smeta"] if c != "mean_type"],
                },
            }
        elif x.get("t") == "smeta":
            x = {**x, "r": {k: v for k, v in x["r"].items() if k != "mean_type"}}
        older.append(json.dumps(x).encode())
    old_path = path.with_name("older.undo.ndjson.gz")
    with gzip.open(old_path, "wb") as out:
        out.write(b"\n".join(older) + b"\n")

    await database.async_clear_statistics(hass, ["demo:import"])
    await database.async_wait_idle(hass)
    await async_wait_recording_done(hass)
    result = await _restore(hass, old_path)
    assert result["added"]["statistics"] == 4
    assert len(await _query(hass, Q_STATS, "demo:import")) == 4


async def test_format_2_lists_key_columns_even_when_all_null(hass: HomeAssistant, tmp_path) -> None:
    """The header, not the rows, says which columns a format 2 file has."""
    import gzip  # noqa: PLC0415
    import json  # noqa: PLC0415

    from custom_components.storage_manager import undo  # noqa: PLC0415

    from .helpers import _seed_undo  # noqa: PLC0415

    await setup_entry(hass)
    await _seed_undo(hass)
    spec = undo.Spec(event_types=["noisy_event"])
    path = undo.path_for(hass.config.config_dir, undo.new_id())
    await database.async_read(hass, lambda s: undo.export(s, path, spec))
    with gzip.open(path) as handle:
        lines = [json.loads(x) for x in handle.read().splitlines()]
    # every event row without time_fired_ts, as if it had been NULL in all of them
    rows = [
        {**x, "r": {k: v for k, v in x["r"].items() if k != "time_fired_ts"}}
        if x.get("t") == "event"
        else x
        for x in lines
    ]

    def write(name: str, content: list[dict]) -> object:
        target = tmp_path / name
        with gzip.open(target, "wb") as out:
            out.write(b"\n".join(json.dumps(x).encode() for x in content) + b"\n")
        return target

    assert undo.describe(write("v2.gz", rows))["schema_ok"] is True
    # format 1 has no list: the rows are all there is, and the key is missing
    v1 = [{k: v for k, v in rows[0].items() if k != "columns"} | {"format": 1}, *rows[1:]]
    assert undo.describe(write("v1.gz", v1))["missing"] == ["events.time_fired_ts"]


def test_prune_reads_each_file_once(tmp_path, monkeypatch) -> None:
    """prune looks at each undo file once (one lstat), not up to five times."""
    folder = undo.undo_dir(str(tmp_path))
    folder.mkdir(parents=True)
    now = time.time()
    for name, age in (("1-a", 20), ("2-b", 1)):
        p = folder / f"{name}{undo.SUFFIX}"
        p.write_bytes(b"x")
        os.utime(p, (now - age * 86400, now - age * 86400))
    link = folder / f"3-link{undo.SUFFIX}"
    link.symlink_to(folder / f"2-b{undo.SUFFIX}")
    calls: dict[str, int] = {}
    real_stat, real_lstat = os.stat, os.lstat

    def count(real):
        def wrapper(path, *args, **kwargs):
            name = os.fspath(path)
            if name.endswith(undo.SUFFIX):
                calls[name] = calls.get(name, 0) + 1
            return real(path, *args, **kwargs)

        return wrapper

    monkeypatch.setattr(os, "stat", count(real_stat))
    monkeypatch.setattr(os, "lstat", count(real_lstat))
    assert undo.prune(str(tmp_path), keep_days=14) == ["1-a"]
    assert calls and max(calls.values()) == 1
    assert link.is_symlink() and (folder / f"2-b{undo.SUFFIX}").exists()


async def test_undo_after_a_rename_restores_under_the_new_id(hass: HomeAssistant) -> None:
    """Rows and settings come back under the id the entity has now, not the old one."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    reg = er.async_get(hass)
    reg.async_get_or_create("sensor", "demo", "r1", suggested_object_id="before")
    for value in ("1", "2", "3"):
        hass.states.async_set("sensor.before", value)
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    result = await coordinator.retention.async_apply_recorder_changes(
        retention={"sensor.before": "drop"}
    )
    await async_wait_recording_done(hass)
    assert await _states(hass, "sensor.before") == 0
    reg.async_update_entity("sensor.before", new_entity_id="sensor.after")
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)
    assert [r[:2] for r in coordinator.store.data.renamed] == [["sensor.before", "sensor.after"]]
    assert coordinator.store.data.retention == {"sensor.after": "drop"}

    preview = await coordinator.undo.async_preview(result["undo"]["id"])
    assert preview["retention"] == {"sensor.after": "default"}
    await coordinator.undo.async_undo(result["undo"]["id"])
    await async_wait_recording_done(hass)
    assert await _states(hass, "sensor.after") == 3
    assert await _states(hass, "sensor.before") == 0
    assert coordinator.store.data.retention == {}


def test_follow_takes_only_renames_after_the_file() -> None:
    """Chains are followed in order, renamed back and forth too; older renames do not count."""
    renames = [["a", "b", 10.0], ["b", "c", 20.0]]
    assert undo.follow(renames, "a", 5.0) == "c"
    assert undo.follow(renames, "a", 15.0) == "a"
    assert undo.follow(renames, "b", 15.0) == "c"
    # renamed back: rows of either time land where the entity is now
    back = [["a", "b", 10.0], ["b", "a", 20.0]]
    assert undo.follow(back, "a", 5.0) == "a"
    assert undo.follow(back, "b", 15.0) == "a"
    assert undo.follow(None, "a") == "a"


async def test_undo_after_a_rename_to_make_room_restores_the_right_entity(
    hass: HomeAssistant,
) -> None:
    """An old sensor renamed out of the way, a new one given its id: Undo of the new one's
    rows goes to the new one, not to the old sensor."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    reg = er.async_get(hass)
    old = reg.async_get_or_create("sensor", "demo", "old", suggested_object_id="a")
    new = reg.async_get_or_create("sensor", "demo", "new", suggested_object_id="x")
    reg.async_update_entity(old.entity_id, new_entity_id="sensor.a_old")
    await hass.async_block_till_done()
    reg.async_update_entity(new.entity_id, new_entity_id="sensor.a")
    await hass.async_block_till_done()
    for value in ("1", "2", "3"):
        hass.states.async_set("sensor.a", value)
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    result = await coordinator.retention.async_apply_recorder_changes(
        retention={"sensor.a": "drop"}
    )
    await async_wait_recording_done(hass)
    assert await _states(hass, "sensor.a") == 0
    await coordinator.undo.async_undo(result["undo"]["id"])
    await async_wait_recording_done(hass)
    assert await _states(hass, "sensor.a") == 3
    assert await _states(hass, "sensor.a_old") == 0
    assert coordinator.store.data.retention == {}


async def test_rows_that_share_a_time_all_come_back(hass: HomeAssistant) -> None:
    """Two events of one type at the same moment are two rows, not a duplicate; only rows
    that are already back are skipped."""
    await setup_entry(hass)
    await _seed_undo(hass)

    def same_time() -> None:
        with session_scope(hass=hass) as session:
            session.execute(text("UPDATE events SET time_fired_ts = 1000.0"))

    await get_instance(hass).async_add_executor_job(same_time)
    spec = undo.Spec(event_types=["noisy_event"])
    path = undo.path_for(hass.config.config_dir, undo.new_id())
    await database.async_read(hass, lambda s: undo.export(s, path, spec))
    await database.async_delete_events(hass, ["noisy_event"])
    await async_wait_recording_done(hass)
    result = await _restore(hass, path)
    assert result["added"]["events"] == 3
    again = await _restore(hass, path)
    assert again["added"]["events"] == 0


async def test_a_statistic_created_anew_since_is_not_mixed_with_old_rows(
    hass: HomeAssistant,
) -> None:
    """Deleted, then created again from 0 by its integration: the old rows stay in the file
    rather than running ahead of the new sum."""
    await setup_entry(hass)
    await _seed_undo(hass)
    spec = undo.Spec(statistics=["demo:import"])
    path = undo.path_for(hass.config.config_dir, undo.new_id())
    await database.async_read(hass, lambda s: undo.export(s, path, spec))
    await database.async_clear_statistics(hass, ["demo:import"])
    await async_wait_recording_done(hass)
    # the integration writes its statistic again, under a new metadata id, from 0
    await _seed_undo(hass)
    rows_before = await _query(hass, Q_STATS, "demo:import")
    result = await _restore(hass, path)
    assert result["added"]["statistics"] == 0
    assert result["recreated"] == ["demo:import"]
    assert await _query(hass, Q_STATS, "demo:import") == rows_before


async def test_an_undo_file_too_large_for_the_limit_falls_back_to_the_full_backup(
    hass: HomeAssistant,
) -> None:
    """A file larger than all Undo files may be is not kept for a deletion it cannot undo."""
    entry = await setup_entry(hass, {"targeted_backup": True, "backup_before_delete": True})
    coordinator = entry.runtime_data
    await _seed_undo(hass)
    spec = undo.Spec(states={"sensor.gone": None})
    with (
        patch.object(undo, "MAX_TOTAL_BYTES", 10),
        patch.object(safety, "async_recent_backup", AsyncMock(return_value={"name": "Full"})),
    ):
        chain: dict = {}
        info = await coordinator.undo_files.async_protect(spec, 0, False, chain)
    assert info is None
    assert chain["backup"] == {"name": "Full"}
    assert not list(undo.undo_dir(hass.config.config_dir).glob(f"*{undo.SUFFIX}"))


async def test_a_new_undo_file_never_pushes_out_one_inside_its_days(hass: HomeAssistant) -> None:
    """Room for a new file only by pruning an earlier change's file: the full backup instead.

    Before, the earlier change lost its only way back without a word.
    """
    entry = await setup_entry(hass, {"targeted_backup": True, "backup_before_delete": True})
    coordinator = entry.runtime_data
    await _seed_undo(hass)
    folder = undo.undo_dir(hass.config.config_dir)
    folder.mkdir(parents=True, exist_ok=True)
    earlier = folder / f"1000-aa{undo.SUFFIX}"
    earlier.write_bytes(b"x" * 10**6)
    spec = undo.Spec(states={"sensor.gone": None})
    with (
        # the new file alone fits, both together do not
        patch.object(undo, "MAX_TOTAL_BYTES", 10**6 + 100),
        patch.object(safety, "async_recent_backup", AsyncMock(return_value={"name": "Full"})),
    ):
        chain: dict = {}
        info = await coordinator.undo_files.async_protect(spec, 0, False, chain)
    assert info is None
    assert chain["backup"] == {"name": "Full"}
    assert earlier.exists()
    assert [p.name for p in folder.glob(f"*{undo.SUFFIX}")] == [earlier.name]


async def test_a_file_of_a_change_already_undone_makes_room(hass: HomeAssistant) -> None:
    """An undone change needs its file no more: it goes for the new one.

    Before, it counted as kept: the new deletion fell back to the full backup.
    """
    entry = await setup_entry(hass, {"targeted_backup": True, "backup_before_delete": True})
    coordinator = entry.runtime_data
    await _seed_undo(hass)
    folder = undo.undo_dir(hass.config.config_dir)
    folder.mkdir(parents=True, exist_ok=True)
    earlier = folder / f"1000-aa{undo.SUFFIX}"
    earlier.write_bytes(b"x" * 10**6)
    coordinator.store.data.undo_meta["1000-aa"] = {"details": {"undone": "2026-12-01T00:00:00"}}
    # an older file of a change still inside its days: it must stay
    live = folder / f"900-bb{undo.SUFFIX}"
    live.write_bytes(b"y" * 1000)
    os.utime(live, (time.time() - 3600, time.time() - 3600))
    spec = undo.Spec(states={"sensor.gone": None})
    with patch.object(undo, "MAX_TOTAL_BYTES", 10**6 + 1100):  # not all three
        info = await coordinator.undo_files.async_protect(spec, 0, False, {})
    assert info is not None and info["bytes"] > 10
    assert not earlier.exists()
    assert live.exists()
    # undone only in part (a statistic created anew kept its old rows out):
    # its file keeps its days
    coordinator.store.data.undo_meta["1000-aa"]["details"]["partly"] = True
    assert "1000-aa" not in coordinator.undo_files.undone_ids()


def test_prune_never_takes_the_file_just_written(tmp_path) -> None:
    """The newest file stays even alone above the limit; older ones go first."""
    folder = undo.undo_dir(str(tmp_path))
    folder.mkdir(parents=True)
    for name, size in (("old", 50), ("new", 80)):
        (folder / f"{name}{undo.SUFFIX}").write_bytes(b"x" * size)
    os.utime(folder / f"old{undo.SUFFIX}", (time.time() - 100, time.time() - 100))
    assert undo.prune(str(tmp_path), max_bytes=60, keep="new") == ["old"]
    assert (folder / f"new{undo.SUFFIX}").exists()


async def test_undo_of_a_switched_off_statistic_that_is_compiled_again(
    hass: HomeAssistant, tmp_path
) -> None:
    """Switched off (noise): the sensor compiles again until the restart; Undo adds the old rows.

    Before, the statistic counted as "created anew by someone else": Undo
    skipped every old row, and the entry still counted as undone.
    """
    await async_setup_component(hass, "sensor", {})
    entry = await setup_entry(hass, {"targeted_backup": True, "backup_before_delete": True})
    coordinator = entry.runtime_data
    coordinator.packages = recorder_config.PackagesInfo(
        mode="include_dir_named",
        directory=tmp_path / "packages",
        file=tmp_path / "packages" / "storage_manager.yaml",
    )
    sid = "sensor.kitchen_rssi"
    attrs = {"state_class": "measurement", "unit_of_measurement": "dBm"}
    hour = dt_util.utcnow().replace(minute=0, second=0, microsecond=0) - timedelta(days=3)
    async_import_statistics(
        hass,
        {
            "has_mean": True,
            "mean_type": StatisticMeanType.ARITHMETIC,
            "has_sum": False,
            "name": None,
            "source": "recorder",
            "statistic_id": sid,
            "unit_of_measurement": "dBm",
            "unit_class": None,
        },
        [
            {"start": hour + timedelta(hours=h), "mean": -60.0, "min": -61.0, "max": -59.0}
            for h in range(24)
        ],
    )
    await async_wait_recording_done(hass)
    # as the sensor compiled them: each hour when it was over, not all at once

    def compiled(instance) -> None:
        database.run_write(
            instance,
            lambda s: s.execute(text("UPDATE statistics SET created_ts = start_ts + 3610")),
        )

    assert await async_run_on_recorder(hass, compiled)
    hass.states.async_set(sid, "-60", attrs)
    await async_wait_recording_done(hass)
    assert await _stat_count(hass, sid) == 24

    coordinator.store.data.analysis = {
        "generated_at": time.time(),
        "entities": {
            sid: {"rows": 100, "rows_24h": 50, "est_bytes": 1000, "est_state_bytes": 1000}
        },
        "statistics": {
            sid: {"source": "recorder", "rows": 24, "est_bytes": 4000, "last": time.time()}
        },
    }
    with (
        patch.object(coordinator.usage, "async_get", AsyncMock(return_value={})),
        patch("custom_components.storage_manager.advisor.statistics_noise", return_value="noise"),
        patch.object(safety, "async_create_backup", AsyncMock(side_effect=AssertionError)),
    ):
        preview = await coordinator.cleanup.async_preview(
            ["unused_statistics"], statistic_ids=[sid]
        )
        result = await coordinator.cleanup.async_clean(
            ["unused_statistics"], plan_id=preview["plan_id"]
        )
    undo_id = result["undo"]["id"]
    await database.async_wait_idle(hass)
    assert await _stat_count(hass, sid) == 0

    # until the restart the sensor keeps its state_class and compiles again
    hass.states.async_set(sid, "-70", attrs)
    await async_wait_recording_done(hass)
    start = dt_util.utcnow().replace(second=0, microsecond=0)
    do_adhoc_statistics(hass, start=start - timedelta(minutes=start.minute % 5), period="5minute")
    await async_wait_recording_done(hass)

    with patch.object(coordinator, "async_sync_package", AsyncMock(return_value=True)):
        undone = await coordinator.undo.async_undo(undo_id)
    assert undone["recreated"] == []
    assert undone["added"]["statistics"] == 24
    # the old rows only: in the last minutes of an hour the compile above
    # also writes the hour that ends (this made the test fail at :55-:59)
    assert await _stat_count(hass, sid, before=dt_util.utcnow().timestamp() - 86400) == 24


async def test_undo_waits_for_a_purge_still_running(hass: HomeAssistant) -> None:
    """A purge that outlasted its wait re-queues itself with the old cut-off: Undo
    first lets it finish, so the rows it puts back stay (before, all were lost)."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    for i in range(600):
        hass.states.async_set("sensor.noisy", str(i))
    await async_wait_recording_done(hass)
    before = len(await _query(hass, Q_STATES, "sensor.noisy"))
    await coordinator.async_run_analysis()
    # many small purge batches, each slow as on a large database (longer than the
    # wait's poll: the next batch is already running when the queue is looked at),
    # and no wait for them
    get_instance(hass).max_bind_vars = 20
    from homeassistant.components.recorder import purge as recorder_purge

    real = recorder_purge.purge_entity_data

    def slow(*args, **kwargs):
        time.sleep(0.3)
        return real(*args, **kwargs)

    with (
        patch.object(recorder_purge, "purge_entity_data", slow),
        patch.object(database, "PURGE_WAIT_TIMEOUT", 0),
    ):
        result = await coordinator.retention.async_apply_recorder_changes(
            retention={"sensor.noisy": "drop"}
        )
        assert result.get("rows_left")
        await coordinator.undo.async_undo(result["undo"]["id"])
    await database.async_wait_idle(hass)
    await async_wait_recording_done(hass)
    assert len(await _query(hass, Q_STATES, "sensor.noisy")) == before


async def test_undo_refuses_while_the_recorder_stays_busy(hass: HomeAssistant) -> None:
    """When the purge does not end in time, Undo changes nothing and says why."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    for i in range(5):
        hass.states.async_set("sensor.noisy", str(i))
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    result = await coordinator.retention.async_apply_recorder_changes(
        retention={"sensor.noisy": "drop"}
    )
    undo_id = result["undo"]["id"]
    with (
        patch.object(database, "async_wait_idle", AsyncMock(return_value=False)),
        pytest.raises(HomeAssistantError, match="undo_purge_running"),
    ):
        await coordinator.undo.async_undo(undo_id)
    assert coordinator.store.data.running is None
    assert not coordinator.undo_files.entry(undo_id)["details"].get("undone")


async def test_a_reload_waits_for_the_whole_undo(hass: HomeAssistant) -> None:
    """The reverts, the undone mark and the entry run under the lock: an unload
    waits for them, so nothing of the Undo is lost to the closed store."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    for i in range(3):
        hass.states.async_set("sensor.noisy", str(i))
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    result = await coordinator.retention.async_apply_recorder_changes(
        retention={"sensor.noisy": "drop"}
    )
    undo_id = result["undo"]["id"]
    held = asyncio.Event()
    go_on = asyncio.Event()
    sync = coordinator.async_sync_package

    async def slow_sync(*args):
        held.set()
        await go_on.wait()
        return await sync(*args)

    with patch.object(coordinator, "async_sync_package", slow_sync):
        undoing = asyncio.ensure_future(coordinator.undo.async_undo(undo_id))
        try:
            await asyncio.wait_for(held.wait(), 10)
            unloading = asyncio.ensure_future(coordinator.async_finish_changes())
            for _ in range(5):
                await asyncio.sleep(0)
            assert not unloading.done()  # the unload waits for the Undo's tail
            go_on.set()
            await undoing
            await unloading
        finally:
            go_on.set()
    assert coordinator.undo_files.entry(undo_id)["details"]["undone"]
    assert coordinator.store.data.history[-1]["action"] == "undo"
    assert coordinator.store.data.running is None
    coordinator.reopen_changes()


async def _dropped(hass: HomeAssistant, options: dict | None = None):
    """sensor.noisy with three rows, set to "last hour only": its Undo id."""
    entry = await setup_entry(hass, {"targeted_backup": True, **(options or {})})
    coordinator = entry.runtime_data
    for i in range(3):
        hass.states.async_set("sensor.noisy", str(i))
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    result = await coordinator.retention.async_apply_recorder_changes(
        retention={"sensor.noisy": "drop"}
    )
    return entry, result["undo"]["id"]


async def test_the_undo_entry_is_on_disk_when_undo_returns(
    hass: HomeAssistant, hass_storage
) -> None:
    """The entry has no Undo of its own (a save ten seconds later): saved at once,
    or a crash meanwhile logs a false "interrupted" and loses the undone mark."""
    from custom_components.storage_manager.const import STORAGE_KEY

    entry, undo_id = await _dropped(hass)
    coordinator = entry.runtime_data
    with patch.object(coordinator, "schedule_reanalysis"):
        await coordinator.undo.async_undo(undo_id)
    saved = hass_storage[STORAGE_KEY]["data"]
    assert saved["running"] is None
    assert saved["history"][-1]["action"] == "undo"
    assert saved["undo_meta"][undo_id]["details"]["undone"]


async def test_a_failed_restore_clears_its_note_and_says_so(
    hass: HomeAssistant, hass_storage
) -> None:
    """The restore raises: no "running" note left for the next start, a failed entry."""
    from custom_components.storage_manager.const import STORAGE_KEY

    entry, undo_id = await _dropped(hass)
    coordinator = entry.runtime_data
    with (
        patch.object(undo, "restore", side_effect=RuntimeError("disk gone")),
        pytest.raises(HomeAssistantError),
    ):
        await coordinator.undo.async_undo(undo_id)
    saved = hass_storage[STORAGE_KEY]["data"]
    assert saved["running"] is None
    assert saved["history"][-1]["action"] == "undo"
    assert "disk gone" in saved["history"][-1]["details"]["failed"]
    assert not coordinator.undo_files.entry(undo_id)["details"].get("undone")


async def test_a_failing_tail_leaves_an_entry_and_no_note(
    hass: HomeAssistant, hass_storage
) -> None:
    """The rows are back, putting a setting back fails (the package file, say):
    said in the activity, no stale "running" note; a second Undo finishes it."""
    from custom_components.storage_manager.const import STORAGE_KEY

    entry, undo_id = await _dropped(hass)
    coordinator = entry.runtime_data
    with (
        patch.object(coordinator, "async_sync_package", AsyncMock(side_effect=OSError("full"))),
        pytest.raises(OSError),
    ):
        await coordinator.undo.async_undo(undo_id)
    saved = hass_storage[STORAGE_KEY]["data"]
    assert saved["running"] is None
    assert saved["history"][-1]["action"] == "undo"
    assert saved["history"][-1]["details"]["failed"] == "full"
    assert len(await _query(hass, Q_STATES, "sensor.noisy")) >= 3
    with patch.object(coordinator, "schedule_reanalysis"):
        await coordinator.undo.async_undo(undo_id)
    assert coordinator.undo_files.entry(undo_id)["details"]["undone"]
    assert coordinator.rules.tier_of("sensor.noisy") != "drop"


async def test_an_undo_cut_by_a_stop_gets_its_settings_back_at_the_start(
    hass: HomeAssistant,
) -> None:
    """Home Assistant stops after the restore committed, before the tail ran:
    at the next start the tier is put back before any run, so the hourly run
    does not delete the rows again. The activity keeps no copy of the settings."""
    entry, undo_id = await _dropped(hass)
    coordinator = entry.runtime_data
    with (
        patch.object(
            coordinator.undo, "_async_revert_rest", AsyncMock(side_effect=asyncio.CancelledError)
        ),
        pytest.raises(asyncio.CancelledError),
    ):
        await coordinator.undo.async_undo(undo_id)
    rows = len(await _query(hass, Q_STATES, "sensor.noisy"))
    assert rows >= 3
    assert coordinator.rules.tier_of("sensor.noisy") == "drop"
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    started = entry.runtime_data
    assert started is not coordinator
    assert started.rules.tier_of("sensor.noisy") != "drop"
    cut = started.store.data.history[-1]
    assert cut["action"] == "interrupted"
    assert cut["details"]["interrupted_action"] == "undo"
    assert "reverts" not in cut["details"]
    await started.retention.async_run_retention(include_drop=True, include_daily=False)
    assert len(await _query(hass, Q_STATES, "sensor.noisy")) == rows
    # not marked undone: doing it again is safe and finishes it
    assert not started.undo_files.entry(undo_id)["details"].get("undone")


async def test_a_stop_late_in_the_tail_keeps_the_settings_back(hass: HomeAssistant) -> None:
    """A stop after the tail's check (writing the package file): the settings are
    back in memory at once, and the next start, finding the note, keeps them so
    (no run in between deletes the rows put back)."""
    entry, undo_id = await _dropped(hass)
    coordinator = entry.runtime_data
    with (
        patch.object(
            coordinator, "async_sync_package", AsyncMock(side_effect=asyncio.CancelledError)
        ),
        pytest.raises(asyncio.CancelledError),
    ):
        await coordinator.undo.async_undo(undo_id)
    rows = len(await _query(hass, Q_STATES, "sensor.noisy"))
    assert rows >= 3
    assert coordinator.rules.tier_of("sensor.noisy") != "drop"
    assert coordinator.store.data.running is not None
    await coordinator.retention.async_run_retention(include_drop=True, include_daily=False)
    assert len(await _query(hass, Q_STATES, "sensor.noisy")) == rows
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    started = entry.runtime_data
    assert started.rules.tier_of("sensor.noisy") != "drop"
    assert started.store.data.running is None
    assert started.store.data.history[-1]["details"]["interrupted_action"] == "undo"
    await started.retention.async_run_retention(include_drop=True, include_daily=False)
    assert len(await _query(hass, Q_STATES, "sensor.noisy")) == rows


async def test_a_failing_tail_still_puts_the_settings_back(hass: HomeAssistant) -> None:
    """The first step of the tail fails (writing the package file): the tier,
    which would delete the rows again, is back all the same (in memory first)."""
    entry, undo_id = await _dropped(hass)
    coordinator = entry.runtime_data
    # the change also switched off a statistic: its step comes first and fails
    coordinator.undo_files.entry(undo_id)["details"].setdefault("deleted", {})["statistics_off"] = [
        "sensor.other"
    ]
    coordinator.store.data.stats_off.append("sensor.other")
    with (
        patch.object(
            coordinator.unused, "async_statistics_on", AsyncMock(side_effect=OSError("full"))
        ),
        pytest.raises(OSError),
    ):
        await coordinator.undo.async_undo(undo_id)
    rows = len(await _query(hass, Q_STATES, "sensor.noisy"))
    assert rows >= 3
    assert coordinator.rules.tier_of("sensor.noisy") != "drop"
    assert "sensor.other" not in coordinator.store.data.stats_off
    await coordinator.retention.async_run_retention(include_drop=True, include_daily=False)
    assert len(await _query(hass, Q_STATES, "sensor.noisy")) == rows


async def test_a_choice_made_while_undo_restores_stays(hass: HomeAssistant) -> None:
    """Someone sets a tier (a second browser, an action) while the rows come
    back: the Undo does not write the old tier over it."""
    entry, undo_id = await _dropped(hass)
    coordinator = entry.runtime_data
    real = async_run_on_recorder

    async def meanwhile(*args, **kwargs):
        coordinator.tiers.set_tier("sensor.noisy", "7")
        return await real(*args, **kwargs)

    with (
        patch.object(undo_service_mod, "async_run_on_recorder", meanwhile),
        patch.object(coordinator, "schedule_reanalysis"),
    ):
        await coordinator.undo.async_undo(undo_id)
    assert coordinator.rules.tier_of("sensor.noisy") == "7"


async def test_a_failed_start_after_a_cut_undo_keeps_its_note(hass: HomeAssistant) -> None:
    """The start after a cut Undo fails before the settings are back: the note
    stays for the next start, which puts them back."""
    entry, undo_id = await _dropped(hass)
    coordinator = entry.runtime_data
    with (
        patch.object(
            coordinator.undo, "_async_revert_rest", AsyncMock(side_effect=asyncio.CancelledError)
        ),
        pytest.raises(asyncio.CancelledError),
    ):
        await coordinator.undo.async_undo(undo_id)
    from custom_components.storage_manager.coordinator import StorageCoordinator

    with patch.object(
        StorageCoordinator, "async_prepare", AsyncMock(side_effect=RuntimeError("broken"))
    ):
        assert not await hass.config_entries.async_reload(entry.entry_id)
    await hass.config_entries.async_unload(entry.entry_id)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.rules.tier_of("sensor.noisy") != "drop"
    assert entry.runtime_data.store.data.history[-1]["action"] == "interrupted"


async def test_a_full_disk_at_the_start_after_a_cut_undo(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """The settings go back even when the package file cannot be written; the
    integration loads and says so in the log."""
    entry, undo_id = await _dropped(hass)
    coordinator = entry.runtime_data
    with (
        patch.object(
            coordinator.undo, "_async_revert_rest", AsyncMock(side_effect=asyncio.CancelledError)
        ),
        pytest.raises(asyncio.CancelledError),
    ):
        await coordinator.undo.async_undo(undo_id)
    from custom_components.storage_manager.coordinator import StorageCoordinator

    with patch.object(
        StorageCoordinator, "async_sync_package", AsyncMock(side_effect=OSError(28, "full"))
    ):
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.runtime_data.rules.tier_of("sensor.noisy") != "drop"
    assert "Writing the recorder package file failed" in caplog.text


async def test_failing_enable_dead_still_puts_the_settings_back(hass: HomeAssistant) -> None:
    """The tail's first step (enabling dead entities) fails: the tier is back all the same."""
    entry, undo_id = await _dropped(hass)
    coordinator = entry.runtime_data
    coordinator.undo_files.entry(undo_id)["details"].setdefault("deleted", {})["dead"] = [
        "sensor.gone"
    ]
    coordinator.store.data.disabled_dead["sensor.gone"] = "2026-12-01T00:00:00+00:00"
    with (
        patch.object(coordinator.dead, "async_enable", AsyncMock(side_effect=OSError("full"))),
        pytest.raises(OSError),
    ):
        await coordinator.undo.async_undo(undo_id)
    assert coordinator.rules.tier_of("sensor.noisy") != "drop"


async def test_a_choice_made_before_the_cut_stays_at_the_start(hass: HomeAssistant) -> None:
    """A tier set while the rows come back, then a stop cuts the tail: the start
    after it does not write the old tier over that choice."""
    entry, undo_id = await _dropped(hass)
    coordinator = entry.runtime_data
    real = async_run_on_recorder

    async def meanwhile(*args, **kwargs):
        coordinator.tiers.set_tier("sensor.noisy", "7")
        return await real(*args, **kwargs)

    with (
        patch.object(undo_service_mod, "async_run_on_recorder", meanwhile),
        patch.object(
            coordinator.undo, "_async_revert_rest", AsyncMock(side_effect=asyncio.CancelledError)
        ),
        pytest.raises(asyncio.CancelledError),
    ):
        await coordinator.undo.async_undo(undo_id)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.rules.tier_of("sensor.noisy") == "7"


async def test_a_start_failing_while_it_puts_the_settings_back_keeps_the_note(
    hass: HomeAssistant,
) -> None:
    """The start after a cut Undo fails while it puts the settings back: the note
    stays, the next start puts them back."""
    entry, undo_id = await _dropped(hass)
    coordinator = entry.runtime_data
    with (
        patch.object(
            coordinator.undo, "_async_revert_rest", AsyncMock(side_effect=asyncio.CancelledError)
        ),
        pytest.raises(asyncio.CancelledError),
    ):
        await coordinator.undo.async_undo(undo_id)
    with patch.object(
        undo_service_mod.UndoService, "_apply_settings", side_effect=RuntimeError("broken")
    ):
        assert not await hass.config_entries.async_reload(entry.entry_id)
    await hass.config_entries.async_unload(entry.entry_id)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.rules.tier_of("sensor.noisy") != "drop"


@pytest.mark.parametrize(
    "kind",
    [
        "statistics_on",
        "retention",
        "excluded",
        "group_rules",
        "event_retention",
        "statistics_limits",
    ],
)
async def test_the_start_puts_back_each_kind_of_setting(hass: HomeAssistant, kind: str) -> None:
    """Every kind of setting in a cut Undo's note goes back at the start, and the
    package file follows (an exclusion lifted is recorded again after a restart)."""
    from pathlib import Path

    from custom_components.storage_manager.const import PACKAGE_FILE

    config = Path(hass.config.config_dir)
    (config / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
    )
    entry = await setup_entry(hass)
    c = entry.runtime_data
    data = c.store.data
    # the change that was undone: its settings still on
    data.stats_off = ["sensor.stats"]
    c.tiers.set_tier("sensor.tier", "drop")
    data.excluded = ["sensor.excl", "sensor.other"]
    data.group_rules = {"integration:demo": "drop"}
    data.event_retention = {"call_service": 1}
    data.stats_limits_applied = [12, None]
    data.running = {
        "action": "undo",
        "started": "2026-01-01T00:00:00+00:00",
        "details": {
            "undo_id": "x",
            "reverts": {
                "statistics_on": ["sensor.stats"] if kind == "statistics_on" else [],
                "retention": {"sensor.tier": ["default", "drop"]} if kind == "retention" else {},
                "excluded": {"sensor.excl": True} if kind == "excluded" else {},
                "group_rules": {"integration:demo": [None, "drop"]}
                if kind == "group_rules"
                else {},
                "event_retention": {"call_service": [None, 1]} if kind == "event_retention" else {},
                "statistics_limits": kind == "statistics_limits",
            },
        },
    }
    c.store.schedule_save()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    d = entry.runtime_data.store.data
    assert ("sensor.stats" in d.stats_off) == (kind != "statistics_on")
    assert (entry.runtime_data.rules.tier_of("sensor.tier") == "drop") == (kind != "retention")
    assert ("sensor.excl" in d.excluded) == (kind != "excluded")
    assert "sensor.other" in d.excluded
    assert ("integration:demo" in d.group_rules) == (kind != "group_rules")
    assert ("call_service" in d.event_retention) == (kind != "event_retention")
    assert (d.stats_limits_applied is None) == (kind == "statistics_limits")
    if kind == "excluded":
        package = config / "packages" / PACKAGE_FILE
        assert package.exists(), "the start wrote no package file"
        text = package.read_text()
        assert "sensor.excl" not in text
        assert "sensor.other" in text


async def test_undo_switches_on_every_statistic_the_cleanup_switched_off(
    hass: HomeAssistant,
) -> None:
    """250 statistics switched off in one cleanup: Undo names all of them (the
    entry kept only 200 before, and the sweep cleared the restored rows of the rest)."""
    from custom_components.storage_manager.cleanup import Selection

    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    ids = [f"sensor.rssi_{i:03d}" for i in range(250)]
    sel = Selection(unused=[{"statistic_id": s, "kind": "noise", "bytes": 1} for s in ids])
    deleted: dict = {}
    with (
        patch.object(database, "async_clear_statistics", AsyncMock()),
        patch.object(database, "async_wait_idle", AsyncMock(return_value=True)),
        patch.object(coordinator, "async_sync_package", AsyncMock(return_value=True)),
    ):
        await coordinator.cleanup._clean_unused_statistics(sel, {}, deleted, [])
    coordinator.store.log("cleanup", 0, {"deleted": deleted, "undo": {"id": "1-zz"}})
    back = coordinator.undo.settings_back(coordinator.undo_files.entry("1-zz"), 0)
    assert len(back["statistics_on"]) == 250
    with patch.object(coordinator, "async_sync_package", AsyncMock(return_value=True)):
        coordinator.undo._apply_settings(back)
    for s in ids:
        hass.states.async_set(s, "-60")
    cleared = AsyncMock()
    with patch.object(database, "async_clear_statistics", cleared):
        await coordinator.unused.async_sweep_statistics_off()
    assert not cleared.called, cleared.call_args


async def test_a_stop_during_the_restore_puts_the_settings_back_at_once(
    hass: HomeAssistant,
) -> None:
    """Home Assistant cancels the Undo while the restore commits; the hourly run
    waiting for the lock comes next: it must not meet the change's "last hour only"."""
    entry, undo_id = await _dropped(hass)
    coordinator = entry.runtime_data
    held = asyncio.Event()
    real = async_run_on_recorder

    async def slow(*args, **kwargs):
        held.set()
        result = await real(*args, **kwargs)  # the restore commits
        await asyncio.Event().wait()  # the answer never comes back: HA stops
        return result

    with patch.object(undo_service_mod, "async_run_on_recorder", slow):
        undoing = asyncio.ensure_future(coordinator.undo.async_undo(undo_id))
        await asyncio.wait_for(held.wait(), 10)
        hourly = asyncio.ensure_future(
            coordinator.retention.async_run_retention(include_drop=True, include_daily=False)
        )
        await asyncio.sleep(0)
        undoing.cancel("Home Assistant is stopping")
        with pytest.raises(asyncio.CancelledError):
            await undoing
        await hourly
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)  # the restore commits on the recorder thread
    assert coordinator.rules.tier_of("sensor.noisy") != "drop"
    assert len(await _query(hass, Q_STATES, "sensor.noisy")) >= 3


async def test_a_failed_restore_puts_the_settings_back(hass: HomeAssistant) -> None:
    """Rows committed before the restore failed stay: the settings that would
    delete them again go back too (putting a setting back deletes nothing)."""
    entry, undo_id = await _dropped(hass)
    coordinator = entry.runtime_data
    with (
        patch.object(undo, "restore", side_effect=RuntimeError("disk gone")),
        pytest.raises(HomeAssistantError),
    ):
        await coordinator.undo.async_undo(undo_id)
    assert coordinator.rules.tier_of("sensor.noisy") != "drop"


async def test_undo_answers_with_what_it_put_back(hass: HomeAssistant) -> None:
    """A tier changed while the rows came back stayed: the answer does not claim it."""
    entry, undo_id = await _dropped(hass)
    coordinator = entry.runtime_data
    real = async_run_on_recorder

    async def meanwhile(*args, **kwargs):
        coordinator.tiers.set_tier("sensor.noisy", "7")
        return await real(*args, **kwargs)

    with (
        patch.object(undo_service_mod, "async_run_on_recorder", meanwhile),
        patch.object(coordinator, "schedule_reanalysis"),
    ):
        result = await coordinator.undo.async_undo(undo_id)
    assert result["retention"] == {}


async def test_a_cut_run_names_every_statistic_it_switched_off(hass: HomeAssistant) -> None:
    """Cut short after switching them off: the entry written first already names
    all of them, so an Undo of the cut run switches every one on again."""
    from custom_components.storage_manager.cleanup import Selection

    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    ids = [f"sensor.rssi_{i:03d}" for i in range(250)]
    sel = Selection(unused=[{"statistic_id": s, "kind": "noise", "bytes": 1} for s in ids])
    deleted: dict = {}
    with (
        patch.object(
            database, "async_clear_statistics", AsyncMock(side_effect=asyncio.CancelledError)
        ),
        patch.object(coordinator, "async_sync_package", AsyncMock(return_value=True)),
        pytest.raises(asyncio.CancelledError),
    ):
        await coordinator.cleanup._clean_unused_statistics(sel, {}, deleted, [])
    assert len(deleted["statistics_off"]) == 250


async def test_a_damaged_tier_in_a_note_is_not_put_back(hass: HomeAssistant) -> None:
    """Only a tier Storage Manager knows goes back; anything else stays out."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.tiers.set_tier("sensor.a", "drop")
    coordinator.undo._apply_settings({"retention": {"sensor.a": ["bogus", "drop"]}})
    assert coordinator.rules.tier_of("sensor.a") == "drop"
    assert "bogus" not in coordinator.store.data.retention.values()


@pytest.mark.parametrize("old", ["bogus", ["x"], {"a": 1}])
async def test_a_damaged_rule_in_a_note_is_not_put_back(hass: HomeAssistant, old) -> None:
    """Only a tier a rule can have goes back; a damaged value neither crashes
    the start nor lands in the rules."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.group_rules = {"integration:demo": "drop"}
    coordinator.undo._apply_settings({"group_rules": {"integration:demo": [old, "drop"]}})
    assert coordinator.store.data.group_rules == {"integration:demo": "drop"}


async def test_a_failed_restore_writes_the_package_with_the_settings_back(
    hass: HomeAssistant,
) -> None:
    """The restore fails after the change switched a statistic off: it is on
    again in the file too, not only in memory."""
    from pathlib import Path

    from custom_components.storage_manager.const import PACKAGE_FILE

    (Path(hass.config.config_dir) / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
    )
    entry, undo_id = await _dropped(hass)
    coordinator = entry.runtime_data
    coordinator.undo_files.entry(undo_id)["details"].setdefault("deleted", {})["statistics_off"] = [
        "sensor.other"
    ]
    coordinator.store.data.stats_off.append("sensor.other")
    assert await coordinator.async_sync_package(), coordinator.packages
    package = Path(hass.config.config_dir) / "packages" / PACKAGE_FILE
    assert "sensor.other" in package.read_text()
    with (
        patch.object(undo, "restore", side_effect=RuntimeError("disk gone")),
        pytest.raises(HomeAssistantError),
    ):
        await coordinator.undo.async_undo(undo_id)
    # nothing of ours left in it: the file goes
    assert not package.exists() or "sensor.other" not in package.read_text()
    assert coordinator.recorder_settings.status()["unwritten"] == []


async def test_the_preview_counts_only_entities_undo_records_again(hass: HomeAssistant) -> None:
    """An entity the change recorded again (excluded -> recorded) is not "recorded again" by Undo."""
    coordinator = (await setup_entry(hass)).runtime_data
    coordinator.store.data.excluded = ["sensor.a"]
    coordinator.store.data.history.append(
        {
            "time": dt_util.utcnow().isoformat(),
            "action": "purge_entities",
            "freed_bytes": 0,
            "details": {
                "undo": {"id": "u9"},
                "revert": {"excluded": {"sensor.a": [False, True], "sensor.b": [True, False]}},
            },
        }
    )
    described = {
        "created": time.time(),
        "bytes": 10,
        "rows": {},
        "schema_ok": True,
        "schema": 53,
        "schema_changed": False,
        "missing": [],
        "spec": {},
    }
    with (
        patch.object(undo_service_mod.undo, "path_for", return_value="unused"),
        patch.object(undo_service_mod.undo, "describe", return_value=described),
        patch.object(
            coordinator.undo_files,
            "entry",
            side_effect=lambda _u: coordinator.store.data.history[-1],
        ),
    ):
        preview = await coordinator.undo.async_preview("u9")
        assert preview["include"] == ["sensor.a"]
        # a "Don't record" rule set since keeps it out: not counted as recorded again
        coordinator.store.data.rule_excluded = ["sensor.a"]
        assert (await coordinator.undo.async_preview("u9"))["include"] == []
        # unless the Undo also takes that rule back
        coordinator.store.data.history[-1]["details"]["revert"]["group_rules"] = {
            "integration:demo": [None, "excluded"]
        }
        coordinator.store.data.group_rules["integration:demo"] = "excluded"
        with patch.object(coordinator.undo, "_members", return_value={"sensor.a"}):
            assert (await coordinator.undo.async_preview("u9"))["include"] == ["sensor.a"]


@pytest.mark.parametrize("committed", [0, 1])
async def test_a_restore_cut_off_is_finished_by_the_next_one(
    hass: HomeAssistant, committed: int
) -> None:
    """The first attempt created the statistic and failed, before or after some
    rows were committed: the second must not take it for one created anew."""
    await setup_entry(hass)
    start = dt_util.utcnow().replace(minute=0, second=0, microsecond=0) - timedelta(days=5)
    meta = {
        "has_mean": False,
        "mean_type": StatisticMeanType.NONE,
        "has_sum": True,
        "name": None,
        "source": "recorder",
        "statistic_id": "sensor.gone",
        "unit_of_measurement": "kWh",
        "unit_class": "energy",
    }
    rows = [
        {"start": start + timedelta(hours=h), "sum": float(h), "state": float(h)} for h in range(50)
    ]
    async_import_statistics(hass, meta, rows)
    await async_wait_recording_done(hass)
    path = undo.path_for(hass.config.config_dir, undo.new_id())
    spec = undo.Spec(statistics=["sensor.gone"])
    await database.async_read(hass, lambda s: undo.export(s, path, spec))
    await database.async_clear_statistics(hass, ["sensor.gone"])
    await async_wait_recording_done(hass)

    real = undo._Batch.flush
    calls = 0

    def failing(self) -> None:
        nonlocal calls
        if self.pending:
            calls += 1
            if calls > committed:
                raise OperationalError("INSERT", {}, Exception("disk full"))
        real(self)

    with (
        patch.object(undo, "CHUNK", 20),
        patch.object(undo, "COMMIT_EVERY", 1),
        patch.object(undo._Batch, "flush", failing),
        pytest.raises(HomeAssistantError, match="disk full"),
    ):
        await _restore(hass, path)
    assert await _stat_count(hass, "sensor.gone") == committed * 20

    result = await _restore(hass, path)
    assert result["recreated"] == []
    assert result["added"]["statistics"] == 50 - committed * 20
    assert await _stat_count(hass, "sensor.gone") == 50
    # nothing is left that could name another statistic later
    assert [p.name for p in path.parent.iterdir()] == [path.name]


async def test_an_empty_statistic_of_an_earlier_attempt_is_filled(hass: HomeAssistant) -> None:
    """An attempt of a version that kept no note left the statistic without rows."""
    await setup_entry(hass)
    await _seed_undo(hass)
    path = undo.path_for(hass.config.config_dir, undo.new_id())
    spec = undo.Spec(statistics=["demo:import"])
    await database.async_read(hass, lambda s: undo.export(s, path, spec))
    before = await _stat_count(hass, "demo:import")
    assert before

    async def sql(statement: str) -> None:
        def job(instance) -> None:
            database.run_write(instance, lambda s: s.execute(text(statement)))

        await async_run_on_recorder(hass, job)

    await sql("DELETE FROM statistics")
    await sql("DELETE FROM statistics_short_term")
    result = await _restore(hass, path)
    assert result["recreated"] == []
    assert await _stat_count(hass, "demo:import") == before
    # another unit: not the statistic the file saved
    await sql("DELETE FROM statistics")
    await sql("UPDATE statistics_meta SET unit_of_measurement = 'other'")
    result = await _restore(hass, path)
    assert result["recreated"] == ["demo:import"]


async def test_the_note_of_a_restore_goes_with_its_file(hass: HomeAssistant) -> None:
    """A restore never finished leaves no note behind once the file is too old."""
    folder = undo.undo_dir(hass.config.config_dir)
    folder.mkdir(parents=True)
    path = undo.path_for(hass.config.config_dir, "1-a")
    path.write_bytes(b"x")
    os.utime(path, (0, 0))
    (folder / f"1-a{undo.STARTED_SUFFIX}").write_text("[1]")
    assert undo.prune(hass.config.config_dir) == ["1-a"]
    assert list(folder.iterdir()) == []


def test_only_what_2_2_cannot_undo_has_the_new_format() -> None:
    """Every other file stays readable after going back."""
    line = {"statistic_id": "sensor.meter"}
    assert undo.Spec(statistics=["sensor.meter"], rescued=[line]).format() == 2
    assert undo.Spec(rescued=[line, {**line, "gap": True}]).format() == 4
    assert undo.Spec(corrected=[line]).format() == 4


def _undo_files(hass: HomeAssistant) -> list[str]:
    return [p.name for p in undo.undo_dir(hass.config.config_dir).glob("*")]


async def test_no_deletion_whose_undo_cannot_be_noted(hass: HomeAssistant, hass_ws_client) -> None:
    """The Undo file is there, the note that leads to it is not: stop, and leave no file."""
    coordinator = (await setup_entry(hass, {"backup_before_delete": True})).runtime_data
    await _seed_undo(hass)
    hass.states.async_remove("sensor.gone")
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    before = await _query(hass, Q_STATES, "sensor.gone")
    client = await hass_ws_client(hass)
    ask = {"type": f"{DOMAIN}/clean", "targets": ["orphans"], "entity_ids": ["sensor.gone"]}
    with full_disk():
        msg = await _ws(client, ask)
    assert msg["error"]["message"] == "not_saved"
    await database.async_wait_idle(hass)
    assert await _query(hass, Q_STATES, "sensor.gone") == before
    assert _undo_files(hass) == [] and coordinator.store.data.running is None
    details = coordinator.store.data.history[-1]["details"]
    assert details["failed"] == "not_saved" and "undo" not in details
    # with room again the same goes
    assert (await _ws(client, ask))["result"]["undo"]


async def test_no_shorter_history_whose_undo_cannot_be_noted(hass: HomeAssistant) -> None:
    """Asked before the setting changes: else the night would delete without an Undo."""
    coordinator = (await setup_entry(hass)).runtime_data
    hass.states.async_set("sensor.short", "1")
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    purge = AsyncMock(return_value=0)
    with (
        patch.object(database, "async_purge_entities", purge),
        full_disk(),
        pytest.raises(HomeAssistantError, match="not_saved"),
    ):
        await coordinator.retention.async_apply_recorder_changes(
            retention={"sensor.short": "drop"}, purge_now=True
        )
    purge.assert_not_awaited()
    assert coordinator.store.data.retention == {} and _undo_files(hass) == []


async def test_no_undo_that_cannot_be_noted(hass: HomeAssistant) -> None:
    """A stop in the middle needs the note: refused before anything changes, later it goes."""
    entry, undo_id = await _dropped(hass)
    coordinator = entry.runtime_data
    with (
        full_disk(),
        patch.object(undo, "restore", side_effect=AssertionError("nothing may come back")),
        pytest.raises(HomeAssistantError, match="not_saved"),
    ):
        await coordinator.undo.async_undo(undo_id)
    assert coordinator.data.get("busy") is None and coordinator.store.data.running is None
    assert _undo_files(hass) != []
    # full only once it runs: what came back stays, and it is done
    with full_disk(2) as failed:
        assert (await coordinator.undo.async_undo(undo_id))["added"]["states"]
    assert failed
