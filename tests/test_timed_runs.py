"""Runs that start by the clock: one that fails is logged and keeps nothing else from running."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

from homeassistant.util import dt as dt_util
import pytest

from custom_components.storage_manager.const import CONF_NIGHTLY_RUN
from custom_components.storage_manager.timed_runs import TimedRuns


def _coordinator(**options: Any) -> MagicMock:
    c = MagicMock()
    c.options = {CONF_NIGHTLY_RUN: False, **options}
    c.lock.closed = False
    c.database_ready = True
    for name in (
        "async_start_database",
        "async_nightly",
    ):
        setattr(c, name, AsyncMock(__name__=name))
    for service, name in (
        (c.unused, "async_sweep_statistics_off"),
        (c.undo_files, "async_prune"),
        (c.standard_run, "async_run"),
        (c.influx, "async_tick"),
        (c.influx.archive, "async_run"),
    ):
        setattr(service, name, AsyncMock(__name__=name))
    return c


async def test_a_failed_archive_run_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    """Without the nightly run the archive goes on by itself; a failure waits for tomorrow."""
    c = _coordinator()
    c.influx.archive.async_run.side_effect = ZeroDivisionError
    await TimedRuns(c)._daily(dt_util.now())
    assert "Archive run failed" in caplog.text
    c.async_nightly.assert_not_awaited()


async def test_the_start_goes_on_to_influxdb(caplog: pytest.LogCaptureFixture) -> None:
    """Statistics that could not be cleared and a failing InfluxDB stop neither step."""
    c = _coordinator()
    c.unused.async_sweep_statistics_off.side_effect = ZeroDivisionError
    c.influx.async_tick.side_effect = ZeroDivisionError
    await TimedRuns(c).async_database_start()
    assert "Clearing switched-off statistics failed" in caplog.text
    c.influx.async_tick.assert_awaited_once()
    assert "The hourly run for InfluxDB failed" in caplog.text


async def test_the_start_without_a_database_clears_nothing() -> None:
    """No connection: the daily step clears the statistics once there is one."""
    c = _coordinator()
    c.database_ready = False
    await TimedRuns(c).async_database_start()
    c.unused.async_sweep_statistics_off.assert_not_awaited()
    c.influx.async_tick.assert_not_awaited()
