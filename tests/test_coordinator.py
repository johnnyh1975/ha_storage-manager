"""The coordinator itself: refresh, cached collectors, schedules, markers of running changes."""

from __future__ import annotations

import asyncio
import contextlib
from datetime import timedelta
import time
from unittest.mock import AsyncMock, patch

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import UpdateFailed
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    async_capture_events,
    async_fire_time_changed,
    async_mock_service,
)
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

import custom_components.storage_manager as integration
from custom_components.storage_manager import database as database_mod
from custom_components.storage_manager import disk as disk_mod
from custom_components.storage_manager import files as files_mod
from custom_components.storage_manager import health as health_mod
from custom_components.storage_manager.const import (
    DOMAIN,
    EVENT_NIGHTLY_RUN,
)

from .conftest import setup_entry

pytestmark = pytest.mark.usefixtures("prepared_hass")


async def test_update_failed_on_disk_error(hass: HomeAssistant) -> None:
    """A disk usage error marks the update as failed."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    with (
        patch.object(disk_mod, "local_disk_usage", side_effect=OSError("io")),
        pytest.raises(UpdateFailed),
    ):
        await coordinator._async_update_data()


async def test_cached_collector_error_keeps_running(hass: HomeAssistant) -> None:
    """A failing collector yields None instead of breaking the refresh."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.invalidate("files")
    with patch.object(files_mod, "scan", side_effect=RuntimeError("boom")):
        await coordinator.async_refresh()
    assert coordinator.last_update_success
    assert coordinator.data["files"] is None or "hogs" in coordinator.data["files"]


class _GatedAnalysis:
    """The real analysis, held at its start until released."""

    def __init__(self) -> None:
        self.real = database_mod.async_analyze
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.forced: list[bool] = []

    async def __call__(self, hass, control, previous, *, force_sizes=False):
        self.forced.append(force_sizes)
        self.entered.set()
        await self.release.wait()
        return await self.real(hass, control, previous, force_sizes=force_sizes)


async def test_analysis_request_joins_a_running_one(hass: HomeAssistant) -> None:
    """Asked while an analysis runs (one in the background), it waits for that one.

    It used to be refused as "already running": after a cleanup, the start or
    at the scheduled hour, a person or an automation asking for an analysis
    got an error, and tests failed now and then.
    """
    entry = await setup_entry(hass)
    # the start's own analysis (late with --background-delay) is over first
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data
    gate = _GatedAnalysis()
    real_run = coordinator.async_run_analysis
    calls: list[None] = []
    all_asked = asyncio.Event()

    async def counted(*args, **kwargs):
        calls.append(None)
        if len(calls) == 4:  # both scheduled ones and the two asked below
            all_asked.set()
        return await real_run(*args, **kwargs)

    with (
        patch.object(database_mod, "async_analyze", gate),
        patch.object(coordinator, "async_run_analysis", counted),
    ):
        coordinator.async_schedule_analysis()
        await gate.entered.wait()
        assert coordinator.analysis_running
        # scheduling again while one runs adds none
        coordinator.async_schedule_analysis()
        first = asyncio.ensure_future(coordinator.async_run_analysis())
        second = asyncio.ensure_future(coordinator.async_run_analysis())
        # released only once all have asked (a scheduled one starts late
        # with --background-delay): each joins the run that is on
        await all_asked.wait()
        gate.release.set()
        results = await asyncio.gather(first, second)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert gate.forced == [False], "one run for all three"
    assert results[0] is results[1] is coordinator.store.data.analysis
    assert not coordinator.analysis_running


async def test_sizes_again_wait_for_a_run_without(hass: HomeAssistant) -> None:
    """Measuring table sizes again while a run without that is on: a second run after it."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    gate = _GatedAnalysis()
    with patch.object(database_mod, "async_analyze", gate):
        plain = asyncio.ensure_future(coordinator.async_run_analysis())
        await gate.entered.wait()
        forced = asyncio.ensure_future(coordinator.async_run_analysis(force_sizes=True))
        await asyncio.sleep(0)
        gate.release.set()
        await plain
        result = await forced
    assert gate.forced == [False, True]
    assert result is coordinator.store.data.analysis


async def test_analysis_outlives_its_caller_and_stops_for_all(hass: HomeAssistant) -> None:
    """A caller that goes away does not stop the analysis; Stop ends it for everyone."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    before = coordinator.store.data.analysis
    gate = _GatedAnalysis()
    with patch.object(database_mod, "async_analyze", gate):
        caller = asyncio.ensure_future(coordinator.async_run_analysis())
        await gate.entered.wait()
        caller.cancel()
        gate.release.set()
        await hass.async_block_till_done(wait_background_tasks=True)
    assert caller.cancelled()
    assert coordinator.store.data.analysis is not before, "it ran to the end"

    gate = _GatedAnalysis()
    with patch.object(database_mod, "async_analyze", gate):
        first = asyncio.ensure_future(coordinator.async_run_analysis())
        await gate.entered.wait()
        second = asyncio.ensure_future(coordinator.async_run_analysis())
        await asyncio.sleep(0)
        assert coordinator.stop_analysis()
        gate.release.set()
        for task in (first, second):
            with pytest.raises(database_mod.AnalysisCancelled):
                await task
    assert not coordinator.analysis_running


async def test_stopped_or_failed_analysis_does_not_restart_with_every_update(
    hass: HomeAssistant,
) -> None:
    """After Stop the scheduled start waits a day, after a failure an hour.

    Before, every update (15 minutes) started the analysis again when there
    was none yet: one stopped because it was too heavy ran again at once.
    """
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.analysis = None
    gate = _GatedAnalysis()
    with patch.object(database_mod, "async_analyze", gate):
        running = asyncio.ensure_future(coordinator.async_run_analysis())
        await gate.entered.wait()
        assert coordinator.stop_analysis()
        gate.release.set()
        with pytest.raises(database_mod.AnalysisCancelled):
            await running
    with patch.object(coordinator, "async_schedule_analysis") as schedule:
        await coordinator._async_update_data()
        schedule.assert_not_called()
        assert coordinator._auto_analysis_after == pytest.approx(time.time() + 24 * 3600, abs=60)
        coordinator._auto_analysis_after = time.time() - 1  # the day has passed
        await coordinator._async_update_data()
        schedule.assert_called_once()

    coordinator._auto_analysis_after = 0.0
    with (
        patch.object(database_mod, "async_analyze", AsyncMock(side_effect=RuntimeError("locked"))),
        pytest.raises(RuntimeError),
    ):
        await coordinator.async_run_analysis()
    with patch.object(coordinator, "async_schedule_analysis") as schedule:
        await coordinator._async_update_data()
        schedule.assert_not_called()
        assert coordinator._auto_analysis_after == pytest.approx(time.time() + 3600, abs=60)


async def test_after_a_change_the_sizes_are_measured_again(hass: HomeAssistant) -> None:
    """An analysis that started before the change measured the old sizes.

    Before, the measurement after a cleanup was skipped while one ran.
    """
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    gate = _GatedAnalysis()
    idle = asyncio.Event()

    async def wait_idle(_hass: HomeAssistant) -> None:
        idle.set()

    with (
        patch.object(database_mod, "async_analyze", gate),
        patch.object(database_mod, "async_wait_idle", wait_idle),
    ):
        running = asyncio.ensure_future(coordinator.async_run_analysis())
        await gate.entered.wait()
        coordinator.schedule_reanalysis()
        await idle.wait()  # the purges are done while the old run still measures
        await asyncio.sleep(0)
        gate.release.set()
        await running
        await hass.async_block_till_done(wait_background_tasks=True)
    assert len(gate.forced) == 2


async def test_a_stopped_analysis_is_not_started_again_by_a_change_or_the_hour(
    hass: HomeAssistant,
) -> None:
    """Stop holds for the measurement after a change and the daily hour too.

    Before, a cleanup while the analysis ran waited for the stopped run and
    then started the same heavy analysis again; the hour ignored the pause.
    """
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    gate = _GatedAnalysis()
    with (
        patch.object(database_mod, "async_analyze", gate),
        patch.object(database_mod, "async_wait_idle", AsyncMock()),
    ):
        running = asyncio.ensure_future(coordinator.async_run_analysis())
        await gate.entered.wait()
        coordinator.schedule_reanalysis()
        await asyncio.sleep(0)
        assert coordinator.stop_analysis()
        gate.release.set()
        with pytest.raises(database_mod.AnalysisCancelled):
            await running
        await hass.async_block_till_done(wait_background_tasks=True)
    assert len(gate.forced) == 1
    # after a failure (not a Stop) the measurement after a change still runs
    coordinator._stopped_until = 0.0
    coordinator._auto_analysis_after = time.time() + 3600
    assert coordinator.analysis_paused()
    assert not coordinator.analysis_paused(after_change=True)
    # a manual analysis that runs through lifts a Stop
    coordinator._stopped_until = coordinator._auto_analysis_after = time.time() + 86400
    await coordinator.async_run_analysis()
    assert not coordinator.analysis_paused(after_change=True)
    coordinator._auto_analysis_after = time.time() + 86400
    coordinator._stopped_until = coordinator._auto_analysis_after
    with patch.object(coordinator, "async_schedule_analysis") as schedule:
        coordinator.schedule_daily_analysis()
        schedule.assert_not_called()
        coordinator._auto_analysis_after = 0.0
        coordinator.database_ready = False
        coordinator.schedule_daily_analysis()
        schedule.assert_not_called()
        coordinator.database_ready = True
        coordinator.schedule_daily_analysis()
        schedule.assert_called_once()


async def test_stopping_home_assistant_stops_the_analysis(hass: HomeAssistant) -> None:
    """The entry is not unloaded at the stop: the analysis must be told to stop."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    gate = _GatedAnalysis()
    with patch.object(database_mod, "async_analyze", gate):
        running = asyncio.ensure_future(coordinator.async_run_analysis())
        await gate.entered.wait()
        control = coordinator._analysis_control
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await asyncio.sleep(0)
        assert control is not None and control.stop.is_set()
        gate.release.set()
        with pytest.raises(database_mod.AnalysisCancelled):
            await running


async def test_potential_survives_errors(hass: HomeAssistant) -> None:
    """A failing advice run leaves the overview without the item, not broken."""
    from .conftest import setup_entry

    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.analysis = None
    assert await coordinator.advice.async_retention_potential() is None  # no analysis yet
    coordinator.store.data.analysis = {"generated_at": 1, "entities": {"sensor.a": {"rows": 1}}}
    with patch.object(coordinator.advice, "async_advice", side_effect=RuntimeError("boom")):
        assert await coordinator.advice.async_retention_potential() is None


async def test_running_marker_around_changes(hass: HomeAssistant) -> None:
    """Database changes note themselves before they start and clear afterwards."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    store = coordinator.store
    seen: list[str] = []
    original = store.async_mark_running

    async def _mark(action, details, **how):  # noqa: ANN001, ANN202 - spy
        seen.append(action)
        await original(action, details, **how)

    with patch.object(store, "async_mark_running", _mark):
        await coordinator.cleanup.async_clean(["orphans"])
        hass.states.async_set("sensor.tiered", "1")
        await async_wait_recording_done(hass)
        await coordinator.retention.async_apply_recorder_changes(
            retention={"sensor.tiered": "drop"}
        )
    assert "cleanup" in seen
    assert "purge_entities" in seen
    assert store.data.running is None

    # a failing change still clears the marker, and lands in the activity as failed
    with (
        patch.object(store, "async_mark_running", _mark),
        patch.object(database_mod, "async_purge_entities", AsyncMock(side_effect=RuntimeError)),
        pytest.raises(RuntimeError),
    ):
        await coordinator.retention.async_apply_recorder_changes(retention={"sensor.other": "1"})
    assert store.data.running is None
    assert store.data.history[-1]["action"] == "purge_entities"
    assert store.data.history[-1]["details"]["failed"] == "RuntimeError"


async def test_interrupted_run_is_logged(hass: HomeAssistant, hass_storage, caplog) -> None:
    """A marker left by a restart becomes an "interrupted" history entry."""
    hass_storage["storage_manager.data"] = {
        "version": 1,
        "key": "storage_manager.data",
        "data": {
            "running": {
                "action": "cleanup",
                "started": "2026-11-01T03:00:00+00:00",
                "details": {"targets": ["orphans"]},
            }
        },
    }
    entry = await setup_entry(hass)
    store = entry.runtime_data.store
    assert store.data.running is None
    last = store.data.history[-1]
    assert last["action"] == "interrupted"
    assert last["details"]["interrupted_action"] == "cleanup"
    assert last["details"]["targets"] == ["orphans"]
    assert "interrupted" in caplog.text
    assert store.log_interrupted() is None


async def test_nightly_event_and_action(hass: HomeAssistant) -> None:
    """The nightly run fires an event; the action runs it on demand."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    events = async_capture_events(hass, EVENT_NIGHTLY_RUN)
    with (
        patch.object(coordinator.retention, "async_run_retention", AsyncMock(return_value=3)),
        patch.object(coordinator.statistics_age, "async_run", AsyncMock(return_value=40)),
    ):
        summary = await coordinator.async_nightly("schedule")
        assert summary["entities"] == 3
        assert summary["statistics_rows"] == 40
        response = await hass.services.async_call(
            DOMAIN, "run_nightly", {}, blocking=True, return_response=True
        )
        await hass.async_block_till_done()
    assert response["trigger"] == "action"
    assert [e.data["trigger"] for e in events] == ["schedule", "action"]
    assert events[0].data["seconds"] >= 0
    assert events[0].data["errors"] == []

    # a failing step is reported; the other still runs and the event still fires
    with (
        patch.object(
            coordinator.retention, "async_run_retention", AsyncMock(side_effect=RuntimeError("x"))
        ),
        patch.object(coordinator.statistics_age, "async_run", AsyncMock(return_value=5)) as age,
    ):
        summary = await coordinator.async_nightly("schedule")
    age.assert_awaited_once()
    assert summary["statistics_rows"] == 5
    assert summary["errors"] == ["retention: x"]
    with (
        patch.object(coordinator.retention, "async_run_retention", AsyncMock(return_value=0)),
        patch.object(
            coordinator.statistics_age, "async_run", AsyncMock(side_effect=RuntimeError("y"))
        ),
    ):
        summary = await coordinator.async_nightly("schedule")
    assert summary["errors"] == ["statistics: y"]
    await hass.async_block_till_done()
    assert len(events) == 4


@pytest.mark.parametrize("enabled", [True, False])
async def test_daily_job_honours_option(hass: HomeAssistant, enabled: bool) -> None:
    """The scheduled run only happens when the option is on."""
    entry = await setup_entry(hass, {"nightly_run": enabled})
    coordinator = entry.runtime_data
    with (
        patch.object(coordinator, "async_nightly", AsyncMock()) as nightly,
        patch.object(coordinator.unused, "async_sweep_statistics_off", AsyncMock()),
        patch.object(coordinator.retention, "async_run_retention", AsyncMock(return_value=0)),
    ):
        now = dt_util.now()
        async_fire_time_changed(
            hass, now.replace(hour=4, minute=37, second=0, microsecond=0) + timedelta(days=1)
        )
        # timer jobs run as background tasks
        await hass.async_block_till_done(wait_background_tasks=True)
    assert nightly.await_count == (1 if enabled else 0)


async def test_services_behind_the_coordinator(hass: HomeAssistant) -> None:
    """Dead entities, statistics by age and recorder settings answer through the coordinator."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    assert (await coordinator.dead.async_list())["items"] == []
    assert coordinator.statistics_age.status() == coordinator.statistics_age.status()
    assert coordinator.recorder_settings.status() == coordinator.recorder_settings.status()
    assert (
        coordinator.recorder_settings.desired_block()
        == coordinator.recorder_settings.desired_block()
    )


async def test_unknown_is_not_zero(hass: HomeAssistant) -> None:
    """What is not known yet is marked as such, not counted as 0 without a word."""
    from homeassistant.helpers import entity_registry as er

    from custom_components.storage_manager import backups as backup_mod
    from custom_components.storage_manager import repack as repack_mod

    entry = await setup_entry(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data
    reg = er.async_get(hass)
    sensor = next(
        e.entity_id
        for e in er.async_entries_for_config_entry(reg, entry.entry_id)
        if e.unique_id.endswith("reclaimable")
    )

    # right after a start on a server database: no analysis, no file scan,
    # no backup integration
    coordinator.store.data.analysis = None
    coordinator._cache.pop("files", None)  # never collected, as after a start
    coordinator.invalidate("backups")
    with (
        patch.object(files_mod, "scan", side_effect=RuntimeError("not yet")),
        patch.object(backup_mod, "async_list", AsyncMock(return_value=None)),
        patch.object(repack_mod, "async_plan", AsyncMock(return_value=None)),
        patch.object(coordinator, "async_schedule_analysis"),
    ):
        await coordinator.async_refresh()
        await hass.async_block_till_done()
    data = coordinator.data
    assert data["reclaimable"]["unknown"] == [
        "backups",
        "files",
        "orphans",
        "unused_attributes",
        "repack",
    ]
    assert data["database"]["orphan_entities"] is None
    assert data["database"]["orphan_entity_bytes"] is None
    assert data["database"]["orphan_statistics"] is None
    assert data["database"]["orphan_statistic_bytes"] is None
    state = hass.states.get(sensor)
    assert state.attributes["complete"] is False
    assert state.attributes["orphans"] is None
    assert state.attributes["files"] is None

    # everything known: nothing marked, the sensor complete
    coordinator.store.data.analysis = {
        "generated_at": dt_util.utcnow().timestamp(),
        "entities": {},
        "statistics": {},
    }
    coordinator.invalidate("files")
    coordinator.invalidate("backups")
    with (
        patch.object(
            files_mod, "scan", return_value={"hogs": [], "large_files": [], "reclaimable_safe": 0}
        ),
        patch.object(
            backup_mod,
            "async_list",
            AsyncMock(
                return_value={
                    "backups": [],
                    "local_total": 0,
                    "agent_errors": [],
                    "small": {},
                    "damaged": [],
                }
            ),
        ),
        patch.object(coordinator, "async_schedule_analysis"),
    ):
        await coordinator.async_refresh()
        await hass.async_block_till_done()
    data = coordinator.data
    assert data["reclaimable"]["unknown"] == []
    assert data["database"]["orphan_entities"] == 0
    state = hass.states.get(sensor)
    assert state.attributes["complete"] is True
    assert state.attributes["orphans"] == 0


@pytest.mark.usefixtures("prepared_hass")
async def test_problem_sensor_and_open_recommendations(hass: HomeAssistant) -> None:
    """The problem sensor names what needs a look; the counter counts suggestions."""

    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    problem = "binary_sensor.storage_manager_problem"
    counter = "sensor.storage_manager_open_recommendations"
    roomy = {"total": 100, "used": 50, "free": 50}
    with patch.object(disk_mod, "local_disk_usage", return_value=roomy):
        await coordinator.async_refresh()
        await hass.async_block_till_done()
    assert hass.states.get(problem).state == "off"
    assert hass.states.get(problem).attributes["problems"] == []
    assert hass.states.get(counter).state == str(len(coordinator.data["open_recommendations"]))

    no_backup = {
        "recurrence": "never",
        "last_attempted": None,
        "last_completed": None,
        "include_database": True,
        "agent_ids": [],
        "protected": {},
        "local_ids": ["backup.local"],
        "agent_errors": [],
        "backups": [],
    }
    # a warning (no schedule) is not a problem; no backup with the database is
    fresh = dict(
        no_backup,
        backups=[
            {
                "date": dt_util.utcnow().isoformat(),
                "size": 10,
                "database_included": True,
                "agents": {"backup.local": False},
                "failed_agent_ids": [],
                "automatic": False,
            }
        ],
    )
    with (
        patch.object(health_mod, "async_backup_info", AsyncMock(return_value=fresh)),
        patch.object(disk_mod, "local_disk_usage", return_value=roomy),
    ):
        coordinator.invalidate("backup_info")
        await coordinator.async_refresh()
    assert coordinator.data["problems"] == []
    coordinator.store.data.integrity = {"result": "corrupt", "at": 1, "details": []}
    full = {"total": 100, "used": 95, "free": 5}
    with (
        patch.object(health_mod, "async_backup_info", AsyncMock(return_value=no_backup)),
        patch.object(disk_mod, "local_disk_usage", return_value=full),
    ):
        coordinator.invalidate("backup_info")
        await coordinator.async_refresh()
        await hass.async_block_till_done()
    state = hass.states.get(problem)
    assert state.state == "on"
    assert state.attributes["problems"] == ["low_space", "backups", "database_damaged"]

    # an automation reads the number of suggestions and which they are
    coordinator.data["open_recommendations"] = ["files", "orphans"]
    coordinator.async_update_listeners()
    state = hass.states.get(counter)
    assert state.state == "2"
    assert state.attributes["recommendations"] == ["files", "orphans"]


@pytest.mark.usefixtures("prepared_hass")
async def test_backup_changes_are_read_at_once(hass: HomeAssistant) -> None:
    """A backup entity changes: backups and their checks are read again, not after an hour."""
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415

    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    reg = er.async_get(hass)
    backup_sensor = reg.async_get_or_create("sensor", "backup", "last_ok").entity_id
    other = reg.async_get_or_create("sensor", "other", "x").entity_id
    with (
        patch.object(coordinator, "invalidate") as invalidate,
        patch.object(coordinator, "async_request_refresh", AsyncMock()) as refresh,
    ):
        hass.states.async_set(other, "1")
        await hass.async_block_till_done()
        invalidate.assert_not_called()
        hass.states.async_set(backup_sensor, "2026-12-07T21:00:00+00:00")
        await hass.async_block_till_done()
    invalidate.assert_called_once_with("backups", "backup_info", "health")
    refresh.assert_awaited_once()

    # unloaded: nothing listens any more
    await hass.config_entries.async_unload(entry.entry_id)
    with patch.object(coordinator, "invalidate") as invalidate:
        hass.states.async_set(backup_sensor, "2026-12-08T21:00:00+00:00")
        await hass.async_block_till_done()
    invalidate.assert_not_called()


@pytest.mark.usefixtures("prepared_hass")
async def test_backup_manager_events_are_followed(hass: HomeAssistant) -> None:
    """The backup manager's own events count too, also with its entities disabled."""
    from types import SimpleNamespace  # noqa: PLC0415

    from custom_components.storage_manager import backups as backups_mod  # noqa: PLC0415

    listeners: list = []

    def subscribe(callback):
        listeners.append(callback)
        return lambda: listeners.remove(callback)

    manager = SimpleNamespace(async_subscribe_events=subscribe)
    with patch.object(backups_mod, "backup_manager", return_value=manager):
        entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    assert len(listeners) == 1
    with (
        patch.object(coordinator, "invalidate") as invalidate,
        patch.object(coordinator, "async_request_refresh", AsyncMock()) as refresh,
    ):
        listeners[0](SimpleNamespace(manager_state="create_backup"))
        await hass.async_block_till_done()
    invalidate.assert_called_once_with("backups", "backup_info", "health")
    refresh.assert_awaited_once()

    # an upload reports its progress about once a second: one refresh per step
    upload = {"manager_state": "create_backup", "stage": "upload_to_agents", "state": "in_progress"}
    with (
        patch.object(coordinator, "invalidate") as invalidate,
        patch.object(coordinator, "async_request_refresh", AsyncMock()) as refresh,
    ):
        for uploaded in range(0, 100, 10):
            listeners[0](SimpleNamespace(**upload, agent_id="hassio.nas", uploaded_bytes=uploaded))
        listeners[0](SimpleNamespace(manager_state="idle"))
        await hass.async_block_till_done()
    assert invalidate.call_count == 2
    assert refresh.await_count == 2
    await hass.config_entries.async_unload(entry.entry_id)
    assert listeners == []


async def test_a_change_waiting_at_the_unload_stops_instead_of_hanging(
    hass: HomeAssistant,
) -> None:
    """The unload closes the lock: a queued change stops; a failed unload opens it again.

    Before, the unload kept the lock for good: the nightly run or a queued
    cleanup waited for ever, and after a failed unload nothing ran again.
    """
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    with patch.object(hass.config_entries, "async_unload_platforms", AsyncMock(return_value=False)):
        assert await integration.async_unload_entry(hass, entry) is False
    async with coordinator.lock:  # the failed unload opened it again
        assert not coordinator.lock.closed
    failing = AsyncMock(side_effect=RuntimeError("platform"))
    with (
        patch.object(hass.config_entries, "async_unload_platforms", failing),
        pytest.raises(RuntimeError),
    ):
        await integration.async_unload_entry(hass, entry)
    assert not coordinator.lock.closed  # also when the unload raised
    coordinator.lock.closed = True
    await coordinator.async_finish_changes()  # closed already: returns at once
    coordinator.lock.closed = False

    with (
        patch.object(coordinator.statistics_age, "status", return_value={"active": True}),
        patch.object(coordinator, "async_schema", AsyncMock(return_value={"ok": True})),
    ):
        await coordinator.lock.acquire()  # a change runs
        unloading = asyncio.ensure_future(coordinator.async_finish_changes())
        await asyncio.sleep(0)
        waiting = asyncio.ensure_future(coordinator.statistics_age.async_run())
        for _ in range(5):
            await asyncio.sleep(0)
        coordinator.lock.release()
        await unloading
        with pytest.raises(HomeAssistantError) as err:
            await waiting
    assert err.value.translation_key == "not_loaded"
    coordinator.reopen_changes()
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_change_queued_before_the_unload_stops_too(hass: HomeAssistant) -> None:
    """An asyncio lock serves its waiters in order: a change queued before the
    unload would run in full first (a purge can wait 30 minutes). It stops."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    ran = []

    async def change() -> None:
        async with coordinator.lock:
            ran.append(True)

    await coordinator.lock.acquire()  # a change runs
    queued = asyncio.ensure_future(change())  # queued before the unload
    for _ in range(3):
        await asyncio.sleep(0)
    unloading = asyncio.ensure_future(coordinator.async_finish_changes())
    for _ in range(3):
        await asyncio.sleep(0)
    coordinator.lock.release()
    await unloading
    with pytest.raises(HomeAssistantError):
        await queued
    assert ran == []
    assert coordinator.lock.closed and not coordinator.lock.closing
    coordinator.reopen_changes()
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_nightly_run_cut_by_a_reload_reports_no_failures(hass: HomeAssistant) -> None:
    """The steps after the unload closed the lock stop with "not loaded": that is
    no failure, so the event says interrupted instead of listing errors."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    fired = []
    hass.bus.async_listen("storage_manager_nightly_run", lambda e: fired.append(e.data))
    await coordinator.async_finish_changes()  # the unload of a reload
    summary = await coordinator.async_nightly("schedule")
    await hass.async_block_till_done()
    assert summary["errors"] == []
    assert summary["interrupted"] is True
    assert fired[0]["interrupted"] is True
    coordinator.reopen_changes()
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_failing_background_analysis_is_logged_once(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """A real fault in the analysis shows in the log once (before: debug only)."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.database_ready = True
    with patch.object(
        coordinator, "async_run_analysis", AsyncMock(side_effect=ValueError("bad query"))
    ):
        await coordinator._async_analysis_quietly()
        await coordinator._async_analysis_quietly()
    assert caplog.text.count("Background analysis failed: bad query") == 1


async def test_a_nightly_run_queued_before_the_unload_reports_no_failures(
    hass: HomeAssistant,
) -> None:
    """Queued before the unload, its steps meet a closing lock: no false errors."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await coordinator.lock.acquire()  # a change runs
    nightly = asyncio.ensure_future(coordinator.async_nightly("schedule"))
    for _ in range(3):
        await asyncio.sleep(0)
    unloading = asyncio.ensure_future(coordinator.async_finish_changes())
    for _ in range(3):
        await asyncio.sleep(0)
    coordinator.lock.release()
    await unloading
    summary = await nightly
    assert summary["errors"] == []
    assert summary["interrupted"] is True
    coordinator.reopen_changes()
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_nightly_run_that_finished_is_not_called_interrupted(hass: HomeAssistant) -> None:
    """An unload waiting meanwhile does not make a run that did all its steps "interrupted"."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.lock.closing = True
    with (
        patch.object(coordinator.retention, "async_run_retention", AsyncMock(return_value=1)),
        patch.object(coordinator.statistics_age, "async_run", AsyncMock(return_value=0)),
        patch.object(coordinator.event_retention, "async_run", AsyncMock(return_value=0)),
        patch.object(coordinator.thinning, "async_run", AsyncMock(return_value=3)),
    ):
        summary = await coordinator.async_nightly("schedule")
    coordinator.lock.closing = False
    assert "interrupted" not in summary
    assert summary["backups_bytes"] == 3


@pytest.mark.parametrize("step", ["retention", "statistics", "events", "backups"])
async def test_each_nightly_step_stopped_by_the_unload_marks_the_run(
    hass: HomeAssistant, step: str
) -> None:
    """Any step that meets the closed lock makes the run "interrupted", not failed;
    a real error in the same step while an unload waits stays an error."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    stopped = HomeAssistantError(translation_domain=DOMAIN, translation_key="not_loaded")
    steps = {
        "retention": (coordinator.retention, "async_run_retention"),
        "statistics": (coordinator.statistics_age, "async_run"),
        "events": (coordinator.event_retention, "async_run"),
        "backups": (coordinator.thinning, "async_run"),
    }

    def mocks(error: BaseException):
        found = {
            name: patch.object(target, attr, AsyncMock(return_value=0))
            for name, (target, attr) in steps.items()
        }
        target, attr = steps[step]
        found[step] = patch.object(target, attr, AsyncMock(side_effect=error))
        return found.values()

    with contextlib.ExitStack() as stack:
        for mock in mocks(stopped):
            stack.enter_context(mock)
        summary = await coordinator.async_nightly("schedule")
    assert summary["errors"] == []
    assert summary["interrupted"] is True

    coordinator.lock.closing = True
    try:
        with contextlib.ExitStack() as stack:
            for mock in mocks(RuntimeError("broken")):
                stack.enter_context(mock)
            summary = await coordinator.async_nightly("schedule")
    finally:
        coordinator.lock.closing = False
    assert len(summary["errors"]) == 1
    assert "interrupted" not in summary


async def test_a_cleanup_asked_while_the_unload_waits_stops_as_not_loaded(
    hass: HomeAssistant,
) -> None:
    """The nightly thinning goes through the cleanup: while an unload waits it
    stops as "not loaded" (the run says interrupted), not "another cleanup"."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await coordinator.lock.acquire()  # the change the unload waits for
    coordinator.lock.closing = True
    try:
        with pytest.raises(HomeAssistantError) as err:
            await coordinator.cleanup.async_clean(["files"])
    finally:
        coordinator.lock.closing = False
        coordinator.lock.release()
    assert err.value.translation_key == "not_loaded"


async def test_changes_asked_for_while_the_entry_unloads_say_so(hass: HomeAssistant) -> None:
    """Not "another cleanup is running": the entry is going, the panel says it is not loaded."""
    coordinator = (await setup_entry(hass)).runtime_data
    calls = [
        lambda: coordinator.safety.async_check_integrity(),
        lambda: coordinator.purge.async_now(
            {1: ["sensor.a"]}, apply=lambda: None, action="test", details={}
        ),
        lambda: coordinator.cleanup.async_clean(["orphans"]),
    ]
    coordinator.lock.closing = True
    try:
        for call in calls:
            with pytest.raises(HomeAssistantError) as err:
                await call()
            assert err.value.translation_key == "not_loaded"
    finally:
        coordinator.lock.closing = False
    # a change running is still "busy"
    async with coordinator.lock:
        for call in calls:
            with pytest.raises(HomeAssistantError, match="Another cleanup is running"):
                await call()


async def test_a_backup_list_not_readable_leaves_the_backup_alert_as_it_was(
    hass: HomeAssistant,
) -> None:
    """problems_unknown names the backups when their info cannot be read; the alert stays."""
    phone = async_mock_service(hass, "notify", "mobile_app_phone")
    entry = await setup_entry(hass, {"notify_services": ["mobile_app_phone"]})
    coordinator = entry.runtime_data
    with (
        patch.object(health_mod, "async_backup_info", AsyncMock(return_value={"x": 1})),
        patch.object(health_mod, "backup_checks", return_value=[]),
        patch.object(health_mod, "summary", return_value=health_mod.ERROR),
    ):
        coordinator.invalidate("backup_info")
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
    assert "backups" in coordinator.data["problems"]
    assert coordinator.data["problems_unknown"] == []
    assert len(phone) == 1
    with patch.object(health_mod, "async_backup_info", AsyncMock(return_value=None)):
        coordinator.invalidate("backup_info")
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.data["problems_unknown"] == ["backups"]
    assert coordinator.store.data.notified == {"backups": None}


async def test_the_file_scan_waits_until_home_assistant_has_started(hass: HomeAssistant) -> None:
    """No walk through the config folder while Home Assistant starts; right after it, yes."""
    coordinator = (await setup_entry(hass)).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator._running_since = None  # noqa: SLF001 - as during a start
    coordinator._cache.pop("files", None)  # noqa: SLF001
    found = {"scanned_at": 1.0, "hogs": [], "large_files": [], "config_dir_bytes": 0}
    with patch.object(files_mod, "scan", return_value={**found, "reclaimable_safe": 0}) as scan:
        await coordinator.async_refresh()
        assert scan.call_count == 0
        assert "files" in coordinator.data["reclaimable"]["unknown"]
        coordinator.mark_started()
        await coordinator.async_refresh()
        assert scan.call_count == 1
        assert "files" not in coordinator.data["reclaimable"]["unknown"]


async def test_a_part_that_cannot_be_read_is_logged_once(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """Tried again with later updates: one line when it fails, one when it works again."""
    coordinator = (await setup_entry(hass)).runtime_data
    caplog.clear()
    caplog.set_level("INFO", "custom_components.storage_manager")
    broken = AsyncMock(side_effect=OSError("gone"))
    for _ in range(3):
        assert await coordinator.cached("thing", -1, broken) is None
    assert caplog.text.count("Collecting thing failed") == 1
    assert await coordinator.cached("thing", -1, AsyncMock(return_value=5)) == 5
    assert await coordinator.cached("thing", -1, AsyncMock(return_value=6)) == 6
    assert caplog.text.count("Collecting thing works again") == 1
    await coordinator.cached("thing", -1, broken)
    assert caplog.text.count("Collecting thing failed") == 2


async def test_no_analysis_while_home_assistant_stops(hass: HomeAssistant) -> None:
    """The recorder closes its database next."""
    coordinator = (await setup_entry(hass)).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    analyze = AsyncMock()
    hass.set_state(CoreState.stopping)
    try:
        with (
            patch.object(database_mod, "async_analyze", analyze),
            pytest.raises(database_mod.AnalysisCancelled),
        ):
            await coordinator.async_run_analysis()
    finally:
        hass.set_state(CoreState.running)
    analyze.assert_not_awaited()
