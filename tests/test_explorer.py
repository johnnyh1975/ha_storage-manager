"""The folder explorer."""

from __future__ import annotations

import os
from pathlib import Path
import threading
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
import pytest

from custom_components.storage_manager import (
    explorer,
    folder_explorer,
)
from custom_components.storage_manager.const import DOMAIN

from .conftest import setup_entry
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("prepared_hass")


def _tree(base) -> None:
    (base / "a" / "deep").mkdir(parents=True)
    (base / "b").mkdir()
    (base / "a" / "deep" / "big.bin").write_bytes(b"x" * 5000)
    (base / "a" / "small.txt").write_bytes(b"x" * 100)
    (base / "b" / "mid.bin").write_bytes(b"x" * 2000)
    (base / "top.txt").write_bytes(b"x" * 10)
    os.link(base / "b" / "mid.bin", base / "b" / "mid_link.bin")
    os.symlink(base / "a", base / "loop")
    os.symlink(base / "top.txt", base / "file_link")


def _folders(base: Path, n: int) -> None:
    for i in range(n):
        folder = base / f"d{i:02d}" / "inner"
        folder.mkdir(parents=True)
        (folder / "f.bin").write_bytes(b"x" * (100 * (i + 1)))
    (base / "loose.txt").write_bytes(b"x" * 7)


def test_scan_and_browse(tmp_path) -> None:
    """Totals, hard links once, symlinks skipped, largest files and crumbs."""
    root = tmp_path / "root"
    root.mkdir()
    _tree(root)
    result = explorer.scan(str(root))
    top = explorer.browse(result, str(root))
    assert top["size"] == 5000 + 100 + 2000 + 10
    assert [c["name"] for c in top["children"]] == ["a", "b"]
    assert top["own"] == 10
    assert top["largest"][0] == {"path": "a/deep/big.bin", "size": 5000}
    sub = explorer.browse(result, str(root / "a" / "deep"))
    assert [c["name"] for c in sub["crumbs"]] == ["root", "a", "deep"]
    assert sub["largest"] == [{"path": "big.bin", "size": 5000}]
    with pytest.raises(KeyError):
        explorer.browse(result, str(root / "loop"))
    with patch.object(explorer, "CHILDREN_SHOWN", 1):
        assert explorer.browse(result, str(root))["rest"] == {"count": 1, "size": 2000}


def test_scan_limits(tmp_path) -> None:
    """A capped scan says so; unreadable folders are counted; few top files kept."""
    root = tmp_path / "root"
    root.mkdir()
    _tree(root)
    partial = explorer.scan(str(root), max_items=2)
    assert partial["partial"] is True
    real = os.scandir

    def scandir(path):
        if str(path).endswith("/b"):
            raise PermissionError(path)
        return real(path)

    with patch.object(explorer.os, "scandir", scandir), patch.object(explorer, "TOP_FILES", 1):
        result = explorer.scan(str(root))
    assert result["warnings"] == 1
    assert len(result["largest"]) == 1


def test_roots(tmp_path) -> None:
    """The config folder and the existing Supervisor folders."""
    media = tmp_path / "media"
    media.mkdir()
    with patch.object(explorer, "ROOT_CANDIDATES", (str(media), str(tmp_path / "none"))):
        assert explorer.roots(str(tmp_path / "config")) == [str(tmp_path / "config"), str(media)]


async def test_explorer_ws(hass: HomeAssistant, hass_ws_client) -> None:
    """Only allowed roots, only scanned folders."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    _tree(__import__("pathlib").Path(hass.config.config_dir))
    config = hass.config.config_dir
    client = await hass_ws_client(hass)
    msg = await _ws(client, {"type": f"{DOMAIN}/folder_roots"})
    assert msg["result"]["roots"][0] == {
        "path": config,
        "config": True,
        "custom": False,
        "scanned_at": None,
        "size": None,
    }
    msg = await _ws(client, {"type": f"{DOMAIN}/folder_browse", "root": config, "path": config})
    assert msg["error"]["message"] == "folder_not_scanned"
    msg = await _ws(client, {"type": f"{DOMAIN}/folder_scan", "root": "/etc"})
    assert msg["error"]["message"] == "folder_not_allowed"
    msg = await _ws(client, {"type": f"{DOMAIN}/folder_scan", "root": config})
    assert msg["success"], msg
    assert msg["result"]["path"] == config
    msg = await _ws(
        client, {"type": f"{DOMAIN}/folder_browse", "root": config, "path": f"{config}/a"}
    )
    assert msg["result"]["size"] == 5100
    msg = await _ws(client, {"type": f"{DOMAIN}/folder_browse", "root": config, "path": "/etc"})
    assert msg["error"]["message"] == "folder_unknown"
    msg = await _ws(client, {"type": f"{DOMAIN}/folder_roots"})
    assert msg["result"]["roots"][0]["size"] > 0
    coordinator.folders.scanning = config
    with pytest.raises(HomeAssistantError, match="running"):
        await coordinator.folders.async_scan(config)


def test_scan_reports_progress_and_stops_on_cancel(tmp_path, monkeypatch) -> None:
    """Progress comes every few entries; a set cancel flag ends with a partial result."""
    _folders(tmp_path, 6)
    monkeypatch.setattr(explorer, "PROGRESS_EVERY", 3)
    seen: list[int] = []
    full = explorer.scan(str(tmp_path), progress=seen.append)
    assert seen and seen == sorted(seen) and all(n % 3 == 0 for n in seen)
    assert full["cancelled"] is False and full["partial"] is False
    stop = threading.Event()
    stop.set()
    cut = explorer.scan(str(tmp_path), cancel=stop)
    assert cut["cancelled"] is True and cut["partial"] is True
    assert cut["items"] < full["items"]
    assert explorer.browse(cut, str(tmp_path))["cancelled"] is True


def test_compact_keeps_the_largest_folders_exact(tmp_path) -> None:
    """Folders left out are counted with their parent, so every size stays exact."""
    _folders(tmp_path, 6)
    result = explorer.scan(str(tmp_path))
    small = explorer.compact(result, max_dirs=5, max_largest=2)
    root = str(tmp_path)
    assert root in small["dirs"] and len(small["dirs"]) == 5
    assert len(small["largest"]) == 2 and small["compact"] is True
    top = explorer.browse(small, root)
    full_top = explorer.browse(result, root)
    assert top["size"] == full_top["size"]
    shown = sum(c["size"] for c in top["children"]) + top["rest"]["size"]
    assert shown + top["own"] == top["size"]
    assert [c["name"] for c in top["children"]] == ["d05", "d04"]
    assert top["rest"]["count"] == 4
    # every kept folder has its parent kept
    for path in small["dirs"]:
        if path != root:
            assert str(Path(path).parent) in small["dirs"]
    # compacting a compact result keeps the hidden counts
    again = explorer.compact(small, max_dirs=2)
    assert explorer.browse(again, root)["rest"]["count"] == 5


def test_custom_folders(tmp_path) -> None:
    """Valid folders from the options are added; system folders and links are not."""
    config = tmp_path / "config"
    config.mkdir()
    extra = tmp_path / "drive"
    extra.mkdir()
    link = tmp_path / "link"
    link.symlink_to(extra)
    assert explorer.invalid_folder(str(extra)) is None
    assert explorer.invalid_folder("relative/path") == "not_absolute"
    assert explorer.invalid_folder("/") == "system"
    assert explorer.invalid_folder("/proc/self") == "system"
    assert explorer.invalid_folder(str(link)) == "symlink"
    assert explorer.invalid_folder(str(tmp_path / "nope")) == "missing"
    # .. and // lead where the file system goes, not past the check
    assert explorer.invalid_folder(f"{tmp_path}{'/..' * 30}/proc") == "system"
    assert explorer.invalid_folder("//proc") == "system"
    assert explorer.invalid_folder(f"{extra}/..//drive") is None
    inner = extra / "inner"
    inner.mkdir()
    assert explorer.invalid_folder(f"{link}/inner") == "symlink", "a link in a parent folder"
    found = explorer.roots(str(config), [str(extra), str(link), "/proc", str(config)])
    assert found[0] == str(config)
    assert str(extra) in found and str(link) not in found and "/proc" not in found


async def test_folder_scans_survive_a_restart(hass: HomeAssistant, hass_ws_client) -> None:
    """A scan is kept compact across a reload; progress and cancel over the websocket."""
    entry = await setup_entry(hass)
    config = hass.config.config_dir
    _folders(Path(config), 3)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/folder_scan_cancel"})
    assert (await client.receive_json())["result"] == {"cancelled": False}
    await client.send_json({"id": 2, "type": f"{DOMAIN}/folder_scan", "root": config})
    msg = await client.receive_json()
    assert msg["success"], msg
    size = msg["result"]["size"]
    await hass.async_block_till_done()
    # no waiting for the delayed save: the unload writes the scans itself
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    roots = await coordinator.folders.async_roots()
    assert roots["roots"][0]["size"] == size and roots["roots"][0]["scanned_at"]
    assert roots["progress"] is None and roots["scanning"] is None
    kept = await coordinator.folders.async_browse(config, config)
    assert kept["size"] == size

    # a running scan reports progress and can be cancelled
    coordinator.folders.scanning = config
    coordinator.folders._progress = {"root": config, "items": 0, "started": 1.0}  # noqa: SLF001
    coordinator.folders._report(4000)  # noqa: SLF001
    assert (await coordinator.folders.async_roots())["progress"]["items"] == 4000
    assert coordinator.folders.cancel() == {"cancelled": True}
    coordinator.folders.scanning = None
    coordinator.folders._report(5)  # noqa: SLF001 - after the scan: ignored

    # closed (the unload): a scan ending afterwards saves nothing; reopened, it does
    folders = coordinator.folders
    await folders.async_close()
    with patch.object(folders._store, "async_delay_save") as save:  # noqa: SLF001
        folders._save()  # noqa: SLF001
        save.assert_not_called()
        folders.reopen()
        folders._save()  # noqa: SLF001
        save.assert_called_once()
    await folder_explorer.async_remove_store(hass)


async def test_options_take_extra_folders(hass: HomeAssistant, tmp_path) -> None:
    """The options flow checks the folders and stores them cleaned."""
    entry = await setup_entry(hass)
    drive = tmp_path / "drive"
    drive.mkdir()
    base = {
        "low_space_percent": 15,
        "forecast_warning_days": 14,
        "backup_rotation": False,
        "keep_daily": 7,
        "keep_weekly": 4,
        "keep_monthly": 6,
        "require_offsite": True,
        "update_interval": 15,
        "analysis_hour": 3,
    }
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**base, "extra_folders": ["/proc"]}
    )
    assert result["type"] == "form"
    assert result["errors"] == {"extra_folders": "folder_system"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**base, "extra_folders": [f"{drive}/", " ", f"{drive}"]}
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    assert entry.options["extra_folders"] == [str(drive)]
    roots = await entry.runtime_data.folders.async_roots()
    custom = [r for r in roots["roots"] if r["custom"]]
    assert [r["path"] for r in custom] == [str(drive)]


async def test_cancelled_scan_keeps_the_complete_one(hass: HomeAssistant, monkeypatch) -> None:
    """A cancelled scan is shown but doesn't replace the kept complete scan; removed folders go."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    config = hass.config.config_dir
    _folders(Path(config), 4)
    first = await coordinator.folders.async_scan(config)
    kept = coordinator.folders._kept[config]  # noqa: SLF001
    real = explorer.scan

    def _cancelled(root, **kwargs):
        stop = threading.Event()
        stop.set()
        monkeypatch.setattr(explorer, "PROGRESS_EVERY", 1)
        return real(root, progress=kwargs.get("progress"), cancel=stop)

    monkeypatch.setattr(explorer, "scan", _cancelled)
    cut = await coordinator.folders.async_scan(config)
    assert cut["cancelled"] is True
    assert coordinator.folders._kept[config] is kept  # noqa: SLF001
    assert first["size"] == kept["dirs"][config]["size"]
    with pytest.raises(HomeAssistantError, match="folder_not_allowed"):
        await coordinator.folders.async_browse("/etc", "/etc")
    # a scan of a folder that is no longer allowed is forgotten
    coordinator.folders._kept["/gone"] = kept  # noqa: SLF001
    await coordinator.folders.async_roots()
    assert "/gone" not in coordinator.folders._kept  # noqa: SLF001
