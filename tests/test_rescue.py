"""Tests for bringing statistics back from a damaged database copy (rescue.py, salvage.py)."""

from __future__ import annotations

import asyncio
from contextlib import closing
import copy as copy_module
from datetime import datetime, timedelta
import gzip
from pathlib import Path
import random
import sqlite3
import threading
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.components.recorder.db_schema import Base
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import (
    async_import_statistics,
    statistics_during_period,
)
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.recorder import get_instance
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
    do_adhoc_statistics,
)
from sqlalchemy import create_engine, text

from custom_components.storage_manager import (
    database,
    rescue,
    rescue_fit,
    rescue_sources,
    safety,
    salvage,
    sqlite_pages,
    statistics_age,
    undo,
    usage,
)
from custom_components.storage_manager.const import CARRY_TS
from custom_components.storage_manager.recorder_tasks import async_run_on_recorder

from .conftest import setup_entry
from .helpers import _ws, full_disk
from .test_statistics import _carried, _changes

pytestmark = pytest.mark.usefixtures("prepared_hass")

METER = "sensor.meter"
TEMP = "sensor.temperature"
HOUR = 3600
PAGE = 4096
DAMAGED = "home-assistant_v2.db.corrupt.2026-01-01T00:00:00+00:00"


def _top() -> int:
    """The current hour."""
    return int(dt_util.utcnow().timestamp()) // HOUR * HOUR


def _old_file(path: Path, hours: int, *, ends: int | None = None, extra: int = 0) -> int:
    """A database as Home Assistant makes it: a meter, a temperature and ``extra`` others.

    The meter counts 0.5 an hour from 0 on, its display started at 1000.
    Returns the first hour. The 5-minute table holds the same hours with
    values that must never come back.
    """
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    engine.dispose()
    ends = _top() - 10 * 24 * HOUR if ends is None else ends
    start = ends - hours * HOUR
    metas = [
        (1, METER, "recorder", "kWh", "energy", 0, 1, 0),
        (2, TEMP, "recorder", "°C", "temperature", 1, 0, 1),
        *((3 + n, f"sensor.other_{n}", "recorder", "W", "power", 1, 0, 1) for n in range(extra)),
    ]
    with closing(sqlite3.connect(path)) as conn:
        conn.executemany(
            "INSERT INTO statistics_meta (id, statistic_id, source, unit_of_measurement, "
            "unit_class, has_mean, has_sum, mean_type) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            metas,
        )
        for hour in range(hours):
            at = start + hour * HOUR
            rows = [(at + 3610, 1, at, None, None, None, 1000 + hour / 2, hour / 2)]
            rows += [(at + 3610, m[0], at, 20.0, 19.0, 21.0, None, None) for m in metas[1:]]
            columns = "(created_ts, metadata_id, start_ts, mean, min, max, state, sum)"
            conn.executemany(
                f"INSERT INTO statistics {columns} VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows
            )
            conn.executemany(
                f"INSERT INTO statistics_short_term {columns} VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(at + 310, r[1], at, -9.0, -9.0, -9.0, -9.0, -9.0) for r in rows],
            )
        conn.commit()
    return start


def _root(path: Path, name: str) -> int:
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute(
            "SELECT rootpage FROM sqlite_master WHERE name = ?", (name,)
        ).fetchone()[0]


def _leaves(path: Path, name: str) -> list[int]:
    """The leaf pages of a table with one level above them, in order (page numbers)."""
    root = _root(path, name)
    page = path.read_bytes()[(root - 1) * PAGE : root * PAGE]
    assert page[0] == 0x05
    cells = int.from_bytes(page[3:5])
    at = [int.from_bytes(page[12 + 2 * n : 14 + 2 * n]) for n in range(cells)]
    return [int.from_bytes(page[a : a + 4]) for a in at] + [int.from_bytes(page[8:12])]


def _break(path: Path, page: int, *, start: int = 0, size: int = PAGE, fill: bytes = b"\0") -> None:
    with path.open("r+b") as handle:
        handle.seek((page - 1) * PAGE + start)
        handle.write((fill * size)[:size])


def _all(path: Path, work: Path) -> dict[str, Any]:
    wanted = {k: (0.0, 1e11, m["has_sum"]) for k, m in salvage.read_meta(path).items()}
    return salvage.collect(path, work, wanted)


# ---- reading a damaged file ---------------------------------------------


def test_a_broken_page_costs_only_its_own_rows(tmp_path: Path) -> None:
    """A query over the whole table fails; every row on the other pages is read."""
    path, work = tmp_path / "old.db", tmp_path / "work.db"
    start = _old_file(path, 400)
    before = path.read_bytes()
    leaves = _leaves(path, "statistics")
    _break(path, leaves[2], fill=b"\xa5")
    with closing(sqlite3.connect(path)) as conn, pytest.raises(sqlite3.DatabaseError):
        conn.execute("SELECT * FROM statistics ORDER BY id").fetchall()
    result = _all(path, work)
    rows = salvage.hours(work, 1)
    per_page = 800 / len(leaves)
    assert 0 < result["lost"] < 2 * per_page
    assert len(rows) + len(salvage.hours(work, 2)) == 800 - result["lost"]
    assert not result["whole"] and not result["open_end"]
    assert all(r["sum"] == (r["start"] - start) / HOUR / 2 for r in rows)
    # when it was written stays, and nothing is left next to the damaged file
    assert rows[0]["created_ts"] == start + 3610
    assert sorted(p.name for p in tmp_path.iterdir()) == ["old.db", "work.db"]
    assert len(path.read_bytes()) == len(before)


@pytest.mark.parametrize("what", ["root", "end", "first_page"])
def test_rows_sqlite_cannot_reach(tmp_path: Path, what: str) -> None:
    """The page above the rows, the end of the file or the header is gone."""
    path, work = tmp_path / "old.db", tmp_path / "work.db"
    _old_file(path, 400)
    if what == "root":
        _break(path, _root(path, "statistics"))
    elif what == "end":
        with path.open("r+b") as handle:
            handle.truncate(path.stat().st_size - 3 * PAGE)
    else:
        _break(path, 1, size=100)
    with closing(sqlite3.connect(path)) as conn, pytest.raises(sqlite3.DatabaseError):
        conn.execute("SELECT * FROM statistics ORDER BY id").fetchall()
    result = _all(path, work)
    got = salvage.hours(work, 1) + salvage.hours(work, 2)
    assert len(got) > 600 if what == "end" else len(got) == 800
    # never the 5-minute rows, which look the same
    assert all(r["sum"] != -9.0 and r["mean"] != -9.0 for r in got)
    assert result["open_end"]


def test_a_broken_name_page_loses_only_its_names(tmp_path: Path) -> None:
    """The list of statistics is read like the hours."""
    path = tmp_path / "old.db"
    _old_file(path, 2, extra=300)
    leaves = _leaves(path, "statistics_meta")
    _break(path, leaves[1])
    left = len(salvage.read_meta(path))
    assert 150 < left < 302
    _break(path, _root(path, "statistics_meta"))
    assert len(salvage.read_meta(path)) == left


def test_nothing_to_read(tmp_path: Path) -> None:
    """Not a database, or one without statistics: said, no error from somewhere below."""
    path = tmp_path / "old.db"
    path.write_bytes(b"\xff" * 3 * PAGE)
    with pytest.raises(salvage.SalvageError) as err:
        salvage.read_meta(path)
    assert err.value.reason == "unreadable"
    with pytest.raises(salvage.SalvageError) as err:
        salvage.collect(path, tmp_path / "w.db", {})
    assert err.value.reason == "no_statistics"
    path.unlink()
    with pytest.raises(salvage.SalvageError) as err:
        salvage.read_meta(path)
    assert err.value.reason == "unreadable"
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY)")
    with pytest.raises(salvage.SalvageError) as err:
        salvage.read_meta(path)
    assert err.value.reason == "no_statistics"


def test_values_that_cannot_be_right(tmp_path: Path) -> None:
    """A readable row can hold garbage: left out, counted."""
    path, work = tmp_path / "old.db", tmp_path / "work.db"
    start = _old_file(path, 50)
    changes = (
        ("sum = 1e200", 1, 3),
        ("sum = NULL", 1, 4),
        ("start_ts = start_ts + 7", 1, 5),
        ("max = 5", 2, 6),
        ("mean = 99", 2, 7),
        ("min = 1e-200", 2, 8),
        ("mean = 'x'", 2, 9),
        ("start_ts = 60", 2, 10),
    )
    with closing(sqlite3.connect(path)) as conn:
        for change, metadata_id, hour in changes:
            conn.execute(
                f"UPDATE statistics SET {change} WHERE metadata_id = ? AND start_ts = ?",
                (metadata_id, start + hour * HOUR),
            )
        # written at a time that cannot be: the row is fine, its time is made up
        conn.execute("UPDATE statistics SET created_ts = 1e11, last_reset_ts = -5 WHERE id = 1")
        conn.commit()
    result = _all(path, work)
    assert result["bad"] == len(changes)
    rows = salvage.hours(work, 1)
    assert len(rows) == 47
    assert len(salvage.hours(work, 2)) == 45
    assert rows[0]["created_ts"] == start + HOUR + 10
    assert rows[0]["last_reset_ts"] is None


def test_a_total_carried_on_is_no_hour(tmp_path: Path) -> None:
    """The row the age limit leaves before a meter's hours: neither brought back nor broken."""
    path, work = tmp_path / "old.db", tmp_path / "work.db"
    start = _old_file(path, 50)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(
            "INSERT INTO statistics (created_ts, metadata_id, start_ts, state, sum) "
            "VALUES (?, 1, ?, 999, 5)",
            (CARRY_TS + HOUR, CARRY_TS),
        )
        conn.commit()
    result = _all(path, work)
    assert result["bad"] == 0
    assert salvage.hours(work, 1)[0]["start"] == start


def test_a_sum_that_jumps_away_and_back() -> None:
    """One broken number in the sums is left out, a real step stays."""
    rows = [
        {"start": n * HOUR, "sum": n / 2, "state": None, "last_reset_ts": None} for n in range(20)
    ]
    rows[7]["sum"] = 9000.0
    assert [r["start"] // HOUR for r in salvage.without_spikes(rows)] == [
        n for n in range(20) if n != 7
    ]
    for n in range(7, 20):
        rows[n]["sum"] = 9000.0 + n / 2
    assert salvage.without_spikes(rows) == rows
    # two hours cannot say which of them is right: one is enough to start from
    assert salvage.without_spikes(rows[:2]) == rows[:1]


def _meter(count: int = 40) -> list[dict[str, Any]]:
    return [
        {"start": n * HOUR, "sum": 100 + n / 2, "state": 1000 + n / 2, "last_reset_ts": None}
        for n in range(count)
    ]


@pytest.mark.parametrize("value", [0.0, 5e8, -3e5, 130.0])
@pytest.mark.parametrize("state", [True, False])
@pytest.mark.parametrize("edge", [0, -1])
def test_a_broken_sum_at_the_edge(edge: int, state: bool, value: float) -> None:
    """All later sums hang on the first and the last one: a wrong one goes."""
    rows = _meter()
    good = [dict(r) for r in rows]
    if not state:
        for row in rows + good:
            row["state"] = None
    rows[edge]["sum"] = value
    left = good[1:] if edge == 0 else good[:-1]
    assert salvage.without_spikes(rows) == left
    # nothing to compare it with but one other hour
    here = {"start_ts": 50 * HOUR, "sum": 0.5, "state": None, "last_reset_ts": None}
    few = rows[:2] if edge == 0 else rows[-2:]
    _base, shift = rescue_fit.join(salvage.without_spikes(few), here, False)
    assert abs(shift) <= 0.5


def test_a_real_step_at_the_edge_stays() -> None:
    """The meter reading says the same, or it is what the device uses in many hours."""
    rows = _meter()
    for name in ("sum", "state"):
        rows[-1][name] += 5000.0
    assert salvage.without_spikes(rows) == rows
    # days between two hours, and a device that was reset
    rows = _meter()
    rows[-1] |= {"start": 239 * HOUR, "sum": 219.5, "state": 3.0}
    assert salvage.without_spikes(rows) == rows
    rows = [{**r, "sum": 7.0} for r in _meter()]
    assert salvage.without_spikes(rows) == rows


def test_a_meter_that_hardly_counts() -> None:
    """One step in all hours is no usual one: without the reading's word the hour goes."""
    rows = [{**r, "sum": 7.0, "state": 7.0} for r in _meter()]
    rows[-1]["sum"] = 5e8
    assert salvage.without_spikes(rows) == rows[:-1]
    rows[-1] |= {"sum": 8.0, "state": 8.0}
    assert salvage.without_spikes(rows) == rows


def test_a_database_from_before_2023(tmp_path: Path) -> None:
    """Times as text, no kind of mean."""
    path, work = tmp_path / "old.db", tmp_path / "work.db"
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(
            "CREATE TABLE statistics_meta (id INTEGER PRIMARY KEY, statistic_id VARCHAR(255), "
            "source VARCHAR(32), unit_of_measurement VARCHAR(255), has_mean BOOLEAN, has_sum BOOLEAN)"
        )
        conn.execute(
            "CREATE TABLE statistics (id INTEGER PRIMARY KEY, created DATETIME, start DATETIME, "
            "mean FLOAT, min FLOAT, max FLOAT, last_reset DATETIME, state FLOAT, sum FLOAT, "
            "metadata_id INTEGER)"
        )
        conn.execute("INSERT INTO statistics_meta VALUES (1, ?, 'recorder', '°C', 1, 0)", (TEMP,))
        conn.executemany(
            "INSERT INTO statistics VALUES (?, ?, ?, 2, 1, 3, NULL, NULL, NULL, 1)",
            [
                (1, "2022-03-01 11:00:12.000000", "2022-03-01 10:00:00.000000"),
                (2, "2022-03-01 12:00:12.000000", "nonsense"),
            ],
        )
        conn.commit()
    assert salvage.read_meta(path)[1]["mean_type"] == 1
    result = _all(path, work)
    assert result["bad"] == 1
    (row,) = salvage.hours(work, 1)
    assert row["start"] == datetime.fromisoformat("2022-03-01T10:00:00+00:00").timestamp()
    assert row["created_ts"] == row["start"] + HOUR + 12


def test_reading_stops(tmp_path: Path) -> None:
    """When asked to, and before the disk is full; no half file stays."""
    path, work = tmp_path / "old.db", tmp_path / "work" / "w.db"
    _old_file(path, 5)
    stop = threading.Event()
    stop.set()
    for args, reason in (((stop,), "stopped"), ((None, 2**62), "no_space")):
        with pytest.raises(salvage.SalvageError) as err:
            salvage.collect(path, work, {1: (0, 1e11, True)}, *args)
        assert err.value.reason == reason
        assert not work.exists()
    assert list(sqlite_pages.table_rows(path, stop=stop)) == []


def test_page_size(tmp_path: Path) -> None:
    """From the header, or the usual one when it cannot be right."""
    path = tmp_path / "x"
    head = b"SQLite format 3\0"
    for size, reserved, expected in (
        (1, 0, (65536, 0)),
        (512, 8, (512, 8)),
        (777, 0, (4096, 0)),
        (0, 0, (4096, 0)),
    ):
        path.write_bytes(head + size.to_bytes(2) + bytes([1, 1, reserved]) + bytes(100))
        assert sqlite_pages.page_size(path) == expected
    path.write_bytes(b"short")
    assert sqlite_pages.page_size(path) == (4096, 0)


def test_every_kind_of_value_from_the_pages(tmp_path: Path) -> None:
    """The page reader and SQLite agree on every way SQLite stores a value."""
    path = tmp_path / "x.db"
    numbers = [0, 1, 2, -1, 127, 200, -200, 40000, 2**23, -(2**31), 2**40, -(2**60), 2**63 - 1]
    values = [*numbers, 1.5, -2.25e300, None, "", "ä", "x" * 300, b"", b"\0\1", "long" * 5000]
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, a, b)")
        ids = [*range(1, len(values)), 2**62]
        conn.executemany("INSERT INTO t VALUES (?, ?, 7)", zip(ids, values, strict=True))
        conn.commit()
        rows = conn.execute("SELECT * FROM t ORDER BY id").fetchall()
    found = {i: r for i, r in sqlite_pages.table_rows(path) if len(r) == 3}
    # the id is not stored in the row; a value of 20,000 characters goes on elsewhere
    assert found == {i: [None, a, b] for i, a, b in rows if a != "long" * 5000}


def test_garbage_in_a_page_is_skipped(tmp_path: Path) -> None:
    """Whatever is in the pages: no error, and only whole records come out."""
    path = tmp_path / "x.db"
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, a, b, c, d)")
        conn.executemany(
            "INSERT INTO t VALUES (?, ?, ?, ?, ?)",
            [(n, n * 1.5, "text" * (n % 9), None, n) for n in range(1, 600)],
        )
        conn.commit()
    whole = path.read_bytes()
    rng = random.Random(1)
    true = dict(sqlite_pages.table_rows(path))
    for _round in range(150):
        broken = bytearray(whole)
        for _ in range(40):
            at = rng.randrange(PAGE, len(broken) - 16)
            size = rng.choice((1, 2, 16))
            broken[at : at + size] = rng.randbytes(size)
        path.write_bytes(broken)
        found = dict(sqlite_pages.table_rows(path))
        assert sum(found.get(i) == row for i, row in true.items()) > 200
    # more rows than fit on a page, and a record that is longer than its page says
    broken = bytearray(whole)
    for start in range(PAGE, len(broken), PAGE):
        broken[start + 3 : start + 5] = b"\xff\xff"
    path.write_bytes(broken)
    assert not set(dict(sqlite_pages.table_rows(path))) - {1}


def test_only_the_missing_rows_from_the_pages(tmp_path: Path) -> None:
    """Rows SQLite read are not read twice, a row deleted by a person stays deleted."""
    ranges = salvage._Ranges([(5, 9), (1, 2), (9, 12), (20, 20)])
    assert [n for n in range(25) if n in ranges] == [1, 2, *range(5, 13), 20]


@pytest.mark.parametrize(
    ("first", "falls", "expected"),
    [
        # the display went on: what it counted in between belongs to the total
        ({"state": 1012.0, "sum": 0.5}, False, (0.0, 11.5)),
        # another device, or one that was reset: only what is known
        ({"state": 3.0, "sum": 0.5}, False, (0.0, 10.0)),
        ({"state": 9000.0, "sum": 0.5}, False, (0.0, 10.0)),
        ({"state": None, "sum": 0.5}, False, (0.0, 10.0)),
        # a balance may go down
        ({"state": 1009.0, "sum": 0.5}, True, (0.0, 8.5)),
        ({"state": 1012.0, "sum": 0.5, "last_reset_ts": 5.0}, False, (0.0, 10.0)),
    ],
)
def test_join(first: dict[str, Any], falls: bool, expected: tuple[float, float]) -> None:
    """The total goes on where the copy ends."""
    rows = [
        {"start": n * HOUR, "sum": n / 2, "state": 1000 + n / 2, "last_reset_ts": None}
        for n in range(21)
    ]
    here = {"start_ts": 30 * HOUR, "last_reset_ts": None, **first}
    assert rescue_fit.join(rows, here, falls) == expected


def test_join_behind_a_total_carried_on() -> None:
    """What the first hour of now used is its sum without the one of deleted hours."""
    rows = [
        {"start": n * HOUR, "sum": n / 2, "state": None, "last_reset_ts": None} for n in range(21)
    ]
    here = {"start_ts": 30 * HOUR, "sum": 80.5, "state": None, "last_reset_ts": None}
    # the copy ends at 10: 10.5 where 80.5 was
    assert rescue_fit.join(rows, here, False, 80.0) == (0.0, -70.0)


def test_join_with_the_same_use_every_hour() -> None:
    """Rounding must not hide that the reading goes on: no jump at the seam."""
    rows, total = [], 0.0
    for n in range(400):
        total += 0.2
        rows.append({"start": n * HOUR, "sum": total, "state": 1000 + total, "last_reset_ts": None})
    first = rows.pop() | {"start_ts": 399 * HOUR}
    base, shift = rescue_fit.join(rows, first, False)
    step = first["sum"] + shift - (rows[-1]["sum"] - base)
    assert step == pytest.approx(0.2)


def test_join_before_a_total_nobody_can_explain() -> None:
    """Hours deleted elsewhere: what is left of the total is not the use of one hour."""
    rows = [
        {"start": n * HOUR, "sum": n / 2, "state": None, "last_reset_ts": None} for n in range(21)
    ]
    here = {"start_ts": 30 * HOUR, "sum": 1800.0, "state": None, "last_reset_ts": None}
    # the copy ends at 10: 10 where 1800 was
    assert rescue_fit.join(rows, here, False) == (0.0, -1790.0)


@pytest.mark.parametrize(
    ("use", "copied", "gap", "total"),
    [(0.5, 1000, 240, 1790), (2, 1000, 72, 5000), (2, 1000, 720, 50000), (0, 1000, 24, 1790)]
    + [(0.5, 1, 24, 1790), (0.5, 1000, 24, 1300)],
)
def test_join_a_long_time_later(use: float, copied: int, gap: int, total: float) -> None:
    """A long gap or a copy without any use does not make a whole total the use of one hour."""
    rows = [
        {"start": n * HOUR, "sum": n * use, "state": None, "last_reset_ts": None}
        for n in range(copied)
    ]
    here = {"start_ts": (copied - 1 + gap) * HOUR, "sum": total, "state": None}
    base, shift = rescue_fit.join(rows, {**here, "last_reset_ts": None, "most": use}, False)
    assert here["sum"] + shift == rows[-1]["sum"] - base


@pytest.mark.parametrize("hours", [1, 30])
def test_join_a_first_hour_that_used_more_than_the_copy_knows(hours: int) -> None:
    """A short copy: its largest use is no limit for a real hour of now."""
    rows = [
        {"start": n * HOUR, "sum": n * 0.2, "state": None, "last_reset_ts": None}
        for n in range(hours)
    ]
    here = {"start_ts": hours * HOUR, "sum": 2.72, "state": None, "last_reset_ts": None}
    here["most"] = 0.3  # the hours after it
    _base, shift = rescue_fit.join(rows, here, False)
    assert here["sum"] + shift - rows[-1]["sum"] == pytest.approx(2.72)


def test_join_a_reading_that_fell() -> None:
    """A meter that only rises was reset or replaced: a lower reading is no use."""
    rows = [
        {"start": n * HOUR, "sum": n / 2, "state": 1000 + n / 2, "last_reset_ts": None}
        for n in range(21)
    ]
    here = {"start_ts": 30 * HOUR, "sum": 0.5, "state": 1009.0, "last_reset_ts": None}
    assert rescue_fit.join(rows, here, False) == (0.0, 10.0)
    assert rescue_fit.join(rows, here, True) == (0.0, 8.5)


def test_join_without_the_first_hours() -> None:
    """The first hours are lost: the total starts at 0 instead of with a jump."""
    rows = [
        {"start": n * HOUR, "sum": n / 2, "state": None, "last_reset_ts": None}
        for n in range(100, 121)
    ]
    here = {"start_ts": 122 * HOUR, "sum": 0.25, "state": None, "last_reset_ts": None}
    assert rescue_fit.join(rows, here, False) == (50.0, 10.0)


# ---- in Home Assistant ----------------------------------------------------


@pytest.fixture
def copy(hass: HomeAssistant) -> Path:
    """A damaged copy with 400 hours that end ten days ago."""
    path = Path(hass.config.path(DAMAGED))
    _old_file(path, 400)
    _break(path, _leaves(path, "statistics")[3], fill=b"\xa5")
    yield path
    path.unlink(missing_ok=True)


def _meta(statistic_id: str, unit: str, *, has_sum: bool) -> dict[str, Any]:
    return {
        "mean_type": StatisticMeanType.NONE if has_sum else StatisticMeanType.ARITHMETIC,
        "has_sum": has_sum,
        "name": None,
        "source": "recorder",
        "statistic_id": statistic_id,
        "unit_of_measurement": unit,
        "unit_class": {"kWh": "energy", "°C": "temperature"}.get(unit),
    }


async def _today(hass: HomeAssistant, meter: str = METER, unit: str = "kWh") -> int:
    """What the new database has: five hours, the meter began at 0 again."""
    start = _top() - 5 * HOUR
    times = [dt_util.utc_from_timestamp(start + h * HOUR) for h in range(5)]
    # the display went on by 20 between the copy's last hour and now
    async_import_statistics(
        hass,
        _meta(meter, unit, has_sum=True),
        [{"start": t, "sum": h / 2, "state": 1219.5 + h / 2} for h, t in enumerate(times)],
    )
    async_import_statistics(
        hass,
        _meta(TEMP, "°C", has_sum=False),
        [{"start": t, "mean": 5.0, "min": 4.0, "max": 6.0} for t in times],
    )
    await async_wait_recording_done(hass)
    return start


async def _hours(hass: HomeAssistant, statistic_id: str) -> list[tuple[Any, ...]]:
    return await database.async_read(
        hass,
        lambda s: [
            tuple(r)
            for r in s.execute(
                text(
                    "SELECT s.start_ts, s.sum, s.mean, s.created_ts FROM statistics s "
                    "JOIN statistics_meta m ON m.id = s.metadata_id "
                    "WHERE m.statistic_id = :sid ORDER BY s.start_ts"
                ),
                {"sid": statistic_id},
            )
        ],
    )


async def test_bring_back_and_undo(hass: HomeAssistant, copy: Path) -> None:
    """The hours go in front, the meter's total runs on; Undo restores what was."""
    coordinator = (await setup_entry(hass)).runtime_data
    start = await _today(hass)
    now = start + 4 * HOUR
    old = (await _hours(hass, METER), await _hours(hass, TEMP))

    assert [c["name"] for c in (await coordinator.rescue.async_sources())["sources"]] == [DAMAGED]
    preview = await coordinator.rescue.async_preview(DAMAGED)
    assert preview["statistics"] == 2 and preview["meters"] == 1
    assert preview["hours"] == 800 - preview["lost"] > 600
    assert preview["left"] == {}
    # looking changes nothing
    assert (await _hours(hass, METER), await _hours(hass, TEMP)) == old

    result = await coordinator.rescue.async_bring(preview["id"])
    assert result["done"] and result["hours"] == preview["hours"] and not result["changed"]
    meter = await _hours(hass, METER)
    assert len(meter) + len(await _hours(hass, TEMP)) == preview["hours"] + 10
    sums = [r[1] for r in meter]
    assert sums == sorted(sums) and sums[0] == 0.0
    # 199.5 in the copy, 20 on the display in between, then as before
    assert sums[-5:] == [219.5, 220.0, 220.5, 221.0, 221.5]
    # the hours do not look like an import made today
    assert meter[0][3] == meter[0][0] + 3610
    assert not list(rescue.work_dir(hass.config.config_dir).glob("*"))

    entry = coordinator.store.data.history[-1]
    assert entry["action"] == rescue.ACTION
    shown = await coordinator.undo.async_preview(result["undo"]["id"])
    assert shown["rescued"] == {"statistics": 2, "copy": DAMAGED, "hours": preview["hours"]}
    undone = await coordinator.undo.async_undo(result["undo"]["id"])
    assert undone["removed"] == preview["hours"]
    assert (await _hours(hass, METER), await _hours(hass, TEMP)) == old
    # once more changes nothing
    assert (await coordinator.undo.async_undo(result["undo"]["id"]))["removed"] == 0
    assert (await _hours(hass, METER))[-1] == (now, 2.0, None, old[0][-1][3])


async def _aged_after_a_rescue(hass: HomeAssistant, coordinator: Any) -> str:
    """Part of the copy's hours are brought back, a night with an age limit follows."""
    data = coordinator.store.data
    data.stats_keep_months, data.stats_limits_applied = 6, [6, None]
    # 6 "months" of 20 days, then of 19
    with (
        patch.object(rescue, "DAYS_PER_MONTH", 20 / 6),
        patch.object(statistics_age, "DAYS_PER_MONTH", 20 / 6),
    ):
        preview = await coordinator.rescue.async_preview(DAMAGED)
        result = await coordinator.rescue.async_bring(preview["id"])
    assert result["done"] and result["statistics"] == 2
    with patch.object(statistics_age, "DAYS_PER_MONTH", 19 / 6):
        assert await coordinator.statistics_age.async_run() > 0
    assert len(await _carried(hass, METER)) == 1
    return str(result["undo"]["id"])


async def test_undo_after_a_night_with_an_age_limit(hass: HomeAssistant, copy: Path) -> None:
    """The total carried on goes with the hours it stood for, and a second rescue works."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _today(hass)
    before = await _hours(hass, METER)
    with patch.object(usage, "async_energy_statistics", AsyncMock(return_value=set())):
        await coordinator.undo.async_undo(await _aged_after_a_rescue(hass, coordinator))
        await async_wait_recording_done(hass)
        assert await _hours(hass, METER) == before
        with patch.object(rescue, "DAYS_PER_MONTH", 20 / 6):
            again = await coordinator.rescue.async_preview(DAMAGED)
    assert METER in [i["statistic_id"] for i in again["items"]]


async def test_undo_in_the_natural_order_with_an_age_limit(hass: HomeAssistant, copy: Path) -> None:
    """Hours deleted by age and brought back are still known as the rescue's."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _today(hass)
    before = (await _hours(hass, METER), await _hours(hass, TEMP))
    with patch.object(usage, "async_energy_statistics", AsyncMock(return_value=set())):
        preview = await coordinator.rescue.async_preview(DAMAGED)
        rescued = (await coordinator.rescue.async_bring(preview["id"]))["undo"]["id"]
        all_hours = await _hours(hass, METER)
        coordinator.store.data.stats_keep_months = 6
        with patch.object(statistics_age, "DAYS_PER_MONTH", 19 / 6):
            aged = (await coordinator.cleanup.async_clean(["statistics_age"]))["undo"]["id"]
        await async_wait_recording_done(hass)
        assert len(await _hours(hass, METER)) < len(all_hours)
        # the other way round the hours of the age limit would come back with a wrong total
        for refused in (coordinator.undo.async_preview, coordinator.undo.async_undo):
            with pytest.raises(HomeAssistantError, match="undo_later"):
                await refused(rescued)
        await coordinator.undo.async_undo(aged)
        await async_wait_recording_done(hass)
        assert await _hours(hass, METER) == all_hours
        assert (await coordinator.undo.async_undo(rescued))["removed"] == preview["hours"]
        await async_wait_recording_done(hass)
    assert (await _hours(hass, METER), await _hours(hass, TEMP)) == before


async def _rescued(hass: HomeAssistant) -> tuple[Any, dict[str, Any], str]:
    coordinator = (await setup_entry(hass)).runtime_data
    await _today(hass)
    preview = await coordinator.rescue.async_preview(DAMAGED)
    return coordinator, preview, (await coordinator.rescue.async_bring(preview["id"]))["undo"]["id"]


async def _age(hass: HomeAssistant, coordinator: Any, days: float) -> str:
    coordinator.store.data.stats_keep_months = 6
    with patch.object(statistics_age, "DAYS_PER_MONTH", days / 6):
        undo_id: str = (await coordinator.cleanup.async_clean(["statistics_age"]))["undo"]["id"]
    await async_wait_recording_done(hass)
    return undo_id


@pytest.fixture
def no_energy() -> Any:
    with patch.object(usage, "async_energy_statistics", AsyncMock(return_value=set())):
        yield


@pytest.mark.usefixtures("no_energy")
@pytest.mark.parametrize("written_between", [False, True])
async def test_undo_when_the_newest_rows_went_by_age(
    hass: HomeAssistant, copy: Path, written_between: bool
) -> None:
    """Their ids cannot be given back: the rescue still knows its hours, all of them."""
    coordinator, preview, rescued = await _rescued(hass)
    full = await _hours(hass, METER)
    aged = await _age(hass, coordinator, 9)
    if written_between:
        start = _top() - 50 * HOUR
        async_import_statistics(
            hass,
            _meta("sensor.fresh", "°C", has_sum=False),
            [
                {"start": dt_util.utc_from_timestamp(start + h * HOUR), "mean": 1.0}
                for h in range(40)
            ],
        )
        await async_wait_recording_done(hass)
    await coordinator.undo.async_undo(aged)
    await async_wait_recording_done(hass)
    assert await _hours(hass, METER) == full
    assert (await coordinator.undo.async_undo(rescued))["removed"] == preview["hours"]
    await async_wait_recording_done(hass)
    assert not {h[0] for h in await _hours(hass, METER)} & {
        h[0] for h in full if h[0] < _top() - 9 * 24 * HOUR
    }


@pytest.mark.usefixtures("no_energy")
async def test_undo_never_guesses_which_hours_are_its_own(hass: HomeAssistant, copy: Path) -> None:
    """Some hours have another id by now and others are gone: nothing is taken, and it says so."""
    coordinator, _preview, rescued = await _rescued(hass)
    before = len(await _hours(hass, METER))

    def scramble(session: Any) -> None:
        meta = session.execute(
            text("SELECT id FROM statistics_meta WHERE statistic_id = :s"), {"s": METER}
        ).scalar()
        ids = (
            session.execute(
                text(
                    "SELECT id FROM statistics WHERE metadata_id = :m AND start_ts > 0 "
                    "ORDER BY start_ts LIMIT 5"
                ),
                {"m": meta},
            )
            .scalars()
            .all()
        )
        newest = session.execute(text("SELECT MAX(id) FROM statistics")).scalar()
        session.execute(text("DELETE FROM statistics WHERE id = :i"), {"i": ids[1]})
        session.execute(
            text("UPDATE statistics SET id = :n WHERE id = :i"), {"n": newest + 9, "i": ids[2]}
        )

    await async_run_on_recorder(hass, lambda i: database.run_write(i, scramble))
    result = await coordinator.undo.async_undo(rescued)
    await async_wait_recording_done(hass)
    assert result["changed"] == 1
    assert len(await _hours(hass, METER)) == before - 1


def _damage(hass: HomeAssistant, undo_id: str) -> None:
    """The end of the file is missing."""
    file = undo.path_for(hass.config.config_dir, undo_id)
    lines = gzip.decompress(file.read_bytes()).splitlines(keepends=True)
    file.write_bytes(gzip.compress(b"".join(lines[:-3])))


@pytest.mark.usefixtures("no_energy")
async def test_a_newer_change_that_cannot_come_back(hass: HomeAssistant, copy: Path) -> None:
    """Hours deleted by age whose file is damaged stay gone: they block nothing."""
    coordinator, _preview, rescued = await _rescued(hass)
    aged = await _age(hass, coordinator, 19)
    with pytest.raises(HomeAssistantError, match=r"undo_later:\d+$"):
        await coordinator.undo.async_preview(rescued)
    _damage(hass, aged)
    await coordinator.undo.async_preview(rescued)
    assert (await coordinator.undo.async_undo(rescued))["removed"]


@pytest.mark.usefixtures("no_energy")
async def test_a_rescue_left_behind_keeps_older_hours_out(hass: HomeAssistant, copy: Path) -> None:
    """Its hours changed and stay, with the raised sums: hours from before must not come back."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _today(hass)
    start = _top() - (24 * 9 + 20) * HOUR
    async_import_statistics(
        hass,
        _meta(METER, "kWh", has_sum=True),
        [
            {"start": dt_util.utc_from_timestamp(start + h * HOUR), "sum": h - 200.0, "state": h}
            for h in range(10)
        ],
    )
    await async_wait_recording_done(hass)
    aged = await _age(hass, coordinator, 9)
    preview = await coordinator.rescue.async_preview(DAMAGED)
    rescued = (await coordinator.rescue.async_bring(preview["id"]))["undo"]["id"]
    with pytest.raises(HomeAssistantError, match="undo_later"):
        await coordinator.undo.async_preview(aged)

    def unit(session: Any) -> None:
        session.execute(
            text("UPDATE statistics_meta SET unit_of_measurement = 'Wh' WHERE statistic_id = :s"),
            {"s": METER},
        )

    await async_run_on_recorder(hass, lambda i: database.run_write(i, unit))
    result = await coordinator.undo.async_undo(rescued)
    assert result["changed"] == 1
    with pytest.raises(HomeAssistantError, match="undo_never"):
        await coordinator.undo.async_preview(aged)
    # the statistic deleted, and the raised sums with it: nothing is in the way any more
    get_instance(hass).async_clear_statistics([METER])
    await async_wait_recording_done(hass)
    assert await coordinator.undo.async_preview(aged)
    assert (await coordinator.undo.async_undo(rescued))["changed"] == 0
    assert not coordinator.undo_files.entry(rescued)["details"]["written"]


async def test_what_stands_in_the_way_of_an_undo(hass: HomeAssistant) -> None:
    """A change that waits for one that never comes back will not come back either."""
    coordinator = (await setup_entry(hass)).runtime_data
    service = coordinator.undo
    first, second, third = "100-aa", "200-bb", "300-cc"
    heads = {
        first: {"created": 100, "spec": {"rescued": [{"statistic_id": "x", "metadata_id": 1}]}},
        second: {"created": 200, "spec": {"statistics": ["x", "y"]}},
        third: {"created": 300, "spec": {"rescued": [{"statistic_id": "y", "metadata_id": 2}]}},
    }
    entries = {
        first: {"details": {"written": {"1": [1, 2]}, "shifted": ["x"]}},
        second: {"details": {}},
        third: {"details": {"written": {"2": [1, 2]}, "shifted": ["y"]}},
    }
    damaged = {third}

    def read(path: Path) -> tuple[Any, ...]:
        if path.name.removesuffix(undo.SUFFIX) in damaged:
            raise undo.UndoError("incomplete")
        return ({}, {}, {})

    with (
        patch.object(undo, "existing", return_value=set(heads)),
        patch.object(undo, "head", lambda p: heads[p.name.removesuffix(undo.SUFFIX)]),
        patch.object(undo, "read_header", read),
        patch.object(coordinator.undo_files, "entry", entries.get),
    ):
        assert await service.async_later(second) == "undo_never:300"
        assert await service.async_later(first) is None
        damaged.clear()
        assert await service.async_later(second) == "undo_later:300"
        assert await service.async_later(first) == "undo_later:200"


async def test_a_copy_in_the_undo_folder_is_no_undo(hass: HomeAssistant, copy: Path) -> None:
    """Somebody put a file there: the Undo of the others goes on."""
    coordinator, _preview, rescued = await _rescued(hass)
    file = undo.path_for(hass.config.config_dir, rescued)
    file.with_name(f"copy{undo.SUFFIX}").write_bytes(b"x")
    file.with_name(f"abc{undo.SUFFIX}").write_bytes(b"x")
    assert undo.existing(hass.config.config_dir) == {rescued}
    assert await coordinator.undo.async_preview(rescued)


@pytest.mark.usefixtures("no_energy")
async def test_a_move_blocked_by_the_old_name_still_goes_first(hass: HomeAssistant) -> None:
    """The statistic made anew under the old name can be deleted: until then the older one waits."""
    coordinator = (await setup_entry(hass)).runtime_data
    now = _top()

    async def add(name: str, ago: int, hours: int) -> None:
        async_import_statistics(
            hass,
            _meta(name, "°C", has_sum=False),
            [
                {"start": dt_util.utc_from_timestamp(now - (ago - h) * HOUR), "mean": 5.0}
                for h in range(hours)
            ],
        )
        await async_wait_recording_done(hass)

    await add(TEMP, 24 * 25, 48)
    await add(TEMP, 20, 5)
    await add("sensor.gone", 24 * 15, 48)
    hass.states.async_set(
        TEMP,
        "20",
        {
            "state_class": "measurement",
            "unit_of_measurement": "°C",
            "device_class": "temperature",
        },
    )
    aged = await _age(hass, coordinator, 19)
    moved = (await coordinator.statistic_move.async_move("sensor.gone", TEMP))["undo"]["id"]
    await add("sensor.gone", 30, 3)
    with pytest.raises(HomeAssistantError, match="undo_later"):
        await coordinator.undo.async_preview(aged)
    with pytest.raises(HomeAssistantError, match="move_undo_taken"):
        await coordinator.undo.async_undo(moved)
    get_instance(hass).async_clear_statistics(["sensor.gone"])
    await async_wait_recording_done(hass)
    await coordinator.undo.async_undo(moved)
    await coordinator.undo.async_undo(aged)
    await async_wait_recording_done(hass)
    assert (len(await _hours(hass, TEMP)), len(await _hours(hass, "sensor.gone"))) == (53, 48)


async def test_undo_of_a_move_before_a_rescue_waits(hass: HomeAssistant, copy: Path) -> None:
    """Both raised the same sums: the newer change goes first, then all is as it was."""
    coordinator = (await setup_entry(hass)).runtime_data
    start = await _today(hass)
    gone = "sensor.gone"
    async_import_statistics(
        hass,
        _meta(gone, "kWh", has_sum=True),
        [
            {"start": dt_util.utc_from_timestamp(start - (72 - h) * HOUR), "sum": h, "state": h}
            for h in range(5)
        ],
    )
    await async_wait_recording_done(hass)
    hass.states.async_set(
        METER,
        "1221.5",
        {"state_class": "total_increasing", "unit_of_measurement": "kWh", "device_class": "energy"},
    )
    before = (await _hours(hass, METER), await _hours(hass, gone))
    moved = (await coordinator.statistic_move.async_move(gone, METER))["undo"]["id"]
    preview = await coordinator.rescue.async_preview(DAMAGED)
    assert METER in [i["statistic_id"] for i in preview["items"]]
    rescued = (await coordinator.rescue.async_bring(preview["id"]))["undo"]["id"]
    with pytest.raises(HomeAssistantError, match="undo_later"):
        await coordinator.undo.async_undo(moved)
    # its file damaged, the rescue can never be undone: said, instead of waiting for it
    file = undo.path_for(hass.config.config_dir, rescued)
    whole = file.read_bytes()
    _damage(hass, rescued)
    with pytest.raises(HomeAssistantError, match=r"undo_never:\d+$"):
        await coordinator.undo.async_undo(moved)
    file.write_bytes(whole)
    await coordinator.undo.async_undo(rescued)
    await coordinator.undo.async_undo(moved)
    await async_wait_recording_done(hass)
    assert (await _hours(hass, METER), await _hours(hass, gone)) == before


@pytest.mark.parametrize("reading", [True, False])
async def test_hours_come_before_a_total_carried_on(
    hass: HomeAssistant, copy: Path, reading: bool
) -> None:
    """The hours brought back take its place, Undo puts it back."""
    coordinator = (await setup_entry(hass)).runtime_data
    start = await _today(hass)

    def carry(instance: Any) -> None:
        def write(session: Any) -> None:
            query = text("SELECT id FROM statistics_meta WHERE statistic_id = :m")
            metadata_id = session.execute(query, {"m": METER}).scalar()
            database.carry_total(session, metadata_id, -3.0, None)
            if not reading:
                session.execute(text("UPDATE statistics SET state = NULL"))

        database.run_write(instance, write)

    assert await async_run_on_recorder(hass, carry)
    before = await _hours(hass, METER)
    preview = await coordinator.rescue.async_preview(DAMAGED)
    assert METER in [i["statistic_id"] for i in preview["items"]]
    result = await coordinator.rescue.async_bring(preview["id"])
    assert result["statistics"] == 2 and not result["changed"]
    await async_wait_recording_done(hass)
    assert await _carried(hass, METER) == []
    changes = await _changes(hass, METER, 60)
    assert min(changes) >= 0
    # without a reading the first hour of now keeps its use: 0 after -3
    assert changes[-5:] == pytest.approx([20.0 if reading else 3.0, 0.5, 0.5, 0.5, 0.5])

    # hours imported in front meanwhile: the total of then has no place any more
    await coordinator.undo.async_undo(result["undo"]["id"])
    await async_wait_recording_done(hass)
    assert await _hours(hass, METER) == before

    preview = await coordinator.rescue.async_preview(DAMAGED)
    result = await coordinator.rescue.async_bring(preview["id"])
    early = dt_util.utc_from_timestamp(start - 2 * HOUR)
    async_import_statistics(
        hass, _meta(METER, "kWh", has_sum=True), [{"start": early, "sum": 1.0, "state": 1.0}]
    )
    await async_wait_recording_done(hass)
    await coordinator.undo.async_undo(result["undo"]["id"])
    await async_wait_recording_done(hass)
    assert await _carried(hass, METER) == []


async def test_home_assistant_goes_on_from_the_new_total(hass: HomeAssistant, copy: Path) -> None:
    """The next statistics run continues the raised sum, and the change per hour has no jump."""
    coordinator = (await setup_entry(hass)).runtime_data
    start = await _today(hass)
    attributes = {"state_class": "total_increasing", "unit_of_measurement": "kWh"}
    attributes["device_class"] = "energy"

    def short(instance: Any) -> None:
        database.run_write(
            instance,
            lambda s: s.execute(
                text(
                    "INSERT INTO statistics_short_term "
                    "(created_ts, metadata_id, start_ts, state, sum) "
                    "SELECT :at, id, :at, 1221.5, 2.0 FROM statistics_meta WHERE statistic_id = :m"
                ),
                {"at": float(_top() - 600), "m": METER},
            ),
        )

    assert await async_run_on_recorder(hass, short)
    preview = await coordinator.rescue.async_preview(DAMAGED)
    await coordinator.rescue.async_bring(preview["id"])
    hass.states.async_set(METER, "1223.5", attributes)
    await async_wait_recording_done(hass)
    period = dt_util.utcnow()
    period = period.replace(minute=period.minute // 5 * 5, second=0, microsecond=0)
    do_adhoc_statistics(hass, start=period)
    await async_wait_recording_done(hass)
    newest = await database.async_read(
        hass,
        lambda s: s.execute(
            text("SELECT sum FROM statistics_short_term ORDER BY start_ts DESC, id DESC LIMIT 1")
        ).scalar(),
    )
    assert newest == 223.5
    found = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        dt_util.utc_from_timestamp(0),
        dt_util.utc_from_timestamp(start + 5 * HOUR),
        {METER},
        "hour",
        None,
        {"change"},
    )
    changes = [r["change"] for r in found[METER]]
    # the hour with what the display counted while no database recorded it
    assert changes[-5] == 20.0
    assert all(0 <= c <= 0.5 * (preview["lost"] + 1) for c in changes[:-5] + changes[-4:])


async def test_the_answer_stays(hass: HomeAssistant, copy: Path) -> None:
    """Asked again, a copy is read again only when something changed."""
    coordinator = (await setup_entry(hass)).runtime_data
    start = await _today(hass)
    first = await coordinator.rescue.async_preview(DAMAGED)
    with patch.object(salvage, "collect", side_effect=AssertionError("read again")):
        again = await coordinator.rescue.async_preview(DAMAGED)
    # the panel sees it also after the page was left
    assert coordinator.rescue.status() == {
        "reading": None,
        "read": DAMAGED,
        "step": "read",
        "share": None,
    }
    assert again == {**first, "free": again["free"]}
    # hours imported in front: another gap to fill
    await _import_older(hass, start - 60 * HOUR)
    changed = await coordinator.rescue.async_preview(DAMAGED)
    assert changed["id"] != first["id"]
    with pytest.raises(HomeAssistantError, match="rescue_expired"):
        await coordinator.rescue.async_bring(first["id"])
    assert (await coordinator.rescue.async_bring(changed["id"]))["done"]
    assert coordinator.rescue.status() == {
        "reading": None,
        "read": None,
        "step": "read",
        "share": None,
    }


async def test_what_stays_in_the_copy(hass: HomeAssistant) -> None:
    """Another unit, no statistic today, no hour yet, another source: counted and named."""
    path = Path(hass.config.path(DAMAGED))
    _old_file(path, 20, extra=2)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("UPDATE statistics_meta SET statistic_id = 'tibber:home' WHERE id = 3")
        conn.commit()
    try:
        coordinator = (await setup_entry(hass)).runtime_data
        await _today(hass, unit="steps")
        preview = await coordinator.rescue.async_preview(DAMAGED)
        assert preview["left"] == {
            "unit": {"count": 1, "names": [METER]},
            "external": {"count": 1, "names": ["tibber:home"]},
        }
        # no statistic today: a successor can be chosen
        assert [o["statistic_id"] for o in preview["olds"]] == ["sensor.other_1"]
        assert [i["statistic_id"] for i in preview["items"]] == [TEMP]

        def empty(instance: Any) -> None:
            database.run_write(instance, lambda s: s.execute(text("DELETE FROM statistics")))

        assert await async_run_on_recorder(hass, empty)
        preview = await coordinator.rescue.async_preview(DAMAGED)
        assert preview["left"]["new"]["names"] == [TEMP]
        assert preview["hours"] == 0
        with pytest.raises(HomeAssistantError, match="rescue_nothing"):
            await coordinator.rescue.async_bring(preview["id"])
    finally:
        path.unlink()


async def test_renamed_since(hass: HomeAssistant, copy: Path) -> None:
    """An entity renamed after the damage gets its hours under the new id."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _today(hass, "sensor.new_name")
    damaged = (await coordinator.rescue.async_sources())["sources"][0]
    coordinator.store.data.renamed = [[METER, "sensor.new_name", damaged["at"] + 5]]
    preview = await coordinator.rescue.async_preview(DAMAGED)
    assert {i["statistic_id"] for i in preview["items"]} == {"sensor.new_name", TEMP}


async def test_not_older_than_the_age_limit(hass: HomeAssistant, copy: Path) -> None:
    """Hours past the limit for old statistics would only wait to be deleted again."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _today(hass)
    data = coordinator.store.data
    data.stats_keep_months, data.stats_limits_applied = 6, [6, None]
    data.stats_forever = [METER]
    with patch.object(rescue, "DAYS_PER_MONTH", 15 / 6):
        preview = await coordinator.rescue.async_preview(DAMAGED)
    firsts = {i["statistic_id"]: i["first"] for i in preview["items"]}
    assert firsts[TEMP] >= _top() - 15 * 24 * HOUR - HOUR
    assert firsts[METER] < firsts[TEMP] - 5 * 24 * HOUR
    with patch(
        "custom_components.storage_manager.usage.async_energy_statistics",
        side_effect=RuntimeError("x"),
    ):
        preview = await coordinator.rescue.async_preview(DAMAGED)
    assert len({i["first"] for i in preview["items"]}) == 1


async def test_changed_since_the_preview(hass: HomeAssistant, copy: Path) -> None:
    """A statistic that is no longer what was shown is left alone, the other gets its hours."""
    coordinator = (await setup_entry(hass)).runtime_data
    start = await _today(hass)
    preview = await coordinator.rescue.async_preview(DAMAGED)

    async def sql(query: str) -> None:
        def job(instance: Any) -> None:
            database.run_write(instance, lambda s: s.execute(text(query), {"s": float(start)}))

        assert await async_run_on_recorder(hass, job)

    await sql("UPDATE statistics SET sum = sum + 1 WHERE sum IS NOT NULL")
    result = await coordinator.rescue.async_bring(preview["id"])
    assert (result["statistics"], result["changed"]) == (1, 1)
    assert len(await _hours(hass, METER)) == 5
    # the preview is used up
    with pytest.raises(HomeAssistantError, match="rescue_expired"):
        await coordinator.rescue.async_bring(preview["id"])
    # and the temperature's own first hour gone
    preview = await coordinator.rescue.async_preview(DAMAGED)
    assert [i["statistic_id"] for i in preview["items"]] == [METER]
    await sql("DELETE FROM statistics WHERE start_ts = :s")
    result = await coordinator.rescue.async_bring(preview["id"])
    assert (result["statistics"], result["changed"]) == (0, 1)


async def test_undo_leaves_another_statistic_alone(hass: HomeAssistant, copy: Path) -> None:
    """Deleted and created anew since, or its unit changed: not the one that got the hours."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _today(hass)
    preview = await coordinator.rescue.async_preview(DAMAGED)
    result = await coordinator.rescue.async_bring(preview["id"])

    def job(instance: Any) -> None:
        database.run_write(
            instance,
            lambda s: s.execute(
                text("UPDATE statistics_meta SET unit_of_measurement = 'x' WHERE has_sum = :t"),
                {"t": True},
            ),
        )

    assert await async_run_on_recorder(hass, job)
    undone = await coordinator.undo.async_undo(result["undo"]["id"])
    assert undone["changed"] == 1 and undone["removed"] > 300
    assert len(await _hours(hass, METER)) > 300


async def test_cut_short(hass: HomeAssistant, copy: Path) -> None:
    """Stopped or failed halfway: what is written has its Undo, reading again brings the rest."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _today(hass)
    before = (await _hours(hass, METER), await _hours(hass, TEMP))
    write = coordinator.rescue._async_one

    async def once(item: dict[str, Any], rows: list[dict[str, Any]]) -> list[int] | None:
        coordinator.rescue.stop()
        return await write(item, rows)

    preview = await coordinator.rescue.async_preview(DAMAGED)
    with patch.object(coordinator.rescue, "_async_one", once):
        result = await coordinator.rescue.async_bring(preview["id"])
    assert not result["done"] and result["statistics"] == 1
    details = coordinator.store.data.history[-1]["details"]
    assert details["failed"] == "stopped" and coordinator.store.data.running is None

    preview = await coordinator.rescue.async_preview(DAMAGED)
    assert preview["statistics"] == 1
    with (
        patch.object(coordinator.rescue, "_async_one", AsyncMock(side_effect=OSError("disk"))),
        pytest.raises(OSError),
    ):
        await coordinator.rescue.async_bring(preview["id"])
    assert coordinator.store.data.history[-1]["details"]["failed"] == "disk"
    # the failed one lists hours it never wrote: nothing to take out
    failed = coordinator.store.data.history[-1]["details"]["undo"]["id"]
    assert (await coordinator.undo.async_undo(failed))["removed"] == 0
    assert (await coordinator.undo.async_undo(result["undo"]["id"]))["removed"] > 300
    assert (await _hours(hass, METER), await _hours(hass, TEMP)) == before


async def _import_older(hass: HomeAssistant, first: int, count: int = 48) -> None:
    async_import_statistics(
        hass,
        _meta(METER, "kWh", has_sum=True),
        [
            {"start": dt_util.utc_from_timestamp(first + n * HOUR), "sum": -30 + n / 4, "state": n}
            for n in range(count)
        ],
    )
    await async_wait_recording_done(hass)


async def test_undo_keeps_hours_imported_since_the_preview(hass: HomeAssistant, copy: Path) -> None:
    """A statistic this run left alone is none of its Undo's business."""
    coordinator = (await setup_entry(hass)).runtime_data
    start = await _today(hass)
    preview = await coordinator.rescue.async_preview(DAMAGED)
    await _import_older(hass, start - 60 * HOUR)
    imported = await _hours(hass, METER)
    assert len(imported) == 53
    result = await coordinator.rescue.async_bring(preview["id"])
    assert (result["statistics"], result["changed"]) == (1, 1)
    undo_id = result["undo"]["id"]
    assert (await coordinator.undo.async_preview(undo_id))["rescued"]["statistics"] == 1
    undone = await coordinator.undo.async_undo(undo_id)
    assert undone["removed"] == result["hours"] and undone["changed"] == 0
    assert await _hours(hass, METER) == imported


async def test_undo_keeps_hours_imported_into_a_gap(hass: HomeAssistant, copy: Path) -> None:
    """Hours imported between the ones brought back stay."""
    coordinator = (await setup_entry(hass)).runtime_data
    start = await _today(hass)
    preview = await coordinator.rescue.async_preview(DAMAGED)
    result = await coordinator.rescue.async_bring(preview["id"])
    await _import_older(hass, start - 60 * HOUR)
    undone = await coordinator.undo.async_undo(result["undo"]["id"])
    assert undone["removed"] == result["hours"]
    assert len(await _hours(hass, METER)) == 53


async def test_undo_of_one_run_keeps_the_other(hass: HomeAssistant, copy: Path) -> None:
    """The first run was stopped, the second brought the rest: each Undo takes back its own."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _today(hass)
    before = (await _hours(hass, METER), await _hours(hass, TEMP))
    write = coordinator.rescue._async_one

    async def once(item: dict[str, Any], rows: list[dict[str, Any]]) -> list[int] | None:
        coordinator.rescue.stop()
        return await write(item, rows)

    preview = await coordinator.rescue.async_preview(DAMAGED)
    with patch.object(coordinator.rescue, "_async_one", once):
        first = await coordinator.rescue.async_bring(preview["id"])
    preview = await coordinator.rescue.async_preview(DAMAGED)
    second = await coordinator.rescue.async_bring(preview["id"])
    both = first["hours"] + second["hours"]
    assert (await coordinator.undo.async_undo(first["undo"]["id"]))["removed"] == first["hours"]
    left = len(await _hours(hass, METER)) + len(await _hours(hass, TEMP))
    assert left == both - first["hours"] + 10
    # brought back again (the rows may get the same ids): not the first run's any more
    preview = await coordinator.rescue.async_preview(DAMAGED)
    third = await coordinator.rescue.async_bring(preview["id"])
    assert (await coordinator.undo.async_undo(first["undo"]["id"]))["removed"] == 0
    for run in (second, third):
        assert (await coordinator.undo.async_undo(run["undo"]["id"]))["removed"] == run["hours"]
    assert (await _hours(hass, METER), await _hours(hass, TEMP)) == before


@pytest.mark.parametrize("committed", [True, False])
async def test_undo_after_a_crash(hass: HomeAssistant, copy: Path, committed: bool) -> None:
    """Home Assistant died while one statistic was written: Undo looks whether it is there."""
    coordinator = (await setup_entry(hass)).runtime_data
    store = coordinator.store
    start = await _today(hass)
    before = (await _hours(hass, METER), await _hours(hass, TEMP))
    notes: list[dict[str, Any]] = []
    save = store.async_mark_running

    async def keep(action: str, details: dict[str, Any], **how: Any) -> None:
        await save(action, details, **how)
        notes.append(copy_module.deepcopy(store.data.running))

    preview = await coordinator.rescue.async_preview(DAMAGED)
    with patch.object(store, "async_mark_running", keep):
        result = await coordinator.rescue.async_bring(preview["id"])
    # as the last save before the end left it: one written, one open
    crashed = notes[-1]
    assert len(crashed["details"]["written"]) == 1 and crashed["details"]["open"]
    store.data.history.pop()
    store.data.undo_meta.clear()
    store.data.running = crashed
    store.log_interrupted()
    undo_id = result["undo"]["id"]
    assert (await coordinator.undo.async_preview(undo_id))["rescued"]["statistics"] == 2
    if committed:
        assert (await coordinator.undo.async_undo(undo_id))["removed"] == result["hours"]
        assert (await _hours(hass, METER), await _hours(hass, TEMP)) == before
        return
    # the open one was never written; something else is there now
    opened = crashed["details"]["open"]

    def job(instance: Any) -> None:
        database.run_write(
            instance,
            lambda s: s.execute(
                text(
                    "DELETE FROM statistics WHERE metadata_id = :m "
                    "AND start_ts < :s AND start_ts > :keep"
                ),
                {"m": opened, "s": float(start), "keep": float(start - 300 * HOUR)},
            ),
        )

    assert await async_run_on_recorder(hass, job)
    names = (METER, TEMP)
    counts = [len(await _hours(hass, n)) for n in names]
    undone = await coordinator.undo.async_undo(undo_id)
    after = [len(await _hours(hass, n)) for n in names]
    assert sorted(b - a for a, b in zip(after, counts, strict=True)) == [0, undone["removed"]]


async def test_a_crash_and_another_run(hass: HomeAssistant, copy: Path) -> None:
    """The open statistic of a crashed run was written by the next one: not the crashed run's."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _today(hass)
    preview = await coordinator.rescue.async_preview(DAMAGED)
    result = await coordinator.rescue.async_bring(preview["id"])
    entry = coordinator.undo_files.entry(result["undo"]["id"])
    key = next(iter(entry["details"]["written"]))
    crashed = {"written": {}, "open": int(key), "undo": {"id": "other"}}
    header = undo.describe(undo.path_for(hass.config.config_dir, result["undo"]["id"]))
    out = await coordinator.rescue.async_revert(header["spec"]["rescued"], 0.0, crashed)
    assert out == {"removed": 0, "changed": 0}


async def test_refusals(hass: HomeAssistant, copy: Path, hass_ws_client) -> None:
    """Each refusal has a key the panel knows; nothing is written."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _today(hass)
    client = await hass_ws_client(hass)

    async def error(command: str, **data: Any) -> str:
        answer = await _ws(client, {"type": f"storage_manager/{command}", **data})
        return answer["error"]["message"]

    listed = await _ws(client, {"type": "storage_manager/rescue_sources"})
    assert listed["result"]["sources"][0]["name"] == DAMAGED
    assert await error("rescue_preview", name="../secrets.yaml") == "rescue_gone"
    assert await error("rescue_statistics", scan="0" * 16) == "rescue_expired"
    hass.set_state(CoreState.starting)
    assert await error("rescue_preview", name=DAMAGED) == "rescue_not_ready"
    hass.set_state(CoreState.running)
    with patch.object(coordinator, "async_schema", AsyncMock(return_value={"ok": False})):
        assert await error("rescue_preview", name=DAMAGED) == "schema_unknown"
    with patch.object(
        salvage, "read_meta", side_effect=salvage.SalvageError("unreadable", "header")
    ):
        assert await error("rescue_preview", name=DAMAGED) == "rescue_unreadable"

    answer = await _ws(client, {"type": "storage_manager/rescue_preview", "name": DAMAGED})
    scan = answer["result"]["id"]
    with patch.object(
        coordinator.safety,
        "async_safety",
        AsyncMock(side_effect=safety.SafetyError("corrupt", "x")),
    ):
        assert (await coordinator.rescue.async_bring(scan))["blocked"] == "corrupt"
    with patch.object(coordinator.rescue, "_space", return_value=2**62):
        assert (await coordinator.rescue.async_bring(scan))["blocked"] == "no_space"
    assert len(await _hours(hass, METER)) == 5
    # still there after a refusal: the yes can be given again
    done = await _ws(client, {"type": "storage_manager/rescue_statistics", "scan": scan})
    assert done["result"]["done"]


async def test_one_reading_at_a_time(hass: HomeAssistant, copy: Path) -> None:
    """Asked again meanwhile, the same reading answers; another copy has to wait."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _today(hass)
    first = asyncio.create_task(coordinator.rescue.async_preview(DAMAGED))
    await asyncio.sleep(0)
    second = asyncio.create_task(coordinator.rescue.async_preview(DAMAGED))
    with pytest.raises(HomeAssistantError, match="rescue_reading"):
        await coordinator.rescue.async_preview("another")
    assert (await first)["id"] == (await second)["id"]


async def test_unload_ends_a_reading(hass: HomeAssistant, copy: Path) -> None:
    """The reading stops, its file goes, and who waits for it hears why."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _today(hass)
    collect = salvage.collect
    begun, go = threading.Event(), threading.Event()

    def slow(*args: Any) -> dict[str, Any]:
        begun.set()
        go.wait(10)
        return collect(*args)

    with patch.object(salvage, "collect", slow):
        reading = asyncio.create_task(coordinator.rescue.async_preview(DAMAGED))
        await hass.async_add_executor_job(begun.wait, 10)
        unload = asyncio.create_task(
            hass.config_entries.async_unload(coordinator.config_entry.entry_id)
        )
        while not coordinator.rescue._stop.is_set():
            await asyncio.sleep(0)
        go.set()
        assert await unload
    with pytest.raises(HomeAssistantError, match="rescue_stopped"):
        await reading
    assert not list(rescue.work_dir(hass.config.config_dir).glob("*.db"))


async def test_the_reading_is_forgotten(hass: HomeAssistant, copy: Path) -> None:
    """After an hour, and with the next start."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _today(hass)
    preview = await coordinator.rescue.async_preview(DAMAGED)
    folder = rescue.work_dir(hass.config.config_dir)
    assert len(list(folder.glob("*.db"))) == 1
    coordinator.rescue._forget()
    async with coordinator.lock:
        await coordinator.rescue._async_expire(None)
    assert len(list(folder.glob("*.db"))) == 1
    # busy when the hour was over: it goes an hour later
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=rescue.KEEP_SCAN + 1))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.rescue.status()["read"] is None
    assert not list(folder.glob("*.db"))
    with pytest.raises(HomeAssistantError, match="rescue_expired"):
        await coordinator.rescue.async_bring(preview["id"])
    (folder / "left.db").write_bytes(b"x")
    assert await hass.config_entries.async_reload(coordinator.config_entry.entry_id)
    assert not list(folder.glob("*.db"))


def test_stopped_while_measuring(tmp_path: Path) -> None:
    """A stop between reading and the answer ends it too."""
    service = rescue.Rescue(None)  # type: ignore[arg-type]
    service.stop()
    with pytest.raises(salvage.SalvageError):
        service._measure(tmp_path, [{}], {}, {}, {}, set())  # type: ignore[typeddict-item]
    with pytest.raises(salvage.SalvageError):
        service._places(tmp_path, [{}])  # type: ignore[typeddict-item]


def test_copies_by_damage(tmp_path: Path) -> None:
    """The newest damage first; a name without a date counts by its file, a folder is none."""
    (tmp_path / "home-assistant_v2.db.corrupt.2025-01-01T00:00:00+00:00").write_bytes(b"1")
    (tmp_path / "home-assistant_v2.db.corrupt.2025-13-41T00:00:00+00:00").write_bytes(b"22")
    (tmp_path / "home-assistant_v2.db.corrupt.folder").mkdir()
    found = rescue_sources.ranked(rescue_sources.find(str(tmp_path), ""), None)
    assert [c["size"] for c in found] == [2, 1]
    assert found[1]["at"] == 1735689600


def test_the_undo_file_says_what_was_added(tmp_path: Path) -> None:
    """A cleanup's file has no such list."""
    assert "rescued" not in undo.Spec().as_dict()
    assert undo.Spec(rescued=[{"a": 1}]).as_dict()["rescued"] == [{"a": 1}]
    assert timedelta(seconds=rescue.KEEP_SCAN) == timedelta(hours=1)


async def test_no_hours_whose_undo_cannot_be_noted(hass: HomeAssistant, copy: Path) -> None:
    """Full at the start: nothing is written. Full later: what went in keeps its Undo."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _today(hass)
    before = (await _hours(hass, METER), await _hours(hass, TEMP))
    preview = await coordinator.rescue.async_preview(DAMAGED)
    with full_disk(), pytest.raises(HomeAssistantError, match="not_saved"):
        await coordinator.rescue.async_bring(preview["id"])
    assert (await _hours(hass, METER), await _hours(hass, TEMP)) == before
    assert not list(undo.undo_dir(hass.config.config_dir).glob("*"))
    assert coordinator.store.data.running is None

    preview = await coordinator.rescue.async_preview(DAMAGED)
    # the note of the run and the one of the first statistic are still written
    with full_disk(2), pytest.raises(HomeAssistantError, match="not_saved"):
        await coordinator.rescue.async_bring(preview["id"])
    details = coordinator.store.data.history[-1]["details"]
    assert details["failed"] == "not_saved" and details["statistics"] == 1
    await coordinator.undo.async_undo(details["undo"]["id"])
    assert (await _hours(hass, METER), await _hours(hass, TEMP)) == before
