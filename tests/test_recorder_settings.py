"""Recorder exclusions and settings in the package file."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.util.yaml import load_yaml_dict
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
import yaml

from custom_components.storage_manager import (
    recorder_config,
)
from custom_components.storage_manager.const import DOMAIN, PACKAGE_FILE
from custom_components.storage_manager.usage import EntityUsage

from .conftest import setup_entry
from .helpers import _ws


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, title="Storage Manager", data={}, options={"backup_before_delete": False}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    # the first analysis starts in the background; let it finish
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


PACKAGES_YAML = "homeassistant:\n  packages: !include_dir_named packages\n"


def _write_config(hass: HomeAssistant, text: str) -> Path:
    path = Path(hass.config.config_dir) / "configuration.yaml"
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.usefixtures("prepared_hass")
async def test_adopts_existing_package_file(hass: HomeAssistant) -> None:
    """A package file without stored data is adopted on startup."""
    config = Path(hass.config.config_dir)
    (config / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
    )
    (config / "packages").mkdir()
    (config / "packages" / PACKAGE_FILE).write_text(
        "recorder:\n  exclude:\n    entities:\n      - sensor.old\n"
    )
    entry = await setup_entry(hass)
    data = entry.runtime_data.store.data
    assert data.excluded == ["sensor.old"]
    assert data.excluded_written == ["sensor.old"]
    assert entry.runtime_data.recorder_settings.status()["restart_required"] is False


@pytest.mark.usefixtures("prepared_hass")
async def test_exclusion_without_packages(hass: HomeAssistant, setup_hass, hass_ws_client) -> None:
    """Excluding without packages raises the packages repair issue."""
    entry = await _setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": f"{DOMAIN}/apply",
            "excluded": {"sensor.quiet": True},
            "purge_now": False,
        }
    )
    msg = await client.receive_json()
    assert msg["success"], msg
    assert msg["result"]["packages_missing"] is True
    await hass.async_block_till_done()
    registry = ir.async_get(hass)
    assert registry.async_get_issue(DOMAIN, "packages_missing") is not None
    assert entry.runtime_data.store.data.excluded == ["sensor.quiet"]


@pytest.mark.usefixtures("prepared_hass")
async def test_exclusion_with_packages(hass: HomeAssistant, setup_hass, hass_ws_client) -> None:
    """With packages the file is written and a restart is requested."""
    config_dir = Path(hass.config.config_dir)
    (config_dir / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n", encoding="utf-8"
    )
    entry = await _setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": f"{DOMAIN}/apply",
            "excluded": {"sensor.quiet": True},
            "purge_now": False,
        }
    )
    msg = await client.receive_json()
    assert msg["success"], msg
    assert msg["result"]["restart_required"] is True
    content = (config_dir / "packages" / PACKAGE_FILE).read_text(encoding="utf-8")
    assert "sensor.quiet" in content
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, "restart_required") is not None

    # undo: file removed again, no restart needed any more
    await client.send_json(
        {
            "id": 2,
            "type": f"{DOMAIN}/apply",
            "excluded": {"sensor.quiet": False},
            "purge_now": False,
        }
    )
    msg = await client.receive_json()
    assert msg["success"], msg
    assert msg["result"]["restart_required"] is False
    assert not (config_dir / "packages" / PACKAGE_FILE).exists()
    del entry


@pytest.mark.usefixtures("prepared_hass")
async def test_import_gui_recorder(hass: HomeAssistant, hass_ws_client, hass_storage) -> None:
    """Exclusions stored by GUI Recorder are imported."""
    hass_storage["gui_recorder.data"] = {
        "version": 1,
        "key": "gui_recorder.data",
        "data": {"excluded_entities": ["sensor.a", "sensor.b"]},
    }
    (Path(hass.config.config_dir) / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n", encoding="utf-8"
    )
    entry = await _setup(hass)
    client = await hass_ws_client(hass)
    coordinator = entry.runtime_data
    real_apply = coordinator.retention.async_apply_recorder_changes
    with patch.object(
        coordinator.retention, "async_apply_recorder_changes", side_effect=real_apply
    ) as apply:
        await client.send_json(
            {
                "id": 1,
                "type": f"{DOMAIN}/import_gui_recorder",
                "entity_ids": ["sensor.a", "sensor.b"],
            }
        )
        msg = await client.receive_json()
    assert msg["success"], msg
    # GUI Recorder's exclusions only stop new rows; nothing is deleted by the import
    assert apply.call_args.kwargs["purge_now"] is False
    assert msg["result"]["imported"] == 2
    assert entry.runtime_data.store.data.excluded == ["sensor.a", "sensor.b"]
    assert "gui_recorder" in entry.runtime_data.store.data.migrated_from


@pytest.mark.usefixtures("prepared_hass")
async def test_gui_recorder_exclusions_are_judged_before_the_import(
    hass: HomeAssistant, hass_ws_client, hass_storage
) -> None:
    """Each exclusion gets a group; only the chosen ones are imported."""
    hass_storage["gui_recorder.data"] = {
        "version": 1,
        "key": "gui_recorder.data",
        "data": {
            "excluded_entities": [
                "sensor.noise", "sensor.energy_total", "sensor.chart", "sensor.gone",
                "sensor.mine", "sensor.unread", "sensor.stat", "sensor.helped",
                "sensor.needed_unread", "sensor.total_maybe",
            ]
        },
    }  # fmt: skip
    (Path(hass.config.config_dir) / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n", encoding="utf-8"
    )
    for entity_id in (
        "sensor.noise", "sensor.energy_total", "sensor.chart", "sensor.mine", "sensor.unread",
        "sensor.stat", "sensor.helped", "sensor.needed_unread", "sensor.total_maybe",
    ):  # fmt: skip
        hass.states.async_set(entity_id, "1")
    entry = await _setup(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.excluded = ["sensor.mine"]
    usage = {
        "sensor.noise": EntityUsage(automations=["automation.a"]),
        "sensor.energy_total": EntityUsage(energy=True),
        "sensor.chart": EntityUsage(dashboards=[{"title": "Home", "days": 2}]),
        "sensor.unread": EntityUsage(unreadable=["Overview"]),
        "sensor.stat": EntityUsage(statistics_cards=["Home"], custom_cards=["Home"]),
        "sensor.helped": EntityUsage(
            helpers=[{"domain": "history_stats", "entity_id": "sensor.h"}]
        ),
        # needed for sure, while a dashboard cannot be read: still "better recorded"
        "sensor.needed_unread": EntityUsage(
            energy=True, dashboards=[{"title": "Home", "days": 7}], unreadable=["Overview"]
        ),
        # the Energy dashboard cannot be read: it may need this total
        "sensor.total_maybe": EntityUsage(energy=True, energy_unknown=True),
    }
    asked: list[set[str]] = []

    async def fake_usage(ids: set[str]) -> dict[str, EntityUsage]:
        asked.append(set(ids))
        return {e: usage[e] for e in ids if e in usage}

    client = await hass_ws_client(hass)
    with patch.object(coordinator.usage, "async_get", fake_usage):
        msg = await _ws(client, {"type": f"{DOMAIN}/gui_recorder_preview"})
    assert msg["success"], msg
    preview = msg["result"]
    groups = {i["entity_id"]: (i["group"], i["reasons"]) for i in preview["items"]}
    assert groups == {
        "sensor.chart": ("record", ["history"]),
        "sensor.energy_total": ("record", ["energy"]),
        "sensor.gone": ("gone", []),
        "sensor.mine": ("already", []),
        "sensor.noise": ("take", []),
        "sensor.unread": ("unknown", []),
        "sensor.stat": ("record", ["statistics", "custom_card"]),
        "sensor.helped": ("record", ["helper"]),
        "sensor.needed_unread": ("record", ["energy", "history"]),
        "sensor.total_maybe": ("record", ["energy_maybe"]),
    }
    # only living entities not yet excluded are looked up
    assert asked == [
        {
            "sensor.noise", "sensor.energy_total", "sensor.chart", "sensor.unread", "sensor.stat",
            "sensor.helped", "sensor.needed_unread", "sensor.total_maybe",
        }
    ]  # fmt: skip
    # none chosen: nothing imported, and the notice goes
    msg = await _ws(client, {"type": f"{DOMAIN}/import_gui_recorder", "entity_ids": []})
    assert msg["success"], msg
    assert msg["result"]["imported"] == 0
    assert coordinator.store.data.excluded == ["sensor.mine"]
    assert "gui_recorder" in coordinator.store.data.migrated_from
    # the import takes only what was chosen, and only what GUI Recorder excludes
    msg = await _ws(
        client,
        {
            "type": f"{DOMAIN}/import_gui_recorder",
            "entity_ids": ["sensor.noise", "sensor.unread", "sensor.other"],
        },
    )
    assert msg["success"], msg
    assert msg["result"]["imported"] == 2
    assert coordinator.store.data.excluded == ["sensor.mine", "sensor.noise", "sensor.unread"]
    assert "gui_recorder" in coordinator.store.data.migrated_from


def test_packages_detection_and_render(tmp_path: Path) -> None:
    """Both directory package modes are detected and rendered correctly."""
    (tmp_path / "configuration.yaml").write_text(
        "default_config:\nhomeassistant:\n  name: Home\n  packages: !include_dir_merge_named pkgs\n"
    )
    info = recorder_config.detect_packages(str(tmp_path))
    assert info.mode == "include_dir_merge_named"
    assert info.directory == (tmp_path / "pkgs").resolve()
    recorder_config.write_package(
        info, recorder_config.build_block(["sensor.b", "sensor.a"], {}, {})
    )
    data = yaml.safe_load(info.file.read_text())
    assert data == {
        "storage_manager": {"recorder": {"exclude": {"entities": ["sensor.a", "sensor.b"]}}}
    }
    assert recorder_config.block_entities(recorder_config.read_package(info)) == [
        "sensor.a",
        "sensor.b",
    ]
    recorder_config.write_package(info, {})
    assert not info.file.exists()


@pytest.mark.parametrize(
    ("content", "found"),
    [
        ("homeassistant:\n  packages: !include_dir_named packages\n", True),
        (
            "\ufeffhomeassistant: # core\n\n# note\n    packages: !include_dir_named packages\n",
            True,
        ),
        ('"homeassistant":\n  name: Home\n  packages: !include_dir_named packages\n', True),
        # Home Assistant: Integration 'packages' not found (#84)
        ("packages: !include_dir_named packages\n", False),
        ("homeassistant:\n  name: Home\npackages: !include_dir_named packages\n", False),
        ("homeassistant:\nother:\n  packages: !include_dir_named packages\n", False),
        ("homeassistant:\n#  packages: !include_dir_named packages\n", False),
        # rarer ways to write it, all read by Home Assistant
        ("homeassistant:\n  packages:\n    !include_dir_named packages\n", True),
        ("homeassistant:\n  packages: !include_dir_named\n    packages\n", True),
        ('homeassistant:\n  "packages": !include_dir_named packages\n', True),
        (" homeassistant:\n   packages: !include_dir_named packages\n other: 1\n", True),
        ("homeassistant: {name: Home,\npackages: !include_dir_named packages}\n", True),
        ("? homeassistant\n: packages: !include_dir_named packages\n", True),
        (
            "x: &core\n  packages: !include_dir_named packages\nhomeassistant:\n  <<: *core\n",
            True,
        ),
        (
            "x: &x\n  packages: !include_dir_named packages\nhomeassistant:\n  <<: [*x]\n  packages: {}\n",
            False,
        ),
        # a tab elsewhere, which only libyaml reads past
        (
            "logger:\n  default: info\t# x\nhomeassistant:\n"
            "  packages: !include_dir_named packages\n",
            True,
        ),
        ("a: [1,\t2]\nhomeassistant:\n  packages: !include_dir_named packages\n", True),
        # looks right, but is not read
        ("homeassistant:\n  customize:\n    packages: !include_dir_named packages\n", False),
        ("homeassistant:\nmy-key:\n  packages: !include_dir_named packages\n", False),
        ("homeassistant:\n  packages: !include_dir_named packages\nhomeassistant:\n", False),
        ("homeassistant:\n  name: |\n    packages: !include_dir_named packages\n", False),
        ("- homeassistant\n", False),
        ("", False),
    ],
)
def test_the_packages_line_counts_only_where_it_is_read(
    tmp_path: Path, content: str, found: bool
) -> None:
    """Under ``homeassistant:``, as Home Assistant reads it."""
    (tmp_path / "configuration.yaml").write_text(content, encoding="utf-8")
    info = recorder_config.detect_packages(str(tmp_path))
    assert info.available is found
    (tmp_path / "packages").mkdir()
    (tmp_path / "packages" / "storage_manager.yaml").write_text("recorder: {}\n")
    config = load_yaml_dict(str(tmp_path / "configuration.yaml")) if content[:1] != "-" else {}
    read = (config.get("homeassistant") or {}).get("packages")
    assert (read == {"storage_manager": {"recorder": {}}}) is found


@pytest.mark.parametrize(
    ("core", "found"),
    [
        ("name: Home\npackages: !include_dir_named packages\n", True),
        ("homeassistant:\n  packages: !include_dir_named packages\n", False),
        ("name: Home\n", False),
    ],
)
def test_the_packages_line_in_an_included_file(tmp_path: Path, core: str, found: bool) -> None:
    """A split configuration: the folder counts from the file that names it (#84)."""
    folder = tmp_path / "core" / "packages"
    folder.mkdir(parents=True)
    (folder / "storage_manager.yaml").write_text("recorder: {}\n")
    (tmp_path / "configuration.yaml").write_text("homeassistant: !include core/base.yaml\n")
    base = tmp_path / "core" / "base.yaml"
    base.write_text(core)
    info = recorder_config.detect_packages(str(tmp_path))
    assert info.available is found
    read = load_yaml_dict(str(tmp_path / "configuration.yaml"))["homeassistant"].get("packages")
    assert (read == {"storage_manager": {"recorder": {}}}) is found
    if found:
        assert info.directory == folder.resolve()
        # being edited: the last answer holds; gone: it does not
        base.write_text("packages: [unclosed\n")
        assert recorder_config.detect_packages(str(tmp_path), info) == info
        base.unlink()
        assert recorder_config.detect_packages(str(tmp_path), info).available is False


def test_the_packages_folder_keeps_its_name(tmp_path: Path) -> None:
    """A folder with a space, and the last answer while the file is being edited."""
    config = tmp_path / "configuration.yaml"
    config.write_text('homeassistant:\n  packages: !include_dir_named "my packages" # mine\n')
    info = recorder_config.detect_packages(str(tmp_path))
    assert info.directory == (tmp_path / "my packages").resolve()
    config.write_text("homeassistant:\n  packages: [unclosed\n")
    assert recorder_config.detect_packages(str(tmp_path), info) == info
    assert recorder_config.detect_packages(str(tmp_path)).available is False
    config.write_text("homeassistant:\n  name: Home\n")
    assert recorder_config.detect_packages(str(tmp_path), info).available is False


def test_packages_outside_config_rejected(tmp_path: Path) -> None:
    """A packages dir outside the config dir is not used."""
    (tmp_path / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named ../elsewhere\n"
    )
    assert recorder_config.detect_packages(str(tmp_path)).available is False


def test_package_helpers_edge_cases(tmp_path: Path) -> None:
    """Empty renders, missing dirs, broken YAML and odd filter blocks."""
    assert recorder_config.render_package({}, None).endswith("{}\n")
    missing = recorder_config.PackagesInfo(mode=None, directory=None, file=None)
    try:
        recorder_config.write_package(missing, {"exclude": {"entities": ["sensor.a"]}})
    except FileNotFoundError:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected FileNotFoundError")
    assert recorder_config.read_package(missing) == {}
    broken = tmp_path / "storage_manager.yaml"
    broken.write_text("recorder: [unclosed")
    info = recorder_config.PackagesInfo(mode="include_dir_named", directory=tmp_path, file=broken)
    assert recorder_config.read_package(info) == {}
    # edited by hand into a list (or a list under our name): read as empty, not a crash
    for text in ("- a\n- b\n", "storage_manager:\n  - a\n"):
        broken.write_text(text)
        assert recorder_config.read_package(info) == {}
    summary = recorder_config.summarize_filters(
        {"include": ["not", "a", "dict"], "exclude": {"domains": ["sun"]}}
    )
    assert summary["exclude"] == {"domains": ["sun"]}
    assert "include" not in summary
    assert recorder_config.detect_packages(str(tmp_path / "nowhere")).available is False


@pytest.mark.usefixtures("prepared_hass")
async def test_settings_filters_and_orphans(hass: HomeAssistant, hass_ws_client) -> None:
    """Filters and settings go into the package; locked keys are refused."""
    _write_config(hass, PACKAGES_YAML + "recorder:\n  purge_keep_days: 7\n")
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    assert coordinator.locked_settings == {"purge_keep_days": 7}
    client = await hass_ws_client(hass)
    hass.states.async_set("media_player.tv", "on")

    res = await _ws(
        client,
        {
            "type": f"{DOMAIN}/settings",
            "filters": {
                "domains": ["media_player", "vacuum"],
                "entity_globs": ["sensor.*_rssi", "sensor.gone_*"],
                "event_types": ["call_service"],
            },
            "settings": {"commit_interval": 10, "auto_repack": False},
        },
    )
    assert res["success"], res
    assert res["result"]["restart_required"] is True
    package = Path(hass.config.config_dir) / "packages" / PACKAGE_FILE
    block = recorder_config.read_package(recorder_config.detect_packages(hass.config.config_dir))
    assert block["commit_interval"] == 10
    assert block["auto_repack"] is False
    assert block["exclude"]["event_types"] == ["call_service"]
    assert package.exists()

    status = coordinator.recorder_settings.status()
    assert status["exclusion_orphans"]["domains"] == ["vacuum"]
    assert status["exclusion_orphans"]["entity_globs"] == ["sensor.*_rssi", "sensor.gone_*"]
    removed = (await _ws(client, {"type": f"{DOMAIN}/remove_exclusion_orphans"}))["result"]
    assert removed["removed"] == 3
    assert coordinator.store.data.filters["domains"] == ["media_player"]

    locked = await _ws(client, {"type": f"{DOMAIN}/settings", "settings": {"purge_keep_days": 3}})
    assert locked["success"] is False
    bad = await _ws(client, {"type": f"{DOMAIN}/settings", "settings": {"commit_interval": 99}})
    assert bad["success"] is False
    with pytest.raises(HomeAssistantError):
        await coordinator.recorder_settings.async_apply(filters={"bogus": ["x"]})


@pytest.mark.usefixtures("prepared_hass")
async def test_settings_without_packages(hass: HomeAssistant) -> None:
    """Without packages the change is kept and reported as missing."""
    entry = await setup_entry(hass)
    result = await entry.runtime_data.recorder_settings.async_apply(settings={"auto_purge": False})
    assert result["packages_missing"] is True
    assert entry.runtime_data.recorder_settings.status()["unwritten"] == ["auto_purge=False"]


@pytest.mark.usefixtures("prepared_hass")
def test_validate_settings() -> None:
    """Types and ranges are enforced."""
    validate = recorder_config.validate_settings
    assert validate(
        {"purge_keep_days": 30.0, "auto_purge": True, "commit_interval": None}, set()
    ) == {
        "purge_keep_days": 30,
        "auto_purge": True,
    }
    for bad in (
        {"x": 1},
        {"auto_purge": 1},
        {"purge_keep_days": 1.5},
        {"purge_keep_days": True},
        {"purge_keep_days": 0},
    ):
        with pytest.raises(ValueError):
            validate(bad, set())
    with pytest.raises(ValueError):
        validate({"purge_keep_days": 5}, {"purge_keep_days"})
    assert recorder_config.block_items(
        {"exclude": {"entities": ["a.b"], "domains": ["x"]}, "auto_purge": True}
    ) == {
        "a.b",
        "domains:x",
        "auto_purge=True",
    }


@pytest.mark.usefixtures("prepared_hass")
def test_user_locked_settings(tmp_path: Path) -> None:
    """Keys from configuration.yaml and other packages are locked, ours are not."""
    (tmp_path / "packages").mkdir()
    (tmp_path / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\nrecorder:\n  commit_interval: !secret ci\n"
    )
    (tmp_path / "secrets.yaml").write_text("ci: 3\n")
    (tmp_path / "packages" / "mine.yaml").write_text("recorder:\n  auto_purge: false\n")
    (tmp_path / "packages" / PACKAGE_FILE).write_text("recorder:\n  auto_repack: false\n")
    assert recorder_config.user_locked_settings(str(tmp_path)) == {
        "commit_interval": 3,
        "auto_purge": False,
    }
    (tmp_path / "configuration.yaml").write_text("recorder: [broken")
    assert recorder_config.user_locked_settings(str(tmp_path)) == {}


@pytest.mark.usefixtures("prepared_hass")
def test_core_entity_options_detection() -> None:
    """2026.10 can only read the option; a writer would switch Storage Manager over."""
    from custom_components.storage_manager import recorder_config

    # Home Assistant's own module where there is one (not yet in 2025.12)
    if recorder_config.core_entity_options() is not None:
        assert recorder_config.core_entity_options() == "read_only"
    readable = SimpleNamespace(async_setup=None, ws_get_entity_options=None)
    assert recorder_config.core_entity_options(readable) == "read_only"
    writable = SimpleNamespace(async_setup=None, ws_update_entity_options=None)
    assert recorder_config.core_entity_options(writable) == "writable"
    with patch.object(recorder_config, "_entity_options_module", return_value=None):
        assert recorder_config.core_entity_options() is None


@pytest.mark.usefixtures("prepared_hass")
def test_package_customize(tmp_path: Path) -> None:
    """Switched-off statistics end up as customize entries in the package."""
    block = recorder_config.build_block(["sensor.x"], {}, {}, ["sensor.b_rssi", "sensor.a_rssi"])
    assert block["customize"] == ["sensor.a_rssi", "sensor.b_rssi"]
    assert "statistics_off:sensor.a_rssi" in recorder_config.block_items(block)
    body = yaml.safe_load(recorder_config.render_package(block, None))
    assert body["recorder"] == {"exclude": {"entities": ["sensor.x"]}}
    assert body["homeassistant"]["customize"]["sensor.a_rssi"] == {"state_class": None}
    merged = yaml.safe_load(
        recorder_config.render_package({"customize": ["sensor.c"]}, "include_dir_merge_named")
    )
    assert "recorder" not in merged["storage_manager"]

    info = recorder_config.PackagesInfo(
        mode="include_dir_named", directory=tmp_path, file=tmp_path / "storage_manager.yaml"
    )
    recorder_config.write_package(info, block)
    assert recorder_config.read_package(info) == block
    (tmp_path / "storage_manager.yaml").write_text(
        "homeassistant:\n  customize:\n    sensor.y: {friendly_name: Y}\n    sensor.z: x\n"
    )
    assert recorder_config.read_package(info) == {}


@pytest.mark.usefixtures("prepared_hass")
@pytest.mark.parametrize(
    "stored",
    [
        {"excluded_entities": "sensor.a"},
        {"excluded_entities": ["sensor.a", 7, None, "not an id"]},
        ["sensor.a"],
    ],
)
async def test_gui_recorder_odd_files_give_only_entity_ids(
    hass: HomeAssistant, hass_storage, stored: object
) -> None:
    """A string is not a list of letters, and only entity ids count."""
    hass_storage["gui_recorder.data"] = {"version": 1, "key": "gui_recorder.data", "data": stored}
    entry = await _setup(hass)
    excluded = await entry.runtime_data.gui_recorder._excluded()
    assert excluded == (
        ["sensor.a"]
        if isinstance(stored, dict) and isinstance(stored["excluded_entities"], list)
        else []
    )
