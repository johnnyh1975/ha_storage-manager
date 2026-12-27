"""The package file is not the one Storage Manager stored as written (#84)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
import pytest

from custom_components.storage_manager import recorder_config, repairs
from custom_components.storage_manager.const import DOMAIN, ISSUE_FILE_EDITED, ISSUE_RESTART
from custom_components.storage_manager.coordinator import StorageCoordinator

from .test_keep_longer import PACKAGES_YAML, _block, _coordinator, _start, _write_config

pytestmark = pytest.mark.usefixtures("prepared_hass")

MERGE_NAMED = "homeassistant:\n  packages: !include_dir_merge_named packages\n"


def _issues(hass: HomeAssistant) -> set[str]:
    """Which of the two are there."""
    registry = ir.async_get(hass)
    return {i for i in (ISSUE_RESTART, ISSUE_FILE_EDITED) if registry.async_get_issue(DOMAIN, i)}


def _file(coordinator: StorageCoordinator) -> Path:
    file = coordinator.packages.file
    assert file is not None
    return file


async def _with_exclusions(hass: HomeAssistant, yaml: str = PACKAGES_YAML) -> StorageCoordinator:
    """60 days and two exclusions, in force since a restart."""
    coordinator = await _coordinator(hass, yaml)
    await coordinator.async_apply_settings(settings={"purge_keep_days": 60})
    await coordinator.async_apply_recorder_changes(excluded={"sensor.a": True, "sensor.b": True})
    assert _issues(hass) == {ISSUE_RESTART}
    coordinator = await _start(hass, coordinator, 60)
    assert _issues(hass) == set()
    return coordinator


@pytest.mark.parametrize(
    "content",
    [
        "",
        "recorder:\n  exclude:\n    entities: [sensor.a]\n",
        "recorder:\n  purge_keep_days: 365\n  exclude:\n    entities: [sensor.a, sensor.b]\n",
        "recorder:\n  exclude:\n    entities: sensor.a\n",
        "recorder:\n  exclude: [sensor.a]\n",
        "recorder:\n  db_url: !secret url\n",
        "homeassistant: [a]\n",
    ],
)
async def test_an_edited_file_is_asked_about_and_never_touched(
    hass: HomeAssistant, content: str
) -> None:
    """No restart solves it, so none is asked for; and no start writes over it."""
    coordinator = await _with_exclusions(hass)
    file = _file(coordinator)
    file.write_text(content)
    for _ in range(2):
        coordinator = await _start(hass, coordinator, 60)
        assert _issues(hass) == {ISSUE_FILE_EDITED}
        assert file.read_text() == content
    assert coordinator.store.data.excluded == ["sensor.a", "sensor.b"]


async def test_a_file_in_another_encoding_does_not_stop_the_start(hass: HomeAssistant) -> None:
    """Saved by an editor in Latin-1."""
    coordinator = await _with_exclusions(hass)
    _file(coordinator).write_bytes("# für mich\nrecorder: {}\n".encode("latin-1"))
    assert not recorder_config.package_readable(coordinator.packages)
    coordinator = await _start(hass, coordinator, 60)
    assert _issues(hass) == {ISSUE_FILE_EDITED}
    await coordinator.async_rewrite_package()
    assert b"f\xfcr" in _file(coordinator).with_name("storage_manager.yaml.bak").read_bytes()


@pytest.mark.parametrize("yaml", [PACKAGES_YAML, MERGE_NAMED])
async def test_the_repair_shows_the_changes_and_writes_it_again(
    hass: HomeAssistant, yaml: str
) -> None:
    """The old file stays beside it, and the restart after that ends every notice."""
    coordinator = await _with_exclusions(hass, yaml)
    file = _file(coordinator)
    text = file.read_text()
    edited = text.replace("60", "365").replace("- sensor.b", "- sensor.c")
    assert edited != text
    file.write_text(edited)
    coordinator = await _start(hass, coordinator, 365)

    flow = await repairs.async_create_fix_flow(hass, ISSUE_FILE_EDITED, None)
    flow.hass = hass
    form = await flow.async_step_init()
    assert form["description_placeholders"] == {
        "changes": "- purge_keep_days=365\n- sensor.c\n+ purge_keep_days=60\n+ sensor.b",
        "file": "storage_manager.yaml",
    }
    assert file.read_text() == edited, "only shown so far"
    done = await flow.async_step_init({})
    assert done["type"] == "create_entry"
    assert file.read_text() == text
    assert file.with_name("storage_manager.yaml.bak").read_text() == edited
    assert _issues(hass) == {ISSUE_RESTART}
    await _start(hass, coordinator, 60)
    assert _issues(hass) == set()


async def test_the_repair_when_it_does_not_work(hass: HomeAssistant) -> None:
    """A full disk is said in the dialog; a long list is cut; not loaded is said as well."""
    coordinator = await _with_exclusions(hass)
    names = ", ".join(f"sensor.x{i}" for i in range(30))
    _file(coordinator).write_text(f"recorder:\n  exclude:\n    entities: [{names}]\n")
    coordinator = await _start(hass, coordinator, 10)
    flow = await repairs.async_create_fix_flow(hass, ISSUE_FILE_EDITED, None)
    flow.hass = hass
    form = await flow.async_step_init()
    lines = form["description_placeholders"]["changes"].splitlines()
    assert len(lines) == repairs.NAMED_CHANGES + 1
    assert lines[-1] == "… (+13)"
    with patch.object(recorder_config, "write_package", side_effect=OSError("disk full")):
        failed = await flow.async_step_init({})
    assert failed["reason"] == "failed"
    assert "disk full" in failed["description_placeholders"]["error"]
    assert _issues(hass) == {ISSUE_FILE_EDITED}
    entry = coordinator.config_entry
    assert entry is not None
    await hass.config_entries.async_unload(entry.entry_id)
    assert (await flow.async_step_init())["reason"] == "not_loaded"


async def test_a_store_older_than_the_file(hass: HomeAssistant) -> None:
    """A crash right after the file was written: the last change is in force and stays."""
    coordinator = await _with_exclusions(hass)
    data = coordinator.store.data
    data.excluded = ["sensor.a", "sensor.b", "sensor.lifted"]
    data.package_written = {
        "purge_keep_days": 60,
        "exclude": {"entities": ["sensor.a", "sensor.b", "sensor.lifted"]},
    }
    await _start(hass, coordinator, 60)
    assert _issues(hass) == {ISSUE_FILE_EDITED}
    assert _block(hass)["exclude"]["entities"] == ["sensor.a", "sensor.b"]


async def test_a_reload_keeps_the_restart_that_is_due_after_an_edit(hass: HomeAssistant) -> None:
    """Both are true then: the file was edited, and the recorder has not read it yet."""
    coordinator = await _with_exclusions(hass)
    await coordinator.async_apply_recorder_changes(excluded={"sensor.c": True})
    file = _file(coordinator)
    file.write_text(file.read_text() + "  commit_interval: 9\n")
    entry = coordinator.config_entry
    assert entry is not None
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _issues(hass) == {ISSUE_RESTART, ISSUE_FILE_EDITED}


async def test_any_write_keeps_what_was_added_by_hand(hass: HomeAssistant) -> None:
    """Also one that comes from a change in the panel; an unedited file leaves no copy."""
    coordinator = await _with_exclusions(hass)
    file = _file(coordinator)
    copy = file.with_name("storage_manager.yaml.bak")
    assert not copy.exists()
    edited = file.read_text() + "  db_url: sqlite:////config/other.db\n"
    file.write_text(edited)
    await coordinator.async_apply_recorder_changes(excluded={"sensor.c": True})
    assert "db_url" not in file.read_text()
    assert copy.read_text() == edited
    # the next write finds its own file: the copy stays the edited one
    await coordinator.async_apply_recorder_changes(excluded={"sensor.d": True})
    assert copy.read_text() == edited


async def test_statistics_on_again_in_the_file_are_not_cleared(hass: HomeAssistant) -> None:
    """The sensor compiled on meanwhile: that is no leftover of switching it off."""
    coordinator = await _with_exclusions(hass)
    data = coordinator.store.data
    data.stats_off = ["sensor.power", "sensor.other"]
    data.stats_off_sweep = {"sensor.power": 1.0, "sensor.other": 1.0}
    await coordinator.async_sync_package()
    assert set(data.stats_off_sweep) == {"sensor.power", "sensor.other"}
    file = _file(coordinator)
    file.write_text(file.read_text().replace("    sensor.power:\n      state_class: null\n", ""))
    coordinator = await _start(hass, coordinator, 60)
    assert coordinator.recorder_settings.file_changes() == ["+ statistics_off:sensor.power"]
    await coordinator.async_rewrite_package()
    assert set(coordinator.store.data.stats_off_sweep) == {"sensor.other"}


async def test_the_packages_line_back_without_a_restart(hass: HomeAssistant) -> None:
    """The file is found again, and the recorder has not read it: a restart is due."""
    coordinator = await _with_exclusions(hass)
    _write_config(hass, "")
    coordinator = await _start(hass, coordinator, 10)
    assert _issues(hass) == set()
    _write_config(hass, PACKAGES_YAML)
    await coordinator.async_detect_packages()
    await coordinator.async_refresh()
    assert _issues(hass) == {ISSUE_RESTART}
