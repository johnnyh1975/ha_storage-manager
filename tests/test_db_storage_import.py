"""Taking over DB Storage Manager's rules, and the notice for RS DB Hygiene Manager."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.db_storage_import import months_for, tier_for
from custom_components.storage_manager.usage import EntityUsage

from .helpers import _ws


def test_rules_round_up_to_a_tier_that_keeps_at_least_as_much() -> None:
    """Never less stays than DB Storage Manager kept."""
    assert [tier_for(d) for d in (1, 2, 3, 4, 7, 8, 30)] == ["1", "3", "3", "7", "7", None, None]
    assert [months_for(m) for m in (None, 6, 7, 12, 30, 84, 120)] == [None, 6, 12, 12, 36, 84, None]


async def _setup(hass: HomeAssistant, hass_storage) -> MockConfigEntry:
    hass_storage["db_storage_manager.retention"] = {
        "version": 1,
        "key": "db_storage_manager.retention",
        "data": {
            "rules": {
                "sensor.noise": 2, "sensor.chart": 3, "sensor.month": 30, "sensor.gone": 1,
                "sensor.mine": 1, "sensor.unread": 7, "sensor.helped": 1, "sensor.bad": "x",
            },
            "last_run": None,
        },
    }  # fmt: skip
    hass_storage["db_storage_manager.settings"] = {
        "version": 1,
        "key": "db_storage_manager.settings",
        "data": {"stats_keep_months": 7, "energy_stats_keep_months": 24},
    }
    (Path(hass.config.config_dir) / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n", encoding="utf-8"
    )
    for entity_id in (
        "sensor.noise", "sensor.chart", "sensor.month", "sensor.mine", "sensor.unread",
        "sensor.helped", "sensor.bad",
    ):  # fmt: skip
        hass.states.async_set(entity_id, "1")
    MockConfigEntry(domain="db_storage_manager").add_to_hass(hass)
    entry = MockConfigEntry(
        domain=DOMAIN, title="Storage Manager", data={}, options={"backup_before_delete": False}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


USAGE = {
    "sensor.noise": EntityUsage(automations=["automation.a"]),
    # a card shows 7 days: a 3-day tier is too short
    "sensor.chart": EntityUsage(dashboards=[{"title": "Home", "days": 7}]),
    "sensor.unread": EntityUsage(unreadable=["Overview"]),
    "sensor.helped": EntityUsage(helpers=[{"domain": "statistics", "entity_id": "sensor.s"}]),
}


@pytest.mark.usefixtures("prepared_hass")
async def test_the_rules_are_judged_and_only_the_chosen_ones_are_taken(
    hass: HomeAssistant, hass_ws_client, hass_storage
) -> None:
    """Groups, tiers and reasons; the import sets only chosen tiers and deletes nothing."""
    entry = await _setup(hass, hass_storage)
    coordinator = entry.runtime_data
    coordinator.store.data.retention["sensor.mine"] = "3"
    asked: list[set[str]] = []

    async def fake_usage(ids: set[str]) -> dict[str, EntityUsage]:
        asked.append(set(ids))
        return {e: USAGE[e] for e in ids if e in USAGE}

    client = await hass_ws_client(hass)
    msg = await _ws(client, {"type": f"{DOMAIN}/overview"})
    assert msg["result"]["db_storage_manager"] is True
    assert msg["result"]["db_storage_imported"] is False
    with patch.object(coordinator, "async_usage", fake_usage):
        msg = await _ws(client, {"type": f"{DOMAIN}/db_storage_preview"})
    assert msg["success"], msg
    preview = msg["result"]
    got = {i["entity_id"]: (i["group"], i["tier"], i["reasons"]) for i in preview["items"]}
    assert got == {
        "sensor.chart": ("keep", "3", ["history"]),
        "sensor.gone": ("gone", "1", []),
        "sensor.helped": ("keep", "1", ["helper"]),
        "sensor.mine": ("own", "1", []),
        "sensor.month": ("longer", None, []),
        "sensor.noise": ("take", "3", []),
        "sensor.unread": ("unknown", "7", []),
    }
    # a rule that is not a number is left out; only candidates are looked up
    assert asked == [
        {"sensor.noise", "sensor.chart", "sensor.month", "sensor.unread", "sensor.helped"}
    ]
    assert preview["statistics"] == {"stats_months": 12, "energy_months": 24, "own": False}
    with patch.object(coordinator, "async_usage", fake_usage):
        msg = await _ws(
            client,
            {
                "type": f"{DOMAIN}/import_db_storage",
                # gone, longer and own ones are never taken, even when asked for
                "entity_ids": [
                    "sensor.noise",
                    "sensor.unread",
                    "sensor.month",
                    "sensor.mine",
                    "sensor.gone",
                ],
                "statistics": True,
            },
        )
    assert msg["success"], msg
    assert msg["result"]["imported"] == 2
    assert msg["result"]["statistics"] is True
    data = coordinator.store.data
    assert data.retention == {"sensor.mine": "3", "sensor.noise": "3", "sensor.unread": "7"}
    # the limits wait for their confirmation on the Rules page
    assert (data.stats_keep_months, data.energy_stats_keep_months) == (12, 24)
    assert data.stats_limits_applied is None
    assert "db_storage_manager" in data.migrated_from


@pytest.mark.usefixtures("prepared_hass")
async def test_own_statistics_limits_are_kept(hass: HomeAssistant, hass_storage) -> None:
    """Limits Storage Manager has already are not overwritten; nothing chosen hides the notice."""
    entry = await _setup(hass, hass_storage)
    coordinator = entry.runtime_data
    coordinator.store.data.stats_keep_months = 36
    preview = await coordinator.async_db_storage_preview()
    assert preview["statistics"]["own"] is True
    result = await coordinator.async_import_db_storage([], statistics=True)
    assert result == {"imported": 0, "statistics": False}
    assert coordinator.store.data.stats_keep_months == 36
    assert coordinator.store.data.energy_stats_keep_months is None
    assert "db_storage_manager" in coordinator.store.data.migrated_from


@pytest.mark.usefixtures("prepared_hass")
async def test_a_rule_the_standard_keeps_no_longer_is_left_out(
    hass: HomeAssistant, hass_storage
) -> None:
    """With a standard of 3 days a 3-day rule changes nothing."""
    entry = await _setup(hass, hass_storage)
    coordinator = entry.runtime_data
    with (
        patch("custom_components.storage_manager.db_storage_import.get_instance") as instance,
        patch.object(coordinator, "async_usage", return_value={}),
    ):
        instance.return_value.keep_days = 3
        preview = await coordinator.async_db_storage_preview()
    groups = {i["entity_id"]: i["group"] for i in preview["items"]}
    assert groups["sensor.chart"] == "longer"
    assert groups["sensor.noise"] == "longer"
    assert groups["sensor.helped"] == "take"


@pytest.mark.usefixtures("prepared_hass")
async def test_the_rs_db_hygiene_notice_shows_until_it_was_read(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """RS DB Hygiene Manager installed: the notice shows once, until it is read."""
    MockConfigEntry(domain="rs_db_hygiene").add_to_hass(hass)
    entry = MockConfigEntry(domain=DOMAIN, title="Storage Manager", data={}, options={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    client = await hass_ws_client(hass)
    overview = (await _ws(client, {"type": f"{DOMAIN}/overview"}))["result"]
    assert (overview["rs_db_hygiene"], overview["rs_db_hygiene_seen"]) == (True, False)
    assert overview["db_storage_manager"] is False
    msg = await _ws(client, {"type": f"{DOMAIN}/migration_seen", "source": "rs_db_hygiene"})
    assert msg["success"], msg
    overview = (await _ws(client, {"type": f"{DOMAIN}/overview"}))["result"]
    assert overview["rs_db_hygiene_seen"] is True
    # read twice: listed once
    entry.runtime_data.mark_migration_seen("rs_db_hygiene")
    assert entry.runtime_data.store.data.migrated_from.count("rs_db_hygiene") == 1
    # only known sources
    msg = await _ws(client, {"type": f"{DOMAIN}/migration_seen", "source": "other"})
    assert not msg["success"]


@pytest.mark.usefixtures("prepared_hass")
async def test_imported_limits_wait_for_their_confirmation(
    hass: HomeAssistant, hass_storage
) -> None:
    """Limits applied once and switched off later: the imported ones are not active by that."""
    entry = await _setup(hass, hass_storage)
    coordinator = entry.runtime_data
    data = coordinator.store.data
    data.stats_limits_applied = [6, 6]
    coordinator.set_statistics_retention(None, None)
    assert coordinator.statistics_retention()["active"] is False
    result = await coordinator.async_import_db_storage([], statistics=True)
    assert result["statistics"] is True
    assert (data.stats_keep_months, data.energy_stats_keep_months) == (12, 24)
    assert coordinator.statistics_retention()["active"] is False
