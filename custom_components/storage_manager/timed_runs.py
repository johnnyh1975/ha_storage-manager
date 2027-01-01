"""What runs by the clock: every hour, every night, and once after the start.

A run that fails is logged and never keeps the next one from running.
"""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from datetime import datetime
import logging
from typing import Any

from homeassistant.util import dt as dt_util

from .const import CONF_ANALYSIS_HOUR, CONF_NIGHTLY_RUN
from .coordinator import StorageCoordinator
from .errors import stopped_by_unload

_LOGGER = logging.getLogger(__name__)

type Run = Callable[[datetime], Coroutine[Any, Any, None]]


class TimedRuns:
    """The timed runs of one loaded entry."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        self._c = coordinator

    def schedule(self) -> list[tuple[Run, dict[str, Any]]]:
        """Each run and when it starts, as async_track_time_change takes it."""
        return [
            # between Home Assistant's nightly purge, its own backup and the runs below
            (self._small_backup, {"minute": 52, "second": 0}),
            # Hourly for "keep nothing", daily after HA's own nightly purge (04:12)
            (self._hourly, {"minute": 17, "second": 0}),
            # Home Assistant works out the last hour's statistics just after the hour
            (self._influx, {"minute": 7, "second": 0}),
            (self._influx_watch, {"second": "/15"}),
            (self._daily, {"hour": 4, "minute": 37, "second": 0}),
            (
                self._analysis,
                {"hour": int(self._c.options[CONF_ANALYSIS_HOUR]), "minute": 5, "second": 0},
            ),
        ]

    async def _hourly(self, _now: datetime) -> None:
        if not self._c.database_ready:
            return  # nothing to purge in a database that is not there
        try:
            await self._c.retention.async_run_retention(include_drop=True, include_daily=False)
        except Exception as err:  # noqa: BLE001 - logged once an hour, the next hour tries again
            if not stopped_by_unload(err):  # a reload stopped it: no failure
                _LOGGER.warning("Hourly retention run failed", exc_info=True)

    async def _daily(self, _now: datetime) -> None:
        # one failing step must not keep the others (the nightly run) from running
        for name, step in (
            ("unused.async_sweep_statistics_off", self._c.unused.async_sweep_statistics_off),
            ("undo_files.async_prune", self._c.undo_files.async_prune),
            # Home Assistant's own job while its number is raised: also without the nightly run
            ("standard_run.async_run", self._c.standard_run.async_run),
        ):
            try:
                await step()
            except Exception as err:  # noqa: BLE001 - logged, the next step still runs
                if not stopped_by_unload(err):  # a reload stopped it: no failure
                    _LOGGER.warning("Daily step %s failed", name, exc_info=True)
        # every day: a new device under the id of a rule is known at the next start
        self._c.entity_refs.remember()
        # a reload meanwhile closed this instance: the new one runs tomorrow
        if self._c.options[CONF_NIGHTLY_RUN] and not self._c.lock.closed:
            await self._c.async_nightly("schedule")
        elif not self._c.lock.closed:
            # what the standard left of archived entities (it runs without the others)
            try:
                await self._c.influx.archive.async_run()
            except Exception as err:  # noqa: BLE001 - logged, tomorrow tries again
                if not stopped_by_unload(err):  # a reload stopped it: no failure
                    _LOGGER.warning("Archive run failed", exc_info=True)

    async def async_database_start(self) -> None:
        await self._c.async_start_database()
        if not self._c.database_ready:
            return  # no connection: the daily step sweeps once there is one
        # statistics switched off before the restart: clear what was compiled since
        try:
            await self._c.unused.async_sweep_statistics_off()
        except Exception as err:  # noqa: BLE001 - logged; the daily step tries again
            if not stopped_by_unload(err):  # a reload stopped it: no failure
                _LOGGER.warning("Clearing switched-off statistics failed", exc_info=True)

        await self._influx(dt_util.now())

    async def _influx(self, now: datetime) -> None:
        try:
            await self._c.influx.async_tick(now)
        except Exception:  # noqa: BLE001 - logged; the next hour tries again
            _LOGGER.warning("The hourly run for InfluxDB failed", exc_info=True)

    async def _influx_watch(self, _now: datetime) -> None:
        try:
            await self._c.influx.async_watch()
        except Exception:  # noqa: BLE001 - logged; tried again soon
            _LOGGER.warning("Looking after InfluxDB failed", exc_info=True)

    async def _analysis(self, _now: datetime) -> None:
        self._c.schedule_daily_analysis()

    async def _small_backup(self, now: datetime) -> None:
        try:
            made = await self._c.small_backups.async_tick(now)
        except Exception:  # noqa: BLE001 - logged once an hour, the next hour tries again
            _LOGGER.warning("Small backup failed", exc_info=True)
        else:
            if made:
                await self._c.async_request_refresh()
