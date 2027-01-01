"""Fixtures for Storage Manager tests."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import contextlib
from datetime import datetime
import logging
import os
import time
from typing import Any
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_time_change
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.storage_manager.const import DOMAIN

pytest_plugins = ["pytest_homeassistant_custom_component"]


def pytest_addoption(parser: pytest.Parser) -> None:
    """--load-rows: size of the generated database for tests/load (0 skips them)."""
    parser.addoption("--load-rows", action="store", type=int, default=0)
    # --simulated-days: how long tests/load/test_long_run.py goes on (0 skips it)
    parser.addoption("--simulated-days", action="store", type=int, default=0)
    # a pause between analysis chunks as on a slow database: background
    # analyses then overlap with what a test does next (finds races)
    parser.addoption("--analysis-pause", action="store", type=float, default=0.0)
    # background analyses (after a cleanup, after the start) begin this much
    # later: they then land in the middle of what a test does next
    parser.addoption("--background-delay", action="store", type=float, default=0.0)


def pytest_configure(config: pytest.Config) -> None:
    """Register the markers, and make the suite ready for several processes."""
    # Home Assistant's test package logs every SQL statement: nobody reads it,
    # and it took a third of the time (set to INFO again to debug SQL)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    worker = os.environ.get("PYTEST_XDIST_WORKER")
    dburl = str(config.getoption("dburl", "sqlite://"))
    if worker and not dburl.startswith("sqlite"):
        # each process creates and drops a database of its own on the server
        address, mark, options = dburl.partition("?")
        config.option.dburl = f"{address}_{worker}{mark}{options}"
    config.addinivalue_line("markers", "sqlite_only: the behaviour exists only on SQLite")
    config.addinivalue_line(
        "markers", "orphan_quiet_day: keep the real quiet day before an entity counts as deleted"
    )
    config.addinivalue_line(
        "markers", "database_not_in_backup: a server database stays outside every backup"
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip SQLite-only tests when the suite runs against MariaDB or PostgreSQL."""
    if str(config.getoption("dburl", "sqlite://")).startswith("sqlite"):
        return
    skip = pytest.mark.skip(reason="SQLite-only behaviour")
    for item in items:
        if "sqlite_only" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _no_run_by_the_real_clock():
    """The hourly and nightly runs start only when a test moves the time.

    A test that runs when the real clock passes minute 17 would otherwise meet
    the hourly run in the middle ("Another cleanup is running").
    """

    def tracked(hass: HomeAssistant, action: Any, **when: Any) -> Any:
        async def asked_for(now: datetime) -> None:
            # started by the real clock: due this moment or just before it. A test's
            # own time lies ahead, if only by seconds (freezegun leaves this clock)
            if not 0 <= time.clock_gettime(time.CLOCK_REALTIME) - now.timestamp() < 30:
                await action(now)

        return async_track_time_change(hass, asked_for, **when)

    with patch("custom_components.storage_manager.async_track_time_change", tracked):
        yield


@pytest.fixture(autouse=True)
def _nothing_beside_home_assistant():
    """No InfluxDB is looked for by its usual names, which only a real network knows."""
    with patch("custom_components.storage_manager.influx.NEAR", ()):
        yield


@pytest.fixture(autouse=True)
def _a_roomy_disk():
    """The machine's own disk does not decide a test: plenty of free space.

    A build machine with little free space would otherwise raise "disk almost
    full" on its own (and send notifications the tests do not expect). Tests
    about the disk patch disk.local_disk_usage themselves, inside this one.
    """
    roomy = {"total": 500 * 1024**3, "used": 200 * 1024**3, "free": 300 * 1024**3}
    with patch("custom_components.storage_manager.disk.local_disk_usage", return_value=roomy):
        yield


@pytest.fixture(autouse=True)
def _orphans_without_a_quiet_day(request: pytest.FixtureRequest):
    """The tests record an entity and remove it within seconds.

    Outside these tests an entity that recorded within a day is not taken for
    deleted (tests marked orphan_quiet_day check that); the other tests look
    at what happens to orphans themselves.
    """
    if request.node.get_closest_marker("orphan_quiet_day"):
        yield
        return
    # below zero: also a row from the analysis' own seconds counts as old
    with patch("custom_components.storage_manager.findings.ORPHAN_QUIET_HOURS", -1):
        yield


@pytest.fixture(autouse=True)
def _server_database_in_backup(request: pytest.FixtureRequest):
    """On MariaDB or PostgreSQL the suite's server stands in for the MariaDB add-on.

    A real server elsewhere is in no backup, and the safety chain stops a
    deletion that would rely on one (test_safety checks that); the tests of
    the deletions themselves run as with a database a backup holds.
    """
    if str(request.config.getoption("dburl", "sqlite://")).startswith(
        "sqlite"
    ) or request.node.get_closest_marker("database_not_in_backup"):
        yield
        return
    with patch("custom_components.storage_manager.database.in_backup", return_value=True):
        yield


@pytest.fixture(autouse=True)
def _no_chunk_pause(request: pytest.FixtureRequest):
    """Chunked analysis without the pause between chunks (unless --analysis-pause)."""
    pause = request.config.getoption("analysis_pause")
    with patch("custom_components.storage_manager.database.CHUNK_PAUSE", pause):
        yield


@pytest.fixture(autouse=True)
def _late_background_analysis(request: pytest.FixtureRequest):
    """With --background-delay, background analyses start late (finds races)."""
    delay = request.config.getoption("background_delay")
    if not delay:
        yield
        return
    from custom_components.storage_manager.coordinator import (  # noqa: PLC0415
        StorageCoordinator,
    )

    real = StorageCoordinator._async_analysis_quietly

    async def late(self: StorageCoordinator) -> None:
        await asyncio.sleep(delay)
        await real(self)

    with patch.object(StorageCoordinator, "_async_analysis_quietly", late):
        yield


@pytest.fixture
def setup_hass(recorder_mock, enable_custom_integrations):
    """Recorder first (it must exist before hass), then custom integrations."""
    return recorder_mock


@pytest.fixture
async def prepared_hass(setup_hass, hass: HomeAssistant, tmp_path) -> AsyncIterator[HomeAssistant]:
    """A hass instance with recorder and a private config directory."""
    hass.config.config_dir = str(tmp_path)
    yield hass
    # Background work a test started (the analysis after a cleanup, the
    # database parts after the start) ends before the recorder goes: one that
    # still holds a session keeps PostgreSQL from dropping the test database.
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(30):
            await hass.async_block_till_done(wait_background_tasks=True)


async def setup_entry(
    hass: HomeAssistant, options: dict[str, Any] | None = None
) -> MockConfigEntry:
    """Add and set up a Storage Manager entry.

    The safety backup is off unless a test turns it on: the test instance
    has no backup integration.
    """
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Storage Manager",
        data={},
        # rotation switched on in 2.0 comes with the nightly thinning's yes
        # (the options flow writes both); a test of 1.x options leaves it out
        options={
            "backup_before_delete": False,
            **({"nightly_thinning": True} if (options or {}).get("backup_rotation") else {}),
            **(options or {}),
        },
        # set up with 2.0; an update from 1.x is tested on its own (test_thinning)
        minor_version=2,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    # the first analysis starts in the background; let it finish
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry
