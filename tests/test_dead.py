"""Dead entities."""

from __future__ import annotations

import time
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
import voluptuous as vol

from custom_components.storage_manager import database, services
from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.usage import EntityUsage

from .conftest import setup_entry
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("prepared_hass")


DAY = 86400


async def _dead_setup(hass: HomeAssistant):
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    # the start's database work (and an analysis it may begin) is done
    # before the test puts its own analysis in place
    await hass.async_block_till_done(wait_background_tasks=True)
    loaded = MockConfigEntry(domain="test", state=ConfigEntryState.LOADED)
    loaded.add_to_hass(hass)
    stopped = MockConfigEntry(domain="test2", state=ConfigEntryState.SETUP_RETRY)
    stopped.add_to_hass(hass)
    reg = er.async_get(hass)
    ids = {}
    for key, cfg in (
        ("old", loaded),
        ("fresh", loaded),
        ("gone", loaded),
        ("used", loaded),
        ("never", loaded),
        ("unrecorded", loaded),
        ("retry", stopped),
        ("free", None),
    ):
        ids[key] = reg.async_get_or_create(
            "sensor", "test", key, suggested_object_id=f"dead_{key}", config_entry=cfg
        ).entity_id
    now = time.time()
    for key, entity_id in ids.items():
        attrs = {"restored": True} if key == "gone" else {}
        stamp = now - 20 * DAY if key == "unrecorded" else None
        hass.states.async_set(entity_id, "unavailable", attrs, timestamp=stamp)
    hass.states.async_set("sensor.yaml_dead", "unavailable")
    hass.states.async_set("sensor.alive", "3")
    values = {
        ids["old"]: {"last": now - 10 * DAY, "oldest": now - 30 * DAY},
        ids["fresh"]: {"last": now - 1 * DAY, "oldest": now - 30 * DAY},
        ids["gone"]: {"last": now - 10 * DAY, "oldest": now - 30 * DAY},
        ids["used"]: {"last": now - 10 * DAY, "oldest": now - 30 * DAY},
        ids["never"]: {"last": None, "oldest": now - 9 * DAY},
        ids["retry"]: {"last": now - 10 * DAY, "oldest": now - 30 * DAY},
        ids["free"]: {"last": now - 10 * DAY, "oldest": now - 30 * DAY},
        "sensor.yaml_dead": {"last": now - 10 * DAY, "oldest": now - 30 * DAY},
    }
    coordinator.store.data.analysis = {
        "generated_at": now,
        "entities": {ids["old"]: {"est_bytes": 5000}, ids["never"]: {"est_bytes": 100}},
        "statistics": {ids["old"]: {"source": "recorder", "est_bytes": 700}},
    }
    usage = {
        ids["used"]: EntityUsage(automations=["automation.x"]),
        # named only by an automation that is off: selectable, but it says so
        ids["old"]: EntityUsage(inactive=[{"type": "automation", "id": "automation.holiday"}]),
        ids["unrecorded"]: EntityUsage(
            unreadable=["energy-flow"], inactive=[{"type": "automation", "id": "automation.off"}]
        ),
    }
    # placeholders count only some time after the start
    coordinator.setup_at = now - 2 * 3600
    return coordinator, ids, values, usage


async def test_last_values(hass: HomeAssistant) -> None:
    """The newest real value and the oldest row come from the database."""
    await setup_entry(hass)
    hass.states.async_set("sensor.flaky", "5")
    hass.states.async_set("sensor.flaky", "unavailable")
    hass.states.async_set("sensor.never", "unknown")
    hass.states.async_remove("sensor.never")  # recorded as a row without a state
    hass.states.async_set("sensor.never", "unavailable")
    await async_wait_recording_done(hass)
    values = await database.async_last_values(hass, ["sensor.flaky", "sensor.never", "sensor.none"])
    assert values["sensor.flaky"]["last"] is not None
    assert values["sensor.never"]["last"] is None
    assert values["sensor.never"]["oldest"] is not None
    assert "sensor.none" not in values
    assert await database.async_last_values(hass, []) == {}


async def test_dead_entities(hass: HomeAssistant, hass_ws_client) -> None:
    """Detection, usage, disabling, enabling and deleting."""
    coordinator, ids, values, usage = await _dead_setup(hass)
    with (
        patch.object(database, "async_last_values", AsyncMock(return_value=values)),
        patch.object(coordinator.entity_list, "async_usage", AsyncMock(return_value=usage)),
        patch.object(coordinator, "async_schedule_analysis"),
    ):
        dead = await coordinator.async_dead_entities()
        by_id = {i["entity_id"]: i for i in dead["items"]}
        assert set(by_id) == {
            ids["old"],
            ids["gone"],
            ids["used"],
            ids["never"],
            ids["unrecorded"],
            ids["free"],
            "sensor.yaml_dead",
        }
        assert by_id[ids["gone"]]["kind"] == "gone"
        assert by_id["sensor.yaml_dead"]["kind"] == "yaml"
        assert not by_id["sensor.yaml_dead"]["selectable"]
        assert not by_id[ids["used"]]["selectable"]
        assert by_id[ids["used"]]["used"]["automations"] == ["automation.x"]
        assert by_id[ids["old"]]["selectable"]
        assert by_id[ids["old"]]["inactive"] == [{"type": "automation", "id": "automation.holiday"}]
        assert by_id[ids["free"]]["inactive"] == []
        assert by_id[ids["never"]]["no_value_recorded"]
        # its use cannot be read now (a dashboard unreadable): not offered, and said why
        assert not by_id[ids["unrecorded"]]["selectable"]
        assert by_id[ids["unrecorded"]]["used"]["unknown"] is True
        assert by_id[ids["unrecorded"]]["inactive"] == []
        assert by_id[ids["old"]]["bytes"] == 5700
        assert dead["bytes"] == 5800
        assert dead["items"][0]["entity_id"] == ids["old"]  # biggest selectable first

        await coordinator.async_refresh()
        assert coordinator.data["dead_entities"] == {"count": 4, "bytes": 5800}
        rec = next(r for r in coordinator.recommendations() if r["id"] == "dead_entities")
        assert rec["count"] == 4

        # nothing without an explicit selection
        assert (await coordinator.async_preview(["dead"]))["dead"]["items"] == []
        preview = await coordinator.async_preview(["dead"], entity_ids=[ids["old"], ids["used"]])
        assert [i["entity_id"] for i in preview["dead"]["items"]] == [ids["old"]]
        assert "safety" in preview

        result = await coordinator.async_disable_dead([ids["free"], ids["used"]])
        assert result == {"disabled": [ids["free"]], "skipped": [ids["used"]]}
        reg = er.async_get(hass)
        assert reg.async_get(ids["free"]).disabled_by is er.RegistryEntryDisabler.USER
        assert ids["free"] in coordinator.store.data.disabled_dead

        with (
            # the recorder's purge outlasts the wait: five rows still to go
            patch.object(database, "async_purge_entities", AsyncMock(return_value=5)) as purge,
            patch.object(database, "async_clear_statistics", AsyncMock()) as clear,
            patch.object(database, "async_wait_idle", AsyncMock(return_value=True)),
            # the purge is mocked, so the rows are still there: the analysis
            # a cleanup starts afterwards would find them and put them back
            # into the sizes (the flaky failure in CI)
            patch.object(coordinator, "schedule_reanalysis") as reanalysis,
        ):
            result = await coordinator.async_clean(["dead"], entity_ids=[ids["old"]])
        reanalysis.assert_called_once()
        assert result["blocked"] is None
        assert result["results"]["dead"] == 5700
        assert result["errors"] == ["purge still running: 5 rows left"]
        purge.assert_awaited_once_with(hass, [ids["old"]], 0)
        clear.assert_awaited_once_with(hass, [ids["old"]])
        assert reg.async_get(ids["old"]).disabled_by is er.RegistryEntryDisabler.USER
        assert ids["old"] not in coordinator.store.data.analysis["entities"]
        assert ids["old"] not in coordinator.store.data.analysis["statistics"]

        dead = await coordinator.async_dead_entities()
        assert {d["entity_id"] for d in dead["disabled"]} == {ids["free"], ids["old"]}

        # someone else disabled it in between: we leave it alone
        reg.async_update_entity(ids["old"], disabled_by=er.RegistryEntryDisabler.INTEGRATION)
        result = await coordinator.async_enable_dead([ids["free"], ids["old"], ids["used"]])
        assert result == {"enabled": [ids["free"]]}
        assert reg.async_get(ids["free"]).disabled_by is None
        assert reg.async_get(ids["old"]).disabled_by is er.RegistryEntryDisabler.INTEGRATION
        assert coordinator.store.data.disabled_dead == {}
        assert [h["action"] for h in coordinator.store.data.history[-3:]] == [
            "disable_dead",
            "cleanup",
            "enable_dead",
        ]

        client = await hass_ws_client(hass)
        msg = await _ws(client, {"type": f"{DOMAIN}/dead_entities"})
        assert msg["success"]
        assert msg["result"]["disabled"] == []
        msg = await _ws(client, {"type": f"{DOMAIN}/disable_dead", "entity_ids": [ids["never"]]})
        assert msg["result"]["disabled"] == [ids["never"]]
        msg = await _ws(client, {"type": f"{DOMAIN}/enable_dead", "entity_ids": [ids["never"]]})
        assert msg["result"]["enabled"] == [ids["never"]]
        msg = await _ws(client, {"type": f"{DOMAIN}/disable_dead", "entity_ids": []})
        assert not msg["success"]
        msg = await _ws(
            client,
            {"type": f"{DOMAIN}/preview", "targets": ["dead"], "entity_ids": [ids["never"]]},
        )
        assert [i["entity_id"] for i in msg["result"]["dead"]["items"]] == [ids["never"]]

    with pytest.raises(HomeAssistantError):
        await coordinator.async_disable_dead([])


@pytest.mark.parametrize("kept", ["longer", "forever"])
async def test_kept_on_purpose_is_not_offered(hass: HomeAssistant, kept: str) -> None:
    """The history of a device that broke, kept for years: listed, but not to be deleted here."""
    coordinator, ids, values, usage = await _dead_setup(hass)
    if kept == "longer":
        coordinator.store.data.retention = {ids["free"]: "730"}
    else:
        coordinator.store.data.stats_forever = [ids["free"]]
    with (
        patch.object(database, "async_last_values", AsyncMock(return_value=values)),
        patch.object(coordinator.entity_list, "async_usage", AsyncMock(return_value=usage)),
    ):
        dead = await coordinator.async_dead_entities()
    by_id = {i["entity_id"]: i for i in dead["items"]}
    assert (by_id[ids["free"]]["kept"], by_id[ids["free"]]["selectable"]) == (True, False)
    assert (by_id[ids["old"]]["kept"], by_id[ids["old"]]["selectable"]) == (False, True)


async def test_gone_waits_after_start(hass: HomeAssistant) -> None:
    """Right after a start a placeholder may still be discovered again."""
    coordinator, ids, values, usage = await _dead_setup(hass)
    coordinator.setup_at = time.time()
    with (
        patch.object(database, "async_last_values", AsyncMock(return_value=values)),
        patch.object(coordinator.entity_list, "async_usage", AsyncMock(return_value=usage)),
    ):
        dead = await coordinator.async_dead_entities()
    assert ids["gone"] not in {i["entity_id"] for i in dead["items"]}


async def test_an_entity_whose_integration_is_only_late_is_not_offered(
    hass: HomeAssistant,
) -> None:
    """A placeholder with a real value yesterday (a broker offline) is not gone.

    Before, "the integration no longer provides it" was offered after one hour.
    """
    coordinator, ids, values, usage = await _dead_setup(hass)
    values = {
        **values,
        ids["gone"]: {"last": time.time() - 86400, "oldest": time.time() - 30 * 86400},
    }
    with (
        patch.object(database, "async_last_values", AsyncMock(return_value=values)),
        patch.object(coordinator.entity_list, "async_usage", AsyncMock(return_value=usage)),
    ):
        dead = await coordinator.async_dead_entities()
    assert ids["gone"] not in {i["entity_id"] for i in dead["items"]}


async def test_dead_without_database(hass: HomeAssistant) -> None:
    """Without the database only the state's own age counts; nothing found is cheap."""
    coordinator, ids, _values, _usage = await _dead_setup(hass)
    with (
        patch.object(database, "async_last_values", AsyncMock(side_effect=RuntimeError)),
        patch.object(coordinator.entity_list, "async_usage", AsyncMock(return_value={})),
    ):
        dead = await coordinator.async_dead_entities()
    # a placeholder that changed just now is not a week old: not offered
    assert {i["entity_id"] for i in dead["items"]} == {ids["unrecorded"]}
    for entity_id in list(hass.states.async_entity_ids()):
        hass.states.async_remove(entity_id)
    assert (await coordinator.async_dead_entities())["items"] == []


async def test_dead_summary_fails_quietly(hass: HomeAssistant) -> None:
    """The overview survives a broken check."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.dead._dead_key = None
    with patch.object(coordinator.dead, "async_list", AsyncMock(side_effect=RuntimeError)):
        assert await coordinator.dead.async_summary() is None


def test_service_has_no_dead_target() -> None:
    """Dead entities need an explicit selection, the action cannot give one."""
    assert "dead" not in services.SERVICE_TARGETS
    with pytest.raises(vol.Invalid):
        services.CLEANUP_SCHEMA({"targets": ["dead"]})
