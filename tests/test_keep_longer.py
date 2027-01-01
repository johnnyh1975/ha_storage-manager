"""Entities kept longer than the standard."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import itertools
from pathlib import Path
import time
from types import SimpleNamespace
from typing import Any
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

from custom_components.storage_manager import (
    database,
    keep_longer,
    recorder_config,
    retention_rules,
    safety,
    standard_run,
)
from custom_components.storage_manager.const import (
    DOMAIN,
    PACKAGE_AT_START,
    PACKAGE_DAYS_OURS,
    PACKAGE_EXPECTED,
    STORAGE_KEY,
    STORAGE_VERSION,
)
from custom_components.storage_manager.coordinator import StorageCoordinator
from custom_components.storage_manager.keep_longer import KeepLonger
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
    """Rows per entity, without the integration's own entities (a reload writes theirs)."""
    rows = await _query(hass, STATES, "all")
    return {str(e): int(n) for e, n in rows if "storage_manager" not in str(e)}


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
    assert coordinator.keep_longer.status() == {
        "unavailable": None,
        "raised": False,
        "recorder": 10,
        "by_hand": False,
        "line": None,
        "longest": 365,
        "asked": [],
        "step": None,
        "lapsed": [],
    }
    assert await coordinator.standard_run.async_run() == 0
    with _restarted(coordinator, 365):
        assert coordinator.rules.standard() == 10
        status = coordinator.recorder_settings.status()
        assert status["keep_days"] == 10
        assert status["effective_settings"]["purge_keep_days"] == 10
        listed = (await _ws(client, {"type": f"{DOMAIN}/entities"}))["result"]
        assert listed["keep_days"] == 10
        assert listed["keep_longer"]["raised"] is True


async def test_daily_run_keeps_the_standard_for_the_rest(hass: HomeAssistant) -> None:
    """States, events and 5-minute statistics past the standard go; the longer entity stays."""
    coordinator = await _coordinator(hass)
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "90"})
    await _old_rows(hass, 20)
    before = await _counts(hass)
    assert before["sensor.keep"] == 3
    # before the restart: the number is not ours to enforce
    await coordinator.standard_run.async_run()
    assert await _counts(hass) == before
    with _restarted(coordinator, 90):
        assert await coordinator.standard_run.async_run() > 0
        await coordinator.retention.async_run_retention(include_drop=True, include_daily=True)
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


async def test_the_standard_reaches_every_entity(hass: HomeAssistant) -> None:
    """More than one step's worth: the ones after the first step lose what is old as well."""
    coordinator = await _coordinator(hass)
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "90"})
    await _old_rows(hass, 20)
    asked: list[str] = []
    steps: list[int] = []
    real = database.async_purge_entities

    async def purge(h: HomeAssistant, ids: list[str], days: int) -> Any:
        asked.extend(ids)
        steps.append(len(ids))
        return await real(h, ids, days)

    with (
        _restarted(coordinator, 90),
        patch.object(standard_run, "PURGE_CHUNK", 10),
        patch.object(database, "async_purge_entities", purge),
    ):
        count = await coordinator.standard_run.async_run()
    assert steps[0] == 10
    assert len(steps) > 1
    assert len(set(asked)) == count
    assert "sensor.keep" not in asked
    logged = coordinator.store.data.history[-1]
    assert logged["action"] == "standard_run"
    assert logged["details"] == {"entities": count, "days": coordinator.rules.standard()}


async def test_what_the_recorder_still_deletes_is_in_the_activity(hass: HomeAssistant) -> None:
    """A purge that takes longer than the wait is noted, not shown as done."""
    coordinator = await _coordinator(hass)
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "90"})
    await _old_rows(hass, 20)
    with (
        _restarted(coordinator, 90),
        patch.object(database, "async_purge_entities", AsyncMock(return_value=7)),
    ):
        await coordinator.standard_run.async_run()
    assert coordinator.store.data.history[-1]["details"]["rows_left"] == 7


async def test_a_standard_run_cut_short_is_in_the_activity(hass: HomeAssistant) -> None:
    """The first step's rows are gone when the second fails: the activity says so."""
    coordinator = await _coordinator(hass)
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "90"})
    await _old_rows(hass, 20)
    with (
        _restarted(coordinator, 90),
        patch.object(standard_run, "PURGE_CHUNK", 10),
        patch.object(
            database, "async_purge_entities", AsyncMock(side_effect=[0, OSError("disk full")])
        ),
        pytest.raises(OSError),
    ):
        await coordinator.standard_run.async_run()
    logged = coordinator.store.data.history[-1]
    assert logged["action"] == "standard_run"
    assert logged["details"]["failed"] == "disk full"
    assert coordinator.store.data.running is None


async def test_each_longer_tier_is_enforced(hass: HomeAssistant) -> None:
    """With one entity at a year, the one at 30 days still loses what is older."""
    coordinator = await _coordinator(hass)
    await coordinator.retention.async_apply_recorder_changes(
        retention={"sensor.keep": "365", "sensor.other": "30"}
    )
    await _old_rows(hass, 60)
    with _restarted(coordinator, 365):
        await coordinator.standard_run.async_run()
        assert (await _counts(hass))["sensor.other"] == 3
        await coordinator.retention.async_run_retention(include_drop=True, include_daily=True)
    await async_wait_recording_done(hass)
    after = await _counts(hass)
    assert after["sensor.keep"] == 3
    assert after.get("sensor.other", 0) == 0


async def test_back_to_the_standard_is_previewed_and_cut(hass: HomeAssistant) -> None:
    """Back from a longer tier: the older history is named in the preview and goes at once."""
    coordinator = await _coordinator(hass)
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    await _old_rows(hass, 20)
    with _restarted(coordinator, 365):
        for tier, days in (("default", 10), ("30", 30), ("7", 7)):
            by_tier = await coordinator.retention._shortened({"sensor.keep": tier}, {})
            assert by_tier == {days: ["sensor.keep"]}
        assert await coordinator.retention._shortened({"sensor.keep": "730"}, {}) == {}
        res = await coordinator.retention.async_apply_recorder_changes(
            retention={"sensor.keep": "default"}
        )
        assert res["blocked"] is None
        await async_wait_recording_done(hass)
        assert (await _counts(hass)).get("sensor.keep", 0) == 0
        # the package goes back, the standard is remembered until the restart
        assert "purge_keep_days" not in _block(hass)
        assert coordinator.rules.standard() == 10
        coordinator.keep_longer.settle()
        assert coordinator.store.data.standard_days == 10
    coordinator.package_at_start = _block(hass)
    coordinator.keep_longer.settle()
    assert coordinator.store.data.standard_days is None


async def test_number_from_yaml_is_the_standard(hass: HomeAssistant) -> None:
    """Never trims to a remembered standard when the user's own YAML sets the number."""
    coordinator = await _coordinator(hass)
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    await _old_rows(hass, 20)
    coordinator.locked_settings = {"purge_keep_days": 365}
    with _restarted(coordinator, 365):
        assert coordinator.rules.standard() == 365
        assert await coordinator.standard_run.async_run() == 0
    coordinator.locked_settings = {}
    # raised by something else than our package file
    coordinator.package_at_start = {}
    with patch.object(get_instance(hass), "keep_days", 365):
        assert coordinator.rules.standard() == 365
        assert await coordinator.standard_run.async_run() == 0
    assert (await _counts(hass))["sensor.other"] == 3


async def test_refused_while_everything_stays(hass: HomeAssistant) -> None:
    """Home Assistant's purge is off: a longer tier is refused with its reason, a shorter is not."""
    coordinator = await _coordinator(hass, PACKAGES_YAML)
    get_instance(hass).auto_purge = False
    for call in (
        coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"}),
        coordinator.retention.async_apply_preview(retention={"sensor.keep": "365"}, excluded={}),
    ):
        with pytest.raises(HomeAssistantError, match="keep_longer_purge_off"):
            await call
    assert coordinator.store.data.retention == {}
    with patch.object(get_instance(hass), "keep_days", 40):
        await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "30"})
    assert coordinator.store.data.retention == {"sensor.keep": "30"}


async def test_waits_for_a_damaged_or_unknown_database(hass: HomeAssistant) -> None:
    """No trimming while the database is damaged or its schema is not the expected one."""
    coordinator = await _coordinator(hass)
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    await _old_rows(hass, 20)
    with _restarted(coordinator, 365):
        coordinator.store.data.integrity = {"result": safety.RESULT_CORRUPT}
        assert await coordinator.standard_run.async_run() == 0
        coordinator.store.data.integrity = None
        with patch.object(coordinator, "async_schema", return_value={"ok": False}):
            assert await coordinator.standard_run.async_run() == 0
        assert (await _counts(hass))["sensor.other"] == 3


async def test_changing_the_standard_meanwhile(hass: HomeAssistant) -> None:
    """The setting in the panel stays the standard; the raised number follows the longest tier."""
    coordinator = await _coordinator(hass)
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "90"})
    with _restarted(coordinator, 90):
        await coordinator.recorder_settings.async_apply(settings={"purge_keep_days": 5})
        assert coordinator.rules.standard() == 5
        assert _block(hass)["purge_keep_days"] == 90
        await coordinator.recorder_settings.async_apply(settings={"purge_keep_days": 200})
        assert _block(hass)["purge_keep_days"] == 200
        await coordinator.recorder_settings.async_apply(settings={"purge_keep_days": None})
        assert coordinator.rules.standard() == 10


async def test_standard_survives_a_restart_and_odd_data(hass: HomeAssistant) -> None:
    """Stored with the settings; anything but a number of days is left out."""
    data = ManagerData.from_dict({"standard_days": 10, "retention": {"sensor.a": "365"}})
    assert ManagerData.from_dict(data.as_dict()).standard_days == 10
    assert data.retention == {"sensor.a": "365"}
    assert ManagerData.from_dict({"standard_days": "x", "excluded": []}).standard_days is None


async def test_nothing_goes_while_the_nightly_purge_is_off(hass: HomeAssistant) -> None:
    """Switched off later to keep everything: the daily run keeps everything too."""
    coordinator = await _coordinator(hass)
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    await _old_rows(hass, 20)
    before = await _counts(hass)
    with _restarted(coordinator, 365):
        get_instance(hass).auto_purge = False
        assert await coordinator.standard_run.async_run() == 0
        assert await coordinator.retention._shortened({"sensor.keep": "default"}, {}) == {}
        assert await _counts(hass) == before
        # switched off while the run waits for its turn
        get_instance(hass).auto_purge = True
        async with coordinator.lock:
            run = hass.async_create_task(coordinator.standard_run.async_run())
            while not coordinator.lock._waiters:
                await asyncio.sleep(0)
            get_instance(hass).auto_purge = False
        assert await run == 0
        assert await _counts(hass) == before


async def test_a_tier_set_while_the_run_waits_counts(hass: HomeAssistant) -> None:
    """The entities to spare are read once it is the run's turn."""
    coordinator = await _coordinator(hass)
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    await _old_rows(hass, 20)
    with _restarted(coordinator, 365):
        async with coordinator.lock:
            run = hass.async_create_task(coordinator.standard_run.async_run())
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
        patch.object(coordinator.standard_run, "async_run", AsyncMock(return_value=0)) as run,
        patch.object(coordinator, "async_nightly", AsyncMock()) as nightly,
    ):
        async_fire_time_changed(hass, at)
        await hass.async_block_till_done(wait_background_tasks=True)
    run.assert_awaited_once()
    nightly.assert_not_called()


def _yaml(days: int) -> str:
    return f"{PACKAGES_YAML}recorder:\n  purge_keep_days: {days}\n"


async def _start(
    hass: HomeAssistant, coordinator: StorageCoordinator, days: int
) -> StorageCoordinator:
    """A restart as far as this integration sees it: the recorder's number, the package as found."""
    get_instance(hass).keep_days = days
    hass.data[PACKAGE_AT_START] = _block(hass)
    hass.data.pop(PACKAGE_EXPECTED, None)
    hass.data.pop(PACKAGE_DAYS_OURS, None)
    hass.data.pop(keep_longer.RAN_WITH, None)
    entry = coordinator.config_entry
    assert entry is not None
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry.runtime_data


def _step(coordinator: StorageCoordinator) -> dict[str, Any] | None:
    return coordinator.keep_longer.status()["step"]


async def test_the_number_in_yaml_is_only_made_larger(hass: HomeAssistant) -> None:
    """60 days of the user's own: the line is changed to 365, everything else stays at 60."""
    get_instance(hass).keep_days = 60
    coordinator = await _coordinator(hass, _yaml(60))
    assert _step(coordinator) is None
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    assert "purge_keep_days" not in _block(hass), "the same key twice breaks the configuration"
    assert coordinator.store.data.settings == {}
    change = {"do": "change", "set": 365, "now": 60, "standard": 60}
    assert _step(coordinator) == change
    await _old_rows(hass, 70)
    before = await _counts(hass)

    # a restart without the change: nothing is different, the step stays
    coordinator = await _start(hass, coordinator, 60)
    assert coordinator.rules.standard() == 60
    assert await coordinator.standard_run.async_run() == 0
    assert _step(coordinator) == change

    # changed, not restarted yet: seen when the page is opened again
    _write_config(hass, _yaml(365))
    listed = await coordinator.entity_list.async_entity_rows()
    assert listed["keep_longer"]["step"] == {**change, "do": "restart", "now": 365}
    assert await _counts(hass) == before
    # a shorter choice meanwhile does not make 365 the user's own number
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "90"})
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    assert _step(coordinator) == {**change, "do": "restart", "now": 365}

    coordinator = await _start(hass, coordinator, 365)
    assert coordinator.rules.standard() == 60
    assert _step(coordinator) is None
    await coordinator.standard_run.async_run()
    await async_wait_recording_done(hass)
    after = await _counts(hass)
    assert after["sensor.keep"] == 3
    assert after.get("sensor.other", 0) == 0

    # nobody is kept longer any more: the number may go back, trimmed here until then
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "default"})
    assert _step(coordinator) == {"do": "lower", "set": 60, "now": 365, "standard": 60}
    assert coordinator.rules.standard() == 60
    _write_config(hass, _yaml(60))
    coordinator = await _start(hass, coordinator, 60)
    assert _step(coordinator) is None
    assert coordinator.store.data.standard_days is None
    assert coordinator.store.data.standard_asked == []


async def test_a_number_nobody_asked_for_is_the_standard(hass: HomeAssistant) -> None:
    """100 instead of the 365 asked for: the user's own, and nothing is trimmed below it."""
    coordinator = await _coordinator(hass)
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    assert coordinator.store.data.standard_days == 10
    _write_config(hass, _yaml(100))
    coordinator = await _start(hass, coordinator, 100)
    assert "purge_keep_days" not in _block(hass)
    assert coordinator.rules.standard() == 100
    await _old_rows(hass, 20)
    before = await _counts(hass)
    assert await coordinator.standard_run.async_run() == 0
    assert await _counts(hass) == before
    # the 10 days remembered before are gone for good
    assert _step(coordinator) == {"do": "change", "set": 365, "now": 100, "standard": 100}
    _write_config(hass, _yaml(365))
    coordinator = await _start(hass, coordinator, 365)
    assert coordinator.rules.standard() == 100


async def test_an_own_line_beside_the_raised_package(hass: HomeAssistant) -> None:
    """A line of 40 days added while the package had raised the number: only a restart makes it count."""
    coordinator = await _coordinator(hass)
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    coordinator = await _start(hass, coordinator, 365)
    _write_config(hass, _yaml(40))
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.other": "30"})
    assert "purge_keep_days" not in _block(hass)
    assert _step(coordinator) == {"do": "change", "set": 365, "now": 40, "standard": 10}
    coordinator = await _start(hass, coordinator, 40)
    assert coordinator.rules.standard() == 40
    assert _step(coordinator) == {"do": "change", "set": 365, "now": 40, "standard": 40}


@pytest.mark.parametrize("chosen_here_before", [None, 20])
async def test_a_removed_line_goes_on_here(
    hass: HomeAssistant, chosen_here_before: int | None
) -> None:
    """The line is deleted all the same: the package takes over, also its number of days."""
    get_instance(hass).keep_days = 60
    coordinator = await _coordinator(hass, _yaml(60))
    if chosen_here_before:
        coordinator.store.data.settings = {"purge_keep_days": chosen_here_before}
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    assert coordinator.store.data.standard_days == 60, "what the recorder runs with"
    # half edited: what was read before holds
    _write_config(hass, PACKAGES_YAML + "recorder:\n  purge_keep_days: [\n")
    assert (await coordinator.entity_list.async_entity_rows())["keep_longer"]["line"] == 60
    _write_config(hass, PACKAGES_YAML)
    status = (await coordinator.entity_list.async_entity_rows())["keep_longer"]
    assert (status["by_hand"], status["step"]) == (False, None)
    assert _block(hass)["purge_keep_days"] == 365
    await _old_rows(hass, 20)
    coordinator = await _start(hass, coordinator, 365)
    assert coordinator.rules.standard() == 60
    assert coordinator.store.data.settings == {"purge_keep_days": 60}
    # a form opened before the number was stored: a missing key changes nothing
    await coordinator.recorder_settings.async_apply(settings={"commit_interval": 5})
    assert coordinator.store.data.settings == {"purge_keep_days": 60, "commit_interval": 5}
    await coordinator.standard_run.async_run()
    await async_wait_recording_done(hass)
    assert (await _counts(hass))["sensor.other"] == 3
    # back to the standard: the number stays, not the recorder's default
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "default"})
    assert _block(hass)["purge_keep_days"] == 60
    # cleared on purpose is not a missing key
    await coordinator.recorder_settings.async_apply(settings={"purge_keep_days": None})
    assert "purge_keep_days" not in _block(hass)


async def test_a_removed_line_raised_by_hand_keeps_its_standard(hass: HomeAssistant) -> None:
    """The line with the raised number is deleted: 60 days stay the standard, not 365."""
    get_instance(hass).keep_days = 60
    coordinator = await _coordinator(hass, _yaml(60))
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    _write_config(hass, _yaml(365))
    coordinator = await _start(hass, coordinator, 365)
    _write_config(hass, PACKAGES_YAML)
    await coordinator.entity_list.async_entity_rows()
    assert _block(hass)["purge_keep_days"] == 365
    coordinator = await _start(hass, coordinator, 365)
    assert coordinator.rules.standard() == 60


@pytest.mark.parametrize("before", [{}, {"purge_keep_days": 20}])
async def test_a_line_removed_without_opening_the_panel(
    hass: HomeAssistant, before: dict[str, int]
) -> None:
    """Deleted and restarted in one go: from then on the package carries the 60 days."""
    get_instance(hass).keep_days = 60
    coordinator = await _coordinator(hass, _yaml(60))
    coordinator.store.data.settings = dict(before)
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    _write_config(hass, PACKAGES_YAML)
    coordinator = await _start(hass, coordinator, 10)
    assert coordinator.store.data.settings == {"purge_keep_days": 60}
    assert _block(hass)["purge_keep_days"] == 365


async def test_a_line_removed_and_reloaded(hass: HomeAssistant) -> None:
    """Deleted, reloaded, restarted without the panel: 100 days go on, not the 30 of one entity."""
    get_instance(hass).keep_days = 100
    coordinator = await _coordinator(hass, _yaml(100))
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "30"})
    _write_config(hass, PACKAGES_YAML)
    coordinator = await _start(hass, coordinator, 100)
    assert _block(hass)["purge_keep_days"] == 100


async def test_an_own_line_beside_a_number_set_here(hass: HomeAssistant) -> None:
    """30 days set here, then a line of the user's own: the key leaves the package file."""
    coordinator = await _coordinator(hass)
    await coordinator.recorder_settings.async_apply(settings={"purge_keep_days": 30})
    assert _block(hass)["purge_keep_days"] == 30
    _write_config(hass, _yaml(100))
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    assert "purge_keep_days" not in _block(hass)
    coordinator = await _start(hass, coordinator, 100)
    assert coordinator.rules.standard() == 100


@pytest.mark.parametrize("line", [60, 365])
@pytest.mark.parametrize("wrong", [36, 100])
async def test_a_wrong_number_that_never_applied_does_not_count(
    hass: HomeAssistant, wrong: int, line: int
) -> None:
    """A typo in the file, seen and corrected before the restart: the standard stays 60 days."""
    get_instance(hass).keep_days = 60
    coordinator = await _coordinator(hass, _yaml(60))
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    if line == 365:
        _write_config(hass, _yaml(365))
        coordinator = await _start(hass, coordinator, 365)
    _write_config(hass, _yaml(wrong))
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.b": "90"})
    coordinator = await _start(hass, coordinator, line)  # reloaded, or restarted unchanged
    assert _step(coordinator) == {"do": "change", "set": 365, "now": wrong, "standard": 60}
    _write_config(hass, _yaml(365))
    coordinator = await _start(hass, coordinator, 365)
    assert coordinator.rules.standard() == 60


async def test_a_choice_taken_back_asks_for_nothing(hass: HomeAssistant) -> None:
    """90 days chosen and taken back: 90 in the file later is the user's own number."""
    get_instance(hass).keep_days = 60
    coordinator = await _coordinator(hass, _yaml(60))
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "90"})
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "default"})
    assert coordinator.store.data.standard_asked == []
    _write_config(hass, _yaml(90))
    coordinator = await _start(hass, coordinator, 90)
    assert coordinator.rules.standard() == 90
    # taken back only after the file was changed: the number is not needed any more
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    _write_config(hass, _yaml(365))
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "default"})
    assert _step(coordinator) == {"do": "lower", "set": 90, "now": 365, "standard": 90}
    coordinator = await _start(hass, coordinator, 365)
    assert coordinator.rules.standard() == 90


async def test_the_file_changed_before_the_choice_was_applied(hass: HomeAssistant) -> None:
    """365 stands in the file already when the year is chosen: the rest keeps 60 all the same."""
    get_instance(hass).keep_days = 60
    coordinator = await _coordinator(hass, _yaml(60))
    _write_config(hass, _yaml(365))
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    assert _step(coordinator) == {"do": "restart", "set": 365, "now": 365, "standard": 60}
    coordinator = await _start(hass, coordinator, 365)
    assert coordinator.rules.standard() == 60


def _model() -> tuple[KeepLonger, SimpleNamespace, SimpleNamespace]:
    recorder = SimpleNamespace(keep_days=60, auto_purge=True)
    coordinator = SimpleNamespace(
        hass=SimpleNamespace(data={}),
        store=SimpleNamespace(data=ManagerData(), schedule_save=lambda: None),
        locked_settings={"purge_keep_days": 60},
        package_days_ours=True,
        package_at_start={},
        packages=SimpleNamespace(available=True),
    )
    coordinator.rules = retention_rules.Rules(coordinator)  # type: ignore[arg-type]
    return KeepLonger(coordinator), coordinator, recorder  # type: ignore[arg-type]


STEPS = ("90", "365", "default", "follow", "write 30", "write 100", "look", "restart")


def test_in_any_order_the_standard_is_the_users_own_number() -> None:
    """Every order of six steps with an own line in YAML.

    The number in force is the standard, unless the user wrote it because the
    panel named it: then the one before stays. A panel followed exactly never
    changes the standard, and nothing is ever cut below the user's own number.
    """
    for order in itertools.product(STEPS, repeat=6):
        keep, coordinator, recorder = _model()
        data = coordinator.store.data
        own, asked_line = 60, False
        with patch.object(retention_rules, "get_instance", lambda _hass, r=recorder: r):
            for step in order:
                line = coordinator.locked_settings["purge_keep_days"]
                if step == "restart":
                    recorder.keep_days = line
                    if not asked_line:
                        own = line
                    keep.settle()
                elif step == "follow":
                    if not (todo := keep.status()["step"]) or todo["do"] == "restart":
                        continue
                    assert todo["standard"] == own, order
                    coordinator.locked_settings = {"purge_keep_days": todo["set"]}
                    asked_line = todo["do"] != "lower"
                elif step.startswith("write"):
                    coordinator.locked_settings = {"purge_keep_days": int(step.split()[1])}
                    asked_line = False
                else:
                    if step != "look":
                        data.retention = {} if step == "default" else {"sensor.a": step}
                    keep.note()
                if recorder.keep_days >= own:
                    assert coordinator.rules.standard() >= own, order
                if step == "restart":
                    assert coordinator.rules.standard() == own, order


PANEL_STEPS = (
    *("90", "365", "default", "set 20", "set 80", "clear"),
    *("line away", "line back", "follow", "write 36", "restart"),
)


def test_in_any_order_the_panels_number_is_the_standard() -> None:
    """The same with the number set in the panel, and a packages line that comes and goes.

    What is enforced is always the number chosen in the panel: also after a
    start without the packages line, after following the step named then, and
    with a wrong number that stood in the file but was never in force.
    """
    for order in itertools.product(PANEL_STEPS, repeat=5):
        keep, coordinator, recorder = _model()
        data = coordinator.store.data
        coordinator.locked_settings = {}
        data.settings = {"purge_keep_days": 60}
        data.retention = {"sensor.a": "365"}
        file: dict[str, int] = {}

        def write(k=keep, c=coordinator, d=data, f=file) -> None:
            if c.packages.available:
                number = max(
                    c.rules.recorder_setting() or 0, d.settings.get("purge_keep_days") or 0
                )
                f.clear()
                if number and not c.locked_settings:
                    f["purge_keep_days"] = number

        with patch.object(retention_rules, "get_instance", lambda _hass, r=recorder: r):
            keep.note()
            write()
            for step in ("restart", *order, "restart"):
                line = coordinator.locked_settings.get("purge_keep_days")
                if step == "restart":
                    if line == 36:
                        break  # in force from now on: the user's own number, see above
                    there = dict(file) if coordinator.packages.available else {}
                    recorder.keep_days = line or there.get("purge_keep_days", 10)
                    coordinator.package_at_start = there
                    keep.settle()
                elif step == "follow":
                    if (todo := keep.status()["step"]) and todo["do"] in ("add", "change"):
                        coordinator.locked_settings = {"purge_keep_days": todo["set"]}
                elif step == "write 36":
                    coordinator.locked_settings = {"purge_keep_days": 36}
                elif step.startswith("line"):
                    coordinator.packages.available = step == "line back"
                elif step in ("90", "365", "default"):
                    data.retention = {} if step == "default" else {"sensor.a": step}
                    keep.note()
                elif line is None:  # with a line of the user's own the field is locked
                    data.settings.pop("purge_keep_days", None)
                    if step.startswith("set"):
                        data.settings["purge_keep_days"] = int(step.split()[1])
                    keep.set_standard(data.settings.get("purge_keep_days"))
                write()
                if coordinator.rules.raised():
                    panel = data.settings.get("purge_keep_days") or 10
                    assert coordinator.rules.standard() == panel, order


async def test_without_a_packages_folder(hass: HomeAssistant) -> None:
    """No package file: two lines to add, and the same standard afterwards."""
    coordinator = await _coordinator(hass, "")
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    assert _step(coordinator) == {"do": "add", "set": 365, "now": None, "standard": 10}
    _write_config(hass, "recorder:\n  purge_keep_days: 365\n")
    coordinator = await _start(hass, coordinator, 365)
    assert coordinator.rules.standard() == 10
    assert _step(coordinator) is None


async def test_the_standard_can_be_changed_beside_a_raised_line(hass: HomeAssistant) -> None:
    """The line holds the longest time; the days for everything else are set here."""
    get_instance(hass).keep_days = 60
    coordinator = await _coordinator(hass, _yaml(60))
    assert "purge_keep_days" in coordinator.recorder_settings.status()["locked_settings"]
    with pytest.raises(HomeAssistantError, match="your own YAML"):
        await coordinator.recorder_settings.async_apply(settings={"purge_keep_days": 30})
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    _write_config(hass, _yaml(365))
    coordinator = await _start(hass, coordinator, 365)
    assert coordinator.recorder_settings.status()["locked_settings"] == {}
    await coordinator.recorder_settings.async_apply(
        settings={"purge_keep_days": 30, "commit_interval": 5}
    )
    assert coordinator.rules.standard() == 30
    assert coordinator.store.data.settings == {"commit_interval": 5}
    with pytest.raises(HomeAssistantError, match="keep_longer_yaml"):
        await coordinator.recorder_settings.async_apply(settings={"purge_keep_days": 365})
    with pytest.raises(HomeAssistantError, match="whole number"):
        await coordinator.recorder_settings.async_apply(settings={"purge_keep_days": "x"})
    # one value refused: none of the others is taken either
    with pytest.raises(HomeAssistantError, match="commit_interval"):
        await coordinator.recorder_settings.async_apply(
            filters={"domains": ["sun"]}, settings={"purge_keep_days": 20, "commit_interval": 99}
        )
    assert coordinator.store.data.filters.get("domains", []) == []
    assert coordinator.rules.standard() == 30


@pytest.mark.parametrize("damaged", ["x", {"sensor.keep": "365", "sensor.b": "9999"}])
async def test_damaged_tiers_keep_the_raised_number(
    hass: HomeAssistant, hass_storage: dict[str, Any], damaged: object
) -> None:
    """Which entities are kept longer cannot be read: the number stays for everything."""
    _write_config(hass, PACKAGES_YAML)
    recorder_config.write_package(
        recorder_config.detect_packages(hass.config.config_dir), {"purge_keep_days": 365}
    )
    hass_storage[STORAGE_KEY] = {
        "version": STORAGE_VERSION,
        "minor_version": 1,
        "key": STORAGE_KEY,
        "data": {
            "retention": damaged,
            "standard_days": 10,
            "settings": {},
            "package_written": {"purge_keep_days": 365},
        },
    }
    get_instance(hass).keep_days = 365
    coordinator = (await setup_entry(hass)).runtime_data
    assert _block(hass)["purge_keep_days"] == 365
    coordinator = await _start(hass, coordinator, 365)
    assert _block(hass)["purge_keep_days"] == 365
    assert coordinator.rules.standard() == 365
    assert await coordinator.standard_run.async_run() == 0


async def test_a_retention_that_waits_for_its_restart_is_the_standard(hass: HomeAssistant) -> None:
    """30 days set in the panel, not restarted yet: the rest keeps 30, not 10."""
    coordinator = await _coordinator(hass)
    await coordinator.recorder_settings.async_apply(settings={"purge_keep_days": 30})
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    with _restarted(coordinator, 365):
        assert coordinator.rules.standard() == 30


@pytest.mark.parametrize("left_over", [None, "7", "90"])
async def test_a_rename_keeps_the_longer_history(
    hass: HomeAssistant, left_over: str | None
) -> None:
    """The new id has rows or a tier of its own: the old rows stay under the old id."""
    coordinator = await _coordinator(hass)
    registry = er.async_get(hass)
    registry.async_get_or_create("sensor", "demo", "keep", suggested_object_id="keep")
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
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
        await coordinator.standard_run.async_run()
        await coordinator.retention.async_run_retention(include_drop=True, include_daily=True)
    await async_wait_recording_done(hass)
    counts = await _counts(hass)
    assert sum(counts.get(e, 0) for e in names) == total


async def test_an_old_id_is_forgotten_once_nothing_is_left(hass: HomeAssistant) -> None:
    """After a rename the old id keeps its tier only while it has rows."""
    coordinator = await _coordinator(hass)
    # still there, only without a row yet: its choice stays
    er.async_get(hass).async_get_or_create("sensor", "demo", "new", suggested_object_id="new")
    kept = {"sensor.keep": "365", "sensor.new": "365", "sensor.short": "7"}
    await coordinator.retention.async_apply_recorder_changes(
        retention={**kept, "sensor.gone": "365"}
    )
    await _old_rows(hass, 20)
    with _restarted(coordinator, 365):
        await coordinator.standard_run.async_run()
    assert coordinator.store.data.retention == kept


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
    found = coordinator.findings.orphans()
    assert found["entities"] == ["sensor.gone"]
    assert found["statistics"] == ["sensor.gone"]


async def test_an_import_kept_forever_is_not_offered_as_unused(hass: HomeAssistant) -> None:
    """An import without new rows for months is unused, unless it is kept on purpose."""
    coordinator = await _coordinator(hass)
    old = {"source": "demo", "last": time.time() - 900 * DAY, "est_bytes": 1, "rows": 1}
    coordinator.store.data.analysis = {
        "generated_at": time.time(),
        "entities": {},
        "statistics": {"demo:kept": old, "demo:left": old},
    }
    coordinator.store.data.stats_forever = ["demo:kept"]
    found = await coordinator.unused.async_unused_statistics()
    assert [i["statistic_id"] for i in found["items"]] == ["demo:left"]


async def test_the_standard_beside_a_line_of_the_users_own(hass: HomeAssistant) -> None:
    """Nothing goes into a package file there: a missing folder is no problem."""
    coordinator = await _coordinator(hass, "recorder:\n  purge_keep_days: 365\n")
    data = coordinator.store.data
    data.retention, data.standard_days = {"sensor.keep": "365"}, 30
    data.standard_asked = [365]
    with patch.object(get_instance(hass), "keep_days", 365):
        await coordinator.async_refresh()
        saved = await coordinator.recorder_settings.async_apply(settings={"purge_keep_days": 20})
    assert saved["packages_missing"] is False
    assert data.standard_days == 20


@pytest.mark.parametrize("tier", ["8", "9", "10"])
async def test_a_time_below_the_standard_raises_nothing(hass: HomeAssistant, tier: str) -> None:
    """Eight days for one entity are eight days for that one, not for all others."""
    c = await _coordinator(hass)
    assert get_instance(hass).keep_days == 10
    shown = await c.retention.async_apply_preview(retention={"sensor.keep": tier}, excluded={})
    assert "sensor.other" not in shown["entity_ids"]
    await c.retention.async_apply_recorder_changes(retention={"sensor.keep": tier})
    assert "purge_keep_days" not in (_block(hass) or {})
    assert (c.rules.recorder_setting(), c.keep_longer.status()["longest"]) == (None, 0)
    # nor with a standard that was written down for other reasons
    c.store.data.settings["purge_keep_days"] = 20
    c.store.data.retention["sensor.keep"] = "15"
    assert c.rules.recorder_setting() is None
    c.store.data.retention["sensor.keep"] = "21"
    assert c.rules.recorder_setting() == 21


async def test_eight_days_from_the_click_to_the_purge(hass: HomeAssistant) -> None:
    """After a restart the others keep all ten days, and the night cuts the one to eight."""
    c = await _coordinator(hass)
    await c.retention.async_apply_recorder_changes(retention={"sensor.keep": "8"})
    await _old_rows(hass, 9)
    with _restarted(c, (_block(hass) or {}).get("purge_keep_days", 10)):
        c.keep_longer.settle()
        assert c.rules.standard() == 10
        await hass.services.async_call("recorder", "purge", {}, blocking=True)
        await async_wait_recording_done(hass)
        assert (await _counts(hass)).get("sensor.other") == 3
        with patch.object(c, "rules_ready", return_value=True):
            await c.retention.async_run_retention(include_drop=True, include_daily=True)
        await async_wait_recording_done(hass)
    counts = await _counts(hass)
    assert counts.get("sensor.other") == 3 and counts.get("sensor.keep", 0) < 3
