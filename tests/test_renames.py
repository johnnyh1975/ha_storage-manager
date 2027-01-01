"""Rules follow an entity that is renamed."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path
import time
from unittest.mock import AsyncMock, patch

import attr
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.recorder import get_instance
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.storage_manager import database
from custom_components.storage_manager.const import PACKAGE_FILE
from custom_components.storage_manager.undo_service import REVERTS_KEY

from .conftest import setup_entry
from .helpers import Q_STATES, _query

pytestmark = pytest.mark.usefixtures("prepared_hass")


async def _setup(hass: HomeAssistant, packages: bool = True):
    if packages:
        (Path(hass.config.config_dir) / "configuration.yaml").write_text(
            "homeassistant:\n  packages: !include_dir_named packages\n", encoding="utf-8"
        )
    entry = await setup_entry(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    reg = er.async_get(hass)
    entity_id = reg.async_get_or_create(
        "sensor", "demo", "power_1", suggested_object_id="washer_power"
    ).entity_id
    return entry, reg, entity_id


async def _rename(hass: HomeAssistant, reg: er.EntityRegistry, old: str, new: str) -> None:
    reg.async_update_entity(old, new_entity_id=new)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_rules_follow_a_rename(hass: HomeAssistant) -> None:
    """Tier, exclusion, statistics switch, dismissal and kind rule move to the new id."""
    entry, reg, old = await _setup(hass)
    coordinator = entry.runtime_data
    data = coordinator.store.data
    data.retention[old] = "3"
    data.excluded.append(old)
    data.stats_off.append(old)
    data.stats_forever = [old]
    data.dismissed[old] = "tier"
    data.auto_applied.append(old)
    data.rate_baselines[old] = [120.0, 7.0, 0.0]
    data.disabled_dead[old] = "2026-12-01T00:00:00+00:00"
    data.seen_off[old] = 1.0
    await coordinator.async_sync_package()

    new = "sensor.washing_machine_power"
    await _rename(hass, reg, old, new)

    assert data.retention == {new: "3"}
    assert data.excluded == [new]
    assert data.stats_off == [new]
    # the old id stays until an analysis shows that nothing is left under it
    assert data.stats_forever == [old, new]
    data.analysis = {"statistics": {new: {}}}
    coordinator.statistics_age.forget_gone()
    assert data.stats_forever == [new]
    assert data.dismissed == {new: "tier"}
    assert data.auto_applied == [new]
    assert new in data.rate_baselines and old not in data.rate_baselines
    assert new in data.disabled_dead and old not in data.disabled_dead
    assert new in data.seen_off and old not in data.seen_off
    # the package file names the new id, so the recorder keeps excluding it after a restart
    content = (Path(hass.config.config_dir) / "packages" / PACKAGE_FILE).read_text(encoding="utf-8")
    assert new in content and old not in content
    assert coordinator.recorder_settings.status()["restart_required"] is True
    last = data.history[-1]
    assert last["action"] == "rename_followed"
    assert last["details"]["from"] == old and last["details"]["to"] == new


async def test_rename_without_rules_changes_nothing(hass: HomeAssistant) -> None:
    """An entity without rules leaves stored data and the history alone."""
    entry, reg, old = await _setup(hass)
    data = entry.runtime_data.store.data
    before = len(data.history)
    await _rename(hass, reg, old, "sensor.something_else")
    assert len(data.history) == before
    assert data.retention == {}


async def test_a_renamed_entity_keeps_its_own_rule(hass: HomeAssistant) -> None:
    """Not the one the new id still had from an entity that is gone."""
    entry, reg, old = await _setup(hass)
    data = entry.runtime_data.store.data
    new = "sensor.taken"
    data.retention[old] = "1"
    data.retention[new] = "7"
    # the new id must be free in the registry for the rename itself
    await _rename(hass, reg, old, new)
    assert data.retention == {new: "1"}


async def test_lean_copy_follows_both_renames(hass: HomeAssistant) -> None:
    """The lean copy's original and its copy ids follow a rename."""
    entry, reg, old = await _setup(hass)
    data = entry.runtime_data.store.data
    data.lean_templates[old] = {
        "attributes": [],
        "blocks": [],
        "entity_ids": ["sensor.washer_power_lean"],
        "created": "2026-12-01T00:00:00+00:00",
        "excluded_by_us": False,
    }
    new = "sensor.washer"
    await _rename(hass, reg, old, new)
    assert list(data.lean_templates) == [new]

    copy = reg.async_get_or_create(
        "sensor", "template", "lean_1", suggested_object_id="washer_power_lean"
    ).entity_id
    await _rename(hass, reg, copy, "sensor.washer_lean")
    assert data.lean_templates[new]["entity_ids"] == ["sensor.washer_lean"]


async def test_rename_without_packages_keeps_the_stored_rule(hass: HomeAssistant) -> None:
    """Without packages the stored exclusion still moves; the file is not written."""
    entry, reg, old = await _setup(hass, packages=False)
    data = entry.runtime_data.store.data
    data.excluded.append(old)
    new = "sensor.renamed"
    await _rename(hass, reg, old, new)
    assert data.excluded == [new]
    assert not (Path(hass.config.config_dir) / "packages" / PACKAGE_FILE).exists()


async def test_other_registry_updates_are_ignored(hass: HomeAssistant) -> None:
    """Changing a name or icon is no rename."""
    entry, reg, old = await _setup(hass)
    data = entry.runtime_data.store.data
    data.retention[old] = "3"
    reg.async_update_entity(old, name="Washer")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert data.retention == {old: "3"}


async def test_a_rename_without_rules_is_kept_for_undo(hass: HomeAssistant) -> None:
    """Undo needs every rename, also of entities without rules: it is saved."""
    coordinator = (await setup_entry(hass)).runtime_data
    reg = er.async_get(hass)
    reg.async_get_or_create("sensor", "demo", "plain", suggested_object_id="plain")
    with patch.object(coordinator.store, "schedule_save") as save:
        reg.async_update_entity("sensor.plain", new_entity_id="sensor.renamed")
        await hass.async_block_till_done()
    assert [r[:2] for r in coordinator.store.data.renamed] == [["sensor.plain", "sensor.renamed"]]
    save.assert_called()


async def test_many_renames_at_once_keep_every_exclusion(hass: HomeAssistant) -> None:
    """A device renamed with its entities fires one event each: the package file ends up
    with every excluded entity under its new id."""
    entry, reg, _ = await _setup(hass)
    coordinator = entry.runtime_data
    ids = [f"sensor.many_{n}" for n in range(12)]
    for n, entity_id in enumerate(ids):
        reg.async_get_or_create("sensor", "demo", f"m{n}", suggested_object_id=entity_id[7:])
    await coordinator.retention.async_apply_recorder_changes(
        excluded=dict.fromkeys(ids, True), purge_now=False
    )
    for entity_id in ids:
        reg.async_update_entity(entity_id, new_entity_id=entity_id.replace("many", "moved"))
    await hass.async_block_till_done(wait_background_tasks=True)
    written = coordinator.store.data.package_written
    text = (Path(hass.config.config_dir) / "packages" / PACKAGE_FILE).read_text()
    for entity_id in ids:
        new = entity_id.replace("many", "moved")
        assert new in text
        assert new in str(written)


async def test_a_closed_store_writes_no_package(hass: HomeAssistant) -> None:
    """After the unload closed the store, a late change writes no file: the next
    instance does, from what it loaded."""
    entry, _reg, old = await _setup(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.excluded.append(old)
    await coordinator.store.async_close()
    try:
        assert await coordinator.async_sync_package() is False
        assert not (Path(hass.config.config_dir) / "packages" / PACKAGE_FILE).exists()
    finally:
        coordinator.store._closed = False  # noqa: SLF001 - the test closed it by hand


@pytest.mark.parametrize("kept", ["longer", "forever"])
async def test_renamed_while_not_loaded(hass: HomeAssistant, kept: str) -> None:
    """Disabled or failing to load: the next start finds the new id by its registry entry."""
    entry, reg, old = await _setup(hass)
    coordinator = entry.runtime_data
    if kept == "longer":
        await coordinator.retention.async_apply_recorder_changes(retention={old: "365"})
    else:
        coordinator.statistics_age.set_forever(old, True)
    await hass.config_entries.async_unload(entry.entry_id)
    new = "sensor.washing_machine_power"
    await _rename(hass, reg, old, new)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    data = entry.runtime_data.store.data
    if kept == "longer":
        assert data.retention == {old: "365", new: "365"}
    else:
        assert new in data.stats_forever
    assert set(data.entity_refs) == {new}


async def test_an_old_id_kept_forever_stays_while_it_has_rows(hass: HomeAssistant) -> None:
    """The new id had statistics of its own, so Home Assistant left the old rows where they were."""
    entry, reg, old = await _setup(hass)
    coordinator = entry.runtime_data
    coordinator.statistics_age.set_forever(old, True)
    new = "sensor.washing_machine_power"
    await _rename(hass, reg, old, new)
    data = coordinator.store.data
    data.analysis = {"statistics": {old: {}, new: {}}}
    coordinator.statistics_age.forget_gone()
    assert sorted(data.stats_forever) == sorted([old, new])


async def test_a_rename_that_cannot_be_followed_does_not_stop_the_start(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """The disk is full: the integration that frees it has to load."""
    entry, _reg, _old = await _setup(hass)
    await hass.config_entries.async_unload(entry.entry_id)
    with patch(
        "custom_components.storage_manager.renames.Renames.async_catch_up",
        side_effect=OSError("No space left on device"),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert "Renames made meanwhile were not followed" in caplog.text


async def test_the_list_knows_a_statistic_without_states(hass: HomeAssistant) -> None:
    """A broken device, its states long purged: the sheet can still offer "forever"."""
    entry, _reg, old = await _setup(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.analysis = {"entities": {}, "statistics": {old: {"rows": 9000}}}
    hass.states.async_set(old, "unavailable")
    listed = await coordinator.entity_list.async_entity_rows()
    assert next(r for r in listed["rows"] if r["entity_id"] == old)["stat_rows"] == 9000


async def test_forever_ends_with_the_last_trace(hass: HomeAssistant) -> None:
    """After an analysis: gone only without rows and without an entity; an import may return."""
    entry, _reg, old = await _setup(hass)
    coordinator = entry.runtime_data
    data = coordinator.store.data
    data.stats_forever = [old, "sensor.no_rows_yet", "sensor.long_gone", "energy:grid"]
    hass.states.async_set("sensor.no_rows_yet", "1")
    await coordinator.async_run_analysis()
    assert old in data.stats_forever
    assert data.stats_forever[-2:] == ["sensor.no_rows_yet", "energy:grid"]


async def test_one_rename_that_fails_does_not_stop_the_others(hass: HomeAssistant) -> None:
    """Each is followed on its own."""
    entry, reg, old = await _setup(hass)
    coordinator = entry.runtime_data
    other = reg.async_get_or_create("sensor", "test", "zz", suggested_object_id="zz").entity_id
    coordinator.store.data.stats_forever = [old, other]
    coordinator.entity_refs.remember()
    refs = dict(coordinator.store.data.entity_refs)
    reg.async_update_entity(old, new_entity_id="sensor.first_new")
    reg.async_update_entity(other, new_entity_id="sensor.second_new")
    await hass.async_block_till_done()
    coordinator.store.data.entity_refs = refs  # as if neither had been noticed
    follow = AsyncMock(side_effect=[OSError("No space left on device"), []])
    with patch.object(coordinator.renames, "async_follow", follow):
        await coordinator.renames.async_catch_up()
    assert {c.args[0] for c in follow.await_args_list} == {old, other}
    # the one that failed is tried again at the next start
    failed = follow.await_args_list[0].args[0]
    assert coordinator.store.data.entity_refs[failed] == refs[failed]
    coordinator.entity_refs.remember()  # as every day
    assert coordinator.store.data.entity_refs[failed] == refs[failed]


async def test_settings_an_undo_puts_back_are_followed_too(hass: HomeAssistant) -> None:
    """Shortened, and back to a year: the registry id is noted again, the number raised again."""
    entry, reg, old = await _setup(hass)
    coordinator = entry.runtime_data
    await coordinator.retention.async_apply_recorder_changes(retention={old: "365"})
    ref = reg.async_get(old).id
    await coordinator.retention.async_apply_recorder_changes(retention={old: "7"})
    assert coordinator.store.data.entity_refs == {}
    coordinator.undo._apply_settings({"retention": {old: ["365", "7"]}})  # noqa: SLF001
    assert coordinator.store.data.retention == {old: "365"}
    assert coordinator.store.data.entity_refs == {old: ref}


@pytest.mark.parametrize("own", [None, "3"])
async def test_a_leftover_rule_does_not_shorten_the_renamed_entity(
    hass: HomeAssistant, own: str | None
) -> None:
    """The new id still had "keep nothing" from an entity that is gone: the next run
    deleted the history of the one renamed to it."""
    entry, reg, old = await _setup(hass)
    coordinator = entry.runtime_data
    data = coordinator.store.data
    new = "sensor.power"
    data.retention = {new: "drop", **({old: own} if own else {})}
    data.auto_applied = [new]
    data.excluded = [new]
    for value in range(20):
        hass.states.async_set(old, str(value))
    await async_wait_recording_done(hass)
    await _rename(hass, reg, old, new)
    await async_wait_recording_done(hass)

    assert data.retention == ({new: own} if own else {})
    assert data.excluded == [new]
    logged = [h for h in data.history if h["action"] == "rename_leftover"]
    assert logged[-1]["details"] == {"to": new, "still": ["excluded"], "dropped": "drop"}
    before = len(await _query(hass, Q_STATES, new))
    assert before >= 20
    await coordinator.retention.async_run_retention(include_drop=True, include_daily=False)
    await database.async_wait_idle(hass)
    await async_wait_recording_done(hass)
    assert len(await _query(hass, Q_STATES, new)) == before


@pytest.mark.parametrize("gone_first", [True, False])
async def test_a_leftover_rule_and_a_rename_while_not_loaded(
    hass: HomeAssistant, gone_first: bool
) -> None:
    """The entity with the rule goes and another gets its id, all or partly meanwhile."""
    entry, reg, other = await _setup(hass)
    coordinator = entry.runtime_data
    taken = reg.async_get_or_create(
        "sensor", "demo", "old_1", suggested_object_id="power"
    ).entity_id
    if gone_first:
        reg.async_remove(taken)
    await coordinator.retention.async_apply_recorder_changes(retention={taken: "drop"})
    coordinator.store.data.auto_applied = [taken]
    coordinator.store.data.stats_off = [taken]
    for value in range(20):
        hass.states.async_set(other, str(value))
    await async_wait_recording_done(hass)
    await hass.config_entries.async_unload(entry.entry_id)
    if not gone_first:
        reg.async_remove(taken)
    await _rename(hass, reg, other, taken)
    await async_wait_recording_done(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    coordinator = entry.runtime_data
    data = coordinator.store.data
    assert data.retention == {}
    assert data.auto_applied == []
    logged = [h for h in data.history if h["action"] == "rename_leftover"]
    assert [h["details"] for h in logged] == [
        {"to": taken, "still": ["stats_off"], "dropped": "drop"}
    ]
    await coordinator.retention.async_run_retention(include_drop=True, include_daily=False)
    await async_wait_recording_done(hass)
    assert len(await _query(hass, Q_STATES, taken)) >= 20


async def test_a_short_rule_stays_with_a_swapped_device(hass: HomeAssistant) -> None:
    """Same entity, one that came back, or a new device under the same id: the rule holds."""
    entry, reg, same = await _setup(hass)
    back = reg.async_get_or_create("sensor", "demo", "back", suggested_object_id="back").entity_id
    swap = reg.async_get_or_create("sensor", "demo", "swap", suggested_object_id="swap").entity_id
    rules = {same: "3", back: "3", swap: "3"}
    coordinator = entry.runtime_data
    await coordinator.retention.async_apply_recorder_changes(retention=rules)
    reg.async_remove(back)
    coordinator.entity_refs.remember()
    await hass.config_entries.async_unload(entry.entry_id)
    reg.async_get_or_create("sensor", "demo", "back", suggested_object_id="back")
    reg.async_remove(swap)
    reg.async_get_or_create("sensor", "demo", "swap_new", suggested_object_id="swap")
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    data = entry.runtime_data.store.data
    assert data.retention == rules
    assert data.short_refs == {e: reg.async_get(e).id for e in rules}


async def test_a_leftover_rule_and_an_entity_created_while_not_loaded(
    hass: HomeAssistant,
) -> None:
    """Switched off for days: a new device came and was renamed to the old one's id."""
    entry, reg, taken = await _setup(hass)
    await entry.runtime_data.retention.async_apply_recorder_changes(retention={taken: "drop"})
    await hass.config_entries.async_unload(entry.entry_id)
    reg.async_remove(taken)
    created = reg.async_get_or_create("sensor", "demo", "later", suggested_object_id="later")
    await asyncio.sleep(0.1)
    await _rename(hass, reg, created.entity_id, taken)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.runtime_data.store.data.retention == {}


async def test_a_rename_is_found_after_an_undo_that_was_cut_off(hass: HomeAssistant) -> None:
    """The start puts the settings of the Undo back first; the ids noted before still count."""
    entry, reg, taken = await _setup(hass)
    coordinator = entry.runtime_data
    long, other = (
        reg.async_get_or_create("sensor", "demo", x, suggested_object_id=x).entity_id
        for x in ("long", "other")
    )
    await coordinator.retention.async_apply_recorder_changes(retention={taken: "drop", long: "365"})
    coordinator.store.data.running = {
        "action": "undo",
        "started": "2026-12-26T00:00:00+00:00",
        "details": {REVERTS_KEY: {"statistics_on": ["sensor.any"]}},
    }
    await hass.config_entries.async_unload(entry.entry_id)
    reg.async_remove(taken)
    await _rename(hass, reg, other, taken)
    await _rename(hass, reg, long, "sensor.long_new")
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    data = entry.runtime_data.store.data
    assert data.retention == {long: "365", "sensor.long_new": "365"}


async def test_a_shorter_influxdb_time_goes_after_a_rename_unnoticed(hass: HomeAssistant) -> None:
    """Another entity took the id while this was not loaded: its values stay in InfluxDB."""
    entry, reg, taken = await _setup(hass)
    coordinator = entry.runtime_data
    new = reg.async_get_or_create("sensor", "test", "yy", suggested_object_id="yy").entity_id
    data = coordinator.store.data
    data.influx.update(keep=365, keep_own={taken: 7, new: 7})
    coordinator.entity_refs.remember()
    data.entity_refs[taken] = "the entity before"
    data.entity_refs[new] = "the device before it was swapped"
    entity = reg.async_get(taken)
    reg.entities[taken] = attr.evolve(entity, modified_at=entity.created_at + timedelta(days=1))
    await coordinator.renames.async_catch_up()
    assert data.influx["keep_own"] == {new: 7}
    assert data.history[-1]["action"] == "rename_leftover"
    assert data.history[-1]["details"] == {"to": taken, "still": [], "influx": 7}


@pytest.mark.parametrize("tier", ["7", "8", "20"])
async def test_a_leftover_time_below_the_standard(hass: HomeAssistant, tier: str) -> None:
    """Any time shorter than the standard would shorten the entity renamed to that id."""
    entry, _reg, old = await _setup(hass)
    coordinator = entry.runtime_data
    with patch.object(get_instance(hass), "keep_days", 30):
        coordinator.store.data.retention["sensor.gone"] = tier
        await coordinator.renames.async_follow(old, "sensor.gone")
        assert coordinator.store.data.retention == {}


async def test_what_waits_goes_along_while_not_loaded(hass: HomeAssistant) -> None:
    """A notice of a rule and the time of the archive follow a rename nobody saw."""
    entry, reg, old = await _setup(hass)
    data = entry.runtime_data.store.data
    data.keep_watch["seen"][old] = [400, "area:x"]
    since = data.keep_watch["pending"][old] = time.time() - 60
    data.influx["archive"]["held"] = [old]
    entry.runtime_data.entity_refs.remember()
    entry.runtime_data.store.schedule_save()
    await hass.config_entries.async_unload(entry.entry_id)
    await _rename(hass, reg, old, "sensor.moved")
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    data = entry.runtime_data.store.data
    # moved on by the moment it was not loaded
    assert data.keep_watch["pending"] == {"sensor.moved": pytest.approx(since, abs=30)}
    assert data.influx["archive"]["held"] == ["sensor.moved", old]
