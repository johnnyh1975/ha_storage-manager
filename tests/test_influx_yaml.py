"""The user's own influxdb: lines, in the ways people write them."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.storage_manager import influx_filter, influx_yaml

from .conftest import setup_entry

PRESENT = ["sensor.power", "sensor.power_max", "sensor.wifi", "climate.bath", "sun.sun"]

TYPICAL = """
influxdb:
  host: 192.0.2.10
  port: 8086
  database: homeassistant
  username: ha_writer
  password: !secret influx_password
  max_retries: 3
  default_measurement: state
  measurement_attr: entity_id
  include:
    domains: [sensor, climate]
    entities: sensor.sold_last_year
  exclude:
    entity_globs: "sensor.*_max"
    entities:
      - sensor.wifi
  tags:
    source: HA
  tags_attributes: [friendly_name]
  ignore_attributes: [icon]
  component_config:
    sensor.power:
      override_measurement: power
"""


def _read(tmp_path: Path, **files: str) -> tuple[dict[str, Any] | None, bool]:
    for name, content in files.items():
        file = tmp_path / f"{name.replace('__', '/')}.yaml"
        file.parent.mkdir(exist_ok=True)
        file.write_text(content)
    return influx_filter.read_yaml(str(tmp_path))


def _meaning(own: dict[str, Any]) -> dict[str, Any]:
    return influx_yaml.meaning(own, PRESENT, PRESENT)


def test_a_typical_setup(tmp_path: Path) -> None:
    """Everything Home Assistant reads there, counted with its own filter."""
    own, filtered = _read(
        tmp_path, configuration=TYPICAL, secrets="influx_password: only-for-this-test\n"
    )
    assert own is not None and filtered and influx_yaml.names_connection(own)
    said = _meaning(own)
    assert said == {
        "table_else": "state",
        "precision": None,
        "filter": {
            "include": {
                "domains": ["sensor", "climate"],
                "entity_globs": [],
                "entities": ["sensor.sold_last_year"],
            },
            "exclude": {
                "domains": [],
                "entity_globs": ["sensor.*_max"],
                "entities": ["sensor.wifi"],
            },
        },
        "total": 5,
        "sent": 2,
        "gone": ["sensor.sold_last_year"],
        "table": "entity",
        "table_name": None,
        "exceptions": 1,
        "tags": 2,
        "ignored_attributes": 1,
        "retries": 3,
    }
    assert "only-for-this-test" not in str(said) and "ha_writer" not in str(said)


def test_an_include_and_packages(tmp_path: Path) -> None:
    """In a file of its own, and packages add up as in Home Assistant."""
    own, filtered = _read(
        tmp_path,
        configuration=(
            "homeassistant:\n  packages: !include_dir_named packages\n"
            "influxdb: !include influx.yaml\n"
        ),
        influx="host: h\ninclude:\n  domains: [climate]\n",
        packages__energy="influxdb:\n  include:\n    entities: [sensor.power]\n",
        packages__more="influxdb:\n  host: second\n  include:\n    domains: sun\n",
    )
    assert own == {
        "host": "h",
        "include": {"domains": ["climate", "sun"], "entities": ["sensor.power"]},
    }
    assert filtered and _meaning(own)["sent"] == 3


@pytest.mark.parametrize("lines", ["influxdb:\n", "influxdb:\n  include:\n    entities: []\n"])
def test_nothing_is_left_out(tmp_path: Path, lines: str) -> None:
    """No line, or an empty list: Home Assistant sends everything."""
    own, filtered = _read(tmp_path, configuration=lines)
    assert own is not None and not filtered and not influx_yaml.names_connection(own)
    said = _meaning(own)
    assert (said["sent"], said["total"], said["table"], said["retries"]) == (5, 5, "unit", 0)


def test_other_names_and_a_wrong_filter() -> None:
    """One table for all; a filter Home Assistant refuses is not counted."""
    said = _meaning({"override_measurement": "ha", "measurement_attr": "entity_id"})
    assert (said["table"], said["table_name"]) == ("one", "ha")
    assert _meaning({"measurement_attr": "domain__device_class"})["table"] == "kind"
    said = _meaning({"include": {"entities": ["not an entity"]}})
    assert (said["filter"], said["sent"], said["gone"]) == (None, None, [])
    # while Home Assistant starts, nothing counts as gone
    own = {"include": {"entities": ["sensor.later"]}}
    assert influx_yaml.meaning(own, PRESENT, None)["gone"] == []


@pytest.mark.usefixtures("socket_enabled", "prepared_hass")
async def test_in_the_status(hass: HomeAssistant) -> None:
    """The panel hears whether the lines for the connection still count."""
    c = (await setup_entry(hass)).runtime_data
    file = Path(hass.config.config_dir) / "configuration.yaml"

    async def status() -> dict[str, Any]:
        return await c.async_influx_status()

    said = await status()
    assert (said["connected"], said["yaml"]) == (False, None)
    file.write_text("influxdb: [\n")
    assert (await status())["yaml"] == {"readable": False}
    file.write_text("influxdb:\n  host: 127.0.0.1\n  port: 1\n  include:\n    domains: [sun]\n")
    said = await status()
    assert said["connected"] and said["yaml"]["connection"] == "used"
    entry = MockConfigEntry(
        domain="influxdb",
        data={"api_version": "1", "host": "127.0.0.1", "port": 1, "database": "home_assistant"},
    )
    entry.add_to_hass(hass)
    said = await status()
    assert (said["yaml"]["connection"], said["sending"]) == ("taken_over", False)
    file.write_text("influxdb:\n  host: 127.0.0.1\n  port: 2\n")
    assert (await status())["yaml"]["connection"] == "other"
    file.write_text("influxdb:\n  max_retries: 2\n")
    assert (await status())["yaml"]["connection"] is None


@pytest.mark.usefixtures("prepared_hass")
@pytest.mark.parametrize("dialog", [True, False])
async def test_lines_without_an_address(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, dialog: bool
) -> None:
    """Before 2026.3 they mean InfluxDB on the same machine; since then they are only a filter."""

    class Integration:
        config_flow = dialog

    async def integration(*_: Any) -> Any:
        return Integration

    c = (await setup_entry(hass)).runtime_data
    monkeypatch.setattr(
        "custom_components.storage_manager.influx.async_get_integration", integration
    )
    (Path(hass.config.config_dir) / "configuration.yaml").write_text(
        "influxdb:\n  include:\n    domains: [sun]\n"
    )
    connection, _ = await c.influx._async_connection()
    assert (connection is None) is dialog
    assert dialog or (connection.url, connection.database) == (
        "http://localhost:8086",
        "home_assistant",
    )


@pytest.mark.usefixtures("socket_enabled", "prepared_hass")
@pytest.mark.parametrize(("dialog", "said"), [(False, "no_address"), (True, None)])
async def test_version_2_without_an_address(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, dialog: bool, said: str | None
) -> None:
    """The token goes nowhere; where only the lines count, the panel asks for the address."""

    class Integration:
        config_flow = dialog

    async def integration(*_: Any) -> Any:
        return Integration

    c = (await setup_entry(hass)).runtime_data
    monkeypatch.setattr(
        "custom_components.storage_manager.influx.async_get_integration", integration
    )
    (Path(hass.config.config_dir) / "configuration.yaml").write_text(
        "influxdb:\n  api_version: 2\n  token: example\n  organization: o\n"
    )
    status = await c.async_influx_status()
    assert (status["connected"], status["server"]) == (False, None)
    assert status["yaml"]["connection"] == said
    assert c.influx._connection_now() is None
    # with an entry of Home Assistant's, which holds the address, nothing is missing
    MockConfigEntry(
        domain="influxdb",
        data={"api_version": "2", "url": "http://127.0.0.1:1", "token": "t", "bucket": "b"},
    ).add_to_hass(hass)
    status = await c.async_influx_status()
    assert (status["connected"], status["yaml"]["connection"]) == (True, None)
