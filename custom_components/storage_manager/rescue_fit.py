"""Fit hours from another database in among the hours there are now (rescue.py).

Hours from a copy go in front of the first hour of now, or into a gap between
two hours of now, ``after`` and ``before``. In a gap the total starts from the
hour ``after``. Whether the sums behind the gap have to rise hangs on what Home
Assistant did there:

- It counted on over the gap: the use of the missing hours stands in the hour
  ``before`` as one step. The hours that come back take their part of that step,
  and no sum behind them changes.
- It began anew, or left the gap out: the sums behind it rise by what came back.

The meter's own reading tells which of the two it was. Without one, a step that
is large enough for the hours that come back is taken to hold them.

Everything here is plain arithmetic and knows no database.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from itertools import pairwise
import math
from typing import Any, NotRequired, TypedDict

from homeassistant.components.recorder.statistics import STATISTIC_UNIT_TO_UNIT_CONVERTER

from . import salvage

HOUR = 3600
# sums are floating point numbers: what is this close is the same
SLACK = 1e-6
# a total this many times the largest use of an hour is not the use of one hour
UNEXPLAINED = 20
# hours of now that show how much a meter uses
FIRST_HOURS = 48
VALUES = ("mean", "min", "max", "state", "sum")

type Convert = Callable[[float], float]


class Edge(TypedDict):
    """An hour of now next to a gap."""

    start: float
    state: float | None
    sum: float
    last_reset_ts: float | None


class First(TypedDict):
    """The first hour of a meter that has a sum."""

    start_ts: float
    state: float | None
    sum: float
    last_reset_ts: float | None
    # the largest use of an hour of those after it
    most: NotRequired[float]


def near(a: float, b: float) -> bool:
    """Whether two totals are the same but for the rounding."""
    return abs(a - b) <= SLACK * max(1.0, abs(a), abs(b))


def converter(old: str | None, new: str | None) -> Convert | None:
    """How a value in the unit ``old`` reads in ``new``; None: it cannot be told.

    Only where the mean of the converted values is the converted mean: km/kWh
    and kWh/100km are one the reverse of the other, and their means are not.
    """
    if old == new:
        return lambda value: value
    kind = STATISTIC_UNIT_TO_UNIT_CONVERTER.get(old)
    if kind is None or kind is not STATISTIC_UNIT_TO_UNIT_CONVERTER.get(new):
        return None
    convert: Convert = kind.converter_factory(old, new)
    try:
        zero, one, ten = convert(0.0), convert(1.0), convert(10.0)
    except (ArithmeticError, ValueError):
        return None
    straight = math.isclose(ten - zero, 10 * (one - zero), rel_tol=1e-9)
    return convert if straight and one > zero else None


def converted(rows: list[salvage.Hour], convert: Convert) -> list[salvage.Hour]:
    """The hours in the unit of now."""
    out: Any = [
        {**row, **{n: convert(v) for n in VALUES if (v := row[n]) is not None}}  # type: ignore[literal-required]
        for row in rows
    ]
    found: list[salvage.Hour] = out
    return found


def counted(
    a: Mapping[str, Any], b: Mapping[str, Any], possible: float, falls: bool
) -> float | None:
    """What the meter counted from ``a`` to ``b`` by its own reading.

    None when that says nothing: no reading, reset in between, or more than
    ``possible``, as another device would show. ``falls``: it may count backwards.
    """
    if a["state"] is None or b["state"] is None or a["last_reset_ts"] != b["last_reset_ts"]:
        return None
    use = float(b["state"]) - float(a["state"])
    # a meter with the same use every hour is equal but for the rounding
    slack = 1e-9 * max(abs(b["state"]), abs(a["state"]), 1.0)
    return use if (use >= 0 or falls) and abs(use) <= possible + slack else None


def fit_gap(
    rows: list[salvage.Hour],
    same: salvage.Hour | None,
    after: Edge,
    before: Edge,
    most: float,
    falls: bool,
) -> tuple[float, float]:
    """How hours in a gap fit to the sums around it: ``(base, shift)``.

    ``rows`` are the hours of the copy in the gap, ``same`` its hour at
    ``after``, ``most`` the largest use of an hour it knows. The sum of a row is
    its own minus ``base`` plus the sum of ``after``; ``shift`` is added to all
    sums from ``before`` on.
    """
    first, last = rows[0], rows[-1]

    def possible(a: float, b: float) -> float:
        return most * max((b - a) / HOUR, 1)

    if same is not None:
        base = same["sum"]
    else:
        # the copy does not know the hour in front: the reading says what was between
        use = counted(after, first, possible(after["start"], first["start"]), falls)
        base = first["sum"] - (use or 0.0)
    back = last["sum"] - base
    step = before["sum"] - after["sum"]
    whole = counted(after, before, possible(after["start"], before["start"]), falls)
    if whole is not None and near(whole, step) and (falls or back <= step + SLACK):
        return base, 0.0
    rest = counted(last, before, possible(last["start"], before["start"]), falls)
    if rest is not None:
        shift = back + rest - step
        # a step larger than the reading explains stays: it is an hour of now
        return base, shift if falls or shift > 0 else 0.0
    if step < 0 and not falls:
        # it began anew, and the hour behind the gap used more than any in the
        # copy: its total is its own use
        hours = (before["start"] - last["start"]) / HOUR
        own = before["sum"] if 0 <= before["sum"] <= most * max(hours, UNEXPLAINED) else 0.0
        return base, back + own - step
    if step * back >= 0 and abs(back) <= abs(step) + SLACK:
        return base, 0.0
    return base, back


def most_used(rows: Sequence[Mapping[str, Any]]) -> float:
    """The largest use of an hour.

    Where the meter has a reading, only what that confirms counts: a wrong jump
    in the sums is not a use (meter_jumps.py).
    """
    most, high = 0.0, -math.inf
    for a, b in pairwise(rows):
        use = abs(float(b["sum"]) - float(a["sum"]))
        if a["state"] is not None and b["state"] is not None:
            high = max(high, float(a["state"]))
            use = min(use, _read(a, b, use, high))
        most = max(most, use / max((b["start"] - a["start"]) / HOUR, 1))
    return most


def _read(a: Mapping[str, Any], b: Mapping[str, Any], use: float, high: float) -> float:
    """How much of ``use`` the reading confirms; ``high``: its highest one up to ``a``."""
    was, now = float(a["state"]), float(b["state"])
    if now < was and near(use, was - now):
        return use  # it counted backwards
    if now < was or a["last_reset_ts"] != b["last_reset_ts"]:
        return abs(now)  # set back in between: what it shows is what it counted since
    # one that showed less for a moment and is back where it was used only the rest
    return now - high if now >= high else now - was


def lost_before(rows: list[salvage.Hour]) -> float:
    """The total of hours before these that are lost: the first one cannot have used it."""
    most = most_used(rows)
    return rows[0]["sum"] if abs(rows[0]["sum"]) > most else 0.0


def first_of(rows: list[salvage.Hour]) -> First:
    """The first of these hours, as ``join`` wants it."""
    return {
        "start_ts": rows[0]["start"],
        "state": rows[0]["state"],
        "sum": rows[0]["sum"],
        "last_reset_ts": rows[0]["last_reset_ts"],
        "most": most_used(rows[:FIRST_HOURS]),
    }


def join(
    rows: list[salvage.Hour],
    first: First,
    falls: bool,
    carried: float = 0.0,
    *,
    swapped: bool = False,
) -> tuple[float, float]:
    """How the sums of the copy and of now fit together: ``(base, shift)``.

    ``base`` is taken off the hours of the copy (its first ones are lost: the
    sum would start with a jump from 0), ``shift`` is added to all sums of
    now. ``falls``: the meter may count backwards (state class ``total``).
    ``carried``: the total before the first hour of now, of hours deleted by age.
    ``swapped``: ``rows`` are of another device than ``first``. Their readings
    have nothing to do with each other, and what was used in between is unknown.
    """
    most = most_used(rows)
    base = lost_before(rows)
    last = rows[-1]
    hours = 1.0 if swapped else (first["start_ts"] - last["start"]) / HOUR
    # a copy in which the meter stood still says nothing about its use, now does
    possible = (most or first.get("most", 0.0)) * hours
    use = float(first["sum"]) - carried
    if not carried and abs(use) > max(most, first.get("most", 0.0)) * max(hours, UNEXPLAINED):
        # hours before it were deleted elsewhere: the whole total is not the
        # use of one hour, and would stand in the graphs as a jump. A first
        # hour that only used more than any in a short copy keeps its use. A
        # meter with no use in the copy nor now has nothing to compare with
        use = 0.0
    if not swapped and (between := counted(last, first, possible, falls)) is not None:
        use = between
    return base, last["sum"] - base + use - float(first["sum"])


def one_total(rows: list[salvage.Hour], falls: bool) -> list[salvage.Hour]:
    """Hours of a meter whose sum began anew in between, with one that runs on.

    The copy in InfluxDB goes on when Home Assistant starts an empty database,
    so the sums of several databases can stand behind one another there.
    """
    out: list[salvage.Hour] = []
    start, shift = 0, 0.0
    for at, (a, b) in enumerate(pairwise(rows), 1):
        out.append({**a, "sum": a["sum"] + shift})
        if _began_anew(a, b, falls):
            first = first_of(rows[at : at + FIRST_HOURS])
            base, more = join(rows[start:at], first, falls)
            start, shift = at, shift + base + more
    return [*out, {**rows[-1], "sum": rows[-1]["sum"] + shift}] if rows else []


def _began_anew(a: salvage.Hour, b: salvage.Hour, falls: bool) -> bool:
    """Whether the sum fell although the meter did not count backwards."""
    step = b["sum"] - a["sum"]
    if step >= 0 or near(a["sum"], b["sum"]):
        return False
    if a["state"] is None or b["state"] is None or a["last_reset_ts"] != b["last_reset_ts"]:
        return not falls
    return not near(a["sum"] + b["state"] - a["state"], b["sum"])
