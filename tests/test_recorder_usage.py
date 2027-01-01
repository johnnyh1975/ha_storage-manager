"""Tests for Home Assistant's own database usage report as an early size source."""

from __future__ import annotations

from datetime import UTC, datetime
import sys
import time
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
import pytest

from custom_components.storage_manager import database, recorder_usage

from .conftest import setup_entry

pytestmark = pytest.mark.usefixtures("prepared_hass")

MODULE = "homeassistant.components.recorder.database_usage"
REPORT = {
    "tables": [{"table": "states", "bytes": 4010}],
    "entities": [
        {"entity_id": "sensor.big", "states": 40, "states_bytes": 3000, "attributes_bytes": 1000},
        {"entity_id": None, "states": 2, "states_bytes": 10, "attributes_bytes": None},
    ],
}


def _module(_cache: object) -> ModuleType:
    module = ModuleType(MODULE)
    module.DATA_DATABASE_USAGE = "recorder_database_usage"  # type: ignore[attr-defined]
    return module


async def test_without_the_report_nothing_changes(hass: HomeAssistant) -> None:
    """An older Home Assistant has no report: no sizes, and the list keeps its own source."""
    with patch.dict(sys.modules, {MODULE: None}):
        assert await recorder_usage.async_entity_sizes(hass) is None
    with patch.dict(sys.modules, {MODULE: _module(None)}):
        # the module is there but the recorder did not set it up
        assert await recorder_usage.async_entity_sizes(hass) is None


async def test_a_missing_report_is_looked_up_once_outside_the_event_loop(
    hass: HomeAssistant,
) -> None:
    """A failed import searches the file system: in the executor, and only once.

    In the event loop Home Assistant reports it as a blocking call of this
    integration (Home Assistant 2026.10 and 2026.11 have no report).
    """
    real = hass.async_add_import_executor_job
    with (
        patch.dict(sys.modules, {MODULE: None}),
        patch.object(hass, "async_add_import_executor_job", side_effect=real) as lookup,
    ):
        for _ in range(3):
            assert await recorder_usage.async_entity_sizes(hass) is None
    assert lookup.call_count == 1


async def test_sizes_from_the_report_before_the_first_analysis(hass: HomeAssistant) -> None:
    """Until the own analysis ran, the recorder's sizes fill the entity list."""
    coordinator = (await setup_entry(hass)).runtime_data
    coordinator.store.data.analysis = None
    # the report Home Assistant keeps; a page load never starts a scan of its own
    cache = SimpleNamespace(usage=REPORT, async_refresh=AsyncMock(return_value=REPORT))
    hass.data["recorder_database_usage"] = cache
    hass.states.async_set("sensor.big", "1")
    with patch.dict(sys.modules, {MODULE: _module(cache)}):
        sizes = await recorder_usage.async_entity_sizes(hass)
        assert sizes == {"sensor.big": {"rows": 40, "est_bytes": 4000, "est_state_bytes": 4000}}
        listing = await coordinator.entity_list.async_entity_rows()
    assert listing["size_source"] == "recorder"
    row = next(r for r in listing["rows"] if r["entity_id"] == "sensor.big")
    assert row["est_bytes"] == 4000
    cache.async_refresh.assert_not_awaited()
    # no report kept, or one without table sizes: no figures, and no scan
    for usage in (None, {**REPORT, "tables": None}):
        cache.usage = usage
        with patch.dict(sys.modules, {MODULE: _module(cache)}):
            assert await recorder_usage.async_entity_sizes(hass) is None
    cache.async_refresh.assert_not_awaited()


async def test_a_failing_report_is_no_error(hass: HomeAssistant) -> None:
    """An internal API that fails leaves the sizes to the own analysis, tried once an hour."""
    cache = SimpleNamespace(usage=None, async_refresh=AsyncMock(side_effect=RuntimeError("x")))
    hass.data["recorder_database_usage"] = cache
    with patch.dict(sys.modules, {MODULE: _module(cache)}):
        for _ in range(3):
            assert await recorder_usage.async_adopt(hass, _own()) is False
    assert cache.async_refresh.await_count == 1


async def test_a_renamed_internal_breaks_no_analysis(hass: HomeAssistant) -> None:
    """Home Assistant renaming its internals leaves the own analysis as it is."""
    coordinator = (await setup_entry(hass)).runtime_data
    module = ModuleType(MODULE)  # no DATA_DATABASE_USAGE
    with (
        patch.dict(sys.modules, {MODULE: module}),
        patch.object(database, "async_analyze", AsyncMock(return_value=_own())),
        patch.object(database, "async_database_size", AsyncMock(return_value=None)),
    ):
        assert await recorder_usage.async_entity_sizes(hass) is None
        await coordinator.async_run_analysis()
    assert coordinator.store.data.analysis["entities"]["sensor.own"]["est_bytes"] == 30
    with (
        patch.object(recorder_usage, "async_adopt", AsyncMock(side_effect=KeyError("x"))),
        patch.object(database, "async_analyze", AsyncMock(return_value=_own())),
        patch.object(database, "async_database_size", AsyncMock(return_value=None)),
    ):
        await coordinator.async_run_analysis()
    assert coordinator.store.data.analysis["entities"]["sensor.big"]["est_bytes"] == 150


FULL = {
    "generated_at": datetime(2100, 1, 1, tzinfo=UTC),
    "tables": [{"table": "states", "bytes": 5000}],
    "entities": [
        {"entity_id": "sensor.big", "states": 40, "states_bytes": 3000, "attributes_bytes": 1000},
        {"entity_id": "sensor.new", "states": 1, "states_bytes": 50, "attributes_bytes": 0},
    ],
    "statistics": [
        {
            "statistic_id": "sensor.big",
            "source": "recorder",
            "statistics": 10,
            "statistics_short_term": 5,
            "statistics_bytes": 700,
            "statistics_short_term_bytes": 300,
        },
        {
            "statistic_id": "sensor.gone",
            "source": "recorder",
            "statistics": 2,
            "statistics_short_term": 0,
            "statistics_bytes": 90,
            "statistics_short_term_bytes": 0,
        },
    ],
}


def _own() -> dict:
    return {
        "generated_at": 1.0,
        "entities": {
            "sensor.big": {
                "rows": 40,
                "est_attr_bytes": 10,
                "est_state_bytes": 100,
                "est_bytes": 150,
            },
            "sensor.own": {"rows": 3, "est_attr_bytes": 0, "est_state_bytes": 30, "est_bytes": 30},
        },
        "statistics": {
            "sensor.big": {"source": "recorder", "rows": 15, "est_bytes": 50},
            "sensor.gone": {"source": "recorder", "rows": 2, "est_bytes": 5},
        },
        "events": [],
        "table_sizes": {},
        "totals": {"calibrated": False, "estimated_sizes": True},
    }


async def test_a_recent_report_is_reused(hass: HomeAssistant) -> None:
    """A page load takes the last report and does not scan the database again."""
    cache = SimpleNamespace(usage=REPORT, async_refresh=AsyncMock(return_value=REPORT))
    hass.data["recorder_database_usage"] = cache
    with patch.dict(sys.modules, {MODULE: _module(cache)}):
        sizes = await recorder_usage.async_entity_sizes(hass)
    assert sizes is not None and sizes["sensor.big"]["est_bytes"] == 4000
    cache.async_refresh.assert_not_awaited()


async def test_after_an_analysis_the_sizes_match_home_assistant(hass: HomeAssistant) -> None:
    """The own analysis takes the bytes Home Assistant measures; the rest stays its own."""
    coordinator = (await setup_entry(hass)).runtime_data
    # from 2026.12 on the analysis after the start asks for a real report, and
    # there is one an hour at most
    await hass.async_block_till_done(wait_background_tasks=True)
    hass.data.pop(recorder_usage.LAST_REFRESH, None)
    cache = SimpleNamespace(usage=None, async_refresh=AsyncMock(return_value=FULL))
    hass.data["recorder_database_usage"] = cache
    with (
        patch.dict(sys.modules, {MODULE: _module(cache)}),
        patch.object(database, "async_analyze", AsyncMock(return_value=_own())),
        patch.object(database, "async_database_size", AsyncMock(return_value=None)),
    ):
        await coordinator.async_run_analysis()
        listing = await coordinator.entity_list.async_entity_rows()
    cache.async_refresh.assert_awaited()
    analysis = coordinator.store.data.analysis
    big = analysis["entities"]["sensor.big"]
    # states and attributes from the report, statistics from the report too
    assert (big["est_attr_bytes"], big["est_state_bytes"], big["est_bytes"]) == (1000, 4000, 5000)
    # not in the report: the own estimate stays
    assert analysis["entities"]["sensor.own"]["est_bytes"] == 30
    assert analysis["entities"]["sensor.own"]["rows"] == 3
    assert analysis["statistics"]["sensor.gone"]["est_bytes"] == 90
    assert analysis["totals"]["sizes_from_recorder"] is True
    assert listing["sizes_from_recorder"] is True
    assert listing["size_source"] == "analysis"


async def test_without_table_sizes_the_own_estimate_stays(hass: HomeAssistant) -> None:
    """A recorder that cannot measure its tables has no bytes: nothing is taken."""
    report = {**FULL, "tables": None}
    cache = SimpleNamespace(usage=None, async_refresh=AsyncMock(return_value=report))
    hass.data["recorder_database_usage"] = cache
    result = _own()
    with patch.dict(sys.modules, {MODULE: _module(cache)}):
        assert await recorder_usage.async_adopt(hass, result) is False
    assert result == _own()
    with patch.dict(sys.modules, {MODULE: None}):
        assert await recorder_usage.async_adopt(hass, result) is False


async def test_one_fresh_report_an_hour_and_none_from_before_the_analysis(
    hass: HomeAssistant,
) -> None:
    """The report reads the whole database: refreshed once an hour; an older one is not taken."""
    cache = SimpleNamespace(usage=None, async_refresh=AsyncMock(return_value=FULL))
    hass.data["recorder_database_usage"] = cache
    with patch.dict(sys.modules, {MODULE: _module(cache)}):
        assert await recorder_usage.async_adopt(hass, _own()) is True
        cache.usage = FULL
        assert await recorder_usage.async_adopt(hass, _own()) is True
        assert cache.async_refresh.await_count == 1
        # a report from before the analysis started (a cleanup may lie in between)
        now = {**_own(), "generated_at": time.time(), "duration_s": 5}
        cache.usage = {**FULL, "generated_at": datetime(2000, 1, 1, tzinfo=UTC)}
        assert await recorder_usage.async_adopt(hass, now) is False
        cache.usage = {**FULL, "generated_at": None}
        assert await recorder_usage.async_adopt(hass, now) is False
