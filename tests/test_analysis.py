"""The database analysis: chunks, progress, sizes, attributes, where it is kept."""

from __future__ import annotations

import json
import time
from typing import Any
from unittest.mock import MagicMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers.recorder import get_instance, session_scope
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from sqlalchemy import text

from custom_components.storage_manager import (
    database,
)
from custom_components.storage_manager import store as store_mod
from custom_components.storage_manager.const import DOMAIN

from .conftest import setup_entry

pytestmark = pytest.mark.usefixtures("prepared_hass")


async def _record(hass: HomeAssistant) -> None:
    # state stays, attributes change: attribute-only updates
    for i in range(30):
        hass.states.async_set("sensor.chatty", "on", {"rssi": -40 - i, "label": "fixed" * 20})
    for i in range(10):
        hass.states.async_set("sensor.counter", str(i))
    # two entities with identical attributes share one attribute row
    hass.states.async_set("sensor.twin_a", "1", {"same": "y" * 300})
    hass.states.async_set("sensor.twin_b", "2", {"same": "y" * 300})
    hass.bus.async_fire("custom_event", {"x": 1})
    await async_wait_recording_done(hass)


def _small_steps(**kwargs: Any) -> database.AnalysisControl:
    return database.AnalysisControl(
        initial_step=3, min_step=1, max_step=4, target_seconds=0.0, pause=0, **kwargs
    )


async def test_chunked_equals_single_pass(hass: HomeAssistant) -> None:
    """Tiny chunks give the same numbers as one big chunk; progress ends at 1."""
    await setup_entry(hass)
    await _record(hass)
    progress: list[tuple[str, float]] = []
    small = await database.async_analyze(
        hass, _small_steps(progress=lambda p, s: progress.append((p, s)))
    )
    big = await database.async_analyze(hass, database.AnalysisControl(pause=0))
    for entity_id in ("sensor.chatty", "sensor.counter", "sensor.twin_a"):
        for key in ("rows", "rows_24h", "state_len", "attr_len", "attr_only"):
            assert small["entities"][entity_id][key] == big["entities"][entity_id][key], key
    assert small["totals"]["event_rows"] == big["totals"]["event_rows"]
    assert small["statistics"] == big["statistics"]
    assert progress[-1] == ("events", 1.0)
    shares = [s for _, s in progress]
    assert shares == sorted(shares)
    assert {p for p, _ in progress} >= {"states", "state_attributes", "events"}

    chatty = big["entities"]["sensor.chatty"]
    assert chatty["attr_only"] == 29  # the first row is a real state change
    counter = big["entities"]["sensor.counter"]
    assert counter["attr_only"] == 0
    # the shared attribute row is split, not counted twice
    twin_a = big["entities"]["sensor.twin_a"]["attr_len"]
    twin_b = big["entities"]["sensor.twin_b"]["attr_len"]
    assert twin_a == twin_b
    assert twin_a < 300
    assert big["totals"]["shared_attribute_rows"] >= 1
    assert any(e["event_type"] == "custom_event" for e in big["events"])


async def test_loose_attribute_rows(hass: HomeAssistant) -> None:
    """Attribute rows no state points at are counted separately."""
    await setup_entry(hass)
    await _record(hass)

    def _insert() -> None:
        with session_scope(hass=hass) as session:
            session.execute(
                text("INSERT INTO state_attributes (hash, shared_attrs) VALUES (1, :a)"),
                {"a": '{"loose":"' + "z" * 100 + '"}'},
            )

    await get_instance(hass).async_add_executor_job(_insert)
    result = await database.async_analyze(hass, database.AnalysisControl(pause=0))
    assert result["totals"]["loose_attribute_rows"] == 1
    assert result["totals"]["loose_attribute_bytes"] > 0


async def test_empty_database_and_stop(hass: HomeAssistant) -> None:
    """Empty tables finish at once; a stop request cancels before the next chunk."""
    await setup_entry(hass)
    control = database.AnalysisControl(pause=0)
    with patch.object(database, "_range", return_value=None):
        result = await database.async_analyze(hass, control)
    assert result["totals"]["state_rows"] == 0

    await _record(hass)
    control = _small_steps()
    control.stop.set()
    with pytest.raises(database.AnalysisCancelled):
        await database.async_analyze(hass, control)

    # stopped after the chunks, before the final queries
    calls = {"n": 0}
    control = database.AnalysisControl(pause=0)
    real = database._chunks

    def _chunks(hass: HomeAssistant, ctl: Any, table: str, run: Any) -> None:
        real(hass, ctl, table, run)
        calls["n"] += 1
        if table == "events":
            ctl.stop.set()

    with (
        patch.object(database, "_chunks", _chunks),
        pytest.raises(database.AnalysisCancelled),
    ):
        await database.async_analyze(hass, control)
    assert calls["n"] == 5


async def test_pause_between_chunks(hass: HomeAssistant) -> None:
    """The pause is honoured between chunks."""
    await setup_entry(hass)
    await _record(hass)
    with patch.object(database.time, "sleep") as sleep:
        await database.async_analyze(hass, database.AnalysisControl(pause=0.01))
    sleep.assert_called_with(0.01)


@pytest.mark.sqlite_only
async def test_table_sizes_cache(hass: HomeAssistant) -> None:
    """SQLite table sizes are reused for a day unless forced."""
    await setup_entry(hass)
    previous = {"table_sizes": {"states": 123}, "table_sizes_at": time.time()}
    result = await database.async_analyze(hass, database.AnalysisControl(pause=0), previous)
    assert result["table_sizes"] == {"states": 123}
    assert result["table_sizes_at"] == previous["table_sizes_at"]
    forced = await database.async_analyze(
        hass, database.AnalysisControl(pause=0), previous, force_sizes=True
    )
    assert forced["table_sizes_at"] > previous["table_sizes_at"]
    stale = {"table_sizes": {"states": 123}, "table_sizes_at": 0}
    again = await database.async_analyze(hass, database.AnalysisControl(pause=0), stale)
    assert again["table_sizes_at"] > 0
    assert again["totals"]["estimated_sizes"] is (not again["table_sizes"])


def test_mysql_sizes_are_estimates() -> None:
    """InnoDB sizes are flagged as estimates."""
    assert "mysql" in database.ESTIMATED_SIZES


def test_attribute_drivers() -> None:
    """Changing keys are drivers and come first; sizes are averaged."""
    blobs = [
        json.dumps({"rssi": -40 - i, "label": "x" * 50, "gone": 1})
        if i < 2
        else json.dumps({"rssi": -40 - i, "label": "x" * 50})
        for i in range(10)
    ]
    blobs.append("not json")
    drivers = database.attribute_drivers(blobs)
    names = [d["name"] for d in drivers]
    assert names[0] == "rssi"
    rssi = drivers[0]
    assert rssi["driver"] is True
    label = next(d for d in drivers if d["name"] == "label")
    assert label["driver"] is False
    assert label["share"] > rssi["share"]
    assert next(d for d in drivers if d["name"] == "gone")["change_rate"] > 0
    assert database.attribute_drivers([]) == []
    single = database.attribute_drivers(['{"a": 1}'])
    assert single == [{"name": "a", "bytes": 6, "share": 1.0, "change_rate": 0.0, "driver": False}]


async def test_coordinator_progress_and_stop(hass: HomeAssistant, hass_ws_client) -> None:
    """Progress is published, stop cancels, the old analysis stays."""
    entry = await setup_entry(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data
    await _record(hass)
    first = await coordinator.async_run_analysis()
    assert coordinator.analysis_progress is None
    assert coordinator.stop_analysis() is False

    seen: list[Any] = []
    real = database.async_analyze

    async def _analyze(hass: HomeAssistant, control: Any, previous: Any, **kwargs: Any) -> Any:
        coordinator._set_progress("states", 0.5)
        seen.append(coordinator.data["database"]["analysis_progress"])
        assert coordinator.stop_analysis() is True
        return await real(hass, control, previous, **kwargs)

    with patch.object(database, "async_analyze", _analyze):
        await coordinator.async_refresh()
        with pytest.raises(database.AnalysisCancelled):
            await coordinator.async_run_analysis()
    assert coordinator.store.data.analysis is first
    assert coordinator.analysis_progress is None
    # progress outside a run is ignored
    coordinator._set_progress("states", 0.3)
    assert coordinator.analysis_progress is None

    client = await hass_ws_client(hass)
    with patch.object(database, "async_analyze", _analyze):
        await client.send_json({"id": 1, "type": f"{DOMAIN}/analyze"})
        msg = await client.receive_json()
    assert msg["success"], msg
    assert msg["result"] == {"cancelled": True}
    await client.send_json({"id": 2, "type": f"{DOMAIN}/stop_analysis"})
    msg = await client.receive_json()
    assert msg["result"] == {"stopping": False}
    await client.send_json({"id": 3, "type": f"{DOMAIN}/analyze", "force_sizes": True})
    msg = await client.receive_json()
    assert msg["success"] and msg["result"]["cancelled"] is False

    # the background run swallows a stop and other failures
    with patch.object(
        coordinator, "async_run_analysis", side_effect=database.AnalysisCancelled("x")
    ):
        coordinator.async_schedule_analysis()
        await hass.async_block_till_done(wait_background_tasks=True)
    with patch.object(coordinator, "async_run_analysis", side_effect=RuntimeError("gone")):
        coordinator.async_schedule_analysis()
        await hass.async_block_till_done(wait_background_tasks=True)

    # the executor reports through the event loop
    coordinator.analysis_running = True
    coordinator._on_progress("events", 1.0)
    await hass.async_block_till_done()
    assert coordinator.analysis_progress == {"phase": "events", "share": 1.0}
    coordinator.analysis_running = False
    coordinator.analysis_progress = None


async def test_shutdown_stops_analysis(hass: HomeAssistant) -> None:
    """Unloading the entry stops a running analysis."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    control = MagicMock()
    coordinator._analysis_control = control
    await coordinator.async_shutdown()
    control.stop.set.assert_called_once()
    coordinator._analysis_control = None


async def test_overview_has_live_progress(hass: HomeAssistant, hass_ws_client) -> None:
    """The overview reports progress between coordinator refreshes."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.analysis_running = True
    coordinator.analysis_progress = {"phase": "events", "share": 0.95}
    coordinator.busy = "repack:40"
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/overview"})
    msg = await client.receive_json()
    db = msg["result"]["data"]["database"]
    assert db["analysis_running"] is True
    assert db["analysis_progress"] == {"phase": "events", "share": 0.95}
    assert msg["result"]["data"]["busy"] == "repack:40"
    coordinator.analysis_running = False
    coordinator.analysis_progress = None
    coordinator.busy = None


async def test_scaled_to_file_without_dbstat(hass: HomeAssistant, tmp_path) -> None:
    """Without table sizes the estimates add up to the bytes in use in the file."""
    await setup_entry(hass)
    await _record(hass)
    errors_seen: list[str] = []

    def _no_sizes(session: Any, dialect: str, errors: list[str] | None = None) -> dict:
        if errors is not None:
            errors.append("no such table: dbstat")
            errors_seen.append("x")
        return {}

    with patch.object(database, "_table_sizes", _no_sizes):
        result = await database.async_analyze(hass, database.AnalysisControl(pause=0))
    totals = result["totals"]
    if result["freelist_bytes"] is None:  # in-memory test database: no pages to scale to
        assert totals["scaled_to_file"] is False
        return
    assert totals["scaled_to_file"] is True
    assert totals["table_sizes_error"] == "no such table: dbstat"
    assert errors_seen


async def test_analysis_reads_statistics(hass: HomeAssistant) -> None:
    """The analysis keeps rows, size and the newest row per statistic."""
    from datetime import timedelta

    from homeassistant.components.recorder.models import StatisticMeanType
    from homeassistant.components.recorder.statistics import async_add_external_statistics
    from homeassistant.util import dt as dt_util

    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    start = dt_util.utcnow().replace(minute=0, second=0, microsecond=0) - timedelta(days=200)
    metadata = {
        "has_mean": False,
        "mean_type": StatisticMeanType.NONE,
        "has_sum": True,
        "name": "Old import",
        "source": "tibber",
        "statistic_id": "tibber:old_import",
        "unit_of_measurement": "kWh",
        "unit_class": "energy",
    }
    rows = [
        {"start": start + timedelta(hours=h), "sum": float(h), "state": float(h)} for h in range(3)
    ]
    async_add_external_statistics(hass, metadata, rows)
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    stat = coordinator.store.data.analysis["statistics"]["tibber:old_import"]
    assert stat["rows"] == 3
    assert stat["last"] == pytest.approx((start + timedelta(hours=2)).timestamp())
    assert stat["est_bytes"] > 0
    unused = await coordinator.unused.async_unused_statistics()
    assert [i["statistic_id"] for i in unused["items"]] == ["tibber:old_import"]


async def test_analysis_lives_in_its_own_file(hass: HomeAssistant, hass_storage) -> None:
    """The main file stays small; an analysis from before 1.3 moves over."""
    hass_storage["storage_manager.data"] = {
        "version": 1,
        "key": "storage_manager.data",
        "data": {"analysis": {"entities": {"sensor.old": {"rows": 1}}}},
    }
    store = store_mod.ManagerStore(hass)
    await store.async_load()
    assert set(store.data.analysis["entities"]) == {"sensor.old"}
    assert "analysis" not in store._main()
    assert store._analysis_dirty  # moved to its own file with the next save

    hass_storage[store_mod.ANALYSIS_KEY] = {
        "version": 1,
        "key": store_mod.ANALYSIS_KEY,
        "data": {"analysis": {"entities": {"sensor.new": {"rows": 2}}}},
    }
    loaded = await store.async_load()
    assert set(loaded.analysis["entities"]) == {"sensor.new"}
    assert store._analysis() == {"analysis": loaded.analysis}

    # settings saved (the hourly and nightly runs): the big file is not written again
    with patch.object(store._analysis_store, "async_delay_save") as delayed:
        store._analysis_due = None
        store.schedule_save()
        assert delayed.call_count == 0
        # a new analysis: written; many changes in a row do not keep pushing it back
        store.analysis_changed()
        store.schedule_save()
        store.schedule_save()
        assert delayed.call_count == 1
        store._analysis_due = time.monotonic() - 1
        store.schedule_save()
        assert delayed.call_count == 2
        # once written, a settings save alone leaves it
        store._analysis()
        store._analysis_due = None
        store.schedule_save()
        assert delayed.call_count == 2


async def test_analysis_survives_a_reload(hass: HomeAssistant, hass_storage) -> None:
    """Unload writes the analysis at once; no delayed write of the old instance stays."""
    entry = await setup_entry(hass)
    old = entry.runtime_data.store
    old.data.analysis = {"entities": {"sensor.fresh": {"rows": 3}}}
    old.schedule_save()
    assert old._analysis_store._delay_handle is not None

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert old._analysis_store._delay_handle is None
    new = entry.runtime_data.store
    assert new is not old
    assert set(new.data.analysis["entities"]) == {"sensor.fresh"}
    assert hass_storage[store_mod.ANALYSIS_KEY]["data"]["analysis"] == new.data.analysis


async def test_a_new_analysis_is_written_and_a_settings_save_alone_is_not(
    hass: HomeAssistant,
) -> None:
    """The big file is written after an analysis, not after every hourly run."""
    coordinator = (await setup_entry(hass)).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    store = coordinator.store
    store._analysis()  # written
    with patch.object(store._analysis_store, "async_delay_save") as delayed:
        store._analysis_due = None
        await coordinator.retention.async_run_retention(include_drop=True, include_daily=False)
        store.schedule_save()
        assert delayed.call_count == 0
        await coordinator.async_run_analysis()
        assert delayed.call_count == 1


async def test_a_database_closed_under_the_analysis_is_no_fault(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """Home Assistant stops: the chunk being read ends without a stack trace in the log."""
    await setup_entry(hass)
    await _record(hass)
    control = database.AnalysisControl(pause=0)

    def closed(*_args: Any) -> None:
        control.stop.set()
        raise ValueError("Cannot operate on a closed database.")

    def fault(*_args: Any) -> None:
        raise ValueError("a real fault")

    def read(run: Any) -> None:
        database._chunks(hass, control, "states", run)

    caplog.clear()
    with pytest.raises(database.AnalysisCancelled):
        await get_instance(hass).async_add_executor_job(read, closed)
    assert "Error executing query" not in caplog.text
    control.stop.clear()
    with pytest.raises(ValueError, match="a real fault"):
        await get_instance(hass).async_add_executor_job(read, fault)
