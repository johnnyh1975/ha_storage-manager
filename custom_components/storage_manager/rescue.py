"""Bring long-term statistics back from another database file.

After damage Home Assistant starts an empty database and leaves the old one as
``home-assistant_v2.db.corrupt.<time>``: the graphs and the Energy dashboard
begin anew. salvage.py reads what is left of the hours in that copy, or in any
other database rescue_sources.py finds; here they go to where hours are missing
now.

Only for statistics that exist now and are of the same kind, and only hours they
do not have: those before the first one, and those in a gap between two others.
No value of today is replaced. Another unit of the same kind (Wh and kWh) is
converted. What the copy knows beyond that is counted and named, not written.

A meter's sum started again at 0 in the new database. The sums of now are
raised by the total of the copy plus what the meter counted in between (its
reading then and now), so no graph has a jump where the two meet. When the
reading says more than the meter ever used in that time, it is another device
or was reset: then nothing is made up for the time in between. How hours fit into
a gap is told in rescue_fit.py.

Hours of an entity that is gone stay out until the person says which one goes on
for it (rescue_successors.py).

One statistic can get hours in several places: each is an item of its own, all
of them are written in one transaction.

The rows keep the time they were first written, so they do not look imported.

Each statistic is one transaction on the recorder thread; between two of them
Home Assistant records as usual. Nothing is deleted, so there is no backup:
the undo file lists, before the first write, what each statistic is to get.
Which ones got it, and as which rows, is saved with the activity after each
statistic (``written``; ``open`` is the one being written, should Home
Assistant stop right then). Undo deletes only these rows and lowers the sums
of only these statistics: hours imported meanwhile or brought by another run
stay.
"""

from __future__ import annotations

import asyncio
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Collection
import contextlib
from copy import deepcopy
from itertools import groupby
import logging
from pathlib import Path
import secrets
import threading
import time
from typing import TYPE_CHECKING, Any, NotRequired, TypedDict

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, CoreState, HassJob, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.recorder import get_instance
from sqlalchemy import column, table, text
from sqlalchemy.orm import Session

from . import (
    database,
    rescue_backups,
    rescue_fit,
    rescue_influx,
    rescue_sources,
    rescue_successors,
    safety,
    salvage,
    undo,
)
from . import usage as usage_mod
from .const import CARRY_TS, STATISTICS_KNOWN
from .errors import raise_if_busy
from .influx_client import InfluxError
from .recorder_tasks import async_run_on_recorder
from .statistics_age import DAYS_PER_MONTH, Status

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator

_LOGGER = logging.getLogger(__name__)

ACTION = "statistics_rescued"
WORK_DIR = ".storage/storage_manager/rescue"
HOUR = 3600
# a row with its two indexes, generously
ROW_BYTES = 200
# what was read is thrown away when nobody goes on with it
KEEP_SCAN = 3600
CHUNK = 5000
# ids in the file that was read, of hours put together from several entities
JOINED = 2**40
# hours looked up with one query
EDGES = 200
DAY = 86400

_COLUMNS = ("metadata_id", "start_ts", *salvage.KEPT)
_STATISTICS = table("statistics", *(column(name) for name in _COLUMNS))


class Waiting(TypedDict):
    """What the panel shows while a file is read, and after it."""

    reading: str | None
    read: str | None
    # fetch: the database is taken out of a backup, or the hours out of InfluxDB;
    # read: its hours are read
    step: str
    # how much of this step is done, 0 to 1
    share: float | None


class Segment(TypedDict):
    """A stretch of the timeline: ``back``, ``gap`` (stays empty) or ``now``."""

    kind: str
    start: float
    end: float


class Here(TypedDict):
    """A statistic as it is now."""

    id: int
    unit: str | None
    has_sum: bool
    mean_type: int
    # its first hour; None: it has none yet
    first: float | None
    # the total carried on for hours deleted by age, and its reading
    carry: tuple[float, float | None] | None
    # where hours are missing: the hours of now on both sides, oldest first
    gaps: list[tuple[float, float]]


class Match(TypedDict):
    """A statistic of the copy and the one of now it belongs to."""

    statistic_id: str
    metadata_id: int
    # its id in the copy
    old_id: int
    unit: str | None
    # the unit in the copy
    old_unit: str | None
    sum: bool
    before: float
    carry: tuple[float, float | None] | None
    gaps: list[tuple[float, float]]


class Item(TypedDict):
    """What a statistic gets in one place."""

    statistic_id: str
    metadata_id: int
    old_id: int
    unit: str | None
    old_unit: str | None
    sum: bool
    # the hour of now in front of the gap; None: these come before all of now
    after: float | None
    # the hour of now behind them
    before: float
    # the total carried on before, or that of the hour in front of the gap
    carry: tuple[float, float | None] | None
    # taken off the hours of the copy, added to all sums of now (join)
    base: float
    shift: float
    # what they were fitted to: the first sum of now, or the step of the sums
    # over the gap; None: nothing to fit the hours to
    start_sum: float | None
    rows: int
    first: float
    last: float
    # from when to when there are hours, without the holes of a day and more
    stretches: list[tuple[float, float]]
    # put together from several entities, and in the unit of now already;
    # whether any of them had another one
    joined: NotRequired[bool]
    converted: NotRequired[bool]


class ShownItem(TypedDict):
    """A statistic in the preview."""

    statistic_id: str
    rows: int
    first: float
    last: float
    # a meter, whose total runs on; on the Energy dashboard; in another unit then
    meter: bool
    energy: bool
    converted: bool


class Left(TypedDict):
    """Statistics of the copy that stay there, for one reason."""

    count: int
    names: list[str]


class Brings(TypedDict):
    """What the hours that come back come to."""

    statistics: int
    hours: int
    meters: int
    energy: int
    first: float | None
    last: float | None
    items: list[ShownItem]
    # where most statistics lost their hours, and what comes back there
    timeline: list[Segment]
    # whole days that stay empty there
    missing_days: int
    # statistics whose hours are converted to the unit of now
    converted: int
    need: int
    free: int


class Preview(rescue_sources.Source, Brings):
    """What a copy would bring back."""

    id: str
    # what the copy knows and stays there: how many, and which
    left: dict[str, Left]
    # entities that are gone: a successor can take their hours
    olds: list[rescue_successors.Shown]
    lost: int
    open_end: bool
    bad: int
    whole: bool


class Scan(TypedDict):
    """A copy that was read and waits for the yes."""

    id: str
    copy: rescue_sources.Source
    work: Path
    items: list[Item]
    hours: int
    # what the answer hangs on
    basis: Any
    answer: Preview
    # for choosing successors: what there is now, what was matched without them,
    # the entities that are gone, and how meters and ages are to be taken
    now: dict[str, Here]
    matches: dict[str, Match]
    plain: list[Item]
    olds: list[rescue_successors.Old]
    falls: set[str]
    energy: set[str]
    since: Callable[[str], float]


class Brought(TypedDict, total=False):
    """What writing the hours did, or why it did not run."""

    blocked: str
    detail: str | None
    # False: it was stopped, reading the copy again brings the rest
    done: bool
    statistics: int
    hours: int
    # no longer what was shown: left as they are
    changed: int
    undo: undo.Saved


class Taken(TypedDict):
    """What Undo took back."""

    removed: int
    # no longer the statistic that got the hours
    changed: int


def work_dir(config_dir: str) -> Path:
    """Where the hours read from a copy wait for the yes."""
    return Path(config_dir) / WORK_DIR


def clear_work(config_dir: str) -> None:
    """Delete what an earlier reading left behind (blocking)."""
    folder = work_dir(config_dir)
    if folder.is_dir() and not folder.is_symlink():
        for path in folder.glob("*.db*"):
            path.unlink(missing_ok=True)


def _begins(session: Session) -> float | None:
    """The first hour of the recorder's own statistics; others fill themselves far back."""
    # the first of each by its index: looking through all hours would take long
    value = session.execute(
        text(
            "SELECT MIN(began) FROM (SELECT (SELECT MIN(s.start_ts) FROM statistics s "
            "WHERE s.metadata_id = m.id AND s.start_ts > :carry) AS began "
            "FROM statistics_meta m WHERE m.source = 'recorder') AS firsts"
        ),
        {"carry": CARRY_TS},
    ).scalar()
    return float(value) if value is not None else None


def _now(session: Session) -> dict[str, Here]:
    """The statistics of entities as they are now, each with its first hour."""
    out: dict[str, Here] = {}
    for row in session.execute(
        text(
            "SELECT id, statistic_id, unit_of_measurement, has_sum, mean_type "
            "FROM statistics_meta WHERE source = 'recorder'"
        )
    ).mappings():
        out[str(row["statistic_id"])] = {
            "id": int(row["id"]),
            "unit": row["unit_of_measurement"],
            "has_sum": bool(row["has_sum"]),
            "mean_type": int(row["mean_type"] or 0),
            "first": None,
            "carry": None,
            "gaps": [],
        }
    by_id = {item["id"]: item for item in out.values()}
    for metadata_id, first in session.execute(
        text(
            "SELECT metadata_id, MIN(start_ts) FROM statistics "
            "WHERE start_ts > :carry GROUP BY metadata_id"
        ),
        {"carry": CARRY_TS},
    ):
        if metadata_id in by_id and first is not None:
            by_id[metadata_id]["first"] = float(first)
    for metadata_id, total, state in session.execute(
        text("SELECT metadata_id, sum, state FROM statistics WHERE start_ts = :carry"),
        {"carry": CARRY_TS},
    ):
        if metadata_id in by_id and total is not None:
            by_id[metadata_id]["carry"] = (float(total), state)
    for metadata_id, after, before in session.execute(
        text(
            "SELECT metadata_id, after_ts, start_ts FROM ("
            "SELECT metadata_id, start_ts, LAG(start_ts) OVER "
            "(PARTITION BY metadata_id ORDER BY start_ts) AS after_ts "
            "FROM statistics WHERE start_ts > :carry) hours "
            "WHERE start_ts - after_ts > :hour ORDER BY metadata_id, start_ts"
        ),
        {"carry": CARRY_TS, "hour": HOUR},
    ):
        if metadata_id in by_id:
            by_id[metadata_id]["gaps"].append((float(after), float(before)))
    return out


def _misses_until(here: Here) -> float | None:
    """The end of the last place where hours are missing; None: it has none yet to fit them to."""
    return here["gaps"][-1][1] if here["gaps"] else here["first"]


def _edges(
    session: Session, wanted: dict[int, list[tuple[float, float]]]
) -> dict[int, dict[float, rescue_fit.Edge]]:
    """The hours of now around gaps, of meters: by statistic and start."""
    out: dict[int, dict[float, rescue_fit.Edge]] = {}
    for metadata_id, gaps in wanted.items():
        starts = sorted({start for gap in gaps for start in gap})
        found = out.setdefault(metadata_id, {})
        for i in range(0, len(starts), EDGES):
            names = {f"s{n}": start for n, start in enumerate(starts[i : i + EDGES])}
            for row in session.execute(
                text(
                    "SELECT start_ts, state, sum, last_reset_ts FROM statistics "  # noqa: S608 - fixed text
                    "WHERE metadata_id = :m AND sum IS NOT NULL "
                    f"AND start_ts IN ({', '.join(f':{n}' for n in names)})"
                ),
                {"m": metadata_id, **names},
            ).mappings():
                found[float(row["start_ts"])] = {
                    "start": float(row["start_ts"]),
                    "state": row["state"],
                    "sum": float(row["sum"]),
                    "last_reset_ts": row["last_reset_ts"],
                }
    return out


def _first_sum(session: Session, metadata_id: int) -> rescue_fit.First | None:
    """The first hour of a meter that has a sum, and the largest use of those after it."""
    rows = (
        session.execute(
            text(
                "SELECT start_ts, state, sum, last_reset_ts FROM statistics "
                "WHERE metadata_id = :m AND sum IS NOT NULL AND start_ts > :carry "
                "ORDER BY start_ts LIMIT :hours"
            ),
            {"m": metadata_id, "carry": CARRY_TS, "hours": rescue_fit.FIRST_HOURS},
        )
        .mappings()
        .all()
    )
    if not rows:
        return None
    return {
        "start_ts": rows[0]["start_ts"],
        "state": rows[0]["state"],
        "sum": rows[0]["sum"],
        "last_reset_ts": rows[0]["last_reset_ts"],
        "most": rescue_fit.most_used([{**r, "start": r["start_ts"]} for r in rows]),
    }


def _run_on(work: Path, matches: list[Match], falls: set[str]) -> None:
    """Join the sums of several databases in what was read (blocking)."""
    for match in matches:
        if match["sum"]:
            rows = salvage.hours(work, match["old_id"])
            joined = rescue_fit.one_total(rows, match["statistic_id"] in falls)
            salvage.change_sums(
                work, match["old_id"], [b for a, b in zip(rows, joined, strict=True) if a != b]
            )


def _read(work: Path, item: Match | Item) -> list[salvage.Hour]:
    """The hours of one statistic in the unit of now (blocking)."""
    rows = salvage.hours(work, item["old_id"])
    if item["old_unit"] == item["unit"]:
        return rows
    convert = rescue_fit.converter(item["old_unit"], item["unit"])
    if convert is None:  # pragma: no cover - _match takes none of these
        raise salvage.SalvageError("expired")
    return rescue_fit.converted(rows, convert)


def _kept(
    work: Path, item: Item, read: dict[int, list[salvage.Hour]] | None = None
) -> list[salvage.Hour]:
    """The hours that go to one place, in the unit of now (blocking).

    ``read`` keeps what was read for the next place of the same statistic.
    """
    read = {} if read is None else read
    if (hours := read.get(item["old_id"])) is None:
        hours = _read(work, item)
        if item["sum"] and not item.get("joined"):
            hours = salvage.without_spikes(hours)
        read[item["old_id"]] = hours
    return [hour for hour in hours if item["first"] <= hour["start"] <= item["last"]]


def _stretches(rows: list[salvage.Hour]) -> list[tuple[float, float]]:
    """From when to when there are hours; only holes of a day and more part them."""
    return _merged([(row["start"], row["start"] + HOUR) for row in rows])


def _merged(spans: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The time that any of these cover, by start."""
    out: list[tuple[float, float]] = []
    for start, end in sorted(spans):
        if out and start - out[-1][1] < DAY:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out


def _item(
    match: Match, rows: list[salvage.Hour], after: float | None = None, before: float | None = None
) -> Item:
    """What a statistic gets in one place, its sums not fitted yet."""
    return {
        "statistic_id": match["statistic_id"],
        "metadata_id": match["metadata_id"],
        "old_id": match["old_id"],
        "unit": match["unit"],
        "old_unit": match["old_unit"],
        "sum": match["sum"],
        "after": after,
        "before": match["before"] if before is None else before,
        "carry": match["carry"] if after is None else None,
        "base": 0.0,
        "shift": 0.0,
        "start_sum": None,
        "rows": len(rows),
        "first": rows[0]["start"],
        "last": rows[-1]["start"],
        "stretches": _stretches(rows),
    }


def shown_items(items: list[Item], energy: Collection[str] = ()) -> list[ShownItem]:
    """One line for each statistic, however many places its hours go to."""
    out: dict[str, ShownItem] = {}
    for item in items:
        line = out.setdefault(
            item["statistic_id"],
            {
                "statistic_id": item["statistic_id"],
                "rows": 0,
                "first": item["first"],
                "last": item["last"],
                "meter": item["sum"],
                "energy": item["statistic_id"] in energy,
                "converted": False,
            },
        )
        line["converted"] |= item.get("converted", item["old_unit"] != item["unit"])
        line["rows"] += item["rows"]
        line["first"] = min(line["first"], item["first"])
        line["last"] = max(line["last"], item["last"])
    return list(out.values())


def timeline(items: list[Item], begins: float, now: float) -> tuple[list[Segment], int]:
    """The place where most statistics get hours back, and whole days that stay empty.

    Statistics are as old as their entities. What they have in common is where
    their hours stopped and began again.
    """
    if not items:
        return [], 0
    places: dict[tuple[float | None, float], list[Item]] = {}
    for item in items:
        places.setdefault((item["after"], item["before"]), []).append(item)
    (after, before), lot = max(
        places.items(), key=lambda p: (len(p[1]), sum(i["rows"] for i in p[1]))
    )
    covered = _merged([span for item in lot for span in item["stretches"]])
    first, last = covered[0][0], covered[-1][1]
    out: list[Segment] = []
    days = 0

    def add(kind: str, start: float, end: float) -> None:
        out.append({"kind": kind, "start": start, "end": end})

    if after is not None:
        add("now", min(begins, after), after + HOUR)
        if first - (after + HOUR) >= DAY:
            add("gap", after + HOUR, first)
            days += int((first - after - HOUR) // DAY)
    for number, (start, end) in enumerate(covered):
        if number:
            add("gap", covered[number - 1][1], start)
            days += int((start - covered[number - 1][1]) // DAY)
        add("back", start, end)
    if before - last >= DAY:
        add("gap", last, before)
        days += int((before - last) // DAY)
    add("now", before, max(now, before + HOUR))
    return out, days


class Rescue:
    """Reads a damaged copy, shows what is in it and brings it back."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        self._c = coordinator
        self._stop = threading.Event()
        self._reading: tuple[str, asyncio.Task[Preview]] | None = None
        self._scan: Scan | None = None
        self._forget: CALLBACK_TYPE | None = None
        self._share: float | None = None
        # one choice of successors after the other
        self._choosing = asyncio.Lock()
        self._fetch: rescue_backups.Fetch | rescue_influx.Fetch | None = None

    # ---- reading ---------------------------------------------------------

    async def async_sources(self, *, backups: bool = False) -> rescue_sources.Sources:
        """The files there are, the best one first.

        With ``backups`` also what has to be asked for elsewhere: the backups of
        all locations, and the copy in InfluxDB.
        """
        hass = self._c.hass
        found = await hass.async_add_executor_job(
            rescue_sources.find, hass.config.config_dir, str(get_instance(hass).db_url or "")
        )
        begins = await database.async_read(hass, _begins)
        if backups:
            found += await rescue_backups.async_find(hass, begins)
        away = False
        if backups and (connection := await self._c.influx.async_connection()) is not None:
            copied = self._c.store.data.influx
            try:
                copy = await rescue_influx.async_find(hass, connection, begins, copied)
            except InfluxError as err:
                _LOGGER.debug("InfluxDB: %s (%s)", err.key, err.detail)
                away = True
            else:
                found += [copy] if copy is not None else []
        return {
            "sources": rescue_sources.ranked(found, begins),
            "begins": begins,
            "free": int(self._c.data["disk"]["free"]),
            "influx_away": away,
        }

    def _now_reading(self) -> tuple[str, asyncio.Task[Preview]] | None:
        """The copy being read; one whose answer is there no longer counts."""
        return None if self._reading is None or self._reading[1].done() else self._reading

    def status(self) -> Waiting:
        """Which copy is being read, or was read and waits for a yes."""
        reading = self._now_reading()
        return {
            "reading": reading[0] if reading is not None else None,
            "read": self._scan["copy"]["name"] if self._scan is not None else None,
            "step": "fetch" if self._fetch is not None else "read",
            "share": self._share if reading is not None else None,
        }

    async def async_preview(self, name: str, key: str | None = None) -> Preview:
        """Read a copy and say what it would bring back. Changes nothing.

        Reading a large file takes minutes. Who asks again meanwhile (the panel
        after a lost connection) gets the answer of the same reading, and who
        asks later the one that was read, while nothing changed that it hangs on.
        ``key`` opens an encrypted backup; it is not kept.
        """
        if self._c.hass.state is not CoreState.running:
            raise HomeAssistantError("rescue_not_ready")
        if (reading := self._now_reading()) is not None:
            running, task = reading
            if running != name:
                raise HomeAssistantError("rescue_reading")
            return await asyncio.shield(task)
        raise_if_busy(self._c.lock)
        # before the reading begins: a stop from now on is meant for it
        self._stop.clear()
        task = self._c.hass.async_create_background_task(
            self._async_read(name, key), "storage_manager_rescue_read"
        )
        self._reading = (name, task)
        self._share = None

        @callback
        def ended(done: asyncio.Task[Preview]) -> None:
            if self._reading is not None and self._reading[1] is done:
                self._reading = None
            if not done.cancelled():
                done.exception()  # seen, also when nobody waits for it any more
            self._c.notify()

        task.add_done_callback(ended)
        self._c.notify()  # the panel shows it, also after the page was left
        return await asyncio.shield(task)

    async def _async_read(self, name: str, key: str | None) -> Preview:
        hass = self._c.hass
        config_dir = hass.config.config_dir
        backup = name.startswith(rescue_backups.PREFIX)
        influx = name == rescue_influx.NAME
        there = await self.async_sources(backups=backup or influx)
        copy = next((c for c in there["sources"] if c["name"] == name), None)
        if copy is None:
            raise HomeAssistantError(
                "rescue_influx" if influx and there["influx_away"] else "rescue_gone"
            )
        if not (await self._c.async_schema())["ok"]:
            raise HomeAssistantError("schema_unknown")
        work = work_dir(config_dir) / f"{secrets.token_hex(8)}.db"
        now = await database.async_read(hass, _now)
        since, energy, limits = await self._async_since()
        basis = deepcopy((copy, now, energy, limits, self._c.store.data.renamed))
        if self._scan is not None and self._scan["basis"] == basis:
            self._keep()
            return {**self._scan["answer"], "free": int(self._c.data["disk"]["free"])}
        await self.async_forget()
        path = Path(config_dir) / name
        # names changed since then are followed
        seen = copy["at"] if copy["kind"] == "corrupt" else copy["until"] or copy["at"]
        if influx:
            # followed already, hour by hour (rescue_influx.py)
            seen = time.time()
        readable = path
        try:
            if backup or influx:
                readable = work.with_name(f"{work.stem}-source.db")
                await (
                    self._async_fetch_influx(readable, now)
                    if influx
                    else self._async_fetch(copy, readable, key)
                )
            elif copy["kind"] == "file":
                readable = await hass.async_add_executor_job(
                    rescue_sources.prepare, path, work, self._stop, safety.MIN_FREE
                )
            known = await hass.async_add_executor_job(salvage.read_meta, readable)
            wanted, matches, left, olds = self._match(known, now, since, seen)
            found = await hass.async_add_executor_job(
                salvage.collect, readable, work, wanted, self._stop, safety.MIN_FREE, self._done
            )
        except salvage.SalvageError as err:
            if err.reason not in ("stopped", "key_needed", "key_wrong"):
                _LOGGER.warning("%s could not be read: %s", name, err)
            raise HomeAssistantError(f"rescue_{err.reason}") from err
        finally:
            if readable != path:
                await hass.async_add_executor_job(rescue_sources.drop, readable)
        firsts = await database.async_read(
            hass,
            lambda s: {
                i["metadata_id"]: _first_sum(s, i["metadata_id"]) for i in matches if i["sum"]
            },
        )
        falls = {
            s.entity_id
            for s in hass.states.async_all("sensor")
            if s.attributes.get("state_class") == "total"
        }
        meters = {i["metadata_id"] for i in matches if i["sum"]}
        try:
            if influx:
                await hass.async_add_executor_job(_run_on, work, matches, falls)
            places = await hass.async_add_executor_job(self._places, work, matches)
            edges = await database.async_read(
                hass, lambda s: _edges(s, {m: g for m, g in places.items() if m in meters})
            )
            items, bad = await hass.async_add_executor_job(
                self._measure, work, matches, firsts, places, edges, falls
            )
            spans = await hass.async_add_executor_job(salvage.spans, work)
        except salvage.SalvageError as err:
            raise HomeAssistantError(f"rescue_{err.reason}") from err
        names = {m["old_id"]: m["statistic_id"] for m in matches}
        left["old"] = [names[i] for i in found["older"] if i in names]
        # without an hour there is nothing to give to a successor
        left["missing"] += [o["statistic_id"] for o in olds if o["old_id"] not in spans]
        answer: Preview = {
            "id": work.stem,
            **copy,
            **self._brings(items, now, energy),
            "left": {k: {"count": len(v), "names": sorted(v)} for k, v in left.items() if v},
            "olds": rescue_successors.shown(olds, spans, energy),
            "lost": found["lost"],
            "open_end": found["open_end"],
            "bad": found["bad"] + bad,
            "whole": found["whole"],
        }
        self._scan = {
            "id": work.stem,
            "copy": copy,
            "work": work,
            "items": items,
            "hours": answer["hours"],
            "basis": basis,
            "answer": answer,
            "now": now,
            "matches": {m["statistic_id"]: m for m in matches},
            "plain": items,
            "olds": olds,
            "falls": falls,
            "energy": energy,
            "since": since,
        }
        self._keep()
        return answer

    def _brings(self, items: list[Item], now: dict[str, Here], energy: set[str]) -> Brings:
        """What these items come to; puts them in the order of the preview."""
        shown = sorted(
            shown_items(items, energy),
            key=lambda i: (not i["energy"], -i["rows"], i["statistic_id"]),
        )
        rank = {line["statistic_id"]: n for n, line in enumerate(shown)}
        # the places of one statistic stay together, oldest first
        items.sort(key=lambda i: (rank[i["statistic_id"]], i["first"]))
        hours = sum(i["rows"] for i in items)
        begins = min((h["first"] for h in now.values() if h["first"] is not None), default=0.0)
        segments, missing_days = timeline(items, begins, time.time())
        return {
            "statistics": len(shown),
            "hours": hours,
            "meters": sum(i["meter"] for i in shown),
            "energy": sum(i["energy"] for i in shown),
            "converted": sum(i["converted"] for i in shown),
            "first": min((i["first"] for i in items), default=None),
            "last": max((i["last"] for i in items), default=None),
            "items": shown,
            "timeline": segments,
            "missing_days": missing_days,
            "need": self._space(hours),
            "free": int(self._c.data["disk"]["free"]),
        }

    # ---- old entities ----------------------------------------------------

    def _read_as(self, scan_id: str) -> Scan:
        """What was read, while it is still what the panel shows."""
        if self._scan is None or self._scan["id"] != scan_id or self._now_reading() is not None:
            raise HomeAssistantError("rescue_expired")
        return self._scan

    def successors(self, scan_id: str, statistic_id: str) -> list[rescue_successors.Successor]:
        """The entities of now that could go on for an old one, the most similar name first."""
        scan = self._read_as(scan_id)
        old = next((o for o in scan["olds"] if o["statistic_id"] == statistic_id), None)
        if old is None:
            raise HomeAssistantError("rescue_expired")
        found = [
            (rescue_successors.closeness(statistic_id, state.entity_id), state)
            for state in self._c.hass.states.async_all("sensor")
            if self._takes(scan, old, state.entity_id)
        ]
        found.sort(key=lambda f: (-f[0], f[1].entity_id))
        return [{"entity_id": s.entity_id, "name": s.name} for _, s in found]

    def _takes(self, scan: Scan, old: rescue_successors.Old, entity_id: str) -> bool:
        """Whether an entity of now can go on for an old one: same kind, and hours of its own."""
        here = scan["now"].get(entity_id)
        return (
            here is not None
            and here["first"] is not None
            and (here["has_sum"], here["mean_type"]) == (old["sum"], old["mean_type"])
            and rescue_fit.converter(old["unit"], here["unit"]) is not None
            and rescue_successors.live(self._c.hass, entity_id)
        )

    async def async_assign(self, scan_id: str, pairs: dict[str, str]) -> Preview:
        """The preview with these successors (old entity -> one of now) and no others.

        Changes nothing but what was read: the answer has a new id to say yes to.
        """
        async with self._choosing:
            scan = self._read_as(scan_id)
            raise_if_busy(self._c.lock)
            olds = {o["statistic_id"]: o for o in scan["olds"]}
            chosen: dict[str, list[rescue_successors.Old]] = {}
            for name, entity_id in pairs.items():
                if name not in olds or not self._takes(scan, olds[name], entity_id):
                    raise HomeAssistantError("rescue_expired")
                chosen.setdefault(entity_id, []).append(olds[name])
            hass = self._c.hass
            now = {name: scan["now"][name] for name in chosen}
            facts = await database.async_read(
                hass,
                lambda s: {
                    name: (
                        _first_sum(s, here["id"]),
                        rescue_successors.per_day(s, here["id"], time.time()),
                    )
                    for name, here in now.items()
                    if here["has_sum"]
                },
            )
            roles = await usage_mod.async_energy_roles(hass) if chosen else {}
            try:
                items, lines = await hass.async_add_executor_job(
                    self._put_together, scan, chosen, facts, roles
                )
            except salvage.SalvageError as err:
                raise HomeAssistantError(f"rescue_{err.reason}") from err
            if self._scan is not scan:
                raise HomeAssistantError("rescue_expired")
            answer: Preview = {
                **scan["answer"],
                **self._brings(items, scan["now"], scan["energy"]),
                "id": secrets.token_hex(8),
                "olds": [
                    lines.get(o["statistic_id"]) or rescue_successors.unchosen(o)
                    for o in scan["answer"]["olds"]
                ],
            }
            self._scan = {
                **scan,
                "id": answer["id"],
                "items": items,
                "hours": answer["hours"],
                "answer": answer,
            }
            self._keep()
            return answer

    def _put_together(
        self,
        scan: Scan,
        chosen: dict[str, list[rescue_successors.Old]],
        facts: dict[str, tuple[rescue_fit.First | None, float | None]],
        roles: dict[str, str],
    ) -> tuple[list[Item], dict[str, rescue_successors.Shown]]:
        """The items with the hours of the chosen old entities in front (blocking)."""
        shown = {o["statistic_id"]: o for o in scan["answer"]["olds"]}
        items = list(scan["plain"])
        lines: dict[str, rescue_successors.Shown] = {}
        kept: dict[int, list[salvage.Hour]] = {}
        for name, olds in chosen.items():
            here = scan["now"][name]
            front = next(
                (i for i in items if i["statistic_id"] == name and i["after"] is None), None
            )
            first, per_day = facts.get(name, (None, None))
            own = [] if front is None else _kept(scan["work"], front)
            before = here["first"]
            if before is None:  # pragma: no cover - _takes lets none of these through
                raise salvage.SalvageError("expired")
            put, told = rescue_successors.bring_together(
                scan["work"],
                {
                    "statistic_id": name,
                    "unit": here["unit"],
                    "before": before,
                    "first": first,
                    "carried": here["carry"][0] if here["carry"] else 0.0,
                    "falls": name in scan["falls"],
                    "since": scan["since"](name),
                    "own": own,
                    "fit": (front["base"], front["shift"]) if front is not None else (0.0, 0.0),
                    "per_day": per_day,
                    "role": roles.get(name),
                },
                [(old, shown[old["statistic_id"]]) for old in olds],
                roles,
                scan["copy"]["kind"] == "influx",
            )
            lines.update({line["statistic_id"]: line for line in told})
            if put is None:
                continue
            number = JOINED + len(kept)
            kept[number] = put["rows"]
            item: Item = {
                "statistic_id": name,
                "metadata_id": here["id"],
                "old_id": number,
                "unit": here["unit"],
                "old_unit": here["unit"],
                "sum": here["has_sum"],
                "after": None,
                "before": before,
                "carry": here["carry"],
                "base": 0.0,
                "shift": put["shift"],
                "start_sum": float(first["sum"]) if first is not None else None,
                "rows": len(put["rows"]),
                "first": put["rows"][0]["start"],
                "last": put["rows"][-1]["start"],
                "stretches": _stretches(put["rows"]),
                "joined": True,
                "converted": put["converted"]
                or (front is not None and front["old_unit"] != front["unit"]),
            }
            items = [*(i for i in items if i is not front), item]
        salvage.put(scan["work"], kept, JOINED)
        return items, lines

    async def _async_fetch(
        self, copy: rescue_sources.Source, target: Path, key: str | None
    ) -> None:
        self._fetch = rescue_backups.Fetch(self._c.hass, copy, self._stop, self._done)
        try:
            await self._fetch.async_run(target, key, safety.MIN_FREE)
        finally:
            self._fetch = None
            self._share = None

    async def _async_fetch_influx(self, target: Path, now: dict[str, Here]) -> None:
        connection = await self._c.influx.async_connection()
        if connection is None:
            raise salvage.SalvageError("gone")
        wanted = {
            name: rescue_influx.Wanted(
                here["unit"], here["has_sum"], here["mean_type"], _misses_until(here)
            )
            for name, here in now.items()
        }
        renamed = self._c.store.data.renamed
        self._fetch = rescue_influx.Fetch(
            self._c.hass, connection, wanted, renamed, self._stop, self._done
        )
        try:
            await self._fetch.async_run(target, safety.MIN_FREE)
        finally:
            self._fetch = None
            self._share = None

    def _done(self, share: float) -> None:
        """How far the reading is (called from its thread)."""
        self._share = share

    def _keep(self) -> None:
        """What was read stays for an hour from now."""
        if self._forget is not None:
            self._forget()
        self._forget = async_call_later(
            self._c.hass, KEEP_SCAN, HassJob(self._async_expire, cancel_on_shutdown=True)
        )

    def _space(self, hours: int) -> int:
        """Room the hours need on this disk (none when the database is on a server)."""
        if database.on_server(self._c.hass):
            return 0
        return int(hours * ROW_BYTES + safety.MIN_FREE)

    async def _async_since(self) -> tuple[Any, set[str], Status | None]:
        """From when on each statistic is kept: older hours would only go again.

        Also the Energy dashboard's statistics and the limits this follows.
        """
        status = self._c.statistics_age.status()
        try:
            energy = await usage_mod.async_energy_statistics(self._c.hass)
        except Exception:  # noqa: BLE001 - without it nothing is left out for its age
            _LOGGER.debug("Energy dashboard statistics not readable", exc_info=True)
            return (lambda _sid: 0.0), set(), None
        forever = set(status["forever"])
        now = time.time()

        def since(statistic_id: str) -> float:
            months = status["energy_months" if statistic_id in energy else "stats_months"]
            if not status["active"] or months is None or statistic_id in forever:
                return 0.0
            return float(now - months * DAYS_PER_MONTH * DAY)

        return since, energy, status

    def _match(
        self, known: dict[int, salvage.Meta], now: dict[str, Here], since: Any, seen: float
    ) -> tuple[
        dict[int, tuple[float, float, bool]],
        list[Match],
        dict[str, list[str]],
        list[rescue_successors.Old],
    ]:
        """Which statistic of the copy belongs to which one of now, and which to none."""
        wanted: dict[int, tuple[float, float, bool]] = {}
        items: list[Match] = []
        left: dict[str, list[str]] = {"missing": [], "unit": [], "new": [], "external": []}
        left["bare"] = []
        olds: list[rescue_successors.Old] = []
        taken: set[str] = set()

        def gone(old_id: int, meta: salvage.Meta) -> None:
            """A successor can take its hours."""
            if not meta["has_sum"] and meta["mean_type"] not in (1, 2):
                left["missing"].append(meta["statistic_id"])
                return
            wanted[old_id] = (0.0, time.time(), meta["has_sum"])
            olds.append(
                {
                    "old_id": old_id,
                    "statistic_id": meta["statistic_id"],
                    "unit": meta["unit_of_measurement"],
                    "sum": meta["has_sum"],
                    "mean_type": meta["mean_type"],
                }
            )

        for old_id, meta in known.items():
            old_name = meta["statistic_id"]
            if ":" in old_name:
                # its integration writes it with sums of its own
                left["external"].append(old_name)
                continue
            name = undo.follow(self._c.store.data.renamed, old_name, seen)
            here = now.get(name)
            if here is None and self._without_statistic(name):
                left["bare"].append(old_name)
            elif here is None:
                gone(old_id, meta)
            elif (meta["has_sum"], meta["mean_type"]) != (here["has_sum"], here["mean_type"]) or (
                rescue_fit.converter(meta["unit_of_measurement"], here["unit"]) is None
            ):
                left["unit"].append(old_name)
            elif name in taken:
                gone(old_id, meta)
            elif (first := here["first"]) is None or (end := _misses_until(here)) is None:
                left["new"].append(old_name)
            else:
                taken.add(name)
                wanted[old_id] = (since(name), end, meta["has_sum"])
                items.append(
                    {
                        "statistic_id": name,
                        "metadata_id": here["id"],
                        "old_id": old_id,
                        "unit": here["unit"],
                        "old_unit": meta["unit_of_measurement"],
                        "sum": here["has_sum"],
                        "before": first,
                        "carry": here["carry"],
                        "gaps": here["gaps"],
                    }
                )
        return wanted, items, left, olds

    def _without_statistic(self, entity_id: str) -> bool:
        """Whether the entity is there and works, only without a statistic."""
        state = self._c.hass.states.get(entity_id)
        return state is not None and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)

    def _places(self, work: Path, matches: list[Match]) -> dict[int, list[tuple[float, float]]]:
        """The gaps the copy has hours for, by the statistic of now (blocking)."""
        out: dict[int, list[tuple[float, float]]] = {}
        for match in matches:
            if self._stop.is_set():
                raise salvage.SalvageError("stopped")
            if not match["gaps"]:
                continue
            starts = salvage.starts(work, match["old_id"])
            out[match["metadata_id"]] = [
                (after, before)
                for after, before in match["gaps"]
                if bisect_right(starts, after) < bisect_left(starts, before)
            ]
        return out

    def _measure(
        self,
        work: Path,
        matches: list[Match],
        firsts: dict[int, rescue_fit.First | None],
        places: dict[int, list[tuple[float, float]]],
        edges: dict[int, dict[float, rescue_fit.Edge]],
        falls: set[str],
    ) -> tuple[list[Item], int]:
        """What each statistic gets, and how its sums fit together (blocking).

        Also how many hours are left out because their sum is a broken number.
        """
        out: list[Item] = []
        bad = 0
        for match in matches:
            if self._stop.is_set():
                raise salvage.SalvageError("stopped")
            raw = _read(work, match)
            rows = salvage.without_spikes(raw) if match["sum"] and raw else raw
            down = match["statistic_id"] in falls
            bad += len(raw) - len(rows)
            starts = [row["start"] for row in rows]
            head = rows[: bisect_left(starts, match["before"])]
            if head:
                item = _item(match, head)
                first = firsts.get(match["metadata_id"])
                if first is not None:
                    item["base"], item["shift"] = rescue_fit.join(
                        head, first, down, match["carry"][0] if match["carry"] else 0.0
                    )
                    item["start_sum"] = float(first["sum"])
                out.append(item)
            most = rescue_fit.most_used(rows) if match["sum"] else 0.0
            around = edges.get(match["metadata_id"], {})
            for after, before in places.get(match["metadata_id"], ()):
                at = bisect_right(starts, after)
                inside = rows[at : bisect_left(starts, before)]
                if not inside:
                    continue
                item = _item(match, inside, after, before)
                if match["sum"]:
                    front, behind = around.get(after), around.get(before)
                    if front is None or behind is None:
                        continue  # a meter without a total there: nothing to fit them to
                    same = rows[at - 1] if at and starts[at - 1] == after else None
                    item["base"], item["shift"] = rescue_fit.fit_gap(
                        inside, same, front, behind, most, down
                    )
                    item["start_sum"] = behind["sum"] - front["sum"]
                    item["carry"] = (front["sum"], front["state"])
                out.append(item)
        return out, bad

    async def _async_expire(self, _now: Any) -> None:
        self._forget = None
        if self._c.lock.locked():
            # not while its hours may be being written: an hour later again
            self._keep()
            return
        await self.async_forget()
        self._c.notify()

    async def async_forget(self) -> None:
        """Throw away what was read from a copy."""
        self._scan = None
        if self._forget is not None:
            self._forget()
            self._forget = None
        await self._c.hass.async_add_executor_job(clear_work, self._c.hass.config.config_dir)

    async def async_close(self) -> None:
        """The entry unloads, no hours are being written any more."""
        if self._reading is not None:
            with contextlib.suppress(HomeAssistantError):  # it was told to stop
                await asyncio.shield(self._reading[1])
        await self.async_forget()

    async def async_stop_reading(self) -> Waiting:
        """End a reading the person no longer wants; what was read before it is gone too."""
        if (reading := self._now_reading()) is not None:
            self.stop()
            with contextlib.suppress(HomeAssistantError):
                await asyncio.shield(reading[1])
        return self.status()

    def stop(self) -> None:
        """Home Assistant stops or the entry unloads: end after the current step."""
        self._stop.set()
        if self._fetch is not None:
            # it may wait for a location that does not answer
            self._fetch.abort()

    # ---- writing ---------------------------------------------------------

    async def async_bring(self, scan_id: str) -> Brought:
        """Write the hours the preview ``scan_id`` showed."""
        scan = self._read_as(scan_id)
        if self._choosing.locked():
            raise HomeAssistantError("rescue_expired")
        if not scan["items"]:
            raise HomeAssistantError("rescue_nothing")
        raise_if_busy(self._c.lock)
        async with self._c.lock:
            self._stop.clear()
            try:
                try:
                    await self._c.safety.async_safety(skip_backup=True, backup_needed=False)
                except safety.SafetyError as err:
                    return {"blocked": err.reason, "detail": err.detail}
                need = self._space(scan["hours"])
                if int(self._c.data["disk"]["free"]) < need:
                    return {"blocked": "no_space", "detail": str(need)}
                result = await self._async_write(scan)
            finally:
                self._c.invalidate(*STATISTICS_KNOWN)
                self._c.set_busy(None)
        await self.async_forget()
        self._c.schedule_reanalysis()
        await self._c.async_refresh()
        return result

    async def _async_write(self, scan: Scan) -> Brought:
        hass = self._c.hass
        self._c.set_busy("rescue")
        undo_id = undo.new_id()
        path = undo.path_for(hass.config.config_dir, undo_id)
        rescued: list[undo.RescuedHours] = [
            {
                "statistic_id": i["statistic_id"],
                "metadata_id": i["metadata_id"],
                "unit": i["unit"],
                "rows": i["rows"],
                "first": i["first"],
                "last": i["last"],
                "before": i["before"],
                "shift": i["shift"],
                "carry": i["carry"],
            }
            for i in scan["items"]
        ]
        for line, item in zip(rescued, scan["items"], strict=True):
            if item["after"] is not None:
                line["gap"] = True
        spec = undo.Spec(rescued=rescued)
        info = await database.async_read(hass, lambda s: undo.export(s, path, spec))
        done = {"statistics": 0, "hours": 0, "changed": 0}
        written: dict[str, list[int]] = {}
        note: dict[str, Any] = {
            **done,
            "written": written,
            "open": None,
            # whose sums it raises: these can only be undone newest first
            # (hours in a gap stand on the sums in front of it)
            "shifted": sorted(
                {
                    i["statistic_id"]
                    for i in scan["items"]
                    if i["shift"] or (i["sum"] and i["after"] is not None)
                }
            ),
            "copy": scan["copy"]["name"],
            # which entity of now went on for which old one
            "successors": {
                o["statistic_id"]: o["target"] for o in scan["answer"]["olds"] if o["brought"]
            },
            "undo": {"id": undo_id, "bytes": info["bytes"], "rows": info["rows"]},
        }
        try:
            await self._c.store.async_mark_running(ACTION, note, or_stop=True)
        except HomeAssistantError:
            await self._c.undo_files.async_drop(note["undo"])
            raise
        failed: str | None = "stopped"
        try:
            for metadata_id, places in groupby(scan["items"], key=lambda i: i["metadata_id"]):
                if self._stop.is_set():
                    break
                items = list(places)
                rows = await hass.async_add_executor_job(self._rows, scan["work"], items)
                note["open"] = metadata_id
                await self._c.store.async_mark_running(ACTION, note, or_stop=True)
                ids = await self._async_one(items, rows)
                if ids is not None:
                    written.update(ids)
                    done["statistics"] += 1
                    done["hours"] += sum(len(r) for r in rows)
                else:
                    done["changed"] += 1
                note.update(done, open=None)
            else:
                failed = None
        except Exception as err:
            failed = str(err)[:200] or type(err).__name__
            raise
        finally:
            # also when it was cut short: what is written stays, with its Undo,
            # and reading the copy again brings the rest
            self._c.store.data.running = None
            self._c.store.log(ACTION, 0, {**note, **({"failed": failed} if failed else {})})
        return {
            "done": failed is None,
            "statistics": done["statistics"],
            "hours": done["hours"],
            "changed": done["changed"],
            "undo": note["undo"],
        }

    @staticmethod
    def _rows(work: Path, items: list[Item]) -> list[list[dict[str, Any]]]:
        """The rows of one statistic as they go into the database, for each place (blocking).

        In a gap the sums still count from the hour in front of it.
        """
        out = []
        read: dict[int, list[salvage.Hour]] = {}
        for item in items:
            rows = []
            for hour in _kept(work, item, read):
                row: dict[str, Any] = {
                    **hour,
                    "metadata_id": item["metadata_id"],
                    "start_ts": hour["start"],
                }
                del row["start"]
                if item["base"]:
                    row["sum"] -= item["base"]
                rows.append(row)
            out.append(rows)
        return out

    async def _async_one(
        self, items: list[Item], rows: list[list[dict[str, Any]]]
    ) -> dict[str, list[int]] | None:
        """Write one statistic, all its places or none: the first and last id of the new rows.

        None when it is no longer what was shown.
        """
        out: list[dict[str, list[int]] | None] = []

        def write(session: Session) -> dict[str, list[int]] | None:
            # all are looked at before the first write: then none is done by half
            if not all(_as_shown(session, item) for item in items):
                return None
            return {
                undo.rescued_key(item["metadata_id"], item["before"], item["after"] is not None): (
                    _write_place(session, item, place)
                )
                for item, place in zip(items, rows, strict=True)
            }

        def job(instance: Any) -> None:
            out.append(database.run_write(instance, write))

        if not await async_run_on_recorder(self._c.hass, job):  # pragma: no cover
            raise HomeAssistantError("rescue_unavailable")
        return out[-1]

    # ---- undo ------------------------------------------------------------

    async def async_revert(
        self, items: list[undo.RescuedHours], since: float, details: dict[str, Any]
    ) -> Taken:
        """Delete the rows a rescue wrote and lower the sums again.

        ``details`` is its entry in the activity. What was taken back is taken
        off it at once: doing this twice changes nothing, also when the hours
        were brought back once more in between.
        """
        result: Taken = {"removed": 0, "changed": 0}
        written = details.get("written") or {}
        opened = details.get("open")
        for item in items:
            key = undo.rescued_key(item["metadata_id"], item["before"], item.get("gap", False))
            ids = written.get(key)
            if ids is None and (opened != item["metadata_id"] or self._by_another(key, details)):
                continue  # this run did not get to it, or left it as it was
            name = undo.follow(self._c.store.data.renamed, str(item["statistic_id"]), since)
            out: list[int | None] = []

            def job(
                instance: Any,
                item: undo.RescuedHours = item,
                name: str = name,
                ids: list[int] | None = ids,
                out: list[int | None] = out,
            ) -> None:
                out.append(database.run_write(instance, lambda s: _take_back(s, item, name, ids)))

            if not await async_run_on_recorder(self._c.hass, job):  # pragma: no cover
                raise HomeAssistantError("undo_unavailable")
            if out[-1] is None:
                pass  # the whole statistic was deleted, and the raised sums with it
            elif out[-1]:
                result["removed"] += out[-1]
            elif ids is not None:
                result["changed"] += 1
                continue
            written.pop(key, None)
            if ids is None:
                details["open"] = None
            await self._c.store.async_save()
        return result

    def _by_another(self, key: str, details: dict[str, Any]) -> bool:
        """Whether another run is known to have written this statistic."""
        data = self._c.store.data
        return any(
            key in (other.get("written") or {})
            for entry in (*data.history, *data.undo_meta.values())
            if (other := entry.get("details") or {}).get("undo") != details.get("undo")
        )


def _as_shown(session: Session, item: Item) -> bool:
    """Whether the place where hours go is still what the preview saw."""
    here = session.execute(
        text("SELECT statistic_id, unit_of_measurement FROM statistics_meta WHERE id = :m"),
        {"m": item["metadata_id"]},
    ).first()
    if here is None or tuple(here) != (item["statistic_id"], item["unit"]):
        return False
    rows = session.execute(
        text(
            "SELECT start_ts, sum FROM statistics "
            "WHERE metadata_id = :m AND start_ts > :carry AND start_ts >= :after "
            "AND start_ts <= :before ORDER BY start_ts LIMIT 3"
        ),
        {
            "m": item["metadata_id"],
            "carry": CARRY_TS,
            "after": CARRY_TS if item["after"] is None else item["after"],
            "before": item["before"],
        },
    ).all()
    edges = [item["before"]] if item["after"] is None else [item["after"], item["before"]]
    if [float(r[0]) for r in rows] != edges:
        return False
    if item["start_sum"] is None:
        return True
    if item["after"] is None:
        first = _first_sum(session, item["metadata_id"])
        return first is not None and abs(float(first["sum"]) - item["start_sum"]) <= 1e-6
    if rows[0][1] is None or rows[1][1] is None:
        return False
    return rescue_fit.near(float(rows[1][1]) - float(rows[0][1]), item["start_sum"])


def _write_place(session: Session, item: Item, rows: list[dict[str, Any]]) -> list[int]:
    """Write the hours of one place: the first and the last id of the new rows."""
    span = {
        "m": item["metadata_id"],
        "after": CARRY_TS if item["after"] is None else item["after"],
        "before": item["before"],
    }
    if item["shift"]:
        _raise_sums(session, item["metadata_id"], item["before"], item["shift"])
    if item["after"] is None:
        # the hours come before the first one now: no total is carried on to it any more
        database.drop_carried_total(session, item["metadata_id"])
    elif item["sum"]:
        # read here: hours that came in front of all may just have raised it
        front = session.execute(
            text("SELECT sum FROM statistics WHERE metadata_id = :m AND start_ts = :after"), span
        ).scalar_one()
        rows = [{**row, "sum": row["sum"] + float(front)} for row in rows]
    for i in range(0, len(rows), CHUNK):
        session.execute(_STATISTICS.insert(), rows[i : i + CHUNK])
    # nothing was there before: all rows there are new
    ids = session.execute(
        text(
            "SELECT MIN(id), MAX(id) FROM statistics "
            "WHERE metadata_id = :m AND start_ts > :after AND start_ts < :before"
        ),
        span,
    ).one()
    return [int(ids[0]), int(ids[1])]


def _raise_sums(session: Session, metadata_id: int, start: float, by: float) -> None:
    for name in ("statistics", "statistics_short_term"):
        session.execute(
            text(
                f"UPDATE {name} SET sum = sum + :by "  # noqa: S608 - fixed names
                "WHERE metadata_id = :m AND start_ts >= :start AND sum IS NOT NULL"
            ),
            {"by": by, "m": metadata_id, "start": start},
        )


def _carry_as_before(session: Session, item: undo.RescuedHours) -> None:
    """The total carried on before the rescue; one that is there now is of hours taken back."""
    left = session.execute(
        text(
            "SELECT 1 FROM statistics "
            "WHERE metadata_id = :m AND start_ts > :carry AND start_ts < :before LIMIT 1"
        ),
        {"m": item["metadata_id"], "carry": CARRY_TS, "before": item["before"]},
    ).first()
    if left is not None:
        return  # the hours in front of the gap, or hours imported meanwhile
    if item.get("gap") and not database.has_carried_total(session, item["metadata_id"]):
        return  # the hours in front went without leaving a total
    database.drop_carried_total(session, item["metadata_id"])
    if carry := item.get("carry"):
        database.carry_total(session, item["metadata_id"], *carry)


def _hours(session: Session, where: str, span: dict[str, Any]) -> tuple[Any, ...]:
    """How many hours there are, the first and the last."""
    return tuple(
        session.execute(
            text(f"SELECT COUNT(*), MIN(start_ts), MAX(start_ts) FROM statistics {where}"),  # noqa: S608 - fixed text
            span,
        ).one()
    )


def _take_back(
    session: Session, item: undo.RescuedHours, name: str, ids: list[int] | None
) -> int | None:
    """Rows deleted; 0 when they are gone or the statistic is no longer the one that got them.

    None: the statistic was deleted.

    Without ``ids`` Home Assistant stopped while this statistic was written:
    its rows are there only when exactly the announced hours are.
    """
    here = session.execute(
        text("SELECT statistic_id, unit_of_measurement FROM statistics_meta WHERE id = :m"),
        {"m": item["metadata_id"]},
    ).first()
    if here is None:
        return None
    if tuple(here) != (name, item["unit"]):
        return 0
    span = {"m": item["metadata_id"], "first": item["first"], "before": item["before"]}
    where = "WHERE metadata_id = :m AND start_ts >= :first AND start_ts < :before"
    found = _hours(session, where, span)
    if found != (item["rows"], item["first"], item["last"]):
        if ids is None:
            return 0
        where += " AND id >= :low AND id <= :high"
        span |= {"low": ids[0], "high": ids[1]}
        known = _hours(session, where, span)[0]
        if known < item["rows"] and known < found[0]:
            # some were deleted and came back with another id: which of the
            # hours left are the rescue's can no longer be told
            return 0
    gone = session.execute(text(f"DELETE FROM statistics {where}"), span)  # noqa: S608 - fixed text
    removed = int(getattr(gone, "rowcount", 0) or 0)
    if removed and item["shift"]:
        _raise_sums(session, item["metadata_id"], item["before"], -item["shift"])
    if removed:
        _carry_as_before(session, item)
    return removed
