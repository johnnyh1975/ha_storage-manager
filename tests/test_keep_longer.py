"""Entities kept longer than the standard."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path
import time
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.recorder import get_instance, session_scope
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from sqlalchemy import text

from custom_components.storage_manager import database, recorder_config, safety
from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.store import ManagerData

from .conftest import setup_entry
from .helpers import _query, _ws

pytestmark = pytest.mark.usefixtures("prepared_hass")

PACKAGES_YAML = "homeassistant:\n  packages: !include_dir_named packages\n"
DAY = 86400
STATES = (
    "SELECT m.entity_id, COUNT(*) FROM states s JOIN states_meta m "
    "ON m.metadata_id = s.metadata_id GROUP BY m.entity_id"
)


def _write_config(hass: HomeAssistant, content: str) -> None:
    config = Path(hass.config.config_dir)
    (config / "packages").mkdir(exist_ok=True)
    (config / "configuration.yaml").write_text(content)


def _block(hass: HomeAssistant) -> dict:
    return recorder_config.read_package(recorder_config.detect_packages(hass.config.config_dir))


def _restarted(coordinator, days: int):
    """The recorder after the restart that took the package file in."""
    coordinator.package_at_start = _block(coordinator.hass)
    return patch.object(get_instance(coordinator.hass), "keep_days", days)


async def _coordinator(hass: HomeAssistant, yaml: str = PACKAGES_YAML):
    _write_config(hass, yaml)
    coordinator = (await setup_entry(hass)).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    get_instance(hass).auto_purge = True
    return coordinator


async def _old_rows(hass: HomeAssistant, days: int) -> None:
    """Two entities, an event and a 5-minute statistic; everything recorded is ``days`` old."""
    for n in range(3):
        hass.states.async_set("sensor.keep", str(n))
        hass.states.async_set("sensor.other", str(n))
    hass.bus.async_fire("noisy_event", {"n": 1})
    await async_wait_recording_done(hass)
    hass.bus.async_fire("noisy_event", {"n": 2})  # this one stays young
    await async_wait_recording_done(hass)
    young = await database.async_max_event_id(hass)
    then = time.time() - days * DAY

    def job() -> None:
        with session_scope(hass=hass) as session:
            session.execute(text("UPDATE states SET last_updated_ts = :t"), {"t": then})
            session.execute(
                text("UPDATE events SET time_fired_ts = :t WHERE event_id != :young"),
                {"t": then, "young": young},
            )
            session.execute(
                text(
                    "INSERT INTO statistics_meta (statistic_id, source, has_sum, mean_type) "
                    "VALUES ('sensor.keep', 'recorder', :no, 1)"
                ),
                {"no": False},
            )
            meta = session.execute(text("SELECT MAX(id) FROM statistics_meta")).scalar()
            for start in (then, time.time() - 600):
                session.execute(
                    text(
                        "INSERT INTO statistics_short_term (created_ts, metadata_id, start_ts, mean) "
                        "VALUES (:t, :m, :t, 1.0)"
                    ),
                    {"t": start, "m": meta},
                )

    await get_instance(hass).async_add_executor_job(job)


async def _counts(hass: HomeAssistant) -> dict[str, int]:
    return {str(e): int(n) for e, n in await _query(hass, STATES, "all")}


async def test_raises_the_recorder_and_deletes_nothing(hass: HomeAssistant, hass_ws_client) -> None:
    """A longer tier raises purge_keep_days in the package; the standard stays 10 days."""
    coordinator = await _coordinator(hass)
    client = await hass_ws_client(hass)
    preview = await _ws(
        client, {"type": f"{DOMAIN}/apply_preview", "retention": {"sensor.keep": "365"}}
    )
    assert preview["result"]["entities"] == 0
    res = await _ws(client, {"type": f"{DOMAIN}/apply", "retention": {"sensor.keep": "365"}})
    assert res["result"]["blocked"] is None
    assert res["result"]["restart_required"] is True
    assert _block(hass)["purge_keep_days"] == 365
    # the user's own settings stay as they were
    assert coordinator.store.data.settings == {}
    assert coordinator.store.data.standard_days == 10
    # until the restart Home Assistant keeps 10 days, and nothing is trimmed here
    assert coordinator.keep_longer.status() == {"unavailable": None, "raised": False}
    assert await coordinator.async_keep_standard() == 0
    with _restarted(coordinator, 365):
        assert coordinator.standard_days() == 10
        status = coordinator.recorder_status()
        assert status["keep_days"] == 10
        assert status["effective_settings"]["purge_keep_days"] == 10
        listed = (await _ws(client, {"type": f"{DOMAIN}/entities"}))["result"]
        assert listed["keep_days"] == 10
        assert listed["keep_longer"]["raised"] is True


async def test_daily_run_keeps_the_standard_for_the_rest(hass: HomeAssistant) -> None:
    """States, events and 5-minute statistics past the standard go; the longer entity stays."""
    coordinator = await _coordinator(hass)
    await coordinator.async_apply_recorder_changes(retention={"sensor.keep": "90"})
    await _old_rows(hass, 20)
    before = await _counts(hass)
    assert before["sensor.keep"] == 3
    # before the restart: the number is not ours to enforce
    await coordinator.async_keep_standard()
    assert await _counts(hass) == before
    with _restarted(coordinator, 90):
        assert await coordinator.async_keep_standard() > 0
        await coordinator.async_run_retention(include_drop=True, include_daily=True)
    await async_wait_recording_done(hass)
    after = await _counts(hass)
    assert after["sensor.keep"] == 3
    assert after.get("sensor.other", 0) == 0
    events = await _query(
        hass,
        "SELECT t.event_type, COUNT(*) FROM events e JOIN event_types t "
        "ON t.event_type_id = e.event_type_id WHERE t.event_type = 'noisy_event' "
        "GROUP BY t.event_type",
        "all",
    )
    assert events == [("noisy_event", 1)], "the young event stays"
    short = await _query(hass, "SELECT COUNT(*) FROM statistics_short_term", "all")
    assert short[0][0] == 1


async def test_each_longer_tier_is_enforced(hass: HomeAssistant) -> None:
    """With one entity at a year, the one at 30 days still loses what is older."""
    coordinator = await _coordinator(hass)
    await coordinator.async_apply_recorder_changes(
        retention={"sensor.keep": "365", "sensor.other": "30"}
    )
    await _old_rows(hass, 60)
    with _restarted(coordinator, 365):
        await coordinator.async_keep_standard()
        assert (await _counts(hass))["sensor.other"] == 3
        await coordinator.async_run_retention(include_drop=True, include_daily=True)
    await async_wait_recording_done(hass)
    after = await _counts(hass)
    assert after["sensor.keep"] == 3
    assert after.get("sensor.other", 0) == 0


async def test_back_to_the_standard_is_previewed_and_cut(hass: HomeAssistant) -> None:
    """Back from a longer tier: the older history is named in the preview and goes at once."""
    coordinator = await _coordinator(hass)
    await coordinator.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    await _old_rows(hass, 20)
    with _restarted(coordinator, 365):
        for tier, days in (("default", 10), ("30", 30), ("7", 7)):
            by_tier = await coordinator.retention._shortened({"sensor.keep": tier}, {})
            assert by_tier == {days: ["sensor.keep"]}
        assert await coordinator.retention._shortened({"sensor.keep": "730"}, {}) == {}
        res = await coordinator.async_apply_recorder_changes(retention={"sensor.keep": "default"})
        assert res["blocked"] is None
        await async_wait_recording_done(hass)
        assert (await _counts(hass)).get("sensor.keep", 0) == 0
        # the package goes back, the standard is remembered until the restart
        assert "purge_keep_days" not in _block(hass)
        assert coordinator.standard_days() == 10
        coordinator.keep_longer.forget_if_unused()
        assert coordinator.store.data.standard_days == 10
    coordinator.package_at_start = _block(hass)
    coordinator.keep_longer.forget_if_unused()
    assert coordinator.store.data.standard_days is None


async def test_number_from_yaml_is_the_standard(hass: HomeAssistant) -> None:
    """Never trims to a remembered standard when the user's own YAML sets the number."""
    coordinator = await _coordinator(hass)
    await coordinator.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    await _old_rows(hass, 20)
    coordinator.locked_settings = {"purge_keep_days": 365}
    with _restarted(coordinator, 365):
        assert coordinator.standard_days() == 365
        assert await coordinator.async_keep_standard() == 0
    coordinator.locked_settings = {}
    # raised by something else than our package file
    coordinator.package_at_start = {}
    with patch.object(get_instance(hass), "keep_days", 365):
        assert coordinator.standard_days() == 365
        assert await coordinator.async_keep_standard() == 0
    assert (await _counts(hass))["sensor.other"] == 3


@pytest.mark.parametrize("reason", ["yaml", "packages", "purge_off"])
async def test_refused_when_it_cannot_work(hass: HomeAssistant, reason: str) -> None:
    """A longer tier is refused with its reason; a tier within the standard is not."""
    yaml = {
        "yaml": PACKAGES_YAML + "recorder:\n  purge_keep_days: 40\n",
        "packages": "",
        "purge_off": PACKAGES_YAML,
    }[reason]
    coordinator = await _coordinator(hass, yaml)
    if reason == "purge_off":
        get_instance(hass).auto_purge = False
    for call in (
        coordinator.async_apply_recorder_changes(retention={"sensor.keep": "365"}),
        coordinator.async_apply_preview(retention={"sensor.keep": "365"}, excluded={}),
    ):
        with pytest.raises(HomeAssistantError, match=f"keep_longer_{reason}"):
            await call
    assert coordinator.store.data.retention == {}
    with patch.object(get_instance(hass), "keep_days", 40):
        await coordinator.async_apply_recorder_changes(retention={"sensor.keep": "30"})
    assert coordinator.store.data.retention == {"sensor.keep": "30"}


async def test_waits_for_a_damaged_or_unknown_database(hass: HomeAssistant) -> None:
    """No trimming while the database is damaged or its schema is not the expected one."""
    coordinator = await _coordinator(hass)
    await coordinator.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    await _old_rows(hass, 20)
    with _restarted(coordinator, 365):
        coordinator.store.data.integrity = {"result": safety.RESULT_CORRUPT}
        assert await coordinator.async_keep_standard() == 0
        coordinator.store.data.integrity = None
        with patch.object(coordinator, "async_schema", return_value={"ok": False}):
            assert await coordinator.async_keep_standard() == 0
        assert (await _counts(hass))["sensor.other"] == 3


async def test_changing_the_standard_meanwhile(hass: HomeAssistant) -> None:
    """The setting in the panel stays the standard; the raised number follows the longest tier."""
    coordinator = await _coordinator(hass)
    await coordinator.async_apply_recorder_changes(retention={"sensor.keep": "90"})
    with _restarted(coordinator, 90):
        await coordinator.async_apply_settings(settings={"purge_keep_days": 5})
        assert coordinator.standard_days() == 5
        assert _block(hass)["purge_keep_days"] == 90
        await coordinator.async_apply_settings(settings={"purge_keep_days": 200})
        assert _block(hass)["purge_keep_days"] == 200
        await coordinator.async_apply_settings(settings={"purge_keep_days": None})
        assert coordinator.standard_days() == 10


async def test_standard_survives_a_restart_and_odd_data(hass: HomeAssistant) -> None:
    """Stored with the settings; anything but a number of days is left out."""
    data = ManagerData.from_dict({"standard_days": 10, "retention": {"sensor.a": "365"}})
    assert ManagerData.from_dict(data.as_dict()).standard_days == 10
    assert data.retention == {"sensor.a": "365"}
    assert ManagerData.from_dict({"standard_days": "x", "excluded": []}).standard_days is None


async def test_nothing_goes_while_the_nightly_purge_is_off(hass: HomeAssistant) -> None:
    """Switched off later to keep everything: the daily run keeps everything too."""
    coordinator = await _coordinator(hass)
    await coordinator.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    await _old_rows(hass, 20)
    before = await _counts(hass)
    with _restarted(coordinator, 365):
        get_instance(hass).auto_purge = False
        assert await coordinator.async_keep_standard() == 0
        assert await coordinator.retention._shortened({"sensor.keep": "default"}, {}) == {}
        assert await _counts(hass) == before
        # switched off while the run waits for its turn
        get_instance(hass).auto_purge = True
        async with coordinator.lock:
            run = hass.async_create_task(coordinator.async_keep_standard())
            while not coordinator.lock._waiters:
                await asyncio.sleep(0)
            get_instance(hass).auto_purge = False
        assert await run == 0
        assert await _counts(hass) == before


async def test_a_tier_set_while_the_run_waits_counts(hass: HomeAssistant) -> None:
    """The entities to spare are read once it is the run's turn."""
    coordinator = await _coordinator(hass)
    await coordinator.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    await _old_rows(hass, 20)
    with _restarted(coordinator, 365):
        async with coordinator.lock:
            run = hass.async_create_task(coordinator.async_keep_standard())
            while not coordinator.lock._waiters:
                await asyncio.sleep(0)
            coordinator.store.data.retention["sensor.other"] = "365"
        await run
    await async_wait_recording_done(hass)
    assert (await _counts(hass))["sensor.other"] == 3


async def test_the_daily_step_runs_it(hass: HomeAssistant) -> None:
    """At 04:37, also with the nightly maintenance switched off."""
    coordinator = await _coordinator(hass)
    coordinator.options = {**coordinator.options, "nightly_run": False}
    at = dt_util.now().replace(hour=4, minute=37, second=0) + timedelta(days=1)
    with (
        patch.object(coordinator.keep_longer, "async_run", AsyncMock(return_value=0)) as run,
        patch.object(coordinator, "async_nightly", AsyncMock()) as nightly,
    ):
        async_fire_time_changed(hass, at)
        await hass.async_block_till_done(wait_background_tasks=True)
    run.assert_awaited_once()
    nightly.assert_not_called()


async def test_takes_over_the_number_of_a_removed_line(hass: HomeAssistant) -> None:
    """The line leaves configuration.yaml, a longer tier is chosen, then one restart: 60 days stay."""
    coordinator = await _coordinator(hass, PACKAGES_YAML + "recorder:\n  purge_keep_days: 60\n")
    with patch.object(get_instance(hass), "keep_days", 60):
        assert (await coordinator.async_entity_rows())["keep_longer"]["unavailable"] == "yaml"
        # half edited: what was read before holds
        _write_config(hass, PACKAGES_YAML + "recorder:\n  purge_keep_days: [\n")
        assert (await coordinator.async_entity_rows())["keep_longer"]["unavailable"] == "yaml"
        _write_config(hass, PACKAGES_YAML)
        assert (await coordinator.async_entity_rows())["keep_longer"]["unavailable"] is None
        await coordinator.async_apply_recorder_changes(retention={"sensor.keep": "365"})
        assert coordinator.store.data.standard_days == 60
        assert _block(hass)["purge_keep_days"] == 365
    await _old_rows(hass, 20)
    with _restarted(coordinator, 365):
        assert coordinator.standard_days() == 60
        # another setting saved: the standard is not touched
        await coordinator.async_apply_settings(
            settings={**coordinator.store.data.settings, "commit_interval": 10}
        )
        assert coordinator.standard_days() == 60
        # also when only the standard itself was remembered
        coordinator.store.data.settings = {}
        await coordinator.async_apply_settings(settings={"commit_interval": 5})
        assert coordinator.standard_days() == 60
        coordinator.store.data.settings = {"purge_keep_days": 60}
        await coordinator.async_keep_standard()
        assert (await _counts(hass))["sensor.other"] == 3
        # back to the standard: the number stays, not the recorder's default
        await coordinator.async_apply_recorder_changes(retention={"sensor.keep": "default"})
        assert _block(hass)["purge_keep_days"] == 60


async def test_a_line_added_again_is_seen_before_a_choice(hass: HomeAssistant) -> None:
    """The user's YAML is read again when a longer tier is chosen: no duplicate key is written."""
    coordinator = await _coordinator(hass)
    _write_config(hass, PACKAGES_YAML + "recorder:\n  purge_keep_days: 40\n")
    with pytest.raises(HomeAssistantError, match="keep_longer_yaml"):
        await coordinator.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    assert "purge_keep_days" not in _block(hass)


async def test_a_retention_that_waits_for_its_restart_is_the_standard(hass: HomeAssistant) -> None:
    """30 days set in the panel, not restarted yet: the rest keeps 30, not 10."""
    coordinator = await _coordinator(hass)
    await coordinator.async_apply_settings(settings={"purge_keep_days": 30})
    await coordinator.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    with _restarted(coordinator, 365):
        assert coordinator.standard_days() == 30


@pytest.mark.parametrize("left_over", [None, "7", "90"])
async def test_a_rename_keeps_the_longer_history(
    hass: HomeAssistant, left_over: str | None
) -> None:
    """The new id has rows or a tier of its own: the old rows stay under the old id."""
    coordinator = await _coordinator(hass)
    registry = er.async_get(hass)
    registry.async_get_or_create("sensor", "demo", "keep", suggested_object_id="keep")
    await coordinator.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    await _old_rows(hass, 20)
    if left_over:
        coordinator.store.data.retention["sensor.other"] = left_over
    hass.states.async_remove("sensor.other")
    await async_wait_recording_done(hass)
    registry.async_update_entity("sensor.keep", new_entity_id="sensor.other")
    await hass.async_block_till_done(wait_background_tasks=True)
    await async_wait_recording_done(hass)
    data = coordinator.store.data
    assert data.retention == {"sensor.keep": "365", "sensor.other": "365"}
    names = ("sensor.keep", "sensor.other")
    counts = await _counts(hass)
    total = sum(counts.get(e, 0) for e in names)
    with _restarted(coordinator, 365):
        await coordinator.async_keep_standard()
        await coordinator.async_run_retention(include_drop=True, include_daily=True)
    await async_wait_recording_done(hass)
    counts = await _counts(hass)
    assert sum(counts.get(e, 0) for e in names) == total


async def test_an_old_id_is_forgotten_once_nothing_is_left(hass: HomeAssistant) -> None:
    """After a rename the old id keeps its tier only while it has rows."""
    coordinator = await _coordinator(hass)
    await coordinator.async_apply_recorder_changes(
        retention={"sensor.keep": "365", "sensor.gone": "365", "sensor.short": "7"}
    )
    await _old_rows(hass, 20)
    with _restarted(coordinator, 365):
        await coordinator.async_keep_standard()
    assert coordinator.store.data.retention == {"sensor.keep": "365", "sensor.short": "7"}


@pytest.mark.parametrize("retention", ["x", {"sensor.keep": "9999"}])
def test_damaged_tiers_stop_the_run(retention: object) -> None:
    """Which entities are kept longer is not known any more: nothing is cut to the standard."""
    data = ManagerData.from_dict({"standard_days": 10, "retention": retention})
    assert data.standard_days is None
    fine = ManagerData.from_dict({"standard_days": 10, "retention": {"sensor.keep": "365"}})
    assert fine.standard_days == 10


async def test_cleanup_leaves_what_is_kept_on_purpose(hass: HomeAssistant) -> None:
    """A gone entity kept longer and a statistic kept forever are no orphans to clean."""
    coordinator = await _coordinator(hass)
    old = time.time() - 40 * DAY
    entity = {"rows": 1, "newest": old, "est_state_bytes": 1, "est_bytes": 1}
    statistic = {"source": "recorder", "last": old, "est_bytes": 1, "rows": 1}
    coordinator.store.data.analysis = {
        "generated_at": time.time(),
        "entities": {"sensor.kept": entity, "sensor.gone": entity},
        "statistics": {"sensor.meter": statistic, "sensor.gone": statistic},
    }
    coordinator.store.data.retention = {"sensor.kept": "365"}
    coordinator.store.data.stats_forever = ["sensor.meter"]
    found = coordinator.orphans()
    assert found["entities"] == ["sensor.gone"]
    assert found["statistics"] == ["sensor.gone"]
