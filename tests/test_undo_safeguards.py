"""Undo safeguards: kept settings, what Undo reports, damaged notes and package files."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.storage_manager import database as database_mod
from custom_components.storage_manager import recorder_config
from custom_components.storage_manager import undo as undo_mod
from custom_components.storage_manager.const import DOMAIN

from .conftest import setup_entry
from .test_group_rules import _home, _record

pytestmark = pytest.mark.usefixtures("prepared_hass")


def _describe(_path):
    return {
        "created": 0,
        "schema_ok": True,
        "rows": {"states": 3},
        "bytes": 1,
        "schema": 53,
        "schema_changed": False,
        "missing": [],
        "spec": {},
    }


async def _device_rule_then_shorter(hass: HomeAssistant):
    """A 3-day device rule (undoable, id abc2), then a 1-day rule for its integration."""
    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    home = await _home(hass)
    await _record(hass, home["power"], home["energy"], home["loose"])
    await coordinator.async_run_analysis()
    key = f"device:{home['device']}"
    with (
        patch.object(
            coordinator.undo_files,
            "async_protect",
            AsyncMock(return_value={"id": "abc2", "rows": {"states": 3}}),
        ),
        patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)),
    ):
        assert (await coordinator.async_group_rule(key, "3"))["blocked"] is None
    with patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)):
        await coordinator.async_group_rule("integration:plug", "1")
    return coordinator, key


async def test_kept_count_and_preview_for_a_rule(hass: HomeAssistant) -> None:
    """The kept rule is counted, the preview says so and does not offer it."""
    coordinator, key = await _device_rule_then_shorter(hass)
    entry = coordinator.undo_files.entry("abc2")
    _back, kept, _again = await coordinator.undo.async_without_shortening(
        coordinator.undo.settings_back(entry, 0)
    )
    assert kept == 1, "the rule that stays is counted"
    with patch.object(undo_mod, "describe", _describe):
        preview = await coordinator.undo.async_preview("abc2")
    assert preview["kept_shorter"] == 1
    assert key not in preview["group_rules"], "the preview offers what Undo keeps"


async def test_apply_settings_returns_what_it_did(hass: HomeAssistant) -> None:
    """Each kind is reported once when put back, not again when nothing changes."""
    coordinator = (await setup_entry(hass)).runtime_data
    data = coordinator.store.data
    data.stats_off = ["sensor.s"]
    data.excluded = ["sensor.e"]
    data.group_rules = {"integration:demo": "drop"}
    data.event_retention = {"call_service": 1}
    data.stats_limits_applied = [12, None]
    back = {
        "statistics_on": ["sensor.s"],
        "retention": {},
        "excluded": {"sensor.e": True},
        "group_rules": {"integration:demo": [None, "drop"]},
        "event_retention": {"call_service": [None, 1]},
        "statistics_limits": True,
    }
    done = coordinator.undo._apply_settings(back)
    assert done == {
        "statistics_on": ["sensor.s"],
        "retention": {},
        "include": ["sensor.e"],
        "group_rules": {"integration:demo": None},
        "event_retention": {"call_service": None},
        "statistics_limits": True,
    }
    again = coordinator.undo._apply_settings(back)
    assert again == {
        "statistics_on": [],
        "retention": {},
        "include": [],
        "group_rules": {},
        "event_retention": {},
        "statistics_limits": False,
    }


async def test_damaged_values_in_a_note_are_not_put_back(hass: HomeAssistant) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    data = coordinator.store.data
    data.group_rules = {"integration:demo": "drop"}
    data.event_retention = {"a": 1, "b": 1}
    coordinator.undo._apply_settings(
        {
            "statistics_on": [["not", "a", "name"], "sensor.x"],
            "group_rules": {"integration:demo": ["bogus", "drop"]},
            "event_retention": {"a": ["x", 1], "b": [True, 1]},
        }
    )
    assert data.group_rules == {"integration:demo": "drop"}
    assert data.event_retention == {"a": 1, "b": 1}
    assert all(type(v) is int for v in data.event_retention.values()), data.event_retention


@pytest.mark.parametrize("action", ["undo", "cleanup"])
async def test_a_running_note_with_damaged_details_loads(
    hass: HomeAssistant, hass_storage, action: str
) -> None:
    hass_storage["storage_manager.data"] = {
        "version": 1,
        "key": "storage_manager.data",
        "data": {"running": {"action": action, "started": "x", "details": "broken"}},
    }
    entry = MockConfigEntry(domain=DOMAIN, title="Storage Manager", data={}, options={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def test_a_package_edited_into_a_scalar(tmp_path: Path) -> None:
    file = tmp_path / "storage_manager.yaml"
    info = recorder_config.PackagesInfo(mode="include_dir_named", directory=tmp_path, file=file)
    for text in ("5\n", "true\n"):
        file.write_text(text)
        assert recorder_config.read_package(info) == {}


async def _tier_three_with_neighbours(hass: HomeAssistant):
    from .test_group_rules import _home, _own_tier_change, _record

    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    home = await _home(hass)
    x = home["loose"]
    await _record(hass, x)
    await coordinator.async_run_analysis()
    coordinator.tiers.set_tier(home["power"], "7")
    coordinator.tiers.set_tier(home["energy"], "7")
    await _own_tier_change(coordinator, x, "3", "ab2")
    return coordinator, x


async def test_a_failed_restore_checks_again_for_a_rule_set_meanwhile(hass: HomeAssistant) -> None:
    """The restore fails after a rule was set: the settings go back without
    handing the entity to that rule."""
    from custom_components.storage_manager import undo_service as undo_service_mod

    from .test_group_rules import _purged_keep, _undo_preview

    coordinator, x = await _tier_three_with_neighbours(hass)

    async def meanwhile(*args, **kwargs):
        await coordinator.async_group_rule("integration:plug", "drop")
        raise RuntimeError("disk gone")

    with (
        patch.object(coordinator.undo, "async_preview", AsyncMock(return_value=_undo_preview())),
        patch.object(undo_service_mod, "async_run_on_recorder", meanwhile),
        patch.object(coordinator, "schedule_reanalysis"),
        pytest.raises(RuntimeError),
    ):
        await coordinator.undo.async_undo("ab2")
    assert await _purged_keep(coordinator, x) == [3]


async def test_the_start_after_a_cut_undo_checks_again(hass: HomeAssistant) -> None:
    """A rule set before the start: the note's settings go back without handing
    the entity to it."""
    from .test_group_rules import _purged_keep

    coordinator, x = await _tier_three_with_neighbours(hass)
    back = coordinator.undo.settings_back(coordinator.undo_files.entry("ab2"), 0)
    with patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)):
        await coordinator.async_group_rule("integration:plug", "drop")
    await coordinator.undo.async_settings_after_cut(back)
    assert await _purged_keep(coordinator, x) == [3]


@pytest.mark.parametrize("old", [["x"], {"a": 1}, 3])
async def test_a_damaged_tier_neither_crashes_the_check_nor_goes_back(
    hass: HomeAssistant, old
) -> None:
    """A damaged old tier in a note: the start's check and the apply skip it."""
    coordinator = (await setup_entry(hass)).runtime_data
    coordinator.tiers.set_tier("sensor.a", "drop")
    back = {"retention": {"sensor.a": [old, "drop"]}, "group_rules": {"integration:x": [old, "1"]}}
    await coordinator.undo.async_settings_after_cut(back)
    assert coordinator.rules.tier_of("sensor.a") == "drop"


async def test_a_dashboard_still_protects_in_the_undo_check(hass: HomeAssistant) -> None:
    """A history graph reads the entity for 7 days: a newer 1-day integration
    rule cannot reach it, so Undo puts its standard back as before."""
    from .test_group_rules import (
        _dashboard,
        _home,
        _own_tier_change,
        _purged_keep,
        _record,
        _undo_settings_only,
    )

    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    home = await _home(hass)
    x = home["loose"]
    await _dashboard(hass, x, 24 * 7)
    await _record(hass, x, home["power"])
    await coordinator.async_run_analysis()
    await _own_tier_change(coordinator, x, "3", "ab1")
    with patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)):
        assert (await coordinator.async_group_rule("integration:plug", "1"))["blocked"] is None
    coordinator.usage.invalidate()
    _back, kept, again = await coordinator.undo.async_without_shortening(
        coordinator.undo.settings_back(coordinator.undo_files.entry("ab1"), 0)
    )
    assert (kept, again) == (0, 0)
    await _undo_settings_only(coordinator, "ab1")
    assert coordinator.rules.tier_of(x) == "default"
    assert await _purged_keep(coordinator, x) == []


async def test_a_damaged_rule_key_neither_crashes_the_start_nor_counts(hass: HomeAssistant) -> None:
    """A rule key a damaged note holds names no entities."""
    coordinator = (await setup_entry(hass)).runtime_data
    _back, kept, again = await coordinator.undo.async_without_shortening(
        {"group_rules": {"nonsense": [None, "1"]}}
    )
    assert (kept, again) == (0, 0)


async def test_a_dashboard_that_cannot_be_read_does_not_protect_in_the_undo_check(
    hass: HomeAssistant,
) -> None:
    """Unknown use protects for now, not tomorrow: the Undo keeps the own tier
    a newer "last hour only" rule would replace once the dashboard reads again."""
    from custom_components.storage_manager.usage import EntityUsage

    from .test_group_rules import (
        _home,
        _own_tier_change,
        _purged_keep,
        _record,
        _undo_settings_only,
    )

    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    home = await _home(hass)
    x = home["loose"]
    await _record(hass, x, home["power"])
    await coordinator.async_run_analysis()
    await _own_tier_change(coordinator, x, "1", "ab1")
    with patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)):
        assert (await coordinator.async_group_rule("integration:plug", "drop"))["blocked"] is None

    async def unreadable(ids):
        return {e: EntityUsage(unreadable=["Overview"]) for e in ids}

    with patch.object(coordinator.usage, "async_get", unreadable):
        _back, kept, _again = await coordinator.undo.async_without_shortening(
            coordinator.undo.settings_back(coordinator.undo_files.entry("ab1"), 0)
        )
        await _undo_settings_only(coordinator, "ab1")
    coordinator.usage.invalidate()
    assert kept == 1
    assert await _purged_keep(coordinator, x) == [1]


async def test_the_count_includes_a_rule_whose_use_cannot_be_read(hass: HomeAssistant) -> None:
    """An exclusion lifted under a rule whose dashboard cannot be read now: the
    rule applies once it can, so the dialog counts the entity."""
    from custom_components.storage_manager.usage import EntityUsage

    from .test_group_rules import _home, _record

    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    home = await _home(hass)
    x = home["loose"]
    await _record(hass, x)
    coordinator.store.data.group_rules = {"integration:plug": "1"}

    async def unreadable(ids):
        return {e: EntityUsage(unreadable=["Overview"]) for e in ids}

    with patch.object(coordinator.usage, "async_get", unreadable):
        _back, _kept, again = await coordinator.undo.async_without_shortening(
            {"excluded": {x: True}, "entities": [x]}
        )
    assert again == 1


async def test_a_stop_during_the_tails_check_puts_the_settings_back(hass: HomeAssistant) -> None:
    """Home Assistant stops while the tail checks again: the settings checked
    before go back, so a waiting run does not meet the change's one day."""
    import asyncio

    from .test_group_rules import _home, _own_tier_change, _record, _undo_settings_only

    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    home = await _home(hass)
    x = home["loose"]
    await _record(hass, x)
    await coordinator.async_run_analysis()
    await _own_tier_change(coordinator, x, "1", "ab1")
    real = coordinator.undo.async_without_shortening
    calls = 0

    async def second_stops(back):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise asyncio.CancelledError
        return await real(back)

    with (
        patch.object(coordinator.undo, "async_without_shortening", second_stops),
        pytest.raises(asyncio.CancelledError),
    ):
        await _undo_settings_only(coordinator, "ab1")
    assert calls == 2
    assert coordinator.rules.tier_of(x) != "1"


async def test_a_damaged_old_value_of_a_rule_with_members_is_skipped(hass: HomeAssistant) -> None:
    """A damaged old value for a rule that reaches entities: no crash, the rule stays."""
    from .test_group_rules import _home

    coordinator = (await setup_entry(hass)).runtime_data
    await _home(hass)
    with patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)):
        await coordinator.async_group_rule("integration:plug", "1")
    await coordinator.undo.async_settings_after_cut(
        {"group_rules": {"integration:plug": [["x"], "1"]}}
    )
    assert coordinator.store.data.group_rules == {"integration:plug": "1"}


async def test_the_count_includes_members_of_a_rule_changed_again_since(
    hass: HomeAssistant,
) -> None:
    """The change set a 3-day rule, a later one made it 1 day: Undo leaves the newer
    rule, so its member keeps less than the standard and the dialog counts it."""
    from .test_group_rules import _home, _record

    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    home = await _home(hass)
    x = home["loose"]
    await _record(hass, x)
    coordinator.store.data.group_rules = {"integration:plug": "1"}
    entry = {"details": {"revert": {"group_rules": {"integration:plug": [None, "3"]}}}}
    back = coordinator.undo.settings_back(entry, 0)
    assert back["group_rules"] == {}  # changed since: Undo leaves it
    _back, kept, again = await coordinator.undo.async_without_shortening(back)
    members = set(coordinator.rules.members("integration:plug"))
    assert x in members
    assert (kept, again) == (0, len(members))


@pytest.mark.parametrize("stop", [RuntimeError("usage unreadable"), asyncio.CancelledError()])
async def test_a_failing_check_after_a_failed_restore_still_puts_the_settings_back(
    hass: HomeAssistant, stop: BaseException
) -> None:
    """The restore fails, and so does checking the settings again (or a stop comes):
    the settings as checked before go back, never the change's."""
    from custom_components.storage_manager import undo_service as undo_service_mod

    from .test_group_rules import _undo_preview

    coordinator, x = await _tier_three_with_neighbours(hass)
    real = coordinator.undo.async_without_shortening
    calls = 0

    async def second_fails(back):
        nonlocal calls
        calls += 1
        if calls > 1:
            raise stop
        return await real(back)

    async def restore_fails(*args, **kwargs):
        raise OSError("disk gone")

    with (
        patch.object(coordinator.undo, "async_preview", AsyncMock(return_value=_undo_preview())),
        patch.object(coordinator.undo, "async_without_shortening", second_fails),
        patch.object(undo_service_mod, "async_run_on_recorder", restore_fails),
        patch.object(coordinator, "schedule_reanalysis"),
        pytest.raises((OSError, asyncio.CancelledError)),
    ):
        await coordinator.undo.async_undo("ab2")
    assert calls == 2
    assert coordinator.rules.tier_of(x) == "default"


async def test_the_start_counts_the_statistics_limits_it_put_back(hass: HomeAssistant) -> None:
    """Limits that wait for the next confirmed run again count as a setting put back."""
    coordinator = (await setup_entry(hass)).runtime_data
    coordinator.store.data.stats_limits_applied = [12, 24]
    assert await coordinator.undo.async_settings_after_cut({"statistics_limits": True}) == 1
    assert coordinator.store.data.stats_limits_applied is None
    assert await coordinator.undo.async_settings_after_cut({"statistics_limits": True}) == 0
