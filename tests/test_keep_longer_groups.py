"""Rules that keep a whole area, kind of sensor, device or integration longer, in any number of days."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.recorder import get_instance
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.storage_manager import advisor, database, undo_service
from custom_components.storage_manager.const import (
    DOMAIN,
    ISSUE_KEEP_LAPSED,
    NOTICE_SECONDS,
    TIER_STANDARD,
    long_days,
    tier_days,
)
from custom_components.storage_manager.store import ManagerData
from custom_components.storage_manager.usage import EntityUsage

from .helpers import _facts, _ws
from .test_group_rules import _helper
from .test_keep_longer import _block, _coordinator, _counts, _old_rows, _restarted
from .test_settings_copy import _file

pytestmark = pytest.mark.usefixtures("prepared_hass")


async def _home(hass: HomeAssistant) -> dict[str, str]:
    """A kitchen with a fridge (keep, other) and a lamp without a device; a sensor in no area."""
    source = MockConfigEntry(domain="plug")
    source.add_to_hass(hass)
    kitchen = ar.async_get(hass).async_create("Kitchen")
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=source.entry_id, identifiers={("plug", "fridge")}, name="Fridge"
    )
    dr.async_get(hass).async_update_device(device.id, area_id=kitchen.id)
    reg = er.async_get(hass)

    def add(domain: str, name: str, kind: str | None = None, **more: Any) -> None:
        reg.async_get_or_create(
            domain, "plug", name, suggested_object_id=name, original_device_class=kind, **more
        )

    add("sensor", "keep", "temperature", device_id=device.id)
    add("sensor", "other", "power", device_id=device.id)
    add("sensor", "outside", "temperature")
    add("light", "lamp")
    reg.async_update_entity("light.lamp", area_id=kitchen.id)
    return {"device": f"device:{device.id}", "area": f"area:{kitchen.id}", "id": device.id}


TEMP = "class:sensor.temperature"
PLUG = "integration:plug"


def _tiers(coordinator: Any) -> dict[str, tuple[str, str]]:
    found = coordinator.rules.resolve()
    return {e: (r["tier"], r["rule"]) for e, r in found.items()}


def test_a_tier_is_any_whole_number_of_days() -> None:
    assert [tier_days(t) for t in ("drop", "1", "400", "3650")] == [0, 1, 400, 3650]
    wrong = ("0", "030", "3651", "99999", "-1", "1.5", "", "٣", "default", "excluded", None, 7)
    assert [tier_days(t) for t in wrong] == [None] * len(wrong)
    assert (long_days("7"), long_days("8"), long_days("drop")) == (0, 8, 0)


async def test_which_rule_applies(hass: HomeAssistant) -> None:
    """The entity, then its device; of area, kind and integration the longest."""
    c = await _coordinator(hass)
    home = await _home(hass)
    rules = c.store.data.group_rules
    rules.update({home["area"]: "400", TEMP: "730", PLUG: "3"})
    assert _tiers(c) == {
        "sensor.keep": ("730", TEMP),
        "sensor.other": ("400", home["area"]),
        "sensor.outside": ("730", TEMP),
        "light.lamp": ("400", home["area"]),
    }
    # the device is more exact, also when it keeps less
    rules[home["device"]] = "20"
    assert _tiers(c)["sensor.keep"] == ("20", home["device"])
    # an entity's own time, and "standard" on purpose, come before every rule
    c.store.data.retention["sensor.keep"] = "5"
    c.store.data.group_optout = ["sensor.other"]
    assert {"sensor.keep", "sensor.other"}.isdisjoint(_tiers(c))
    # an integration that records nothing gives way too
    rules[PLUG] = "excluded"
    assert _tiers(c)["light.lamp"] == ("400", home["area"])
    # a rule for an area that is no longer than the standard does not count
    with patch.object(c.rules, "standard", return_value=500):
        assert _tiers(c)["light.lamp"] == ("excluded", PLUG)


async def test_the_state_never_decides(hass: HomeAssistant) -> None:
    """An entity without a registry entry is in no group: at a start its state is missing."""
    c = await _coordinator(hass)
    c.store.data.group_rules[TEMP] = "400"
    hass.states.async_set("sensor.yaml", "20", {"device_class": "temperature"})
    assert _tiers(c) == {}


async def test_an_area_is_kept_longer(hass: HomeAssistant, hass_ws_client) -> None:
    """Setting it deletes nothing and raises the recorder; the daily run cuts only the rest."""
    c = await _coordinator(hass)
    home = await _home(hass)
    # a rule that cuts would leave this one out: a helper reads its history
    _helper(hass, "sensor.other")
    client = await hass_ws_client(hass)
    ask = {"type": f"{DOMAIN}/group_rule", "key": home["area"], "tier": "400"}
    shown = (await _ws(client, {**ask, "dry_run": True}))["result"]
    assert (shown["entities"], shown["deletes"], shown["protected"]) == (3, 0, [])
    assert shown["restart"] is True
    done = (await _ws(client, ask))["result"]
    assert done["blocked"] is None
    assert done["rules"] == {home["area"]: "400"}
    assert _block(hass)["purge_keep_days"] == 400
    assert c.store.data.standard_days == 10
    await _old_rows(hass, 20)
    hass.states.async_set("sensor.outside", "1")
    with _restarted(c, 400):
        assert c.rules.days() == {"sensor.keep": 400, "sensor.other": 400, "light.lamp": 400}
        assert (await c.async_group_rule(TEMP, "300", dry_run=True))["restart"] is False
        await c.standard_run.async_run()
        await c.retention.async_run_retention(include_drop=True, include_daily=True)
        await async_wait_recording_done(hass)
        left = await _counts(hass)
        assert (left["sensor.keep"], left["sensor.other"]) == (3, 3)
        row = next(
            r
            for r in (await _ws(client, {"type": f"{DOMAIN}/entities"}))["result"]["rows"]
            if r["entity_id"] == "sensor.other"
        )
        assert row["group"] == {
            "tier": "400",
            "rule": home["area"],
            "protected": False,
            "unknown": False,
        }
        assert (row["area_id"], row["sensor_class"]) == (
            home["area"].removeprefix("area:"),
            "sensor.power",
        )


async def test_what_another_rule_keeps_is_said(hass: HomeAssistant) -> None:
    c = await _coordinator(hass)
    home = await _home(hass)
    c.store.data.group_rules.update({home["area"]: "400"})
    shown = await c.async_group_rule(TEMP, "730", dry_run=True)
    assert shown["entities"] == 2
    assert shown["shorter"] == [{"rule": home["area"], "tier": "400", "entities": 1}]
    shown = await c.async_group_rule(TEMP, "90", dry_run=True)
    assert shown["entities"] == 1
    assert shown["longer"] == [{"rule": home["area"], "tier": "400", "entities": 1}]
    c.store.data.group_rules[home["device"]] = "20"
    assert (await c.async_group_rule(TEMP, "90", dry_run=True))["own"] == ["sensor.keep"]


async def test_an_area_or_a_kind_only_keeps_longer(hass: HomeAssistant, hass_ws_client) -> None:
    c = await _coordinator(hass)
    home = await _home(hass)
    for key in (home["area"], TEMP):
        for tier in ("3", "10", "drop", "excluded"):
            with pytest.raises(HomeAssistantError, match="keep_longer_only"):
                await c.async_group_rule(key, tier)
    with pytest.raises(HomeAssistantError, match="Unknown area"):
        await c.async_group_rule("area:attic", "90")
    client = await hass_ws_client(hass)
    for wrong in ("0", "3651", "standard", "abc"):
        msg = {"type": f"{DOMAIN}/group_rule", "key": home["device"], "tier": wrong}
        assert not (await _ws(client, msg))["success"]
    get_instance(hass).auto_purge = False
    with pytest.raises(HomeAssistantError, match="keep_longer_purge_off"):
        await c.async_group_rule(home["area"], "90")
    assert c.store.data.group_rules == {}


async def _kept(hass: HomeAssistant, c: Any, key: str, days: int = 400) -> Any:
    """A rule in force since a restart, over history of 20 days."""
    await c.async_group_rule(key, str(days))
    await _old_rows(hass, 20)
    return _restarted(c, days)


async def test_a_device_without_a_name_is_named_by_its_entity(hass: HomeAssistant) -> None:
    """Home Assistant does not ask an integration for a name: the repair issue needs one."""
    c = await _coordinator(hass)
    home = await _home(hass)
    with await _kept(hass, c, home["area"]):
        await c.standard_run.async_run()
        dr.async_get(hass).async_update_device(home["id"], area_id=None, name=None)
        await c.standard_run.async_run()
        (item,) = c.keep_longer.status()["lapsed"]
        assert item["name"] == "sensor.keep"
        c.async_update_listeners()
        issue = ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_KEEP_LAPSED)
        assert issue is not None and issue.translation_placeholders["names"] == "sensor.keep"


async def test_a_device_that_moves_away_waits_for_an_answer(hass: HomeAssistant) -> None:
    """Nobody changed a setting: its longer history stays a day, with a repair issue."""
    c = await _coordinator(hass)
    home = await _home(hass)
    with await _kept(hass, c, home["area"]):
        await c.standard_run.async_run()
        dr.async_get(hass).async_update_device(home["id"], area_id=None)
        await c.standard_run.async_run()
        await async_wait_recording_done(hass)
        assert (await _counts(hass))["sensor.keep"] == 3
        (item,) = c.keep_longer.status()["lapsed"]
        assert (item["name"], item["days"], item["now"]) == ("Fridge", 400, 10)
        assert item["entity_ids"] == ["sensor.keep", "sensor.other"]
        c.async_update_listeners()
        issue = ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_KEEP_LAPSED)
        assert issue is not None and issue.translation_placeholders["names"] == "Fridge"
        # let go: no more notice, but still not before its time
        await c.group_rules.async_answer(item["entity_ids"], keep=False)
        assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_KEEP_LAPSED) is None
        await c.standard_run.async_run()
        await async_wait_recording_done(hass)
        assert (await _counts(hass))["sensor.keep"] == 3
        pending = c.store.data.keep_watch["pending"]
        for entity_id in pending:
            pending[entity_id] -= NOTICE_SECONDS
        await c.standard_run.async_run()
        await async_wait_recording_done(hass)
        assert "sensor.keep" not in await _counts(hass)
        assert c.keep_longer.lapsed() == []


async def test_the_history_of_a_moved_device_can_be_kept(hass: HomeAssistant) -> None:
    c = await _coordinator(hass)
    home = await _home(hass)
    devices = dr.async_get(hass)
    with await _kept(hass, c, home["area"]):
        # moved and back again: nothing to ask
        devices.async_update_device(home["id"], area_id=None)
        c.keep_longer.check()
        assert len(c.keep_longer.lapsed()) == 1
        devices.async_update_device(home["id"], area_id=home["area"].removeprefix("area:"))
        c.keep_longer.check()
        assert c.keep_longer.lapsed() == []

        devices.async_update_device(home["id"], area_id=None)
        c.keep_longer.check()
        await c.group_rules.async_answer(["sensor.keep", "sensor.other"], keep=True)
        assert c.store.data.group_rules[home["device"]] == "400"
        assert c.keep_longer.lapsed() == []
        await c.standard_run.async_run()
        await async_wait_recording_done(hass)
        assert (await _counts(hass))["sensor.keep"] == 3


async def test_keeping_never_shortens_the_rest_of_the_device(hass: HomeAssistant) -> None:
    """A rule for the device would cut what a longer rule keeps: the entities get it themselves."""
    c = await _coordinator(hass)
    home = await _home(hass)
    await c.async_group_rule(home["area"], "400")
    with await _kept(hass, c, TEMP, 730):
        c.keep_longer.check()
        dr.async_get(hass).async_update_device(home["id"], area_id=None)
        c.keep_longer.check()
        await c.group_rules.async_answer(["sensor.other"], keep=True)
        assert home["device"] not in c.store.data.group_rules
        assert c.store.data.retention == {"sensor.other": "400"}
        assert _tiers(c)["sensor.keep"] == ("730", TEMP)


async def test_a_removed_device_waits_too(hass: HomeAssistant) -> None:
    """Its rule goes with it, its history does not at once; the recorder keeps its number."""
    c = await _coordinator(hass)
    home = await _home(hass)
    with await _kept(hass, c, home["device"]):
        assert c.rules.days()["sensor.keep"] == 400
        dr.async_get(hass).async_remove_device(home["id"])
        await hass.async_block_till_done()
        assert c.store.data.group_rules == {}
        assert c.rules.recorder_setting() == 400
        await c.standard_run.async_run()
        await async_wait_recording_done(hass)
        assert (await _counts(hass))["sensor.keep"] == 3


async def test_a_rule_that_keeps_less_waits_as_well(hass: HomeAssistant) -> None:
    """From 730 to 400 days by a move: held at 730, also by the run of the rules."""
    c = await _coordinator(hass)
    home = await _home(hass)
    c.store.data.group_rules.update({home["area"]: "730", PLUG: "400"})
    c.keep_longer.note()
    await c.async_sync_package()
    with _restarted(c, 730):
        c.keep_longer.check()
        dr.async_get(hass).async_update_device(home["id"], area_id=None)
        c.keep_longer.check()
        assert c.rules.days()["sensor.keep"] == 730
        assert "sensor.keep" not in await c.rules_enforced.async_due()
        for entity_id in c.store.data.keep_watch["pending"]:
            c.store.data.keep_watch["pending"][entity_id] -= NOTICE_SECONDS
        c.keep_longer.check()
        assert c.rules.days()["sensor.keep"] == 400
        assert (await c.rules_enforced.async_due())["sensor.keep"] == "400"


async def test_removing_a_rule_is_previewed_and_undone(hass: HomeAssistant) -> None:
    c = await _coordinator(hass)
    home = await _home(hass)
    with await _kept(hass, c, home["area"]):
        shown = await c.async_group_rule(home["area"], None, dry_run=True)
        assert shown["by_tier"] == {"10": ["light.lamp", "sensor.keep", "sensor.other"]}
        done = await c.async_group_rule(home["area"], None, expect=shown["by_tier"]["10"])
        await async_wait_recording_done(hass)
        assert "sensor.keep" not in await _counts(hass)
        assert c.keep_longer.lapsed() == []  # the user's own choice: no notice
        await c.undo.async_undo(done["undo"]["id"])
        await async_wait_recording_done(hass)
        assert c.store.data.group_rules == {home["area"]: "400"}
        assert (await _counts(hass))["sensor.keep"] == 3
        # and the next night leaves it
        await c.standard_run.async_run()
        await async_wait_recording_done(hass)
        assert (await _counts(hass))["sensor.keep"] == 3


async def test_fewer_days_than_before_are_previewed_too(hass: HomeAssistant) -> None:
    """From 400 to 15 days, still longer than the standard: what is older goes after a preview."""
    c = await _coordinator(hass)
    home = await _home(hass)
    with await _kept(hass, c, home["area"]):
        shown = await c.async_group_rule(home["area"], "15", dry_run=True)
        assert shown["safety"] is not None
        assert shown["by_tier"] == {"15": ["light.lamp", "sensor.keep", "sensor.other"]}
        await c.async_group_rule(home["area"], "15", expect=["sensor.keep"])
        await async_wait_recording_done(hass)
        left = await _counts(hass)
        assert "sensor.keep" not in left
        assert left["sensor.other"] == 3
        # it was not in the preview (joined since): it waits for its notice
        assert set(c.rules.held()) == {"light.lamp", "sensor.other"}


def test_stored_and_read_again() -> None:
    data = ManagerData(
        retention={"sensor.a": "400"},
        group_rules={"area:kitchen": "365", TEMP: "8", PLUG: "3"},
        standard_days=10,
        keep_watch={
            "seen": {"sensor.b": [365, "area:kitchen"]},
            "pending": {"sensor.b": 5.0},
            "let": ["sensor.b"],
        },
    )
    stored = data.as_dict()
    again = ManagerData.from_dict(stored)
    for key in ("retention", "group_rules", "keep_watch", "standard_days", "standard_days_known"):
        assert again.as_dict()[key] == stored[key], key
    assert again.standard_days == 10
    # an earlier version knows no such rule: without the standard it cuts nothing to it
    assert stored["standard_days"] is None
    # damaged entries are left out
    damaged = {"seen": {"a": 1, "b": [0, "x"], "c": [9, "x"]}, "pending": {"b": 1, "c": "x"}}
    read = ManagerData.from_dict({**stored, "keep_watch": damaged}).keep_watch
    assert read == {"seen": {"c": [9, "x"]}, "pending": {}, "let": []}


async def test_settings_from_another_home(hass: HomeAssistant) -> None:
    """An area is found by its name; one that is not here is named and left out."""
    c = await _coordinator(hass)
    home = await _home(hass)
    content = _file(
        c,
        group_rules={"area:abc": "400", "area:attic": "90", TEMP: "730", "class:x": "3"},
        areas={"abc": "Kitchen", "attic": "Attic"},
    )
    shown = await c.settings_copy.async_preview(content=content)
    left = {i["reason"]: i["names"] for i in shown["left_out"]}
    assert left == {"areas": ["Attic"], "not_understood": ["class:x"]}
    await c.settings_copy.async_load(content=content, token=shown["token"])
    assert c.store.data.group_rules == {home["area"]: "400", TEMP: "730"}
    assert c.settings_copy.current()["areas"] == {home["area"].removeprefix("area:"): "Kitchen"}


async def test_nothing_recommends_less_for_what_a_rule_keeps(hass: HomeAssistant) -> None:
    c = await _coordinator(hass)
    home = await _home(hass)
    info = {"rows": 90000, "rows_24h": 9000, "est_bytes": 50 << 20, "est_state_bytes": 50 << 20}
    c.store.data.analysis = {"generated_at": 1, "entities": {"sensor.other": info}}
    assert (await c.advice.async_advice())["sensor.other"]["action"]
    c.store.data.group_rules[home["area"]] = "400"
    c.usage.invalidate()
    assert not (await c.advice.async_advice())["sensor.other"]["action"]


def test_a_helper_is_no_reason_to_go_back_to_the_standard() -> None:
    """Kept 90 days on purpose and read by a history helper: the standard would keep less."""
    used = EntityUsage(helpers=[{"domain": "statistics", "entity_id": "sensor.mean"}])
    facts = _facts("sensor.a", current="90")
    assert used.history_readers
    assert advisor.recommend(facts, used, keep_days=10, total_bytes=1)["action"] is None
    short = _facts("sensor.a", current="3")
    assert advisor.recommend(short, used, keep_days=10, total_bytes=1)["action"] == "default"


async def test_any_number_for_one_entity(hass: HomeAssistant, hass_ws_client) -> None:
    c = await _coordinator(hass)
    client = await hass_ws_client(hass)
    for tier, ok in (("400", True), ("5", True), ("0", False), ("030", False), ("3651", False)):
        msg = {"type": f"{DOMAIN}/apply", "retention": {"sensor.keep": tier}}
        assert (await _ws(client, msg))["success"] is ok, tier
    assert c.store.data.retention == {"sensor.keep": "5"}
    assert c.rules.tier_of("sensor.x") != TIER_STANDARD
    with patch.object(database, "async_purge_entities", return_value=0) as purge:
        await c.retention.async_run_retention(include_drop=False, include_daily=True)
    assert purge.await_args_list[0].args[1:] == (["sensor.keep"], 5)


async def test_a_rule_below_the_standard_raises_nothing(hass: HomeAssistant) -> None:
    c = await _coordinator(hass)
    home = await _home(hass)
    await c.async_group_rule(home["device"], "8")
    assert "purge_keep_days" not in (_block(hass) or {})
    with _restarted(c, 10):
        c.keep_longer.settle()
        assert c.rules.standard() == 10 and not c.rules.enforced()


@pytest.mark.parametrize("tier", ["15", "standard"])
async def test_an_answer_by_another_setting_is_previewed(hass: HomeAssistant, tier: str) -> None:
    """What still waits for an answer is history: a change that ends the wait names it."""
    c = await _coordinator(hass)
    home = await _home(hass)
    hall = ar.async_get(hass).async_create("Hall")
    with await _kept(hass, c, home["area"]):
        c.keep_longer.check()
        dr.async_get(hass).async_update_device(home["id"], area_id=hall.id)
        c.keep_longer.check()
        assert c.rules.held()["sensor.keep"] == 400
        # a change about something else ends nothing
        shown = await c.retention.async_apply_preview(
            retention={"sensor.outside": "3"}, excluded={}
        )
        assert "sensor.keep" not in shown["entity_ids"]
        shown = await c.retention.async_apply_preview(retention={"sensor.keep": tier}, excluded={})
        assert shown["entity_ids"] == ["sensor.keep"]
        if tier == "standard":
            return
        shown = await c.async_group_rule(f"area:{hall.id}", tier, dry_run=True)
        assert shown["deletes"] == 2
        assert (await _counts(hass))["sensor.keep"] == 3


@pytest.mark.parametrize("looked", [True, False])
async def test_a_notice_goes_along_with_a_rename(hass: HomeAssistant, looked: bool) -> None:
    """Home Assistant offers new entity ids when a device changes its area."""
    c = await _coordinator(hass)
    home = await _home(hass)
    with await _kept(hass, c, home["area"]):
        c.keep_longer.check()
        dr.async_get(hass).async_update_device(home["id"], area_id=None)
        if looked:
            c.keep_longer.check()
            await c.group_rules.async_answer(["sensor.keep"], keep=False)
        er.async_get(hass).async_update_entity("sensor.keep", new_entity_id="sensor.moved")
        await hass.async_block_till_done()
        await async_wait_recording_done(hass)
        assert (await _counts(hass))["sensor.moved"] == 3
        await c.standard_run.async_run()
        await async_wait_recording_done(hass)
        assert c.rules.held()["sensor.moved"] == 400
        assert "sensor.keep" not in c.rules.held()
        assert ("sensor.moved" in c.store.data.keep_watch["let"]) == looked
        assert (await _counts(hass)).get("sensor.moved") == 3


async def test_a_notice_where_both_names_have_rows(hass: HomeAssistant) -> None:
    """Home Assistant moves no rows to an id that has some: both keep their time."""
    c = await _coordinator(hass)
    keep, watch = c.keep_longer, c.store.data.keep_watch
    assert not keep.follow_rename("sensor.old", "sensor.new")
    c.store.data.analysis = {"entities": {"sensor.new": {}}}
    watch["seen"]["sensor.old"] = [400, "area:x"]
    watch["pending"]["sensor.old"] = 5.0
    watch["seen"]["sensor.new"] = [90, "area:x"]
    assert keep.follow_rename("sensor.old", "sensor.new")
    assert c.rules.held() == {"sensor.old": 400, "sensor.new": 400}
    # one kept longer already stays as it is
    watch["seen"]["sensor.other"] = [30, "area:x"]
    assert keep.follow_rename("sensor.other", "sensor.new")
    assert watch["seen"]["sensor.new"] == [400, "area:x"] and "sensor.other" in watch["seen"]


async def _moved(hass: HomeAssistant, c: Any, home: dict[str, str]) -> str:
    """The fridge leaves the area that keeps it longer; the rule key of the new one."""
    hall = ar.async_get(hass).async_create("Hall")
    c.keep_longer.check()
    dr.async_get(hass).async_update_device(home["id"], area_id=hall.id)
    c.keep_longer.check()
    assert c.rules.held()["sensor.keep"] == 400
    return f"area:{hall.id}"


async def _night(hass: HomeAssistant, c: Any) -> None:
    await c.standard_run.async_run()
    with patch.object(c, "rules_ready", return_value=True):
        await c.retention.async_run_retention(include_drop=True, include_daily=True)
    await async_wait_recording_done(hass)


@pytest.mark.parametrize("since", [None, "taken back"])
@pytest.mark.parametrize("how", ["own", "rule", "excluded"])
async def test_undo_of_an_answer_brings_the_notice_back(
    hass: HomeAssistant, how: str, since: str | None
) -> None:
    """Else the night after deletes what Undo has just written back; the setting may be gone."""
    c = await _coordinator(hass)
    home = await _home(hass)
    keep = "sensor.keep"
    with await _kept(hass, c, home["area"]):
        hall = await _moved(hass, c, home)
        if how == "own":
            done = await c.retention.async_apply_recorder_changes(retention={keep: "15"})
        elif how == "excluded":
            done = await c.retention.async_apply_recorder_changes(excluded={keep: True})
        else:
            shown = await c.async_group_rule(hall, "15", dry_run=True)
            expect = [e for ids in shown["by_tier"].values() for e in ids]
            done = await c.async_group_rule(hall, "15", expect=expect)
        await async_wait_recording_done(hass)
        assert keep not in await _counts(hass)
        if since and how == "own":
            await c.retention.async_apply_recorder_changes(retention={keep: "default"})
        elif since and how == "excluded":
            await c.retention.async_apply_recorder_changes(excluded={keep: False})
        elif since:
            await c.async_group_rule(hall, None)
        assert keep not in c.rules.held()
        await c.undo.async_undo(done["undo"]["id"])
        await async_wait_recording_done(hass)
        assert c.store.data.retention == {} and hall not in c.store.data.group_rules
        assert c.rules.held()[keep] == 400
        await _night(hass, c)
        assert (await _counts(hass))[keep] == 3


@pytest.mark.parametrize("newer", ["12", "standard"])
async def test_a_newer_choice_stays_and_is_said(hass: HomeAssistant, newer: str) -> None:
    """Undo writes the rows back, and names that the time chosen since takes them again."""
    c = await _coordinator(hass)
    home = await _home(hass)
    with await _kept(hass, c, home["area"]):
        await _moved(hass, c, home)
        done = await c.retention.async_apply_recorder_changes(retention={"sensor.keep": "15"})
        await c.retention.async_apply_recorder_changes(retention={"sensor.keep": newer})
        assert (await c.undo.async_preview(done["undo"]["id"]))["go_again"] == 1
        await c.undo.async_undo(done["undo"]["id"])
        assert c.rules.tier_of("sensor.keep") == newer
        assert "sensor.keep" not in c.rules.held()


async def test_a_notice_that_comes_back_begins_afresh(hass: HomeAssistant) -> None:
    """One that runs already may have an hour left, or was let go."""
    c = await _coordinator(hass)
    seen = {"sensor.a": [400, "area:x"]}
    c.store.data.keep_watch = {"seen": seen, "pending": {"sensor.a": 5.0}, "let": ["sensor.a"]}
    c.keep_longer.wait_again(seen)
    assert c.store.data.keep_watch["pending"]["sensor.a"] > 5
    assert c.store.data.keep_watch["let"] == []


@pytest.mark.parametrize("days", [0, -5, 10**9, True, "400"])
def test_a_damaged_note_gives_no_time(days: Any) -> None:
    """It would become the number of days Home Assistant's recorder keeps."""
    assert undo_service._waited({"held": {"sensor.a": [days, "area:x"]}}) == {}


async def test_loading_a_rule_names_what_waits(hass: HomeAssistant) -> None:
    """A loaded rule ends the notice, also where it changes nothing for the entity."""
    c = await _coordinator(hass)
    home = await _home(hass)
    with await _kept(hass, c, home["area"]):
        await c.async_group_rule(PLUG, "18")
        hall = await _moved(hass, c, home)
        content = c.settings_copy.export()["content"]
        content["settings"]["group_rules"][hall] = "15"
        content["settings"].setdefault("areas", {})[hall.partition(":")[2]] = "Hall"
        shown = await c.settings_copy.async_preview(content=content)
        assert shown["entities"] >= 1
