"""InfluxDB as the lasting store: a copy of Home Assistant's long-term statistics.

Home Assistant sends states to InfluxDB, never its long-term statistics. Here
every hour of them is copied: what is there at first, then each new hour, and
once a night everything is compared, so that a correction, an import or a time
without a connection is made up for. The copy deletes nothing, neither in Home
Assistant nor in InfluxDB: hours that are gone in Home Assistant stay in the
copy, which is what it is for.

One way of working covers all of this. Time is cut into blocks. For each, both
databases say per statistic how many hours there are and what they add up to;
where that differs, the hours are compared one by one and what is missing or
different is written, then read once more. A copy cut off half way goes on by
itself, because what is there is not written again.

A copy of a damaged database would carry the damage over good hours: nothing
is copied while the database failed its check.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import cache, partial
import logging
import math
import time
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.loader import async_get_integration
from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from . import (
    database,
    influx_advice,
    influx_filter,
    influx_setup,
    influx_sparse,
    influx_yaml,
    safety,
)
from .const import CARRY_TS
from .influx_client import (
    INFLUX_DOMAIN,
    VALUES,
    Connection,
    InfluxClient,
    InfluxError,
    from_settings,
    line,
)
from .influx_keep import InfluxKeep, Target
from .influx_points import naming
from .influx_watch import InfluxWatch

if TYPE_CHECKING:
    from .advisor import EntityFacts
    from .coordinator import StorageCoordinator

_LOGGER = logging.getLogger(__name__)

HOUR = 3600
# InfluxDB 3 Core reads hourly values of at most 18 days with one query
BLOCK = 15 * 86400
# statistics compared or written together: 360 hours each
TOGETHER = 40
# the nightly comparison, after Home Assistant's purge and the nightly run
CHECK_HOUR = 5
CHECK_MAX_AGE = 26 * HOUR
# an unreachable server is a repair after this long
FAILED_LONG = 24 * HOUR
# renaming a device renames all its entities, one after the other
RENAMES_PAUSE = 15
# lines that cannot be read are looked at again after this, not with every look
READ_AGAIN = 600
# seconds between two messages to the panel about how far it is
TELL_EVERY = 3
# sums of the same hours differ a little by the order they are added in. As small
# as that allows: a small correction must show in a sum of many large totals,
# and a difference that is none only costs a closer look
SAME = 1e-14
COLUMNS = (
    "metadata_id, start_ts, last_reset_ts AS last_reset, mean, mean_weight, min, max, sum, state"
)

ALL, CHOSEN = "all", "chosen"


@dataclass(frozen=True)
class Statistic:
    """One long-term statistic of Home Assistant."""

    metadata_id: int
    statistic_id: str
    unit: str | None


def _statistics(session: Session) -> list[tuple[Statistic, str]]:
    return [
        (Statistic(int(i), str(s), unit), str(source))
        for i, s, unit, source in session.execute(
            text("SELECT id, statistic_id, unit_of_measurement, source FROM statistics_meta")
        )
    ]


def _span(session: Session) -> tuple[float, float] | None:
    """The first and the last hour there is, without the rows that carry a total on."""
    first, last = session.execute(
        text("SELECT MIN(start_ts), MAX(start_ts) FROM statistics WHERE start_ts > :carry"),
        {"carry": CARRY_TS},
    ).one()
    return None if first is None else (float(first), float(last))


def _totals(session: Session, start: float, end: float) -> dict[int, list[float]]:
    """What InfluxClient.async_totals says, for Home Assistant; and the rows, last."""
    wanted = ", ".join(f"COUNT({v}), SUM({v})" for v in VALUES)
    rows = session.execute(
        text(
            f"SELECT metadata_id, {wanted}, COUNT(*) FROM statistics "  # noqa: S608 - fixed names
            "WHERE start_ts >= :start AND start_ts < :end AND start_ts > :carry "
            "GROUP BY metadata_id"
        ),
        {"start": start, "end": end, "carry": CARRY_TS},
    )
    return {int(row[0]): [float(v or 0) for v in row[1:]] for row in rows}


def _hours(
    session: Session, metadata_ids: list[int], start: float, end: float
) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            f"SELECT {COLUMNS} FROM statistics WHERE metadata_id IN :ids "  # noqa: S608 - fixed
            "AND start_ts >= :start AND start_ts < :end AND start_ts > :carry"
        ).bindparams(bindparam("ids", expanding=True)),
        {"ids": metadata_ids, "start": start, "end": end, "carry": CARRY_TS},
    )
    return [dict(row) for row in rows.mappings()]


def _same_totals(here: list[float], there: list[float] | None) -> bool:
    return there is not None and all(
        math.isclose(a, b, rel_tol=SAME, abs_tol=SAME) for a, b in zip(here, there, strict=False)
    )


def _holds(row: dict[str, Any], point: dict[str, Any] | None) -> bool:
    """Whether InfluxDB has the hour with every value Home Assistant has."""
    return point is not None and all(
        point.get(v) == row[v] for v in VALUES if row[v] is not None and math.isfinite(row[v])
    )


def _outdated(
    rows: list[dict[str, Any]],
    known: dict[int, Statistic],
    points: dict[str, dict[int, dict[str, Any]]],
) -> list[str]:
    """The lines for the hours InfluxDB does not hold as they are here."""
    lines = []
    for row in rows:
        statistic = known[int(row["metadata_id"])]
        point = points.get(statistic.statistic_id, {}).get(int(row["start_ts"]))
        if not _holds(row, point):
            lines.append(line(statistic.statistic_id, statistic.unit, row["start_ts"], row))
    return [made for made in lines if made]


def _unreadable(about: dict[str, Any]) -> bool:
    """Whether the configuration could not be read: then nothing is known, nor changed."""
    return about["own"] is None and bool(about["filtered"])


class Influx:
    """Connection, choice of entities and the copy of the statistics."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: hass, store and the package folder come from it."""
        self._c = coordinator
        self._task: asyncio.Task[None] | None = None
        self._progress: dict[str, Any] | None = None
        self._choosing = asyncio.Lock()
        self._following: asyncio.Task[None] | None = None
        self._told = 0.0
        self.watch = InfluxWatch(coordinator)
        self.keep = InfluxKeep(coordinator, self._async_target)
        # as the last look at configuration.yaml found them
        self._yaml_connection: Connection | None = None
        self._merged: dict[str, Any] = {}
        # whether they could be read since the start, and when it was tried
        self._read = False
        self._tried = float("-inf")
        # what the server said of itself last: target, version, seconds it keeps
        self._said: tuple[str, str | None, int | None] = ("", None, None)

    @property
    def _data(self) -> dict[str, Any]:
        return self._c.store.data.influx

    # ---- connection ----------------------------------------------------

    async def _async_connection(self) -> tuple[Connection | None, dict[str, Any]]:
        """Home Assistant's connection, and how its own YAML looks."""
        hass = self._c.hass
        own, filtered = await hass.async_add_executor_job(
            influx_filter.read_yaml, hass.config.config_dir
        )
        if own is not None or not filtered:
            self._yaml_connection = None  # lines that cannot be read say nothing about it
        about = {"filtered": filtered, "dialog": False, "own": own, "sending": None}
        for entry in hass.config_entries.async_entries(INFLUX_DOMAIN):
            about["dialog"] = True
            about["sending"] = entry.state is ConfigEntryState.LOADED
            return from_settings(entry.data), about
        # before 2026.3 the integration knows only YAML, where every line has a default
        if own is not None:
            dialog = (await async_get_integration(hass, INFLUX_DOMAIN)).config_flow
            if influx_yaml.names_connection(own) or not dialog:
                self._yaml_connection = from_settings(own)
                if dialog:
                    # the lines were not taken over: Home Assistant sends nothing
                    about["sending"] = False
        return self._yaml_connection, about

    async def _async_target(self) -> Target:
        """Where the values go, and how Home Assistant marks and names them."""
        connection, about = await self._async_connection()
        if _unreadable(about):
            # without the tags, the values of another Home Assistant would be meant too
            raise InfluxError("unreadable")
        self._merge(about)
        statistics = await database.async_read(self._c.hass, _statistics)
        units = {s.unit for s, _source in statistics if s.unit}
        units |= {
            str(unit)
            for state in self._c.hass.states.async_all()
            if (unit := state.attributes.get("unit_of_measurement"))
        }
        sent = self._merged.get("tags_attributes")
        marks = tuple(map(str, sent)) if isinstance(sent, list) else (str(sent),) if sent else ()
        return Target(connection, self._tags(), naming(self._merged, units), marks)

    def _tags(self) -> dict[str, str]:
        """The tags of the user's that every value gets."""
        tags = self._merged.get("tags")
        own = tags if isinstance(tags, dict) else {}
        return {str(k): str(v) for k, v in own.items() if k not in ("domain", "entity_id")}

    async def async_keep(
        self, change: dict[str, Any], *, dry_run: bool, final: bool
    ) -> dict[str, Any]:
        """Change how long InfluxDB keeps values; ``dry_run`` says what that deletes."""
        if dry_run:
            return await self.keep.async_preview(change)
        await self.keep.async_set(change, final=final)
        return await self.async_status()

    def _connection_now(self) -> Connection | None:
        """The same without reading a file, for every look."""
        for entry in self._c.hass.config_entries.async_entries(INFLUX_DOMAIN):
            return from_settings(entry.data)
        return self._yaml_connection

    async def async_watch(self) -> None:
        """Several times a minute: is InfluxDB there, and what did it miss."""
        if not self._read:
            # after a start: where it is and in which precision times are written
            if time.monotonic() - self._tried < READ_AGAIN:
                return
            self._tried = time.monotonic()
            _connection, about = await self._async_connection()
            if _unreadable(about):
                return
            self._merge(about)
        precision = str(self._merged.get("precision") or "ns")
        await self.watch.async_look(self._connection_now(), precision)

    def _yaml(self, connection: Connection | None, about: dict[str, Any]) -> dict[str, Any] | None:
        """The user's own ``influxdb:`` lines and what they mean; None: there are none.

        What is left out in the panel counts for what is sent.
        """
        own = about["own"]
        if own is None:
            # filtered without lines: the configuration could not be read
            return {"readable": False} if about["filtered"] else None
        hass = self._c.hass
        present = hass.states.async_entity_ids()
        # while Home Assistant starts, many are not there yet
        known = {*present, *er.async_get(hass).entities} if hass.is_running else None
        lines = None
        if influx_yaml.names_connection(own):
            lines = "used"
            if about["dialog"] and connection is not None:
                same = from_settings(own).target == connection.target
                lines = "taken_over" if same else "other"
        return {
            "readable": True,
            "connection": lines,
            **influx_yaml.meaning(own, present, known, self._merged),
        }

    def _facts(self) -> list[EntityFacts]:
        """What the last analysis knows of each entity."""
        entities = (self._c.store.data.analysis or {}).get("entities") or {}
        return [self._c.entity_facts(e, info) for e, info in entities.items()]

    def _saving(self, about: dict[str, Any], facts: list[EntityFacts]) -> dict[str, Any]:
        """The switch "send less": what it does, what it saves, what was measured."""
        data = self._data
        own = about["own"] or {}
        sent = influx_yaml.sends(self._merged)
        states = [s for s in self._c.hass.states.async_all() if sent and sent(s.entity_id)]
        names, share = influx_sparse.expected(states, {f.entity_id: f.rows_24h for f in facts}, own)
        steady, rate = data["steady_since"], self.watch.rate()
        if data["keep"]:
            steady = None  # what goes at night hides what comes in
        measured = influx_sparse.growth(data["sizes"], steady) if steady else None
        return {
            "on": data["sparse"],
            # without a folder for it the user adds the lines; unreadable lines stay alone
            "state": "unreadable"
            if _unreadable(about)
            else "by_hand"
            if data["by_hand"] or not influx_filter.fits(own, influx_sparse.lines(own))
            else "packages"
            if not self._c.packages.available
            else "ready",
            "attributes": names,
            "expected": share,
            "before": data["rate_before"] if data["sparse"] else rate,
            "now": measured if data["sparse"] else None,
            "measured_at": steady + influx_sparse.MEASURED_DAYS * 86400 if steady else None,
            "yaml": influx_filter.snippet(influx_sparse.lines(own)),
        }

    def _leave_out(self, about: dict[str, Any], facts: list[EntityFacts]) -> dict[str, Any]:
        """What need not go to InfluxDB, and what is left out already."""
        data, own = self._data, about["own"] or {}
        present = set(self._c.hass.states.async_entity_ids())
        sent = influx_yaml.sends(self._merged)
        chosen = self._choice_lines(about)
        away = [e for e in present if sent and not sent(e)]

        @cache
        def without(name: str) -> Callable[[str], bool] | None:
            """What is sent when this is left out too; None: it cannot be."""
            trial: dict[str, Any] = {}
            influx_filter.merge(trial, own)
            influx_filter.merge(trial, influx_filter.lines(chosen, [*data["left_out"], name]) or {})
            keeps = influx_yaml.sends(trial)
            # a pattern beside single entities would turn them into "all except"
            return keeps if keeps and not any(map(keeps, away)) else None

        def can_leave(name: str, entity_id: str) -> bool:
            keeps = without(name)
            return keeps is not None and not keeps(entity_id)

        return {
            "out": data["left_out"],
            "offered": influx_advice.candidates(facts, present, sent, can_leave) if sent else [],
            "analysed": bool(facts),
        }

    async def async_probe(self, url: str, verify_ssl: bool) -> dict[str, Any]:
        """Which InfluxDB answers at this address."""
        return await influx_setup.async_probe(self._c.hass, url, verify_ssl)

    async def async_connect(self, *, copy: bool, **entered: Any) -> dict[str, Any]:
        """Create database and access, connect Home Assistant and begin to copy."""
        result = await influx_setup.async_connect(self._c.hass, **entered)
        self._c.store.log("influx_connected", 0, {"version": result["version"]})
        if copy:
            self.set_copy(True)
        return result

    async def async_status(self) -> dict[str, Any]:
        """Everything the panel shows about InfluxDB."""
        connection, about = await self._async_connection()
        self._merge(about)
        if connection is not None:
            self.watch.follow(connection)
        data = self._data
        found: dict[str, Any] = {
            "connected": connection is not None,
            # whether Home Assistant's integration runs; None: only YAML, not known
            "sending": about["sending"],
            "yaml": self._yaml(connection, about),
            "server": None,
            "sent": None,
            "size": None,
            "sparse": None,
            "leave": None,
            "keep": None,
            "away_since": data["away_since"],
            "filling": data["gap"] is not None and data["away_since"] is None,
            "filled": data["filled"],
            "apps": influx_setup.suggestions(self._c.cached_value("addons")),
            "copy": {
                "on": data["copy"],
                "running": self.running,
                "progress": self._progress,
                **{k: data[k] for k in ("copied_to", "checked_at", "hours", "statistics", "error")},
                # the oldest hour in Home Assistant, and the oldest ever copied
                "first": data["first"],
                "since": data["since"],
                "failed_since": data["failed_since"],
            },
            "choice": await self._async_choice_status(about["filtered"]),
            # without the dialog the integration reads the filter only at a start
            "restart": connection is not None and about["sending"] is None,
        }
        if connection is not None:
            sent = influx_yaml.sends(self._merged)
            present = self._c.hass.states.async_entity_ids()
            if sent is not None:
                found["sent"] = {"count": sum(map(sent, present)), "total": len(present)}
            facts = self._facts()
            found["sparse"] = self._saving(about, facts)
            found["leave"] = self._leave_out(about, facts)
            server: dict[str, Any] = {
                "url": connection.shown,
                "database": connection.database,
                "version": None,
                "keeps": None,
                "error": None,
            }
            client = InfluxClient(self._c.hass, connection, influx_setup.PROBE_TIMEOUT)
            try:
                server["version"] = await client.async_version()
                server["keeps"] = await client.async_retention()
            except InfluxError as err:
                server["error"] = err.key
                _LOGGER.debug("InfluxDB: %s (%s)", err.key, err.detail)
                if err.key == "unreachable":
                    found["away_since"] = found["away_since"] or time.time()
                if self._said[0] == connection.target:
                    _target, server["version"], server["keeps"] = self._said
            else:
                self._said = (connection.target, server["version"], server["keeps"])
                await self.watch.async_measure(connection)
            found["server"] = server
            found["keep"] = self.keep.status(
                connection,
                server["version"],
                None if _unreadable(about) else self._tags(),
                away=server["error"] is not None,  # why: see server["error"]
            )
            if data["sizes"]:
                at, size = data["sizes"][-1]
                # what is deleted after a while does not grow by the year
                rate = None if server["keeps"] or self._data["keep"] else self.watch.rate()
                found["size"] = {"bytes": size, "at": at, "per_day": rate}
        return found

    # ---- which entities ------------------------------------------------

    def _resolve(self, choice: dict[str, Any]) -> list[str]:
        """The entities a choice means now: named, in an area or with a label.

        An area or a label of the device counts for its entities, a label of
        the area too, as on the pages of Home Assistant.
        """
        hass = self._c.hass
        areas, labels = set(choice["areas"]), set(choice["labels"])
        devices, rooms = dr.async_get(hass), ar.async_get(hass)
        found = set(choice["entities"])
        for entity in er.async_get(hass).entities.values():
            device = devices.async_get(entity.device_id) if entity.device_id else None
            area_id = entity.area_id or (device.area_id if device else None)
            area = rooms.async_get_area(area_id) if area_id else None
            own = {
                *entity.labels,
                *(device.labels if device else ()),
                *(area.labels if area else ()),
            }
            if area_id in areas or own & labels:
                found.add(entity.entity_id)
        return sorted(found)

    async def _async_choice_status(self, filtered: bool) -> dict[str, Any]:
        """The choice, what it means now, and whether Home Assistant follows it.

        ``state``: ``all``, ``active``, ``by_hand`` (a filter of the user's
        own, or a file someone else wrote) or ``packages`` (no folder for it).
        """
        hass, data = self._c.hass, self._data
        entities = self._resolve(data) if data["mode"] == CHOSEN else None
        state = "all"
        if entities is not None:
            state = "active"
            if filtered or data["by_hand"]:
                state = "by_hand"
            elif not self._c.packages.available:
                state = "packages"
        return {
            "mode": data["mode"],
            "entities": data["entities"],
            "areas": data["areas"],
            "labels": data["labels"],
            "state": state,
            # a filter of the user's own decides what is sent, also with "all"
            "own_filter": filtered,
            "count": None if entities is None else len(entities),
            "yaml": influx_filter.snippet(influx_filter.lines(entities or []) or {})
            if state in ("by_hand", "packages")
            else None,
            "all_areas": [
                {"id": a.id, "name": a.name} for a in ar.async_get(hass).async_list_areas()
            ],
            "all_labels": [
                {"id": label.label_id, "name": label.name}
                for label in lr.async_get(hass).async_list_labels()
            ],
        }

    async def async_choose(
        self,
        mode: str,
        entities: list[str],
        areas: list[str],
        labels: list[str],
        *,
        dry_run: bool,
    ) -> dict[str, Any]:
        """Choose what goes to InfluxDB. ``dry_run`` only counts."""
        choice = {
            "entities": sorted(set(entities)),
            "areas": sorted(set(areas)),
            "labels": sorted(set(labels)),
        }
        if dry_run:
            chosen = self._resolve(choice) if mode == CHOSEN else self._c.known_entities()
            with_statistics = {s.statistic_id for s in await self._async_wanted(mode, set(chosen))}
            return {"entities": len(chosen), "statistics": len(with_statistics)}
        data = self._data
        await self._async_take({**choice, "mode": mode})
        # what is chosen now may have hours that were never copied
        data["checked_at"] = None
        self._c.renames.remember()
        self._c.store.schedule_save()
        self._c.store.log("influx_choice", 0, {"mode": mode})
        self._stop()  # it copies what was chosen before
        self.start()
        return await self.async_status()

    async def _async_take(self, change: dict[str, Any]) -> None:
        """Take a setting over, or leave everything as it was when it does not work."""
        data = self._data
        before = {k: data[k] for k in (*change, "by_hand")}
        data.update(change)
        try:
            await self.async_follow_choice()
        except (InfluxError, OSError):
            data.update(before)
            raise
        # what InfluxDB takes changes with it: measure anew
        self.watch.steady()
        if "sparse" not in change:
            data["shard_rate"] = 0.0  # what came before says nothing any more

    async def async_sparse(self, on: bool) -> dict[str, Any]:
        """Send less with every value, or everything again."""
        data = self._data
        if on != data["sparse"]:
            connection, about = await self._async_connection()
            if connection is None:
                raise InfluxError("not_connected")
            if on and (_unreadable(about) or not self._c.packages.available):
                raise InfluxError("lines")
            before = self.watch.rate() if on else None
            await self._async_take({"sparse": on})
            if on and data["by_hand"]:
                data["sparse"] = False
                await self.async_follow_choice()
                raise InfluxError("lines")
            data["rate_before"] = before
            self._c.store.log("influx_sparse_on" if on else "influx_sparse_off", 0, {})
            await self.watch.async_measure(connection, now=True)
        return await self.async_status()

    async def async_leave_out(self, names: list[str], *, out: bool) -> dict[str, Any]:
        """Leave entities out of what is sent, or send them again. What is there stays."""
        data = self._data
        now = set(data["left_out"])
        wanted = sorted(now | set(names) if out else now - set(names))
        if wanted != data["left_out"]:
            if out and not self._c.packages.available:
                raise InfluxError("lines")
            await self._async_take({"left_out": wanted})
            if out and data["by_hand"]:
                data["left_out"] = sorted(now)
                await self.async_follow_choice()
                raise InfluxError("lines")
            self._c.store.log(
                "influx_left_out" if out else "influx_sent_again", 0, {"count": len(names)}
            )
        return await self.async_status()

    def _choice_lines(self, about: dict[str, Any]) -> list[str] | None:
        """The entities the file names; None: it names none."""
        # two filters would add up to more than was chosen
        return self._resolve(self._data) if self._chosen(about) else None

    def _chosen(self, about: dict[str, Any]) -> bool:
        return self._data["mode"] == CHOSEN and not about["filtered"]

    def _wanted(self, about: dict[str, Any]) -> dict[str, Any] | None:
        """All lines of our own file."""
        data, own = self._data, about["own"] or {}
        more = influx_sparse.lines(own) if data["sparse"] else None
        chosen = self._choice_lines(about)
        wanted = influx_filter.lines(chosen, data["left_out"], more)
        if data["left_out"] and chosen is None and about["filtered"]:
            both: dict[str, Any] = {}
            influx_filter.merge(both, own)
            influx_filter.merge(both, wanted or {})
            theirs, ours = influx_yaml.sends(own), influx_yaml.sends(both)
            if theirs and ours:
                present = self._c.hass.states.async_entity_ids()
                if any(ours(e) and not theirs(e) for e in present):
                    # single entities in the user's lines since: a pattern of ours
                    # beside them would send everything else
                    return influx_filter.lines(None, (), more)
        return wanted

    def _merge(self, about: dict[str, Any]) -> None:
        """The user's lines and ours, as Home Assistant adds them up."""
        if _unreadable(about):
            return  # as they were read last
        self._read = True
        merged: dict[str, Any] = {}
        influx_filter.merge(merged, about["own"] or {})
        if self._c.packages.available and not self._data["by_hand"]:
            influx_filter.merge(merged, self._wanted(about) or {})
        self._merged = merged

    async def async_follow_choice(self) -> bool:
        """Bring Home Assistant's filter in line with the choice; True when it changed.

        Also every hour: a new device in a chosen area comes along by itself.
        """
        async with self._choosing:
            return await self._async_follow_choice()

    async def _async_follow_choice(self) -> bool:
        hass, data, packages = self._c.hass, self._data, self._c.packages
        connection, about = await self._async_connection()
        if _unreadable(about):
            # Home Assistant could not read the lines either: a reload now would
            # end its sending until the next restart
            return False
        wanted = self._wanted(about)
        if connection is None or not packages.available:
            # without a connection these lines alone would make Home Assistant
            # look for a server on this machine
            wanted = None
        try:
            if wanted and not influx_filter.fits(about["own"] or {}, wanted):
                raise FileExistsError  # Home Assistant would drop lines of the user's
            before = await hass.async_add_executor_job(influx_filter.write, packages, wanted)
        except FileExistsError:
            before = None
            by_hand = True
        else:
            by_hand = False
        if by_hand != data["by_hand"]:
            data["by_hand"] = by_hand
            self._c.store.schedule_save()
        self._merge(about)
        if before is None:
            return False
        for entry in hass.config_entries.async_entries(INFLUX_DOMAIN):
            if entry.state in (ConfigEntryState.NOT_LOADED, ConfigEntryState.FAILED_UNLOAD):
                continue  # switched off: the next start reads the file
            await hass.config_entries.async_reload(entry.entry_id)
            if entry.state is ConfigEntryState.SETUP_ERROR:
                # Home Assistant does not take it: as it was before
                _LOGGER.warning("Home Assistant did not accept the filter for InfluxDB")
                await hass.async_add_executor_job(influx_filter.put, packages, before)
                await hass.config_entries.async_reload(entry.entry_id)
                raise InfluxError("filter")
        return True

    def follow_soon(self, delay: float = 0) -> None:
        """The same in the background; several renames at once are one reload."""
        if self._following is not None and not self._following.done():
            return

        async def follow() -> None:
            await asyncio.sleep(delay)
            self._following = None  # what changes from here on needs another look
            try:
                await self.async_follow_choice()
            except (HomeAssistantError, OSError):
                _LOGGER.warning("The filter for InfluxDB was not brought up to date", exc_info=True)

        self._following = self._c.config_entry.async_create_background_task(
            self._c.hass, follow(), "storage_manager_influx_filter"
        )

    def follow_rename(self, old: str, new: str) -> bool:
        """An entity got another id: the choice and the copy follow."""
        data = self._data
        out = old in data["left_out"]
        if out:
            data["left_out"] = sorted({new if e == old else e for e in data["left_out"]})
        chosen = old in data["entities"]
        if chosen:
            data["entities"] = sorted({new if e == old else e for e in data["entities"]})
        if data["copy"]:
            # renamed twice before the next run: the first hours go to the last name
            pairs = [[a, new if b == old else b] for a, b in data["renamed"]]
            data["renamed"] = [p for p in [*pairs, [old, new]] if p[0] != p[1]][-500:]
        if chosen or out:
            self.follow_soon(RENAMES_PAUSE)
        return self.keep.follow_rename(old, new) or chosen or out

    # ---- the copy ------------------------------------------------------

    @property
    def running(self) -> bool:
        """Whether the copy is at work now."""
        return self._task is not None and not self._task.done()

    def set_copy(self, on: bool) -> None:
        """Switch the copy on or off. What is in InfluxDB stays either way."""
        data = self._data
        if on != data["copy"]:
            data["copy"] = on
            data["failed_since"] = data["error"] = None
            data["checked_at"] = None
            self._c.store.log("influx_copy_on" if on else "influx_copy_off", 0, {})
            self._c.store.schedule_save()
        self._stop()
        self.start()

    def _stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            self._task = None

    def start(self, *, full: bool = True) -> None:
        """Copy in the background, when it is on; a run that is at work goes on instead."""
        if not self._data["copy"] or self.running:
            return
        self._task = self._c.config_entry.async_create_background_task(
            self._c.hass, self._async_run(full), "storage_manager_influx"
        )

    async def async_tick(self, now: datetime) -> None:
        """Every hour, after Home Assistant has worked out the last one."""
        data = self._data
        # also without a choice: what is left out and how much is sent, beside
        # lines the user may have changed since
        try:
            await self.async_follow_choice()
        except (HomeAssistantError, OSError):
            _LOGGER.warning("The filter for InfluxDB was not brought up to date", exc_info=True)
        connection = self._connection_now()
        if connection is not None:
            await self.watch.async_measure(connection)
        try:
            await self.keep.async_tick(now.hour)
        except Exception:  # noqa: BLE001 - logged; the copy goes on
            _LOGGER.warning("Old values in InfluxDB were not deleted", exc_info=True)
        checked = data["checked_at"]
        self.start(
            full=checked is None or now.hour == CHECK_HOUR or time.time() - checked > CHECK_MAX_AGE
        )

    async def _async_run(self, full: bool) -> None:
        data = self._data
        try:
            await self._async_copy(full)
        except InfluxError as err:
            level = logging.DEBUG if data["error"] else logging.WARNING
            _LOGGER.log(level, "Statistics not copied to InfluxDB: %s (%s)", err.key, err.detail)
            data["error"] = err.key
            data["failed_since"] = data["failed_since"] or time.time()
        except Exception:  # noqa: BLE001 - logged; the next hour tries again
            _LOGGER.warning("Copying the statistics to InfluxDB failed", exc_info=True)
            data["error"] = "failed"
            data["failed_since"] = data["failed_since"] or time.time()
        else:
            data["error"] = data["failed_since"] = None
        finally:
            self._progress = None
            self._c.store.schedule_save()
        self._c.async_update_listeners()

    def _tell(self) -> None:
        if time.monotonic() - self._told > TELL_EVERY:
            self._told = time.monotonic()
            self._c.notify()

    async def _async_wanted(self, mode: str, chosen: set[str]) -> list[Statistic]:
        """The statistics to copy. One without an entity (imported) always comes along."""
        found = await database.async_read(self._c.hass, _statistics)
        return [
            statistic
            for statistic, source in found
            if mode == ALL or source != "recorder" or statistic.statistic_id in chosen
        ]

    async def _async_copy(self, full: bool) -> None:
        hass, data = self._c.hass, self._data
        if not self._c.database_ready:
            raise InfluxError("database")
        if (self._c.store.data.integrity or {}).get("result") == safety.RESULT_CORRUPT:
            raise InfluxError("damaged")
        connection, _about = await self._async_connection()
        if connection is None:
            raise InfluxError("not_connected")
        if data["target"] != connection.target:
            # another database: everything anew
            data.update(target=connection.target, checked_at=None, copied_to=None, since=None)
            full = True
        client = InfluxClient(hass, connection)
        chosen = set(self._resolve(data)) if data["mode"] == CHOSEN else set()
        known = {s.metadata_id: s for s in await self._async_wanted(data["mode"], chosen)}
        span = await database.async_read(hass, _span)
        if span is None:
            return
        first, last = span[0], span[1] + HOUR
        data["first"] = first
        keeps = await client.async_retention()
        if keeps is not None:
            # older hours are refused, or gone again at once
            first = max(first, math.ceil((time.time() - keeps) / HOUR + 1) * HOUR)
        data["since"] = min(first, data["since"] or first)
        await self._async_follow_renames(client, last)
        if full or data["copied_to"] is None:
            blocks = [
                (max(first, b * BLOCK), min(last, (b + 1) * BLOCK))
                for b in range(int(last // BLOCK), int(first // BLOCK) - 1, -1)
            ]
        else:
            start = max(first, data["copied_to"])
            blocks = [(at, min(last, at + BLOCK)) for at in range(int(start), int(last), BLOCK)]
        blocks = [(start, end) for start, end in blocks if start < end]
        hours, seen, written, left = 0, set(), 0, 0
        for done, (start, end) in enumerate(blocks):
            self._progress = {"done": done, "of": len(blocks), "from": blocks[0][1], "at": end}
            self._tell()
            here = await database.async_read(hass, partial(_totals, start=start, end=end))
            here = {i: totals for i, totals in here.items() if i in known}
            hours += int(sum(totals[-1] for totals in here.values()))
            seen |= set(here)
            wrote, missing = await self._async_block(client, known, here, start, end)
            written += wrote
            left += missing
        if left:
            raise InfluxError("not_kept", str(left))
        data["copied_to"] = last
        if full:
            if data["checked_at"] is None:
                self.watch.steady()  # the first copy is no growth
                self._c.store.log("influx_copied", 0, {"hours": hours, "statistics": len(seen)})
            data.update(checked_at=time.time(), hours=hours, statistics=len(seen))
        _LOGGER.debug("InfluxDB: %s hours compared, %s written", hours, written)

    async def _async_block(
        self,
        client: InfluxClient,
        known: dict[int, Statistic],
        here: dict[int, list[float]],
        start: float,
        end: float,
    ) -> tuple[int, int]:
        """Bring one block in line: how many hours were written and how many are still not right."""
        if not here:
            return 0, 0
        hass = self._c.hass
        there = await client.async_totals(start, end)
        differ = [i for i in here if not _same_totals(here[i], there.get(known[i].statistic_id))]
        written = left = 0
        for at in range(0, len(differ), TOGETHER):
            ids = differ[at : at + TOGETHER]
            names = [known[i].statistic_id for i in ids]
            rows = await database.async_read(
                hass, partial(_hours, metadata_ids=ids, start=start, end=end)
            )
            # nothing there yet (the first copy): no need to ask for the hours
            held = [n for n in names if n in there]
            points = await client.async_points(held, start, end) if held else {}
            lines = await hass.async_add_executor_job(_outdated, rows, known, points)
            if not lines:
                continue  # InfluxDB has more hours, all of ours among them
            await client.async_write(lines)
            points = await client.async_points(names, start, end)
            still = await hass.async_add_executor_job(_outdated, rows, known, points)
            written += len(lines)
            left += len(still)
        return written, left

    async def _async_follow_renames(self, client: InfluxClient, end: float) -> None:
        """Hours copied under an entity's old id, under its new one as well.

        Only when Home Assistant moved the statistic too. The old series stays,
        and an hour the new one has is not touched.
        """
        data = self._data
        waiting = data["renamed"]
        if not waiting:
            return
        now = {
            s.statistic_id for s, _source in await database.async_read(self._c.hass, _statistics)
        }
        for old, new in list(waiting):
            if new in now and old not in now:
                for start in range(int(data["since"]), int(end), BLOCK):
                    found = await client.async_points([old, new], start, min(end, start + BLOCK))
                    has = found.get(new, {})
                    lines = [
                        line(new, point.get("unit"), at, point)
                        for at, point in found.get(old, {}).items()
                        if at not in has
                    ]
                    await client.async_write([made for made in lines if made])
            data["renamed"] = [pair for pair in data["renamed"] if pair != [old, new]]
            self._c.store.schedule_save()

    def failing_long(self) -> bool:
        """Whether the copy has not worked for so long that it is worth a repair."""
        since = self._data["failed_since"]
        return bool(self._data["copy"] and since and time.time() - since > FAILED_LONG)
