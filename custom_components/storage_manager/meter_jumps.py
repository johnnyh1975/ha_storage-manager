"""Hours in which a meter seems to have used more than it did: find and correct them.

A meter that reports 0 (or anything far off) for a moment looks to Home
Assistant like a meter that began anew: with the next right reading it counts
all of it once more. The hour then shows years of use, and every total after it
is too high.

Such a jump has a mark that a large use does not have: the reading comes back to
where it was while the sum rose by about a whole reading. It also has to stand
far above what the meter uses in an hour. Tried on four years of measured loads
this took no washing machine for a jump; by size alone thousands would be.

Nothing is corrected without a look and a yes. The correction takes the use
that never was off all totals from that hour on, also off those of the cost
Home Assistant works out for the meter. The undo file holds what was taken off
where; taking it back adds it again.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta
import logging
from typing import TYPE_CHECKING, Any, TypedDict

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from sqlalchemy import text
from sqlalchemy.orm import Session

from . import database, rescue_fit, safety, undo
from .const import CARRY_TS
from .errors import raise_if_busy
from .recorder_tasks import async_run_on_recorder

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator

_LOGGER = logging.getLogger(__name__)

ACTION = "meter_jump_corrected"
HOUR = 3600
# the reading is back within two days
LONGEST = 48
# times the largest use of a normal hour; fewer normal hours than this say nothing
FAR = 5
ENOUGH = 30
# of a thousand hours with use, one may stand out without being the normal one
NORMAL = 0.999
# as much of the reading has to be counted once more
WHOLE = 0.9
# a price this many times larger or smaller than usual is not the price
PRICE_RANGE = 3
# hours the preview draws before and after
BEFORE, AFTER = 6, 5
SHOWN = 20
# how long the search counts
MAX_AGE = 24 * HOUR

type Hour = tuple[float, float | None, float]


class Found(TypedDict):
    """A jump between two hours: ``first`` is still right, ``last`` is right again."""

    first: int
    last: int
    # the hour it shows in
    at: int
    # what was counted although it was never used
    extra: float


class Meta(TypedDict):
    """A meter."""

    id: int
    statistic_id: str
    unit: str | None


class Jump(TypedDict):
    """A jump as the list shows it."""

    statistic_id: str
    metadata_id: int
    unit: str | None
    # the hour, and what it says was used
    at: float
    use: float
    hidden: bool


class Jumps(TypedDict):
    """The newest jumps, and how many there are in all."""

    items: list[Jump]
    count: int
    hidden: int


class Bar(TypedDict):
    """An hour of the charts: its use now, and once corrected."""

    start: float
    now: float
    then: float


class Cost(TypedDict):
    """What the same hour did to the cost of the meter."""

    statistic_id: str
    unit: str | None
    # of that day; ``then`` is None: it cannot be told apart, so it stays
    now: float
    then: float | None


class Preview(Jump):
    """What correcting would change."""

    hours: list[Bar]
    # the use of that day
    day_now: float
    day_then: float
    cost: Cost | None


class Corrected(TypedDict, total=False):
    """What the correction did, or why it did not run."""

    blocked: str
    detail: str | None
    undo: undo.Saved


def find(rows: Sequence[Hour]) -> list[Found]:
    """The jumps in the hours ``(start, reading, sum)`` of one meter."""
    marked: list[tuple[int, int, float]] = []
    at, last = 0, len(rows) - 1
    while at < last:
        end = _back(rows, at) if rows[at][1] else None
        if end is None:
            at += 1
            continue
        marked.append((at, end, _extra(rows, at, end)))
        at = end
    if not marked:
        return []
    steps = [b[2] - a[2] for a, b in zip(rows, rows[1:], strict=False)]
    inside = {k for first, end, _extra_use in marked for k in range(first, end)}
    normal = sorted(s for k, s in enumerate(steps) if s > 0 and k not in inside)
    if len(normal) < ENOUGH:
        return []
    most = normal[int(len(normal) * NORMAL)]
    out: list[Found] = []
    for first, end, extra in marked:
        peak = max(range(first, end), key=lambda k: steps[k])
        # over several hours it can have risen in two steps
        far = FAR * most * WHOLE / (1 if end - first < 2 else 2)
        used = _reading(rows, end) - _reading(rows, first)
        if extra > FAR * most and steps[peak] > far and used <= most * (end - first + 1):
            out.append({"first": first, "last": end, "at": peak + 1, "extra": extra})
    return out


def counted_twice(rows: Sequence[Hour]) -> float:
    """What the sums of these hours hold although it was never used."""
    return sum(jump["extra"] for jump in find(rows))


def _reading(rows: Sequence[Hour], at: int) -> float:
    return rows[at][1] or 0.0


def _extra(rows: Sequence[Hour], first: int, end: int) -> float:
    """What the sum rose by beyond the reading."""
    return rows[end][2] - rows[first][2] - (_reading(rows, end) - _reading(rows, first))


def _back(rows: Sequence[Hour], first: int) -> int | None:
    """The hour the reading is back in, with about all of it counted once more."""
    reading = _reading(rows, first)
    for end in range(first + 1, min(first + LONGEST + 1, len(rows))):
        if rows[end][1] is None:
            continue
        rose, extra = _reading(rows, end) - reading, _extra(rows, first, end)
        if rose >= 0 and extra >= WHOLE * reading > 0:
            return end
        if end == first + 1 and abs(extra) < 1e-6 * max(1.0, reading) and rose < reading:
            return None  # the sum went with the reading: a normal hour
    return None


def corrections(
    meta: Meta,
    rows: Sequence[Hour],
    short: Sequence[tuple[float, float]],
    jump: Found,
    extra: float,
) -> undo.Corrected:
    """What is added to which sums: those in between one by one, all later ones alike.

    ``short``: start and sum of the 5-minute rows from the hour behind ``first``
    to the end of ``last``. Those before the jump are right, and stay.
    """
    first, last = rows[jump["first"]], rows[jump["last"]]
    good = last[2] - extra
    return {
        "statistic_id": meta["statistic_id"],
        "metadata_id": meta["id"],
        "unit": meta["unit"],
        "hours": [[r[0], first[2] - r[2]] for r in rows[jump["first"] + 1 : jump["last"]]],
        "short": [
            [at, max(first[2], total - extra) - total]
            for at, total in short
            if total > good and not rescue_fit.near(total, good)
        ],
        "start": first[0],
        "later": last[0],
        "by": -extra,
        "step": good - first[2],
    }


class Plan(TypedDict):
    """Everything about one jump."""

    preview: Preview
    corrected: list[undo.Corrected]


def _meters(session: Session) -> list[Meta]:
    return [
        {"id": int(i), "statistic_id": str(name), "unit": unit}
        for i, name, unit in session.execute(
            text(
                "SELECT id, statistic_id, unit_of_measurement FROM statistics_meta "
                "WHERE source = 'recorder' AND has_sum ORDER BY id"
            )
        )
    ]


def _rows(session: Session, metadata_id: int) -> list[Hour]:
    return [
        (float(start), state, float(total))
        for start, state, total in session.execute(
            text(
                "SELECT start_ts, state, sum FROM statistics WHERE metadata_id = :m "
                "AND start_ts > :carry AND sum IS NOT NULL ORDER BY start_ts"
            ),
            {"m": metadata_id, "carry": CARRY_TS},
        )
    ]


def _short(session: Session, metadata_id: int, rows: Sequence[Hour], jump: Found) -> list[Any]:
    return [
        (float(start), float(total))
        for start, total in session.execute(
            text(
                "SELECT start_ts, sum FROM statistics_short_term WHERE metadata_id = :m "
                "AND start_ts >= :start AND start_ts < :end AND sum IS NOT NULL ORDER BY start_ts"
            ),
            {
                "m": metadata_id,
                "start": rows[jump["first"]][0] + HOUR,
                "end": rows[jump["last"]][0] + HOUR,
            },
        )
    ]


def _all(session: Session) -> list[Jump]:
    """The jumps of all meters, the newest first."""
    out: list[Jump] = []
    for meta in _meters(session):
        rows = _rows(session, meta["id"])
        out += [_jump(meta, rows, found) for found in find(rows)]
    return sorted(out, key=lambda j: -j["at"])


def _jump(meta: Meta, rows: Sequence[Hour], found: Found) -> Jump:
    at = found["at"]
    return {
        "statistic_id": meta["statistic_id"],
        "metadata_id": meta["id"],
        "unit": meta["unit"],
        "at": rows[at][0],
        "use": rows[at][2] - rows[at - 1][2],
        "hidden": False,
    }


def _after(rows: Sequence[Hour], corrected: undo.Corrected) -> list[float]:
    """The sums once corrected."""
    single = {at: by for at, by in corrected["hours"]}  # noqa: C416 - pairs out of a list
    return [
        total + (corrected["by"] if at >= corrected["later"] else single.get(at, 0.0))
        for at, _state, total in rows
    ]


def _of_day(rows: Sequence[Hour], sums: Sequence[float], at: float) -> float:
    """The use of the local day ``at`` lies in."""
    start = dt_util.start_of_local_day(dt_util.as_local(dt_util.utc_from_timestamp(at)))
    end = dt_util.start_of_local_day(start + timedelta(hours=36)).timestamp()
    within = [k for k, row in enumerate(rows) if start.timestamp() <= row[0] < end]
    return sums[within[-1]] - sums[max(within[0] - 1, 0)]


def _cost(
    session: Session, name: str, rows: Sequence[Hour], jump: Found
) -> tuple[Cost, undo.Corrected | None] | None:
    """What the jump did to the cost of the meter, and how to take it back.

    Home Assistant multiplies each use with the price, so the cost of the hour
    holds the extra use at the price of these days. None: it did not jump.
    """
    meta = next((m for m in _meters(session) if m["statistic_id"] == name), None)
    costs = _rows(session, meta["id"]) if meta is not None else []
    place = {row[0]: k for k, row in enumerate(costs)}
    first, last = (place.get(rows[jump[k]][0]) for k in ("first", "last"))
    if meta is None or first is None or last is None:
        return None
    # the price, from the month before
    early = max(jump["first"] - 30 * 24, 0)
    while early < jump["first"] and rows[early][0] not in place:
        early += 1
    used = rows[jump["first"]][2] - rows[early][2]
    paid = costs[first][2] - costs[place[rows[early][0]]][2] if used else 0.0
    step = costs[last][2] - costs[first][2]
    real = _reading(rows, jump["last"]) - _reading(rows, jump["first"])
    whole = real + jump["extra"]
    sums = [row[2] for row in costs]
    at = rows[jump["at"]][0]
    found: Cost = {
        "statistic_id": name,
        "unit": meta["unit"],
        "now": _of_day(costs, sums, at),
        "then": None,
    }
    if used <= 0 or paid <= 0:
        return (found, None) if step else None
    seems = step * used / paid
    if seems < jump["extra"] / 10:
        return None
    if not whole / PRICE_RANGE <= seems <= whole * PRICE_RANGE:
        return found, None
    extra = step * jump["extra"] / whole
    same: Found = {"first": first, "last": last, "at": last, "extra": extra}
    corrected = corrections(meta, costs, _short(session, meta["id"], costs, same), same, extra)
    found["then"] = _of_day(costs, _after(costs, corrected), at)
    return found, corrected


def plan(session: Session, metadata_id: int, at: float, costs: dict[str, str]) -> Plan | None:
    """What correcting the jump in the hour ``at`` changes; None: it is not there (any more)."""
    meta = next((m for m in _meters(session) if m["id"] == metadata_id), None)
    if meta is None:
        return None
    rows = _rows(session, metadata_id)
    jump = next((j for j in find(rows) if rows[j["at"]][0] == at), None)
    if jump is None:
        return None
    own = corrections(meta, rows, _short(session, metadata_id, rows, jump), jump, jump["extra"])
    now, then = [row[2] for row in rows], _after(rows, own)
    name = costs.get(meta["statistic_id"])
    cost = _cost(session, name, rows, jump) if name else None
    shown = range(max(jump["at"] - BEFORE, 1), min(jump["at"] + AFTER + 1, len(rows)))
    return {
        "preview": {
            **_jump(meta, rows, jump),
            "hours": [
                {"start": rows[k][0], "now": now[k] - now[k - 1], "then": then[k] - then[k - 1]}
                for k in shown
            ],
            "day_now": _of_day(rows, now, at),
            "day_then": _of_day(rows, then, at),
            "cost": cost[0] if cost is not None else None,
        },
        "corrected": [own, *([cost[1]] if cost is not None and cost[1] is not None else [])],
    }


def _add(session: Session, corrected: undo.Corrected, sign: int) -> None:
    """Apply a correction, or take it back with ``sign`` -1."""
    key = {"m": corrected["metadata_id"]}
    for name, single, later in (
        ("statistics", corrected["hours"], corrected["later"]),
        ("statistics_short_term", corrected["short"], corrected["later"] + HOUR),
    ):
        change = f"UPDATE {name} SET sum = sum + :by WHERE metadata_id = :m "  # noqa: S608 - fixed names
        for at, by in single:
            session.execute(
                text(f"{change} AND start_ts = :at"), {**key, "at": at, "by": sign * by}
            )
        session.execute(
            text(f"{change} AND start_ts >= :at AND sum IS NOT NULL"),
            {**key, "at": later, "by": sign * corrected["by"]},
        )


def _take_back(session: Session, corrected: undo.Corrected, name: str) -> bool:
    """Add what was taken off again; False when the statistic is no longer as it was left.

    The step between the two hours tells whether the correction is in it, so
    nothing is added twice after an Undo that was cut short.
    """
    here = session.execute(
        text("SELECT statistic_id, unit_of_measurement FROM statistics_meta WHERE id = :m"),
        {"m": corrected["metadata_id"]},
    ).first()
    if here is None or tuple(here) != (name, corrected["unit"]):
        return False
    sums = {
        float(start): float(total)
        for start, total in session.execute(
            text(
                "SELECT start_ts, sum FROM statistics WHERE metadata_id = :m "
                "AND start_ts IN (:start, :later) AND sum IS NOT NULL"
            ),
            {
                "m": corrected["metadata_id"],
                "start": corrected["start"],
                "later": corrected["later"],
            },
        )
    }
    if len(sums) < 2:
        return False
    step = sums[corrected["later"]] - sums[corrected["start"]]
    if abs(step - corrected["step"]) > abs(corrected["by"]) / 2:
        return abs(step - corrected["step"] + corrected["by"]) <= abs(corrected["by"]) / 2
    _add(session, corrected, -1)
    return True


class MeterJumps:
    """Lists the jumps, and corrects one after a yes."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        self._c = coordinator

    async def async_list(self) -> Jumps | None:
        """The jumps there are; looked for once a day, and after a change. None: not readable."""
        found: list[Jump] | None = await self._c.cached(
            "meter_jumps", MAX_AGE, lambda: database.async_read(self._c.hass, _all)
        )
        if found is None:
            return None
        fine = set(self._c.store.data.jumps_fine)
        items: list[Jump] = [
            {**j, "hidden": _key(j["metadata_id"], j["at"]) in fine} for j in found
        ]
        # the ones to look at first, each part still newest first
        items.sort(key=lambda j: j["hidden"])
        hidden = sum(j["hidden"] for j in items)
        return {"items": items[:SHOWN], "count": len(items) - hidden, "hidden": hidden}

    async def _async_plan(self, metadata_id: int, at: float) -> Plan:
        costs = _cost_sensors(self._c.hass)
        found: Plan | None = await database.async_read(
            self._c.hass, lambda s: plan(s, metadata_id, at, costs)
        )
        if found is None:
            self._changed()
            raise HomeAssistantError("jump_gone")
        return found

    async def async_preview(self, metadata_id: int, at: float) -> Preview:
        """What one jump did, and what is left once it is corrected."""
        shown = (await self._async_plan(metadata_id, at))["preview"]
        shown["hidden"] = _key(metadata_id, at) in self._c.store.data.jumps_fine
        return shown

    async def async_hide(self, metadata_id: int, at: float, hidden: bool) -> None:
        """Take it for right, or show it among the possible ones again."""
        data, key = self._c.store.data, _key(metadata_id, at)
        kept = [k for k in data.jumps_fine if k != key]
        data.jumps_fine = [*kept, key] if hidden else kept
        self._c.store.schedule_save()
        self._c.invalidate("health")

    async def async_correct(self, metadata_id: int, at: float) -> Corrected:
        """Take the use that never was off the sums, with Undo."""
        hass = self._c.hass
        raise_if_busy(self._c.lock)
        if not (await self._c.async_schema())["ok"]:
            raise HomeAssistantError("schema_unknown")
        async with self._c.lock:
            self._c.set_busy("meter_jump")
            try:
                try:
                    await self._c.safety.async_safety(skip_backup=True, backup_needed=False)
                except safety.SafetyError as err:
                    return {"blocked": err.reason, "detail": err.detail}
                planned = await self._async_plan(metadata_id, at)
                saved = await self._async_write(metadata_id, at, planned)
            finally:
                self._c.set_busy(None)
        self._changed()
        await hass.async_create_task(self._c.async_refresh())
        return {"undo": saved}

    async def _async_write(self, metadata_id: int, at: float, planned: Plan) -> undo.Saved:
        hass = self._c.hass
        undo_id = undo.new_id()
        path = undo.path_for(hass.config.config_dir, undo_id)
        spec = undo.Spec(corrected=planned["corrected"])
        info = await database.async_read(hass, lambda s: undo.export(s, path, spec))
        saved: undo.Saved = {"id": undo_id, "bytes": info["bytes"], "rows": info["rows"]}
        names = [c["statistic_id"] for c in planned["corrected"]]
        note: dict[str, Any] = {
            "statistic_id": names[0],
            "at": at,
            "unit": planned["preview"]["unit"],
            "use": planned["preview"]["use"],
            "shifted": names,
            "undo": saved,
        }
        costs = _cost_sensors(hass)
        done: list[bool] = []

        def write(session: Session) -> bool:
            # the recorder may have written meanwhile, or the person elsewhere
            again = plan(session, metadata_id, at, costs)
            if again is None or again["corrected"] != planned["corrected"]:
                return False
            for corrected in again["corrected"]:
                _add(session, corrected, 1)
            return True

        try:
            await self._c.store.async_mark_running(ACTION, note, or_stop=True)
        except HomeAssistantError:
            await self._c.undo_files.async_drop(saved)
            raise
        failed: str | None = "stopped"
        try:
            if not await async_run_on_recorder(
                hass, lambda instance: done.append(database.run_write(instance, write))
            ):  # pragma: no cover - recorder internals changed
                raise HomeAssistantError("rescue_unavailable")
            if not done[-1]:
                raise HomeAssistantError("jump_gone")
            failed = None
        except Exception as err:
            failed = str(err)[:200] or type(err).__name__
            raise
        finally:
            self._c.store.data.running = None
            self._c.store.log(ACTION, 0, {**note, **({"failed": failed} if failed else {})})
        return saved

    async def async_revert(self, items: list[undo.Corrected], since: float) -> int:
        """Put the sums back as they were; returns how many statistics could not be."""
        renamed = self._c.store.data.renamed
        names = [undo.follow(renamed, c["statistic_id"], since) for c in items]
        left: list[int] = []

        def write(session: Session) -> int:
            return sum(
                not _take_back(session, c, name) for c, name in zip(items, names, strict=True)
            )

        if not await async_run_on_recorder(
            self._c.hass, lambda instance: left.append(database.run_write(instance, write))
        ):  # pragma: no cover - recorder internals changed
            raise HomeAssistantError("undo_unavailable")
        self._changed()
        return left[-1]

    def _changed(self) -> None:
        self._c.invalidate("meter_jumps", "health")


def _key(metadata_id: int, at: float) -> str:
    """What a jump is remembered by, also after the entity got another name."""
    return f"{metadata_id}:{int(at)}"


def _cost_sensors(hass: HomeAssistant) -> dict[str, str]:
    """Meter -> the cost sensor Home Assistant made for it."""
    found = (hass.data.get("energy") or {}).get("cost_sensors")
    return dict(found) if isinstance(found, dict) else {}
