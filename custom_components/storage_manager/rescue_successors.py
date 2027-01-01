"""Give the hours of an old entity to the one that took its place (rescue.py).

After a device is swapped or renamed the years before it stand under a name
Home Assistant no longer knows. The person says which entity of now goes on for
it; nothing is matched by itself. The rules:

- Old hours only go in front of the first own hour of the successor, be that
  now or in the source, never into a gap of it.
- The readings of two devices are never compared: what was used between the two
  is not known, and nothing is made up for it.
- Several old ones of one successor follow each other. Where two ran at the
  same time the newer one counts, and one that ran within the time of another
  brings nothing.
- The unit has to be one that can be converted, and the kind the same.

The hours are put together in the file the source was read into, as one
statistic. From there on they are written and undone like any other.

What touches the file is blocking.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from pathlib import Path
import re
from typing import TypedDict

from homeassistant.core import HomeAssistant
from sqlalchemy import text
from sqlalchemy.orm import Session

from . import rescue_fit, salvage
from .statistic_move import similar

HOUR = 3600
DAY = 86400
# use per day is compared over this long at most: a whole year has every season
COMPARED = 365 * DAY
# what was used per day then and now is that many times apart: perhaps another device
FAR = 5

type Convert = Callable[[float], float]


class Old(TypedDict):
    """A statistic of the source whose entity is gone."""

    # its id in what was read
    old_id: int
    statistic_id: str
    unit: str | None
    sum: bool
    mean_type: int


class Shown(TypedDict):
    """An old entity in the panel, and what its successor makes of it."""

    statistic_id: str
    unit: str | None
    meter: bool
    energy: bool
    hours: int
    first: float
    last: float
    # its cost is a statistic of its own, which needs a successor too
    cost: str | None
    target: str | None
    # what comes back of it, and up to where
    brought: int
    until: float | None
    # what it joins up with: the next old entity, or the successor itself
    next: str | None
    next_start: float | None
    # whole days that stay empty before that, and that both ran at the same time
    empty_days: int
    both_days: int
    # hours left out because they are older than what is kept
    aged: bool
    # use per day of a meter in the unit of now, then and now
    then: float | None
    now: float | None
    unit_now: str | None
    far: bool
    # "grid", "return" or "solar" when the Energy dashboard uses both for different things
    role: str | None
    role_now: str | None


class Target(TypedDict):
    """The statistic of now that gets old hours."""

    statistic_id: str
    unit: str | None
    # its first hour now
    before: float
    # a meter: that hour's sum, the total carried on to it, whether it may fall
    first: rescue_fit.First | None
    carried: float
    falls: bool
    # older hours would only be deleted again
    since: float
    # its own hours of the source in front of that, cleaned and in the unit of
    # now, and how they fit to it (base, shift)
    own: list[salvage.Hour]
    fit: tuple[float, float]
    # use per day, and what the Energy dashboard uses it for
    per_day: float | None
    role: str | None


class Put(TypedDict):
    """The hours a statistic gets in front of its first one, old ones among them."""

    rows: list[salvage.Hour]
    shift: float
    converted: bool


class Successor(TypedDict):
    """An entity that could go on for an old one."""

    entity_id: str
    name: str


def closeness(old: str, new: str) -> float:
    """How alike two names are. Phase 1 is never phase 2: other numbers count against it."""
    numbers = [set(re.findall(r"\d+", name)) for name in (old, new)]
    return similar(old, new) - (
        0.5 if numbers[0] and numbers[1] and not numbers[0] & numbers[1] else 0
    )


def shown(
    olds: list[Old], spans: Mapping[int, salvage.Span], energy: Collection[str]
) -> list[Shown]:
    """The old entities there are hours of: the Energy dashboard's first, then the longest."""
    names = {old["statistic_id"] for old in olds if old["old_id"] in spans}
    out: list[Shown] = []
    for old in olds:
        name = old["statistic_id"]
        if (span := spans.get(old["old_id"])) is None:
            continue
        costs = (f"{name}_cost", f"{name}_compensation")
        out.append(
            {
                "statistic_id": name,
                "unit": old["unit"],
                "meter": old["sum"],
                "energy": name in energy,
                "hours": span[0],
                "first": span[1],
                "last": span[2],
                "cost": next((c for c in costs if c in names), None) if old["sum"] else None,
                **_NOTHING,
            }
        )
    return sorted(out, key=lambda o: (not o["energy"], -o["hours"], o["statistic_id"]))


class _Choice(TypedDict):
    target: str | None
    brought: int
    until: float | None
    next: str | None
    next_start: float | None
    empty_days: int
    both_days: int
    aged: bool
    then: float | None
    now: float | None
    unit_now: str | None
    far: bool
    role: str | None
    role_now: str | None


_NOTHING: _Choice = {
    "target": None,
    "brought": 0,
    "until": None,
    "next": None,
    "next_start": None,
    "empty_days": 0,
    "both_days": 0,
    "aged": False,
    "then": None,
    "now": None,
    "unit_now": None,
    "far": False,
    "role": None,
    "role_now": None,
}


def unchosen(old: Shown) -> Shown:
    """An old entity as it was before a successor was chosen."""
    return {**old, **_NOTHING}


def _inside(a: Shown, b: Shown) -> bool:
    """Whether ``a`` ran only while ``b`` did; of two over the same time the first by name stays."""
    if (a["first"], a["last"]) == (b["first"], b["last"]):
        return a["statistic_id"] > b["statistic_id"]
    return a["first"] >= b["first"] and a["last"] <= b["last"]


def _per_day(rows: list[salvage.Hour]) -> float | None:
    """What a meter used per day in its last year; None: it ran for less than a day."""
    last = rows[-1]
    first = next(r for r in rows if r["start"] >= last["start"] - COMPARED)
    days = (last["start"] - first["start"]) / DAY
    return (last["sum"] - first["sum"]) / days if days >= 1 else None


def per_day(session: Session, metadata_id: int, now: float) -> float | None:
    """What a meter of now used per day in the last year."""
    rows = session.execute(
        text(
            "SELECT start_ts, sum FROM statistics WHERE metadata_id = :m AND start_ts IN ("
            "(SELECT MIN(start_ts) FROM statistics "
            "WHERE metadata_id = :m AND start_ts >= :since AND sum IS NOT NULL), "
            "(SELECT MAX(start_ts) FROM statistics "
            "WHERE metadata_id = :m AND start_ts >= :since AND sum IS NOT NULL)) "
            "ORDER BY start_ts"
        ),
        {"m": metadata_id, "since": now - COMPARED},
    ).all()
    if len(rows) < 2 or rows[1][0] - rows[0][0] < DAY:
        return None
    return (float(rows[1][1]) - float(rows[0][1])) / (float(rows[1][0] - rows[0][0]) / DAY)


def _far(then: float | None, now: float | None) -> bool:
    if then is None or now is None:
        return False
    low, high = sorted((abs(then), abs(now)))
    return high > FAR * low


def put_together(
    target: Target,
    chosen: list[tuple[Old, Shown, list[salvage.Hour]]],
    roles: Mapping[str, str],
    several: bool,
) -> tuple[Put | None, list[Shown]]:
    """The hours the successor gets, and what comes of each old entity.

    ``chosen``: the old ones with their hours as they were read. ``several``: the
    source can hold the hours of several databases one after the other (InfluxDB).
    None when no old hour comes back.
    """
    meter = chosen[0][0]["sum"]
    ahead = target["own"]
    # from the newest to the oldest, each in front of what is there already
    edge, name = ahead[0]["start"] if ahead else target["before"], target["statistic_id"]
    parts: list[list[salvage.Hour]] = []
    out: list[Shown] = []
    converted = False
    for old, line, raw in sorted(chosen, key=lambda c: c[1]["first"], reverse=True):
        result = unchosen(line)
        out.append(result)
        result["target"] = target["statistic_id"]
        rows = _clean(raw, old, target, several)
        outer = next((o for _, o, _ in chosen if o is not line and _inside(line, o)), None)
        if meter and rows:
            result["then"], result["now"] = _per_day(rows), target["per_day"]
            result["unit_now"] = target["unit"]
            result["far"] = _far(result["then"], result["now"])
        role = roles.get(old["statistic_id"])
        if role and target["role"] and role != target["role"]:
            result["role"], result["role_now"] = role, target["role"]
        part = [] if outer else [r for r in rows if r["start"] < edge]
        kept = [r for r in part if r["start"] >= target["since"]]
        result["aged"] = len(kept) < len(part)
        result["next"] = outer["statistic_id"] if outer else name
        result["next_start"] = edge
        if not kept:
            continue
        result["brought"], result["until"] = len(kept), kept[-1]["start"]
        result["both_days"] = (len(rows) - len(part)) * HOUR // DAY
        result["empty_days"] = int((edge - kept[-1]["start"] - HOUR) // DAY)
        converted = converted or old["unit"] != target["unit"]
        parts.insert(0, kept)
        edge, name = kept[0]["start"], old["statistic_id"]
    if not parts:
        return None, out
    rows, shift = _one_total(parts, target) if meter else (sum([*parts, ahead], []), 0.0)
    return {"rows": rows, "shift": shift, "converted": converted}, out


def _clean(raw: list[salvage.Hour], old: Old, target: Target, several: bool) -> list[salvage.Hour]:
    """The hours of an old entity in the unit of now, without broken numbers."""
    convert = rescue_fit.converter(old["unit"], target["unit"])
    if convert is None:  # pragma: no cover - fits() lets none of these through
        raise salvage.SalvageError("expired")
    rows = rescue_fit.converted(raw, convert)
    if not old["sum"] or not rows:
        return rows
    if several:
        rows = rescue_fit.one_total(rows, target["falls"])
    return salvage.without_spikes(rows)


def _one_total(parts: list[list[salvage.Hour]], target: Target) -> tuple[list[salvage.Hour], float]:
    """Meters one after the other as one total, and what the sums of now rise by.

    Each device goes on from the total of the one before it.
    """
    own, falls = target["own"], target["falls"]
    first = target["first"]
    out: list[salvage.Hour] = []
    # what the hours of a part have added so far
    more = -rescue_fit.lost_before(parts[0])
    for at, part in enumerate(parts):
        out += [{**row, "sum": row["sum"] + more} for row in part]
        behind = parts[at + 1] if at + 1 < len(parts) else own
        begins = rescue_fit.first_of(behind) if behind else first
        if begins is None:
            return out, 0.0  # a meter without any total now: nothing to fit to
        carried = 0.0 if behind else target["carried"]
        base, shift = rescue_fit.join(part, begins, falls, carried, swapped=True)
        more += base + shift
    if own:
        out += [{**row, "sum": row["sum"] + more} for row in own]
        base, shift = target["fit"]
        more += base + shift
    return out, more


def bring_together(
    work: Path,
    target: Target,
    chosen: list[tuple[Old, Shown]],
    roles: Mapping[str, str],
    several: bool,
) -> tuple[Put | None, list[Shown]]:
    """``put_together`` with the hours out of the file (blocking)."""
    return put_together(
        target,
        [(old, line, salvage.hours(work, old["old_id"])) for old, line in chosen],
        roles,
        several,
    )


def live(hass: HomeAssistant, entity_id: str) -> bool:
    """Whether an integration provides the entity: not only remembered from before the start."""
    state = hass.states.get(entity_id)
    return state is not None and not state.attributes.get("restored")
