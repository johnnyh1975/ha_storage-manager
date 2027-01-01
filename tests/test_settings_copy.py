"""Tests for the states of the settings, the file, and loading one.

Deletions run on the real recorder: what a load says goes, goes, after the
safety chain and with Undo, and nothing else.
"""

from __future__ import annotations

from dataclasses import fields
import json
from pathlib import Path
import time
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.recorder import get_instance
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.storage_manager import safety, settings_copy
from custom_components.storage_manager.const import (
    DEFAULT_OPTIONS,
    DOMAIN,
    PACKAGE_FILE,
    TIER_DEFAULT,
    TIER_STANDARD,
)
from custom_components.storage_manager.files import KEEPABLE
from custom_components.storage_manager.recorder_config import PackagesInfo
from custom_components.storage_manager.settings_copy import (
    COPIED_OPTIONS,
    NOT_COPIED,
    SECTIONS,
    STATES_KEPT,
    STATES_KEY,
    _stored_states,
)
from custom_components.storage_manager.store import ManagerData

from .conftest import setup_entry
from .helpers import Q_STATES, _event_rows, _query, _ws

pytestmark = pytest.mark.usefixtures("prepared_hass")


async def _record(hass: HomeAssistant, *entity_ids: str) -> None:
    for entity_id in entity_ids:
        for value in ("1", "2", "3"):
            hass.states.async_set(entity_id, value)
    await async_wait_recording_done(hass)


async def _rows(hass: HomeAssistant, entity_id: str) -> int:
    return len(await _query(hass, Q_STATES, entity_id))


def _packages(hass: HomeAssistant, coordinator: Any) -> Path:
    folder = Path(hass.config.config_dir) / "packages"
    folder.mkdir(exist_ok=True)
    coordinator.packages = PackagesInfo(
        mode="include_dir_named", directory=folder, file=folder / PACKAGE_FILE
    )
    return folder / PACKAGE_FILE


def _device(hass: HomeAssistant, key: str, name: str) -> tuple[str, str]:
    """A device of the integration "plug" with one entity: their ids."""
    source = MockConfigEntry(domain="plug")
    source.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=source.entry_id, identifiers={("plug", key)}, name=name, model="P1"
    )
    entity = er.async_get(hass).async_get_or_create(
        "sensor", "plug", key, suggested_object_id=f"plug_{key}", device_id=device.id
    )
    return device.id, entity.entity_id


def _file(coordinator: Any, **settings: Any) -> dict[str, Any]:
    """An exported file with these sections changed."""
    content = json.loads(json.dumps(coordinator.settings_copy.export()["content"]))
    content["settings"].update(settings)
    return content


async def _load(coordinator: Any, **source: Any) -> dict[str, Any]:
    preview = await coordinator.settings_copy.async_preview(**source)
    return await coordinator.settings_copy.async_load(preview["token"], **source)


def _keys(preview: dict[str, Any]) -> dict[str, int]:
    return {c["key"]: c["n"] for c in preview["changes"]}


def _left(preview: dict[str, Any]) -> dict[str, list[str]]:
    return {i["reason"]: i["names"] for i in preview["left_out"]}


def test_every_field_and_option_is_copied_or_left_out_on_purpose() -> None:
    """A new one (a password, say) must be put on one of the two lists."""
    copied = {name for names in SECTIONS.values() for name in names}
    assert copied | NOT_COPIED == {f.name for f in fields(ManagerData)}
    assert not copied & NOT_COPIED
    # written out, so that an option added to the defaults is decided here
    assert set(COPIED_OPTIONS) == {
        # nothing secret may ever be on this list
        *("update_interval", "low_space_percent", "forecast_warning_days", "backup_rotation"),
        *("keep_daily", "keep_weekly", "keep_monthly", "require_offsite", "analysis_hour"),
        *("backup_before_delete", "targeted_backup", "nightly_run", "nightly_thinning"),
        *("extra_folders", "notify_services", "notify_disk", "notify_backups", "notify_database"),
    }


async def test_a_state_is_kept_per_change_and_survives_a_reload(hass: HomeAssistant) -> None:
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _record(hass, "sensor.a")
    assert coordinator.settings_copy.states()["states"] == []
    coordinator.tiers.set_tier("sensor.a", "7")
    coordinator.async_update_listeners()
    coordinator.advice.set_kind_rules({"noise": "3"})
    states = coordinator.settings_copy.states()["states"]
    # newest first: before the kind's rule, and before both
    assert [_keys(s) for s in states] == [{"kind_rules": 1}, {"kind_rules": 1, "retention": 1}]
    assert states[0]["at"] == states[1]["until"]
    # nothing changed: nothing new
    coordinator.async_update_listeners()
    assert len(coordinator.settings_copy.states()["states"]) == 2

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    again = entry.runtime_data.settings_copy.states()["states"]
    assert [s["id"] for s in again] == [s["id"] for s in states]
    # the closed instance writes nothing any more
    coordinator.settings_copy.note()
    await coordinator.settings_copy.async_close()

    # ten and no more; many changes in a row do not push out what held for long
    copy = entry.runtime_data.settings_copy
    long = copy._states[0]
    long["at"] -= 3600
    for days in range(STATES_KEPT + 5):
        entry.runtime_data.statistics_age.set_forever(f"import:{days}", True)
        copy.note()
    assert len(entry.runtime_data.settings_copy.states()["states"]) == STATES_KEPT
    assert copy._states[0] is long
    for state in copy._states[:-1]:
        state["at"] = state["until"] - 3600
    entry.runtime_data.statistics_age.set_forever("import:last", True)
    copy.note()
    assert long not in copy._states
    assert len(copy._states) == STATES_KEPT + 1


async def test_removing_the_integration_deletes_the_states(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    entry = await setup_entry(hass)
    await entry.runtime_data.settings_copy.async_close()
    assert STATES_KEY in hass_storage
    assert await hass.config_entries.async_remove(entry.entry_id)
    assert STATES_KEY not in hass_storage


async def test_damaged_states_are_left_out(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    hass_storage[STATES_KEY] = {
        "version": 1,
        "key": STATES_KEY,
        "data": {"states": ["x", {"id": "a" * 16, "at": 1, "seen": 1, "settings": {}}]},
    }
    coordinator = (await setup_entry(hass)).runtime_data
    assert coordinator.settings_copy.states() == {"states": [], "loading": False}
    assert settings_copy._stored_states(None) == []


async def test_what_storage_manager_changes_itself_is_no_new_state(hass: HomeAssistant) -> None:
    """A followed rename and a new sensor's automatic rule, but not a change by hand."""
    coordinator = (await setup_entry(hass)).runtime_data
    _, plug = _device(hass, "a", "Plug")
    coordinator.tiers.set_tier(plug, "7")
    coordinator.async_update_listeners()
    before = len(coordinator.settings_copy.states()["states"])
    er.async_get(hass).async_update_entity(plug, new_entity_id="sensor.renamed")
    await hass.async_block_till_done()
    assert coordinator.store.data.retention == {"sensor.renamed": "7"}
    coordinator.store.data.retention["sensor.new"] = "3"
    coordinator.store.data.auto_applied = ["sensor.new"]
    assert len(coordinator.settings_copy.states()["states"]) == before
    # the automatic rule changed by hand: that is one
    coordinator.tiers.set_tier("sensor.new", "1")
    assert len(coordinator.settings_copy.states()["states"]) == before + 1

    # the state before the rename names the entity as it is called now
    oldest = coordinator.settings_copy.states()["states"][-1]["id"]
    assert (await coordinator.settings_copy.async_preview(state_id=oldest))["left_out"] == []


async def test_noting_never_breaks_an_update(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    with patch.object(coordinator.settings_copy, "current", side_effect=ValueError):
        coordinator.async_update_listeners()
    assert "could not be noted" in caplog.text


async def test_bringing_a_state_back_deletes_what_its_preview_named_with_undo(
    hass: HomeAssistant,
) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    device, plug = _device(hass, "a", "Plug")
    await _record(hass, "sensor.a", "sensor.b", plug)
    coordinator.tiers.set_tier("sensor.a", "drop")
    coordinator.store.data.group_rules[f"device:{device}"] = "drop"
    coordinator.async_update_listeners()
    # changed by mistake: both back to the standard
    coordinator.tiers.set_tier("sensor.a", TIER_STANDARD)
    coordinator.store.data.group_rules.clear()
    state = coordinator.settings_copy.states()["states"][0]["id"]

    preview = await coordinator.settings_copy.async_preview(state_id=state)
    assert preview["source"]["kind"] == "state"
    assert preview["entity_ids"] == ["sensor.a", plug]
    assert preview["safety"]["backup"]["action"] == "undo"
    # the device by its name, not its id
    assert [c["names"] for c in preview["changes"] if c["key"] == "group_rules"] == [["Plug"]]
    # nothing happened yet
    assert await _rows(hass, "sensor.a") == 3

    result = await coordinator.settings_copy.async_load(preview["token"], state_id=state)
    await async_wait_recording_done(hass)
    assert result["blocked"] is None
    data = coordinator.store.data
    assert data.retention == {"sensor.a": "drop"}
    assert data.group_optout == []
    assert data.group_rules == {f"device:{device}": "drop"}
    assert [await _rows(hass, e) for e in ("sensor.a", "sensor.b", plug)] == [0, 3, 0]
    assert data.history[-1]["action"] == "settings_loaded"
    # the settings before it are a state themselves: the way back
    assert _keys(coordinator.settings_copy.states()["states"][0]) == {
        "retention": 1,
        "standard_kept": 1,
        "group_rules": 1,
    }

    await coordinator.undo.async_undo(result["undo"]["id"])
    await async_wait_recording_done(hass)
    assert [await _rows(hass, e) for e in ("sensor.a", plug)] == [3, 3]
    assert coordinator.rules.tier_of("sensor.a") == TIER_STANDARD
    assert data.group_rules == {}


async def test_a_load_that_would_do_something_else_by_now_asks_again(hass: HomeAssistant) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    await _record(hass, "sensor.a", "sensor.b")
    content = _file(coordinator, retention={"sensor.a": "drop"})
    preview = await coordinator.settings_copy.async_preview(content=content)
    coordinator.tiers.set_tier("sensor.b", "1")
    result = await coordinator.settings_copy.async_load(preview["token"], content=content)
    assert result["changed"] is True
    assert _keys(result["preview"]) == {"retention": 2}
    assert await _rows(hass, "sensor.a") == 3
    assert coordinator.store.data.retention == {"sensor.b": "1"}


async def test_a_stopped_safety_chain_changes_nothing(hass: HomeAssistant) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    await _record(hass, "sensor.a")
    content = _file(
        coordinator,
        retention={"sensor.a": "drop"},
        kind_rules={"noise": "3"},
        options={"keep_daily": 3},
    )
    before = coordinator.settings_copy.current()
    stopped = AsyncMock(side_effect=safety.SafetyError("corrupt"))
    with patch.object(safety, "async_run", stopped):
        result = await _load(coordinator, content=content)
    assert result["blocked"]["reason"] == "corrupt"
    assert coordinator.settings_copy.current() == before
    assert await _rows(hass, "sensor.a") == 3
    assert coordinator.store.data.history[-1]["details"]["blocked"] == "corrupt"


@pytest.mark.parametrize("value", [None, 1, "x", [1], [["x"]], [{}], {"x": ["y"]}, {"": {}}])
async def test_no_shape_of_a_section_breaks_a_load(hass: HomeAssistant, value: Any) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    before = coordinator.settings_copy.current()
    for section in SECTIONS:
        content = _file(coordinator, **{section: value})
        await coordinator.settings_copy.async_preview(content=content)
        # and one level deeper, with the names that exist
        if isinstance(before[section], dict):
            inner = dict.fromkeys(before[section], value)
            content = _file(coordinator, **{section: inner})
            await coordinator.settings_copy.async_preview(content=content)
    content = _file(coordinator, **dict.fromkeys(SECTIONS, value), devices=value)
    await _load(coordinator, content=content)


async def test_a_state_from_before_a_section_existed_leaves_it_alone(hass: HomeAssistant) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    coordinator.advice.set_kind_rules({"noise": "3"})
    copy = coordinator.settings_copy
    del copy._states[0]["settings"]["kept_files"]
    coordinator.store.data.kept_files = [KEEPABLE[0]]
    assert _stored_states({"states": copy._states}) == copy._states
    state = coordinator.settings_copy.states()["states"][-1]
    assert _keys(state) == {"kind_rules": 1}
    await _load(coordinator, state_id=state["id"])
    assert coordinator.store.data.kept_files == [KEEPABLE[0]]


async def test_one_load_at_a_time(hass: HomeAssistant) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    content = _file(coordinator, kind_rules={"noise": "3"})
    token = (await coordinator.settings_copy.async_preview(content=content))["token"]
    async with coordinator.lock:
        with pytest.raises(HomeAssistantError, match="Another cleanup"):
            await coordinator.settings_copy.async_load(token, content=content)
    copy = coordinator.settings_copy
    copy._loading = True
    with pytest.raises(HomeAssistantError, match="Another cleanup"):
        await coordinator.settings_copy.async_load(token, content=content)
    # a page opened meanwhile can say so
    assert coordinator.settings_copy.states()["loading"] is True
    copy._loading = False
    assert coordinator.settings_copy.states()["loading"] is False
    real = copy._async_plan

    async def meanwhile(*args: Any) -> Any:
        plan = await real(*args)
        copy._loading = True
        return plan

    with (
        patch.object(copy, "_async_plan", meanwhile),
        pytest.raises(HomeAssistantError, match="Another cleanup"),
    ):
        await coordinator.settings_copy.async_load(token, content=content)
    copy._loading = False


async def test_a_file_brings_everything_to_another_home_assistant(hass: HomeAssistant) -> None:
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    package = _packages(hass, coordinator)
    await _record(hass, "sensor.a", "sensor.b", "sensor.c")
    hass.services.async_register("notify", "phone", lambda call: None)
    folder = Path(hass.config.config_dir) / "media"
    folder.mkdir()
    wanted = {
        "retention": {"sensor.a": "7"},
        "standard_kept": ["sensor.b"],
        "excluded": ["sensor.c"],
        "filters": {"domains": ["sun"], "entity_globs": ["sensor.x*"], "event_types": []},
        "recorder": {"purge_keep_days": 30, "commit_interval": 10},
        "event_retention": {"some_event": 3},
        "kind_rules": {"noise": "3"},
        "kind_auto": ["noise"],
        "statistics_limits": {"other": 24, "energy": None},
        "statistics_forever": ["import:cost", "sensor.a"],
        "statistics_off": ["sensor.b"],
        "kept_files": [settings_copy.files.KEEPABLE[0]],
    }
    options = {"keep_daily": 3, "notify_services": ["phone"], "extra_folders": [str(folder)]}
    content = _file(coordinator, **wanted, options=options)
    result = await _load(coordinator, content=content)
    await hass.async_block_till_done()
    assert (result["blocked"], result["packages_missing"]) == (None, False)
    now = coordinator.settings_copy.current()
    assert {k: now[k] for k in wanted} == wanted
    assert {k: now["options"][k] for k in options} == options
    # an option the file does not name stays
    assert now["options"]["update_interval"] == DEFAULT_OPTIONS["update_interval"]
    assert coordinator.options["keep_daily"] == 3
    written = package.read_text()
    assert "sensor.c" in written and "purge_keep_days: 30" in written
    assert result["restart_required"] is True
    # one entry in the activity, and the same file again changes nothing
    assert [h["action"] for h in coordinator.store.data.history].count("recorder_changes") == 0
    assert (await coordinator.settings_copy.async_preview(content=content))["changes"] == []


async def test_what_this_home_assistant_does_not_have_is_left_out(hass: HomeAssistant) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    device, _ = _device(hass, "a", "Washer")
    _device(hass, "b", "Twin")
    _device(hass, "c", "Twin")
    await _record(hass, "sensor.a")
    described = {"manufacturer": None, "model": "P1"}
    content = _file(
        coordinator,
        retention={"sensor.a": "7", "sensor.elsewhere": "drop"},
        excluded=["sensor.a"],
        group_rules={
            "device:other1": "3",
            "device:other2": "1",
            "device:other3": "1",
            "device:other4": "1",
            "integration:unknown": "1",
            "integration:plug": "excluded",
        },
        devices={
            "other1": {"name": "Washer", **described},
            "other2": {"name": "Twin", **described},
            "other3": {"name": "Dryer", **described},
        },
        options={"notify_services": ["gone"], "extra_folders": ["/nowhere", "/a\0b"]},
        small_backups={"on": True, "agents": ["cloud.gone"], "addons": ["app_gone"], "every": 2},
    )
    preview = await coordinator.settings_copy.async_preview(content=content)
    assert _left(preview) == {
        "entities": ["sensor.elsewhere"],
        "packages": ["plug", "sensor.a"],
        # two of that name, none of that name, one the file does not describe
        "devices": ["Dryer", "Twin", "other4"],
        "integrations": ["unknown"],
        "notify": ["gone"],
        "folders": ["/a\0b", "/nowhere"],
        "places": ["cloud.gone"],
        "apps": ["app_gone"],
    }
    await _load(coordinator, content=content)
    data = coordinator.store.data
    # the device by name, maker and model
    assert data.group_rules == {f"device:{device}": "3"}
    assert data.retention == {"sensor.a": "7"}
    assert data.excluded == []
    # none of the places is here: the small backups stay as they are
    assert coordinator.small_backups.on is False


async def test_two_devices_that_match_the_same_one_are_left_out(hass: HomeAssistant) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    _device(hass, "a", "Washer")
    was = {"name": "Washer", "manufacturer": None, "model": "P1"}
    content = _file(
        coordinator,
        group_rules={"device:x": "3", "device:y": "drop"},
        devices={"x": was, "y": was},
    )
    preview = await coordinator.settings_copy.async_preview(content=content)
    assert (preview["changes"], _left(preview)) == ([], {"devices": ["Washer"]})


async def test_nonsense_in_a_file_is_named_and_left_out(hass: HomeAssistant) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    _packages(hass, coordinator)
    await _record(hass, "sensor.a")
    content = _file(
        coordinator,
        retention={"sensor.a": ["7"], "sensor.b": "forever"},
        standard_kept="sensor.a",
        excluded=[1, "no id"],
        filters={"domains": "sun", "entity_globs": [" sensor.* ", ""]},
        recorder={"purge_keep_days": 0, "auto_purge": "yes", "commit_interval": True},
        group_rules={"device:": "3", "area:x": "3", "integration:plug": "2"},
        event_retention={"state_changed": 1, "x": 2, "y": True},
        kind_rules={"power": "excluded", "nothing": "3"},
        kind_auto=["nothing", ["x"]],
        statistics_limits={"other": 5, "energy": 12},
        kept_files=["../secrets.yaml"],
        options={"keep_daily": 0, "nightly_run": 1, "extra_folders": [1], "token": "x"},
        small_backups={"every": 5, "keep": 1, "on": "yes"},
    )
    preview = await coordinator.settings_copy.async_preview(content=content)
    assert _keys(preview) == {"filters": 1, "statistics_limits": 1}
    named = _left(preview)["not_understood"]
    assert {"standard_kept", "1", "no id", "purge_keep_days", "auto_purge"} <= set(named)
    assert {"power", "keep_daily", "nightly_run", "extra_folders", "state_changed"} <= set(named)
    assert {"filters: domains", "small_backups: every", "../secrets.yaml"} <= set(named)
    await _load(coordinator, content=content)
    assert "token" not in coordinator.config_entry.options


@pytest.mark.parametrize(
    ("content", "error"),
    [
        (None, "settings_file_wrong"),
        ({"type": "other"}, "settings_file_wrong"),
        ({"type": "storage_manager_settings", "format": 2}, "settings_file_newer"),
        ({"type": "storage_manager_settings", "format": True}, "settings_file_wrong"),
        (
            {"type": "storage_manager_settings", "format": 1, "settings": {}},
            "settings_file_wrong",
        ),
    ],
)
async def test_a_wrong_file_is_refused(hass: HomeAssistant, content: Any, error: str) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    with pytest.raises(HomeAssistantError, match=error):
        await coordinator.settings_copy.async_preview(content=content)
    with pytest.raises(HomeAssistantError, match="settings_state_gone"):
        await coordinator.settings_copy.async_preview(state_id="0" * 16)


async def test_a_file_from_before_a_rename_finds_the_entity(hass: HomeAssistant) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    await _record(hass, "sensor.new", "sensor.taken", "sensor.other")
    content = _file(coordinator, retention={"sensor.old": "7", "sensor.taken": "3"})
    later = time.time() + 5
    coordinator.store.data.renamed = [
        ["sensor.old", "sensor.new", later],
        ["sensor.taken", "sensor.other", later],
    ]
    await _load(coordinator, content=content)
    # an id that exists here means that entity: the file may be from elsewhere
    assert coordinator.store.data.retention == {"sensor.new": "7", "sensor.taken": "3"}


async def test_the_original_of_a_lean_copy_stays_out_and_in_no_file(hass: HomeAssistant) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    _packages(hass, coordinator)
    await _record(hass, "sensor.a", "sensor.b")
    data = coordinator.store.data
    data.excluded = ["sensor.a", "sensor.b"]
    data.lean_templates = {"sensor.a": {"blocks": [], "excluded_by_us": True}}
    content = _file(coordinator)
    assert content["settings"]["excluded"] == ["sensor.b"]
    content["settings"]["excluded"] = []
    await _load(coordinator, content=content)
    assert data.excluded == ["sensor.a"]


async def test_settings_of_the_users_own_yaml_are_not_touched(hass: HomeAssistant) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    _packages(hass, coordinator)
    (Path(hass.config.config_dir) / "configuration.yaml").write_text(
        "recorder:\n  purge_keep_days: 10\n  commit_interval: 7\n"
    )
    await coordinator.async_refresh_locked()
    # what counts here is in the file, also what the YAML says
    content = _file(coordinator)
    assert content["settings"]["recorder"] == {"purge_keep_days": 10, "commit_interval": 7}
    content["settings"]["recorder"] = {"purge_keep_days": 3, "auto_repack": False}
    preview = await coordinator.settings_copy.async_preview(content=content)
    assert _left(preview) == {"yaml": ["commit_interval", "purge_keep_days"]}
    assert preview["standard"] is None
    await _load(coordinator, content=content)
    assert coordinator.store.data.settings == {"auto_repack": False}


async def test_a_shorter_standard_and_the_purge_switched_on_are_named(hass: HomeAssistant) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    _packages(hass, coordinator)
    instance = get_instance(hass)
    days = instance.keep_days
    coordinator.store.data.settings = {"purge_keep_days": days}
    shorter = _file(coordinator, recorder={"purge_keep_days": 2})
    preview = await coordinator.settings_copy.async_preview(content=shorter)
    assert preview["standard"] == {"from": days, "to": 2, "purge_on": False, "bytes": 0}
    longer = _file(coordinator, recorder={"purge_keep_days": days + 5})
    assert (await coordinator.settings_copy.async_preview(content=longer))["standard"] is None
    off = _file(coordinator, recorder={"purge_keep_days": 2, "auto_purge": False})
    assert (await coordinator.settings_copy.async_preview(content=off))["standard"] is None
    with patch.object(instance, "auto_purge", False):
        on = _file(coordinator, recorder={"purge_keep_days": days, "auto_purge": True})
        preview = await coordinator.settings_copy.async_preview(content=on)
        assert preview["standard"]["purge_on"] is True
        # kept longer has no meaning while nothing is purged
        await _record(hass, "sensor.a")
        long = _file(coordinator, retention={"sensor.a": "365"})
        assert _left(await coordinator.settings_copy.async_preview(content=long)) == {
            "purge_off": ["sensor.a"]
        }


async def test_events_a_shorter_rule_cuts_go_with_an_undo_of_their_own(hass: HomeAssistant) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    for _ in range(4):
        hass.bus.async_fire("noisy_event", {})
    await async_wait_recording_done(hass)
    coordinator.store.data.event_retention = {"gone_rule": 1}
    content = _file(coordinator, event_retention={"noisy_event": 1})
    ahead = time.time() + 3 * 86400
    with patch("custom_components.storage_manager.event_retention.time.time", return_value=ahead):
        preview = await coordinator.settings_copy.async_preview(content=content)
        assert [(e["event_type"], e["rows"]) for e in preview["events"]] == [("noisy_event", 4)]
        assert preview["safety"] is not None
        # its own chain stops: the rule is not set, the rest is loaded, and it is said
        stopped = {"blocked": {"reason": "no_space", "detail": "1"}}
        with patch.object(
            coordinator.event_retention, "_async_delete_now", AsyncMock(return_value=stopped)
        ):
            result = await _load(coordinator, content=content)
        assert result["events_blocked"] == [{"event_type": "noisy_event", "reason": "no_space"}]
        assert coordinator.store.data.event_retention == {}
        result = await _load(coordinator, content=content)
    await async_wait_recording_done(hass)
    assert result["events_blocked"] == []
    assert _event_rows(hass, "noisy_event") == 0
    assert coordinator.store.data.event_retention == {"noisy_event": 1}
    entry = next(h for h in coordinator.store.data.history if h["action"] == "event_retention")
    assert entry["details"]["undo"]


async def test_limits_for_statistics_wait_for_their_own_yes(hass: HomeAssistant) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    await _record(hass, "sensor.a")
    data = coordinator.store.data
    data.stats_keep_months, data.stats_limits_applied = 12, [12, None]
    data.stats_forever = ["sensor.a"]
    assert coordinator.statistics_age.status()["active"]
    same = await coordinator.settings_copy.async_preview(content=_file(coordinator))
    assert same["statistics_wait"] is False
    content = _file(coordinator, statistics_forever=[])
    assert (await coordinator.settings_copy.async_preview(content=content))[
        "statistics_wait"
    ] is True
    await _load(coordinator, content=content)
    assert data.stats_forever == []
    assert not coordinator.statistics_age.status()["active"]


async def test_switching_statistics_on_again_clears_nothing_later(hass: HomeAssistant) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    _packages(hass, coordinator)
    await _record(hass, "sensor.a")
    data = coordinator.store.data
    data.stats_off, data.stats_off_sweep = ["sensor.a"], {"sensor.a": 1.0}
    await _load(coordinator, content=_file(coordinator, statistics_off=[]))
    assert (data.stats_off, data.stats_off_sweep) == ([], {})


def _backup(name: str, day: int, *, remote: bool) -> dict[str, Any]:
    return {
        "backup_id": name,
        "name": name,
        "date": f"2026-11-{day:02d}T03:00:00+00:00",
        "local_agents": ["backup.local"],
        "remote_agents": ["cloud.x"] if remote else [],
        "local_size": 100,
        "small": name.startswith("small"),
    }


async def test_backups_the_loaded_options_delete_are_named(hass: HomeAssistant) -> None:
    coordinator = (await setup_entry(hass, {"backup_rotation": True, "keep_daily": 5})).runtime_data
    listed = {
        "backups": [
            *(_backup(f"full {d}", d, remote=d != 20) for d in (20, 21, 22, 23, 24)),
            *(_backup(f"small {d}", d, remote=True) for d in (21, 22, 23)),
        ]
    }
    fewer = {"keep_daily": 2, "keep_weekly": 0, "keep_monthly": 0, "require_offsite": False}
    content = _file(coordinator, options=fewer)
    real = coordinator.cached_value
    with patch.object(
        coordinator, "cached_value", lambda key: listed if key == "backups" else real(key)
    ):
        coordinator.store.data.small_backups = {"on": True, "keep": 12}
        content["settings"]["small_backups"] = {"on": True, "keep": 6}
        preview = await coordinator.settings_copy.async_preview(content=content)
        assert preview["backups"]["count"] == 3
        assert preview["backups"]["only_here"] == 1
        assert preview["backups"]["bytes"] == 300
        assert preview["small"] == {"keep": 6}
        # small backups switched off are thinned out like the others
        content["settings"]["small_backups"] = {"on": False}
        preview = await coordinator.settings_copy.async_preview(content=content)
        assert "small 21" in preview["backups"]["names"]
        assert preview["small"] is None
        # what goes now anyway is not the load's doing
        same = await coordinator.settings_copy.async_preview(content=_file(coordinator))
        assert same["backups"] is None
        # rotation off
        content["settings"]["options"] = {"backup_rotation": False}
        assert (await coordinator.settings_copy.async_preview(content=content))["backups"] is None
    with patch.object(
        coordinator, "cached_value", lambda key: None if key == "backups" else real(key)
    ):
        content = _file(coordinator, options=fewer)
        preview = await coordinator.settings_copy.async_preview(content=content)
        # not read yet: said, not left out
        assert preview["backups"]["count"] is None
        same = await coordinator.settings_copy.async_preview(content=_file(coordinator))
        assert same["backups"] is None


async def test_nightly_run_switched_on_is_named(hass: HomeAssistant) -> None:
    coordinator = (await setup_entry(hass, {"nightly_run": False})).runtime_data
    content = _file(coordinator, options={"nightly_run": True})
    assert (await coordinator.settings_copy.async_preview(content=content))["nightly_on"] is True


async def test_small_backups_are_set_or_wait_for_their_own_yes(hass: HomeAssistant) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    manager = MagicMock(backup_agents={"cloud.x": MagicMock()})
    wanted = {"on": True, "every": 2, "agents": ["cloud.x"]}
    content = _file(coordinator, small_backups=wanted)
    small = coordinator.small_backups
    with (
        patch("custom_components.storage_manager.backups.backup_manager", return_value=manager),
        patch.object(small, "status", return_value={}),
        patch.object(coordinator, "async_refresh", AsyncMock()),
    ):
        with patch.object(small, "async_needs_yes", AsyncMock(return_value=True)):
            preview = await coordinator.settings_copy.async_preview(content=content)
            assert _left(preview) == {"small_counted": ["small_backups"]}
        await _load(coordinator, content=content)
        assert {k: small.settings[k] for k in wanted} == wanted
        # a file without a place keeps the one chosen here
        await _load(coordinator, content=_file(coordinator, small_backups={"on": False}))
        assert small.settings["agents"] == ["cloud.x"]
    coordinator.store.data.small_backups = {}
    # no place chosen anywhere: this device
    await _load(coordinator, content=_file(coordinator, small_backups={"every": 6}))
    assert (small.settings["every"], small.settings["agents"]) == (6, [])


async def test_another_hour_for_the_analysis_reloads_at_the_end(hass: HomeAssistant) -> None:
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    content = _file(coordinator, options={"analysis_hour": 5}, kind_rules={"noise": "3"})
    assert (await _load(coordinator, content=content))["blocked"] is None
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.runtime_data is not coordinator
    assert entry.runtime_data.store.data.kind_rules == {"noise": "3"}
    states = entry.runtime_data.settings_copy.states()["states"]
    assert [_keys(s) for s in states] == [{"kind_rules": 1, "options": 1}]


async def test_a_rule_that_stops_recording_reaches_the_package_file(hass: HomeAssistant) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    package = _packages(hass, coordinator)
    _, plug = _device(hass, "a", "Plug")
    await _record(hass, plug)
    content = _file(coordinator, group_rules={"integration:plug": "excluded"})
    result = await _load(coordinator, content=content)
    await async_wait_recording_done(hass)
    assert plug in package.read_text()
    assert await _rows(hass, plug) == 0
    assert result["undo"]
    assert coordinator.rules.tier_of(plug) == TIER_DEFAULT


async def test_over_the_websocket(hass: HomeAssistant, hass_ws_client) -> None:
    coordinator = (await setup_entry(hass)).runtime_data
    await _record(hass, "sensor.a")
    client = await hass_ws_client(hass)
    coordinator.tiers.set_tier("sensor.a", "7")
    answer = await _ws(client, {"type": f"{DOMAIN}/settings_states"})
    state = answer["result"]["states"][0]["id"]
    answer = await _ws(client, {"type": f"{DOMAIN}/settings_preview", "state_id": state})
    token = answer["result"]["token"]
    answer = await _ws(
        client, {"type": f"{DOMAIN}/settings_load", "state_id": state, "token": token}
    )
    assert answer["result"]["changed"] is False
    assert coordinator.store.data.retention == {}
    exported = (await _ws(client, {"type": f"{DOMAIN}/settings_export"}))["result"]
    assert exported["filename"].endswith(".json")
    answer = await _ws(
        client, {"type": f"{DOMAIN}/settings_preview", "content": exported["content"]}
    )
    assert answer["result"]["changes"] == []
    answer = await _ws(client, {"type": f"{DOMAIN}/settings_preview", "content": ["x"]})
    assert answer["error"]["message"] == "settings_file_wrong"
