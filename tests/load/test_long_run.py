"""Long run: several weeks of Home Assistant, hour by hour, in a few minutes.

Run with ``pytest tests/load/test_long_run.py --simulated-days=28 -s``. The clock
is moved from one appointment to the next, so the runs start by
Storage Manager's own timers: every hour, every night, the analysis and the small
backups' look. Home Assistant's own statistics and its purge at 04:12 run too.

Every entity writes one state an hour. After each night the test compares what
the database holds with what it wrote itself: no row more and no row less than
the retention promises. Once a week Storage Manager is reloaded, and a deleted
entity is cleaned up and brought back with Undo.

What grows from day to day shows here as well: the activity, the store, the undo
files, timers and listeners. The simulated weeks take in the change to daylight
saving time, when a night has an hour less.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta
import json
import logging
import os
from pathlib import Path
import time
from typing import Any
from unittest.mock import patch

from freezegun import freeze_time
from freezegun.api import TickingDateTimeFactory
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.recorder import get_instance
from homeassistant.util import dt as dt_util
from homeassistant.util.async_ import get_scheduled_timer_handles
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.storage_manager import database, recorder_config, undo
from custom_components.storage_manager.const import (
    CONF_ANALYSIS_HOUR,
    DEFAULT_OPTIONS,
    EVENT_NIGHTLY_RUN,
    HISTORY_MAX,
    PACKAGE_AT_START,
)
from custom_components.storage_manager.coordinator import StorageCoordinator
from custom_components.storage_manager.statistics_age import DAYS_PER_MONTH

from ..conftest import setup_entry
from ..helpers import Q_EVENTS, Q_STATES, Q_STATS, _query

pytestmark = pytest.mark.usefixtures("prepared_hass")

DAY = 86400
HOUR = 3600
# a week before the clock change in the time zone of the tests (14 March 2027)
START = datetime(2027, 3, 7, 20, 0, tzinfo=dt_util.UTC)
STANDARD = 10
LONGER = 20
# entity -> days of history it keeps
OWN = {"sensor.sim_day": 1, "sensor.sim_three": 3, "sensor.sim_week": 7}
LONG = "sensor.sim_long"
PLAIN = "sensor.sim_plain"
HOURLY = "sensor.sim_hourly"
METER = "sensor.sim_meter"
EVENT, EVENT_DAYS = "sim_noise", 3
OLD_MEAN, OLD_ENERGY = "sensor.sim_old_mean", "sensor.sim_old_energy"
OLD_DAYS = 200
KEEP_MONTHS = 6
STEP = 0.5
# the store with a full activity and all its samples
STORE_MAX = 256 * 1024


@pytest.fixture
def enable_statistics() -> bool:
    """Home Assistant works out its statistics, as it does every five minutes."""
    return True


@pytest.fixture
def enable_nightly_purge() -> bool:
    """Home Assistant's own purge runs at 04:12."""
    return True


@pytest.fixture(autouse=True)
def _short_looks() -> Iterator[None]:
    """Waiting for the recorder looks again at once: a small database is done quickly."""
    with (
        patch.object(database, "PURGE_POLL_INTERVAL", 0.02),
        patch.object(database, "probe_pause", return_value=0.02),
    ):
        yield


@pytest.fixture
def clock(simulated_days: int) -> Iterator[TickingDateTimeFactory]:
    """The same weeks at every run. It goes on by itself, or a short pause would never end."""
    with (
        # only threading's own look at the clock is real: what Home Assistant runs in a
        # thread gets the moved one (freezegun looks five callers up, to the thread's start)
        patch("freezegun.api.call_stack_inspection_limit", 1),
        freeze_time(START, tick=True) as moved,
    ):
        yield moved  # type: ignore[misc]


def _moments(day: datetime, analysis_hour: int) -> Iterator[datetime]:
    """When something starts by the clock, for the 24 hours from ``day`` (local noon)."""
    at = day
    while at < day + timedelta(days=1):
        local = dt_util.as_local(at)
        minutes = [(0, 10), (1, 0), (7, 0), (17, 0), (52, 0)]
        if local.hour == analysis_hour:
            minutes.append((5, 0))
        if local.hour == 4:
            minutes += [(12, 0), (37, 0), (40, 0)]
        for minute, second in sorted(minutes):
            yield at + timedelta(minutes=minute, seconds=second)
        at += timedelta(hours=1)


class _House:
    """What is recorded, and what the test remembers of it."""

    def __init__(self, hass: HomeAssistant, clock: TickingDateTimeFactory) -> None:
        self.hass = hass
        self.clock = clock
        self.written: dict[str, list[float]] = {}
        self.fired: list[float] = []
        self.nights: list[dict[str, Any]] = []
        self.ruled = ""
        self.device = ""
        self.meter = 100.0
        self.undo_seen: set[str] = set()
        hass.bus.async_listen(EVENT_NIGHTLY_RUN, self._night)

    @callback
    def _night(self, event: Event) -> None:
        self.nights.append(dict(event.data))

    def build(self) -> None:
        """A device whose rule reaches its entity."""
        source = MockConfigEntry(domain="sim_plug")
        source.add_to_hass(self.hass)
        device = dr.async_get(self.hass).async_get_or_create(
            config_entry_id=source.entry_id, identifiers={("sim_plug", "a")}, name="Plug"
        )
        entity = er.async_get(self.hass).async_get_or_create(
            "sensor", "sim_plug", "p", suggested_object_id="sim_ruled", device_id=device.id
        )
        self.ruled, self.device = entity.entity_id, device.id

    def write(self) -> None:
        """One state for each, one event."""
        now = time.time()
        self.meter += STEP
        for entity_id in (*OWN, LONG, PLAIN, HOURLY, self.ruled):
            self.hass.states.async_set(entity_id, str(round(self.meter * 10)), {"n": entity_id})
            state = self.hass.states.get(entity_id)
            assert state is not None
            self.written.setdefault(entity_id, []).append(state.last_updated_timestamp)
        self.hass.states.async_set(
            METER,
            str(self.meter),
            {
                "state_class": "total_increasing",
                "device_class": "energy",
                "unit_of_measurement": "kWh",
            },
        )
        self.hass.bus.async_fire(EVENT, {"at": now})
        self.fired.append(now)

    async def go(self, at: datetime) -> None:
        """Move the clock; what is due starts by itself."""
        self.clock.move_to(at)
        async_fire_time_changed(self.hass, at)
        await self.hass.async_block_till_done(wait_background_tasks=True)
        await async_wait_recording_done(self.hass)
        self.date_undo_files()

    def date_undo_files(self) -> None:
        """Files get the real date from the disk: give new ones the simulated one."""
        folder = undo.undo_dir(self.hass.config.config_dir)
        if folder.is_dir():
            for path in folder.iterdir():
                if path.name not in self.undo_seen:
                    self.undo_seen.add(path.name)
                    os.utime(path, (time.time(), time.time()))

    async def states(self, entity_id: str) -> list[float]:
        return [float(row[1]) for row in await _query(self.hass, Q_STATES, entity_id)]


def _old_statistics(hass: HomeAssistant) -> int:
    """Hourly values of the last weeks: a temperature, and the energy of a meter."""
    top = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
    hours = OLD_DAYS * 24
    for statistic_id, unit, unit_class in (
        (OLD_MEAN, "°C", "temperature"),
        (OLD_ENERGY, "kWh", "energy"),
    ):
        energy = unit == "kWh"
        async_import_statistics(
            hass,
            {
                "has_mean": not energy,
                "mean_type": StatisticMeanType.NONE if energy else StatisticMeanType.ARITHMETIC,
                "has_sum": energy,
                "name": None,
                "source": "recorder",
                "statistic_id": statistic_id,
                "unit_of_measurement": unit,
                "unit_class": unit_class,
            },
            [
                {
                    "start": top - timedelta(hours=h),
                    **({"sum": float(hours - h), "state": 1.0} if energy else {"mean": 20.0}),
                }
                for h in range(hours, 0, -1)
            ],
        )
    return hours


async def _set_rules(hass: HomeAssistant, house: _House) -> StorageCoordinator:
    """The rules of the test, and the restart the longer retention needs."""
    config = Path(hass.config.config_dir)
    (config / "packages").mkdir()
    (config / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
    )
    entry = await setup_entry(hass)
    coordinator: StorageCoordinator = entry.runtime_data
    get_instance(hass).auto_purge = True
    await coordinator.retention.async_apply_recorder_changes(
        retention={
            **{entity_id: str(days) for entity_id, days in OWN.items()},
            LONG: str(LONGER),
            HOURLY: "drop",
        }
    )
    await coordinator.async_group_rule(f"device:{house.device}", "3")
    await coordinator.event_retention.async_set(EVENT, EVENT_DAYS)
    coordinator.statistics_age.set_limits(KEEP_MONTHS, None)
    coordinator.statistics_age.set_forever(OLD_ENERGY, True)
    await coordinator.cleanup.async_clean(["statistics_age"])  # the confirmed first time
    # Home Assistant restarts and keeps the longest time itself
    block = recorder_config.read_package(recorder_config.detect_packages(hass.config.config_dir))
    hass.data[PACKAGE_AT_START] = block
    get_instance(hass).keep_days = LONGER
    return await _reload(hass, coordinator)


async def _reload(hass: HomeAssistant, coordinator: StorageCoordinator) -> StorageCoordinator:
    entry = coordinator.config_entry
    assert entry is not None
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry.runtime_data  # type: ignore[no-any-return]


def _times(expected: list[float]) -> Any:
    """The same times, to a hundredth of a second."""
    return pytest.approx(expected, rel=0, abs=0.01)


async def _check_history(house: _House, ran: float) -> None:
    """Exactly what each retention keeps, counted from the nightly run."""
    keeps = {**OWN, house.ruled: 3, PLAIN: STANDARD, LONG: LONGER}
    for entity_id, days in keeps.items():
        kept = [t for t in house.written[entity_id] if t >= ran - days * DAY]
        assert await house.states(entity_id) == _times(kept), entity_id
    assert await house.states(HOURLY) == []
    fired = [float(row[0]) for row in await _query(house.hass, Q_EVENTS, EVENT)]
    assert fired == _times([t for t in house.fired if t >= ran - EVENT_DAYS * DAY])


async def _check_statistics(house: _House, ran: float, old_hours: int) -> None:
    """The meter's sum rises hour by hour without a gap; only the old temperatures go."""
    rows = [(float(at), float(total)) for at, total, _ in await _query(house.hass, Q_STATS, METER)]
    steps = [(b[0] - a[0], b[1] - a[1]) for a, b in zip(rows, rows[1:], strict=False)]
    assert steps == [(HOUR, STEP)] * len(steps)
    assert ran - rows[-1][0] < 2 * HOUR
    assert len(await _query(house.hass, Q_STATS, OLD_ENERGY)) == old_hours
    means = [float(row[0]) for row in await _query(house.hass, Q_STATS, OLD_MEAN)]
    top = START.timestamp() // HOUR * HOUR
    limit = ran - KEEP_MONTHS * DAYS_PER_MONTH * DAY
    assert means == [t for h in range(old_hours, 0, -1) if (t := top - h * HOUR) >= limit]


async def _delete_and_undo(house: _House, coordinator: StorageCoordinator, week: int) -> None:
    """A deleted entity is cleaned up, and Undo brings every row back."""
    hass, gone = house.hass, f"sensor.sim_gone_{week}"
    for n in range(5):
        hass.states.async_set(gone, str(n))
    hass.states.async_remove(gone)
    await async_wait_recording_done(hass)
    before = await _query(hass, Q_STATES, gone)
    await coordinator.async_run_analysis(force_sizes=True)
    for again in (True, False):
        result = await coordinator.cleanup.async_clean(["orphans"], entity_ids=[gone])
        house.date_undo_files()
        await async_wait_recording_done(hass)
        assert await _query(hass, Q_STATES, gone) == []
        if again:
            await coordinator.undo.async_undo(result["undo"]["id"])
            await async_wait_recording_done(hass)
            assert await _query(hass, Q_STATES, gone) == before
            await coordinator.async_run_analysis(force_sizes=True)


def _load(hass: HomeAssistant, coordinator: StorageCoordinator) -> dict[str, int]:
    """What could pile up from day to day."""
    folder = undo.undo_dir(hass.config.config_dir)
    return {
        "history": len(coordinator.store.data.history),
        "store": len(json.dumps(coordinator.store.data.as_dict(), default=str)),
        "undo_files": len(list(folder.iterdir())) if folder.is_dir() else 0,
        "timers": sum(not t.cancelled() for t in get_scheduled_timer_handles(hass.loop)),
        "listeners": sum(hass.bus.async_listeners().values()),
    }


def _nothing_piled_up(hass: HomeAssistant, days: list[dict[str, int]]) -> None:
    """The last days have no more timers and listeners than the first, and old files are gone."""
    assert all(d["history"] <= HISTORY_MAX for d in days)
    first, last = days[:7], days[-7:]
    assert max(d["listeners"] for d in last) <= max(d["listeners"] for d in first)
    # one more: an analysis that waits for its time
    assert max(d["timers"] for d in last) <= max(d["timers"] for d in first) + 1
    assert max(d["store"] for d in days) < STORE_MAX
    folder = undo.undo_dir(hass.config.config_dir)
    limit = time.time() - (undo.KEEP_DAYS + 1) * DAY
    assert [p.name for p in folder.iterdir() if p.stat().st_mtime < limit] == []


async def test_weeks_of_nights(
    clock: TickingDateTimeFactory,
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
    simulated_days: int,
) -> None:
    """Each night keeps exactly what the rules say, and nothing piles up."""
    caplog.set_level(logging.WARNING)
    # a moved clock looks like a slow callback to asyncio, each time
    caplog.set_level(logging.ERROR, logger="asyncio")
    house = _House(hass, clock)
    house.build()
    old_hours = _old_statistics(hass)
    house.write()
    await async_wait_recording_done(hass)
    coordinator = await _set_rules(hass, house)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done(wait_background_tasks=True)
    analysis_hour = int(DEFAULT_OPTIONS[CONF_ANALYSIS_HOUR])
    days: list[dict[str, int]] = []
    ran = 0.0
    for day in range(simulated_days):
        for at in _moments(START + timedelta(days=day), analysis_hour):
            await house.go(at)
            if at.minute == 1:
                house.write()
                await async_wait_recording_done(hass)
            elif at.minute == 37:
                ran = at.timestamp()
            elif at.minute == 40:
                assert len(house.nights) == day + 1
                assert (house.nights[-1]["trigger"], house.nights[-1]["errors"]) == ("schedule", [])
                await _check_history(house, ran)
                await _check_statistics(house, ran, old_hours)
        days.append(_load(hass, coordinator))  # a day after the last cleanup or reload
        print(f"day {day + 1}: {days[-1]}")  # noqa: T201 - the nightly job's report
        if day % 7 == 2:
            await _delete_and_undo(house, coordinator, day // 7)
        if day % 7 == 5:
            coordinator = await _reload(hass, coordinator)
        assert coordinator.store.data.running is None
        assert not coordinator.lock.locked()
    found = [
        r.getMessage()
        for r in caplog.records
        if r.levelno >= logging.WARNING and "storage_manager" in r.name
    ]
    assert found == []
    _nothing_piled_up(hass, days)
