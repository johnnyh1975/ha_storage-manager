"""Tests for the week grid of new states per hour."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.storage_manager import write_heatmap
from custom_components.storage_manager.const import DOMAIN

from .conftest import setup_entry
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("prepared_hass")

BERLIN = ZoneInfo("Europe/Berlin")
KATHMANDU = ZoneInfo("Asia/Kathmandu")


def _start(tz, now: float) -> float:
    start = write_heatmap._first_day(now, tz).timestamp()
    return start - start % 900


def test_grid_folds_quarters_onto_local_hours() -> None:
    """Quarters land on the local day and hour; hours to come have no count."""
    now = datetime(2026, 12, 16, 10, 20, tzinfo=BERLIN).timestamp()
    start = _start(BERLIN, now)
    # first day 10.12., 00:00 local; quarter 4 is 01:00-01:15 on that day
    buckets = {4: 3, 5: 2, 6 * 96 + 40: 7, -1: 9, 99999: 4, 7: 0}
    result = write_heatmap.grid(buckets, start, now, 0.0, BERLIN)
    days = result["days"]
    assert [d["date"] for d in days][0] == "2026-12-10"
    assert days[0]["hours"][1] == 5
    assert days[6]["hours"][10] == 7  # quarter 40 of the last day: 10:00
    assert days[6]["hours"][11] is None  # still to come
    assert result["peak"] == {
        "date": "2026-12-16",
        "hour": 10,
        "rows": 7,
        "start": days[6]["starts"][10],
    }
    assert result["total"] == 12 and result["max"] == 7


def test_grid_without_rows_and_with_short_retention() -> None:
    """Hours older than the recorder keeps have no count; no rows, no peak."""
    now = datetime(2026, 12, 16, 10, 20, tzinfo=BERLIN).timestamp()
    start = _start(BERLIN, now)
    kept_from = now - 2 * 86400
    result = write_heatmap.grid({}, start, now, kept_from, BERLIN)
    assert result["peak"] is None and result["max"] == 0
    assert all(h is None for h in result["days"][0]["hours"])
    assert result["days"][5]["hours"][12] == 0
    # rows older than the retention that the nightly purge has not reached yet still count
    result = write_heatmap.grid({4: 2}, start, now, kept_from, BERLIN)
    assert result["days"][0]["hours"][1] == 2 and result["days"][0]["hours"][0] is None


def test_grid_daylight_saving_and_odd_zones() -> None:
    """The hour the clock skips has no start; a zone 45 minutes off still lands on hours."""
    now = datetime(2026, 3, 31, 12, 0, tzinfo=BERLIN).timestamp()
    result = write_heatmap.grid({}, _start(BERLIN, now), now, 0.0, BERLIN)
    spring = next(d for d in result["days"] if d["date"] == "2026-03-29")
    assert spring["starts"][2] is None and spring["hours"][2] is None
    # the hour the clock shows twice in autumn holds two hours of rows, and says so
    now = datetime(2026, 10, 27, 12, 0, tzinfo=BERLIN).timestamp()
    start = _start(BERLIN, now)
    autumn_day = (datetime(2026, 10, 25, tzinfo=BERLIN).timestamp() - start) // 900
    result = write_heatmap.grid(
        {int(autumn_day) + 8: 3, int(autumn_day) + 12: 4}, start, now, 0.0, BERLIN
    )
    autumn = next(d for d in result["days"] if d["date"] == "2026-10-25")
    assert autumn["spans"][2] == 7200 and autumn["spans"][3] == 3600
    assert autumn["hours"][2] == 7
    now = datetime(2026, 12, 16, 9, 50, tzinfo=KATHMANDU).timestamp()
    start = _start(KATHMANDU, now)
    result = write_heatmap.grid({6 * 96 + 37: 2}, start, now, 0.0, KATHMANDU)
    assert result["days"][6]["hours"][9] == 2


async def test_heatmap_counts_stored_states(hass: HomeAssistant, hass_ws_client) -> None:
    """The panel reads the grid; states written now count in the current hour."""
    await setup_entry(hass)
    for value in ("1", "2", "3"):
        hass.states.async_set("sensor.busy", value)
    await async_wait_recording_done(hass)
    client = await hass_ws_client(hass)
    msg = await _ws(client, {"type": f"{DOMAIN}/write_heatmap"})
    assert msg["success"], msg
    result = msg["result"]
    assert len(result["days"]) == write_heatmap.DAYS
    assert result["total"] >= 3
    assert result["keep_days"] == 10
    with patch.object(write_heatmap.database, "async_read", side_effect=RuntimeError("x")):
        bad = await _ws(client, {"type": f"{DOMAIN}/write_heatmap"})
    assert not bad["success"]
