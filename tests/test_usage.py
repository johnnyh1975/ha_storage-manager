"""Where entities are used: automations, scripts, helpers, dashboards, energy, YAML."""

from __future__ import annotations

from pathlib import Path
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
)
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.storage_manager import database as database_mod
from custom_components.storage_manager import (
    entity_list,
    outside_usage,
    usage,
)
from custom_components.storage_manager.const import DOMAIN, ISSUE_USAGE_DROPPED, NOTICE_SECONDS
from custom_components.storage_manager.entity_list import _group
from custom_components.storage_manager.store import ManagerData
from custom_components.storage_manager.usage import (
    CONFIRM_SECONDS,
    EntityUsage,
    check_plausible,
)

from .conftest import setup_entry


def test_span_and_dashboard_parsing() -> None:
    """Card spans in hours, days and weeks; nested cards are found."""
    assert usage.span_hours("7d", 24) == 168
    assert usage.span_hours("48h", 24) == 48
    assert usage.span_hours("1w", 24) == 168
    assert usage.span_hours(None, 24) == 24
    assert usage.span_hours(12, 24) == 12
    # set but not readable: the card may show any length, so it protects from every rule
    assert usage.span_hours("garbage", 24) == usage.UNKNOWN_SPAN_HOURS
    config = {
        "views": [
            {
                "sections": [
                    {
                        "cards": [
                            {
                                "type": "vertical-stack",
                                "cards": [
                                    {
                                        "type": "history-graph",
                                        "hours_to_show": 72,
                                        "entities": ["sensor.a", {"entity": "sensor.b"}],
                                    },
                                    {
                                        "type": "custom:apexcharts-card",
                                        "graph_span": "7d",
                                        "series": [],
                                        "entity": "sensor.a",
                                    },
                                ],
                            },
                            {"type": "entities", "entities": ["sensor.c"]},
                            {"type": "map", "entities": ["device_tracker.p"]},
                            {"type": "sensor", "entity": "not an entity"},
                        ]
                    }
                ]
            }
        ]
    }
    needs = usage.dashboard_requirements(config, "Home")
    assert needs["sensor.a"]["days"] == 7
    assert needs["sensor.b"]["days"] == 3
    assert "sensor.c" not in needs and "device_tracker.p" not in needs
    assert usage.EntityUsage().as_dict()["min_days"] == 0


async def test_collect_usage(prepared_hass: HomeAssistant) -> None:
    """Automations, scripts, helpers, dashboards and energy are detected."""
    hass = prepared_hass
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "id": "a1",
                "alias": "Warm",
                "triggers": [{"trigger": "state", "entity_id": "sensor.t"}],
                "actions": [],
            }
        },
    )
    assert await async_setup_component(
        hass,
        "script",
        {
            "script": {
                "s1": {
                    "sequence": [
                        {
                            "action": "homeassistant.update_entity",
                            "target": {"entity_id": "sensor.t"},
                        }
                    ]
                }
            }
        },
    )
    MockConfigEntry(
        domain="statistics", title="Mean", options={"entity_id": "sensor.lux", "name": "Mean"}
    ).add_to_hass(hass)
    assert await async_setup_component(hass, "lovelace", {})
    from homeassistant.components.lovelace.const import LOVELACE_DATA

    await (
        hass.data[LOVELACE_DATA]
        .dashboards[None]
        .async_save(
            {
                "title": "Home",
                "views": [
                    {
                        "cards": [
                            {
                                "type": "history-graph",
                                "hours_to_show": 120,
                                "entities": ["sensor.t"],
                            }
                        ]
                    }
                ],
            }
        )
    )
    assert await async_setup_component(hass, "energy", {})
    from homeassistant.components.energy import data as energy_data

    manager = await energy_data.async_get_manager(hass)
    grid = {
        "type": "grid",
        "stat_energy_from": "sensor.grid",
        "stat_energy_to": None,
        "stat_cost": None,
        "stat_compensation": None,
        "entity_energy_price": None,
        "number_energy_price": None,
        "entity_energy_price_export": None,
        "number_energy_price_export": None,
        "cost_adjustment_day": 0,
    }
    if convert := getattr(energy_data, "source_from_legacy", None):
        # since 2027.1 a source says its resource too, and the keys are shorter
        await manager.async_update({"sources": [convert(grid)], "devices": []})
    else:
        await manager.async_update({"energy_sources": [grid], "device_consumption": []})
    assert await usage.async_energy_roles(hass) == {"sensor.grid": "grid"}
    await hass.async_block_till_done()
    # the cost sensor the energy integration creates for the grid source
    from homeassistant.helpers import entity_registry as er

    er.async_get(hass).async_get_or_create(
        "sensor", "energy", "grid_cost", suggested_object_id="grid_cost"
    )
    result = await usage.async_collect(
        hass, ["sensor.t", "sensor.lux", "sensor.grid", "sensor.grid_cost", "sensor.none"]
    )
    assert result["sensor.grid_cost"].energy is True
    assert result["sensor.t"].automations == ["automation.warm"]
    assert result["sensor.t"].scripts == ["script.s1"]
    assert result["sensor.t"].min_days == 5
    assert result["sensor.lux"].history_readers[0]["domain"] == "statistics"
    assert result["sensor.grid"].energy is True
    assert result["sensor.none"].as_dict()["automations"] == []


async def test_collect_usage_without_components(hass: HomeAssistant, tmp_path: Path) -> None:
    """Without lovelace/energy/automation everything is simply empty."""
    result = await usage.async_collect(hass, ["sensor.x"])
    assert result["sensor.x"].as_dict()["min_days"] == 0


@pytest.mark.usefixtures("prepared_hass")
async def test_entity_rows_with_registry(hass: HomeAssistant) -> None:
    """Names, areas and devices come from the registries."""
    entry = await setup_entry(hass)
    area = ar.async_get(hass).async_create("Kitchen")
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("test", "1")}, name="Plug"
    )
    dr.async_get(hass).async_update_device(device.id, area_id=area.id)
    reg = er.async_get(hass).async_get_or_create(
        "sensor", "test", "power", device_id=device.id, original_name="Power"
    )
    hass.states.async_set(reg.entity_id, "5")
    rows = {
        r["entity_id"]: r
        for r in (await entry.runtime_data.entity_list.async_entity_rows())["rows"]
    }
    row = rows[reg.entity_id]
    assert row["name"] == "Power"
    assert row["area"] == "Kitchen"
    assert row["device"] == "Plug"
    assert row["orphan"] is False


@pytest.mark.usefixtures("prepared_hass")
def test_scan_yaml(tmp_path: Path) -> None:
    """Literal ids, domain-wide templates and skipped files and folders."""
    (tmp_path / "packages").mkdir()
    (tmp_path / "packages" / "heating.yaml").write_text(
        "sensor:\n"
        "  - platform: template\n"
        "    sensors:\n"
        "      avg:\n"
        "        value_template: \"{{ states('sensor.kitchen_temp') }}\"\n"
        "# sensor.commented_out\n"
        '      all: "{{ states.sensor | count }}"\n'
        "      any: \"{{ expand('group.x') | count }}\"\n"
    )
    (tmp_path / "packages" / "storage_manager.yaml").write_text("exclude: sensor.kitchen_temp\n")
    (tmp_path / "scenes.yaml").write_text("- entities:\n    light.desk: on\n")
    (tmp_path / "automations.yaml").write_text("- trigger: sensor.kitchen_temp\n")
    (tmp_path / "secrets.yaml").write_text("x: sensor.kitchen_temp\n")
    (tmp_path / "custom_components").mkdir()
    (tmp_path / "custom_components" / "x.yaml").write_text("sensor.kitchen_temp\n")
    (tmp_path / ".storage").mkdir()
    (tmp_path / ".storage" / "y.yaml").write_text("sensor.kitchen_temp\n")
    (tmp_path / "big.yaml").write_text("sensor.kitchen_temp " * 50)
    wanted = {"sensor.kitchen_temp", "light.desk", "sensor.commented_out"}
    with patch.object(usage, "YAML_MAX_BYTES", 500):
        refs, dynamic = usage.scan_yaml(str(tmp_path), wanted)
    assert refs["sensor.kitchen_temp"] == [{"file": "packages/heating.yaml", "line": 5}]
    assert refs["light.desk"] == [{"file": "scenes.yaml", "line": 2}]
    assert "sensor.commented_out" not in refs
    assert dynamic == {"sensor": ["packages/heating.yaml"], "*": ["packages/heating.yaml"]}
    with patch.object(usage, "YAML_MAX_FILES", 0):
        assert usage.scan_yaml(str(tmp_path), wanted) == ({}, {})


@pytest.mark.usefixtures("prepared_hass")
def test_dashboard_statistics() -> None:
    """Statistics cards need long-term statistics, not state history."""
    config = {
        "views": [
            {
                "cards": [
                    {
                        "type": "statistics-graph",
                        "entities": ["sensor.power", {"entity": "sensor.gas"}],
                    },
                    {"type": "statistic", "entity": "sensor.water"},
                    {"type": "entities", "entities": ["sensor.other"]},
                ]
            }
        ]
    }
    assert usage.dashboard_statistics(config, "Home") == {
        "sensor.power",
        "sensor.gas",
        "sensor.water",
    }


@pytest.mark.usefixtures("prepared_hass")
async def test_yaml_history_readers(hass: HomeAssistant) -> None:
    """YAML statistics, history_stats and filter sensors protect their source."""
    stats = SimpleNamespace(entity_id="sensor.avg", _source_entity_id="sensor.temp")
    hist = SimpleNamespace(
        entity_id="sensor.on_time",
        coordinator=SimpleNamespace(_history_stats=SimpleNamespace(entity_id="switch.pump")),
    )
    filt = SimpleNamespace(entity_id="sensor.smooth", _entity="sensor.noisy")
    broken = SimpleNamespace(entity_id="sensor.odd")

    def platforms(_hass, name):
        entities = {
            "statistics": [stats, broken],
            "history_stats": [hist],
            "filter": [filt],
        }[name]
        ui = SimpleNamespace(config_entry=object(), entities={"sensor.ui": stats})
        return [SimpleNamespace(config_entry=None, entities={e.entity_id: e for e in entities}), ui]

    with patch("homeassistant.helpers.entity_platform.async_get_platforms", side_effect=platforms):
        found = usage.yaml_history_readers(hass)
    assert found == {
        "sensor.temp": [{"domain": "statistics", "title": "sensor.avg"}],
        "switch.pump": [{"domain": "history_stats", "title": "sensor.on_time"}],
        "sensor.noisy": [{"domain": "filter", "title": "sensor.smooth"}],
    }

    with (
        patch.object(usage, "yaml_history_readers", return_value=found),
        patch.object(
            usage,
            "scan_yaml",
            return_value=(
                {"sensor.temp": [{"file": "a.yaml", "line": 3}]},
                {"sensor": ["b.yaml"], "*": ["c.yaml"]},
            ),
        ),
    ):
        collected = await usage.async_collect(hass, ["sensor.temp", "switch.pump"])
    temp = collected["sensor.temp"]
    assert temp.history_readers == [{"domain": "statistics", "title": "sensor.avg"}]
    assert temp.yaml == [{"file": "a.yaml", "line": 3}]
    assert temp.dynamic == ["b.yaml"]
    assert collected["switch.pump"].dynamic == []
    assert temp.as_dict()["yaml"] == temp.yaml
    assert not temp.needs_statistics

    with patch.object(usage, "scan_yaml", side_effect=OSError("no access")):
        collected = await usage.async_collect(hass, ["sensor.temp"])
    assert collected["sensor.temp"].yaml == []


@pytest.mark.usefixtures("prepared_hass")
def test_dashboard_mentions() -> None:
    """Any card, and template text in a card, names an entity."""
    config = {
        "views": [
            {
                "cards": [
                    {"type": "button", "entity": "light.desk"},
                    {"type": "markdown", "content": "{{ states('sensor.temp') }} and sensor.x2"},
                    {"type": "tile", "entity": "not an entity"},
                ]
            }
        ]
    }
    found = usage.dashboard_mentions(config)
    assert {"light.desk", "sensor.temp", "sensor.x2"} <= found


@pytest.mark.usefixtures("prepared_hass")
async def test_dashboard_cards_count_as_used(hass: HomeAssistant) -> None:
    """A plain card makes an entity used, without a history need."""
    assert await async_setup_component(hass, "lovelace", {})
    from homeassistant.components.lovelace.const import LOVELACE_DATA

    await (
        hass.data[LOVELACE_DATA]
        .dashboards[None]
        .async_save(
            {
                "title": "Home",
                "views": [{"cards": [{"type": "entities", "entities": ["sensor.plain"]}]}],
            }
        )
    )
    result = await usage.async_collect(hass, ["sensor.plain", "sensor.none"])
    plain = result["sensor.plain"]
    assert plain.dashboard_cards == ["Home"]
    assert plain.dashboards == [] and plain.min_days == 0
    assert plain.used
    assert plain.as_dict()["dashboard_cards"] == ["Home"]
    assert not result["sensor.none"].used


@pytest.mark.usefixtures("prepared_hass")
def test_facet_helpers() -> None:
    """used / dynamic / no and where an entity is defined."""
    assert entity_list._used_flag(None) is None
    assert entity_list._used_flag(EntityUsage(automations=["automation.a"])) == "yes"
    assert entity_list._used_flag(EntityUsage(dynamic=["automation.b"])) == "dynamic"
    assert entity_list._used_flag(EntityUsage()) == "no"

    ui = SimpleNamespace(config_entry_id="abc")
    yaml = SimpleNamespace(config_entry_id=None)
    assert entity_list._defined_in(ui, None) == "ui"  # type: ignore[arg-type]
    assert entity_list._defined_in(yaml, object()) == "yaml"  # type: ignore[arg-type]
    assert entity_list._defined_in(None, object()) == "yaml_no_id"
    assert entity_list._defined_in(None, None) == "gone"


@pytest.mark.usefixtures("prepared_hass")
async def test_entity_rows_facet_fields(hass: HomeAssistant) -> None:
    """Rows carry the newest row time, the usage flag and the origin."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    hass.states.async_set("sensor.facet", "1")
    await async_wait_recording_done(hass)
    hass.states.async_remove("sensor.facet")
    hass.states.async_set("sensor.facet_live", "2")
    hass.states.async_set("sensor.facet_down", "unavailable")
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    rows = {r["entity_id"]: r for r in (await coordinator.entity_list.async_entity_rows())["rows"]}
    live = rows["sensor.facet_live"]
    assert live["newest"] == pytest.approx(time.time(), abs=60)
    assert live["used"] == "no"
    # the status facet: reported unavailable, or not
    assert rows["sensor.facet_down"]["unavailable"] is True
    assert live["unavailable"] is False
    assert rows["sensor.facet"]["unavailable"] is False
    assert live["defined_in"] == "yaml_no_id"
    assert rows["sensor.facet"]["defined_in"] == "gone"

    # usage that fails to load leaves the flag unknown, the rows still come
    # (advice reads it first and works; the facet read fails)
    real = coordinator.usage.async_get
    calls: list[int] = []

    async def _usage(ids):  # noqa: ANN001, ANN202 - spy
        calls.append(1)
        if len(calls) > 1:
            raise RuntimeError
        return await real(ids)

    with patch.object(coordinator.usage, "async_get", _usage):
        rows = {
            r["entity_id"]: r for r in (await coordinator.entity_list.async_entity_rows())["rows"]
        }
    assert rows["sensor.facet_live"]["used"] is None


@pytest.mark.usefixtures("prepared_hass")
async def test_integration_names(hass: HomeAssistant) -> None:
    """Rows come with the display names of their integrations."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    hass.states.async_set("sensor.plain", "1")
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    rows = await coordinator.entity_list.async_entity_rows()
    assert rows["integration_names"]["sensor"] == "Sensor"
    from custom_components.storage_manager.entity_list import _integration_names

    assert _integration_names(hass, {"not_loaded_at_all"}) == {}


async def test_switched_off_references_do_not_count(prepared_hass: HomeAssistant) -> None:
    """An automation turned off, a disabled script or helper does not protect an entity."""
    hass = prepared_hass
    ent_reg = er.async_get(hass)
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "id": "on1",
                    "alias": "On",
                    "triggers": [{"trigger": "state", "entity_id": "sensor.kept"}],
                    "actions": [],
                },
                {
                    "id": "off1",
                    "alias": "Off",
                    "triggers": [{"trigger": "state", "entity_id": "sensor.only_off"}],
                    "actions": [],
                },
            ]
        },
    )
    assert await async_setup_component(
        hass,
        "script",
        {
            "script": {
                "gone": {
                    "sequence": [
                        {
                            "action": "homeassistant.update_entity",
                            "target": {"entity_id": "sensor.only_script"},
                        }
                    ]
                }
            }
        },
    )
    await hass.async_block_till_done()
    await hass.services.async_call(
        "automation", "turn_off", {"entity_id": "automation.off"}, blocking=True
    )
    ent_reg.async_update_entity("script.gone", disabled_by=er.RegistryEntryDisabler.USER)
    await hass.async_block_till_done()

    # a helper whose config entry is disabled, and one all of whose entities are
    off_entry = MockConfigEntry(
        domain="statistics",
        title="Off mean",
        options={"entity_id": "sensor.only_helper"},
        disabled_by=ConfigEntryDisabler.USER,
    )
    off_entry.add_to_hass(hass)
    quiet = MockConfigEntry(
        domain="statistics", title="Quiet mean", options={"entity_id": "sensor.quiet_helper"}
    )
    quiet.add_to_hass(hass)
    ent_reg.async_get_or_create(
        "sensor",
        "statistics",
        "quiet",
        config_entry=quiet,
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    # an entry with an entity switched on still counts
    live = MockConfigEntry(
        domain="statistics", title="Live mean", options={"entity_id": "sensor.live_helper"}
    )
    live.add_to_hass(hass)
    ent_reg.async_get_or_create("sensor", "statistics", "live", config_entry=live)

    result = await usage.async_collect(
        hass,
        {
            "sensor.kept",
            "sensor.only_off",
            "sensor.only_script",
            "sensor.only_helper",
            "sensor.quiet_helper",
            "sensor.live_helper",
        },
    )
    assert result["sensor.kept"].automations == ["automation.on"]
    assert result["sensor.kept"].used and not result["sensor.kept"].inactive

    off = result["sensor.only_off"]
    assert not off.used
    assert off.automations == []
    assert off.inactive == [{"type": "automation", "id": "automation.off"}]

    # a disabled script (or automation) is removed from Home Assistant, whose
    # lookup then no longer names it at all: not used, and nothing to list
    script = result["sensor.only_script"]
    assert not script.used
    assert script.scripts == []

    for entity_id, title in (
        ("sensor.only_helper", "Off mean"),
        ("sensor.quiet_helper", "Quiet mean"),
    ):
        helper = result[entity_id]
        assert not helper.used, entity_id
        assert helper.helpers == []
        assert helper.inactive == [{"type": "helper", "domain": "statistics", "title": title}]
        assert helper.as_dict()["inactive"] == helper.inactive

    assert result["sensor.live_helper"].used
    assert result["sensor.live_helper"].helpers == [{"domain": "statistics", "title": "Live mean"}]


async def test_disabled_entities_still_used_are_listed(prepared_hass: HomeAssistant) -> None:
    """A disabled entity that something switched on still names gets its own filter."""
    hass = prepared_hass
    ent_reg = er.async_get(hass)
    named = ent_reg.async_get_or_create(
        "sensor",
        "demo",
        "named",
        suggested_object_id="named_off",
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    ent_reg.async_get_or_create(
        "sensor",
        "demo",
        "unnamed",
        suggested_object_id="unnamed_off",
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "id": "a1",
                "alias": "Uses it",
                "triggers": [{"trigger": "state", "entity_id": named.entity_id}],
                "actions": [],
            }
        },
    )
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    answer = await coordinator.entity_list.async_entity_rows()
    rows = {r["entity_id"]: r for r in answer["rows"]}
    assert rows[named.entity_id]["disabled"] is True
    assert rows[named.entity_id]["used"] == "yes"
    # a disabled entity nothing uses (and without recorded rows) is not listed
    assert "sensor.unnamed_off" not in rows
    assert answer["disabled_used"] == 1
    assert all(not r["disabled"] for e, r in rows.items() if e != named.entity_id)


async def test_yaml_dashboards_count_as_use(hass: HomeAssistant) -> None:
    """A dashboard in YAML mode is read like one stored by the UI."""
    (Path(hass.config.config_dir) / "wall.yaml").write_text(
        "title: Wall\nviews:\n  - cards:\n"
        "      - type: history-graph\n        hours_to_show: 96\n"
        "        entities: [sensor.hall]\n"
    )
    assert await async_setup_component(
        hass,
        "lovelace",
        {
            "lovelace": {
                "dashboards": {
                    "wall-yaml": {
                        "mode": "yaml",
                        "filename": "wall.yaml",
                        "title": "Wall",
                        "icon": "mdi:wall",
                    }
                }
            }
        },
    )
    result = await usage.async_collect(hass, ["sensor.hall"])
    assert result["sensor.hall"].min_days == 4


# The plausibility check of the usage. Idea from RS DB Hygiene Manager (MIT): when
# far fewer entities are used than at the last check, a dashboard store not loaded
# yet or a broken YAML file is more likely than a real change, so rules cut nothing
# for a day.

DAY = 24 * 3600


def test_the_check_accepts_growth_and_small_falls_at_once() -> None:
    """First number, growth and a fall of less than a third are taken as they are."""
    state: dict[str, Any] = {}
    assert check_plausible(state, 30, 0.0)
    assert state == {"base": 30}
    assert check_plausible(state, 50, 1.0)
    assert check_plausible(state, 36, 2.0)  # 72 %: still believable
    assert state == {"base": 36}


def test_a_big_fall_counts_once_it_is_seen_again_a_day_later() -> None:
    """A fall by more than a third waits; the lower number seen a day later is real."""
    state: dict[str, Any] = {"base": 30}
    assert not check_plausible(state, 10, 100.0)
    assert state == {"base": 30, "low": 10, "low_at": 100.0, "last": 10}
    # seen again within the day: still waiting, the first sighting counts
    assert not check_plausible(state, 11, 100.0 + CONFIRM_SECONDS - 1)
    assert state["low_at"] == 100.0
    # the notice names the number seen last
    assert state["last"] == 11
    assert check_plausible(state, 11, 100.0 + CONFIRM_SECONDS)
    assert state == {"base": 11}


def test_a_fall_that_goes_away_or_goes_on_starts_afresh() -> None:
    """Back to normal clears the noted fall; a further fall notes the new low."""
    state: dict[str, Any] = {"base": 30}
    assert not check_plausible(state, 10, 0.0)
    assert check_plausible(state, 29, 10.0)
    assert state == {"base": 29}
    assert not check_plausible(state, 10, 20.0)
    assert not check_plausible(state, 2, 30.0)  # far below the noted low
    assert state["low"] == 2 and state["low_at"] == 30.0
    assert not check_plausible(state, 2, 30.0 + DAY - 1)
    assert check_plausible(state, 2, 30.0 + DAY)


def test_a_clock_set_back_counts_the_day_afresh() -> None:
    """A low noted with a clock that ran ahead does not keep the rules waiting for long."""
    state: dict[str, Any] = {"base": 30, "low": 10, "low_at": 10 * DAY}
    assert not check_plausible(state, 10, 1.0)
    assert state["low_at"] == 1.0
    assert check_plausible(state, 10, 1.0 + DAY)


def test_the_stored_state_tolerates_hand_edits() -> None:
    """Damaged values are left out; without a base the check starts afresh."""
    load = ManagerData.from_dict
    assert load({"usage_check": {"base": 5, "low": 1, "low_at": 7}}).usage_check == {
        "base": 5,
        "low": 1,
        "low_at": 7.0,
    }
    assert load({"usage_check": {"base": 5, "low": 1}}).usage_check == {"base": 5}
    held = {"base": 5, "low": 1, "low_at": 7.0, "last": 2}
    assert load({"usage_check": held}).usage_check == held
    assert load({"usage_check": {"base": 5, "last": 2}}).usage_check == {"base": 5}
    assert load({"usage_check": {"base": "5", "low": 1, "low_at": 1}}).usage_check == {}
    assert load({"usage_check": {"base": True}}).usage_check == {}
    assert load({"usage_check": [1]}).usage_check == {}
    assert load({}).usage_check == {}
    data = load({"usage_check": {"base": 3}})
    assert ManagerData.from_dict(data.as_dict()).usage_check == {"base": 3}


def test_unknown_use_keeps_statistics_and_shows_in_the_entity_list() -> None:
    """Statistics are kept while the use is unknown; the row says why the rule waits."""
    assert EntityUsage(unreadable=["Overview"]).needs_statistics
    assert EntityUsage(implausible=True).needs_statistics
    assert not EntityUsage().needs_statistics
    rule = {"tier": "1", "rule": "device:x"}
    assert _group(rule, EntityUsage(implausible=True), 10) == {
        **rule,
        "protected": True,
        "unknown": True,
    }
    assert _group(rule, EntityUsage(), 10) == {**rule, "protected": False, "unknown": False}
    assert EntityUsage(implausible=True).as_dict()["unknown"] is True


async def _setup(hass: HomeAssistant) -> tuple[Any, dict[str, str]]:
    """A device rule of one day over two sensors; a dashboard reads one of them for a week."""
    coordinator = (await setup_entry(hass)).runtime_data
    source = MockConfigEntry(domain="plug")
    source.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=source.entry_id, identifiers={("plug", "washer")}, name="Washer"
    )
    reg = er.async_get(hass)
    ids = {
        name: reg.async_get_or_create(
            "sensor", "plug", name, suggested_object_id=f"washer_{name}", device_id=device.id
        ).entity_id
        for name in ("power", "voltage", "current", "energy")
    }
    assert await async_setup_component(hass, "lovelace", {})
    await _save_dashboard(hass, [ids["power"], ids["current"], ids["energy"]])
    coordinator.store.data.group_rules = {f"device:{device.id}": "1"}
    return coordinator, ids


async def _save_dashboard(hass: HomeAssistant, entity_ids: list[str]) -> None:
    """The default dashboard: a week of history of the given entities."""
    from homeassistant.components.lovelace.const import LOVELACE_DATA  # noqa: PLC0415

    cards = [{"type": "history-graph", "hours_to_show": 168, "entities": entity_ids}]
    await hass.data[LOVELACE_DATA].dashboards[None].async_save({"views": [{"cards": cards}]})


async def _enforced(coordinator: Any) -> dict[str, str]:
    """What the retention runs would cut now, with the usage read afresh."""
    coordinator.usage._at = 0  # noqa: SLF001 - no cached usage
    return await coordinator.rules_enforced.async_enforced()


@pytest.mark.usefixtures("prepared_hass")
async def test_rules_wait_while_far_fewer_entities_are_used(hass: HomeAssistant) -> None:
    """A dashboard that vanishes for a moment does not let a rule cut what it reads."""
    coordinator, ids = await _setup(hass)
    # the start's analysis may have read the use already: start from no count
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator.store.data.usage_check.clear()
    with patch.object(coordinator.store, "schedule_save") as save:
        assert await _enforced(coordinator) == {ids["voltage"]: "1"}
        save.assert_called_once()  # kept across a restart, when it matters most
        await _enforced(coordinator)
        save.assert_called_once()  # unchanged: nothing to write
    assert coordinator.store.data.usage_check == {"base": 3}

    # the dashboard is suddenly empty (not loaded yet, or broken)
    await _save_dashboard(hass, [])
    assert await _enforced(coordinator) == {}
    check = coordinator.store.data.usage_check
    assert check["base"] == 3 and check["low"] == 0
    coordinator.async_update_listeners()
    issue = ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_USAGE_DROPPED)
    assert issue is not None
    assert issue.translation_placeholders == {"now": "0", "before": "3"}
    # a later count, still far fewer: the notice names the number seen last
    coordinator.store.data.usage_check["last"] = 1
    coordinator.async_update_listeners()
    issue = ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_USAGE_DROPPED)
    assert issue.translation_placeholders == {"now": "1", "before": "3"}
    coordinator.store.data.usage_check["last"] = 0

    # the preview names them as waiting, not as read for longer
    preview = await coordinator.group_rules.async_preview(
        next(iter(coordinator.store.data.group_rules)), "1"
    )
    assert preview["protected"] == []
    assert preview["waiting"] == sorted(ids.values())

    # still gone a day later: the dashboard was deleted on purpose
    # the low was first seen a day ago (no frozen clock: background work keeps running)
    coordinator.store.data.usage_check["low_at"] -= CONFIRM_SECONDS
    enforced = await _enforced(coordinator)
    assert enforced == dict.fromkeys(ids.values(), "1")
    assert coordinator.store.data.usage_check == {"base": 0}
    coordinator.async_update_listeners()
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_USAGE_DROPPED) is None


@pytest.mark.usefixtures("prepared_hass")
@pytest.mark.parametrize(("tier", "hourly"), [("1", False), ("drop", True)])
async def test_the_runs_cut_nothing_while_the_use_is_in_doubt(
    hass: HomeAssistant, tier: str, hourly: bool
) -> None:
    """The nightly and the hourly run, not only the check: nothing is cut while in doubt.

    Once the lower number is taken as real, the rules reach these entities
    again: history older than a rule keeps waits one more day under its own
    notice (group_rules.async_due); young history is cut at the next run,
    also by the hourly one for "last hour only". The repair text says "within a day".
    """
    coordinator, ids = await _setup(hass)
    coordinator.store.data.group_rules = dict.fromkeys(coordinator.store.data.group_rules, tier)
    coordinator.mark_started()
    coordinator._running_since -= 3600  # noqa: SLF001 - past the grace time
    await _enforced(coordinator)  # the base is known
    await _save_dashboard(hass, [])

    async def run() -> set[str]:
        coordinator.usage._at = 0  # noqa: SLF001
        purge = AsyncMock(return_value=0)
        with patch.object(database_mod, "async_purge_entities", purge):
            await coordinator.retention.async_run_retention(
                include_drop=hourly, include_daily=not hourly
            )
        return {e for call in purge.await_args_list for e in call.args[1]} & set(ids.values())

    assert await run() == set()
    coordinator.store.data.usage_check["low_at"] -= CONFIRM_SECONDS
    if tier == "drop":
        # every hour is older than "last hour only" keeps: the rule's notice first
        assert await run() == set()
        waiting = coordinator.rules_enforced.waiting()
        assert {e for e, _ in waiting} == set(ids.values())
        for entity_id, _ in waiting:
            coordinator.store.data.rule_watch["pending"][entity_id] -= NOTICE_SECONDS
    assert await run() == set(ids.values())


@pytest.mark.usefixtures("prepared_hass")
async def test_new_sensors_get_no_automatic_rule_while_the_use_is_unknown(
    hass: HomeAssistant,
) -> None:
    """The automatic rule for new sensors waits too; it is applied once the use is known."""
    coordinator = (await setup_entry(hass)).runtime_data
    coordinator.advice.set_kind_auto({"noise": True})
    ent = er.async_get(hass).async_get_or_create(
        "sensor", "sm_test", "n", suggested_object_id="new_rssi"
    )
    for i in range(5):
        hass.states.async_set(ent.entity_id, str(-60 - i), {"state_class": "measurement"})
    await async_wait_recording_done(hass)

    async def unknown(entity_ids: set[str]) -> dict[str, EntityUsage]:
        return {e: EntityUsage(implausible=True) for e in entity_ids}

    with (
        patch.object(coordinator.usage, "async_get", unknown),
        patch.object(database_mod, "async_purge_entities"),
    ):
        await coordinator.async_run_analysis()
    data = coordinator.store.data
    assert ent.entity_id not in data.retention and not data.auto_applied
    assert await coordinator.advice.async_apply_kind_auto() == [ent.entity_id]


@pytest.mark.usefixtures("prepared_hass")
async def test_nothing_is_cut_for_a_day_after_a_programs_folder_vanished(
    hass: HomeAssistant, tmp_path: Path
) -> None:
    """A share that is not mounted: group rules, the automatic rule and "don't record" wait."""
    share = tmp_path / "share"
    flows = share / "node-red" / "flows.json"
    flows.parent.mkdir(parents=True)
    reg = er.async_get(hass)
    ent = reg.async_get_or_create("sensor", "sm_test", "n", suggested_object_id="new_rssi")
    flows.write_text(f'[{{"type": "api-get-history", "z": "t", "entityId": "{ent.entity_id}"}}]')
    with patch.object(outside_usage, "SHARE", str(share)):
        coordinator = (await setup_entry(hass)).runtime_data
        await hass.async_block_till_done(wait_background_tasks=True)
        coordinator.advice.set_kind_auto({"noise": True})
        later = reg.async_get_or_create("sensor", "sm_test", "l", suggested_object_id="late_rssi")
        text = flows.read_text().replace(ent.entity_id, f"{ent.entity_id}, {later.entity_id}")
        flows.write_text(text)
        for i in range(5):
            hass.states.async_set(later.entity_id, str(-60 - i), {"state_class": "measurement"})
        await async_wait_recording_done(hass)
        data = coordinator.store.data
        with patch.object(database_mod, "async_purge_entities"):
            await coordinator.async_run_analysis()

        async def cuts() -> tuple[bool, bool, bool]:
            """Which of the three ways would act on the entity now."""
            coordinator.usage._at = 0  # noqa: SLF001 - no cached usage
            data.group_rules = {"integration:sm_test": "1"}
            group = later.entity_id in await coordinator.rules_enforced.async_enforced()
            data.group_rules = {"integration:sm_test": "excluded"}
            data.rule_excluded = []
            with patch.object(coordinator, "async_sync_package", AsyncMock()):
                await coordinator.group_rules.async_refresh_excluded({later.entity_id})
            excluded = later.entity_id in data.rule_excluded
            data.group_rules, data.rule_excluded = {}, []
            auto = later.entity_id in await coordinator.advice.async_apply_kind_auto()
            return group, excluded, auto

        assert await cuts() == (False, False, False)
        flows.rename(tmp_path / "flows.json")
        flows.parent.rmdir()
        assert await cuts() == (False, False, False)
        assert list(data.outside_folders) == [str(flows.parent)]
        # back within the day: protected as before
        flows.parent.mkdir()
        (tmp_path / "flows.json").rename(flows)
        assert await cuts() == (False, False, False)
        assert data.outside_folders == {str(flows.parent): None}
        # gone for longer than a day: the program was removed
        flows.unlink()
        assert await cuts() == (False, False, False)
        data.outside_folders[str(flows.parent)] -= outside_usage.GONE_SECONDS  # type: ignore[operator]
        assert await cuts() == (True, True, True)
        assert data.outside_folders == {}


def test_a_tiles_trend_graph_and_unknown_custom_cards_count() -> None:
    """A tile's trend graph reads its entity's history; an unknown custom card may."""
    config = {
        "views": [
            {
                "sections": [
                    {
                        "cards": [
                            {
                                "type": "tile",
                                "entity": "sensor.power",
                                "features": [{"type": "trend-graph", "hours_to_show": 72}],
                            },
                            {"type": "tile", "entity": "sensor.plain", "features": [{"type": "x"}]},
                            {"type": "tile", "entity": "sensor.odd", "features": "broken"},
                            {"type": "area", "entity": "sensor.area", "features": [1]},
                            {
                                "type": "custom:plotly-graph",
                                "entities": [{"entity": "sensor.temp"}],
                            },
                            {"type": "custom:mini-graph-card", "entities": ["sensor.known"]},
                        ]
                    }
                ]
            }
        ]
    }
    needs = usage.dashboard_requirements(config, "Home")
    assert needs["sensor.power"] == {"dashboard": "Home", "card": "trend-graph", "days": 3}
    assert "sensor.plain" not in needs and "sensor.odd" not in needs
    assert usage.dashboard_custom(config) == {"sensor.temp"}


def test_dont_record_leaves_what_a_custom_card_names() -> None:
    """Whether an unknown custom card draws history cannot be told: "don't record" leaves it."""
    from custom_components.storage_manager.const import TIER_EXCLUDED  # noqa: PLC0415
    from custom_components.storage_manager.retention_rules import protects  # noqa: PLC0415

    used = EntityUsage(custom_cards=["Home"])
    assert protects(used, TIER_EXCLUDED, 10)
    assert not protects(used, "1", 10)
    assert not protects(EntityUsage(), TIER_EXCLUDED, 10)


def test_custom_history_cards_name_their_entities_where_they_keep_them() -> None:
    """ApexCharts lists them under series, history-explorer under graphs; a custom tile feature too."""
    config = {
        "views": [
            {
                "cards": [
                    {
                        "type": "custom:apexcharts-card",
                        "graph_span": "2d",
                        "series": [{"entity": "sensor.apex"}],
                    },
                    {
                        "type": "custom:history-explorer-card",
                        "graphs": [{"type": "line", "entities": [{"entity": "sensor.hexp"}]}],
                    },
                    {
                        "type": "tile",
                        "entity": "sensor.featured",
                        "features": [{"type": "custom:fancy-graph"}],
                    },
                ]
            }
        ]
    }
    needs = usage.dashboard_requirements(config, "Home")
    assert needs["sensor.apex"]["days"] == 2
    assert needs["sensor.hexp"]["days"] == 1
    assert usage.dashboard_custom(config) == {"sensor.featured"}


def test_spans_as_the_cards_write_them() -> None:
    """Months, years, written-out units, several parts; anything unreadable protects fully."""
    unknown = usage.UNKNOWN_SPAN_HOURS
    assert usage.span_hours(float("nan"), 24) == unknown
    assert usage.span_hours(float("inf"), 24) == unknown
    assert usage.span_hours(True, 24) == unknown
    assert usage.span_hours(48, 24) == 48
    assert usage.span_hours("6o", 24) == 6 * 720
    assert usage.span_hours("1y", 24) == 8760
    assert usage.span_hours("2weeks", 24) == 336
    assert usage.span_hours("12min", 24) == 0.2
    assert usage.span_hours("1d 12h", 24) == 36
    assert usage.span_hours("-7d", 24) == 168
    assert usage.span_hours("1h25", 24) == unknown
    assert usage.span_hours("3 fortnights", 24) == unknown
    assert usage.span_hours("", 24) == unknown


def test_offsets_and_long_spans_protect_from_rules() -> None:
    """A span shifted back reads further; a year on an ApexCharts card blocks a 7-day rule."""
    from custom_components.storage_manager.retention_rules import protects  # noqa: PLC0415

    config = {
        "views": [
            {
                "cards": [
                    {
                        "type": "custom:apexcharts-card",
                        "graph_span": "1y",
                        "series": [{"entity": "sensor.year"}],
                    },
                    {
                        "type": "custom:apexcharts-card",
                        "graph_span": "7d",
                        "series": [{"entity": "sensor.week", "offset": "-7d"}],
                    },
                    {
                        "type": "custom:apexcharts-card",
                        "graph_span": "24h",
                        "span": {"offset": "-1d"},
                        "series": [{"entity": "sensor.yesterday"}],
                    },
                    {
                        "type": "custom:history-explorer-card",
                        "defaultTimeRange": "6o",
                        "graphs": [{"entities": [{"entity": "sensor.half"}]}],
                    },
                    {"type": "history-graph", "hours_to_show": "soon", "entities": ["sensor.odd"]},
                ]
            }
        ]
    }
    needs = usage.dashboard_requirements(config, "Home")
    assert needs["sensor.year"]["days"] == 365
    assert needs["sensor.week"]["days"] == 14
    assert needs["sensor.yesterday"]["days"] == 2
    assert needs["sensor.half"]["days"] == 180
    assert needs["sensor.odd"]["days"] == 3650
    for entity_id in ("sensor.year", "sensor.week", "sensor.half", "sensor.odd"):
        used = EntityUsage(dashboards=[needs[entity_id]])
        assert protects(used, "7", 10), entity_id


def test_history_explorer_offsets_widened_starts_and_zero_spans() -> None:
    """defaultTimeOffset reaches back (upper case aligns a unit further), span start widens, 0 is the default."""
    from custom_components.storage_manager.retention_rules import protects  # noqa: PLC0415

    def card(**extra: Any) -> dict[str, Any]:
        return {"views": [{"cards": [extra]}]}

    def days(config: dict[str, Any], entity_id: str) -> int:
        return int(usage.dashboard_requirements(config, "Home")[entity_id]["days"])

    hexp = {"type": "custom:history-explorer-card", "graphs": [{"entities": ["sensor.h"]}]}
    assert days(card(**hexp, defaultTimeOffset="-1d"), "sensor.h") == 2
    assert days(card(**hexp, defaultTimeRange="1d", defaultTimeOffset="-3d"), "sensor.h") == 4
    assert days(card(**hexp, defaultTimeRange="1d", defaultTimeOffset="0D"), "sensor.h") == 2
    assert protects(EntityUsage(dashboards=[{"days": 2}]), "1", 10)
    apex = {"type": "custom:apexcharts-card", "graph_span": "2d", "span": {"start": "week"}}
    assert days(card(**apex, series=[{"entity": "sensor.a"}]), "sensor.a") == 7
    iso = {**apex, "span": {"start": "isoWeek"}, "series": [{"entity": "sensor.i"}]}
    assert days(card(**iso), "sensor.i") == 7
    odd = {**apex, "span": {"start": "fortnight"}, "series": [{"entity": "sensor.o"}]}
    assert days(card(**odd), "sensor.o") == 3650
    # Home Assistant shows 24 hours for 0 on a history graph; a map with 0 shows none
    assert days(card(type="history-graph", hours_to_show=0, entities=["sensor.g"]), "sensor.g") == 1
    assert "sensor.m" not in usage.dashboard_requirements(
        card(type="map", hours_to_show=0, entities=["sensor.m"]), "Home"
    )
    # a negative number is a span too, and nothing counts beyond ten years
    assert usage.span_hours(-48, 24) == 48
    assert (
        days(card(type="history-graph", hours_to_show=10**9, entities=["sensor.x"]), "sensor.x")
        == 3650
    )


def test_a_tiny_setup_losing_one_card_is_no_alarm() -> None:
    """A fall by fewer than DROP_MIN entities is taken at once, whatever the share."""
    state: dict[str, Any] = {"base": 3}
    assert check_plausible(state, 1, 0.0)  # 2 fewer: below DROP_MIN
    assert state == {"base": 1}
    state = {"base": 4}
    assert not check_plausible(state, 1, 0.0)  # 3 fewer and 75 %


async def test_a_yaml_dashboard_without_its_file_is_unreadable(hass: HomeAssistant) -> None:
    """A YAML dashboard whose file is gone may have shown anything: its use is unknown."""

    class Yaml:
        mode = "yaml"

        async def async_load(self, force: bool) -> dict[str, Any]:
            raise ConfigNotFound

    class Storage(Yaml):
        mode = "storage"

    from homeassistant.components.lovelace.const import (  # noqa: PLC0415
        LOVELACE_DATA,
        ConfigNotFound,
    )

    assert await async_setup_component(hass, "lovelace", {})
    dashboards = hass.data[LOVELACE_DATA].dashboards
    dashboards["yaml-gone"] = Yaml()
    dashboards["auto"] = Storage()
    found = await usage.async_collect(hass, ["sensor.x"])
    assert found["sensor.x"].unreadable == ["yaml-gone"]


async def test_an_unreadable_energy_dashboard_marks_its_totals(hass: HomeAssistant) -> None:
    """A total the Energy dashboard may read counts as used, and as not known for sure."""
    hass.states.async_set("sensor.meter", "1", {"state_class": "total_increasing"})
    hass.states.async_set("sensor.temp", "1", {"state_class": "measurement"})
    with patch.object(
        usage, "async_energy_statistics", side_effect=usage.EnergyUnknownError("broken")
    ):
        found = await usage.async_collect(hass, ["sensor.meter", "sensor.temp"])
    assert found["sensor.meter"].energy and found["sensor.meter"].energy_unknown
    assert not found["sensor.temp"].energy_unknown


@pytest.mark.usefixtures("prepared_hass")
async def test_the_overview_says_when_the_use_cannot_be_read(hass: HomeAssistant) -> None:
    """usage_unknown is on while an entity's use is unknown (a dashboard unreadable)."""
    coordinator = (await setup_entry(hass)).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator.usage._found = {"sensor.a": EntityUsage()}
    await coordinator.async_refresh()
    assert coordinator.data["usage_unknown"] is False
    coordinator.usage._found = {"sensor.a": EntityUsage(unreadable=["Overview"])}
    await coordinator.async_refresh()
    assert coordinator.data["usage_unknown"] is True


async def test_energy_statistics_in_every_form_the_preferences_had(hass: HomeAssistant) -> None:
    """Deleting by age spares them: also the grid of 2025.12, with lists of meters.

    Later versions store one pair of meters per grid connection.
    """
    nested = {
        "type": "grid",
        "flow_from": [{"stat_energy_from": "sensor.in_1"}, {"stat_energy_from": "sensor.in_2"}],
        "flow_to": [{"stat_energy_to": "sensor.out", "stat_compensation": "sensor.paid"}],
        "power": [{"stat_rate": "sensor.power"}],
    }
    flat = {"type": "grid", "stat_energy_from": "sensor.in_1", "stat_energy_to": "sensor.out"}
    for source, expected in (
        (nested, {"sensor.in_1", "sensor.in_2", "sensor.out", "sensor.paid", "sensor.power"}),
        (flat, {"sensor.in_1", "sensor.out"}),
    ):
        manager = SimpleNamespace(data={"energy_sources": [source]})
        with patch(
            "homeassistant.components.energy.data.async_get_manager",
            AsyncMock(return_value=manager),
        ):
            assert await usage.async_energy_statistics(hass) == expected
