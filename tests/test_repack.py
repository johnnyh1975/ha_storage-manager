"""Repacking the database file."""

from __future__ import annotations

import asyncio
from pathlib import Path
import sqlite3
import threading
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.storage_manager import (
    cleanup,
    database,
    recorder_tasks,
    repack,
    safety,
)
from custom_components.storage_manager import cleanup as cleanup_mod
from custom_components.storage_manager import database as database_mod
from custom_components.storage_manager import repack as repack_mod
from custom_components.storage_manager import safety as safety_mod

from .conftest import setup_entry

MB = 1024**2


def _make_db(path: Path, *, rows: int = 4000, incremental: bool = False) -> Path:
    conn = sqlite3.connect(path)
    if incremental:
        conn.execute("PRAGMA auto_vacuum=INCREMENTAL")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("create table s(id integer primary key, v text)")
    conn.executemany("insert into s(v) values(?)", (("x" * 1000,) for _ in range(rows)))
    conn.commit()
    conn.execute(f"delete from s where id < {rows * 3 // 4}")
    conn.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    return path


def _instance(path: Path) -> Any:
    return SimpleNamespace(engine=SimpleNamespace(raw_connection=lambda: sqlite3.connect(path)))


async def test_repack_clear_and_wait(prepared_hass: HomeAssistant) -> None:
    """Repack, clearing statistics and waiting for the recorder."""
    hass = prepared_hass
    await setup_entry(hass)
    hass.states.async_set("sensor.x", "1")
    await async_wait_recording_done(hass)
    await database.async_repack(hass)
    assert await database.async_wait_idle(hass, timeout=30) is True
    await database.async_clear_statistics(hass, [])
    await database.async_clear_statistics(hass, ["sensor.x"])
    await database.async_purge_entities(hass, [], 0)
    await async_wait_recording_done(hass)


async def test_making_the_file_smaller_deletes_no_history(prepared_hass: HomeAssistant) -> None:
    """The recorder's repack runs through its purge: kept far beyond any history.

    Before, it used the retention: with the nightly cleanup off, everything
    older went with the repack, without a backup.
    """
    hass = prepared_hass
    await setup_entry(hass)
    calls: list[dict] = []

    async def purge(call) -> None:
        calls.append(dict(call.data))

    hass.services.async_register("recorder", "purge", purge)
    await database.async_repack(hass)
    assert calls == [{"keep_days": database.REPACK_KEEP_DAYS, "repack": True}]


async def test_wait_idle_timeout(prepared_hass: HomeAssistant) -> None:
    """A recorder that never drains times out; so does one that never answers.

    The queue is read by a probe on the recorder thread (a batch that re-queued
    itself behind it is counted there)."""
    hass = prepared_hass
    busy = SimpleNamespace(backlog=5)

    async def run(_hass, job, **_kwargs):
        job(busy)
        return True

    with patch.object(database, "async_run_on_recorder", run):
        assert await database.async_wait_idle(hass, timeout=0.5) is False
        busy.backlog = 0
        assert await database.async_wait_idle(hass, timeout=5) is True

    async def never(_hass, _job, **_kwargs):
        await asyncio.Event().wait()

    with patch.object(database, "async_run_on_recorder", never):
        assert await database.async_wait_idle(hass, timeout=0.3) is False


@pytest.mark.usefixtures("prepared_hass")
def test_layout_and_memory(tmp_path: Path) -> None:
    """Page counts come from the file, RAM from /proc/meminfo."""
    db = _make_db(tmp_path / "a.db")
    layout = repack.read_layout(db)
    assert layout is not None
    assert layout.free_bytes > 0
    assert layout.live_bytes == layout.file_bytes - layout.free_bytes
    assert layout.auto_vacuum == 0
    assert repack.read_layout(tmp_path / "missing.db") is None
    (tmp_path / "junk.db").write_bytes(b"not a database" * 200)
    assert repack.read_layout(tmp_path / "junk.db") is None

    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal: 100 kB\nMemAvailable: 2048 kB\n", encoding="ascii")
    assert repack.mem_available(meminfo) == 2048 * 1024
    meminfo.write_text("MemTotal: 100 kB\n", encoding="ascii")
    assert repack.mem_available(meminfo) is None
    meminfo.write_text("MemAvailable: lots\n", encoding="ascii")
    assert repack.mem_available(meminfo) is None
    assert repack.mem_available(tmp_path / "nope") is None


@pytest.mark.usefixtures("prepared_hass")
def test_plan_picks_the_method_that_fits() -> None:
    """Incremental first, then VACUUM on disk, then VACUUM in RAM."""
    page = 4096
    layout = repack.SqliteLayout(
        page_size=page, page_count=1000 * MB // page, freelist_count=600 * MB // page, auto_vacuum=0
    )
    live = layout.live_bytes  # 400 MB
    roomy = repack.plan(layout, disk_free=2000 * MB, ram_free=None)
    assert roomy["method"] == repack.METHOD_VACUUM
    assert roomy["can_convert"] is True
    assert roomy["need"] == int(live * 2.2) + repack.HEADROOM

    tight = repack.plan(layout, disk_free=600 * MB, ram_free=1000 * MB)
    assert tight["method"] == repack.METHOD_MEMORY
    no_ram = repack.plan(layout, disk_free=600 * MB, ram_free=100 * MB)
    assert no_ram["method"] is None
    assert no_ram["can_convert"] is False
    assert no_ram["need"] == roomy["need"]

    ready = repack.SqliteLayout(
        page_size=page,
        page_count=layout.page_count,
        freelist_count=layout.freelist_count,
        auto_vacuum=repack.AUTO_VACUUM_INCREMENTAL,
    )
    small = repack.plan(ready, disk_free=200 * MB, ram_free=None)
    assert small["method"] == repack.METHOD_INCREMENTAL
    assert small["incremental_ready"] is True
    assert small["can_convert"] is False


@pytest.mark.usefixtures("prepared_hass")
def test_vacuum_job_converts_and_shrinks(tmp_path: Path) -> None:
    """A full VACUUM shrinks the file and can switch to incremental mode."""
    db = _make_db(tmp_path / "v.db")
    before = repack.read_layout(db)
    assert before is not None
    repack.vacuum_job(memory=True, convert=True)(_instance(db))
    after = repack.read_layout(db)
    assert after is not None
    assert after.freelist_count == 0
    assert after.file_bytes < before.file_bytes
    assert after.auto_vacuum == repack.AUTO_VACUUM_INCREMENTAL

    db2 = _make_db(tmp_path / "w.db")
    repack.vacuum_job(memory=False, convert=False)(_instance(db2))
    layout = repack.read_layout(db2)
    assert layout is not None
    assert layout.auto_vacuum == 0
    assert layout.freelist_count == 0


@pytest.mark.usefixtures("prepared_hass")
def test_incremental_job_releases_pages(tmp_path: Path) -> None:
    """Each step frees the requested number of pages."""
    db = _make_db(tmp_path / "i.db", incremental=True)
    before = repack.read_layout(db)
    assert before is not None and before.freelist_count > 100
    repack.incremental_job(100)(_instance(db))
    after = repack.read_layout(db)
    assert after is not None
    assert after.freelist_count == before.freelist_count - 100


@pytest.mark.usefixtures("prepared_hass")
async def test_run_on_recorder_thread(hass: HomeAssistant) -> None:
    """Jobs run on the recorder thread; errors come back as HomeAssistantError."""
    seen: list[str] = []
    assert await repack.async_run_on_recorder(
        hass, lambda instance: seen.append(threading.current_thread().name)
    )
    assert seen and seen[0] != threading.main_thread().name

    def boom(instance: Any) -> None:
        raise RuntimeError("disk on fire")

    with pytest.raises(HomeAssistantError, match="disk on fire"):
        await repack.async_run_on_recorder(hass, boom)


@pytest.mark.usefixtures("prepared_hass")
async def test_a_stopped_recorder_thread_does_not_hold_the_caller_for_good(
    hass: HomeAssistant,
) -> None:
    """A recorder thread that ended never answers: the job stops with a reason.

    Before, the caller waited for ever, holding the lock: every later cleanup
    said another one was running.
    """
    from homeassistant.helpers.recorder import get_instance  # noqa: PLC0415

    from custom_components.storage_manager import recorder_tasks  # noqa: PLC0415

    instance = get_instance(hass)
    with (
        patch.object(instance, "is_alive", return_value=False),
        pytest.raises(HomeAssistantError, match="recorder_stopped"),
    ):
        await recorder_tasks.async_run_on_recorder(hass, lambda _i: None)
    # it ends while the job waits: noticed at the next look
    alive = iter([True, False])
    with (
        patch.object(instance, "is_alive", side_effect=lambda: next(alive)),
        patch.object(instance, "queue_task"),  # never runs
        patch.object(recorder_tasks, "RECORDER_ALIVE_CHECK", 0.01),
        pytest.raises(HomeAssistantError, match="recorder_stopped"),
    ):
        await recorder_tasks.async_run_on_recorder(hass, lambda _i: None)


@pytest.mark.usefixtures("prepared_hass")
async def test_async_repack_methods(hass: HomeAssistant, tmp_path: Path) -> None:
    """Incremental repack loops in steps until no free pages are left."""
    db = _make_db(tmp_path / "r.db", rows=6000, incremental=True)
    instance = _instance(db)

    async def _direct(hass: HomeAssistant, job: Any) -> bool:
        job(instance)
        return True

    progress: list[float] = []
    with (
        patch.object(repack, "async_run_on_recorder", _direct),
        patch.object(repack, "STEP_BYTES", 400 * 4096),
    ):
        await repack.async_repack(
            hass, db, method=repack.METHOD_INCREMENTAL, convert=False, on_progress=progress.append
        )
        layout = repack.read_layout(db)
        assert layout is not None and layout.freelist_count == 0
        assert progress and all(0 <= p <= 1 for p in progress)
        # nothing to do on the second run
        await repack.async_repack(hass, db, method=repack.METHOD_INCREMENTAL, convert=False)

        db2 = _make_db(tmp_path / "f.db")
        instance = _instance(db2)
        await repack.async_repack(hass, db2, method=repack.METHOD_VACUUM, convert=True)
        converted = repack.read_layout(db2)
        assert converted is not None and converted.auto_vacuum == 2

    with pytest.raises(HomeAssistantError, match="Unknown repack method"):
        await repack.async_repack(hass, db, method="shred", convert=False)

    # a step that frees nothing must not loop forever
    db3 = _make_db(tmp_path / "s.db", incremental=True)
    with patch.object(repack, "async_run_on_recorder", AsyncMock(return_value=True)):
        await repack.async_repack(hass, db3, method=repack.METHOD_INCREMENTAL, convert=False)

    assert await repack.async_plan(hass, None, 10) is None
    planned = await repack.async_plan(hass, db3, 10 * 1024 * MB)
    assert planned is not None and planned["method"] == repack.METHOD_INCREMENTAL


@pytest.mark.usefixtures("prepared_hass")
@pytest.mark.sqlite_only
async def test_repack_needs_clean_integrity(hass: HomeAssistant, tmp_path: Path) -> None:
    """A repack alone checks integrity and uses the measured plan.

    SQLite only: it replaces the database file with a test file. On PostgreSQL a
    reanalysis left running after the test kept a connection open while the test
    database was dropped (nightly CI, 2026-11-29).
    """
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    db = _make_db(tmp_path / "rec.db")
    with patch.object(database_mod, "sqlite_path", return_value=db):
        await coordinator.async_refresh()
        assert coordinator.data["database"]["repack"]["method"] == repack.METHOD_VACUUM
        assert coordinator.findings.repack_possible()
        preview = await coordinator.cleanup.async_preview(["repack"])
        assert preview["repack"]["plan"]["method"] == repack.METHOD_VACUUM
        assert "safety" not in preview
        run = AsyncMock()
        with (
            patch.object(repack_mod, "async_repack", run),
            patch.object(coordinator, "schedule_reanalysis"),
        ):
            result = await coordinator.cleanup.async_clean(["repack"])
        assert result["blocked"] is None
        assert run.await_args.kwargs == {
            "method": repack.METHOD_VACUUM,
            "convert": True,
            "on_progress": coordinator.cleanup._repack_progress,
        }
        coordinator.cleanup._repack_progress(0.5)
        assert coordinator.busy == "repack:50"

        with (
            patch.object(repack_mod, "async_repack", run),
            patch.object(coordinator, "schedule_reanalysis"),
        ):
            result = await coordinator.cleanup.async_clean(["repack"], repack_method="incremental")
        assert result["errors"] == ["not enough free space for repack"]

        coordinator.store.data.integrity = None
        with patch.object(
            safety_mod,
            "integrity_check",
            return_value={"result": "corrupt", "details": ["x"]},
        ):
            result = await coordinator.cleanup.async_clean(["repack"])
        assert result["blocked"]["reason"] == "corrupt"

    # other engines fall back to Home Assistant's own repack
    coordinator.store.data.integrity = None
    with (
        patch.object(coordinator.findings, "repack_possible", return_value=True),
        patch.object(database_mod, "async_repack", AsyncMock()) as ha_repack,
        patch.object(database_mod, "async_wait_idle", AsyncMock(return_value=True)),
    ):
        await coordinator.cleanup.async_clean(["repack"])
    ha_repack.assert_awaited_once()


@pytest.mark.usefixtures("prepared_hass")
async def test_repack_falls_back_without_recorder_tasks(
    hass: HomeAssistant, tmp_path: Path
) -> None:
    """Without the recorder's task API, Home Assistant's own repack is used."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    db = _make_db(tmp_path / "fb.db")
    assert recorder_tasks.tasks_available()
    with (
        patch.object(database_mod, "sqlite_path", return_value=db),
        patch.object(cleanup_mod, "tasks_available", return_value=False),
        patch.object(database_mod, "async_repack", AsyncMock()) as ha_repack,
        patch.object(database_mod, "async_wait_idle", AsyncMock(return_value=True)),
    ):
        await coordinator.async_refresh()
        await coordinator.cleanup.async_clean(["repack"])
    ha_repack.assert_awaited_once()


@pytest.mark.usefixtures("prepared_hass")
def test_plan_says_what_is_missing() -> None:
    """Without a fitting method the plan names the gap in space and in data."""
    page = 4096
    layout = repack.SqliteLayout(
        page_size=page,
        page_count=13_300 * MB // page,
        freelist_count=9_530 * MB // page,
        auto_vacuum=0,
    )
    plan = repack.plan(layout, disk_free=4_800 * MB, ram_free=2_000 * MB)
    assert plan["method"] is None
    assert plan["missing_bytes"] == plan["need"] - 4_800 * MB
    # after shrinking the data by reduce_bytes an ordinary repack fits
    smaller = layout.live_bytes - plan["reduce_bytes"]
    assert int(smaller * 2.2) + repack.HEADROOM <= 4_800 * MB + 1
    roomy = repack.plan(layout, disk_free=20_000 * MB, ram_free=None)
    assert roomy["missing_bytes"] == 0 and roomy["reduce_bytes"] == 0


@pytest.mark.usefixtures("prepared_hass")
async def test_figures_refresh_after_cleanup(hass: HomeAssistant, tmp_path: Path) -> None:
    """After a repack the breakdown is re-read and the database re-measured."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    db = _make_db(tmp_path / "fresh.db")
    with patch.object(database_mod, "sqlite_path", return_value=db):
        await coordinator.async_refresh()
        coordinator._cache_at["breakdown"] = 1e12
        with (
            patch.object(repack_mod, "async_repack", AsyncMock()),
            patch.object(coordinator, "schedule_reanalysis") as reanalyse,
            patch.object(coordinator, "invalidate", wraps=coordinator.invalidate) as inv,
        ):
            result = await coordinator.cleanup.async_clean(["repack"])
    assert result["blocked"] is None
    reanalyse.assert_called_once()
    assert any("breakdown" in call.args for call in inv.call_args_list)


@pytest.mark.usefixtures("prepared_hass")
async def test_repack_waits_for_a_check_that_ran(hass: HomeAssistant) -> None:
    """A repack rewrites the whole file: not after an integrity check that could not run."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    failed = AsyncMock(return_value={"result": safety.RESULT_ERROR, "details": ["locked"]})
    with (
        patch.object(safety, "async_integrity", failed),
        patch.object(cleanup.CleanupService, "_clean_repack", AsyncMock()) as repack,
    ):
        result = await coordinator.cleanup.async_clean(["repack"])
    assert result["blocked"] == {"reason": "integrity_error", "detail": "locked"}
    repack.assert_not_awaited()


@pytest.mark.usefixtures("prepared_hass")
async def test_a_repack_alone_does_not_need_the_schema(hass: HomeAssistant) -> None:
    """The schema guard stops the deletions, not a repack."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    bad = {"ok": False, "missing": ["states.state_id"], "version": 99, "checked_at": 0}
    with (
        patch.object(coordinator, "async_schema", AsyncMock(return_value=bad)),
        patch.object(cleanup.CleanupService, "_async_require_integrity", AsyncMock()),
        patch.object(cleanup.CleanupService, "_clean_repack", AsyncMock()) as repack,
    ):
        result = await coordinator.cleanup.async_clean(["repack"])
    assert result["blocked"] is None
    repack.assert_awaited_once()
