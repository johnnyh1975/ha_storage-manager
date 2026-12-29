"""The one estimate of what a retention keeps, wherever it is shown."""

from __future__ import annotations

import time
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
import pytest

from custom_components.storage_manager import advisor, database, estimate

from .conftest import setup_entry

DAY = 86400
DOOR = "binary_sensor.door"


def _door(rows_24h: int = 0) -> dict[str, Any]:
    """1000 rows of 100 bytes over 10 days: 7 days keep 700 of them, whatever today was like."""
    return {
        "rows": 1000,
        "rows_24h": rows_24h,
        "oldest": time.time() - 10 * DAY,
        "est_state_bytes": 100_000,
        # 5,000 more are long-term statistics: no purge touches them
        "est_bytes": 105_000,
    }


@pytest.mark.parametrize("rows_24h", [0, 100, 900])
def test_the_whole_history_counts_not_the_last_day(rows_24h: int) -> None:
    """A quiet or a busy day changes nothing."""
    door = _door(rows_24h)
    assert estimate.freed_bytes(door, 7) == pytest.approx(30_000, abs=10)
    assert estimate.freed_bytes(door, 0) == 100_000
    assert estimate.freed_bytes(door, 30) == 0


def test_without_what_is_needed() -> None:
    """No rows; no first row: today's rate; no bytes of the states: the total."""
    assert estimate.freed_bytes({}, 7) == 0
    assert estimate.kept_share(0, 5, 7) == 0
    old = {"rows": 100, "rows_24h": 10, "oldest": None, "est_bytes": 1000}
    assert estimate.freed_bytes(old, 7) == pytest.approx(300, abs=1)
    # an entity recorded for an hour: its rows are one day's, not 24 times as many
    assert estimate.rows_per_day(50, 50, time.time() - 3600) == 50


def test_changing_the_standard() -> None:
    """The preview of another standard: 3 of 10 days go, 10 more come."""

    def change(days: int) -> int:
        return advisor.retention_whatif({DOOR: _door()}, keep_days=10, days=days, tiers={})["bytes"]

    assert change(7) == pytest.approx(-30_000, abs=200)
    assert change(20) == pytest.approx(100_000, abs=200)


@pytest.mark.usefixtures("prepared_hass")
async def test_every_place_says_the_same(hass: HomeAssistant) -> None:
    """Recommendation, preview, activity and the figures after the purge."""
    coordinator = (await setup_entry(hass)).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator.store.data.analysis = {"generated_at": time.time(), "entities": {DOOR: _door()}}
    about = pytest.approx(30_000, abs=10)

    facts = coordinator.advice.facts(DOOR, _door())
    assert advisor.saving(facts, "7") == about
    assert coordinator.estimate_purge({7: [DOOR]}) == about
    with (
        patch.object(database, "async_purge_entities", AsyncMock(return_value=0)),
        patch.object(coordinator, "schedule_reanalysis"),
    ):
        result = await coordinator.async_apply_recorder_changes(
            retention={DOOR: "7"}, skip_backup=True
        )
    assert result["blocked"] is None
    assert coordinator.store.data.history[-1]["freed_bytes"] == about

    left = coordinator.store.data.analysis["entities"][DOOR]
    assert left["rows"] == pytest.approx(700, abs=1)
    assert left["est_state_bytes"] == pytest.approx(70_000, abs=10)
    assert left["est_bytes"] == pytest.approx(75_000, abs=10)
    # the history is 7 days long now: a second cut starts from there
    assert coordinator.estimate_purge({7: [DOOR]}) == pytest.approx(0, abs=10)
    assert coordinator.estimate_purge({1: [DOOR]}) == pytest.approx(60_000, abs=100)
