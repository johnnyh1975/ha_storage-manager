"""Tests for the check of the long-term statistics."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_add_external_statistics
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from sqlalchemy import text

from custom_components.storage_manager import database, statistics_check

from .conftest import setup_entry

pytestmark = pytest.mark.usefixtures("prepared_hass")

HOUR = 3600
VALIDATE = "homeassistant.components.recorder.statistics.validate_statistics"


def test_hour_gaps() -> None:
    """Missing hours between compiled ones, newest span first; the tail is not counted."""
    since = 100 * HOUR
    starts = [h * HOUR for h in (99, 100, 101, 104, 105, 109)] + [101.0 * HOUR]
    gaps = statistics_check.hour_gaps([float(s) for s in starts], since)
    assert gaps["hours"] == 2 + 3
    assert gaps["spans"] == [
        {"start": 106 * HOUR, "end": 109 * HOUR, "hours": 3},
        {"start": 102 * HOUR, "end": 104 * HOUR, "hours": 2},
    ]
    assert statistics_check.hour_gaps([], since)["hours"] == 0
    many = [float(h * HOUR) for h in range(100, 120, 2)]
    assert len(statistics_check.hour_gaps(many, since)["spans"]) == statistics_check.SPANS_SHOWN


async def _seed(hass: HomeAssistant, hours: list[int]) -> None:
    start = dt_util.utcnow().replace(minute=0, second=0, microsecond=0) - timedelta(days=2)
    metadata = {
        "has_mean": False,
        "mean_type": StatisticMeanType.NONE,
        "has_sum": True,
        "name": "Import",
        "source": "demo",
        "statistic_id": "demo:import",
        "unit_of_measurement": "kWh",
        "unit_class": "energy",
    }
    rows = [
        {"start": start + timedelta(hours=h), "sum": float(h), "state": float(h)} for h in hours
    ]
    async_add_external_statistics(hass, metadata, rows)
    await async_wait_recording_done(hass)


async def test_report_lists_issues_and_missing_hours(hass: HomeAssistant) -> None:
    """Issues per statistic from Home Assistant, the hours it did not run, no duplicates."""
    await setup_entry(hass)
    await _seed(hass, [0, 1, 2, 6, 7])
    issue = SimpleNamespace(
        type="units_changed", data={"statistic_id": "sensor.a", "state_unit": "Wh", "x": object()}
    )
    with patch(
        VALIDATE,
        return_value={
            "sensor.a": [issue],
            "sensor.b": [SimpleNamespace(type="no_state", data=None)],
        },
    ):
        report = await statistics_check.async_report(hass)
    assert report is not None
    assert report["types"] == {"units_changed": 1, "no_state": 1}
    assert [i["statistic_id"] for i in report["items"]] == ["sensor.b", "sensor.a"]
    data = report["items"][1]["data"]
    assert data["state_unit"] == "Wh" and isinstance(data["x"], str)
    assert report["gaps"]["hours"] == 3
    assert report["gaps"]["spans"][0]["hours"] == 3
    # the recorder's unique index: no hour can be there twice
    assert report["duplicates"] == 0


async def test_more_issues_than_shown(hass: HomeAssistant) -> None:
    """The list is cut; the rest is counted."""
    await setup_entry(hass)
    many = {f"sensor.s{n:02d}": [SimpleNamespace(type="no_state", data=None)] for n in range(25)}
    with patch(VALIDATE, return_value=many):
        report = await statistics_check.async_report(hass)
    assert report is not None
    assert len(report["items"]) == statistics_check.ITEMS_SHOWN
    assert report["more"] == 25 - statistics_check.ITEMS_SHOWN
    assert report["types"] == {"no_state": 25}


@pytest.mark.sqlite_only
async def test_duplicates_are_counted_without_the_unique_index(hass: HomeAssistant) -> None:
    """A database without the index is counted: an hour a statistic has twice."""
    await setup_entry(hass)
    await _seed(hass, [0, 1])

    def job(session) -> None:
        session.execute(text("DROP INDEX ix_statistics_statistic_id_start_ts"))
        session.execute(
            text(
                "INSERT INTO statistics (created_ts, metadata_id, start_ts, sum, state) "
                "SELECT created_ts, metadata_id, start_ts, sum, state FROM statistics"
            )
        )

    await database.async_run_on_recorder(hass, lambda instance: database.run_write(instance, job))
    with patch(VALIDATE, return_value={}):
        report = await statistics_check.async_report(hass)
    assert report is not None and report["duplicates"] == 2


async def test_unreadable_parts(hass: HomeAssistant) -> None:
    """A failing check from Home Assistant is unknown; failing hours leave the issues."""
    await setup_entry(hass)
    with patch(VALIDATE, side_effect=RuntimeError("changed")):
        assert await statistics_check.async_report(hass) is None
    with (
        patch(VALIDATE, return_value={}),
        patch.object(database, "async_read", side_effect=RuntimeError("gone")),
    ):
        report = await statistics_check.async_report(hass)
    assert report is not None
    assert report["gaps"] is None and report["duplicates"] is None
