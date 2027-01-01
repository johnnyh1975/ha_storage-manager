"""The size of the database in a year."""

from __future__ import annotations

import time
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
import pytest

from custom_components.storage_manager import database, outlook, usage
from custom_components.storage_manager.const import DOMAIN

from .conftest import setup_entry
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("prepared_hass")

DAY = 86400


def _info(rows: int, est: int, days: float | None, rate: int = 0) -> dict:
    return {
        "rows": rows,
        "rows_24h": rate,
        "oldest": None if days is None else time.time() - days * DAY,
        "attr_len": 0,
        "est_state_bytes": est,
        "est_bytes": est,
    }


async def _coordinator(hass: HomeAssistant, entities: dict, statistics: dict | None = None):
    coordinator = (await setup_entry(hass)).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    for entity_id in entities:
        if entity_id != "sensor.gone":
            hass.states.async_set(entity_id, "1")
    coordinator.store.data.analysis = {
        "generated_at": time.time(),
        "entities": entities,
        "statistics": statistics or {},
        "freelist_bytes": 1000,
        "totals": {},
    }
    return coordinator


async def _get(coordinator, advice: dict | None = None, size: int = 101_000) -> dict:
    with (
        patch.object(database, "async_database_size", AsyncMock(return_value=size)),
        patch.object(coordinator.advice, "async_advice", AsyncMock(return_value=advice or {})),
    ):
        return await coordinator.outlook.async_get()


async def test_states_settle_at_what_each_entity_keeps(hass: HomeAssistant) -> None:
    """At the standard nothing grows; tiers, longer ones and exclusions change it."""
    coordinator = await _coordinator(
        hass, {"sensor.a": _info(100, 10_000, 10), "sensor.gone": _info(100, 10_000, 10)}
    )
    found = await _get(coordinator)
    assert found["now"] == 101_000
    assert found["statistics"] == 0
    # free pages are no data; a gone entity stays as it is
    assert found["year"] == pytest.approx(100_000, abs=50)
    data = coordinator.store.data
    for tier, expected in (("1", 91_000), ("365", 455_000), ("drop", 90_042)):
        data.retention = {"sensor.a": tier}
        assert (await _get(coordinator))["year"] == pytest.approx(expected, abs=2_000), tier
    data.retention = {}
    data.excluded = ["sensor.a"]
    assert (await _get(coordinator))["year"] == pytest.approx(90_000, abs=50)


async def test_recommendations_count_apart(hass: HomeAssistant) -> None:
    """Accepted recommendations are the second number; a conflict's way back is none."""
    coordinator = await _coordinator(
        hass, {"sensor.a": _info(100, 10_000, 10), "sensor.b": _info(100, 10_000, None, 10)}
    )
    advice = {
        "sensor.a": {"action": "excluded"},
        "sensor.b": {"action": "1", "conflict": True},
        "sensor.c": {"action": "1"},
    }
    found = await _get(coordinator, advice)
    assert found["year"] == pytest.approx(100_000, abs=50)
    assert found["year_advised"] == pytest.approx(90_000, abs=50)


async def test_statistics_grow_until_a_limit(hass: HomeAssistant) -> None:
    """8,760 hourly rows a year, less with a limit, all of them when kept forever."""
    stats = {
        "demo:a": {"rows": 1000, "est_bytes": 1000},
        "demo:energy": {"rows": 1000, "est_bytes": 1000},
        "sensor.gone": {"rows": 1000, "est_bytes": 1000},
        "demo:none": {"rows": 0, "est_bytes": 0},
    }
    coordinator = await _coordinator(hass, {"sensor.a": _info(1, 1, 10)}, stats)
    data = coordinator.store.data
    energy = AsyncMock(return_value={"demo:energy"})
    with patch.object(usage, "async_energy_statistics", energy):
        assert (await _get(coordinator))["statistics"] == 2 * outlook.YEAR_HOURS
        data.stats_keep_months = 6
        limited = 6 * outlook.MONTH_HOURS + 2880 - 1000
        assert (await _get(coordinator))["statistics"] == outlook.YEAR_HOURS + limited
        data.stats_forever = ["demo:a"]
        assert (await _get(coordinator))["statistics"] == 2 * outlook.YEAR_HOURS
    with patch.object(
        usage, "async_energy_statistics", AsyncMock(side_effect=usage.EnergyUnknownError)
    ):
        assert (await _get(coordinator))["statistics"] == outlook.YEAR_HOURS + limited


async def test_nothing_to_say_without_an_analysis(hass: HomeAssistant, hass_ws_client) -> None:
    """No analysis or no size: no number instead of a wrong one."""
    coordinator = await _coordinator(hass, {"sensor.a": _info(1, 1, 10)})
    assert await _get(coordinator, size=0) is None
    coordinator.store.data.analysis = None
    client = await hass_ws_client(hass)
    res = await _ws(client, {"type": f"{DOMAIN}/outlook"})
    assert res["result"] == {"outlook": None}
