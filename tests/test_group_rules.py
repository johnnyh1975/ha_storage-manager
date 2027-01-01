"""Tests for retention rules per device and per integration.

Usage is read for real (a dashboard, a statistics helper), not mocked, and
deletions run on the real recorder: a rule that keeps less deletes right
away, after the safety chain, with Undo.
"""

from __future__ import annotations

from pathlib import Path
import time
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.recorder import get_instance
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.storage_manager import database as database_mod
from custom_components.storage_manager import safety as safety_mod
from custom_components.storage_manager.const import (
    DOMAIN,
    ISSUE_RULE_NOTICE,
    NOTICE_SECONDS,
    PACKAGE_FILE,
    TIER_DEFAULT,
    TIER_EXCLUDED,
    TIER_STANDARD,
)
from custom_components.storage_manager.store import ManagerData
from custom_components.storage_manager.usage import EntityUsage

from .conftest import setup_entry
from .helpers import Q_STATES, _query, _ws

pytestmark = pytest.mark.usefixtures("prepared_hass")


async def _home(hass: HomeAssistant) -> dict[str, Any]:
    """One device of the integration "plug" with two entities, one more without a device."""
    source = MockConfigEntry(domain="plug")
    source.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=source.entry_id, identifiers={("plug", "washer")}, name="Washer plug"
    )
    reg = er.async_get(hass)
    power = reg.async_get_or_create(
        "sensor", "plug", "p", suggested_object_id="washer_power", device_id=device.id
    )
    energy = reg.async_get_or_create(
        "sensor", "plug", "e", suggested_object_id="washer_energy", device_id=device.id
    )
    loose = reg.async_get_or_create("sensor", "plug", "l", suggested_object_id="loose_plug")
    return {
        "device": device.id,
        "power": power.entity_id,
        "energy": energy.entity_id,
        "loose": loose.entity_id,
    }


async def _dashboard(hass: HomeAssistant, entity_id: str, hours: int) -> None:
    """A history graph that reads ``entity_id`` for ``hours``."""
    assert await async_setup_component(hass, "lovelace", {})
    from homeassistant.components.lovelace.const import LOVELACE_DATA  # noqa: PLC0415

    await (
        hass.data[LOVELACE_DATA]
        .dashboards[None]
        .async_save(
            {
                "views": [
                    {
                        "cards": [
                            {
                                "type": "history-graph",
                                "hours_to_show": hours,
                                "entities": [entity_id],
                            }
                        ]
                    }
                ]
            }
        )
    )


def _helper(hass: HomeAssistant, entity_id: str) -> None:
    """A statistics helper that reads the recorded history of ``entity_id``."""
    MockConfigEntry(
        domain="statistics", title="Mean", options={"entity_id": entity_id}
    ).add_to_hass(hass)


async def _record(hass: HomeAssistant, *entity_ids: str) -> None:
    for entity_id in entity_ids:
        for value in ("1", "2", "3"):
            hass.states.async_set(entity_id, value)
    await async_wait_recording_done(hass)


async def _rows(hass: HomeAssistant, entity_id: str) -> int:
    return len(await _query(hass, Q_STATES, entity_id))


async def test_device_rule_reaches_its_entities_and_wins_over_the_integration(
    hass: HomeAssistant,
) -> None:
    """The most exact rule wins: own tier, then device, then integration."""
    coordinator = (await setup_entry(hass)).runtime_data
    home = await _home(hass)
    with patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)):
        await coordinator.async_group_rule("integration:plug", "7")
        res = await coordinator.async_group_rule(f"device:{home['device']}", "1")
    assert res["entities"] == 2
    assert res["blocked"] is None
    assert res["rules"] == {"integration:plug": "7", f"device:{home['device']}": "1"}
    resolved = coordinator.rules.resolve()
    assert resolved[home["power"]] == {"tier": "1", "rule": f"device:{home['device']}"}
    assert resolved[home["loose"]] == {"tier": "7", "rule": "integration:plug"}
    # an entity's own tier is more exact than any rule, and so is "standard"
    coordinator.tiers.set_tier(home["energy"], "3")
    coordinator.tiers.set_tier(home["loose"], TIER_STANDARD)
    assert home["energy"] not in coordinator.rules.resolve()
    assert home["loose"] not in coordinator.rules.resolve()
    assert coordinator.rules.tier_of(home["loose"]) == TIER_STANDARD
    coordinator.tiers.set_tier(home["loose"], TIER_DEFAULT)
    assert coordinator.rules.tier_of(home["loose"]) == TIER_DEFAULT
    assert coordinator.store.data.group_optout == []
    log = coordinator.store.data.history[-1]
    assert log["action"] == "group_rule"
    assert log["details"]["key"] == f"device:{home['device']}"
    assert log["details"]["previous"] is None
    assert log["details"]["reached"] == 2


async def test_a_shorter_rule_deletes_now_with_undo_and_undo_takes_the_rule_back(
    hass: HomeAssistant,
) -> None:
    """The first enforcement goes through the safety chain; Undo returns rows and rule."""
    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    home = await _home(hass)
    await _record(hass, home["power"], home["energy"])
    await coordinator.async_run_analysis()
    key = f"device:{home['device']}"
    preview = await coordinator.async_group_rule(key, "drop", dry_run=True)
    assert preview["entities"] == 2
    assert preview["safety"] is not None
    assert coordinator.store.data.group_rules == {}

    res = await coordinator.async_group_rule(key, "drop")
    await async_wait_recording_done(hass)
    assert res["undo"]["id"]
    assert await _rows(hass, home["power"]) == 0
    log = coordinator.store.data.history[-1]
    assert log["details"]["revert"] == {"group_rules": {key: [None, "drop"]}}

    undo_preview = await coordinator.undo.async_preview(res["undo"]["id"])
    assert undo_preview["group_rules"] == {key: None}
    await coordinator.undo.async_undo(res["undo"]["id"])
    await async_wait_recording_done(hass)
    assert await _rows(hass, home["power"]) == 3
    assert coordinator.store.data.group_rules == {}


async def test_only_what_the_preview_listed_goes_right_away(hass: HomeAssistant) -> None:
    """An entity the confirmed preview did not list keeps its history until the nightly run.

    Before, the confirmation computed the entities again: one that joined
    the device (or lost its protection) since was purged at once, unseen.
    """
    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    home = await _home(hass)
    await _record(hass, home["power"], home["energy"])
    await coordinator.async_run_analysis()
    key = f"device:{home['device']}"
    res = await coordinator.async_group_rule(key, "drop", expect=[home["power"]])
    await async_wait_recording_done(hass)
    assert res["undo"]["id"]
    assert await _rows(hass, home["power"]) == 0
    assert await _rows(hass, home["energy"]) == 3
    assert coordinator.store.data.group_rules == {key: "drop"}


async def test_a_stopped_safety_chain_sets_no_rule(hass: HomeAssistant) -> None:
    """When the chain stops, nothing is deleted and the rule is not saved."""
    coordinator = (await setup_entry(hass)).runtime_data
    home = await _home(hass)
    purge = AsyncMock()
    with (
        patch.object(
            safety_mod, "async_run", AsyncMock(side_effect=safety_mod.SafetyError("disk_low"))
        ),
        patch.object(database_mod, "async_purge_entities", purge),
    ):
        res = await coordinator.async_group_rule(f"device:{home['device']}", "1")
    assert res["blocked"]["reason"] == "disk_low"
    purge.assert_not_awaited()
    assert coordinator.store.data.group_rules == {}


async def test_a_longer_rule_deletes_nothing_now(hass: HomeAssistant) -> None:
    """Keeping more than before frees nothing: no safety chain, no purge."""
    coordinator = (await setup_entry(hass)).runtime_data
    home = await _home(hass)
    coordinator.store.data.group_rules = {f"device:{home['device']}": "1"}
    purge = AsyncMock()
    with patch.object(database_mod, "async_purge_entities", purge):
        res = await coordinator.async_group_rule(f"device:{home['device']}", "7")
        removed = await coordinator.async_group_rule(f"device:{home['device']}", None)
    purge.assert_not_awaited()
    assert res["safety"] is None
    assert removed["rules"] == {}


async def test_retention_run_spares_what_a_dashboard_or_a_helper_reads(
    hass: HomeAssistant,
) -> None:
    """The nightly run purges by the rule; a 7-day graph and a statistics helper protect."""
    coordinator = (await setup_entry(hass)).runtime_data
    home = await _home(hass)
    await _dashboard(hass, home["power"], 168)
    _helper(hass, home["loose"])
    coordinator.store.data.group_rules = {"integration:plug": "1"}
    with patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)) as purge:
        count = await coordinator.retention.async_run_retention(
            include_drop=False, include_daily=True
        )
    assert count == 1
    purge.assert_awaited_once()
    assert purge.await_args.args[1:] == ([home["energy"]], 1)
    assert coordinator.store.data.history[-1]["action"] == "retention_run"


async def test_a_dashboard_that_cannot_be_read_protects_what_a_rule_reaches(
    hass: HomeAssistant,
) -> None:
    """A broken dashboard may show any history: the rule waits.

    Before, it was skipped with a debug line, and its graphs protected nothing.
    """
    coordinator = (await setup_entry(hass)).runtime_data
    home = await _home(hass)
    await _dashboard(hass, home["power"], 1)
    from homeassistant.components.lovelace.const import LOVELACE_DATA  # noqa: PLC0415

    dashboard = hass.data[LOVELACE_DATA].dashboards[None]
    coordinator.store.data.group_rules = {"integration:plug": "1"}
    with patch.object(dashboard, "async_load", AsyncMock(side_effect=ValueError("bad yaml"))):
        assert await coordinator.rules_enforced.async_enforced() == {}
    coordinator.usage.invalidate()  # read again: readable now, the rule applies
    assert set(await coordinator.rules_enforced.async_enforced()) >= {home["power"], home["energy"]}


async def test_rules_wait_while_home_assistant_starts_and_a_while_after(
    hass: HomeAssistant,
) -> None:
    """A YAML helper that reads history may not be set up yet: no rule cuts then.

    Before, the hourly or nightly run at the start took such an entity for unused.
    """
    coordinator = (await setup_entry(hass)).runtime_data
    home = await _home(hass)
    coordinator.store.data.group_rules = {"integration:plug": "1"}
    coordinator._running_since = None  # noqa: SLF001 - not started yet
    purge = AsyncMock(return_value=0)
    with patch.object(database_mod, "async_purge_entities", purge):
        await coordinator.retention.async_run_retention(include_drop=False, include_daily=True)
        purge.assert_not_awaited()
        coordinator.mark_started()  # just now: the grace time runs
        await coordinator.retention.async_run_retention(include_drop=False, include_daily=True)
        purge.assert_not_awaited()
        coordinator._running_since -= 3600  # noqa: SLF001
        await coordinator.retention.async_run_retention(include_drop=False, include_daily=True)
    assert home["energy"] in purge.await_args.args[1]


async def test_unreadable_usage_protects_everything(hass: HomeAssistant) -> None:
    """A rule never cuts what it cannot check."""
    coordinator = (await setup_entry(hass)).runtime_data
    home = await _home(hass)
    coordinator.store.data.group_rules = {f"device:{home['device']}": "1"}
    with patch.object(coordinator.usage, "async_get", AsyncMock(side_effect=RuntimeError("x"))):
        assert await coordinator.rules_enforced.async_enforced() == {}


async def test_a_failing_rule_check_keeps_the_own_tiers_running(hass: HomeAssistant) -> None:
    """When the rules cannot be resolved, the entities' own tiers still apply."""
    coordinator = (await setup_entry(hass)).runtime_data
    home = await _home(hass)
    coordinator.store.data.retention[home["power"]] = "1"
    with (
        patch.object(
            coordinator.rules_enforced, "async_enforced", AsyncMock(side_effect=RuntimeError("x"))
        ),
        patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)) as purge,
    ):
        count = await coordinator.retention.async_run_retention(
            include_drop=False, include_daily=True
        )
    assert count == 1
    assert purge.await_args.args[1:] == ([home["power"]], 1)


async def test_preview_names_own_rules_and_protected_entities(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """A dry run counts what the rule would cut and saves nothing."""
    coordinator = (await setup_entry(hass)).runtime_data
    home = await _home(hass)
    await _dashboard(hass, home["power"], 168)
    coordinator.store.data.retention[home["energy"]] = "7"
    # the device has its own rule: an integration rule does not reach its entities
    coordinator.store.data.group_rules = {}
    client = await hass_ws_client(hass)
    res = await _ws(
        client,
        {"type": f"{DOMAIN}/group_rule", "key": "integration:plug", "tier": "3", "dry_run": True},
    )
    result = res["result"]
    assert result["entities"] == 1
    assert result["own"] == [home["energy"]]
    assert result["protected"] == [home["power"]]
    assert coordinator.store.data.group_rules == {}
    coordinator.store.data.group_rules = {f"device:{home['device']}": "7"}
    res = await _ws(
        client,
        {"type": f"{DOMAIN}/group_rule", "key": "integration:plug", "tier": "3", "dry_run": True},
    )
    assert sorted(res["result"]["own"]) == sorted([home["energy"], home["power"]])
    assert res["result"]["entities"] == 1


async def test_rule_removed_also_when_its_integration_is_gone(hass: HomeAssistant) -> None:
    """Setting checks key and tier; removing works for a device or integration that is gone."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _home(hass)
    with pytest.raises(HomeAssistantError):
        await coordinator.async_group_rule("integration:nothing", "1")
    with pytest.raises(HomeAssistantError):
        await coordinator.async_group_rule("device:nothing", "1")
    with pytest.raises(HomeAssistantError):
        await coordinator.async_group_rule("integration:plug", "default")
    with pytest.raises(HomeAssistantError):
        await coordinator.async_group_rule("area:kitchen", "1")
    coordinator.store.data.group_rules = {"integration:gone": "1"}
    res = await coordinator.async_group_rule("integration:gone", None)
    assert res["rules"] == {}
    assert coordinator.store.data.history[-1]["details"]["previous"] == "1"


async def test_a_removed_device_takes_its_rule_along(hass: HomeAssistant) -> None:
    """A re-paired device is a new one: the old rule must not linger."""
    coordinator = (await setup_entry(hass)).runtime_data
    home = await _home(hass)
    coordinator.store.data.group_rules = {f"device:{home['device']}": "1", "integration:x": "7"}
    dr.async_get(hass).async_remove_device(home["device"])
    await hass.async_block_till_done()
    assert coordinator.store.data.group_rules == {"integration:x": "7"}
    assert coordinator.store.data.history[-1]["details"]["gone"] is True
    assert coordinator.group_rules.forget_device("nothing") is False


async def test_entity_list_names_the_rule(hass: HomeAssistant) -> None:
    """The panel's list carries the rule an entity follows, and the rules themselves."""
    coordinator = (await setup_entry(hass)).runtime_data
    home = await _home(hass)
    coordinator.store.data.group_rules = {"integration:plug": "3"}
    hass.states.async_set(home["loose"], "1")
    hass.states.async_set(home["energy"], "1")
    coordinator.tiers.set_tier(home["energy"], TIER_STANDARD)
    listing = await coordinator.entity_list.async_entity_rows()
    row = next(r for r in listing["rows"] if r["entity_id"] == home["loose"])
    assert row["group"] == {
        "tier": "3",
        "rule": "integration:plug",
        "protected": False,
        "unknown": False,
    }
    standard = next(r for r in listing["rows"] if r["entity_id"] == home["energy"])
    assert standard["tier"] == TIER_STANDARD
    _helper(hass, home["loose"])
    coordinator.usage.invalidate()
    listing = await coordinator.entity_list.async_entity_rows()
    row = next(r for r in listing["rows"] if r["entity_id"] == home["loose"])
    assert row["group"]["protected"] is True
    assert listing["group_rules"] == {"integration:plug": "3"}


async def test_entity_list_names_the_rules_that_lose(hass: HomeAssistant) -> None:
    """Every rule that names an entity but does not apply is listed as overridden."""
    coordinator = (await setup_entry(hass)).runtime_data
    home = await _home(hass)
    coordinator.store.data.group_rules = {
        f"device:{home['device']}": "1",
        "integration:plug": "3",
    }
    coordinator.store.data.auto_applied = [home["energy"]]
    for entity_id in home.values():
        if entity_id.startswith("sensor."):
            hass.states.async_set(entity_id, "1")
    coordinator.tiers.set_tier(home["energy"], "7")
    rows = {r["entity_id"]: r for r in (await coordinator.entity_list.async_entity_rows())["rows"]}
    device = {"tier": "1", "rule": f"device:{home['device']}"}
    integration = {"tier": "3", "rule": "integration:plug"}
    # the device's rule applies, the integration's loses
    assert rows[home["power"]]["group"]["rule"] == device["rule"]
    assert rows[home["power"]]["overridden"] == [integration]
    assert rows[home["power"]]["auto"] is False
    # its own tier beats both, and it came from the rule for its kind of sensor
    assert rows[home["energy"]]["overridden"] == [device, integration]
    assert rows[home["energy"]]["auto"] is True
    # only the integration names it, and that rule applies
    assert rows[home["loose"]]["overridden"] == []
    coordinator.store.data.group_rules = {}
    rows = {r["entity_id"]: r for r in (await coordinator.entity_list.async_entity_rows())["rows"]}
    assert rows[home["energy"]]["overridden"] == []


def test_store_keeps_only_valid_rules() -> None:
    """Rules round-trip; unknown tiers are dropped on load; opt-outs and renames too."""
    data = ManagerData.from_dict(
        {
            "group_rules": {"device:a": "1", "integration:b": "forever"},
            "group_optout": ["sensor.b", "sensor.a"],
            "renamed": [["sensor.old", "sensor.new", 5.0], ["bad"], "x"],
        }
    )
    assert data.group_rules == {"device:a": "1"}
    again = ManagerData.from_dict(data.as_dict())
    assert again.group_rules == {"device:a": "1"}
    assert again.group_optout == ["sensor.a", "sensor.b"]
    assert again.renamed == [["sensor.old", "sensor.new", 5.0]]
    # hand-edited or broken stored values load as empty instead of stopping the setup
    broken = ManagerData.from_dict(
        {"group_rules": ["x"], "event_retention": "y", "renamed": {"a": "b"}, "retention": 3}
    )
    assert (broken.group_rules, broken.event_retention, broken.renamed) == ({}, {}, [])
    assert broken.retention == {}


async def test_removing_a_device_rule_that_falls_back_to_a_shorter_one_deletes_safely(
    hass: HomeAssistant,
) -> None:
    """Without its device rule an entity falls back to the shorter integration rule: that is a
    deletion, previewed, saved first and undoable, not left to the next run."""
    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    home = await _home(hass)
    key = f"device:{home['device']}"
    coordinator.store.data.group_rules = {"integration:plug": "drop", key: "7"}
    await _record(hass, home["power"], home["energy"])
    await coordinator.async_run_analysis()
    preview = await coordinator.async_group_rule(key, None, dry_run=True)
    assert preview["deletes"] == 2
    assert preview["safety"] is not None
    res = await coordinator.async_group_rule(key, None)
    await async_wait_recording_done(hass)
    assert res["undo"]["id"]
    assert await _rows(hass, home["power"]) == 0
    assert coordinator.store.data.group_rules == {"integration:plug": "drop"}
    await coordinator.undo.async_undo(res["undo"]["id"])
    await async_wait_recording_done(hass)
    assert await _rows(hass, home["power"]) == 3
    assert coordinator.store.data.group_rules == {"integration:plug": "drop", key: "7"}


async def test_an_own_tier_back_to_default_under_a_shorter_rule_deletes_safely(
    hass: HomeAssistant,
) -> None:
    """Own tier back to default (or the opt-out removed) while a rule reaches the entity."""
    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    home = await _home(hass)
    coordinator.store.data.group_rules = {"integration:plug": "drop"}
    coordinator.tiers.set_tier(home["power"], "7")
    coordinator.tiers.set_tier(home["energy"], TIER_STANDARD)
    await _record(hass, home["power"], home["energy"])
    await coordinator.async_run_analysis()
    draft = {home["power"]: "default", home["energy"]: "default"}
    preview = await coordinator.retention.async_apply_preview(retention=draft, excluded={})
    assert preview["entities"] == 2
    res = await coordinator.retention.async_apply_recorder_changes(retention=draft)
    await async_wait_recording_done(hass)
    assert res["undo"]["id"]
    assert await _rows(hass, home["power"]) == 0
    await coordinator.undo.async_undo(res["undo"]["id"])
    await async_wait_recording_done(hass)
    assert await _rows(hass, home["power"]) == 3
    assert coordinator.rules.tier_of(home["power"]) == "7"
    assert coordinator.rules.tier_of(home["energy"]) == TIER_STANDARD
    # the preview names the fallback again; an own tier longer than the rule deletes nothing
    again = await coordinator.retention.async_apply_preview(
        retention={home["power"]: "default"}, excluded={}
    )
    assert again["entities"] == 1
    longer = await coordinator.retention.async_apply_preview(
        retention={home["loose"]: "7"}, excluded={}
    )
    assert longer["entities"] == 0


async def test_a_purge_that_fails_half_way_keeps_its_undo(hass: HomeAssistant) -> None:
    """Rows already gone stay reachable: the entry with its Undo is written also on failure,
    and a restart in the middle keeps it too (it is in the running note)."""
    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    home = await _home(hass)
    await _record(hass, home["power"], home["energy"])
    await coordinator.async_run_analysis()
    real = database_mod.async_purge_entities
    notes: list[dict] = []
    original = coordinator.store.async_mark_running

    async def mark(action, details):  # noqa: ANN001, ANN202 - spy
        notes.append(dict(details))
        await original(action, details)

    async def boom(hass_, ids, keep, **kw):  # noqa: ANN001, ANN202
        await real(hass_, ids, keep, **kw)
        raise HomeAssistantError("recorder hiccup")

    with (
        patch.object(database_mod, "async_purge_entities", boom),
        patch.object(coordinator.store, "async_mark_running", mark),
        pytest.raises(HomeAssistantError),
    ):
        await coordinator.async_group_rule(f"device:{home['device']}", "drop")
    log = coordinator.store.data.history[-1]
    assert log["details"]["failed"] == "recorder hiccup"
    undo_id = log["details"]["undo"]["id"]
    assert undo_id in coordinator.store.data.undo_meta
    assert notes[-1]["undo"]["id"] == undo_id
    await coordinator.undo.async_undo(undo_id)
    await async_wait_recording_done(hass)
    assert await _rows(hass, home["power"]) == 3


async def test_the_hourly_run_reads_no_usage_without_a_last_hour_rule(hass: HomeAssistant) -> None:
    """Only "last hour only" runs hourly: without such a rule nothing is scanned each hour."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _home(hass)
    coordinator.store.data.group_rules = {"integration:plug": "7"}
    with patch.object(coordinator.usage, "async_get", AsyncMock(return_value={})) as usage:
        await coordinator.retention.async_run_retention(include_drop=True, include_daily=False)
    usage.assert_not_awaited()


async def test_a_rule_set_while_undo_restores_stays(hass: HomeAssistant) -> None:
    """Someone sets another rule for the device while the rows come back: Undo keeps it."""
    from custom_components.storage_manager import undo_service as undo_service_mod
    from custom_components.storage_manager.recorder_tasks import async_run_on_recorder

    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    home = await _home(hass)
    await _record(hass, home["power"], home["energy"])
    await coordinator.async_run_analysis()
    key = f"device:{home['device']}"
    res = await coordinator.async_group_rule(key, "drop")
    await async_wait_recording_done(hass)
    real = async_run_on_recorder

    async def meanwhile(*args, **kwargs):
        coordinator.store.data.group_rules[key] = "7"
        return await real(*args, **kwargs)

    with (
        patch.object(undo_service_mod, "async_run_on_recorder", meanwhile),
        patch.object(coordinator, "schedule_reanalysis"),
    ):
        await coordinator.undo.async_undo(res["undo"]["id"])
    assert coordinator.store.data.group_rules == {key: "7"}


def _undo_preview() -> dict[str, Any]:
    """An Undo whose rows are already back: only its settings count here."""
    return {
        "schema_ok": True,
        "free": 1,
        "need": 0,
        "moved": None,
        "enable": [],
        "created": 0,
        "statistics_on": [],
        "retention": {},
        "include": [],
        "statistics_limits": False,
        "group_rules": {},
        "event_retention": {},
    }


async def _purged_keep(coordinator, entity_id: str) -> list[int]:
    """Keep days the next nightly run purges ``entity_id`` to."""
    calls: list[int] = []

    async def capture(hass, ids, keep_days):
        if entity_id in ids:
            calls.append(keep_days)
        return 0

    with patch.object(database_mod, "async_purge_entities", capture):
        await coordinator.retention.async_run_retention(include_drop=True, include_daily=True)
    return calls


async def _undo_settings_only(coordinator, undo_id: str) -> None:
    from custom_components.storage_manager import undo_service as undo_service_mod

    with (
        patch.object(coordinator.undo, "async_preview", AsyncMock(return_value=_undo_preview())),
        patch.object(undo_service_mod, "async_run_on_recorder", AsyncMock(return_value=True)),
        patch.object(coordinator, "schedule_reanalysis"),
    ):
        await coordinator.undo.async_undo(undo_id)


async def test_undo_keeps_an_own_tier_a_shorter_rule_would_replace(hass: HomeAssistant) -> None:
    """An entity's own 7 days (undoable), then a 1-day rule for its integration
    (its own tier wins). Undoing the 7 days would hand it to the rule and the
    nightly run would delete history nobody chose: its own tier stays."""
    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    home = await _home(hass)
    x = home["loose"]
    await _record(hass, x, home["power"])
    await coordinator.async_run_analysis()
    with (
        patch.object(
            coordinator.undo_files,
            "async_protect",
            AsyncMock(return_value={"id": "abc1", "rows": {"states": 3}}),
        ),
        patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)),
    ):
        await coordinator.retention.async_apply_recorder_changes(retention={x: "7"})
    with patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)):
        assert (await coordinator.async_group_rule("integration:plug", "1"))["blocked"] is None
    assert await _purged_keep(coordinator, x) == [7]
    entry = coordinator.undo_files.entry("abc1")
    _back, kept, again = await coordinator.undo.async_without_shortening(
        coordinator.undo.settings_back(entry, 0)
    )
    assert kept == 1, "the dialog says one setting stays"
    assert again == 1, "and that its history older than 7 days goes again"
    await _undo_settings_only(coordinator, "abc1")
    assert coordinator.rules.tier_of(x) == "7"
    assert await _purged_keep(coordinator, x) == [7]


async def test_undo_keeps_a_device_rule_a_shorter_integration_rule_would_replace(
    hass: HomeAssistant,
) -> None:
    """A 3-day device rule (undoable), then a 1-day rule for its integration.
    Undoing the device rule would drop its entities to one day: it stays."""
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
    assert await _purged_keep(coordinator, home["power"]) == [3]
    _back, kept, again = await coordinator.undo.async_without_shortening(
        coordinator.undo.settings_back(coordinator.undo_files.entry("abc2"), 0)
    )
    assert kept == 1
    assert again >= 1, "the dialog says their restored history older than 3 days goes again"
    await _undo_settings_only(coordinator, "abc2")
    assert coordinator.store.data.group_rules.get(key) == "3"
    assert await _purged_keep(coordinator, home["power"]) == [3]


async def test_undo_still_puts_back_what_lengthens(hass: HomeAssistant) -> None:
    """Without a shorter rule meanwhile, the own tier goes back as before."""
    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    home = await _home(hass)
    x = home["loose"]
    await _record(hass, x)
    await coordinator.async_run_analysis()
    with (
        patch.object(
            coordinator.undo_files,
            "async_protect",
            AsyncMock(return_value={"id": "abc3", "rows": {"states": 3}}),
        ),
        patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)),
    ):
        await coordinator.retention.async_apply_recorder_changes(retention={x: "1"})
    await _undo_settings_only(coordinator, "abc3")
    assert coordinator.rules.tier_of(x) == "default"


async def _own_tier_change(coordinator, x: str, tier: str, uid: str) -> None:
    with (
        patch.object(
            coordinator.undo_files,
            "async_protect",
            AsyncMock(return_value={"id": uid, "rows": {"states": 3}}),
        ),
        patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)),
    ):
        res = await coordinator.retention.async_apply_recorder_changes(retention={x: tier})
    assert res["blocked"] is None


async def test_undo_judges_rules_as_set_while_usage_is_unreadable(hass: HomeAssistant) -> None:
    """Unreadable use protects every entity from rules for now; the Undo check
    must not take that as "not shorter": once use is readable the rule applies."""
    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    home = await _home(hass)
    x = home["loose"]
    await _record(hass, x, home["power"])
    await coordinator.async_run_analysis()
    await _own_tier_change(coordinator, x, "1", "ab1")
    with patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)):
        assert (await coordinator.async_group_rule("integration:plug", "drop"))["blocked"] is None
    with patch.object(coordinator.usage, "async_get", AsyncMock(side_effect=RuntimeError("x"))):
        _back, kept, _again = await coordinator.undo.async_without_shortening(
            coordinator.undo.settings_back(coordinator.undo_files.entry("ab1"), 0)
        )
        await _undo_settings_only(coordinator, "ab1")
    assert kept == 1
    assert await _purged_keep(coordinator, x) == [1]


async def test_undo_checks_again_for_a_rule_set_while_the_rows_come_back(
    hass: HomeAssistant,
) -> None:
    """A rule that deletes nothing at once needs no lock: one set during the
    restore is checked before the settings go back."""
    from custom_components.storage_manager import undo_service as undo_service_mod

    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    home = await _home(hass)
    x = home["loose"]
    await _record(hass, x)
    await coordinator.async_run_analysis()
    coordinator.tiers.set_tier(home["power"], "7")
    coordinator.tiers.set_tier(home["energy"], "7")
    await _own_tier_change(coordinator, x, "3", "ab2")

    async def meanwhile(*args, **kwargs):
        await coordinator.async_group_rule("integration:plug", "drop")
        return True

    with (
        patch.object(coordinator.undo, "async_preview", AsyncMock(return_value=_undo_preview())),
        patch.object(undo_service_mod, "async_run_on_recorder", meanwhile),
        patch.object(coordinator, "schedule_reanalysis"),
    ):
        await coordinator.undo.async_undo("ab2")
    assert await _purged_keep(coordinator, x) == [3]


async def test_undo_counts_entities_whose_restored_history_goes_again(hass: HomeAssistant) -> None:
    """An exclusion lifted under a newer "last hour only" rule, and a tier
    changed again since: their restored history goes with the nightly run,
    and the dialog says how many."""
    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    home = await _home(hass)
    x = home["power"]
    await _record(hass, x, home["energy"], home["loose"])
    await coordinator.async_run_analysis()
    with (
        patch.object(
            coordinator.undo_files,
            "async_protect",
            AsyncMock(return_value={"id": "ab3", "rows": {"states": 3}}),
        ),
        patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)),
    ):
        await coordinator.retention.async_apply_recorder_changes(excluded={x: True})
    with patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)):
        await coordinator.async_group_rule(f"device:{home['device']}", "drop")
    _back, _kept, again = await coordinator.undo.async_without_shortening(
        coordinator.undo.settings_back(coordinator.undo_files.entry("ab3"), 0)
    )
    assert again == 1
    # older change first: its tier changed since, the newer one stays in force
    y = home["loose"]
    await _own_tier_change(coordinator, y, "3", "ab4")
    await _own_tier_change(coordinator, y, "drop", "ab5")
    _back, _kept, again = await coordinator.undo.async_without_shortening(
        coordinator.undo.settings_back(coordinator.undo_files.entry("ab4"), 0)
    )
    assert again == 1
    # nothing shorter than the standard afterwards: nothing to say
    z = home["energy"]
    coordinator.store.data.group_rules.clear()
    await _own_tier_change(coordinator, z, "1", "ab6")
    _back, _kept, again = await coordinator.undo.async_without_shortening(
        coordinator.undo.settings_back(coordinator.undo_files.entry("ab6"), 0)
    )
    assert again == 0


async def test_undo_of_a_rule_counts_its_entities_whose_history_goes_again(
    hass: HomeAssistant,
) -> None:
    """A 7-day integration rule (undoable), then a 1-day rule for a device of
    it: undoing the integration rule leaves the device's entities at one day,
    and the dialog counts them (it said nothing for an Undo of a rule)."""
    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    home = await _home(hass)
    await _record(hass, home["power"], home["energy"], home["loose"])
    await coordinator.async_run_analysis()
    with (
        patch.object(
            coordinator.undo_files,
            "async_protect",
            AsyncMock(return_value={"id": "abe2", "rows": {"states": 3}}),
        ),
        patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)),
    ):
        assert (await coordinator.async_group_rule("integration:plug", "7"))["blocked"] is None
    with patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)):
        await coordinator.async_group_rule(f"device:{home['device']}", "1")
    _back, kept, again = await coordinator.undo.async_without_shortening(
        coordinator.undo.settings_back(coordinator.undo_files.entry("abe2"), 0)
    )
    assert kept == 0
    assert again == 2
    await _undo_settings_only(coordinator, "abe2")
    assert await _purged_keep(coordinator, home["power"]) == [1]


async def test_undo_counts_the_entities_of_a_rule_changed_again_since(
    hass: HomeAssistant,
) -> None:
    """A 3-day integration rule (undoable), changed to one day since: the Undo
    leaves it as it is now, and the dialog still counts its entities, whose
    restored history the nightly run deletes again."""
    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    home = await _home(hass)
    await _record(hass, home["power"], home["energy"], home["loose"])
    await coordinator.async_run_analysis()
    with (
        patch.object(
            coordinator.undo_files,
            "async_protect",
            AsyncMock(return_value={"id": "abe3", "rows": {"states": 3}}),
        ),
        patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)),
    ):
        assert (await coordinator.async_group_rule("integration:plug", "3"))["blocked"] is None
    with patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)):
        await coordinator.async_group_rule("integration:plug", "1")
    back = coordinator.undo.settings_back(coordinator.undo_files.entry("abe3"), 0)
    # changed since: not put back, but still the change's rule
    assert back["group_rules"] == {}
    assert back["rule_keys"] == ["integration:plug"]
    _back, kept, again = await coordinator.undo.async_without_shortening(back)
    assert kept == 0
    assert again == 3
    # without the key the members would go uncounted
    _back, _kept, again = await coordinator.undo.async_without_shortening({**back, "rule_keys": []})
    assert again == 0


# A day's notice before a rule first cuts older history (idea from RS DB Hygiene Manager)


def _aged(coordinator: Any, *entity_ids: str, days: float = 30) -> None:
    """The analysis saw history of these entities ``days`` back."""
    now = dt_util.utcnow().timestamp()
    entities = {e: {"rows": 100, "rows_24h": 10, "oldest": now - days * 86400} for e in entity_ids}
    coordinator.store.data.analysis = {"generated_at": now, "entities": entities}


async def _due(coordinator: Any) -> dict[str, str]:
    coordinator.usage.invalidate()
    return await coordinator.rules_enforced.async_due()


async def test_a_rule_waits_a_day_before_it_first_cuts_older_history(
    hass: HomeAssistant,
) -> None:
    """A member that is new to a rule and has older history waits, with a repair issue."""
    coordinator = (await setup_entry(hass)).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    home = await _home(hass)
    _aged(coordinator, home["power"], home["energy"], home["loose"])
    device = f"device:{home['device']}"
    coordinator.store.data.group_rules = {device: "3"}
    # the first run after an update knows what is enforced: nothing waits
    coordinator.store.data.rule_watch = None
    assert set(await _due(coordinator)) == {home["power"], home["energy"]}
    assert coordinator.rules_enforced.waiting() == []

    # the integration's rule now also reaches the loose sensor: it waits
    coordinator.store.data.group_rules = {device: "3", "integration:plug": "7"}
    assert set(await _due(coordinator)) == {home["power"], home["energy"]}
    assert [e for e, _ in coordinator.rules_enforced.waiting()] == [home["loose"]]
    coordinator.async_update_listeners()
    issue = ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_RULE_NOTICE)
    assert issue is not None
    assert issue.translation_placeholders == {"count": "1", "entities": home["loose"]}

    # a day later it is cut, and the notice goes
    coordinator.store.data.rule_watch["pending"][home["loose"]] -= NOTICE_SECONDS
    assert set(await _due(coordinator)) == set(home.values()) - {home["device"]}
    assert coordinator.rules_enforced.waiting() == []
    coordinator.async_update_listeners()
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_RULE_NOTICE) is None

    # a shorter tier than the last run kept is noticed too
    coordinator.store.data.group_rules = {device: "1", "integration:plug": "7"}
    assert set(await _due(coordinator)) == {home["loose"]}
    assert {e for e, _ in coordinator.rules_enforced.waiting()} == {home["power"], home["energy"]}

    # leaving the rule forgets it: coming back is new again
    coordinator.store.data.group_rules = {device: "3"}
    await _due(coordinator)
    assert home["loose"] not in coordinator.store.data.rule_watch["seen"]
    assert coordinator.rules_enforced.waiting() == []


async def test_young_history_and_a_previewed_change_are_not_held(hass: HomeAssistant) -> None:
    """A new entity has nothing old to lose; a change the user previewed was seen already."""
    coordinator = (await setup_entry(hass)).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    home = await _home(hass)
    coordinator.store.data.rule_watch = {"seen": {}, "pending": {}}
    device = f"device:{home['device']}"
    coordinator.store.data.group_rules = {device: "3"}
    # no analysis yet: the registry says both were created just now
    coordinator.store.data.analysis = None
    assert set(await _due(coordinator)) == {home["power"], home["energy"]}
    # history younger than the rule keeps, by the analysis
    coordinator.store.data.group_rules = {device: "3", "integration:plug": "3"}
    _aged(coordinator, home["loose"], days=1)
    assert home["loose"] in await _due(coordinator)
    # "last hour only": any history is older, so it waits
    coordinator.store.data.rule_watch = {"seen": {}, "pending": {}}
    coordinator.store.data.group_rules = {device: "drop"}
    assert await _due(coordinator) == {}
    # a cut the user previewed counts as seen
    coordinator.rules_enforced.mark_cut({0: [home["power"], home["energy"]]})
    assert set(await _due(coordinator)) == {home["power"], home["energy"]}
    assert coordinator.rules_enforced.waiting() == []
    # before the first run there is nothing to mark
    coordinator.store.data.rule_watch = None
    coordinator.rules_enforced.mark_cut({0: [home["power"]]})
    assert coordinator.store.data.rule_watch is None


async def test_a_set_rule_after_its_preview_is_not_held(hass: HomeAssistant) -> None:
    """Setting a rule in the panel cuts after the preview: the next run does not hold it."""
    coordinator = (await setup_entry(hass)).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    home = await _home(hass)
    _aged(coordinator, home["power"], home["energy"])
    coordinator.store.data.rule_watch = {"seen": {}, "pending": {}}
    for entity_id in (home["power"], home["energy"]):
        hass.states.async_set(entity_id, "1")
    await async_wait_recording_done(hass)
    with patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)):
        await coordinator.group_rules.async_set(f"device:{home['device']}", "1")
    assert set(await _due(coordinator)) == {home["power"], home["energy"]}


async def test_the_notice_survives_a_clock_set_back_and_damaged_storage() -> None:
    """A noticed time in the future counts afresh; damaged stored values load safely."""
    load = ManagerData.from_dict
    assert load({}).rule_watch is None
    assert load({"rule_watch": "x"}).rule_watch is None
    assert load(
        {"rule_watch": {"seen": {"a": 3, "b": "x", "c": True}, "pending": {"a": 5, "b": -1}}}
    ).rule_watch == {"seen": {"a": 3}, "pending": {"a": 5.0}}
    assert load({"rule_watch": {"seen": [1]}}).rule_watch == {"seen": {}, "pending": {}}


async def test_a_notice_time_from_a_clock_that_ran_ahead_counts_afresh(
    hass: HomeAssistant,
) -> None:
    """A pending time later than now starts the day again instead of waiting for it."""
    coordinator = (await setup_entry(hass)).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    home = await _home(hass)
    _aged(coordinator, home["power"], home["energy"])
    now = dt_util.utcnow().timestamp()
    coordinator.store.data.rule_watch = {
        "seen": {},
        "pending": {home["power"]: now + 10 * 86400},
    }
    coordinator.store.data.group_rules = {f"device:{home['device']}": "3"}
    await _due(coordinator)
    assert coordinator.store.data.rule_watch["pending"][home["power"]] <= now + 60


async def test_the_preview_forecasts_what_the_members_hold_for_good(
    hass: HomeAssistant,
) -> None:
    """Bytes per row x rows per day x the days kept, without and with the change."""
    coordinator = (await setup_entry(hass)).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    home = await _home(hass)
    device = f"device:{home['device']}"
    coordinator.store.data.analysis = None
    assert (await coordinator.group_rules.async_preview(device, "3"))["forecast"] is None
    info = {"rows": 100, "rows_24h": 10, "est_state_bytes": 1000}  # 100 bytes a day
    coordinator.store.data.analysis = {
        "generated_at": 1,
        "entities": {home["power"]: dict(info), home["energy"]: dict(info), "sensor.x": {}},
    }
    standard = 10  # the recorder's default purge_keep_days
    fc = (await coordinator.group_rules.async_preview(device, "3"))["forecast"]
    assert fc == {"now": 2000, "before": 2 * 100 * standard, "after": 2 * 100 * 3}
    # "last hour only" keeps an hour; an own exclusion keeps nothing either way
    coordinator.store.data.excluded = [home["energy"]]
    fc = (await coordinator.group_rules.async_preview(device, "drop"))["forecast"]
    assert fc == {"now": 2000, "before": 100 * standard, "after": int(100 / 24)}
    # removing a rule: the members go back to the standard
    coordinator.store.data.excluded = []
    coordinator.store.data.group_rules = {device: "1"}
    fc = (await coordinator.group_rules.async_preview(device, None))["forecast"]
    assert fc == {"now": 2000, "before": 2 * 100 * 1, "after": 2 * 100 * standard}
    # a tier never keeps more than the standard
    coordinator.store.data.group_rules = {}
    recorder = get_instance(hass)
    with patch.object(recorder, "keep_days", 5):
        fc = (await coordinator.group_rules.async_preview(device, "7"))["forecast"]
    assert fc == {"now": 2000, "before": 2 * 100 * 5, "after": 2 * 100 * 5}


async def test_the_forecast_counts_a_quiet_day_as_the_others(hass: HomeAssistant) -> None:
    """1000 bytes over 10 days, none today: 100 bytes a day all the same."""
    coordinator = (await setup_entry(hass)).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    home = await _home(hass)
    door = {
        "rows": 100,
        "rows_24h": 0,
        "oldest": time.time() - 10 * 86400,
        "est_state_bytes": 1000,
    }
    coordinator.store.data.analysis = {"generated_at": 1, "entities": {home["power"]: door}}
    fc = (await coordinator.group_rules.async_preview(f"device:{home['device']}", "3"))["forecast"]
    assert fc["before"] == pytest.approx(1000, abs=1)
    assert fc["after"] == pytest.approx(300, abs=1)


# "Don't record" as a rule per device or integration (idea from GUI Recorder)


async def _with_packages(hass: HomeAssistant) -> Any:
    """Storage Manager set up with a packages folder, its rules allowed to act."""
    config_dir = Path(hass.config.config_dir)
    (config_dir / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n", encoding="utf-8"
    )
    coordinator = (await setup_entry(hass)).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator.mark_started()
    coordinator._running_since -= 3600  # noqa: SLF001 - past the grace time
    return coordinator


def _package(hass: HomeAssistant) -> str:
    path = Path(hass.config.config_dir) / "packages" / PACKAGE_FILE
    return path.read_text(encoding="utf-8") if path.exists() else ""


async def test_a_device_rule_can_stop_recording(hass: HomeAssistant) -> None:
    """Its entities go into the package file, their history after the preview; a reader protects."""
    coordinator = await _with_packages(hass)
    home = await _home(hass)
    await _dashboard(hass, home["power"], 2)  # two hours of history on a card
    for entity_id in (home["power"], home["energy"]):
        hass.states.async_set(entity_id, "1")
    await async_wait_recording_done(hass)
    device = f"device:{home['device']}"
    preview = await coordinator.group_rules.async_preview(device, TIER_EXCLUDED)
    assert preview["protected"] == [home["power"]]
    assert preview["by_tier"] == {"0": [home["energy"]]}
    assert preview["forecast"] is None or preview["forecast"]["after"] == 0
    purge = AsyncMock(return_value=0)
    with patch.object(database_mod, "async_purge_entities", purge):
        await coordinator.group_rules.async_set(device, TIER_EXCLUDED)
    assert purge.await_args.args[1:] == ([home["energy"]], 0)
    assert coordinator.store.data.rule_excluded == [home["energy"]]
    assert home["energy"] in _package(hass) and home["power"] not in _package(hass)
    assert coordinator.recorder_settings.status()["restart_required"] is True
    rows = {r["entity_id"]: r for r in (await coordinator.entity_list.async_entity_rows())["rows"]}
    assert rows[home["energy"]]["group"]["tier"] == TIER_EXCLUDED
    assert rows[home["power"]]["group"]["protected"] is True

    # the card goes: the nightly run excludes it too, a new entity of the device as well
    await _dashboard(hass, home["energy"], 2)
    reg = er.async_get(hass)
    new = reg.async_get_or_create(
        "sensor", "plug", "n", suggested_object_id="washer_new", device_id=home["device"]
    ).entity_id
    coordinator.usage.invalidate()
    with patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)):
        await coordinator.retention.async_run_retention(include_drop=False, include_daily=True)
    # the energy sensor is now read by the card: no longer excluded
    assert coordinator.store.data.rule_excluded == sorted([home["power"], new])
    assert new in _package(hass) and home["energy"] not in _package(hass)

    # removing the rule records them all again
    with patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)):
        await coordinator.group_rules.async_set(device, None)
    assert coordinator.store.data.rule_excluded == []
    assert home["power"] not in _package(hass)


async def test_dont_record_waits_while_in_doubt_and_needs_packages(hass: HomeAssistant) -> None:
    """Unknown use neither adds nor lifts; right after a start nothing is added; no packages, no rule."""
    coordinator = await _with_packages(hass)
    home = await _home(hass)
    device = f"device:{home['device']}"
    coordinator.store.data.group_rules = {device: TIER_EXCLUDED}
    coordinator.store.data.rule_excluded = [home["power"]]

    async def unknown(entity_ids: set[str]) -> dict[str, Any]:
        return {e: EntityUsage(implausible=True) for e in entity_ids}

    with patch.object(coordinator.usage, "async_get", unknown):
        assert await coordinator.group_rules.async_refresh_excluded() is False
    assert coordinator.store.data.rule_excluded == [home["power"]]
    with patch.object(coordinator.usage, "async_get", AsyncMock(side_effect=RuntimeError("x"))):
        assert await coordinator.group_rules.async_refresh_excluded() is False
    # not yet allowed to act: the energy sensor is not added
    coordinator._running_since = None  # noqa: SLF001 - starting
    coordinator.usage.invalidate()
    assert await coordinator.group_rules.async_refresh_excluded() is False
    coordinator.mark_started()
    coordinator._running_since -= 3600  # noqa: SLF001
    coordinator.usage.invalidate()
    assert await coordinator.group_rules.async_refresh_excluded() is True
    assert coordinator.store.data.rule_excluded == sorted([home["power"], home["energy"]])
    # an own setting takes an entity out of the rule
    coordinator.tiers.set_tier(home["power"], TIER_STANDARD)
    assert await coordinator.group_rules.async_refresh_excluded() is True
    assert coordinator.store.data.rule_excluded == [home["energy"]]
    # nothing reached, nothing excluded: nothing to do
    coordinator.store.data.group_rules = {}
    coordinator.store.data.rule_excluded = []
    assert await coordinator.group_rules.async_refresh_excluded() is False
    with (
        patch.object(type(coordinator.packages), "available", False),
        pytest.raises(HomeAssistantError, match="packages"),
    ):
        await coordinator.group_rules.async_preview(device, TIER_EXCLUDED)


def test_a_dont_record_rule_is_stored_and_follows_a_rename() -> None:
    """The tier survives a reload; the excluded list round-trips."""
    data = ManagerData.from_dict(
        {"group_rules": {"device:a": TIER_EXCLUDED}, "rule_excluded": ["sensor.b", "sensor.a"]}
    )
    again = ManagerData.from_dict(data.as_dict())
    assert again.group_rules == {"device:a": TIER_EXCLUDED}
    assert again.rule_excluded == ["sensor.a", "sensor.b"]


async def test_dont_record_keeps_what_needs_statistics(hass: HomeAssistant) -> None:
    """A statistics card needs the long-term statistics: "don't record" leaves it, a tier does not."""
    coordinator = await _with_packages(hass)
    home = await _home(hass)
    from homeassistant.components.lovelace.const import LOVELACE_DATA  # noqa: PLC0415

    assert await async_setup_component(hass, "lovelace", {})
    card = {"type": "statistics-graph", "entities": [home["energy"]]}
    await hass.data[LOVELACE_DATA].dashboards[None].async_save({"views": [{"cards": [card]}]})
    device = f"device:{home['device']}"
    info = {"rows": 100, "rows_24h": 10, "est_state_bytes": 1000}
    coordinator.store.data.analysis = {
        "generated_at": 1,
        "entities": {home["power"]: dict(info), home["energy"]: dict(info)},
    }
    preview = await coordinator.group_rules.async_preview(device, TIER_EXCLUDED)
    assert preview["protected"] == [home["energy"]]
    # the protected one keeps the standard; the other holds nothing any more
    assert preview["forecast"]["after"] == 100 * 10
    preview = await coordinator.group_rules.async_preview(device, "1")
    assert preview["protected"] == []


async def test_the_panel_can_ask_for_a_dont_record_rule(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """The WebSocket command takes the tier: the panel's dialog gets its preview."""
    coordinator = await _with_packages(hass)
    home = await _home(hass)
    client = await hass_ws_client(hass)
    res = await _ws(
        client,
        {
            "type": f"{DOMAIN}/group_rule",
            "key": f"device:{home['device']}",
            "tier": TIER_EXCLUDED,
            "dry_run": True,
        },
    )
    assert res["success"], res
    assert res["result"]["tier"] == TIER_EXCLUDED
    assert coordinator.store.data.group_rules == {}


async def test_undo_of_a_dont_record_rule_records_again(hass: HomeAssistant) -> None:
    """Undo brings the rows back and takes the entities out of the package file again."""
    config_dir = Path(hass.config.config_dir)
    (config_dir / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n", encoding="utf-8"
    )
    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator.mark_started()
    coordinator._running_since -= 3600  # noqa: SLF001 - past the grace time
    home = await _home(hass)
    await _record(hass, home["power"], home["energy"])
    await coordinator.async_run_analysis()
    key = f"device:{home['device']}"
    res = await coordinator.async_group_rule(key, TIER_EXCLUDED)
    await async_wait_recording_done(hass)
    assert res["undo"]["id"]
    assert await _rows(hass, home["power"]) == 0
    assert coordinator.store.data.rule_excluded == sorted([home["power"], home["energy"]])
    assert home["power"] in _package(hass)
    await coordinator.undo.async_undo(res["undo"]["id"])
    await async_wait_recording_done(hass)
    assert await _rows(hass, home["power"]) == 3
    assert coordinator.store.data.group_rules == {}
    assert coordinator.store.data.rule_excluded == []
    assert home["power"] not in _package(hass)


async def test_dont_record_leaves_an_entity_on_an_unknown_custom_card(hass: HomeAssistant) -> None:
    """A custom card of an unknown kind may draw history: the rule leaves its entity."""
    coordinator = await _with_packages(hass)
    home = await _home(hass)
    from homeassistant.components.lovelace.const import LOVELACE_DATA  # noqa: PLC0415

    assert await async_setup_component(hass, "lovelace", {})
    card = {"type": "custom:plotly-graph", "entities": [{"entity": home["power"]}]}
    await hass.data[LOVELACE_DATA].dashboards[None].async_save({"views": [{"cards": [card]}]})
    preview = await coordinator.group_rules.async_preview(f"device:{home['device']}", TIER_EXCLUDED)
    assert preview["protected"] == [home["power"]]


async def test_a_run_while_the_use_is_in_doubt_does_not_restart_the_notice(
    hass: HomeAssistant,
) -> None:
    """Protected only for the moment: what the runs knew stays known, no new notice later."""
    coordinator = (await setup_entry(hass)).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    home = await _home(hass)
    _aged(coordinator, home["power"], home["energy"])
    coordinator.store.data.group_rules = {f"device:{home['device']}": "3"}
    coordinator.store.data.rule_watch = None
    await _due(coordinator)

    async def unknown(entity_ids: set[str]) -> dict[str, Any]:
        return {e: EntityUsage(implausible=True) for e in entity_ids}

    with patch.object(coordinator.usage, "async_get", unknown):
        assert await coordinator.rules_enforced.async_due() == {}
    assert set(coordinator.store.data.rule_watch["seen"]) == {home["power"], home["energy"]}
    assert set(await _due(coordinator)) == {home["power"], home["energy"]}
    assert coordinator.rules_enforced.waiting() == []


async def test_dont_record_set_right_after_a_start_excludes_what_the_preview_cut(
    hass: HomeAssistant,
) -> None:
    """The user saw the preview: its entities go into the package file at once."""
    coordinator = await _with_packages(hass)
    home = await _home(hass)
    coordinator._running_since = None  # noqa: SLF001 - just started: rules may not act yet
    with patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)):
        await coordinator.group_rules.async_set(f"device:{home['device']}", TIER_EXCLUDED)
    assert coordinator.store.data.rule_excluded == sorted([home["power"], home["energy"]])
    assert home["power"] in _package(hass)


async def test_undo_puts_a_dont_record_rule_back(hass: HomeAssistant) -> None:
    """A rule changed from "don't record" to another tier: Undo brings "don't record" back."""
    coordinator = await _with_packages(hass)
    home = await _home(hass)
    key = f"device:{home['device']}"
    coordinator.store.data.group_rules = {key: "drop"}
    back = {"group_rules": {key: [TIER_EXCLUDED, "drop"]}}
    kept_back, kept, _again = await coordinator.undo.async_without_shortening(back)
    assert kept == 0
    assert kept_back["group_rules"] == {key: [TIER_EXCLUDED, "drop"]}
    coordinator.undo._apply_settings(back)  # noqa: SLF001
    assert coordinator.store.data.group_rules == {key: TIER_EXCLUDED}


async def test_a_notice_ends_when_its_entity_is_no_longer_reached(hass: HomeAssistant) -> None:
    """Rule removed or the entity set to the standard: the notice goes, its time is forgotten."""
    coordinator = (await setup_entry(hass)).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    home = await _home(hass)
    _aged(coordinator, home["power"], home["energy"])
    device = f"device:{home['device']}"
    coordinator.store.data.rule_watch = {"seen": {}, "pending": {}}
    coordinator.store.data.group_rules = {device: "3"}
    await _due(coordinator)
    assert {e for e, _ in coordinator.rules_enforced.waiting()} == {home["power"], home["energy"]}
    # set to the standard as the notice advises: gone from the notice at once
    coordinator.tiers.set_tier(home["power"], TIER_STANDARD)
    assert [e for e, _ in coordinator.rules_enforced.waiting()] == [home["energy"]]
    # the rule removed: the next run forgets the noticed time too
    coordinator.store.data.group_rules = {}
    assert coordinator.rules_enforced.waiting() == []
    await _due(coordinator)
    assert coordinator.store.data.rule_watch["pending"] == {}
    # a "don't record" rule is no cut by the runs: nothing waits, nothing raises
    coordinator.store.data.group_rules = {device: TIER_EXCLUDED}
    assert await _due(coordinator) == {home["energy"]: TIER_EXCLUDED}
    assert coordinator.rules_enforced.waiting() == []


async def test_a_removed_device_and_a_rename_update_the_package_file(hass: HomeAssistant) -> None:
    """A rename moves the exclusion to the new id; a removed device records its entities again."""
    coordinator = await _with_packages(hass)
    home = await _home(hass)
    key = f"device:{home['device']}"
    coordinator.store.data.group_rules = {key: TIER_EXCLUDED}
    coordinator.store.data.rule_excluded = sorted([home["power"], home["energy"]])
    await coordinator.async_sync_package()
    reg = er.async_get(hass)
    reg.async_update_entity(home["power"], new_entity_id="sensor.washer_watts")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert "sensor.washer_watts" in coordinator.store.data.rule_excluded
    assert "sensor.washer_watts" in _package(hass)
    assert home["power"] not in _package(hass)
    dr.async_get(hass).async_remove_device(home["device"])
    await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.store.data.group_rules == {}
    assert coordinator.store.data.rule_excluded == []
    assert "sensor.washer" not in _package(hass)


async def test_a_hand_edited_own_tier_does_not_break_the_preview(hass: HomeAssistant) -> None:
    """A stored value no tier knows keeps the standard instead of raising."""
    coordinator = (await setup_entry(hass)).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    home = await _home(hass)
    info = {"rows": 100, "rows_24h": 10, "est_state_bytes": 1000}
    coordinator.store.data.analysis = {"generated_at": 1, "entities": {home["power"]: info}}
    coordinator.store.data.retention[home["power"]] = "standard"
    fc = (await coordinator.group_rules.async_preview(f"device:{home['device']}", "1"))["forecast"]
    assert fc["before"] == 100 * 10


async def test_leftover_exclusions_go_with_the_nightly_run_and_a_rule_removed_meanwhile(
    hass: HomeAssistant,
) -> None:
    """No rule left: the night lifts what stayed excluded; a rule removed while the use is read counts."""
    coordinator = await _with_packages(hass)
    home = await _home(hass)
    coordinator.store.data.rule_excluded = [home["power"]]
    with patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)):
        await coordinator.retention.async_run_retention(include_drop=False, include_daily=True)
    assert coordinator.store.data.rule_excluded == []

    key = f"device:{home['device']}"
    coordinator.store.data.group_rules = {key: TIER_EXCLUDED}
    coordinator.store.data.rule_excluded = [home["power"]]

    async def removed_meanwhile(entity_ids: set[str]) -> dict[str, Any]:
        coordinator.store.data.group_rules = {}
        return {e: EntityUsage() for e in entity_ids}

    with patch.object(coordinator.usage, "async_get", removed_meanwhile):
        assert await coordinator.group_rules.async_refresh_excluded() is True
    assert coordinator.store.data.rule_excluded == []


async def test_a_failed_package_write_after_a_device_removal_is_logged(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """The next start or nightly run writes the file; the failure is said, not lost."""
    coordinator = await _with_packages(hass)
    home = await _home(hass)
    coordinator.store.data.group_rules = {f"device:{home['device']}": TIER_EXCLUDED}
    coordinator.store.data.rule_excluded = [home["power"]]
    with patch.object(coordinator, "async_sync_package", AsyncMock(side_effect=OSError("disk"))):
        dr.async_get(hass).async_remove_device(home["device"])
        await hass.async_block_till_done(wait_background_tasks=True)
    assert "Package file not rewritten after a device was removed" in caplog.text


async def test_dont_record_does_not_flip_while_the_energy_dashboard_is_unreadable(
    hass: HomeAssistant,
) -> None:
    """A total the unreadable Energy dashboard may read stays as it is, in or out."""
    coordinator = await _with_packages(hass)
    home = await _home(hass)
    coordinator.store.data.group_rules = {f"device:{home['device']}": TIER_EXCLUDED}
    coordinator.store.data.rule_excluded = [home["energy"]]

    async def energy_unknown(entity_ids: set[str]) -> dict[str, Any]:
        return {e: EntityUsage(energy=True, energy_unknown=True) for e in entity_ids}

    with patch.object(coordinator.usage, "async_get", energy_unknown):
        assert await coordinator.group_rules.async_refresh_excluded() is False
    assert coordinator.store.data.rule_excluded == [home["energy"]]


async def test_undo_of_a_shorter_rule_is_judged_the_same_way_on_both_sides(
    hass: HomeAssistant,
) -> None:
    """Use that cannot be read now: Undo of 3 → 1 day still puts the 3 days back."""
    coordinator = (await setup_entry(hass)).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    home = await _home(hass)
    key = f"device:{home['device']}"
    coordinator.store.data.group_rules = {key: "1"}
    back = {"group_rules": {key: ["3", "1"]}}

    async def unknown(entity_ids: set[str]) -> dict[str, Any]:
        return {e: EntityUsage(implausible=True) for e in entity_ids}

    with patch.object(coordinator.usage, "async_get", unknown):
        kept_back, kept, _again = await coordinator.undo.async_without_shortening(back)
    assert kept == 0
    assert kept_back["group_rules"] == {key: ["3", "1"]}


async def test_an_own_tier_for_an_entity_held_by_a_notice_is_previewed(
    hass: HomeAssistant,
) -> None:
    """A rule's first cut waits for its notice: the entity still keeps what it
    kept. An own tier shorter than that cuts at once, so the preview names it
    (before, it compared with the rule and saw nothing, and the nightly run cut
    without a preview)."""
    coordinator = (await setup_entry(hass)).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    home = await _home(hass)
    _aged(coordinator, home["power"], home["energy"], home["loose"])
    device = f"device:{home['device']}"
    coordinator.store.data.group_rules = {device: "3"}
    coordinator.store.data.rule_watch = None
    await _due(coordinator)
    # new to the integration's one-day rule: the loose sensor waits, still at the standard
    coordinator.store.data.group_rules = {device: "3", "integration:plug": "1"}
    await _due(coordinator)
    assert [e for e, _ in coordinator.rules_enforced.waiting()] == [home["loose"]]
    preview = await coordinator.retention.async_apply_preview(
        retention={home["loose"]: "3"}, excluded={}
    )
    assert preview["entity_ids"] == [home["loose"]]
    # a member that waits for a shorter tier keeps what the last run kept (3 days)
    coordinator.store.data.group_rules = {device: "1", "integration:plug": "1"}
    await _due(coordinator)
    assert home["power"] in {e for e, _ in coordinator.rules_enforced.waiting()}
    same = await coordinator.retention.async_apply_preview(
        retention={home["power"]: "3"}, excluded={}
    )
    assert same["entity_ids"] == []
    shorter = await coordinator.retention.async_apply_preview(
        retention={home["power"]: "1"}, excluded={}
    )
    assert shorter["entity_ids"] == [home["power"]]
    # set to "Standard, even against rules" as the notice advises, then to 7
    # days: a cut from the standard, previewed (it keeps the standard now)
    # stored as the panel stores it: "Standard, even against rules" opts out of rules
    coordinator.tiers.set_tier(home["loose"], "standard")
    assert coordinator.store.data.group_optout == [home["loose"]]
    from_standard = await coordinator.retention.async_apply_preview(
        retention={home["loose"]: "7"}, excluded={}
    )
    assert from_standard["entity_ids"] == [home["loose"]]
    coordinator.tiers.set_tier(home["loose"], "default")
    # the same for a member that waits for a shorter tier: "Standard" now, 3
    # days after the change, is a cut (not compared with the 3 days it kept)
    coordinator.tiers.set_tier(home["power"], "standard")
    standard_to_3 = await coordinator.retention.async_apply_preview(
        retention={home["power"]: "3"}, excluded={}
    )
    assert standard_to_3["entity_ids"] == [home["power"]]
    coordinator.tiers.set_tier(home["power"], "default")
    # excluded now, recorded with one day after: nothing that exists goes
    coordinator.store.data.excluded = [home["power"]]
    recorded_again = await coordinator.retention.async_apply_preview(
        retention={home["power"]: "1"}, excluded={home["power"]: False}
    )
    assert recorded_again["entity_ids"] == []
    coordinator.store.data.excluded = []
    # a rule's tier still waits for the notice: put back to 7 days (as an Undo
    # would), the rule is longer than the 1-day rule in force, no shortening
    # (it was compared with the standard the waiting entity still keeps)
    longer = coordinator.rules.settings().with_rule("integration:plug", "7")
    assert await coordinator.shortening.async_find(longer, strict=True) == {}
    assert await coordinator.shortening.async_find(longer) == {}
    # an Undo putting back an own 7 days (the change had removed it) is compared
    # with the rule in force too: it keeps more than the rule, it goes back
    own_back = coordinator.rules.settings().with_entities({home["loose"]: "7"}, {})
    assert await coordinator.shortening.async_find(own_back, {home["loose"]}, strict=True) == {}
    shorter_rule = coordinator.rules.settings().with_rule("integration:plug", "drop")
    assert home["loose"] in {
        e for ids in (await coordinator.shortening.async_find(shorter_rule)).values() for e in ids
    }
    # once the notices ran out (nothing waits): an own tier as long as the rule
    # in force is no cut
    coordinator.store.data.rule_watch = {**coordinator.store.data.rule_watch, "pending": {}}
    same_as_rule = await coordinator.retention.async_apply_preview(
        retention={home["power"]: "1"}, excluded={}
    )
    assert same_as_rule["entity_ids"] == []


async def test_the_apply_preview_names_own_settings_that_set_a_rule_aside(
    hass: HomeAssistant,
) -> None:
    """An own tier or exclusion comes before every rule, also "Don't record":
    the confirmation says how many of the draft's settings set one aside."""
    coordinator = (await setup_entry(hass)).runtime_data
    home = await _home(hass)
    coordinator.store.data.group_rules = {
        f"device:{home['device']}": "excluded",
        "integration:plug": "7",
    }
    preview = await coordinator.retention.async_apply_preview(
        retention={
            home["power"]: "3",  # sets "Don't record" aside
            home["loose"]: "7",  # the same as its rule: nothing aside
            "sensor.no_rule": "1",
            home["energy"]: "standard",  # "even against rules" says so itself
        },
        excluded={},
    )
    assert preview["overrides"] == [home["power"]]
    own_exclusion = await coordinator.retention.async_apply_preview(
        retention={}, excluded={home["loose"]: True, home["energy"]: False}
    )
    assert own_exclusion["overrides"] == [home["loose"]]
    # an entity with an own setting already: the rule it sets aside still counts
    coordinator.store.data.retention[home["loose"]] = "3"
    changed = await coordinator.retention.async_apply_preview(
        retention={home["loose"]: "1"}, excluded={}
    )
    assert changed["overrides"] == [home["loose"]]
