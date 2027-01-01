"""Lean template copies: the YAML and setting them up directly."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
import pytest
import yaml

from custom_components.storage_manager import (
    recorder_config,
    template_builder,
)
from custom_components.storage_manager import (
    store as store_mod,
)
from custom_components.storage_manager.const import DOMAIN, PACKAGE_FILE
from custom_components.storage_manager.usage import EntityUsage

from .conftest import setup_entry
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("prepared_hass")


PACKAGES_YAML = "homeassistant:\n  packages: !include_dir_named packages\n"


def _packages(hass: HomeAssistant) -> Path:
    (Path(hass.config.config_dir) / "configuration.yaml").write_text(
        PACKAGES_YAML, encoding="utf-8"
    )
    return Path(hass.config.config_dir) / "packages" / PACKAGE_FILE


def _template_reload(hass: HomeAssistant, coordinator, *, create: bool = True) -> list[ServiceCall]:
    """A template reload that registers the copies in the package, as Home Assistant does."""
    calls: list[ServiceCall] = []

    async def _reload(call: ServiceCall) -> None:
        calls.append(call)
        if not create:
            return
        registry = er.async_get(hass)
        for block in coordinator.recorder_settings.desired_block().get("template") or []:
            for kind, entities in block.items():
                for entity in entities:
                    registry.async_get_or_create(kind, "template", entity["unique_id"])

    hass.services.async_register("template", "reload", _reload)
    return calls


def _weather(hass: HomeAssistant) -> None:
    hass.states.async_set(
        "sensor.weather",
        "3",
        {
            "friendly_name": "Weather",
            "forecast": [1, 2, 3],
            "humidity": 50,
            "unit_of_measurement": "°C",
        },
    )


def test_template_sensor() -> None:
    """State, unit and classes are carried over; attributes get their own sensor."""
    out = template_builder.build(
        "sensor.weather_home",
        name="Wetter Küche",
        attributes={
            "unit_of_measurement": "°C",
            "device_class": "temperature",
            "state_class": "measurement",
            "forecast": [1, 2],
        },
        extra=["forecast", "it's"],
        language="de-DE",
    )
    body = yaml.safe_load(out["yaml"])
    sensors = body["template"][0]["sensor"]
    main = sensors[0]
    assert main["name"] == "Wetter Küche (Verlauf)"
    assert main["unique_id"] == "storage_manager_weather_home_state"
    assert main["state"] == "{{ states('sensor.weather_home') }}"
    assert main["availability"] == "{{ has_value('sensor.weather_home') }}"
    assert (main["unit_of_measurement"], main["device_class"], main["state_class"]) == (
        "°C",
        "temperature",
        "measurement",
    )
    assert sensors[1]["state"] == "{{ state_attr('sensor.weather_home', 'forecast') }}"
    assert "\\'" in sensors[2]["state"]  # the quote inside the name is escaped
    assert out["entity_ids"][0] == "sensor.wetter_kuche_verlauf"
    assert out["entity_ids"][1] == "sensor.wetter_kuche_forecast"


def test_template_binary() -> None:
    """On/off domains become a binary sensor; English names by default."""
    out = template_builder.build(
        "binary_sensor.door",
        name="Door",
        attributes={"device_class": "door", "last_seen": "x"},
        extra=[],
        language="fr",
    )
    body = yaml.safe_load(out["yaml"])
    assert list(body["template"][0]) == ["binary_sensor"]
    main = body["template"][0]["binary_sensor"][0]
    assert main["state"] == "{{ is_state('binary_sensor.door', 'on') }}"
    assert main["device_class"] == "door"
    assert out["entity_ids"] == ["binary_sensor.door_history"]
    switch = template_builder.build(
        "switch.pump",
        name="Pump",
        attributes={"device_class": "outlet"},
        extra=["power"],
        language="en",
    )
    body = yaml.safe_load(switch["yaml"])
    # the attribute sensor comes first, the switch copy has no device class
    assert list(body["template"][0]) == ["sensor"]
    assert "device_class" not in body["template"][1]["binary_sensor"][0]


async def test_attribute_template(hass: HomeAssistant, hass_ws_client) -> None:
    """The template lists what reads the history; errors for unknown input."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    hass.states.async_set(
        "sensor.weather",
        "3",
        {"friendly_name": "Weather", "forecast": [1], "unit_of_measurement": "°C"},
    )
    hass.states.async_set("sensor.weather_history", "1")
    usage = {
        "sensor.weather": EntityUsage(
            automations=["automation.a"],
            dashboards=[{"dashboard": "Home", "card": "history-graph", "days": 2}],
            statistics_cards=["Energy"],
            helpers=[
                {"title": "Avg", "domain": "statistics"},
                {"title": "Group", "domain": "group"},
            ],
            energy=True,
        )
    }
    with patch.object(coordinator.usage, "async_get", AsyncMock(return_value=usage)):
        result = await coordinator.entity_list.async_attribute_template(
            "sensor.weather", ["forecast"]
        )
        assert [s["type"] for s in result["switch"]] == [
            "dashboard",
            "statistics_card",
            "helper",
            "energy",
        ]
        assert result["taken"] == ["sensor.weather_history"]
        assert result["packages"] is False
        with pytest.raises(HomeAssistantError):
            await coordinator.entity_list.async_attribute_template("sensor.nope", [])
        with pytest.raises(HomeAssistantError):
            await coordinator.entity_list.async_attribute_template("sensor.weather", ["missing"])
        client = await hass_ws_client(hass)
        msg = await _ws(
            client,
            {
                "type": f"{DOMAIN}/attribute_template",
                "entity_id": "sensor.weather",
                "language": "de",
            },
        )
    assert msg["success"]
    assert "(Verlauf)" in msg["result"]["yaml"]
    assert "template" in yaml.safe_load(msg["result"]["yaml"])
    with patch.object(coordinator.usage, "async_get", AsyncMock(return_value={})):
        result = await coordinator.entity_list.async_attribute_template("sensor.weather", [])
    assert result["switch"] == []


async def test_lean_template_set_up_and_removed(hass: HomeAssistant, hass_ws_client) -> None:
    """The copy lands in the package file with unique ids; the original is no longer recorded."""
    package = _packages(hass)
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    _weather(hass)
    reloads = _template_reload(hass, coordinator)
    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": f"{DOMAIN}/lean_template_setup",
            "entity_id": "sensor.weather",
            "attributes": ["humidity"],
            "language": "en",
        }
    )
    msg = await client.receive_json()
    assert msg["success"], msg
    result = msg["result"]
    assert result["entity_ids"] == ["sensor.weather_history", "sensor.weather_humidity"]
    assert result["reloaded"] is True and len(reloads) == 1
    assert result["restart_required"] is True

    written = yaml.safe_load(package.read_text(encoding="utf-8"))
    assert written["recorder"]["exclude"]["entities"] == ["sensor.weather"]
    sensors = written["template"][0]["sensor"]
    assert [s["unique_id"] for s in sensors] == [
        "storage_manager_weather_state",
        "storage_manager_weather_humidity",
    ]
    assert sensors[0]["state"] == "{{ states('sensor.weather') }}"
    assert "sensor.weather" in coordinator.store.data.excluded
    assert coordinator.data["lean_templates"]["sensor.weather"]["attributes"] == ["humidity"]
    # the file reads back with the copies; a template alone never asks for a restart
    block = recorder_config.read_package(coordinator.packages)
    assert block[recorder_config.TEMPLATE_KEY] == written["template"]
    assert "template" not in " ".join(recorder_config.block_items(block))
    assert coordinator.store.data.history[-1]["action"] == "lean_template"

    with pytest.raises(HomeAssistantError, match="template_exists"):
        await coordinator.lean_templates.async_setup("sensor.weather", [])

    await client.send_json(
        {"id": 2, "type": f"{DOMAIN}/lean_template_remove", "entity_id": "sensor.weather"}
    )
    msg = await client.receive_json()
    assert msg["success"], msg
    assert msg["result"]["restart_required"] is True
    assert msg["result"]["packages_missing"] is False
    assert len(reloads) == 2
    assert "sensor.weather" not in coordinator.store.data.excluded
    assert coordinator.store.data.lean_templates == {}
    assert not package.exists(), "nothing left to write: the package file goes"
    with pytest.raises(HomeAssistantError, match="template_unknown"):
        await coordinator.lean_templates.async_remove("sensor.weather")


async def test_lean_template_keeps_an_earlier_exclusion(hass: HomeAssistant) -> None:
    """An original excluded before stays excluded when the copy is removed; no reload without template."""
    _packages(hass)
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    _weather(hass)
    coordinator.store.data.excluded = ["sensor.weather"]
    result = await coordinator.lean_templates.async_setup("sensor.weather", [])
    assert result["restart_required"] is False
    assert result["reloaded"] is False, "template integration not loaded: restart"
    removed = await coordinator.lean_templates.async_remove("sensor.weather")
    assert removed["restart_required"] is False
    assert coordinator.store.data.excluded == ["sensor.weather"]


async def test_lean_template_refusals(hass: HomeAssistant) -> None:
    """No packages, unknown entities and clashing unique ids are refused."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    _weather(hass)
    with pytest.raises(HomeAssistantError, match="packages_missing"):
        await coordinator.lean_templates.async_setup("sensor.weather", [])
    _packages(hass)
    await hass.config_entries.async_reload(entry.entry_id)
    coordinator = entry.runtime_data
    with pytest.raises(HomeAssistantError, match="Unknown entity"):
        await coordinator.lean_templates.async_setup("sensor.nothing", [])
    # another copy already uses the same unique id
    blocks = template_builder.build(
        "sensor.weather", name="Weather", attributes={}, extra=[], language="en"
    )["blocks"]
    coordinator.store.data.lean_templates["sensor.other"] = {"blocks": blocks, "entity_ids": []}
    with pytest.raises(HomeAssistantError, match="template_exists"):
        await coordinator.lean_templates.async_setup("sensor.weather", [])


async def test_lean_template_reload_failure(hass: HomeAssistant) -> None:
    """A failing reload is reported as not reloaded, the copy stays written."""
    _packages(hass)
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    _weather(hass)

    async def _fail(call: ServiceCall) -> None:
        raise HomeAssistantError("bad yaml")

    hass.services.async_register("template", "reload", _fail)
    result = await coordinator.lean_templates.async_setup("sensor.weather", [])
    assert result["reloaded"] is False
    assert "sensor.weather" in coordinator.store.data.lean_templates


def test_lean_templates_in_store_and_package() -> None:
    """Stored copies survive a save; the package renders them under template."""
    blocks = template_builder.build(
        "sensor.weather", name="Weather", attributes={}, extra=[], language="en"
    )["blocks"]
    data = store_mod.ManagerData.from_dict(
        {"lean_templates": {"sensor.weather": {"blocks": blocks}, "sensor.bad": {"blocks": "x"}}}
    )
    assert list(data.lean_templates) == ["sensor.weather"]
    assert store_mod.ManagerData.from_dict(data.as_dict()).lean_templates == data.lean_templates
    assert store_mod.ManagerData.from_dict({"lean_templates": []}).lean_templates == {}
    block = recorder_config.build_block([], {}, {}, None, blocks)
    text = recorder_config.render_package(block, "include_dir_merge_named")
    parsed = yaml.safe_load(text)
    assert parsed["storage_manager"]["template"] == blocks
    assert "recorder" not in parsed["storage_manager"]
    assert template_builder.unique_ids(blocks) == ["storage_manager_weather_state"]


async def test_lean_template_refused_by_home_assistant_is_taken_back(hass: HomeAssistant) -> None:
    """When the reload creates no entity, the copy and the exclusion are taken back."""
    package = _packages(hass)
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    _weather(hass)
    calls = _template_reload(hass, coordinator, create=False)
    with pytest.raises(HomeAssistantError, match="template_invalid"):
        await coordinator.lean_templates.async_setup("sensor.weather", [])
    assert len(calls) == 2, "reloaded again without the copy"
    assert coordinator.store.data.lean_templates == {}
    assert "sensor.weather" not in coordinator.store.data.excluded
    assert not package.exists()


async def test_lean_template_refused_with_an_include_list(hass: HomeAssistant) -> None:
    """With recorder include, an exclusion has no effect: no copy is set up."""
    _packages(hass)
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    _weather(hass)
    coordinator.yaml_filters = {"uses_include": True}
    with pytest.raises(HomeAssistantError, match="include_in_use"):
        await coordinator.lean_templates.async_setup("sensor.weather", [])


def test_template_classes_template_entities_accept() -> None:
    """Device and state classes a template sensor rejects are left out."""
    tv = template_builder.build(
        "media_player.tv",
        name="TV",
        attributes={"device_class": "tv", "state_class": "nonsense", "unit_of_measurement": "W"},
        extra=[],
        language="en",
    )["blocks"][0]["sensor"][0]
    assert "device_class" not in tv and "state_class" not in tv
    assert tv["unit_of_measurement"] == "W"
    power = template_builder.build(
        "sensor.power",
        name="Power",
        attributes={"device_class": "power", "state_class": "measurement"},
        extra=[],
        language="en",
    )["blocks"][0]["sensor"][0]
    assert power["device_class"] == "power" and power["state_class"] == "measurement"
    door = template_builder.build(
        "binary_sensor.door",
        name="Door",
        attributes={"device_class": "garage"},
        extra=[],
        language="en",
    )["blocks"][0]["binary_sensor"][0]
    assert "device_class" not in door


def test_template_copies_are_read_back() -> None:
    """Blocks in a package are grouped by their original again; foreign entities stay out."""
    weather = template_builder.build(
        "sensor.we'ird", name="W", attributes={}, extra=["a'b"], language="en"
    )["blocks"]
    door = template_builder.build(
        "binary_sensor.door", name="Door", attributes={}, extra=["battery"], language="en"
    )["blocks"]
    foreign = [{"sensor": [{"name": "Own", "state": "1"}, {"unique_id": "storage_manager_x"}]}, "x"]
    found = template_builder.parse([*weather, *door, *foreign])
    assert set(found) == {"sensor.we'ird", "binary_sensor.door"}
    assert found["sensor.we'ird"]["blocks"] == weather
    assert found["sensor.we'ird"]["attributes"] == ["a'b"]
    assert found["binary_sensor.door"]["entity_ids"] == [
        "sensor.door_battery",
        "binary_sensor.door_history",
    ]


async def test_lost_store_adopts_the_copies(hass: HomeAssistant) -> None:
    """A package with copies but no store: the copies are taken over, not dropped."""
    package = _packages(hass)
    blocks = template_builder.build(
        "sensor.weather", name="Weather", attributes={}, extra=[], language="en"
    )["blocks"]
    block = recorder_config.build_block(["sensor.weather"], {}, {}, None, blocks)
    package.parent.mkdir(parents=True, exist_ok=True)
    package.write_text(recorder_config.render_package(block, "include_dir_named"), encoding="utf-8")
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    adopted = coordinator.store.data.lean_templates["sensor.weather"]
    assert adopted["blocks"] == blocks and adopted["excluded_by_us"] is True
    # the next write keeps them
    await coordinator.recorder_settings.async_apply(settings={})
    assert yaml.safe_load(package.read_text(encoding="utf-8"))["template"] == blocks
