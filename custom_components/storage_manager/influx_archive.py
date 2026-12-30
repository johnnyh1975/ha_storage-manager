"""Keep old values in InfluxDB, and only a few days of them in Home Assistant.

Switching an entity on deletes nothing: everything the recorder has of it is
copied and compared value by value (influx_check.py). A time in Home Assistant
is a setting of the entity's own (``retention.py``), confirmed once with a
preview.

From then on the archive is a gate. No run of ours deletes history of an
archived entity by its age, except the one here, and only after it found every
value it is about to delete in InfluxDB. Where that fails, the entity stays as
it is. The scheduled runs hand over what they would have deleted
(``hold_back``).

What cannot be held back is Home Assistant's own purge at the standard number
of days. A repair issue comes before that.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable
import logging
import time
from typing import TYPE_CHECKING, Any, TypedDict

from homeassistant.exceptions import HomeAssistantError

from . import database, estimate, group_rules, influx_check, safety, undo
from .const import (
    CONF_TARGETED_BACKUP,
    RETENTION_TIERS,
    TIER_DEFAULT,
    TIER_DROP,
    tier_days,
)
from .errors import raise_if_busy
from .influx_check import Checked, Way
from .influx_client import InfluxClient, InfluxError
from .influx_keep import CLOCK, Target
from .influx_pick import InfluxPick
from .influx_watch import InfluxWatch
from .usage import EntityUsage

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator

_LOGGER = logging.getLogger(__name__)

DAY = 86400
# days in Home Assistant that can be chosen, as far as they are below the standard
DAYS = tuple(days for days in RETENTION_TIERS.values() if days)
# the newest values may still be on their way to InfluxDB
LATE = 60
# what is compared before a deletion reaches this much further than the deletion
AHEAD = 6 * 3600
# and the deletion has to begin this long after the comparison did, at the latest
SLOW = 4 * 3600
# not working for so long is worth a repair issue
FAILED_LONG = DAY
WAIT = 8
TELL_EVERY = 2
# "worth it": the entities that make up this share of what can be freed
WORTH = 0.9
WORTH_BYTES = 256 * 1024
NAMES = 50


class Entity(TypedDict, total=False):
    """An entity that can be archived, for the list."""

    on: bool
    # state history now, and what goes with the days asked for
    bytes: int
    frees: int
    # days it then has in Home Assistant; None: it stays as it is
    days: int | None
    # why it keeps more than asked for: reader, outside, dashboard or unknown
    why: str
    worth: bool
    # kept longer than the standard so far, in days
    longer: int
    # cannot be archived: excluded or drop
    locked: str
    # as long as it is on
    checked: float | None
    values: int | None
    without: int | None
    missing: int | None
    problem: str | None
    # shortened in Home Assistant, and the days it had before
    short: bool
    before: int


class InfluxArchive:
    """The switches, the check, and the only deletion of archived history."""

    def __init__(
        self,
        coordinator: StorageCoordinator,
        target: Callable[[], Awaitable[Target]],
        pick: InfluxPick,
        watch: InfluxWatch,
        precision: Callable[[], str],
    ) -> None:
        """``target``: where the values go now. ``precision``: how exact their time is."""
        self._c = coordinator
        self._target = target
        self._pick = pick
        self._watch = watch
        self._precision = precision
        self._task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self._step: dict[str, Any] | None = None
        self._told = 0.0
        # entity -> days, as the runs of today would have deleted
        self._due: dict[str, int] = {}
        # when Undo last wrote rows back: they are not compared yet
        self._came_back = float("-inf")

    @property
    def _data(self) -> dict[str, Any]:
        found: dict[str, Any] = self._c.store.data.influx["archive"]
        return found

    @property
    def _on(self) -> dict[str, dict[str, Any]]:
        found: dict[str, dict[str, Any]] = self._data["on"]
        return found

    # ---- the gate ------------------------------------------------------

    def split(
        self, by_days: dict[int, list[str]]
    ) -> tuple[dict[int, list[str]], dict[int, list[str]]]:
        """Those not archived, and the archived ones; 0 days (nothing is kept) goes at once."""
        now: dict[int, list[str]] = {}
        later: dict[int, list[str]] = {}
        for days, ids in by_days.items():
            for entity_id in ids:
                part = later if days and entity_id in self._on else now
                part.setdefault(days, []).append(entity_id)
        return now, later

    def later(self, by_days: dict[int, list[str]]) -> dict[str, Any] | None:
        """For a preview: what goes at night, once InfluxDB has every value."""
        ids = sorted(e for found in by_days.values() for e in found)
        if not ids:
            return None
        size = self._c.estimate_purge(by_days)
        return {"entities": len(ids), "bytes": size, "names": ids[:NAMES]}

    def before(self) -> dict[str, str]:
        """Entity -> the setting it had, where the one it has is the archive's."""
        return {
            e: entry["before"]
            for e, entry in self._on.items()
            if entry["set"] and self._c.tier_of(e) == entry["set"]
        }

    def _days_before(self) -> dict[str, int]:
        """The same in days: without a setting of its own, those of the rule that reaches it."""
        standard = self._c.standard_days()
        rules = self._c.group_rules.resolve(own_too=True)
        out: dict[str, int] = {}
        for entity_id, tier in self.before().items():
            if tier == TIER_DEFAULT and (rule := rules.get(entity_id)):
                tier = rule["tier"]
            out[entity_id] = tier_days(tier) or standard
        return out

    def hold_back(self, by_days: dict[int, list[str]]) -> dict[int, list[str]]:
        """The same for a scheduled run: what it leaves is deleted here, once it is compared."""
        now, later = self.split(by_days)
        for days, ids in later.items():
            for entity_id in ids:
                self._due[entity_id] = min(days, self._due.get(entity_id, days))
        return now

    def rows_came_back(self) -> None:
        """Undo writes rows into the recorder: a comparison from before does not cover them."""
        self._came_back = time.monotonic()

    def settle(self) -> None:
        """The settings changed: what records nothing any more is not archived either."""
        data = self._c.store.data
        gone = [
            e for e in self._on if data.retention.get(e) == TIER_DROP or e in set(data.excluded)
        ]
        for entity_id in gone:
            del self._on[entity_id]
        for entity_id, entry in self._on.items():
            if entry["set"] and self._c.tier_of(entity_id) != entry["set"]:
                # another time was chosen, or Undo put the one before back
                entry.update(set=None, freed=None)
        if gone:
            self._c.store.schedule_save()

    # ---- can it be done ------------------------------------------------

    async def _async_way(self) -> Way:
        """How to compare; InfluxError with the reason where that is not possible."""
        c = self._c
        if not c.database_ready:
            raise InfluxError("database")
        if (c.store.data.integrity or {}).get("result") == safety.RESULT_CORRUPT:
            raise InfluxError("damaged")
        target = await self._target()
        if target.connection is None:
            raise InfluxError("not_connected")
        client = InfluxClient(c.hass, target.connection)
        version = await client.async_version() or ""
        if await client.async_away() > CLOCK:
            raise InfluxError("clock")
        if await client.async_retention() is not None:
            # the server itself deletes what gets old: no place for an only copy
            raise InfluxError("keeps")
        if not version.startswith("3"):  # it has no mappings between names
            await client.async_same_place()
        convert, sends = self._watch.sender()
        if not sends:
            raise InfluxError("not_sending")
        if convert is None:
            raise InfluxError("version")
        return Way(client, convert, self._precision(), target.own)

    def _stopped(self) -> bool:
        return self._c.store.closed

    async def _async_check(self, way: Way, entity_id: str, end: float) -> Checked:
        """Compare one entity and note what was found."""
        found = await influx_check.async_check(self._c.hass, way, entity_id, end, self._stopped)
        if entry := self._on.get(entity_id):
            entry.update(problem=found.problem, missing=found.missing or None)
        return found

    # ---- how long in Home Assistant --------------------------------------

    @property
    def _options(self) -> list[int]:
        return [days for days in DAYS if days < self._c.standard_days()]

    def _fits(
        self, days: int, current: int | None, used: EntityUsage | None
    ) -> tuple[int | None, str | None]:
        """Days in Home Assistant when ``days`` are asked for; and why it is more.

        None: what applies now stays. ``current``: what it keeps by a setting of
        its own or a rule.
        """
        if current is not None and current <= days:
            return None, None
        if used is None or used.unknown:
            return None, "unknown"
        standard = self._c.standard_days()
        for more in self._options:
            if more >= days and not group_rules.protects(used, str(more), standard):
                if current is not None and current <= more:
                    return None, None
                return more, "dashboard" if more > days else None
        if used.history_readers:
            return None, "reader"
        return None, "outside" if used.outside_history else "dashboard"

    async def _async_days(
        self, entities: Iterable[str], days: int
    ) -> dict[str, tuple[int | None, str | None]]:
        """Entity -> the days it gets, and why it is not the number asked for."""
        wanted = set(entities)
        own = await self._async_own()
        usage = await self._c.async_usage(wanted)
        return {e: self._fits(days, own.get(e), usage.get(e)) for e in wanted}

    async def _async_own(self) -> dict[str, int]:
        """Entity -> days, where a setting of its own or a rule says so."""
        tiers = {**await self._c.group_rules.async_enforced(), **self._c.store.data.retention}
        own = {e: days for e, tier in tiers.items() if (days := tier_days(tier)) is not None}
        for entity_id, days in self._c.keep_longer.held().items():
            # no rule keeps it that long any more, and nobody was asked yet
            if entity_id not in self._c.store.data.retention:
                own[entity_id] = max(days, own.get(entity_id, 0))
        return own

    async def _async_longer(self) -> dict[str, int]:
        """Entity -> days, where someone wanted it kept longer than the standard."""
        standard = self._c.standard_days()
        return {e: days for e, days in (await self._async_own()).items() if days > standard}

    # ---- what the panel shows ------------------------------------------

    def deadline(self) -> float | None:
        """When Home Assistant's own purge reaches values that are not compared.

        None: nothing fails, or the standard is enforced here, where they are held back.
        """
        data = self._data
        if data["failed_since"] is None or not self._on or self._c.keep_longer.enforced():
            return None
        standard = self._c.standard_days() * DAY
        away: float | None = self._c.store.data.influx["away_since"]
        if data["error"] == "unreachable" and away is not None:
            return away + standard  # until then it was sent as it came
        last = data["good_at"] or min(entry["since"] for entry in self._on.values())
        return float(last) + standard - max(self._short().values(), default=0) * DAY

    def _short(self) -> dict[str, int]:
        """Archived entity -> days, where it keeps less than the standard by its own setting."""
        tiers, standard = self._c.store.data.retention, self._c.standard_days()
        return {
            e: days
            for e in self._on
            if (days := tier_days(tiers.get(e)) or 0) > 0 and days < standard
        }

    def failing_long(self) -> bool:
        """Whether something could not be compared for so long that it is worth a repair."""
        since = self._data["failed_since"]
        return bool(self._on and since and time.time() - since > FAILED_LONG)

    def _from(self) -> float | None:
        """Since when values can be in the archive: what Home Assistant had when it began."""
        days, standard = self._days_before(), self._c.standard_days()
        began = [e["since"] - days.get(i, standard) * DAY for i, e in self._on.items()]
        return min(began, default=None)

    def status(self) -> dict[str, Any]:
        """The few figures for the page, without asking InfluxDB."""
        data = self._data
        return {
            "on": len(self._on),
            "short": len(self._short()),
            "days": data["days"],
            "options": self._options,
            "standard": self._c.standard_days(),
            "keep": data["keep"],
            "from": self._from(),
            "freed": sum(entry["freed"] or 0 for entry in self._on.values()),
            "problems": sum(entry["problem"] is not None for entry in self._on.values()),
            "unchecked": sum(entry["checked"] is None for entry in self._on.values()),
            "running": self._step,
            "error": data["error"],
            "last": data["last"],
            "deadline": self.deadline(),
        }

    async def async_list(self, days: int | None = None) -> dict[str, Any]:
        """Every entity with history, whether it is archived and what that frees."""
        try:
            await self._async_way()
            state = "ready"
        except InfluxError as err:
            state = err.key
        data = self._c.store.data
        infos: dict[str, Any] = (data.analysis or {}).get("entities") or {}
        known = sorted({*infos, *self._on})
        days = self._check_days(self._data["days"] if days is None else days)
        fits = await self._async_days(known, days)
        excluded, short = set(data.excluded), self._short()
        longer, before = await self._async_longer(), self._days_before()
        rows: dict[str, Entity] = {}
        for entity_id in known:
            info = infos.get(entity_id) or {}
            wanted, why = fits[entity_id]
            row: Entity = {
                "on": entity_id in self._on,
                "bytes": estimate.state_bytes(info),
                "frees": estimate.freed_bytes(info, wanted) if wanted else 0,
                "days": wanted,
            }
            if why:
                row["why"] = why
            if entity_id in longer:
                row["longer"] = longer[entity_id]
            if entity_id in excluded:
                row["locked"] = "excluded"
            elif data.retention.get(entity_id) == TIER_DROP:
                row["locked"] = "drop"
            if entry := self._on.get(entity_id):
                row["checked"] = entry["checked"]
                row["values"], row["without"] = entry["values"], entry["without"]
                row["problem"], row["missing"] = entry["problem"], entry["missing"]
                row["short"] = entity_id in short
                if entity_id in before:
                    row["before"] = before[entity_id]
            rows[entity_id] = row
        for entity_id in _worth(rows):
            rows[entity_id]["worth"] = True
        return {"state": state, "rows": rows, "status": self.status()}

    # ---- the switches --------------------------------------------------

    async def async_switch(self, names: Iterable[str], *, on: bool) -> dict[str, Any]:
        """Archive these entities, or archive them no longer. Neither deletes anything."""
        names = sorted(set(names))
        if on:
            await self._async_way()
            data = self._c.store.data
            if any(e in data.excluded or data.retention.get(e) == TIER_DROP for e in names):
                raise InfluxError("not_recorded")
            if unsent := await self._pick.async_unsent(names):
                await self._pick.async_switch(unsent, on=True)
                await self._pick.async_apply()
                if await self._pick.async_unsent(unsent):
                    raise InfluxError("lines")
            fresh = [e for e in names if e not in self._on]
            for entity_id in fresh:
                self._on[entity_id] = {**NEW_ENTRY, "since": time.time()}
        else:
            fresh = [e for e in names if e in self._on]
            for entity_id in fresh:
                entry = self._on.pop(entity_id)
                self._due.pop(entity_id, None)
                if entry["set"] and self._c.tier_of(entity_id) == entry["set"]:
                    # as it was before; that keeps more, so nothing goes
                    self._c.retention.set_tier(entity_id, entry["before"], settle=False)
            self._c.retention.settled()
            if not self._on:
                self._data.update(error=None, failed_since=None)
        if fresh:
            action = "influx_archive_on" if on else "influx_archive_off"
            self._c.store.log(action, 0, {"count": len(fresh)})
            self._c.renames.remember()
            self._c.store.schedule_save()
            self._c.async_update_listeners()
        self.start()
        return self.status()

    def start(self) -> None:
        """Compare in the background what was switched on and is not compared yet."""
        if self._busy or all(entry["checked"] for entry in self._on.values()):
            return
        self._begin(self._async_new())

    @property
    def _busy(self) -> bool:
        return self._lock.locked() or (self._task is not None and not self._task.done())

    def _begin(self, work: Any) -> asyncio.Task[None]:
        self._task = self._c.config_entry.async_create_background_task(
            self._c.hass, work, "storage_manager_influx_archive"
        )
        return self._task

    async def _async_new(self) -> None:
        async with self._lock:
            try:
                way = await self._async_way()
                done = 0
                while new := [e for e, entry in self._on.items() if entry["checked"] is None]:
                    self._tell("checking", done, done + len(new))
                    end = time.time() - LATE
                    found = await self._async_check(way, new[0], end)
                    if entry := self._on.get(new[0]):
                        entry.update(checked=end, values=found.values, without=found.without)
                    done += 1
                self._good()
            except InfluxError as err:
                self._failed(err)
            except Exception:  # noqa: BLE001 - logged; the next hour tries again
                _LOGGER.warning("The history was not compared with InfluxDB", exc_info=True)
                self._failed(InfluxError("failed"))
            finally:
                self._tell(None)
                self._c.store.schedule_save()

    def _good(self) -> None:
        """InfluxDB answered; whether every entity is well is another matter."""
        data, now = self._data, time.time()
        data["error"] = None
        if any(entry["problem"] for entry in self._on.values()):
            data["failed_since"] = data["failed_since"] or now
        else:
            data.update(failed_since=None, good_at=now)

    def _failed(self, err: InfluxError) -> None:
        data = self._data
        level = logging.DEBUG if data["error"] else logging.WARNING
        _LOGGER.log(level, "Nothing goes to the archive: %s (%s)", err.key, err.detail)
        data["error"] = err.key
        data["failed_since"] = data["failed_since"] or time.time()

    def _tell(self, step: str | None, done: int = 0, of: int = 0) -> None:
        self._step = {"step": step, "done": done, "of": of} if step else None
        if step is None or time.monotonic() - self._told > TELL_EVERY:
            self._told = time.monotonic()
            self._c.async_update_listeners()

    # ---- shorter in Home Assistant ---------------------------------------

    def _check_days(self, days: int) -> int:
        if days not in DAYS:
            raise HomeAssistantError(f"Unsupported number of days: {days}")
        return days

    async def _async_plan(self, days: int) -> tuple[dict[str, int], dict[str, str]]:
        """Entity -> the shorter time it gets; and why the others stay as they are."""
        fits = await self._async_days(self._on, self._check_days(days))
        plan: dict[str, int] = {}
        stays: dict[str, str] = {}
        for entity_id, (wanted, why) in sorted(fits.items()):
            entry = self._on[entity_id]
            if entry["checked"] is None or entry["problem"]:
                stays[entity_id] = entry["problem"] or "unchecked"
            elif wanted is not None:
                plan[entity_id] = wanted
            elif why:
                stays[entity_id] = why
        return plan, stays

    async def async_preview(self, days: int) -> dict[str, Any]:
        """What the shorter time deletes in Home Assistant."""
        plan, stays = await self._async_plan(days)
        infos: dict[str, Any] = (self._c.store.data.analysis or {}).get("entities") or {}
        frees = {e: estimate.freed_bytes(infos.get(e) or {}, kept) for e, kept in plan.items()}
        usage = await self._c.async_usage(set(plan))
        longer = await self._async_longer()
        lasting = await database.async_first_hours(self._c.hass, sorted(plan))
        planned = undo.AVAILABLE and bool(self._c.options[CONF_TARGETED_BACKUP])
        by_size = sorted(plan, key=lambda e: (-frees[e], e))
        total = sum(frees.values())
        return {
            "days": days,
            "standard": self._c.standard_days(),
            "entities": len(plan),
            "entity_ids": by_size,
            "longer": {e: kept for e, kept in plan.items() if kept != days},
            # so far kept longer than the standard, because someone wanted that
            "were_longer": {e: longer[e] for e in by_size if e in longer},
            "bytes": total,
            "before": sum(estimate.state_bytes(infos.get(e) or {}) for e in plan),
            "values": sum(self._on[e]["values"] or 0 for e in plan),
            "without": sum(self._on[e]["without"] or 0 for e in plan),
            "stays": stays,
            # no curve in Home Assistant for the time before
            "no_statistics": [e for e in by_size if e not in lasting][:NAMES],
            "dashboards": sum(bool(u.dashboards or u.dashboard_cards) for u in usage.values()),
            "keep": self._data["keep"],
            "safety": await self._c.async_safety_plan(delete_bytes=total, undo=planned)
            if plan
            else None,
        }

    async def async_shorten(self, days: int, expect: Iterable[str]) -> dict[str, Any]:
        """The confirmed change: compare once more, then keep less in Home Assistant.

        ``expect``: the entities the preview named; no other one is shortened.
        """
        self._check_days(days)
        raise_if_busy(self._c.lock)
        if self._busy:
            raise HomeAssistantError("Another cleanup is running")
        await self._async_way()
        task = self._begin(self._async_shorten(days, set(expect)))
        await asyncio.wait({task}, timeout=WAIT)
        return self.status()

    async def _async_shorten(self, days: int, expect: set[str]) -> None:
        data = self._data
        last: dict[str, Any] = {"at": time.time(), "entities": 0, "bytes": 0, "error": None}
        async with self._lock:
            try:
                way = await self._async_way()
                plan = {e: kept for e, kept in (await self._async_plan(days))[0].items()}
                plan = {e: kept for e, kept in plan.items() if e in expect}
                good, begun = await self._async_compared(way, plan)
                data["days"] = days
                if good:
                    last |= await self._async_cut(good, begun)
                self._good()
            except InfluxError as err:
                last["error"] = err.key
                self._failed(err)
            except HomeAssistantError as err:
                _LOGGER.warning("The archived history was not shortened: %s", err)
                last["error"] = "failed"
            finally:
                data["last"] = last
                self._tell(None)
                self._c.store.schedule_save()

    async def _async_compared(
        self, way: Way, plan: dict[str, int]
    ) -> tuple[dict[str, int], tuple[float, float]]:
        """Those of the plan InfluxDB holds completely; and when the comparison began."""
        begun = (time.time(), time.monotonic())
        good: dict[str, int] = {}
        for done, (entity_id, kept) in enumerate(plan.items()):
            self._tell("checking", done, len(plan))
            found = await self._async_check(way, entity_id, begun[0] - kept * DAY + AHEAD)
            if found.problem is None:
                good[entity_id] = kept
        self._tell("deleting", len(plan), len(plan))
        return good, begun

    def _covers(self, begun: tuple[float, float]) -> None:
        """Right before a deletion: whether the comparison still says something about it."""
        at, tick = begun
        if self._came_back >= tick or not -60 <= time.time() - at <= SLOW:
            raise InfluxError("slow")

    async def _async_cut(self, good: dict[str, int], begun: tuple[float, float]) -> dict[str, Any]:
        retention = self._c.retention
        before = {e: self._c.tier_of(e) for e in good}
        by_days: dict[int, list[str]] = {}
        for entity_id, kept in good.items():
            by_days.setdefault(kept, []).append(entity_id)
        infos: dict[str, Any] = (self._c.store.data.analysis or {}).get("entities") or {}
        frees = {e: estimate.freed_bytes(infos.get(e) or {}, kept) for e, kept in good.items()}

        def apply() -> None:
            self._covers(begun)
            for entity_id, kept in good.items():
                retention.set_tier(entity_id, str(kept), settle=False)
                entry = self._on[entity_id]
                if entry["set"] is None:
                    entry["before"] = before[entity_id]
                entry.update(set=str(kept), freed=(entry["freed"] or 0) + frees[entity_id])
            self._hold(good)
            retention.settled()

        gone = [e for e in good if e not in self._on]
        if gone:  # switched off meanwhile
            raise InfluxError("changed")
        done = await retention.async_purge_now(
            by_days,
            apply=apply,
            action="influx_archive",
            details={"days": min(by_days)},
            revert={"retention": {e: [before[e], str(kept)] for e, kept in good.items()}},
        )
        self._c.invalidate_usage()
        self._c.invalidate("files")
        if done["blocked"]:
            return {"error": "blocked", "reason": done["blocked"]["reason"]}
        return {
            "entities": len(good),
            "bytes": done["estimate"],
            "undo": bool(done["undo"]),
            "rows_left": done.get("rows_left"),
        }

    def _hold(self, entities: Iterable[str]) -> None:
        """InfluxDB has the only copy from now on: its time there is the archive's."""
        influx = self._c.store.data.influx
        self._data["held"] = sorted({*self._data["held"], *entities})
        for entity_id in entities:
            influx["keep_own"].pop(entity_id, None)

    # ---- the scheduled run -----------------------------------------------

    async def async_run(self) -> int:
        """After the nightly runs: compare, then delete what they left to this one."""
        self.settle()
        if not self._on or self._busy:
            return 0
        async with self._lock:
            try:
                return await self._async_night(await self._async_way())
            except InfluxError as err:
                self._failed(err)
                return 0
            finally:
                self._tell(None)
                self._c.store.schedule_save()

    async def _async_night(self, way: Way) -> int:
        rules = await self._async_rules()
        due = {e: days for e, days in self._due.items() if self._still(e, days, rules)}
        good, begun = await self._async_compared(way, due)
        standard = self._c.standard_days()
        for entity_id in [e for e in self._on if e not in due]:
            # Home Assistant itself deletes these next: compared a day ahead
            await self._async_check(way, entity_id, begun[0] - (standard - 1) * DAY + AHEAD)
        async with self._c.lock:
            self._covers(begun)
            # another time chosen meanwhile, or Undo: that counts
            good = {e: days for e, days in good.items() if self._still(e, days, rules)}
            by_days: dict[int, list[str]] = {}
            for entity_id, days in good.items():
                by_days.setdefault(days, []).append(entity_id)
            details: dict[str, Any] = {"entities": len(good), "kept": len(due) - len(good)}

            def write(failed: dict[str, Any]) -> None:
                self._c.store.log("influx_archive_run", 0, {**details, **failed})

            if due:
                self._hold(good)
                async with self._c.store.async_scheduled("influx_archive", dict(details), write):
                    left = 0
                    for days, ids in by_days.items():
                        left += await database.async_purge_entities(self._c.hass, ids, days)
                    if left:
                        details["rows_left"] = left
        self._due = {e: days for e, days in self._due.items() if e in due and e not in good}
        self._data["run"] = {"at": time.time(), **details}
        self._good()
        return len(good)

    async def _async_rules(self) -> set[str]:
        """Entities a rule may cut now: a use that needs more days protects them."""
        try:
            return set(await self._c.group_rules.async_due())
        except Exception:  # noqa: BLE001 - what a rule would cut stays until the next run
            _LOGGER.warning("What uses archived entities could not be read", exc_info=True)
            return set()

    def _still(self, entity_id: str, days: int, rules: set[str]) -> bool:
        """Whether the settings of now still keep an archived entity for ``days`` only."""
        if entity_id not in self._on:
            return False
        c = self._c
        tier = c.tier_of(entity_id)
        if tier == TIER_DEFAULT:
            rule = c.group_rules.resolve().get(entity_id)
            tier = rule["tier"] if rule and entity_id in rules else tier
        own = tier_days(tier)
        if c.keep_longer.enforced() and days == c.standard_days():
            return own is None or own <= days
        return own == days

    async def async_tick(self) -> None:
        """Every hour: what could not be done goes on once InfluxDB is back."""
        if self._data["error"] and self._on:
            await self.async_run()
        self.start()

    # ---- renames -------------------------------------------------------

    def follow_rename(self, old: str, new: str) -> bool:
        """The switch goes along; what was sent under the old name keeps its time."""
        moved = False
        if (entry := self._on.pop(old, None)) is not None:
            self._on[new] = entry
            moved = True
        if (days := self._due.pop(old, None)) is not None:
            self._due[new] = days
        if old in self._data["held"] and new not in self._data["held"]:
            self._data["held"] = sorted([*self._data["held"], new])
            moved = True
        return moved


NEW_ENTRY: dict[str, Any] = {
    "since": 0.0,
    # compared for the first time, up to then
    "checked": None,
    "values": None,
    "without": None,
    "missing": None,
    "problem": None,
    # the tier the archive gave it, and the one it had
    "set": None,
    "before": TIER_DEFAULT,
    "freed": None,
}


def _worth(rows: dict[str, Entity]) -> list[str]:
    """The few entities that make up most of what can be freed."""
    free = {
        e: row["frees"]
        for e, row in rows.items()
        # one that someone keeps longer is not proposed
        if row["frees"] >= WORTH_BYTES and not row["on"] and "longer" not in row
    }
    open_ = (row for row in rows.values() if not row["on"] and "longer" not in row)
    total, seen, found = sum(row["frees"] for row in open_), 0, []
    for entity_id in sorted(free, key=lambda e: (-free[e], e)):
        if seen >= total * WORTH:
            break
        found.append(entity_id)
        seen += free[entity_id]
    return found
