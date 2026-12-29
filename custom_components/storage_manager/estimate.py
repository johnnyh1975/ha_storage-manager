"""What an entity's state history takes, and how much of it a shorter retention keeps.

The one place for this estimate: the recommendations, the previews, the
forecasts and the figures shown after a purge all use it. The purge itself
goes by the date of each row, not by these numbers.
"""

from __future__ import annotations

from collections.abc import Mapping
import time
from typing import Any

DAY = 86400


def state_bytes(info: Mapping[str, Any]) -> int:
    """Bytes of the states alone; an analysis without that figure has only the total."""
    return int(info.get("est_state_bytes", info.get("est_bytes", 0)) or 0)


def rows_per_day(rows: int, rows_24h: int, oldest: float | None) -> float:
    """Rows a day: the average over its history (a door writes on some days only), else today's."""
    if isinstance(oldest, int | float) and not isinstance(oldest, bool) and oldest > 0:
        return rows / max(1.0, (time.time() - oldest) / DAY)
    return float(rows_24h)


def rate(info: Mapping[str, Any]) -> float:
    """Rows a day of one entity of the analysis."""
    return rows_per_day(
        int(info.get("rows") or 0), int(info.get("rows_24h") or 0), info.get("oldest")
    )


def kept_share(rows: int, per_day: float, days: float) -> float:
    """The part (0 to 1) of an entity's rows that is left with this many days."""
    if rows <= 0:
        return 0.0
    return min(per_day * days / rows, 1.0)


def freed_bytes(info: Mapping[str, Any], days: float) -> int:
    """Bytes gone when one entity's history is cut to this many days."""
    rows = int(info.get("rows") or 0)
    if not rows:
        return 0
    return int(state_bytes(info) * (1 - kept_share(rows, rate(info), days)))
