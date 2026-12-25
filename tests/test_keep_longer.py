"""Entities kept longer than the standard."""

from __future__ import annotations

from pathlib import Path
import time
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.recorder import get_instance, session_scope
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from sqlalchemy import text

from custom_components.storage_manager import recorder_config, safety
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
    then = time.time() - days * DAY

    def job() -> None:
        with session_scope(hass=hass) as session:
            session.execute(text("UPDATE states SET last_updated_ts = :t"), {"t": then})
            session.execute(text("UPDATE events SET time_fired_ts = :t"), {"t": then})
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
    assert not events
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
