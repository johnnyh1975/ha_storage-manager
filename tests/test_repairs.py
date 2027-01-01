"""Repair issues and their fix flows."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

from homeassistant.components.repairs import DOMAIN as REPAIRS_DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.storage_manager import errors, repairs
from custom_components.storage_manager.const import DOMAIN, PACKAGE_FILE

from .conftest import setup_entry

pytestmark = pytest.mark.usefixtures("prepared_hass")


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, title="Storage Manager", data={}, options={"backup_before_delete": False}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    # the first analysis starts in the background; let it finish
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


GB = 1024**3


def _set_disk(coordinator, free_pct: float, days: float | None = None) -> None:
    data = dict(coordinator.data)
    total = 100 * GB
    data["disk"] = {
        "total": total,
        "used": total * (1 - free_pct / 100),
        "free": total * free_pct / 100,
        "percent_used": 100 - free_pct,
    }
    data["forecast"] = {"growth_per_day": 500 * 1024**2 if days else None, "days_until_full": days}
    coordinator.data = data


async def test_restart_repair_flow(hass: HomeAssistant, hass_client) -> None:
    """The restart fix flow renders with its placeholder."""
    from homeassistant.components.repairs import DOMAIN as REPAIRS_DOMAIN
    from homeassistant.setup import async_setup_component

    from custom_components.storage_manager.repairs import async_create_fix_flow

    assert await async_setup_component(hass, REPAIRS_DOMAIN, {})
    await _setup(hass)
    flow = await async_create_fix_flow(hass, "restart_required", None)
    flow.hass = hass
    result = await flow.async_step_init()
    assert result["type"] == "form"
    assert result["description_placeholders"] == {"count": "0"}


async def test_issue_lifecycle(hass: HomeAssistant) -> None:
    """Low space, forecast, restart and packages issues come and go."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    registry = ir.async_get(hass)

    _set_disk(coordinator, 3, days=4)
    coordinator.data["recorder"] = {
        **coordinator.data["recorder"],
        "restart_required": True,
        # a changed setting is its old and its new value: one change
        "pending_restart": ["a", "purge_keep_days=10", "purge_keep_days=30"],
        "unwritten": ["a"],
    }
    repairs.async_update_issues(hass, coordinator)
    restart = registry.async_get_issue(DOMAIN, "restart_required")
    assert restart.translation_placeholders == {"count": "2"}
    low = registry.async_get_issue(DOMAIN, "low_space")
    assert low.severity == ir.IssueSeverity.ERROR
    for issue_id in ("disk_full_forecast", "restart_required", "packages_missing"):
        assert registry.async_get_issue(DOMAIN, issue_id) is not None

    _set_disk(coordinator, 10)
    repairs.async_update_issues(hass, coordinator)
    assert registry.async_get_issue(DOMAIN, "low_space").severity == ir.IssueSeverity.WARNING

    _set_disk(coordinator, 80)
    coordinator.data["recorder"] = {
        **coordinator.data["recorder"],
        "restart_required": False,
        "pending_restart": [],
        "unwritten": [],
    }
    repairs.async_update_issues(hass, coordinator)
    for issue_id in ("low_space", "disk_full_forecast", "restart_required", "packages_missing"):
        assert registry.async_get_issue(DOMAIN, issue_id) is None

    coordinator.data = None
    repairs.async_update_issues(hass, coordinator)


async def test_cleanup_fix_flow(hass: HomeAssistant) -> None:
    """The fix flow aborts when nothing is reclaimable and cleans otherwise."""
    assert await async_setup_component(hass, REPAIRS_DOMAIN, {})
    entry = await setup_entry(hass)
    flow = await repairs.async_create_fix_flow(hass, "low_space", None)
    flow.hass = hass
    result = await flow.async_step_init()
    assert result["type"] == "abort"
    assert result["reason"] == "nothing_to_clean"

    build = Path(hass.config.config_dir) / "esphome" / ".esphome" / "build"
    build.mkdir(parents=True)
    (build / "fw.bin").write_bytes(b"x" * 4096)
    entry.runtime_data.invalidate("files")
    flow = await repairs.async_create_fix_flow(hass, "disk_full_forecast", None)
    flow.hass = hass
    result = await flow.async_step_init()
    assert result["type"] == "form"
    assert result["description_placeholders"]["files"] == "4.0 KB"
    assert result["description_placeholders"]["backup_count"] == "0"

    # a category that turned up after the form was shown is not in what it summed up
    tts = Path(hass.config.config_dir) / "tts"
    tts.mkdir()
    (tts / "late.mp3").write_bytes(b"x" * 4096)
    entry.runtime_data.invalidate("files")
    await entry.runtime_data.async_refresh()
    result = await flow.async_step_confirm({})
    assert result["type"] == "create_entry"
    assert not build.exists()
    assert (tts / "late.mp3").exists()

    # left open longer than a preview lives: the numbers again, nothing deleted
    flow = await repairs.async_create_fix_flow(hass, "disk_full_forecast", None)
    flow.hass = hass
    assert (await flow.async_step_init())["type"] == "form"
    expired = AsyncMock(side_effect=HomeAssistantError("plan_expired"))
    with patch.object(entry.runtime_data.cleanup, "async_clean", expired):
        again = await flow.async_step_confirm({})
    assert again["type"] == "form"
    assert (tts / "late.mp3").exists()


async def test_the_fix_names_the_backups_it_deletes(hass: HomeAssistant) -> None:
    """Each backup that goes for good is named with its date; sizes in the user's notation."""
    assert await async_setup_component(hass, REPAIRS_DOMAIN, {})
    await setup_entry(hass)
    hass.config.language = "de"
    flow = await repairs.async_create_fix_flow(hass, "low_space", None)
    flow.hass = hass
    items = [
        {"name": f"Auto {n}", "date": f"2026-0{n}-01T03:00:00+00:00", "bytes": 1536}
        for n in range(1, 8)
    ]
    flow._preview = {"total": 7 * 1536, "backups": {"bytes": 7 * 1536, "items": items}}
    result = await flow.async_step_confirm()
    placeholders = result["description_placeholders"]
    assert placeholders["backup_count"] == "7"
    assert placeholders["backups"] == "10,5 KB"
    assert placeholders["backup_names"].startswith("Auto 1 (2026-01-01), Auto 2 (2026-02-01)")
    assert placeholders["backup_names"].endswith("… (+2)")


async def test_a_failing_fix_says_why_in_the_dialog(hass: HomeAssistant) -> None:
    """Busy, blocked or not loaded: the dialog ends with the reason.

    Before, the error went up to the repairs view as an HTTP 500.
    """
    assert await async_setup_component(hass, REPAIRS_DOMAIN, {})
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    flow = await repairs.async_create_fix_flow(hass, "low_space", None)
    flow.hass = hass
    busy = AsyncMock(side_effect=HomeAssistantError("Another cleanup is running"))
    with patch.object(coordinator.cleanup, "async_preview", busy):
        result = await flow.async_step_init()
    assert result["type"] == "abort" and result["reason"] == "failed"
    # the short key became its text
    assert "Try again when it is done" in result["description_placeholders"]["error"]

    flow = await repairs.async_create_fix_flow(hass, "low_space", None)
    flow.hass = hass
    with patch.object(coordinator.cleanup, "async_preview", AsyncMock(return_value={"total": 5})):
        assert (await flow.async_step_init())["type"] == "form"
    with patch.object(
        coordinator.cleanup, "async_clean", AsyncMock(side_effect=HomeAssistantError("x"))
    ):
        result = await flow.async_step_confirm({})
    assert result["reason"] == "failed"
    assert result["description_placeholders"] == {"error": "x"}

    coordinator.watch.watches.append(  # a watch with a failed neighbour
        {
            "id": "w1",
            "at": 0,
            "entry": "e",
            "title": "Hub",
            "disabled": ["sensor.a"],
            "watched": {"sensor.b": 1.0},
            "flagged": ["sensor.b"],
        }
    )
    flow = await repairs.async_create_fix_flow(hass, "post_disable_w1", {"watch": "w1"})
    flow.hass = hass
    with patch.object(
        coordinator.dead, "async_enable_watched", AsyncMock(side_effect=HomeAssistantError("y"))
    ):
        assert (await flow.async_step_init({}))["reason"] == "failed"

    flow = await repairs.async_create_fix_flow(hass, "packages_missing", None)
    flow.hass = hass
    with patch.object(
        coordinator, "async_detect_packages", AsyncMock(side_effect=HomeAssistantError("z"))
    ):
        assert (await flow.async_step_init({}))["reason"] == "failed"

    # no restart action (homeassistant not set up here): the dialog says so
    assert not hass.services.has_service("homeassistant", "restart")
    flow = await repairs.async_create_fix_flow(hass, "restart_required", None)
    flow.hass = hass
    assert (await flow.async_step_init({}))["reason"] == "failed"


async def test_fix_flows_without_entry(hass: HomeAssistant) -> None:
    """Flows abort cleanly when the integration is not loaded."""
    flow = repairs.CleanupRepairFlow()
    flow.hass = hass
    assert (await flow.async_step_init())["reason"] == "not_loaded"
    assert (await flow.async_step_confirm())["reason"] == "not_loaded"
    restart = repairs.RestartRepairFlow()
    restart.hass = hass
    assert (await restart.async_step_init())["description_placeholders"] == {"count": "0"}


async def test_restart_fix_flow_confirms(hass: HomeAssistant) -> None:
    """Confirming the restart flow calls homeassistant.restart."""
    entry = await setup_entry(hass)
    # the dialog counts a changed setting once (its old and new value are two items)
    status = {"pending_restart": ["sensor.a", "purge_keep_days=10", "purge_keep_days=30"]}
    with patch.object(entry.runtime_data.recorder_settings, "status", return_value=status):
        flow = await repairs.async_create_fix_flow(hass, "restart_required", None)
        flow.hass = hass
        assert (await flow.async_step_init())["description_placeholders"] == {"count": "2"}
    calls = []
    hass.services.async_register("homeassistant", "restart", lambda call: calls.append(call))
    flow = await repairs.async_create_fix_flow(hass, "restart_required", None)
    flow.hass = hass
    result = await flow.async_step_init({})
    await hass.async_block_till_done()
    assert result["type"] == "create_entry"
    assert len(calls) == 1


def test_human_sizes() -> None:
    """Byte formatting for fix flow placeholders."""
    assert errors.human_size(0) == "0 B"
    assert errors.human_size(1536) == "1.5 KB"
    assert errors.human_size(5 * GB) == "5.0 GB"
    assert errors.human_size(None) == "0 B"


async def test_packages_fix_flow_never_writes_configuration(hass: HomeAssistant) -> None:
    """The flow shows the lines; configuration.yaml is the user's and stays untouched."""
    config = Path(hass.config.config_dir)
    original = "default_config:\n"
    (config / "configuration.yaml").write_text(original)
    entry = await setup_entry(hass)
    await entry.runtime_data.retention.async_apply_recorder_changes(
        excluded={"sensor.x": True}, purge_now=False
    )
    flow = await repairs.async_create_fix_flow(hass, "packages_missing", None)
    flow.hass = hass
    form = await flow.async_step_init()
    assert form["type"] == "form"
    assert "packages: !include_dir_named packages" in form["description_placeholders"]["snippet"]
    # confirmed before the user added the lines: nothing written, a hint instead
    again = await flow.async_step_init({})
    assert again["errors"] == {"base": "not_found"}
    assert (config / "configuration.yaml").read_text() == original
    assert not (config / "configuration.yaml.storage_manager.bak").exists()
    assert not (config / "packages" / PACKAGE_FILE).exists()

    # the user adds them; then Storage Manager writes only its own package file
    added = "homeassistant:\n  packages: !include_dir_named packages\n" + original
    (config / "configuration.yaml").write_text(added)
    done = await flow.async_step_init({})
    assert done["type"] == "create_entry"
    assert (config / "configuration.yaml").read_text() == added
    assert "sensor.x" in (config / "packages" / PACKAGE_FILE).read_text()


async def test_damaged_database_issue(hass: HomeAssistant) -> None:
    """A failed integrity check raises a repair issue until a check passes."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    registry = ir.async_get(hass)
    coordinator.store.data.integrity = {"result": "corrupt", "details": ["page 4"], "at": 0}
    repairs.async_update_issues(hass, coordinator)
    issue = registry.async_get_issue(DOMAIN, "database_damaged")
    assert issue is not None
    assert issue.translation_placeholders == {"details": "page 4"}
    coordinator.store.data.integrity = {"result": "ok", "at": 0}
    repairs.async_update_issues(hass, coordinator)
    assert registry.async_get_issue(DOMAIN, "database_damaged") is None


@pytest.mark.parametrize(
    "issue_id",
    [
        "restart_required",
        "package_file_edited",
        "nightly_thinning",
        "packages_missing",
        "post_disable_w1",
    ],
)
async def test_opening_a_repair_only_asks(hass: HomeAssistant, hass_client, issue_id: str) -> None:
    """Opened as the frontend does it: the question, without an error; the yes comes after."""
    assert await async_setup_component(hass, REPAIRS_DOMAIN, {})
    config = Path(hass.config.config_dir)
    if issue_id != "packages_missing":
        (config / "configuration.yaml").write_text(
            "homeassistant:\n  packages: !include_dir_named packages\n"
        )
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    (config / "packages").mkdir(exist_ok=True)
    (config / "packages" / "storage_manager.yaml").write_text("recorder:\n  commit_interval: 9\n")
    before = (config / "packages" / "storage_manager.yaml").read_text()
    options = dict(entry.options)
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        data={"watch": "w1"},
        is_fixable=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key="restart_required",
        translation_placeholders={"count": "1"},
    )
    restarts = async_mock_service(hass, "homeassistant", "restart")
    watch = {"id": "w1", "title": "x", "disabled": [], "failed": []}
    client = await hass_client()
    with (
        patch.object(coordinator.watch, "summary", return_value=[watch]),
        patch.object(coordinator.dead, "async_enable_watched", AsyncMock()) as enabled,
    ):
        response = await client.post(
            "/api/repairs/issues/fix", json={"handler": DOMAIN, "issue_id": issue_id}
        )
        form = await response.json()
        await hass.async_block_till_done()
        assert form["type"] == "form", form
        assert not form["errors"]
        assert restarts == []
        assert enabled.await_count == 0
        assert dict(entry.options) == options
        assert (config / "packages" / "storage_manager.yaml").read_text() == before
        # the answer is one
        answer = await (
            await client.post(f"/api/repairs/issues/fix/{form['flow_id']}", json={})
        ).json()
        await hass.async_block_till_done()
    if issue_id == "packages_missing":
        assert answer["errors"] == {"base": "not_found"}
    else:
        assert answer["type"] == "create_entry"
    assert len(restarts) == (issue_id == "restart_required")
