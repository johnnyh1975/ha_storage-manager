"""The package file is not the one Storage Manager stored as written (#84)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from homeassistant.components.recorder import CONFIG_SCHEMA
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.recorder import get_instance
import pytest
import yaml

from custom_components.storage_manager import recorder_config, repairs
from custom_components.storage_manager.const import DOMAIN, ISSUE_FILE_EDITED, ISSUE_RESTART
from custom_components.storage_manager.coordinator import REPAIR_OPEN, StorageCoordinator
from custom_components.storage_manager.store import ManagerStore

from .helpers import _ws
from .test_keep_longer import PACKAGES_YAML, _block, _coordinator, _start, _write_config, _yaml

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


async def _with_exclusions(
    hass: HomeAssistant, packages: str = PACKAGES_YAML
) -> StorageCoordinator:
    """60 days and two exclusions, in force since a restart."""
    coordinator = await _coordinator(hass, packages)
    await coordinator.recorder_settings.async_apply(settings={"purge_keep_days": 60})
    await coordinator.retention.async_apply_recorder_changes(
        excluded={"sensor.a": True, "sensor.b": True}
    )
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


@pytest.mark.parametrize("packages", [PACKAGES_YAML, MERGE_NAMED])
async def test_the_repair_shows_the_changes_and_writes_it_again(
    hass: HomeAssistant, packages: str
) -> None:
    """The old file stays beside it, and the restart after that ends every notice."""
    coordinator = await _with_exclusions(hass, packages)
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
        "changes": "- purge_keep_days=365\n+ purge_keep_days=60\n- sensor.c\n+ sensor.b",
        "file": "storage_manager.yaml",
        "now": "365",
        "then": "60",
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
    with patch.object(recorder_config, "_write", side_effect=OSError("disk full")):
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
    await coordinator.retention.async_apply_recorder_changes(excluded={"sensor.c": True})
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
    await coordinator.retention.async_apply_recorder_changes(excluded={"sensor.c": True})
    assert "db_url" not in file.read_text()
    assert copy.read_text() == edited
    # the next write finds its own file: the copy stays the edited one
    await coordinator.retention.async_apply_recorder_changes(excluded={"sensor.d": True})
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


async def _form(hass: HomeAssistant) -> tuple[repairs.FileEditedRepairFlow, dict[str, str]]:
    flow = await repairs.async_create_fix_flow(hass, ISSUE_FILE_EDITED, None)
    assert isinstance(flow, repairs.FileEditedRepairFlow)
    flow.hass = hass
    form = await flow.async_step_init()
    return flow, dict(form["description_placeholders"] or {})


async def test_the_days_are_never_hidden(hass: HomeAssistant) -> None:
    """Behind many entities, and in a file with a tag of Home Assistant's."""
    coordinator = await _with_exclusions(hass)
    names = ", ".join(f"binary_sensor.x{i}" for i in range(25))
    _file(coordinator).write_text(
        "recorder:\n  db_url: !secret url\n  purge_keep_days: 365\n"
        f"  exclude:\n    entities: [{names}]\n"
    )
    await _start(hass, coordinator, 365)
    _flow, shown = await _form(hass)
    assert shown["changes"].splitlines()[:2] == ["- purge_keep_days=365", "+ purge_keep_days=60"]
    assert (shown["now"], shown["then"]) == ("365", "60")


async def test_the_form_asks_again_when_the_file_changed_meanwhile(hass: HomeAssistant) -> None:
    """What is confirmed is what was shown."""
    coordinator = await _with_exclusions(hass)
    file = _file(coordinator)
    file.write_text("recorder:\n  purge_keep_days: 90\n")
    await _start(hass, coordinator, 90)
    flow, shown = await _form(hass)
    assert "- purge_keep_days=90" in shown["changes"]
    file.write_text("recorder:\n  purge_keep_days: 365\n")
    again = await flow.async_step_init({})
    assert again["type"] == "form"
    assert "- purge_keep_days=365" in again["description_placeholders"]["changes"]
    assert "365" in file.read_text()
    assert (await flow.async_step_init({}))["type"] == "create_entry"


async def test_without_the_packages_line_there_is_nothing_to_write(hass: HomeAssistant) -> None:
    """Gone since the notice came: said, not a success over nothing."""
    coordinator = await _with_exclusions(hass)
    _file(coordinator).write_text("")
    await _start(hass, coordinator, 10)
    flow, _shown = await _form(hass)
    _write_config(hass, "")
    assert (await flow.async_step_init({}))["reason"] == "no_packages"


async def test_automatic_writes_wait_for_the_repair(hass: HomeAssistant) -> None:
    """A rename or a number moved to the user's own YAML: no change in the panel."""
    coordinator = await _with_exclusions(hass)
    file = _file(coordinator)
    content = "recorder:\n  purge_keep_days: 365\n  db_url: sqlite:////config/other.db\n"
    file.write_text(content)
    # a rename while Home Assistant runs: the edit is noticed although no start came between
    await coordinator.renames.async_follow("sensor.a", "sensor.new")
    assert set(coordinator.store.data.excluded) == {"sensor.b", "sensor.new"}
    assert file.read_text() == content
    _write_config(hass, _yaml(60))
    coordinator = await _start(hass, coordinator, 60)
    assert file.read_text() == content
    assert ISSUE_FILE_EDITED in _issues(hass)
    await coordinator.async_rewrite_package()
    assert _block(hass) == {"exclude": {"entities": ["sensor.b", "sensor.new"]}}


async def test_the_packages_repair_writes_a_missing_file(hass: HomeAssistant) -> None:
    """The line is back, the file is not: nobody edited anything."""
    coordinator = await _with_exclusions(hass)
    _file(coordinator).unlink()
    _write_config(hass, "")
    await _start(hass, coordinator, 10)
    _write_config(hass, PACKAGES_YAML)
    flow = await repairs.async_create_fix_flow(hass, "packages_missing", None)
    flow.hass = hass
    assert (await flow.async_step_init({}))["type"] == "create_entry"
    assert _block(hass)["exclude"]["entities"] == ["sensor.a", "sensor.b"]
    assert _issues(hass) == {ISSUE_RESTART}


async def test_the_packages_repair_links_to_the_instructions(hass: HomeAssistant) -> None:
    """Found again later, in every language, and the heading it names is there (#84)."""
    flow = await repairs.async_create_fix_flow(hass, "packages_missing", None)
    flow.hass = hass
    form = await flow.async_step_init(None)
    link = form["description_placeholders"]["docs"]
    root = Path(repairs.__file__).parents[2]
    assert link.endswith("/docs/configuration.md#set-up-packages")
    assert "\n### Set up packages\n" in (root / "docs" / "configuration.md").read_text()
    for file in (Path(repairs.__file__).parent / "translations").glob("*.json"):
        text = json.loads(file.read_text())["issues"]["packages_missing"]["fix_flow"]["step"]
        description = text["init"]["description"]
        assert "> [!WARNING]\n> " in description, file.name
        assert "]({docs})" in description, file.name
        assert "homeassistant: !include" in description, file.name


async def test_a_copy_is_never_written_over(hass: HomeAssistant) -> None:
    """A second edit gets a copy of its own, the same content none; a comment counts."""
    coordinator = await _with_exclusions(hass)
    file = _file(coordinator)
    own = file.read_text()
    first, second = own + "sensor: []\n", own + "#  db_url: mine\n"
    for content in (first, second, first):
        file.write_text(content)
        await coordinator.async_rewrite_package()
        assert file.read_text() == own
    copies = {f.name: f.read_text() for f in file.parent.glob("*.bak*")}
    assert copies == {"storage_manager.yaml.bak": first, "storage_manager.yaml.bak1": second}


async def test_a_lost_store_leaves_what_is_the_users(hass: HomeAssistant) -> None:
    """The file is taken over, its own part stays, and a later write keeps a copy."""
    content = (
        "recorder:\n  db_url: sqlite:////config/other.db\n  exclude:\n    entities: [sensor.a]\n"
        "template:\n  - sensor:\n      - name: mine\n        state: '1'\n"
    )
    _write_config(hass, PACKAGES_YAML)
    file = Path(hass.config.config_dir) / "packages" / "storage_manager.yaml"
    file.write_text(content)
    coordinator = await _coordinator(hass)
    assert coordinator.store.data.excluded == ["sensor.a"]
    assert file.read_text() == content
    await coordinator.retention.async_apply_recorder_changes(excluded={"sensor.b": True})
    assert file.with_name("storage_manager.yaml.bak").read_text() == content


async def test_removing_keeps_a_copy_of_the_users_lines(hass: HomeAssistant) -> None:
    """Only the recorder settings stay in the file itself."""
    coordinator = await _with_exclusions(hass)
    file = _file(coordinator)
    content = file.read_text() + "  db_url: sqlite:////config/other.db\n"
    file.write_text(content)
    entry = coordinator.config_entry
    assert entry is not None
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert _block(hass) == {"purge_keep_days": 60}
    assert file.with_name("storage_manager.yaml.bak").read_text() == content


async def test_a_number_in_the_file_is_not_cut_to_the_standard(hass: HomeAssistant) -> None:
    """With an entity kept longer, the daily run took the user's 500 days for its own."""
    coordinator = await _coordinator(hass)
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    coordinator = await _start(hass, coordinator, 365)
    assert coordinator.rules.enforced()
    file = _file(coordinator)
    file.write_text(file.read_text().replace("365", "500"))
    coordinator = await _start(hass, coordinator, 500)
    assert not coordinator.rules.enforced()
    assert coordinator.rules.standard() == 500
    # a reload does not forget whose number it is
    entry = coordinator.config_entry
    assert entry is not None
    await coordinator.async_rewrite_package()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data
    assert not coordinator.rules.enforced()
    # written by Storage Manager and restarted: the standard holds again
    coordinator = await _start(hass, coordinator, 365)
    assert coordinator.rules.enforced()


async def test_a_line_put_back_by_hand_clears_no_statistics(hass: HomeAssistant) -> None:
    """The sensor compiled while the line was gone; its return is no first switch-off."""
    coordinator = await _with_exclusions(hass)
    data = coordinator.store.data
    data.stats_off, data.stats_off_sweep = ["sensor.power"], {"sensor.power": 1.0}
    await coordinator.async_sync_package()
    file = _file(coordinator)
    own = file.read_text()
    file.write_text("recorder:\n  purge_keep_days: 60\n")
    coordinator = await _start(hass, coordinator, 60)
    file.write_text(own)
    coordinator = await _start(hass, coordinator, 60)
    assert _issues(hass) == set()
    assert coordinator.store.data.stats_off_sweep == {}


async def test_odd_entries_do_not_stop_a_reload(hass: HomeAssistant) -> None:
    """A stray colon, an empty dash, a number."""
    coordinator = await _with_exclusions(hass)
    entry = coordinator.config_entry
    assert entry is not None
    for entities in ("[{sensor.a: null}]", "[sensor.a, null]", "5"):
        _file(coordinator).write_text(f"recorder:\n  exclude:\n    entities: {entities}\n")
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert ISSUE_FILE_EDITED in _issues(hass)


@pytest.mark.parametrize(
    ("content", "found"),
    [
        ("purge_keep_days: !secret days", {}),
        ("auto_purge: !secret purge\n  commit_interval: !env_var X 5", {}),
        ('purge_keep_days: "365"\n  auto_purge: "off"', {"purge_keep_days": 365, "auto_purge": 0}),
        ("purge_keep_days: true\n  auto_purge: maybe", {}),
        ("exclude:\n    entities: !include ex.yaml", {"exclude": {}}),
        (
            "exclude:\n    entities: [sensor.z, !secret e]",
            {"exclude": {"entities": ["sensor.z"]}},
        ),
        (
            "exclude:\n    entities: sensor.y, sensor.z",
            {"exclude": {"entities": ["sensor.y", "sensor.z"]}},
        ),
    ],
)
async def test_what_a_tag_stands_for_is_never_taken_over(
    hass: HomeAssistant, content: str, found: dict[str, object]
) -> None:
    """Storage Manager loads, and nothing it does not know gets into its store or file."""
    _write_config(hass, PACKAGES_YAML)
    file = Path(hass.config.config_dir) / "packages" / "storage_manager.yaml"
    file.write_text(f"recorder:\n  {content}\n")
    coordinator = await _coordinator(hass)
    assert coordinator.package_found == found
    await coordinator.retention.async_apply_recorder_changes(excluded={"sensor.b": True})
    text = file.read_text()
    CONFIG_SCHEMA(yaml.safe_load(text))
    assert "sensor.b" in text


async def test_the_days_of_what_is_not_kept_longer(hass: HomeAssistant) -> None:
    """500 by hand, one entity on 365: written again, the rest goes back to 10 days."""
    coordinator = await _coordinator(hass)
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    coordinator = await _start(hass, coordinator, 365)
    file = _file(coordinator)
    file.write_text(file.read_text().replace("365", "500"))
    await _start(hass, coordinator, 500)
    _flow, shown = await _form(hass)
    assert (shown["now"], shown["then"]) == ("500", "10")


async def test_a_purge_switched_off_in_the_file(hass: HomeAssistant) -> None:
    """Nothing is deleted now; written again, everything older than 60 days goes."""
    coordinator = await _with_exclusions(hass)
    file = _file(coordinator)
    file.write_text("recorder:\n  auto_purge: false\n  purge_keep_days: 60\n")
    get_instance(hass).auto_purge = False
    await _start(hass, coordinator, 60)
    _flow, shown = await _form(hass)
    assert (shown["now"], shown["then"]) == ("∞", "60")


async def test_own_lines_wait_for_the_repair_too(hass: HomeAssistant) -> None:
    """Only a db_url was added: no notice until an automatic write would take it out."""
    coordinator = await _with_exclusions(hass)
    file = _file(coordinator)
    content = file.read_text().replace("recorder:\n", "recorder:\n  db_url: sqlite:////x.db\n")
    file.write_text(content)
    coordinator = await _start(hass, coordinator, 60)
    assert _issues(hass) == set()
    await coordinator.renames.async_follow("sensor.a", "sensor.new")
    await coordinator.async_refresh()
    assert file.read_text() == content
    assert _issues(hass) == {ISSUE_FILE_EDITED}
    coordinator = await _start(hass, coordinator, 60)
    assert _issues(hass) == {ISSUE_FILE_EDITED}, "also after a restart"
    flow, _shown = await _form(hass)
    assert (await flow.async_step_init({}))["type"] == "create_entry"
    assert "db_url" not in file.read_text()
    assert _issues(hass) == {ISSUE_RESTART}


async def test_opening_the_page_writes_over_nothing(hass: HomeAssistant) -> None:
    """The number moved from the user's own YAML into the package file."""
    get_instance(hass).keep_days = 365
    coordinator = await _coordinator(hass, _yaml(365))
    file = Path(hass.config.config_dir) / "packages" / "storage_manager.yaml"
    coordinator.store.data.settings = {"purge_keep_days": 60}
    content = "recorder:\n  purge_keep_days: 365\n"
    file.write_text(content)
    _write_config(hass, PACKAGES_YAML)
    await coordinator.async_refresh_locked()
    assert file.read_text() == content


async def test_a_lost_store_with_another_order(hass: HomeAssistant) -> None:
    """The same exclusions in another order are no reason to write."""
    _write_config(hass, PACKAGES_YAML)
    file = Path(hass.config.config_dir) / "packages" / "storage_manager.yaml"
    content = "recorder:\n  db_url: x\n  exclude:\n    entities: [sensor.b, sensor.a]\n"
    file.write_text(content)
    await _coordinator(hass)
    assert file.read_text() == content
    assert _issues(hass) == set()


async def test_a_number_taken_over_from_the_file_is_the_users(hass: HomeAssistant) -> None:
    """The file was gone for a moment, then written by hand with 500 days."""
    coordinator = await _coordinator(hass)
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    coordinator = await _start(hass, coordinator, 365)
    file = _file(coordinator)
    own = file.read_text()
    coordinator.store.data.package_written = {}
    file.write_text(own.replace("365", "500"))
    coordinator = await _start(hass, coordinator, 500)
    assert not coordinator.rules.enforced()
    # its own number again: the standard holds
    coordinator.store.data.package_written = {}
    coordinator.store.data.settings = {}
    file.write_text(own)
    coordinator = await _start(hass, coordinator, 365)
    assert coordinator.rules.enforced()


async def test_the_repair_ends_when_the_file_is_back(hass: HomeAssistant) -> None:
    """Put back by hand while the dialog is open: said, and the notice goes."""
    coordinator = await _with_exclusions(hass)
    file = _file(coordinator)
    own = file.read_text()
    file.write_text("")
    await _start(hass, coordinator, 60)
    flow, _shown = await _form(hass)
    file.write_text(own)
    assert (await flow.async_step_init({}))["reason"] == "as_written"
    assert ISSUE_FILE_EDITED not in _issues(hass)


async def test_removing_keeps_a_copy_of_own_templates(hass: HomeAssistant) -> None:
    """They are not among the lean copies Storage Manager set up."""
    coordinator = await _with_exclusions(hass)
    file = _file(coordinator)
    content = file.read_text() + "template:\n  - sensor: [{name: mine, state: '1'}]\n"
    file.write_text(content)
    entry = coordinator.config_entry
    assert entry is not None
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert file.with_name("storage_manager.yaml.bak").read_text() == content


def test_the_comments_of_older_versions_are_no_edit(tmp_path: Path) -> None:
    """A file last written by 1.5 leaves no copy; a comment of the user's own does."""
    info = recorder_config.PackagesInfo(
        mode="include_dir_named", directory=tmp_path, file=tmp_path / "storage_manager.yaml"
    )
    assert info.file is not None
    for line in recorder_config.OLD_HEADERS:
        info.file.write_text(f"{line}\nrecorder:\n  purge_keep_days: 60\n")
        assert recorder_config.keep_edited(info, {"purge_keep_days": 60}) is None
    info.file.write_text("# mine\nrecorder:\n  purge_keep_days: 60\n")
    assert recorder_config.keep_edited(info, {"purge_keep_days": 60}) is not None


@pytest.mark.parametrize("edit", ["db_url: x", "commit_interval: 9"])
async def test_the_number_an_entity_needs_is_written_all_the_same(
    hass: HomeAssistant, edit: str
) -> None:
    """The user's own line is gone: without the number the recorder would keep 10 days."""
    get_instance(hass).keep_days = 10
    coordinator = await _coordinator(hass, _yaml(10))
    await coordinator.retention.async_apply_recorder_changes(
        retention={"sensor.keep": "365"}, excluded={"sensor.a": True}
    )
    _write_config(hass, _yaml(365))
    coordinator = await _start(hass, coordinator, 365)
    file = _file(coordinator)
    content = file.read_text().replace("recorder:\n", f"recorder:\n  {edit}\n")
    file.write_text(content)
    _write_config(hass, PACKAGES_YAML)
    await coordinator.async_refresh_locked()
    assert file.read_text() == content.replace("recorder:\n", "recorder:\n  purge_keep_days: 365\n")


async def test_the_repair_writes_a_file_deleted_meanwhile(hass: HomeAssistant) -> None:
    """Not "nothing left to do": the recorder would start without it."""
    coordinator = await _with_exclusions(hass)
    file = _file(coordinator)
    own = file.read_text()
    file.write_text("")
    await _start(hass, coordinator, 60)
    file.unlink()
    flow, shown = await _form(hass)
    assert shown["changes"] == "+ purge_keep_days=60\n+ sensor.a\n+ sensor.b"
    assert (await flow.async_step_init({}))["type"] == "create_entry"
    assert file.read_text() == own


async def test_the_days_after_follow_the_users_yaml_as_it_is_now(hass: HomeAssistant) -> None:
    """Their line was taken out since the start: 10 days remain, not 365."""
    get_instance(hass).keep_days = 365
    coordinator = await _coordinator(hass, _yaml(365))
    await coordinator.retention.async_apply_recorder_changes(excluded={"sensor.a": True})
    coordinator = await _start(hass, coordinator, 365)
    _file(coordinator).write_text("")
    await _start(hass, coordinator, 365)
    _write_config(hass, PACKAGES_YAML)
    _flow, shown = await _form(hass)
    assert (shown["now"], shown["then"]) == ("365", "10")


async def test_the_notice_follows_what_waits(hass: HomeAssistant) -> None:
    """Renamed back: nothing waits any more. A write that failed: it still does."""
    coordinator = await _with_exclusions(hass)
    file = _file(coordinator)
    own = file.read_text()
    file.write_text(own.replace("recorder:\n", "recorder:\n  db_url: x\n"))
    settings = coordinator.recorder_settings
    await coordinator.renames.async_follow("sensor.a", "sensor.new")
    assert settings.file_edited()
    await coordinator.renames.async_follow("sensor.new", "sensor.a")
    assert not settings.file_edited()

    await coordinator.renames.async_follow("sensor.a", "sensor.new")
    flow, _shown = await _form(hass)
    with patch.object(recorder_config, "_write", side_effect=OSError("disk full")):
        assert (await flow.async_step_init({}))["reason"] == "failed"
    assert settings.file_edited()
    # the user takes the line out: only the rename is left to write
    file.write_text(own)
    flow, shown = await _form(hass)
    assert not settings.file_edited()
    assert shown["changes"] == "- sensor.a\n+ sensor.new"


async def test_removing_with_a_store_that_cannot_be_read(hass: HomeAssistant) -> None:
    """The file is cleaned up all the same."""
    coordinator = await _with_exclusions(hass)
    file = _file(coordinator)
    own = file.read_text()
    entry = coordinator.config_entry
    assert entry is not None
    with patch.object(ManagerStore, "async_load", side_effect=NotImplementedError):
        await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()
    assert _block(hass) == {"purge_keep_days": 60}
    assert file.with_name("storage_manager.yaml.bak").read_text() == own


@pytest.mark.parametrize("edit", ["db_url: x", "purge_keep_days: !secret days"])
async def test_the_open_repair_asks_before_it_writes(hass: HomeAssistant, edit: str) -> None:
    """The user's own line is gone: shown first; closed without a yes, the page protects history."""
    coordinator = await _coordinator(hass, _yaml(10))
    await coordinator.retention.async_apply_recorder_changes(
        retention={"sensor.keep": "365"}, excluded={"sensor.a": True}
    )
    _write_config(hass, _yaml(365))
    coordinator = await _start(hass, coordinator, 365)
    file = _file(coordinator)
    content = f"recorder:\n  {edit}\n"
    file.write_text(content)
    (Path(hass.config.config_dir) / "secrets.yaml").write_text("days: 500\n")
    _write_config(hass, PACKAGES_YAML)
    _flow, shown = await _form(hass)
    assert "+ purge_keep_days=365" in shown["changes"]
    assert file.read_text() == content
    with patch.object(recorder_config, "_write", side_effect=OSError("disk full")):
        await coordinator.async_refresh_locked()
    await coordinator.async_refresh_locked()
    if "secret" in edit:
        assert file.read_text() == content, "a number is there, only not known here"
    else:
        assert file.read_text() == f"recorder:\n  purge_keep_days: 365\n  {edit}\n"
    # the line is back: nothing to protect any more
    _write_config(hass, _yaml(365))
    await coordinator.async_refresh_locked()


async def _kept_longer(hass: HomeAssistant, content: str) -> tuple[StorageCoordinator, Path]:
    coordinator = await _coordinator(hass, _yaml(365))
    await coordinator.retention.async_apply_recorder_changes(
        retention={"sensor.keep": "365"}, excluded={"sensor.a": True}
    )
    coordinator = await _start(hass, coordinator, 365)
    file = _file(coordinator)
    file.write_text(content)
    _write_config(hass, PACKAGES_YAML)
    return coordinator, file


EDITED = "recorder:\n  db_url: x\n"


async def test_the_page_writes_after_a_repair_closed_without_a_yes(hass: HomeAssistant) -> None:
    """The repair has read the line as gone already; the page still writes the number."""
    coordinator, file = await _kept_longer(hass, EDITED)
    await _form(hass)
    assert file.read_text() == EDITED
    with patch.object(recorder_config, "_write", side_effect=OSError("disk full")):
        await coordinator.entity_list.async_entity_rows()
    assert file.read_text() == EDITED
    await coordinator.entity_list.async_entity_rows()
    assert file.read_text() == "recorder:\n  purge_keep_days: 365\n  db_url: x\n"
    await coordinator.async_refresh()
    assert ISSUE_FILE_EDITED in _issues(hass), "the exclusion still waits"


async def test_an_update_writes_once_the_repair_had_its_time(hass: HomeAssistant) -> None:
    """Nobody opens the page before the restart: the number is there all the same."""
    coordinator, file = await _kept_longer(hass, EDITED)
    await _form(hass)
    await coordinator.async_refresh()
    assert file.read_text() == EDITED, "the repair may still be open"
    assert coordinator._days_asked_at is not None
    coordinator._days_asked_at -= REPAIR_OPEN + 1
    await coordinator.async_refresh()
    assert _block(hass)["purge_keep_days"] == 365


async def test_a_file_edited_after_the_yes_waits_again(hass: HomeAssistant) -> None:
    """The yes settles it: the next edit is not written over by opening the page."""
    coordinator, file = await _kept_longer(hass, EDITED)
    flow, _shown = await _form(hass)
    assert (await flow.async_step_init({}))["type"] == "create_entry"
    assert _block(hass)["purge_keep_days"] == 365
    file.write_text(EDITED)
    coordinator.store.data.excluded = ["sensor.renamed"]
    await coordinator.async_refresh_locked()
    assert file.read_text() == EDITED


@pytest.mark.parametrize(
    "content",
    [
        "recorder: !include ../rec.yaml\n",
        "!include ../rec.yaml\n",
    ],
)
async def test_a_file_that_may_set_the_days_is_asked_about(
    hass: HomeAssistant, content: str
) -> None:
    """What stands behind a tag may be a higher number."""
    (Path(hass.config.config_dir) / "rec.yaml").write_text("purge_keep_days: 500\n")
    coordinator, file = await _kept_longer(hass, content)
    await coordinator.async_refresh_locked()
    assert "purge_keep_days" not in coordinator.locked_settings
    assert file.read_text() == content


def test_whether_a_file_may_set_the_days(tmp_path: Path) -> None:
    """Not readable: it may; missing or something else entirely: it does not."""
    file = tmp_path / "storage_manager.yaml"
    info = recorder_config.PackagesInfo(mode="include_dir_named", directory=tmp_path, file=file)
    assert recorder_config.settles_days(info) is False
    file.write_text("- a\n")
    assert recorder_config.settles_days(info) is False
    file.write_text("recorder:\n  db_url: x\t# mine\n")
    assert recorder_config.settles_days(info) is False
    for text in ("[unclosed", "\n  auto_purge: false", "\n  auto_purge: !secret x"):
        file.write_text(f"recorder: {text}\n")
        assert recorder_config.settles_days(info) is True


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (
            "# a\nrecorder: # b\n  # c\n    db_url: !secret x\nsensor: []\n",
            "# a\nrecorder: # b\n  # c\n    purge_keep_days: 90\n    db_url: !secret x\nsensor: []\n",
        ),
        ("sensor: []", "sensor: []\nrecorder:\n  purge_keep_days: 90\n"),
        ("# mine\n", "# mine\nrecorder:\n  purge_keep_days: 90\n"),
        # nowhere to put it safely
        ("recorder: {db_url: x}\n", None),
        ("recorder:\n", None),
        ("{}\n", None),
        ("- a\n", None),
        ("recorder: [unclosed\n", None),
        ("recorder:\n  ? db_url\n  : x\n", None),
        (None, None),
    ],
)
def test_only_the_line_for_the_days_comes_in(
    tmp_path: Path, before: str | None, after: str | None
) -> None:
    """The user's own lines and comments stay as they are."""
    file = tmp_path / "storage_manager.yaml"
    info = recorder_config.PackagesInfo(mode="include_dir_named", directory=tmp_path, file=file)
    if before is not None:
        file.write_text(before)
    assert recorder_config.add_days(info, 90) is (after is not None)
    assert (file.read_text() if before is not None else None) == (after or before)


@pytest.mark.parametrize(
    ("packages", "content"),
    [
        (MERGE_NAMED, "recorder:\n  db_url: x\n"),
        (PACKAGES_YAML, "storage_manager:\n  recorder:\n    db_url: x\n"),
        (MERGE_NAMED, "recorder:\n  purge_keep_days: 500\n"),
        (PACKAGES_YAML, "storage_manager:\n  recorder:\n    purge_keep_days: 500\n"),
    ],
)
async def test_a_file_for_the_other_kind_of_include(
    hass: HomeAssistant, packages: str, content: str
) -> None:
    """Home Assistant reads nothing from it: written as a whole, in the right form."""
    coordinator, file = await _kept_longer(hass, content)
    _write_config(hass, packages)
    await coordinator.async_detect_packages()
    await coordinator.async_refresh_locked()
    data = yaml.safe_load(file.read_text())
    block = data["storage_manager"] if packages == MERGE_NAMED else data
    assert block["recorder"]["purge_keep_days"] == 365
    assert file.with_name("storage_manager.yaml.bak").read_text() == content


def test_the_line_goes_under_our_name(tmp_path: Path) -> None:
    """With ``!include_dir_merge_named`` the block stands one level deeper."""
    file = tmp_path / "storage_manager.yaml"
    info = recorder_config.PackagesInfo(
        mode="include_dir_merge_named", directory=tmp_path, file=file
    )
    file.write_text("storage_manager:\n  recorder:\n    db_url: x\n")
    assert recorder_config.add_days(info, 90) is True
    assert file.read_text() == (
        "storage_manager:\n  recorder:\n    purge_keep_days: 90\n    db_url: x\n"
    )
    assert recorder_config.settles_days(info) is True


async def test_a_purge_switched_off_by_hand_stays_off(hass: HomeAssistant) -> None:
    """Everything is kept: a number would only shorten it."""
    content = "recorder:\n  auto_purge: false\n"
    coordinator, file = await _kept_longer(hass, content)
    await _form(hass)
    assert coordinator._days_asked_at is not None
    coordinator._days_asked_at -= REPAIR_OPEN + 1
    await coordinator.async_refresh()
    await coordinator.entity_list.async_entity_rows()
    assert file.read_text() == content


async def test_a_file_that_cannot_take_the_line_is_kept_aside(hass: HomeAssistant) -> None:
    """History comes first: written as a whole, the old one stays beside it."""
    content = "recorder: {db_url: x}\n"
    coordinator, file = await _kept_longer(hass, content)
    await coordinator.async_refresh_locked()
    assert _block(hass)["purge_keep_days"] == 365
    assert file.with_name("storage_manager.yaml.bak").read_text() == content


async def test_a_number_below_the_default_protects_nothing(hass: HomeAssistant) -> None:
    """Five days written unasked would shorten the ten Home Assistant keeps."""
    coordinator = await _coordinator(hass, _yaml(365))
    coordinator.store.data.settings = {"purge_keep_days": 5}
    file = Path(hass.config.config_dir) / "packages" / "storage_manager.yaml"
    file.write_text(EDITED)
    _write_config(hass, PACKAGES_YAML)
    await coordinator.async_refresh_locked()
    assert file.read_text() == EDITED


async def test_the_number_stays_due_without_the_packages_line(hass: HomeAssistant) -> None:
    """The packages line went with the own one: written once it is back."""
    coordinator, file = await _kept_longer(hass, EDITED)
    _write_config(hass, "homeassistant:\n  name: Home\n")
    await coordinator.async_detect_packages()
    await coordinator.async_refresh_locked()
    assert file.read_text() == EDITED
    _write_config(hass, PACKAGES_YAML)
    await coordinator.async_detect_packages()
    await coordinator.entity_list.async_entity_rows()
    assert _block(hass)["purge_keep_days"] == 365


async def test_days_raised_by_hand_survive_a_change_in_the_panel(hass: HomeAssistant) -> None:
    """Excluding an entity says nothing of the days: they stay, and so does the repair."""
    coordinator = await _with_exclusions(hass)
    file = _file(coordinator)
    file.write_text(file.read_text().replace("60", "365"))
    coordinator = await _start(hass, coordinator, 365)
    for entity_id in ("sensor.c", "sensor.d"):
        await coordinator.retention.async_apply_recorder_changes(excluded={entity_id: True})
        assert _block(hass)["purge_keep_days"] == 365
        assert entity_id in _block(hass)["exclude"]["entities"]
    assert ISSUE_FILE_EDITED in _issues(hass)
    assert coordinator.recorder_settings.days_now_and_after() == (365, 60)
    # nothing of the user's went: no copies pile up
    assert not list(file.parent.glob("*.bak*"))
    coordinator = await _start(hass, coordinator, 365)
    assert _issues(hass) == {ISSUE_FILE_EDITED}
    # the number itself changed in the panel: that was asked there
    await coordinator.recorder_settings.async_apply(settings={"purge_keep_days": 30})
    assert _block(hass)["purge_keep_days"] == 30
    assert ISSUE_FILE_EDITED not in _issues(hass)


@pytest.mark.parametrize("tier", ["90", "365", "730"])
async def test_days_raised_by_hand_survive_a_longer_entity(hass: HomeAssistant, tier: str) -> None:
    """Keeping one entity longer must not cut everything else to the old standard."""
    coordinator = await _with_exclusions(hass)
    file = _file(coordinator)
    file.write_text(file.read_text().replace("60", "365"))
    coordinator = await _start(hass, coordinator, 365)
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": tier})
    days = _block(hass)["purge_keep_days"]
    assert days == max(365, int(tier))
    coordinator = await _start(hass, coordinator, days)
    assert coordinator.rules.standard() == 365
    assert coordinator.rules.enforced() is (tier == "730")
    # and it stays so once the entity is like the others again
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "default"})
    assert _block(hass)["purge_keep_days"] == 365


async def test_saving_another_setting_does_not_decide_the_days(hass: HomeAssistant) -> None:
    """The form sends all settings; it shows the days in the file, and only a change counts."""
    coordinator = await _with_exclusions(hass)
    file = _file(coordinator)
    file.write_text(file.read_text().replace("60", "365") + "  auto_purge: false\n")
    coordinator = await _start(hass, coordinator, 365)
    shown = coordinator.recorder_settings.status()["settings"]
    assert (shown["purge_keep_days"], shown["auto_purge"]) == (365, False)
    for settings in ({"commit_interval": 10}, {**shown, "commit_interval": 20}):
        await coordinator.recorder_settings.async_apply(settings=settings)
        block = _block(hass)
        assert (block["purge_keep_days"], block["auto_purge"]) == (365, False)
        assert block["commit_interval"] == settings["commit_interval"]


async def test_the_old_days_chosen_again_in_the_panel_count(hass: HomeAssistant) -> None:
    """60 stands in the store already: choosing it over the 365 in the file is a decision."""
    coordinator = await _with_exclusions(hass)
    file = _file(coordinator)
    file.write_text(file.read_text().replace("60", "365"))
    coordinator = await _start(hass, coordinator, 365)
    await coordinator.recorder_settings.async_apply(settings={"purge_keep_days": 60})
    assert _block(hass)["purge_keep_days"] == 60
    assert ISSUE_FILE_EDITED not in _issues(hass)


async def test_fewer_days_by_hand_do_not_survive(hass: HomeAssistant) -> None:
    """Only what keeps more history waits; a purge switched off by hand does."""
    coordinator = await _with_exclusions(hass)
    file = _file(coordinator)
    file.write_text(file.read_text().replace("60", "20") + "  auto_purge: false\n")
    coordinator = await _start(hass, coordinator, 20)
    await coordinator.retention.async_apply_recorder_changes(excluded={"sensor.c": True})
    assert _block(hass)["purge_keep_days"] == 60
    assert _block(hass)["auto_purge"] is False
    await coordinator.async_rewrite_package()
    assert "auto_purge" not in _block(hass)


async def test_ids_home_assistant_refuses_never_reach_the_file(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """One of them and the recorder would not start: named and left out, the rest goes on."""
    coordinator = await _with_exclusions(hass)
    client = await hass_ws_client(hass)
    for command in ("apply", "apply_preview"):
        chosen = {"sensor.old__name": True, "sensor.good": True}
        msg = await _ws(client, {"type": f"{DOMAIN}/{command}", "excluded": chosen})
        assert msg["result"]["not_accepted"] == ["sensor.old__name"]
    data = coordinator.store.data
    assert data.excluded == ["sensor.a", "sensor.b", "sensor.good"]
    data.excluded = ["sensor.a", "sensor.old__name"]
    data.stats_off = ["sensor.old__name"]
    await coordinator.async_sync_package()
    text = _file(coordinator).read_text()
    assert "old__name" not in text
    CONFIG_SCHEMA({"recorder": _block(hass)})
    # recording it again is always possible
    msg = await _ws(client, {"type": f"{DOMAIN}/apply", "excluded": {"sensor.old__name": False}})
    assert msg["success"], msg
    assert data.excluded == ["sensor.a"]


async def test_the_packages_repair_says_that_the_disk_is_full(hass: HomeAssistant) -> None:
    """Not an unknown error in the dialog."""
    coordinator = await _with_exclusions(hass)
    coordinator.store.data.excluded.append("sensor.c")
    flow = await repairs.async_create_fix_flow(hass, "packages_missing", None)
    flow.hass = hass
    with patch.object(recorder_config, "_write", side_effect=OSError("disk full")):
        failed = await flow.async_step_init({})
    assert failed["reason"] == "failed"
    assert "disk full" in failed["description_placeholders"]["error"]


def test_no_line_where_it_changes_something_else(tmp_path: Path) -> None:
    """The number would become a part of the user's own list: not written."""
    file = tmp_path / "storage_manager.yaml"
    info = recorder_config.PackagesInfo(mode="include_dir_named", directory=tmp_path, file=file)
    content = "recorder: &a\n  db_url: x\nother: *a\n"
    file.write_text(content)
    assert recorder_config.add_days(info, 90) is False
    assert file.read_text() == content


async def test_statistics_on_again_are_not_cleared_after_a_write(hass: HomeAssistant) -> None:
    """Switched on by a change in the panel, not only by hand in the file."""
    coordinator = await _with_exclusions(hass)
    data = coordinator.store.data
    data.stats_off, data.stats_off_sweep = ["sensor.power"], {"sensor.power": 1.0}
    await coordinator.async_sync_package()
    file = _file(coordinator)
    file.write_text(file.read_text().replace("    sensor.power:\n      state_class: null\n", ""))
    await coordinator.retention.async_apply_recorder_changes(excluded={"sensor.c": True})
    assert "sensor.power" in _file(coordinator).read_text()
    assert data.stats_off_sweep == {}


async def test_a_purge_switched_off_in_the_own_yaml_stays_off(hass: HomeAssistant) -> None:
    """The recorder deletes nothing, so no number has to go into the edited file."""
    coordinator, file = await _kept_longer(hass, EDITED)
    _write_config(hass, f"{PACKAGES_YAML}recorder:\n  auto_purge: false\n")
    await coordinator.async_refresh_locked()
    assert coordinator.locked_settings["auto_purge"] is False
    assert file.read_text() == EDITED
