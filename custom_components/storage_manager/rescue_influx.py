"""The hours out of our own copy in InfluxDB, for bringing statistics back (rescue.py).

The copy (influx.py) goes on writing after Home Assistant lost its database, so
it holds the lost hours and those of now under the same name. What is missing
now is written into a file like a database of Home Assistant, which is then
read like any other. Nothing is written to InfluxDB.

Each hour in it stands by itself: with the unit it had, under the name the
entity had then.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine, Mapping
from contextlib import closing
from functools import partial
import logging
import math
from pathlib import Path
import shutil
import sqlite3
import threading
import time
from typing import Any, NamedTuple, cast

from homeassistant.core import HomeAssistant

from . import rescue_fit, rescue_sources, salvage, undo
from .influx import BLOCK, TOGETHER
from .influx_client import Connection, InfluxClient, InfluxError
from .store import InfluxState

_LOGGER = logging.getLogger(__name__)

# what the copy is called among the sources: no file can have this name
NAME = "influx:statistics"
HOUR = 3600
# the choice does not wait longer than this for an answer
LOOK_TIMEOUT = 10
# an hour in the file, and again in what is kept of it
HOUR_BYTES = 200

type Renames = list[list[Any]]
type Points = dict[str, dict[int, dict[str, Any]]]


class Wanted(NamedTuple):
    """A statistic there is now, and up to where it misses hours."""

    unit: str | None
    has_sum: bool
    mean_type: int
    # the end of its last gap; None: it has no hour yet, so nothing can be fitted
    end: float | None


async def async_find(
    hass: HomeAssistant, connection: Connection, begins: float | None, copied: InfluxState
) -> rescue_sources.Source | None:
    """The copy, when it holds any hour; raises InfluxError when it cannot be asked."""
    client = InfluxClient(hass, connection, LOOK_TIMEOUT)
    now = time.time()
    until = None
    try:
        async with asyncio.timeout(LOOK_TIMEOUT):
            until = await client.async_newest(begins or now)
            if until is None and await client.async_newest(now) is None:
                return None
    except TimeoutError:
        # version 3 reads many years in small steps: how far it goes shows the reading
        _LOGGER.debug("InfluxDB: looking for the newest hour took too long")
    return {
        "kind": "influx",
        "name": NAME,
        "size": 0,
        "at": until or 0.0,
        # the newest hour before those of now: later ones are there anyway
        "until": until,
        "short": None,
        # at most: every statistic over all the time there is a copy of
        "need": int((until - since) / HOUR + 1) * copied["statistics"] * HOUR_BYTES
        if until is not None and (since := copied["since"]) is not None and since <= until
        else 0,
    }


class Fetch:
    """Writes the hours the copy has and Home Assistant misses into a file."""

    def __init__(
        self,
        hass: HomeAssistant,
        connection: Connection,
        wanted: Mapping[str, Wanted],
        renamed: Renames,
        stop: threading.Event,
        done: Callable[[float], None],
    ) -> None:
        self._hass = hass
        self._client = InfluxClient(hass, connection)
        self._wanted = wanted
        self._renamed = renamed
        # only the names that were given up need a look at the time
        self._given_up = {str(old) for old, _new, _when in renamed}
        self._stop = stop
        self._done = done
        self._asking: asyncio.Task[object] | None = None

    def abort(self) -> None:
        """End a wait for an answer that does not come."""
        if self._asking is not None:
            self._asking.cancel()

    async def _async_ask[T](self, question: Coroutine[Any, Any, T]) -> T:
        """An answer of InfluxDB, unless the reading is told to stop."""
        if self._stop.is_set():
            question.close()
            raise salvage.SalvageError("stopped")
        asking = self._hass.async_create_task(question)
        self._asking = cast(asyncio.Task[object], asking)
        try:
            return await asking
        except asyncio.CancelledError:
            if self._stop.is_set():
                raise salvage.SalvageError("stopped") from None
            raise
        finally:
            self._asking = None

    def _owner(self, name: str, at: float) -> str:
        """The statistic of now an hour of a series belongs to."""
        return undo.follow(self._renamed, name, at) if name in self._given_up else name

    async def async_run(self, target: Path, keep_free: int) -> None:
        """Raises SalvageError with the reason."""
        run = self._hass.async_add_executor_job
        end = max((w.end for w in self._wanted.values() if w.end is not None), default=0.0)
        file = _File(self._wanted, self._owner, target, keep_free)
        try:
            await run(file.create)
            first = int(salvage.OLDEST // BLOCK)
            blocks = range(first, math.ceil(end / BLOCK))
            for number in blocks:
                start, until = number * BLOCK, min((number + 1) * BLOCK, int(end))
                names = list(await self._async_ask(self._client.async_totals(start, until)))
                file.seen.update(names)
                # under its own name first: what was copied over from the old one is the same
                names = sorted(
                    (n for n in names if self._asks(n, start)), key=lambda n: n in self._given_up
                )
                for at in range(0, len(names), TOGETHER):
                    some = names[at : at + TOGETHER]
                    points = await self._async_ask(self._client.async_points(some, start, until))
                    await run(partial(file.add, {n: points.get(n, {}) for n in some}))
                self._done((number - first + 1) / len(blocks))
            await run(file.finish)
        except InfluxError as err:
            _LOGGER.debug("InfluxDB: %s (%s)", err.key, err.detail)
            raise salvage.SalvageError("influx", err.key) from err
        except (OSError, sqlite3.Error) as err:
            raise salvage.SalvageError("no_space", str(err)) from err
        finally:
            await run(file.close)

    def _asks(self, name: str, start: float) -> bool:
        """Whether an hour of the series from ``start`` on can be missing now."""
        here = self._wanted.get(self._owner(name, start)) or self._wanted.get(name)
        if here is None:
            return ":" not in name  # its entity is gone: a successor can be chosen
        return here.end is not None and here.end > start


def _kind(point: dict[str, Any]) -> tuple[bool, int]:
    """Whether an hour is of a meter, and what kind of mean it has."""
    mean = 0 if point.get("mean") is None else 1 if point.get("mean_weight") is None else 2
    return point.get("sum") is not None, mean


class _File:
    """The hours as a database of Home Assistant; everything here is blocking."""

    def __init__(
        self,
        wanted: Mapping[str, Wanted],
        owner: Callable[[str, float], str],
        target: Path,
        keep_free: int,
    ) -> None:
        self._wanted = wanted
        self._owner = owner
        self._target = target
        self._keep_free = keep_free
        self._conn: sqlite3.Connection | None = None
        # every series of the copy
        self.seen: set[str] = set()
        # statistic -> its id here and the unit its hours are in
        self._known: dict[str, tuple[int, str | None]] = {}
        # entities that are gone, as their first hour was
        self._gone: dict[str, Wanted] = {}
        # those with hours of another kind, or in a unit that cannot be converted
        self._other: set[str] = set()

    def create(self) -> None:
        self._target.parent.mkdir(parents=True, exist_ok=True)
        # used in one thread after the other, never in two at once
        self._conn = sqlite3.connect(self._target, check_same_thread=False)
        self._conn.executescript(
            "PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;"
            "CREATE TABLE statistics_meta (id INTEGER PRIMARY KEY, statistic_id TEXT, "
            "unit_of_measurement TEXT, has_sum INTEGER, mean_type INTEGER);"
            f"CREATE TABLE statistics (id INTEGER PRIMARY KEY, metadata_id INTEGER, "
            f"start_ts REAL, last_reset_ts REAL, {' REAL, '.join(salvage.VALUES)} REAL, "
            "UNIQUE (metadata_id, start_ts));"
        )

    def add(self, points: Points) -> None:
        """Keep the hours that fit what their statistic is now, and those of entities now gone."""
        assert self._conn is not None
        rows = []
        for series, hours in points.items():
            for at, point in hours.items():
                name = self._owner(series, at)
                here = self._here(name, point)
                if here is None or here.end is None or at >= here.end:
                    continue
                kept = self._fitted(name, here, point)
                if kept is not None:
                    rows.append((kept[0], at, point.get("last_reset"), *kept[1:]))
        if shutil.disk_usage(self._target.parent).free < self._keep_free:
            raise salvage.SalvageError("no_space")
        columns = ("metadata_id", "start_ts", "last_reset_ts", *salvage.VALUES)
        self._conn.executemany(
            f"INSERT OR IGNORE INTO statistics ({', '.join(columns)}) "  # noqa: S608 - fixed names
            f"VALUES ({', '.join('?' * len(columns))})",
            rows,
        )

    def _here(self, name: str, point: dict[str, Any]) -> Wanted | None:
        """What the statistic is now, or was when its entity is gone."""
        if name in self._wanted or ":" in name:
            return self._wanted.get(name)
        if name not in self._gone:
            self._gone[name] = Wanted(point.get("unit"), *_kind(point), math.inf)
        return self._gone[name]

    def _fitted(self, name: str, here: Wanted, point: dict[str, Any]) -> tuple[Any, ...] | None:
        """The id and the values of an hour; None: it is of another kind."""
        unit = point.get("unit")
        if _kind(point) != (here.has_sum, here.mean_type):
            self._differs(name)
            return None
        if name not in self._known and rescue_fit.converter(unit, here.unit) is not None:
            self._known[name] = (len(self._known) + 1, unit)
        number, to = self._known.get(name, (0, None))
        convert = rescue_fit.converter(unit, to) if number else None
        if convert is None:
            self._differs(name)
            return None
        return (
            number,
            *(
                v if (v := point.get(key)) is None or key == "mean_weight" else convert(v)
                for key in salvage.VALUES
            ),
        )

    def _differs(self, name: str) -> None:
        """An hour stays out; of an entity that is gone the others still count."""
        if name not in self._gone:
            self._other.add(name)

    def finish(self) -> None:
        """Say what each statistic is, also of those nothing was taken from."""
        assert self._conn is not None
        rows: list[tuple[Any, ...]] = [
            (number, name, unit, here.has_sum, here.mean_type)
            for name, (number, unit) in self._known.items()
            if (here := self._wanted.get(name) or self._gone[name])
        ]
        # a kind Home Assistant does not have fits none of now
        other: list[tuple[str, str | None, bool, int]] = [
            (name, None, False, -1) for name in sorted(self._other)
        ]
        for name in sorted({self._owner(s, 0) for s in self.seen} - set(self._known) - self._other):
            now = self._wanted.get(name)
            if now is None:
                other.append((name, None, False, 0))
            elif now.end is None:
                other.append((name, now.unit, now.has_sum, now.mean_type))
        rows += [(len(self._known) + n, *line) for n, line in enumerate(other, 1)]
        self._conn.executemany("INSERT INTO statistics_meta VALUES (?, ?, ?, ?, ?)", rows)
        self._conn.commit()

    def close(self) -> None:
        if self._conn is not None:
            with closing(self._conn):
                self._conn = None
