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

from collections.abc import Callable, Mapping
import math
from typing import Any, TypedDict

from homeassistant.components.recorder.statistics import STATISTIC_UNIT_TO_UNIT_CONVERTER

from . import salvage

HOUR = 3600
# sums are floating point numbers: what is this close is the same
SLACK = 1e-6
VALUES = ("mean", "min", "max", "state", "sum")

type Convert = Callable[[float], float]


class Edge(TypedDict):
    """An hour of now next to a gap."""

    start: float
    state: float | None
    sum: float
    last_reset_ts: float | None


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
    if step * back >= 0 and abs(back) <= abs(step) + SLACK:
        return base, 0.0
    return base, back
