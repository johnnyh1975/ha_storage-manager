"""The package file is not the one Storage Manager stored as written (#84)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.recorder import get_instance
import pytest

from custom_components.storage_manager import recorder_config
from custom_components.storage_manager.const import DOMAIN, ISSUE_RESTART
from custom_components.storage_manager.coordinator import StorageCoordinator

from .test_keep_longer import _block, _coordinator, _start, _write_config, _yaml

pytestmark = pytest.mark.usefixtures("prepared_hass")

MERGE_NAMED = "homeassistant:\n  packages: !include_dir_merge_named packages\n"


def _notice(hass: HomeAssistant) -> bool:
    return ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_RESTART) is not None


def _file(coordinator: StorageCoordinator) -> Path:
    file = coordinator.packages.file
    assert file is not None
    return file


async def _with_exclusions(hass: HomeAssistant, **kwargs: Any) -> StorageCoordinator:
    """Two exclusions, in force since a restart."""
    coordinator = await _coordinator(hass, **kwargs)
    await coordinator.async_apply_recorder_changes(excluded={"sensor.a": True, "sensor.b": True})
    assert _notice(hass)
    coordinator = await _start(hass, coordinator, 10)
    assert not _notice(hass)
    return coordinator


@pytest.mark.parametrize("yaml", [None, MERGE_NAMED])
@pytest.mark.parametrize("edit", ["removed", "added", "emptied"])
async def test_an_edited_file_is_written_again(
    hass: HomeAssistant, edit: str, yaml: str | None
) -> None:
    """One restart more ends the notice; before, no restart did."""
    coordinator = await _with_exclusions(hass, **({"yaml": yaml} if yaml else {}))
    file = _file(coordinator)
    text = file.read_text()
    line = next(row for row in text.splitlines(keepends=True) if "sensor.b" in row)
    file.write_text(
        {
            "removed": text.replace(line, ""),
            "added": text.replace(line, line + line.replace("sensor.b", "sensor.c")),
            "emptied": "",
        }[edit]
    )
    coordinator = await _start(hass, coordinator, 10)
    assert _block(hass)["exclude"]["entities"] == ["sensor.a", "sensor.b"]
    assert _notice(hass), "the recorder still runs with the edited file"
    coordinator = await _start(hass, coordinator, 10)
    assert not _notice(hass)
    assert coordinator.store.data.excluded == ["sensor.a", "sensor.b"]


async def test_a_store_older_than_the_file(hass: HomeAssistant) -> None:
    """A crash right after the file was written: the store does not know the last change."""
    coordinator = await _with_exclusions(hass)
    data = coordinator.store.data
    data.excluded = ["sensor.a"]
    data.package_written = {"exclude": {"entities": ["sensor.a"]}}
    coordinator = await _start(hass, coordinator, 10)
    assert _notice(hass)
    await _start(hass, coordinator, 10)
    assert not _notice(hass)
    assert _block(hass)["exclude"]["entities"] == ["sensor.a"]


@pytest.mark.parametrize(
    ("days", "purge", "kept"),
    [
        (365, True, {"purge_keep_days": 365}),
        (99999, True, {"purge_keep_days": 3650}),
        # less than chosen in the panel: the panel's number comes back
        (20, True, {"purge_keep_days": 60}),
        (60, False, {"purge_keep_days": 60, "auto_purge": False}),
    ],
)
async def test_history_is_never_kept_shorter_by_it(
    hass: HomeAssistant, days: int, purge: bool, kept: dict[str, Any]
) -> None:
    """A longer retention written into the file by hand is in force: it stays."""
    coordinator = await _coordinator(hass)
    await coordinator.async_apply_settings(settings={"purge_keep_days": 60})
    coordinator = await _start(hass, coordinator, 60)
    extra = "" if purge else "  auto_purge: false\n"
    _file(coordinator).write_text(
        f"recorder:\n  purge_keep_days: {days}\n{extra}  exclude:\n    entities: [sensor.x]\n"
    )
    coordinator = await _start(hass, coordinator, days)
    assert _block(hass) == kept
    assert coordinator.store.data.settings == kept
    coordinator = await _start(hass, coordinator, kept["purge_keep_days"])
    assert not _notice(hass)


async def test_a_longer_number_becomes_the_standard(hass: HomeAssistant) -> None:
    """With an entity kept longer, the daily run must not cut the rest to the old standard."""
    coordinator = await _coordinator(hass)
    await coordinator.async_apply_settings(settings={"purge_keep_days": 60})
    await coordinator.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    coordinator = await _start(hass, coordinator, 365)
    assert coordinator.standard_days() == 60
    file = _file(coordinator)
    file.write_text(file.read_text().replace("365", "500"))
    coordinator = await _start(hass, coordinator, 500)
    assert coordinator.standard_days() == 500
    assert await coordinator.async_keep_standard() == 0
    assert _block(hass)["purge_keep_days"] == 500


async def test_a_number_in_the_users_own_yaml_is_not_taken(hass: HomeAssistant) -> None:
    """The same key twice breaks the configuration."""
    coordinator = await _with_exclusions(hass)
    _write_config(hass, _yaml(40))
    _file(coordinator).write_text("recorder:\n  purge_keep_days: 90\n")
    coordinator = await _start(hass, coordinator, 40)
    assert "purge_keep_days" not in _block(hass)
    assert coordinator.store.data.settings == {}


@pytest.mark.parametrize(
    "content",
    [
        "recorder:\n  db_url: !secret url\n",
        "recorder:\n  db_url: sqlite:////config/other.db\n",
        "recorder:\n  exclude:\n    entities: [sensor.a]\nsensor: []\n",
        "recorder:\n  exclude:\n    entities: [sensor.a]\ntemplate:\n  - sensor: []\n",
    ],
)
async def test_a_file_with_something_of_the_users_stays(hass: HomeAssistant, content: str) -> None:
    """Never lost by a start; no notice either, a restart would change nothing."""
    coordinator = await _with_exclusions(hass)
    file = _file(coordinator)
    file.write_text(content)
    for _ in range(2):
        coordinator = await _start(hass, coordinator, 10)
        assert file.read_text() == content
        assert not _notice(hass)
    # a change here writes it, as before, and that needs its restart
    await coordinator.async_apply_recorder_changes(excluded={"sensor.c": True})
    assert _block(hass)["exclude"]["entities"] == ["sensor.a", "sensor.b", "sensor.c"]
    assert _notice(hass)
    with patch.object(get_instance(hass), "entity_filter", lambda _e: False):
        await _start(hass, coordinator, 10)
    assert not _notice(hass)


@pytest.mark.parametrize(
    ("content", "ours"),
    [
        ("", True),
        ("recorder:\n  exclude:\n    entities: [sensor.a]\n", True),
        ("homeassistant:\n  customize:\n    sensor.a: {state_class: null}\n", True),
        ("homeassistant:\n  customize:\n    sensor.a: {icon: mdi:eye}\n", False),
        ("homeassistant:\n  name: Home\n", False),
        ("recorder: [a]\n", False),
        ("recorder:\n  exclude: [a]\n", False),
        ("recorder:\n  exclude:\n    entities: sensor.a\n", False),
        ("- a\n", False),
        ("recorder: !secret a\n", False),
    ],
)
def test_what_counts_as_ours(tmp_path: Path, content: str, ours: bool) -> None:
    """Only what Storage Manager itself writes there."""
    for mode, text in (
        ("include_dir_named", content),
        (
            "include_dir_merge_named",
            "storage_manager:\n" + "".join(f"  {row}\n" for row in content.splitlines())
            if content
            else "",
        ),
    ):
        file = tmp_path / f"{mode}.yaml"
        info = recorder_config.PackagesInfo(mode=mode, directory=tmp_path, file=file)
        assert recorder_config.package_only_ours(info)
        file.write_text(text)
        assert recorder_config.package_only_ours(info) is ours
    file.write_text("storage_manager: {}\nother: {}\n")
    assert not recorder_config.package_only_ours(info)
