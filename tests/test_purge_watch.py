"""Home Assistant's nightly purge that does not get through."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import time
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.recorder import get_instance, session_scope
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from sqlalchemy import text

from custom_components.storage_manager import database, health, purge_watch, repairs
from custom_components.storage_manager.const import DOMAIN, ISSUE_PURGE_STUCK
from custom_components.storage_manager.store import ManagerData

from .conftest import setup_entry
from .helpers import _seed, _ws

DAY = 86400
NOW = 1_800_000_000.0
NIGHT = datetime(2026, 12, 26, 4, 12, tzinfo=UTC)


def _follow(before, *, age: float, rows: int = 1000, keep: int = 10, now: float = NOW):
    return purge_watch.follow(before, oldest=now - age * DAY, rows=rows, keep_days=keep, now=now)


def test_only_a_backlog_that_lasts_is_stuck() -> None:
    """Rows a little late, or old for one night only (Undo, a shorter retention), are no fault."""
    assert purge_watch.follow(None, oldest=None, rows=0, keep_days=10, now=NOW) is None
    assert _follow(None, age=12.9) is None
    first = _follow(None, age=40)
    assert purge_watch.state(first) == purge_watch.WAITS
    assert purge_watch.state(_follow(first, age=41, now=NOW + DAY)) == purge_watch.WAITS
    # the night deleted them
    gone = _follow(first, age=10.5, now=NOW + DAY)
    assert gone is None
    assert purge_watch.state(gone) == purge_watch.KEEPS_UP
    # two nights later they are still there
    stuck = _follow(first, age=42, rows=1100, now=NOW + 2 * DAY)
    assert purge_watch.state(stuck) == purge_watch.STUCK


def test_kept_longer_is_no_backlog() -> None:
    """The recorder's own number counts: old rows of a longer retention are wanted."""
    assert _follow(None, age=300, keep=365) is None
    # another number of days starts over: the next nights have to show it
    old = {**_follow(None, age=40), "since": NOW - 30 * DAY}
    assert purge_watch.state(_follow(old, age=40)) == purge_watch.STUCK
    assert purge_watch.state(_follow(old, age=40, keep=5)) == purge_watch.WAITS


def test_a_large_purge_that_gets_there_is_not_stuck() -> None:
    """A backlog that shrinks is worked on; one that stops shrinking is stuck a week later."""
    backlog = _follow(None, age=300, rows=1_000_000)
    for day in range(1, 4):
        backlog = _follow(backlog, age=300, rows=1_000_000 - day * 100_000, now=NOW + day * DAY)
    assert purge_watch.state(backlog) == purge_watch.SHRINKS
    for day in range(4, 12):
        backlog = _follow(backlog, age=300, rows=700_000, now=NOW + day * DAY)
        # several analyses on one day count once
        backlog = _follow(backlog, age=300, rows=700_000, now=NOW + day * DAY + 60)
    assert len(backlog["samples"]) == purge_watch.SAMPLES
    assert purge_watch.state(backlog) == purge_watch.STUCK


def test_purge_times() -> None:
    """The last nights at 04:12 local time, the current one only once it had time to run."""
    nights = [NIGHT - timedelta(days=n) for n in range(4)]
    with patch.object(dt_util, "as_local", lambda value: value):
        assert purge_watch.purge_times(NIGHT + timedelta(hours=3)) == nights[:3]
        assert purge_watch.purge_times(NIGHT + timedelta(hours=1)) == nights[1:]


def test_offline() -> None:
    """Off at night, or stopped soon after the start: the purge cannot finish."""
    nights = [NIGHT - timedelta(days=n) for n in range(3)]
    hour = timedelta(hours=1)
    always = [(NIGHT - timedelta(days=9), None, False)]
    assert not purge_watch.offline(always, nights)
    # switched off from midnight to six
    days = [(n - 22 * hour, n - 4 * hour, False) for n in nights]
    assert purge_watch.offline([*days, (NIGHT + 2 * hour, None, False)], nights)
    # restarted at 05:00 every night
    restarts = [(n - 23 * hour, n + 0.8 * hour, False) for n in nights]
    assert purge_watch.offline(restarts, nights)
    # one whole night is enough for the purge
    assert not purge_watch.offline([*restarts[1:], (NIGHT - hour, None, False)], nights)
    # after a power cut nobody knows when the run ended
    assert not purge_watch.offline([(n - hour, n + hour / 2, True) for n in nights], nights)
    # nothing known proves nothing
    assert not purge_watch.offline([], nights)
    assert not purge_watch.offline(always, [])


def test_health_rows() -> None:
    """The check says how the purge does; the growth names it as the reason."""

    def rows(purge):
        checks = health.database_checks(
            dialect="sqlite",
            file_bytes=1,
            wal_bytes=0,
            samples=[],
            integrity=None,
            statistics_issues=None,
            now=NOW,
            purge=purge,
        )
        return {c["key"]: c for c in checks}

    assert rows(None)["purge"]["status"] == health.UNKNOWN
    assert "purge" not in rows({"state": purge_watch.OFF})
    expected = {
        purge_watch.KEEPS_UP: health.OK,
        purge_watch.WAITS: health.INFO,
        purge_watch.SHRINKS: health.INFO,
        purge_watch.STUCK: health.WARNING,
    }
    for state, status in expected.items():
        assert rows({"state": state})["purge"]["status"] == status
    samples = [[NOW - 7 * DAY, 0, 0], [NOW, 0, 900 * 1024**2]]
    for state, stuck in ((purge_watch.STUCK, True), (purge_watch.KEEPS_UP, False)):
        checks = health.database_checks(
            dialect="sqlite",
            file_bytes=1,
            wal_bytes=0,
            samples=samples,
            integrity=None,
            statistics_issues=None,
            now=NOW,
            purge={"state": state},
        )
        growth = next(c for c in checks if c["key"] == "growth")
        assert growth["status"] == health.WARNING
        assert growth["values"]["stuck"] is stuck


def test_stored_backlog() -> None:
    """The backlog outlasts a restart; a damaged one starts afresh."""
    backlog = _follow(None, age=40)
    stored = ManagerData.from_dict({"purge_backlog": backlog})
    assert stored.as_dict()["purge_backlog"] == backlog
    for damaged in (
        None,
        "x",
        {**backlog, "since": "x"},
        {**backlog, "samples": []},
        {**backlog, "samples": [1]},
        {**backlog, "samples": [[1, None]]},
    ):
        assert ManagerData.from_dict({"purge_backlog": damaged}).purge_backlog is None


def _move_back(hass: HomeAssistant, days: int) -> None:
    then = time.time() - days * DAY
    with session_scope(hass=hass) as session:
        session.execute(text("UPDATE states SET last_updated_ts = :t"), {"t": then})


@pytest.mark.usefixtures("prepared_hass")
async def test_stuck_purge_is_reported_and_clears(hass: HomeAssistant, hass_ws_client) -> None:
    """From the rows in the database to the check and the repair issue, and back."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    data = coordinator.store.data
    get_instance(hass).auto_purge = True
    await _seed(hass)
    await coordinator.async_run_analysis()
    assert coordinator.purge_watch.status() == {"state": purge_watch.KEEPS_UP}

    def issue():
        repairs.async_update_issues(hass, coordinator)
        return ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_PURGE_STUCK)

    await hass.async_add_executor_job(_move_back, hass, 40)
    await coordinator.async_run_analysis()
    assert coordinator.purge_watch.status()["state"] == purge_watch.WAITS
    assert issue() is None
    # the same three nights later
    data.purge_backlog["since"] -= 3 * DAY
    await coordinator.async_run_analysis()
    status = coordinator.purge_watch.status()
    assert status["state"] == purge_watch.STUCK
    assert (status["days"], status["keep_days"]) == (40, get_instance(hass).keep_days)
    # stuck, but what Home Assistant did in the nights before is unknown here
    found = issue()
    assert found.translation_placeholders == {"days": "40", "keep": str(status["keep_days"])}
    client = await hass_ws_client(hass)
    res = await _ws(client, {"type": f"{DOMAIN}/health", "force": True})
    row = next(c for c in res["result"]["database"]["checks"] if c["key"] == "purge")
    assert row["status"] == "warning"

    # each reason has its own text; a damaged database an issue of its own
    for cause, key in (
        (None, ISSUE_PURGE_STUCK),
        ("offline", "purge_stuck_offline"),
        ("space", "purge_stuck_space"),
    ):
        data.purge_backlog["cause"] = cause
        assert issue().translation_key == key
    data.purge_backlog["cause"] = "damaged"
    assert issue() is None

    # nobody asked Home Assistant to delete: no fault
    get_instance(hass).auto_purge = False
    assert coordinator.purge_watch.status() == {"state": purge_watch.OFF}
    await coordinator.async_run_analysis()
    assert data.purge_backlog is None
    get_instance(hass).auto_purge = True

    # the purge gets through
    await database.async_purge(hass)
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    assert coordinator.purge_watch.status() == {"state": purge_watch.KEEPS_UP}
    # an analysis from before this version did not look
    del data.analysis["obsolete"]["oldest"]
    assert coordinator.purge_watch.status() is None


@pytest.mark.usefixtures("prepared_hass")
async def test_causes(hass: HomeAssistant) -> None:
    """Damage first, then a full disk, then the nights; otherwise no reason is claimed."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    watch = coordinator.purge_watch
    off = [(datetime(2020, 1, 1, tzinfo=UTC), datetime(2020, 1, 2, tzinfo=UTC), False)]
    on = [(datetime(2020, 1, 1, tzinfo=UTC), None, False)]
    coordinator.data["disk"]["free"] = 10**12
    for runs, cause in ((off, "offline"), (on, None)):
        with patch.object(database, "async_recorder_runs", AsyncMock(return_value=runs)):
            assert await watch._async_cause() == cause
    with patch.object(database, "async_recorder_runs", AsyncMock(side_effect=ValueError)):
        assert await watch._async_cause() is None
    coordinator.data["disk"]["free"] = 1
    assert await watch._async_cause() == "space"
    coordinator.store.data.integrity = {"result": "corrupt"}
    assert await watch._async_cause() == "damaged"


@pytest.mark.usefixtures("prepared_hass")
async def test_recorder_runs(hass: HomeAssistant) -> None:
    """The recorder's runs come back in UTC, on every engine; long finished ones do not."""
    await setup_entry(hass)
    now = dt_util.utcnow()

    def add(start: datetime, end: datetime) -> None:
        from homeassistant.components.recorder.db_schema import RecorderRuns  # noqa: PLC0415

        with session_scope(hass=hass) as session:
            session.add(RecorderRuns(start=start, end=end, closed_incorrect=True, created=start))

    old = now - timedelta(days=30)
    recent = now - timedelta(days=2)
    await hass.async_add_executor_job(add, old, old + timedelta(hours=1))
    await hass.async_add_executor_job(add, recent, recent + timedelta(hours=1))
    runs = await database.async_recorder_runs(hass, now - timedelta(days=3))
    assert (recent, recent + timedelta(hours=1), True) in runs
    assert any(end is None for _, end, _ in runs), "the current run"
    assert old not in [start for start, _, _ in runs]
    # the end decides, also within the same day
    late = await database.async_recorder_runs(hass, recent + timedelta(minutes=61))
    assert recent not in [start for start, _, _ in late]
