"""How long InfluxDB keeps what Home Assistant sent there: a time for all, and exceptions.

A shorter time is previewed and confirmed once; what it deletes then is saved
to an Undo file first, as long as that is not too much. From then on the night
deletes what passed the limit since the night before, and nothing older: values
that turn up later with an old time (an import, another database) wait for the
next confirmation.

The copy of the long-term statistics and the values of other programs in the
same database are never touched (influx_points.py).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
import logging
import time
from typing import TYPE_CHECKING, Any

from homeassistant.exceptions import HomeAssistantError

from . import influx_points, undo
from .const import CONF_TARGETED_BACKUP
from .errors import raise_if_busy
from .influx_client import Connection, InfluxClient, InfluxError
from .influx_points import Series, Span
from .targets import UNDO_SPACE_MARGIN

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator

_LOGGER = logging.getLogger(__name__)

DAY = 86400
# days that can be chosen; None: for ever. An exception says "for ever" with 0
OPTIONS = (7, 30, 90, 180, 365, 730, 1095, 1825)
FOREVER = 0
# a large database counts and deletes for minutes
TIMEOUT = 900
# the night looks back a little further than the night before
OVERLAP = 2 * DAY
RUN_HOUR = 5
RUN_MAX_AGE = 26 * 3600
# a short run is waited for, a long one goes on behind the page
WAIT = 8
# room for one saved value, until the file shows it
BYTES_PER_POINT = 20
NAMES = 50
MONTH = 30.4375

Target = Callable[[], Awaitable[tuple[Connection | None, dict[str, str]]]]


@dataclass(frozen=True)
class Times:
    """The time for all in days (None: for ever) and those of single entities."""

    default: int | None
    own: dict[str, int]

    def of(self, entity_id: str) -> int | None:
        """Days this entity is kept; None: for ever."""
        return self.own.get(entity_id, self.default) or None

    def changed(self, change: dict[str, Any]) -> Times:
        """With a change: ``default``, and ``own`` with None for an exception that ends."""
        default = change.get("default", self.default)
        own = {**self.own, **change.get("own", {})}
        return Times(default, {e: days for e, days in own.items() if days is not None})


def _shorter(new: int | None, old: int | None) -> bool:
    return new is not None and (old is None or new < old)


def spans(
    times: Times,
    domains: list[str],
    now: float,
    *,
    only: list[str] | None = None,
    since: float | None = None,
) -> list[Span]:
    """What the times no longer keep. ``only``: of these entities; ``since``: the last run."""
    single: dict[tuple[str, int], list[str]] = {}
    named: dict[str, list[str]] = {}
    for entity_id in sorted(times.own if only is None else only):
        domain, _, name = entity_id.partition(".")
        named.setdefault(domain, []).append(name)
        if days := times.of(entity_id):
            single.setdefault((domain, days), []).append(name)

    def made(domain: str, names: list[str], days: int, *, but: bool = False) -> Span:
        end = now - days * DAY
        start = None if since is None else since - days * DAY - OVERLAP
        return Span(domain, tuple(names), end, start, but)

    found = [made(domain, names, days) for (domain, days), names in single.items()]
    if only is None and times.default:
        found += [made(d, named.get(d, []), times.default, but=True) for d in domains]
    return [span for span in found if span.domain in domains]


@dataclass
class _Job:
    """A change, and what it deletes."""

    change: dict[str, Any]
    client: InfluxClient
    own: dict[str, str]
    # the entities it is about; None: all
    only: list[str] | None
    places: dict[str, list[str]] = field(default_factory=dict)
    spans: list[Span] = field(default_factory=list)
    series: list[Series] = field(default_factory=list)

    @property
    def points(self) -> int:
        return sum(s.points for s in self.series)


class InfluxKeep:
    """The times, the confirmed run, the nightly one, and Undo."""

    def __init__(self, coordinator: StorageCoordinator, target: Target) -> None:
        """``target``: the connection now, and the tags the user gives each value."""
        self._c = coordinator
        self._target = target
        self._task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self._step: str | None = None

    @property
    def _data(self) -> dict[str, Any]:
        return self._c.store.data.influx

    @property
    def _times(self) -> Times:
        return Times(self._data["keep"], dict(self._data["keep_own"]))

    @property
    def active(self) -> bool:
        """Whether anything is deleted by age."""
        times = self._times
        return bool(times.default or any(times.own.values()))

    @property
    def _busy(self) -> bool:
        return self._step is not None or self._lock.locked()

    def status(self, connection: Connection, version: str | None) -> dict[str, Any]:
        """What the panel shows; ``possible`` is false where the server cannot delete values."""
        data = self._data
        return {
            "possible": not (version or "").startswith("3"),
            "options": list(OPTIONS),
            "default": data["keep"],
            "own": dict(data["keep_own"]),
            # confirmed for another database: nothing is deleted in this one
            "paused": self.active and data["keep_target"] != connection.target,
            "running": self._step,
            # confirmed, and not finished yet: the night goes on
            "open": data["keep_open"] is not None and self._step is None,
            "last": data["keep_last"],
        }

    # ---- preview and confirmed run -------------------------------------

    async def _async_client(self) -> tuple[InfluxClient, dict[str, str]]:
        connection, own = await self._target()
        if connection is None:
            raise InfluxError("not_connected")
        client = InfluxClient(self._c.hass, connection, TIMEOUT)
        if (await client.async_version() or "").startswith("3"):
            raise InfluxError("no_delete")
        return client, own

    def _check(self, change: dict[str, Any]) -> None:
        wanted = [change["default"]] if change.get("default") is not None else []
        wanted += [d for d in change.get("own", {}).values() if d not in (None, FOREVER)]
        if any(days not in OPTIONS for days in wanted):
            raise HomeAssistantError(f"Unsupported number of days: {wanted}")

    def _scope(self, after: Times, connection: Connection) -> list[str] | None:
        """The entities that keep less than now; None: any of them can."""
        before, data = self._times, self._data
        moved = data["keep_target"] != connection.target
        if (self.active and moved) or data["keep_open"]:
            return None
        if _shorter(after.default, before.default):
            return None
        both = {*before.own, *after.own}
        return sorted(e for e in both if _shorter(after.of(e), before.of(e)))

    async def _async_look(self, change: dict[str, Any]) -> _Job:
        self._check(change)
        client, own = await self._async_client()
        after = self._times.changed(change)
        only = self._scope(after, client.connection)
        job = _Job(change, client, own, only)
        if only != []:
            job.places = await influx_points.async_places(client)
            job.spans = spans(after, sorted(job.places), time.time(), only=only)
            job.series = await influx_points.async_count(client, job.places, job.spans, own)
        return job

    def _no_undo(self, points: int) -> str | None:
        """Why what goes cannot be saved first; None: it can."""
        if not self._c.options[CONF_TARGETED_BACKUP]:
            return "off"
        if points > undo.MAX_ROWS:
            return "too_many"
        free = int(self._c.data["disk"]["free"])
        return "no_space" if free < points * BYTES_PER_POINT + UNDO_SPACE_MARGIN else None

    def _uncovered(self, series: list[Series]) -> list[str]:
        """Entities of which nothing is left of the time that goes: no long-term statistics."""
        data = self._c.store.data
        there = (data.analysis or {}).get("statistics") or {}
        limits = [m for m in (data.stats_keep_months, data.energy_stats_keep_months) if m]
        kept = min(limits) * MONTH if limits and not data.influx["copy"] else None
        now = time.time()
        return sorted(
            {
                s.entity_id
                for s in series
                if s.entity_id not in there
                or (kept is not None and (now - s.span.end) / DAY >= kept)
            }
        )

    async def async_preview(self, change: dict[str, Any]) -> dict[str, Any]:
        """What a change deletes at once."""
        job = await self._async_look(change)
        points, series = job.points, job.series
        per_entity: dict[str, int] = {}
        for one in series:
            per_entity[one.entity_id] = per_entity.get(one.entity_id, 0) + one.points
        size = self._data["sizes"][-1][1] if self._data["sizes"] else None
        goes = None
        if points and size is not None:
            total = await influx_points.async_total(job.client)
            goes = int(size * points / max(total, points))
        by_size = sorted(per_entity, key=lambda e: (-per_entity[e], e))
        uncovered = self._uncovered(series)
        return {
            "points": points,
            "entities": len(per_entity),
            "names": by_size[:NAMES],
            "size": size,
            "bytes": goes,
            "uncovered": len(uncovered),
            "uncovered_names": uncovered[:NAMES],
            "no_undo": self._no_undo(points) if points else None,
        }

    async def async_set(self, change: dict[str, Any], *, final: bool) -> None:
        """Take a change over. ``final``: confirmed that what goes cannot come back."""
        raise_if_busy(self._c.lock)
        if self._busy:
            raise HomeAssistantError("Another cleanup is running")
        async with self._lock:
            job = await self._async_look(change)
            if not job.points:
                self._save(change, job.client.connection)
                self._data["keep_at"] = self._data["keep_at"] or time.time()
                self._data["keep_open"] = None
                self._c.store.log("influx_keep", 0, self._said(change))
                self._c.store.schedule_save()
                return
            if self._no_undo(job.points) and not final:
                raise InfluxError("no_undo")
        self._step = "deleting" if final else "saving"
        self._task = self._c.config_entry.async_create_background_task(
            self._c.hass,
            self._async_run(job, final),
            "storage_manager_influx_keep",
        )
        await asyncio.wait({self._task}, timeout=WAIT)

    def _said(self, change: dict[str, Any]) -> dict[str, Any]:
        said: dict[str, Any] = {}
        if "default" in change:
            said["days"] = change["default"]
        if own := change.get("own"):
            said["own"] = own
        return said

    def _save(self, change: dict[str, Any], connection: Connection) -> None:
        after = self._times.changed(change)
        self._data.update(
            keep=after.default, keep_own=after.own, keep_target=connection.target, keep_last=None
        )
        self._c.renames.remember()
        # what is there changes with it: measure anew
        self._c.influx.watch.steady()

    async def _async_run(self, job: _Job, final: bool) -> None:
        data, client, points = self._data, job.client, job.points
        async with self._lock:
            try:
                saved = None if final else await self._async_export(client, job.series)
                before = self._times
                begun = time.time()
                self._save(job.change, client.connection)
                data["keep_at"] = data["keep_at"] or begun
                data["keep_open"] = {"only": job.only}
                details = {**self._said(job.change), "points": points}
                if saved:
                    details["undo"] = saved
                    details["revert"] = {"influx_keep": _pairs(before, self._times)}
                # logged before it deletes: a stop in between must not lose the
                # way back, and the night deletes what is left
                self._c.store.log("influx_keep", 0, details)
                await self._c.store.async_save()
                self._tell("deleting")
                await influx_points.async_delete(client, job.places, job.spans, job.own)
                left = await influx_points.async_count(client, job.places, job.spans, job.own)
                if left:
                    raise InfluxError("left", str(sum(s.points for s in left)))
                data["keep_open"] = None
                data["keep_last"] = {
                    "at": time.time(),
                    "points": points,
                    "error": None,
                    "undo": saved is not None,
                }
            except (HomeAssistantError, undo.UndoError, OSError) as err:
                key = err.key if isinstance(err, InfluxError) else "no_copy"
                _LOGGER.warning("InfluxDB was not shortened: %s", getattr(err, "detail", "") or err)
                data["keep_last"] = {"at": time.time(), "points": None, "error": key}
            finally:
                self._tell(None)
                self._c.store.schedule_save()

    def _tell(self, step: str | None) -> None:
        self._step = step
        self._c.async_update_listeners()

    async def _async_export(self, client: InfluxClient, series: list[Series]) -> dict[str, Any]:
        hass, service = self._c.hass, self._c.undo
        config_dir = hass.config.config_dir
        spare = service.undone_ids()
        kept = await hass.async_add_executor_job(lambda: undo.kept_bytes(config_dir, spare=spare))
        undo_id = undo.new_id()
        info = await influx_points.async_save(
            hass,
            client,
            undo.path_for(config_dir, undo_id),
            series,
            # an earlier change keeps its way back
            undo.MAX_TOTAL_BYTES - kept,
        )
        await hass.async_add_executor_job(lambda: undo.prune(config_dir, keep=undo_id, spare=spare))
        self._c.invalidate("files")
        return {"id": undo_id, **info}

    # ---- the night -----------------------------------------------------

    async def async_tick(self, hour: int) -> None:
        """Every hour: once a night what passed the limit since the last run."""
        data, now = self._data, time.time()
        last = data["keep_at"]
        if not self.active or self._busy:
            return
        if last is not None and hour != RUN_HOUR and now - last < RUN_MAX_AGE:
            return
        begun = data["keep_open"]
        async with self._lock:
            try:
                client, own = await self._async_client()
                if client.connection.target != data["keep_target"]:
                    return
                places = await influx_points.async_places(client)
                wanted = spans(self._times, sorted(places), now, since=last)
                if begun:
                    # confirmed, and cut short: all that is older
                    wanted += spans(self._times, sorted(places), now, only=begun["only"])
                series = await influx_points.async_count(client, places, wanted, own)
                points = sum(s.points for s in series)
                if points:
                    await influx_points.async_delete(client, places, wanted, own)
                    self._c.store.log_daily("influx_keep_run", 0, points)
            except InfluxError as err:
                level = logging.DEBUG if (data["keep_last"] or {}).get("error") else logging.WARNING
                _LOGGER.log(level, "Old values stay in InfluxDB: %s (%s)", err.key, err.detail)
                data["keep_last"] = {"at": now, "points": None, "error": err.key}
            else:
                data["keep_at"], data["keep_open"] = now, None
                if (data["keep_last"] or {}).get("error"):
                    data["keep_last"] = None
            self._c.store.schedule_save()

    def follow_rename(self, old: str, new: str) -> bool:
        """The exception goes along, and stays for what was sent under the old name."""
        own = self._data["keep_own"]
        if old not in own or new in own:
            return False
        own[new] = own[old]
        return True

    # ---- Undo ----------------------------------------------------------

    def _back(self, entry: dict[str, Any] | None) -> dict[str, Any]:
        """The change that puts the times back, as far as nobody changed them since."""
        revert = ((entry or {}).get("details") or {}).get("revert") or {}
        pairs = revert.get("influx_keep") or {}
        times, change = self._times, {}
        if (pair := pairs.get("default")) and times.default == pair[1]:
            change["default"] = pair[0]
        own = {
            e: old for e, (old, new) in (pairs.get("own") or {}).items() if times.own.get(e) == new
        }
        return {**change, "own": own} if own else change

    async def async_undo_preview(self, undo_id: str) -> dict[str, Any]:
        """What Undo writes back, in the shape of undo_service.async_preview."""
        path = undo.path_for(self._c.hass.config.config_dir, undo_id)
        try:
            info = await self._c.hass.async_add_executor_job(influx_points.describe, path)
        except undo.UndoError as err:
            raise HomeAssistantError(f"undo_{err.reason}") from err
        connection, _own = await self._target()
        if connection is None or connection.target != info["target"]:
            raise InfluxError("other_database")
        entry = self._c.undo.entry(undo_id)
        return {
            "created": info["created"],
            "rows": {"influx": info["points"]},
            "bytes": info["bytes"],
            "spec": {"influx": info["entities"]},
            "influx": {"entities": len(info["entities"]), "times": bool(self._back(entry))},
            "undone": ((entry or {}).get("details") or {}).get("undone"),
            "schema_ok": True,
            "schema_changed": False,
            "missing": [],
            "enable": [],
            "statistics_on": [],
            "retention": {},
            # only read here: it is written where InfluxDB runs
            "need": 0,
            "free": int(self._c.data["disk"]["free"]),
        }

    async def async_undo(self, undo_id: str) -> dict[str, Any]:
        """Write the values back; the times first, or the night could delete them again."""
        await self.async_undo_preview(undo_id)
        if self._busy:
            raise HomeAssistantError("Another cleanup is running")
        async with self._lock:
            connection, _own = await self._target()
            if connection is None:  # pragma: no cover - gone since the preview
                raise InfluxError("not_connected")
            after = self._times.changed(self._back(self._c.undo.entry(undo_id)))
            self._data.update(keep=after.default, keep_own=after.own, keep_last=None)
            # not finished deleting: what comes back must not go in the night
            self._data["keep_open"] = None
            await self._c.store.async_save()
            self._tell("restoring")
            try:
                sent = await influx_points.async_restore(
                    self._c.hass,
                    InfluxClient(self._c.hass, connection, TIMEOUT),
                    undo.path_for(self._c.hass.config.config_dir, undo_id),
                )
            except undo.UndoError as err:  # pragma: no cover - read whole a moment ago
                raise HomeAssistantError(f"undo_{err.reason}") from err
            except InfluxError as err:
                self._c.store.log("undo", 0, {"undo_id": undo_id, "failed": err.key})
                raise
            finally:
                self._tell(None)
            self._c.undo.mark_undone(undo_id)
            self._c.influx.watch.steady()
            result = {"added": {"influx": sent}}
            self._c.store.log("undo", 0, {"undo_id": undo_id, **result})
            await self._c.store.async_save()
        return result


def _pairs(before: Times, after: Times) -> dict[str, Any]:
    """What changed, as [old, new]."""
    pairs: dict[str, Any] = {}
    if before.default != after.default:
        pairs["default"] = [before.default, after.default]
    changed = {e for e in {*before.own, *after.own} if before.own.get(e) != after.own.get(e)}
    if changed:
        pairs["own"] = {e: [before.own.get(e), after.own.get(e)] for e in sorted(changed)}
    return pairs
