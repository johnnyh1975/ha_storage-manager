"""The include assistant."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
import pytest

from custom_components.storage_manager import coordinator as coord_mod
from custom_components.storage_manager import (
    include_assistant,
)
from custom_components.storage_manager.const import DOMAIN

from .conftest import setup_entry

pytestmark = pytest.mark.usefixtures("prepared_hass")


def _row(entity_id, used, *, recorded=True, orphan=False, rows_24h=0, est_bytes=0):
    return {
        "entity_id": entity_id,
        "name": entity_id.split(".")[1].title(),
        "used": used,
        "recorded": recorded,
        "orphan": orphan,
        "rows_24h": rows_24h,
        "est_bytes": est_bytes,
    }


ROWS = [
    _row("sensor.power", "yes", rows_24h=100, est_bytes=1000),
    _row("sensor.energy_total", "no", rows_24h=50, est_bytes=800),
    _row("sensor.rssi", "no", rows_24h=400, est_bytes=5000),
    _row("binary_sensor.door", "dynamic", rows_24h=10),
    _row("sensor.unknown_use", None, rows_24h=5),
    _row("light.hall", "no", rows_24h=30, est_bytes=300),
    _row("sensor.excluded", "no", recorded=False, rows_24h=0, est_bytes=50),
    _row("sensor.gone", "no", orphan=True, est_bytes=999),
]


def test_include_plan_keeps_what_is_needed() -> None:
    """Used, statistics and unknown use stay; the rest is listed with what it writes."""
    result = include_assistant.plan(ROWS, {"sensor.energy_total"})
    assert result["recorded"] == 6, "orphans and excluded entities don't count"
    assert result["include"] == 4
    assert result["by_reason"] == {"used": 1, "statistics": 1, "unknown": 2, "copy": 0}
    assert result["dropped"] == 2
    assert [b["entity_id"] for b in result["biggest"]] == ["sensor.rssi", "light.hall"]
    assert result["dropped_rows_24h"] == 430
    assert result["dropped_share"] == round(430 / 595, 3)
    assert result["dropped_bytes"] == 5300
    assert result["yaml"].splitlines() == [
        "recorder:",
        "  include:",
        "    entities:",
        "      - binary_sensor.door",
        "      - sensor.energy_total",
        "      - sensor.power",
        "      - sensor.unknown_use",
    ]


def test_include_plan_without_statistics() -> None:
    """Without keeping statistics, entities only kept for them drop too."""
    result = include_assistant.plan(ROWS, {"sensor.energy_total"}, keep_statistics=False)
    assert result["include"] == 3 and result["dropped"] == 3
    assert result["by_reason"]["statistics"] == 0
    assert "sensor.energy_total" not in result["yaml"]
    # a used entity with statistics counts as used
    assert include_assistant.reason(ROWS[0], True, True) == "used"
    # a lean copy stays even though nothing uses it yet
    copied = include_assistant.plan(ROWS, set(), copies={"light.hall"})
    assert "light.hall" in copied["yaml"] and copied["by_reason"]["copy"] == 1
    empty = include_assistant.plan([], set())
    assert empty["yaml"] == "" and empty["dropped_share"] == 0.0 and empty["biggest"] == []


async def test_include_plan_command(hass: HomeAssistant, hass_ws_client) -> None:
    """The panel asks over the websocket; state classes come from the live states."""
    await setup_entry(hass)
    hass.states.async_set("sensor.energy_total", "5", {"state_class": "total_increasing"})
    hass.states.async_set("sensor.plain", "1")
    found = include_assistant.statistics_entities(hass)
    assert "sensor.energy_total" in found and "sensor.plain" not in found
    listing = {
        "rows": ROWS,
        "yaml_filters": {"uses_include": True, "exclude": {"domains": ["media_player"]}},
        "analysis_at": 123.0,
    }
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    coordinator.store.data.filters = {
        "entity_globs": ["sensor.*_rssi"],
        "domains": ["media_player"],
    }
    with patch.object(
        coord_mod.StorageCoordinator, "async_entity_rows", AsyncMock(return_value=listing)
    ):
        client = await hass_ws_client(hass)
        await client.send_json({"id": 1, "type": f"{DOMAIN}/include_plan"})
        msg = await client.receive_json()
        await client.send_json(
            {"id": 2, "type": f"{DOMAIN}/include_plan", "keep_statistics": False}
        )
        off = await client.receive_json()
    assert msg["success"], msg
    assert msg["result"]["include"] == 4
    assert msg["result"]["uses_include"] is True
    assert msg["result"]["analysis_at"] == 123.0
    assert msg["result"]["conflicts"] == {
        "domains": ["media_player"],
        "entity_globs": ["sensor.*_rssi"],
    }
    assert off["result"]["include"] == 3
