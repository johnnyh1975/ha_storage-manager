"""What "send less" leaves out, and what it saves."""

from __future__ import annotations

from homeassistant.core import State
import pytest

from custom_components.storage_manager import influx_filter, influx_sparse

DAY = 86400
POWER = State(
    "sensor.power",
    "5",
    {
        "friendly_name": "Power",
        "icon": "mdi:flash",
        "device_class": "power",
        "state_class": "measurement",
        "unit_of_measurement": "W",
    },
)
PLAIN = State("sensor.plain", "5", {"friendly_name": "Plain", "level": 3})


def test_lines_beside_the_users_own() -> None:
    """A single value of theirs is not repeated: Home Assistant would refuse the file."""
    assert influx_sparse.lines({})["precision"] == "ms"
    lines = influx_sparse.lines({"precision": "s", "ignore_attributes": ["icon"]})
    assert "precision" not in lines and "friendly_name" in lines["ignore_attributes"]
    # Home Assistant would wait for retries when it stops
    assert "max_retries" not in influx_sparse.lines({})


def test_expected_saving() -> None:
    """As measured with four attributes; what is not sent anyway saves nothing."""
    names, share = influx_sparse.expected([POWER], {"sensor.power": 1440}, {})
    assert names == ["friendly_name", "icon", "device_class", "state_class"]
    assert share == pytest.approx(0.63, abs=0.001)
    # with the entity as the name of the series, the unit goes along and stays
    assert influx_sparse.expected([POWER], {"sensor.power": 1}, {"measurement_attr": "entity_id"})[
        1
    ] == pytest.approx(4 * 0.4257 / (1 + 5 * 0.4257))
    names, share = influx_sparse.expected(
        [POWER],
        {"sensor.power": 1},
        {"ignore_attributes": "icon", "tags_attributes": ["friendly_name"]},
    )
    assert names == ["device_class", "state_class"]
    assert share == pytest.approx(2 * 0.4257 / (1 + 2 * 0.4257))
    # weighed by how much each writes
    both = influx_sparse.expected([POWER, PLAIN], {"sensor.plain": 10}, {})
    assert both[1] == pytest.approx(0.4257 / (1 + 2 * 0.4257)) and "icon" in both[0]
    assert influx_sparse.expected([POWER], {}, {})[1] is None


def test_a_year_at_this_rate() -> None:
    """Less the share that stays away; what is not known stays unknown, and 0 is a figure."""
    assert influx_sparse.a_year(1000) == 365_000
    assert influx_sparse.a_year(1000, 0.25) == pytest.approx(273_750)
    assert influx_sparse.a_year(0) == 0
    assert influx_sparse.a_year(None) is None
    assert influx_sparse.a_year(1000, None) is None


def test_growth_needs_a_whole_week() -> None:
    """InfluxDB packs by the week: less than one says nothing, and only what is steady counts."""
    samples = [[d * DAY, 1000.0 + 50 * d] for d in range(9)]
    assert influx_sparse.growth(samples, 0) == pytest.approx(50)
    assert influx_sparse.growth(samples, 2 * DAY) is None
    assert influx_sparse.growth(samples, 99 * DAY) is None
    assert influx_sparse.growth([[0, 1000.0], [8 * DAY, 400.0]], 0) is None


def test_expected_with_lines_for_single_entities() -> None:
    """What the user keeps back for an entity already saves nothing more."""
    own = {
        "measurement_attr": "domain__device_class",
        "component_config": {"sensor.power": {"ignore_attributes": ["friendly_name", "icon"]}},
    }
    names, _share = influx_sparse.expected([POWER], {"sensor.power": 1}, own)
    assert names == ["state_class"]


@pytest.mark.parametrize("theirs", ["icon", ["icon"]])
def test_a_single_value_of_theirs_does_not_fit_a_list(theirs: str | list[str]) -> None:
    """Home Assistant would drop the user's package, with the filter in it."""
    fits = influx_filter.fits({"ignore_attributes": theirs}, influx_sparse.lines({}))
    assert fits is isinstance(theirs, list)
    assert not influx_filter.fits({"exclude": {"entities": "a.b"}}, {"exclude": {"entities": []}})
    assert not influx_filter.fits({"exclude": None}, {"exclude": {"entities": []}})
