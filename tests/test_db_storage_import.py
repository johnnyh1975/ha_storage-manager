"""Taking over DB Storage Manager's rules, and the notice for RS DB Hygiene Manager."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.db_storage_import import (
    DAY_TIERS,
    months_for,
    read_store,
    tier_for,
)
from custom_components.storage_manager.usage import EntityUsage

from .helpers import _ws


def test_rules_round_up_to_a_tier_that_keeps_at_least_as_much() -> None:
    """Never less stays than DB Storage Manager kept."""
    assert [tier_for(d) for d in (1, 2, 3, 4, 7, 8, 30)] == ["1", "3", "3", "7", "7", None, None]
    # "only the last hour" is no tier for a rule in days
    assert "drop" not in {tier for _days, tier in DAY_TIERS}
    assert [months_for(m) for m in (None, 6, 7, 12, 30, 84, 120)] == [None, 6, 12, 12, 36, 84, None]
    # what DB Storage Manager never writes counts as no limit
    assert [months_for(m) for m in (0, -3, False, True, "12", 6.5)] == [None] * 6


def test_the_foreign_files_are_read_with_care(tmp_path: Path) -> None:
    """Missing, broken or odd files give nothing, never an error; any version is read."""
    storage = tmp_path / ".storage"
    storage.mkdir()
    assert read_store(str(tmp_path), "db_storage_manager.retention") == {}
    (storage / "a").write_text("{not json", encoding="utf-8")
    assert read_store(str(tmp_path), "a") == {}
    (storage / "b").write_text('["a list"]', encoding="utf-8")
    assert read_store(str(tmp_path), "b") == {}
    (storage / "c").write_text('{"version": 7, "data": {"rules": {}}}', encoding="utf-8")
    assert read_store(str(tmp_path), "c") == {"rules": {}}
    (storage / "d").write_text('{"version": 1, "data": "text"}', encoding="utf-8")
    assert read_store(str(tmp_path), "d") == {}
    (storage / "e").mkdir()
    assert read_store(str(tmp_path), "e") == {}


def _write(hass: HomeAssistant, key: str, data: object) -> None:
    storage = Path(hass.config.config_dir) / ".storage"
    storage.mkdir(exist_ok=True)
    (storage / key).write_text(
        json.dumps({"version": 1, "key": key, "data": data}), encoding="utf-8"
    )


RULES = {
    "sensor.noise": 2, "sensor.chart": 3, "sensor.month": 30, "sensor.gone": 1,
    "sensor.mine": 1, "sensor.unread": 7, "sensor.helped": 1, "sensor.off": 1,
    # values DB Storage Manager never writes
    "sensor.bad": "x", "sensor.zero": 0, "sensor.minus": -2, "sensor.flag": True,
    "sensor.huge": 99999,
}  # fmt: skip


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    _write(hass, "db_storage_manager.retention", {"rules": RULES, "last_run": None})
    _write(
        hass,
        "db_storage_manager.settings",
        {"stats_keep_months": 7, "energy_stats_keep_months": 24},
    )
    (Path(hass.config.config_dir) / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n", encoding="utf-8"
    )
    for entity_id in RULES:
        if entity_id != "sensor.gone":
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
async def test_the_rules_are_judged_and_only_the_chosen_ones_are_handed_on(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """Groups, tiers and reasons; the import sets no tier and deletes nothing itself."""
    entry = await _setup(hass)
    coordinator = entry.runtime_data
    data = coordinator.store.data
    data.retention["sensor.mine"] = "3"
    # not recorded in Storage Manager: its own setting too
    data.excluded = ["sensor.off"]
    asked: list[set[str]] = []

    async def fake_usage(ids: set[str]) -> dict[str, EntityUsage]:
        asked.append(set(ids))
        return {e: USAGE[e] for e in ids if e in USAGE}

    client = await hass_ws_client(hass)
    msg = await _ws(client, {"type": f"{DOMAIN}/overview"})
    assert msg["result"]["db_storage_manager"] is True
    assert msg["result"]["db_storage_imported"] is False
    with patch.object(coordinator.usage, "async_get", fake_usage):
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
        "sensor.off": ("own", "1", []),
        "sensor.unread": ("unknown", "7", []),
    }
    # only candidates are looked up
    assert asked == [
        {"sensor.noise", "sensor.chart", "sensor.month", "sensor.unread", "sensor.helped"}
    ]
    assert preview["statistics"] == {"stats_months": 12, "energy_months": 24, "own": False}
    with (
        patch.object(coordinator.usage, "async_get", fake_usage),
        patch.object(coordinator.retention, "async_apply_recorder_changes") as apply,
        patch.object(coordinator.purge, "async_now") as purge,
    ):
        msg = await _ws(
            client,
            {
                "type": f"{DOMAIN}/import_db_storage",
                # gone, longer and own ones are never taken, even when asked for;
                # one ticked against the advice is
                "entity_ids": [
                    "sensor.noise", "sensor.unread", "sensor.month", "sensor.mine",
                    "sensor.gone", "sensor.off", "sensor.chart",
                ],
                "statistics": True,
            },
        )  # fmt: skip
    assert msg["success"], msg
    assert msg["result"] == {
        "retention": {"sensor.chart": "3", "sensor.noise": "3", "sensor.unread": "7"},
        "imported": 3,
        "statistics": True,
    }
    # no tier set and nothing deleted here: the panel applies them through its preview
    apply.assert_not_called()
    purge.assert_not_called()
    assert data.retention == {"sensor.mine": "3"}
    # the limits wait for their confirmation on the Rules page
    assert (data.stats_keep_months, data.energy_stats_keep_months) == (12, 24)
    assert data.stats_limits_applied is None
    # the notice goes once the tiers are applied, not before
    assert "db_storage_manager" not in data.migrated_from
    msg = await _ws(client, {"type": f"{DOMAIN}/migration_seen", "source": "db_storage_manager"})
    assert msg["success"], msg
    assert "db_storage_manager" in data.migrated_from


@pytest.mark.usefixtures("prepared_hass")
async def test_own_statistics_limits_are_kept(hass: HomeAssistant) -> None:
    """A limit Storage Manager has already (also the energy one alone) is not overwritten."""
    entry = await _setup(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.energy_stats_keep_months = 36
    preview = await coordinator.db_storage_import.async_preview()
    assert preview["statistics"]["own"] is True
    # nothing chosen: the notice goes at once
    result = await coordinator.db_storage_import.async_import([], statistics=True)
    assert result == {"retention": {}, "imported": 0, "statistics": False}
    assert coordinator.store.data.energy_stats_keep_months == 36
    assert coordinator.store.data.stats_keep_months is None
    assert "db_storage_manager" in coordinator.store.data.migrated_from


@pytest.mark.usefixtures("prepared_hass")
async def test_unticked_limits_are_not_stored(hass: HomeAssistant) -> None:
    """The statistics limits come over only when ticked."""
    entry = await _setup(hass)
    coordinator = entry.runtime_data
    result = await coordinator.db_storage_import.async_import([], statistics=False)
    assert result["statistics"] is False
    assert coordinator.store.data.stats_keep_months is None
    assert coordinator.store.data.energy_stats_keep_months is None


@pytest.mark.usefixtures("prepared_hass")
async def test_imported_limits_wait_for_their_confirmation(hass: HomeAssistant) -> None:
    """Limits applied once and switched off later: the imported ones are not active by that."""
    entry = await _setup(hass)
    coordinator = entry.runtime_data
    data = coordinator.store.data
    data.stats_limits_applied = [6, 6]
    coordinator.statistics_age.set_limits(None, None)
    assert coordinator.statistics_age.status()["active"] is False
    result = await coordinator.db_storage_import.async_import([], statistics=True)
    assert result["statistics"] is True
    assert (data.stats_keep_months, data.energy_stats_keep_months) == (12, 24)
    assert coordinator.statistics_age.status()["active"] is False


@pytest.mark.usefixtures("prepared_hass")
async def test_a_rule_the_standard_keeps_no_longer_is_left_out(hass: HomeAssistant) -> None:
    """With a standard of 3 days a 3-day rule changes nothing."""
    entry = await _setup(hass)
    coordinator = entry.runtime_data
    with (
        patch.object(coordinator.rules, "standard", return_value=3),
        patch.object(coordinator.usage, "async_get", return_value={}),
    ):
        preview = await coordinator.db_storage_import.async_preview()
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
    entry.runtime_data.recorder_settings.mark_migration_seen("rs_db_hygiene")
    assert entry.runtime_data.store.data.migrated_from.count("rs_db_hygiene") == 1
    # only known sources
    msg = await _ws(client, {"type": f"{DOMAIN}/migration_seen", "source": "other"})
    assert not msg["success"]
