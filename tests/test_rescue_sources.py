"""Tests for the files statistics can come back from (rescue_sources.py)."""

from __future__ import annotations

import asyncio
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
import threading
from typing import Any
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
import pytest

from custom_components.storage_manager import rescue, rescue_sources, salvage

from .conftest import setup_entry
from .helpers import _ws
from .test_rescue import DAMAGED, HOUR, METER, TEMP, _hours, _old_file, _today, _top

pytestmark = pytest.mark.usefixtures("prepared_hass")

OLD = "before-the-move.db"


def _with_open_changes(path: Path, hours: int, held: int) -> None:
    """A database whose last ``held`` hours are still in the file beside it."""
    _old_file(path, hours)
    last = _top() - 10 * 24 * HOUR - held * HOUR
    with closing(sqlite3.connect(path)) as conn:
        rows = conn.execute("SELECT * FROM statistics WHERE start_ts >= ?", (last,)).fetchall()
        conn.execute("DELETE FROM statistics WHERE start_ts >= ?", (last,))
        conn.commit()
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.executemany(
            f"INSERT INTO statistics VALUES ({', '.join('?' * len(rows[0]))})",  # noqa: S608
            rows,
        )
        conn.commit()
        for name in (path.name, f"{path.name}-wal"):
            shutil.copy(path.with_name(name), path.with_name(f"keep-{name}"))
    for name in (path.name, f"{path.name}-wal"):
        path.with_name(f"keep-{name}").replace(path.with_name(name))


def test_which_files_count(tmp_path: Path) -> None:
    """Every database with statistics, but not the one in use and no link."""
    used = tmp_path / "home-assistant_v2.db"
    _old_file(used, 2)
    _old_file(tmp_path / OLD, 48)
    _old_file(tmp_path / DAMAGED, 24)
    (tmp_path / "link.db").symlink_to(tmp_path / OLD)
    (tmp_path / "notes.txt").write_text("no database")
    (tmp_path / "folder.db").mkdir()
    with closing(sqlite3.connect(tmp_path / "zigbee.db")) as conn:
        conn.execute("CREATE TABLE devices (id INTEGER)")
    (tmp_path / "broken.db").write_bytes(rescue_sources.MAGIC + b"\xff" * 5000)
    before = sorted(p.name for p in tmp_path.iterdir())
    found = rescue_sources.find(str(tmp_path), f"sqlite:///{used}")
    with_options = rescue_sources.find(str(tmp_path), f"sqlite:///{used}?timeout=30")
    assert {s["name"] for s in with_options} == {OLD, DAMAGED}
    assert {(s["kind"], s["name"]) for s in found} == {("file", OLD), ("corrupt", DAMAGED)}
    assert {s["until"] for s in found} == {_top() - 10 * 24 * HOUR - HOUR}
    assert sorted(p.name for p in tmp_path.iterdir()) == before
    # with the database on a server, the file from before the move counts
    names = {s["name"] for s in rescue_sources.find(str(tmp_path), "mysql://ha@db/ha")}
    assert used.name in names
    assert rescue_sources.find(str(tmp_path / "gone"), "") == []


def test_the_newest_hour_after_older_ones_came_back(tmp_path: Path) -> None:
    """The rows written last are the old ones of a rescue; without the index they decide."""
    path = tmp_path / OLD
    _old_file(path, 48)
    newest = _top() - 10 * 24 * HOUR - HOUR
    with closing(sqlite3.connect(path)) as conn:
        conn.executemany(
            "INSERT INTO statistics (metadata_id, start_ts) VALUES (1, ?)",
            [(newest - (100 + h) * HOUR,) for h in range(rescue_sources.NEWEST_ROWS)],
        )
        conn.commit()
        assert rescue_sources.find(str(tmp_path), "")[0]["until"] == newest
        conn.execute("DROP INDEX ix_statistics_start_ts")
        conn.commit()
    assert rescue_sources.find(str(tmp_path), "")[0]["until"] == newest - 100 * HOUR


def _source(**values: Any) -> Any:
    return {"kind": "file", "name": "a", "at": 0.0, "until": None, "short": None, **values}


def test_the_best_one_first() -> None:
    """What reaches the hours of now goes first; how many days are missing is said."""
    begins = 100.0 * 86400
    found = [
        _source(name="far", until=begins - 19.5 * 86400),
        _source(name="unknown"),
        _source(name="close", until=begins - 7200),
        _source(name="damaged", kind="corrupt", at=begins),
        _source(name="later", until=begins + 86400),
    ]
    order = [(s["name"], s["short"]) for s in rescue_sources.ranked(found, begins)]
    assert order == [
        ("later", 0),
        ("damaged", None),
        ("close", 0),
        ("far", 19),
        ("unknown", None),
    ]
    assert [s["short"] for s in rescue_sources.ranked([_source(until=1.0)], None)] == [None]


async def test_another_file_with_open_changes(hass: HomeAssistant) -> None:
    """The newest hours lie in the file beside it: read too, and neither file is touched."""
    path = Path(hass.config.path(OLD))
    _with_open_changes(path, 100, 30)
    both = (path, path.with_name(f"{OLD}-wal"))
    was = [p.read_bytes() for p in both]
    try:
        coordinator = (await setup_entry(hass)).runtime_data
        await _today(hass)
        listed = await coordinator.rescue.async_sources()
        assert [(s["kind"], s["name"]) for s in listed["sources"]] == [("file", OLD)]
        assert listed["sources"][0]["need"] > path.stat().st_size
        assert listed["begins"] == _top() - 5 * HOUR
        preview = await coordinator.rescue.async_preview(OLD)
        assert preview["hours"] == 200
        # ten days between the last old hour and the first of now
        assert [s["kind"] for s in preview["timeline"]] == ["back", "gap", "now"]
        assert preview["missing_days"] == 9
        result = await coordinator.rescue.async_bring(preview["id"])
        assert len(await _hours(hass, METER)) == len(await _hours(hass, TEMP)) == 105
        assert (await coordinator.undo.async_undo(result["undo"]["id"]))["removed"] == 200
        assert [p.read_bytes() for p in both] == was
        assert not list(rescue.work_dir(hass.config.config_dir).glob("*"))
    finally:
        for p in both:
            p.unlink(missing_ok=True)


def test_preparing_a_copy_that_fails(tmp_path: Path) -> None:
    """Stopped, no room or unreadable: nothing of the copy stays; a broken log is left out."""
    path, work = tmp_path / OLD, tmp_path / "work" / "w.db"
    _with_open_changes(path, 20, 5)
    stop = threading.Event()
    stop.set()
    for args, reason in (((stop, 0), "stopped"), ((None, 1 << 60), "no_space")):
        with pytest.raises(salvage.SalvageError) as err:
            rescue_sources.prepare(path, work, *args)
        assert err.value.reason == reason
    with (
        patch.object(rescue_sources.shutil, "disk_usage", side_effect=OSError("x")),
        pytest.raises(salvage.SalvageError) as err,
    ):
        rescue_sources.prepare(path, work)
    assert err.value.reason == "unreadable"
    with patch.object(rescue_sources.sqlite3, "connect", side_effect=sqlite3.DatabaseError("x")):
        assert rescue_sources.prepare(path, work) == path
    assert list(work.parent.iterdir()) == []


async def test_stop_a_reading(hass: HomeAssistant, hass_ws_client: Any) -> None:
    """The person ends it: nothing waits afterwards, and it can be read again."""
    path = Path(hass.config.path(OLD))
    _old_file(path, 100)
    try:
        coordinator = (await setup_entry(hass)).runtime_data
        await _today(hass)
        assert (await coordinator.rescue.async_stop_reading())["reading"] is None
        started, go = threading.Event(), threading.Event()
        collect = salvage.collect

        def slow(*args: Any) -> Any:
            args[-1](0.5)
            started.set()
            go.wait(20)
            return collect(*args)

        client = await hass_ws_client(hass)
        with patch.object(salvage, "collect", slow):
            reading = hass.async_create_task(coordinator.rescue.async_preview(OLD))
            await hass.async_add_executor_job(started.wait, 20)
            status = await _ws(client, {"type": "storage_manager/rescue_status"})
            assert status["result"] == {"reading": OLD, "read": None, "step": "read", "share": 0.5}
            stopping = hass.async_create_task(_ws(client, {"type": "storage_manager/rescue_stop"}))
            # the reading goes on only once it is told to stop
            while not coordinator.rescue._stop.is_set():
                await asyncio.sleep(0.01)
            go.set()
            assert (await stopping)["result"]["reading"] is None
            with pytest.raises(HomeAssistantError, match="rescue_stopped"):
                await reading
        assert (await coordinator.rescue.async_preview(OLD))["hours"] == 200
    finally:
        path.unlink()


async def test_stop_before_the_file_is_opened(hass: HomeAssistant) -> None:
    """A stop while the files are still looked for counts as well."""
    path = Path(hass.config.path(OLD))
    _old_file(path, 100)
    try:
        coordinator = (await setup_entry(hass)).runtime_data
        await _today(hass)
        looking, go = asyncio.Event(), asyncio.Event()
        sources = coordinator.rescue.async_sources

        async def slow(**kwargs: Any) -> Any:
            looking.set()
            await go.wait()
            return await sources(**kwargs)

        with patch.object(coordinator.rescue, "async_sources", slow):
            reading = hass.async_create_task(coordinator.rescue.async_preview(OLD))
            await looking.wait()
            stopping = hass.async_create_task(coordinator.rescue.async_stop_reading())
            await asyncio.sleep(0)
            go.set()
            assert (await stopping)["read"] is None
            with pytest.raises(HomeAssistantError, match="rescue_stopped"):
                await reading
    finally:
        path.unlink()


def _item(after: int | None, before: int, first: int, last: int) -> Any:
    return {
        "after": None if after is None else after * HOUR,
        "before": before * HOUR,
        "first": first * HOUR,
        "last": last * HOUR,
        "rows": last - first + 1,
        "stretches": [(first * HOUR, (last + 1) * HOUR)],
    }


def test_the_timeline_shows_what_most_have_in_common() -> None:
    """One odd statistic does not decide it; short holes are not drawn."""
    assert rescue.timeline([], 0.0, 1.0) == ([], 0)
    lot = [_item(None, 500, 0, 498), _item(None, 500, 100, 497), _item(None, 900, 0, 890)]
    segments, days = rescue.timeline(lot, 0.0, 1000.0 * HOUR)
    assert [(s["kind"], s["start"] / HOUR, s["end"] / HOUR) for s in segments] == [
        ("back", 0, 499),
        ("now", 500, 1000),
    ]
    assert days == 0
    segments, days = rescue.timeline([_item(100, 500, 200, 300)], 0.0, 1000.0 * HOUR)
    assert [s["kind"] for s in segments] == ["now", "gap", "back", "gap", "now"]
    assert days == 4 + 8


def test_the_timeline_shows_holes_in_between() -> None:
    """Four days between an old meter and the next one; only what none of them has is empty."""
    holed = {**_item(None, 500, 0, 499), "stretches": [(0, 100 * HOUR), (196 * HOUR, 500 * HOUR)]}
    segments, days = rescue.timeline([holed], 0.0, 1000.0 * HOUR)
    assert [(s["kind"], s["start"] / HOUR, s["end"] / HOUR) for s in segments] == [
        ("back", 0, 100),
        ("gap", 100, 196),
        ("back", 196, 500),
        ("now", 500, 1000),
    ]
    assert days == 4
    segments, days = rescue.timeline([holed, _item(None, 500, 0, 499)], 0.0, 1000.0 * HOUR)
    assert ([s["kind"] for s in segments], days) == (["back", "now"], 0)
