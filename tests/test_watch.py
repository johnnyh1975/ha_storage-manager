"""After disabling dead entities: neighbours that fail are reported."""

from __future__ import annotations

import inspect
import time
from typing import Any
from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.storage_manager import repairs, watch
from custom_components.storage_manager.const import DOMAIN, ISSUE_POST_DISABLE
from custom_components.storage_manager.store import ManagerData

from .conftest import setup_entry
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("prepared_hass")

H = 3600
AT = 1_000_000.0


def _via(dev_reg: dr.DeviceRegistry, parent: dr.DeviceEntry) -> dict[str, Any]:
    """The link to the parent device: by id, before Home Assistant 2026 by identifier."""
    if "via_device_id" in inspect.signature(dev_reg.async_get_or_create).parameters:
        return {"via_device_id": parent.id}
    return {"via_device": next(iter(parent.identifiers))}


def _watch(**watched: float | None) -> dict:
    return {
        "id": "w",
        "at": AT,
        "entry": "e",
        "title": "Test",
        "disabled": ["sensor.dead"],
        "watched": dict(watched) or {"sensor.n": None},
        "flagged": [],
    }


def test_down_within_a_day_for_hours_is_reported() -> None:
    """Down an hour after the action, for three hours: reported."""
    w = watch.evaluate(_watch(), {"sensor.n": ("unavailable", AT + H)}, AT + 4 * H)
    assert w["flagged"] == ["sensor.n"]
    assert w["watched"] == {"sensor.n": AT + H}


def test_short_dropout_is_not_reported() -> None:
    """Down for two hours: not yet; back again: forgotten."""
    w = watch.evaluate(_watch(), {"sensor.n": ("unavailable", AT + H)}, AT + 3 * H)
    assert w["flagged"] == []
    w = watch.evaluate(w, {"sensor.n": ("5", AT + 3 * H)}, AT + 3 * H)
    assert w["watched"] == {"sensor.n": None}
    assert w["flagged"] == []


def test_down_later_than_a_day_is_not_ours() -> None:
    """Went down 25 hours after the action: not reported."""
    w = watch.evaluate(_watch(), {"sensor.n": ("unavailable", AT + 25 * H)}, AT + 40 * H)
    assert w["flagged"] == []


def test_a_restart_does_not_hide_how_long_it_is_down() -> None:
    """last_changed restarts with Home Assistant; the watch keeps the first time."""
    w = watch.evaluate(_watch(), {"sensor.n": ("unavailable", AT + H)}, AT + 2 * H)
    w = watch.evaluate(w, {"sensor.n": ("unavailable", AT + 30 * H)}, AT + 31 * H)
    assert w["watched"]["sensor.n"] == AT + H
    assert w["flagged"] == ["sensor.n"]


def test_down_before_the_watch_counts_from_the_action() -> None:
    """A last_changed before the action (clock, restore) counts from the action."""
    w = watch.evaluate(_watch(), {"sensor.n": ("unavailable", AT - 10 * H)}, AT + 4 * H)
    assert w["watched"]["sensor.n"] == AT
    assert w["flagged"] == ["sensor.n"]


def test_unknown_is_not_down() -> None:
    """Many working entities go to unknown on purpose (a washer's time left after a cycle)."""
    w = watch.evaluate(_watch(), {"sensor.n": ("unknown", AT + H)}, AT + 4 * H)
    assert w["flagged"] == []
    assert w["watched"] == {"sensor.n": None}


def test_removed_neighbour_is_dropped() -> None:
    """A neighbour deleted since is no longer watched."""
    w = watch.evaluate(_watch(), {"sensor.n": None}, AT + 4 * H)
    assert w["watched"] == {}
    assert w["flagged"] == []


def test_expired_after_14_days() -> None:
    """The watch ends after WATCH_DAYS; an open hint stays until it is answered."""
    assert not watch.expired(_watch(), AT + 13 * 86400)
    assert watch.expired(_watch(), AT + 15 * 86400)
    assert not watch.expired({**_watch(), "flagged": ["sensor.n"]}, AT + 59 * 86400)
    # an open hint nobody answers (HA's "Ignore") does not stay in the store for good
    assert watch.expired({**_watch(), "flagged": ["sensor.n"]}, AT + 61 * 86400)


def test_stored_watches_are_validated() -> None:
    """Broken stored watches are dropped when loading."""
    good = _watch()
    data = ManagerData.from_dict(
        {"post_disable": [good, {"id": "x"}, "y", {**good, "watched": []}]}
    )
    assert data.post_disable == [good]
    assert ManagerData.from_dict(data.as_dict()).post_disable == [good]


async def _neighbours(hass: HomeAssistant):
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    loaded = MockConfigEntry(domain="test", title="Garden hub", state=ConfigEntryState.LOADED)
    loaded.add_to_hass(hass)
    reg = er.async_get(hass)
    ids = {}
    for key in ("dead", "works", "was_down", "off", "other_dead"):
        ids[key] = reg.async_get_or_create(
            "sensor", "test", key, suggested_object_id=f"hub_{key}", config_entry=loaded
        ).entity_id
    reg.async_update_entity(ids["off"], disabled_by=er.RegistryEntryDisabler.USER)
    hass.states.async_set(ids["dead"], "unavailable")
    hass.states.async_set(ids["other_dead"], "unavailable")
    hass.states.async_set(ids["works"], "21.5", {"friendly_name": "Hub temperature"})
    hass.states.async_set(ids["was_down"], "unavailable")
    hass.states.async_set("sensor.yaml_only", "unavailable")
    return coordinator, ids


async def test_disabling_watches_the_working_neighbours(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """Disable, a neighbour fails, the hint comes; enabling again ends it."""
    coordinator, ids = await _neighbours(hass)
    coordinator.disable_entities([ids["dead"], "sensor.yaml_only"])
    [started] = coordinator.store.data.post_disable
    # only the neighbour that worked: not the one already down, the disabled one
    # or the other entity disabled in the same action
    assert started["watched"] == {ids["works"]: None}
    assert started["disabled"] == [ids["dead"]]
    assert started["title"] == "Garden hub"

    # it fails an hour after the action and stays down for hours
    now = time.time()
    started["at"] = now - 5 * H
    hass.states.async_set(
        ids["works"], "unavailable", {"friendly_name": "Hub temperature"}, timestamp=now - 4 * H
    )
    await coordinator.async_refresh()
    [hint] = coordinator.data["post_disable"]
    assert [f["entity_id"] for f in hint["failed"]] == [ids["works"]]
    assert hint["failed"][0]["name"] == "Hub temperature"
    issue_id = f"{ISSUE_POST_DISABLE}_{started['id']}"
    issue = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    assert issue.translation_placeholders["integration"] == "Garden hub"
    assert issue.data == {"watch": started["id"]}

    # the fix flow enables the disabled entity again and ends the watch
    flow = await repairs.async_create_fix_flow(hass, issue_id, issue.data)
    flow.hass = hass
    form = await flow.async_step_init()
    assert form["type"] == "form"
    assert form["description_placeholders"]["failed"] == "Hub temperature"
    done = await flow.async_step_init({})
    assert done["type"] == "create_entry"
    assert er.async_get(hass).async_get(ids["dead"]).disabled_by is None
    assert coordinator.store.data.post_disable == []
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None

    # a flow for a watch that ended aborts
    flow = await repairs.async_create_fix_flow(hass, issue_id, issue.data)
    flow.hass = hass
    assert (await flow.async_step_init())["reason"] == "watch_gone"

    # dismissing from the panel ends a watch as well
    hass.states.async_set(ids["works"], "22")
    coordinator.disable_entities([ids["dead"]])
    [again] = coordinator.store.data.post_disable
    client = await hass_ws_client(hass)
    msg = await _ws(client, {"type": f"{DOMAIN}/watch_dismiss", "watch_id": again["id"]})
    assert msg["result"] == {"dismissed": True}
    assert coordinator.store.data.post_disable == []
    msg = await _ws(client, {"type": f"{DOMAIN}/watch_dismiss", "watch_id": again["id"]})
    assert msg["result"] == {"dismissed": False}


async def test_a_neighbour_not_yet_set_up_at_the_start_stays_watched(
    hass: HomeAssistant,
) -> None:
    """While Home Assistant starts, the watch is not looked at.

    Before, a neighbour whose integration had not added its entity yet had no
    state, counted as removed and was dropped from the watch for good.
    """
    coordinator, ids = await _neighbours(hass)
    coordinator.disable_entities([ids["dead"]])
    [started] = coordinator.store.data.post_disable
    hass.states.async_remove(ids["works"])
    hass.set_state(CoreState.starting)
    try:
        assert coordinator.watch.check() is False
    finally:
        hass.set_state(CoreState.running)
    assert coordinator.store.data.post_disable[0]["watched"] == started["watched"]


async def test_panel_enables_a_watch_again(hass: HomeAssistant, hass_ws_client) -> None:
    """The panel's button enables the entities of a watch; unknown ids do nothing."""
    coordinator, ids = await _neighbours(hass)
    coordinator.disable_entities([ids["dead"]])
    [started] = coordinator.store.data.post_disable
    client = await hass_ws_client(hass)
    msg = await _ws(client, {"type": f"{DOMAIN}/watch_enable", "watch_id": "nope"})
    assert msg["result"] == {"enabled": []}
    msg = await _ws(client, {"type": f"{DOMAIN}/watch_enable", "watch_id": started["id"]})
    assert msg["result"] == {"enabled": [ids["dead"]]}
    assert coordinator.store.data.post_disable == []


async def test_enabling_by_hand_leaves_the_watch(hass: HomeAssistant) -> None:
    """Entities enabled again leave their watch; an empty watch ends."""
    coordinator, ids = await _neighbours(hass)
    coordinator.disable_entities([ids["dead"], ids["other_dead"]])
    [started] = coordinator.store.data.post_disable
    assert sorted(started["disabled"]) == sorted([ids["dead"], ids["other_dead"]])
    await coordinator.async_enable_dead([ids["dead"]])
    assert coordinator.store.data.post_disable[0]["disabled"] == [ids["other_dead"]]
    await coordinator.async_enable_dead([ids["other_dead"]])
    assert coordinator.store.data.post_disable == []


async def test_no_working_neighbour_no_watch(hass: HomeAssistant) -> None:
    """Without a working neighbour nothing is watched."""
    coordinator, ids = await _neighbours(hass)
    hass.states.async_set(ids["works"], "unknown")
    coordinator.disable_entities([ids["dead"]])
    assert coordinator.store.data.post_disable == []


async def test_watch_ends_after_14_days(hass: HomeAssistant) -> None:
    """Quiet watches end after 14 days; an open hint stays until it is answered."""
    coordinator, ids = await _neighbours(hass)
    coordinator.disable_entities([ids["dead"]])
    [started] = coordinator.store.data.post_disable
    now = time.time()
    started["at"] = now - 15 * 86400
    # failed the day of the action, never back: still reported
    hass.states.async_set(ids["works"], "unavailable", timestamp=now - 15 * 86400 + H)
    assert coordinator.watch.check() is True
    assert coordinator.store.data.post_disable[0]["flagged"] == [ids["works"]]
    # it works again: the hint goes, and with it the old watch
    hass.states.async_set(ids["works"], "20")
    assert coordinator.watch.check() is True
    assert coordinator.store.data.post_disable == []
    assert coordinator.watch.check() is False


async def test_neighbours_by_device(hass: HomeAssistant) -> None:
    """With a device: the device and those connected through it, not the whole hub."""
    from homeassistant.helpers import device_registry as dr  # noqa: PLC0415

    coordinator, _ids = await _neighbours(hass)
    hub = MockConfigEntry(domain="zigbee_like", title="Hub", state=ConfigEntryState.LOADED)
    hub.add_to_hass(hass)
    dev_reg = dr.async_get(hass)
    plug = dev_reg.async_get_or_create(
        config_entry_id=hub.entry_id, identifiers={("z", "plug")}, name="Plug"
    )
    child = dev_reg.async_get_or_create(
        config_entry_id=hub.entry_id,
        identifiers={("z", "child")},
        name="Child",
        **_via(dev_reg, plug),
    )
    other = dev_reg.async_get_or_create(
        config_entry_id=hub.entry_id, identifiers={("z", "other")}, name="Other"
    )
    reg = er.async_get(hass)

    def add(key: str, device_id: str, value: str, platform: str = "zigbee_like") -> str:
        entity_id = reg.async_get_or_create(
            "sensor", platform, key, config_entry=hub, device_id=device_id, suggested_object_id=key
        ).entity_id
        hass.states.async_set(entity_id, value)
        return entity_id

    dead = add("plug_link", plug.id, "unavailable")
    power = add("plug_power", plug.id, "12")
    via = add("child_temp", child.id, "21")
    add("other_temp", other.id, "19")
    add("plug_ours", plug.id, "1", platform=DOMAIN)
    coordinator.disable_entities([dead])
    [started] = coordinator.store.data.post_disable
    assert set(started["watched"]) == {power, via}
    assert started["title"] == "Plug"
    # two actions in the same second get different ids
    with patch.object(watch.time, "time", return_value=started["at"]):
        er.async_get(hass).async_update_entity(dead, disabled_by=None)
        coordinator.disable_entities([dead])
    assert len({w["id"] for w in coordinator.store.data.post_disable}) == 2


async def test_hub_device_watches_only_itself(hass: HomeAssistant) -> None:
    """A bridge with a network behind it: its own entities only, none if too many."""
    from homeassistant.helpers import device_registry as dr  # noqa: PLC0415

    coordinator, _ids = await _neighbours(hass)
    hub = MockConfigEntry(domain="zigbee_like", title="Hub", state=ConfigEntryState.LOADED)
    hub.add_to_hass(hass)
    dev_reg = dr.async_get(hass)
    bridge = dev_reg.async_get_or_create(
        config_entry_id=hub.entry_id, identifiers={("z", "bridge")}, name="Bridge"
    )
    reg = er.async_get(hass)

    def add(key: str, device_id: str, value: str) -> str:
        entity_id = reg.async_get_or_create(
            "sensor",
            "zigbee_like",
            key,
            config_entry=hub,
            device_id=device_id,
            suggested_object_id=key,
        ).entity_id
        hass.states.async_set(entity_id, value)
        return entity_id

    version = add("bridge_version", bridge.id, "unavailable")
    state = add("bridge_state", bridge.id, "online")
    for i in range(watch.ENTRY_MAX + 1):
        device = dev_reg.async_get_or_create(
            config_entry_id=hub.entry_id,
            identifiers={("z", f"d{i}")},
            name=f"D{i}",
            **_via(dev_reg, bridge),
        )
        add(f"d{i}_battery", device.id, "80")
    coordinator.disable_entities([version])
    [started] = coordinator.store.data.post_disable
    assert set(started["watched"]) == {state}

    # even the bridge's own entities are too many: nothing is watched
    reg.async_update_entity(version, disabled_by=None)
    coordinator.store.data.post_disable.clear()
    for i in range(watch.ENTRY_MAX + 1):
        add(f"bridge_extra{i}", bridge.id, "1")
    coordinator.disable_entities([version])
    assert coordinator.store.data.post_disable == []


async def test_devices_as_a_collection(hass: HomeAssistant) -> None:
    """The device registry's devices typed as a collection of devices also work."""
    from types import SimpleNamespace  # noqa: PLC0415

    from homeassistant.helpers import device_registry as dr  # noqa: PLC0415

    coordinator, _ids = await _neighbours(hass)
    hub = MockConfigEntry(domain="zigbee_like", title="Hub", state=ConfigEntryState.LOADED)
    hub.add_to_hass(hass)
    dev_reg = dr.async_get(hass)
    plug = dev_reg.async_get_or_create(
        config_entry_id=hub.entry_id, identifiers={("z", "p")}, name="P"
    )
    child = dev_reg.async_get_or_create(
        config_entry_id=hub.entry_id, identifiers={("z", "c")}, name="C", **_via(dev_reg, plug)
    )
    reg = er.async_get(hass)
    dead = reg.async_get_or_create(
        "sensor", "zigbee_like", "p_link", config_entry=hub, device_id=plug.id
    ).entity_id
    temp = reg.async_get_or_create(
        "sensor", "zigbee_like", "c_temp", config_entry=hub, device_id=child.id
    ).entity_id
    hass.states.async_set(dead, "unavailable")
    hass.states.async_set(temp, "20")
    listed = [
        SimpleNamespace(id=plug.id, via_device_id=None),
        SimpleNamespace(id=child.id, via_device_id=plug.id),
    ]
    with patch.object(dev_reg, "devices", listed):
        coordinator.disable_entities([dead])
    [started] = coordinator.store.data.post_disable
    assert set(started["watched"]) == {temp}


async def test_hub_without_device_is_not_watched(hass: HomeAssistant) -> None:
    """An entity without a device in a large entry: no neighbours worth watching."""
    coordinator, _ids = await _neighbours(hass)
    hub = MockConfigEntry(domain="mqtt_like", title="Broker", state=ConfigEntryState.LOADED)
    hub.add_to_hass(hass)
    reg = er.async_get(hass)
    ids = []
    for i in range(watch.ENTRY_MAX + 1):
        entity_id = reg.async_get_or_create(
            "sensor", "mqtt_like", f"t{i}", config_entry=hub, suggested_object_id=f"t{i}"
        ).entity_id
        hass.states.async_set(entity_id, "1")
        ids.append(entity_id)
    coordinator.disable_entities([ids[0]])
    assert coordinator.store.data.post_disable == []


async def test_names_are_shortened(hass: HomeAssistant) -> None:
    """Long lists end with a count; registry names stand in for missing states."""
    coordinator, ids = await _neighbours(hass)
    items = [{"name": f"n{i}"} for i in range(10)]
    assert coordinator.watch.names(items) == "n0, n1, n2, n3, n4, n5, n6, n7 (+2)"
    hass.states.async_remove(ids["off"])
    assert coordinator.watch._name(ids["off"]) == ids["off"]
    er.async_get(hass).async_update_entity(ids["off"], name="Valve")
    assert coordinator.watch._name(ids["off"]) == "Valve"
    assert coordinator.watch._name("sensor.nowhere") == "sensor.nowhere"


async def test_issues_are_cleared(hass: HomeAssistant) -> None:
    """Removing the integration clears the post-disable hints too."""
    coordinator, ids = await _neighbours(hass)
    coordinator.disable_entities([ids["dead"]])
    [started] = coordinator.store.data.post_disable
    now = time.time()
    started["at"] = now - 5 * H
    hass.states.async_set(ids["works"], "unavailable", timestamp=now - 4 * H)
    await coordinator.async_refresh()
    issue_id = f"{ISSUE_POST_DISABLE}_{started['id']}"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None
    repairs.async_clear_issues(hass)
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


async def test_fix_flow_without_entry(hass: HomeAssistant) -> None:
    """The flow aborts when Storage Manager is not loaded."""
    flow = repairs.PostDisableRepairFlow("x")
    flow.hass = hass
    with patch.object(repairs, "_coordinator", return_value=None):
        assert (await flow.async_step_init())["reason"] == "not_loaded"


def test_the_repair_text_names_how_long_the_hint_stays() -> None:
    """A flagged hint stays until it is answered, at the latest FLAGGED_MAX_DAYS.

    The text used to say it ends after the 14 days of watching.
    """
    import json  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415

    base = Path(__file__).parent.parent / "custom_components" / "storage_manager"
    for path in [base / "strings.json", *sorted((base / "translations").glob("*.json"))]:
        text = json.loads(path.read_text(encoding="utf-8"))["issues"]["post_disable"]["fix_flow"][
            "step"
        ]["init"]["description"]
        assert f"{watch.FLAGGED_MAX_DAYS} " in text, path.name
        assert f"{watch.WATCH_DAYS} " not in text, path.name
