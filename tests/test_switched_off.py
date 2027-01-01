"""Switched-off helpers, automations, scripts and scenes nothing uses."""

from __future__ import annotations

from datetime import timedelta
import time
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.storage_manager import database as database_mod
from custom_components.storage_manager import switched_off
from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.store import ManagerData
from custom_components.storage_manager.usage import EntityUsage

from .conftest import setup_entry
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("prepared_hass")

DAY = 86400
LATER = 31 * DAY  # the test looks from a month after setting things up


async def _setup(hass: HomeAssistant):
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    reg = er.async_get(hass)
    user = er.RegistryEntryDisabler.USER

    # switched off itself: newer versions derive from it that its entity is
    helper_entry = MockConfigEntry(
        domain="template", title="Tpl", disabled_by=ConfigEntryDisabler.USER
    )
    helper_entry.add_to_hass(hass)

    def add(domain: str, platform: str, key: str, disabled=None, config_entry=None) -> str:
        entity_id = reg.async_get_or_create(
            domain, platform, key, suggested_object_id=key, config_entry=config_entry
        ).entity_id
        if disabled is not None:
            reg.async_update_entity(entity_id, disabled_by=disabled)
        return entity_id

    ids = {
        "helper": add("input_boolean", "input_boolean", "trial", user),
        "auto_off": add("automation", "automation", "old_idea"),
        "auto_recent": add("automation", "automation", "holiday"),
        "auto_on": add("automation", "automation", "lights"),
        "script": add("script", "script", "unused_script", user),
        "scene_int": add("scene", "scene", "by_integration", er.RegistryEntryDisabler.INTEGRATION),
        "template": add(
            "sensor", "template", "tpl_helper", er.RegistryEntryDisabler.CONFIG_ENTRY, helper_entry
        ),
        # the same platform in YAML: not deleted on the helpers page
        "template_yaml": add("sensor", "template", "tpl_yaml", user),
        # a dead entity Storage Manager disabled: listed with the dead ones
        "ours": add("input_text", "input_text", "dead_text", user),
        "device": add("sensor", "hue", "lamp_power", user),
        "used": add("input_number", "input_number", "setpoint", user),
    }
    later = dt_util.utcnow() + timedelta(seconds=LATER)
    hass.states.async_set(
        ids["auto_off"],
        "off",
        {"last_triggered": (later - timedelta(days=40)).isoformat(), "friendly_name": "Old idea"},
    )
    hass.states.async_set(
        ids["auto_recent"], "off", {"last_triggered": (later - timedelta(days=5)).isoformat()}
    )
    hass.states.async_set(ids["auto_on"], "on", {"last_triggered": None})
    coordinator.store.data.disabled_dead[ids["ours"]] = dt_util.utcnow().isoformat()
    coordinator.store.data.analysis = {
        "generated_at": time.time(),
        "entities": {ids["auto_off"]: {"est_bytes": 3000}, ids["helper"]: {"est_bytes": 100}},
        "statistics": {ids["helper"]: {"est_bytes": 20}},
    }
    usage = {
        ids["used"]: EntityUsage(automations=["automation.heating"]),
        ids["helper"]: EntityUsage(inactive=[{"type": "automation", "id": "automation.old_idea"}]),
    }
    return coordinator, ids, usage


async def test_left_overs_are_listed(hass: HomeAssistant, hass_ws_client) -> None:
    """Only switched off by a person, long enough, unused, and not from an integration."""
    coordinator, ids, usage = await _setup(hass)
    now = time.time()
    with (
        patch.object(switched_off.time, "time", return_value=now + LATER),
        patch.object(coordinator.usage, "async_get", AsyncMock(side_effect=lambda w: usage)),
    ):
        listed = await coordinator.switched_off.async_list()
        by_id = {i["entity_id"]: i for i in listed["items"]}
        assert set(by_id) == {
            ids["helper"],
            ids["auto_off"],
            ids["script"],
            ids["template"],
        }
        assert by_id[ids["auto_off"]]["kind"] == "automation"
        assert by_id[ids["auto_off"]]["disabled"] is False
        assert by_id[ids["auto_off"]]["path"] == "/config/automation/edit/old_idea"
        assert by_id[ids["script"]]["path"] == "/config/script/edit/unused_script"
        assert by_id[ids["helper"]]["path"] == "/config/helpers"
        assert by_id[ids["template"]]["kind"] == "helper"
        assert by_id[ids["helper"]]["inactive"] == [
            {"type": "automation", "id": "automation.old_idea"}
        ]
        assert by_id[ids["helper"]]["bytes"] == 120
        assert listed["bytes"] == 3120
        assert listed["items"][0]["entity_id"] == ids["auto_off"]  # biggest first
        # where it is used cannot be read now: not offered
        usage[ids["script"]] = EntityUsage(implausible=True)
        again = await coordinator.switched_off.async_list()
        assert ids["script"] not in {i["entity_id"] for i in again["items"]}
        del usage[ids["script"]]

        # the overview counts them and recommends a look
        await coordinator.async_refresh()
        assert coordinator.data["switched_off"] == {"count": 4, "bytes": 3120}
        rec = next(r for r in coordinator.advice.recommendations() if r["id"] == "switched_off")
        assert rec == {
            "id": "switched_off",
            "bytes": 3120,
            "count": 4,
            "action": "navigate",
            "view": "database",
        }

        client = await hass_ws_client(hass)
        msg = await _ws(client, {"type": f"{DOMAIN}/switched_off"})
        assert len(msg["result"]["items"]) == 4

    # when it was first seen off is kept, also across restarts; turned on
    # again, it is forgotten
    assert set(coordinator.store.data.seen_off) == {ids["auto_off"], ids["auto_recent"]}
    stored = ManagerData.from_dict(coordinator.store.data.as_dict())
    assert stored.seen_off == coordinator.store.data.seen_off
    hass.states.async_set(ids["auto_recent"], "on")
    with patch.object(coordinator.usage, "async_get", AsyncMock(side_effect=lambda w: usage)):
        await coordinator.switched_off.async_list()
    assert set(coordinator.store.data.seen_off) == {ids["auto_off"]}


async def test_turned_off_today_is_not_old(hass: HomeAssistant) -> None:
    """An automation that last ran long ago but was turned off today waits 30 days."""
    coordinator, ids, usage = await _setup(hass)
    now = time.time()
    # never run and turned off: only when Storage Manager first saw it off counts
    never = (
        er.async_get(hass)
        .async_get_or_create(
            "automation", "automation", "never_ran", suggested_object_id="never_ran"
        )
        .entity_id
    )
    hass.states.async_set(never, "off", {"last_triggered": None})
    with patch.object(coordinator.usage, "async_get", AsyncMock(side_effect=lambda w: usage)):
        listed = await coordinator.switched_off.async_list()
    assert ids["auto_off"] not in [i["entity_id"] for i in listed["items"]]
    assert never not in [i["entity_id"] for i in listed["items"]]
    # the first sighting is saved, so a restart does not start the count again
    with (
        patch.object(coordinator.store, "schedule_save") as save,
        patch.object(coordinator.usage, "async_get", AsyncMock(side_effect=lambda w: usage)),
    ):
        hass.states.async_set(never, "on")
        await coordinator.switched_off.async_list()
        save.reset_mock()
        hass.states.async_set(never, "off", {"last_triggered": None})
        await coordinator.switched_off.async_list()
        save.assert_called()
    assert coordinator.store.data.seen_off[ids["auto_off"]] <= now


async def test_nothing_before_a_month(hass: HomeAssistant) -> None:
    """Switched off today: not a left-over yet."""
    coordinator, _ids, usage = await _setup(hass)
    with patch.object(coordinator.usage, "async_get", AsyncMock(side_effect=lambda w: usage)):
        assert await coordinator.switched_off.async_list() == {"items": [], "bytes": 0}


def test_editor_paths() -> None:
    """Scenes and automations without an id open their list."""
    from types import SimpleNamespace  # noqa: PLC0415

    def entry(entity_id: str, unique_id: str, platform: str) -> er.RegistryEntry:
        domain = entity_id.split(".", 1)[0]
        return SimpleNamespace(  # type: ignore[return-value]
            entity_id=entity_id, unique_id=unique_id, platform=platform, domain=domain
        )

    assert (
        switched_off.editor_path(entry("scene.x", "", "scene"), "scene")
        == "/config/scene/dashboard"
    )
    assert (
        switched_off.editor_path(entry("scene.y", "17", "scene"), "scene")
        == "/config/scene/edit/17"
    )
    assert switched_off.kind_of(entry("scene.y", "17", "scene")) == "scene"
    assert switched_off.kind_of(entry("automation.z", "1", "other")) is None


async def test_summary_is_cached_and_survives_errors(hass: HomeAssistant) -> None:
    """The overview's count is cached; a failure leaves it out."""
    coordinator, _ids, _usage = await _setup(hass)
    service = coordinator.switched_off
    with patch.object(service, "async_list", AsyncMock(side_effect=RuntimeError("x"))):
        assert await service.async_summary() is None
    with patch.object(
        service, "async_list", AsyncMock(return_value={"items": [{}], "bytes": 5})
    ) as listed:
        assert await service.async_summary() == {"count": 1, "bytes": 5}
        assert await service.async_summary() == {"count": 1, "bytes": 5}
        listed.assert_awaited_once()


async def test_energy_sensors_left_over(hass: HomeAssistant) -> None:
    """A sensor the Energy dashboard no longer makes is listed at once."""
    coordinator, _ids, usage = await _setup(hass)
    reg = er.async_get(hass)

    def energy(key: str) -> str:
        return reg.async_get_or_create("sensor", "energy", key, suggested_object_id=key).entity_id

    current = energy("grid_import_grid_cost")
    gone = energy("old_meter_grid_cost")
    restored = energy("gas_meter_gas_cost")
    power = energy("energy_power_grid_inverted_sensor_x")
    used = energy("water_meter_water_cost")
    disabled = energy("solar_grid_compensation")
    reg.async_update_entity(disabled, disabled_by=er.RegistryEntryDisabler.USER)
    hass.states.async_set(current, "1.5")
    # Home Assistant's placeholder for a registry entry nothing provides
    for entity_id in (gone, restored, power, used):
        hass.states.async_set(entity_id, "unavailable", {"restored": True})
    # enabled again: no state until the next restart, not left over
    again = energy("heat_pump_grid_cost")
    usage = {**usage, used: EntityUsage(automations=["automation.bill"])}
    mock_usage = AsyncMock(side_effect=lambda w: usage)

    def listed() -> dict:
        return {i["entity_id"]: i for i in result["items"]}

    with patch.object(coordinator.usage, "async_get", mock_usage):
        # before the energy sensors are set up, every one lacks its state
        result = await coordinator.switched_off.async_list()
        assert not listed()
        hass.config.components.add("energy.sensor")
        result = await coordinator.switched_off.async_list()
    assert set(listed()) == {gone, restored, power}
    assert again not in listed()
    item = listed()[gone]
    assert item["kind"] == "energy"
    assert item["left_over"] is True
    assert item["path"] == "/config/entities?domain=energy"
    # a person disabled it today: waits a month like everything else
    assert disabled not in listed()
    with (
        patch.object(switched_off.time, "time", return_value=time.time() + LATER),
        patch.object(coordinator.usage, "async_get", mock_usage),
    ):
        result = await coordinator.switched_off.async_list()
    assert listed()[disabled]["left_over"] is False
    assert listed()[disabled]["kind"] == "energy"
    # when it was first noticed stays, also while Home Assistant stops
    from homeassistant.core import CoreState  # noqa: PLC0415

    seen = coordinator.store.data.seen_off
    first = seen[gone]
    with patch.object(coordinator.usage, "async_get", mock_usage):
        await coordinator.switched_off.async_list()
        assert seen[gone] == first
        hass.set_state(CoreState.stopping)
        try:
            await coordinator.switched_off.async_list()
            assert seen[gone] == first
            # deleted meanwhile: forgotten even then
            reg.async_remove(power)
            await coordinator.switched_off.async_list()
            assert power not in seen
        finally:
            hass.set_state(CoreState.running)
        # made again: forgotten
        hass.states.async_set(gone, "0.2")
        result = await coordinator.switched_off.async_list()
        assert gone not in listed()
        assert gone not in seen
        # deleted in Home Assistant: forgotten, a new sensor of that name starts afresh
        reg.async_remove(restored)
        hass.states.async_remove(restored)
        await coordinator.switched_off.async_list()
    assert restored not in seen


async def test_energy_sensors_wait_for_home_assistant(hass: HomeAssistant) -> None:
    """While Home Assistant starts, nothing counts as left over."""
    from homeassistant.core import CoreState  # noqa: PLC0415

    coordinator, _ids, usage = await _setup(hass)
    entity_id = (
        er.async_get(hass)
        .async_get_or_create("sensor", "energy", "x_grid_cost", suggested_object_id="x_cost")
        .entity_id
    )
    hass.config.components.add("energy.sensor")
    # it has the placeholder: once running, it would be listed
    hass.states.async_set(entity_id, "unavailable", {"restored": True})
    hass.set_state(CoreState.starting)
    try:
        with patch.object(coordinator.usage, "async_get", AsyncMock(side_effect=lambda w: usage)):
            result = await coordinator.switched_off.async_list()
    finally:
        hass.set_state(CoreState.running)
    assert entity_id not in [i["entity_id"] for i in result["items"]]
    with patch.object(coordinator.usage, "async_get", AsyncMock(side_effect=lambda w: usage)):
        result = await coordinator.switched_off.async_list()
    assert entity_id in [i["entity_id"] for i in result["items"]]


async def test_energy_left_over_listed_once(hass: HomeAssistant) -> None:
    """A left-over energy sensor is not also a dead entity: one place, one remedy."""
    coordinator, _ids, usage = await _setup(hass)
    reg = er.async_get(hass)
    energy = reg.async_get_or_create(
        "sensor", "energy", "a_grid_cost", suggested_object_id="a_cost"
    ).entity_id
    other = reg.async_get_or_create(
        "sensor", "gone_platform", "b", suggested_object_id="b_gone"
    ).entity_id
    for entity_id in (energy, other):
        # placeholders for ten days: gone, not only late
        hass.states.async_set(
            entity_id, "unavailable", {"restored": True}, timestamp=time.time() - 10 * 86400
        )
    coordinator.setup_at = time.time() - 2 * 3600
    mock_usage = AsyncMock(side_effect=lambda w: usage)
    with (
        patch.object(coordinator.usage, "async_get", mock_usage),
        patch.object(database_mod, "async_last_values", AsyncMock(return_value={})),
    ):
        # energy not set up: Switched off cannot tell, so Dead entities lists it
        dead = {i["entity_id"] for i in (await coordinator.dead.async_list())["items"]}
        assert {energy, other} <= dead
        hass.config.components.add("energy.sensor")
        dead = {i["entity_id"] for i in (await coordinator.dead.async_list())["items"]}
        switched = {i["entity_id"] for i in (await coordinator.switched_off.async_list())["items"]}
    assert energy in switched
    assert energy not in dead
    # only the Energy dashboard's own sensors move over
    assert other in dead
    assert not coordinator.findings.energy_left_over(other)
