"""Files that take space in the config folder."""

from __future__ import annotations

import errno
import os
from pathlib import Path
import time
from unittest.mock import patch

from homeassistant.core import HomeAssistant, ServiceCall
import pytest

from custom_components.storage_manager import files
from custom_components.storage_manager.const import DOMAIN

from .conftest import setup_entry
from .helpers import _ws


def test_folder_hogs_count_the_files_inside(tmp_path: Path) -> None:
    """A folder match says how many files it holds and how old the oldest is.

    The folder's own time moves with every file that comes or goes, so it
    would read as "just now" for a cache full of old files.
    """
    import os  # noqa: PLC0415

    tts = tmp_path / "tts"
    (tts / "sub").mkdir(parents=True)
    old = 1_700_000_000.0
    for i, name in enumerate(("a.mp3", "b.mp3", "sub/c.mp3")):
        (tts / name).write_bytes(b"x" * 10)
        os.utime(tts / name, (old + i, old + i))
    (tts / "link.mp3").symlink_to(tts / "a.mp3")  # not followed, not counted
    (tts / "loop").symlink_to(tts)
    hogs = {h["key"]: h for h in files.scan(str(tmp_path))["hogs"]}
    assert hogs["tts_cache"]["paths"] == ["tts"]
    assert hogs["tts_cache"]["count"] == 3
    assert hogs["tts_cache"]["oldest"] == old
    assert files._files(tts / "link.mp3") == (0, None)
    # several matches: all files together, the oldest of all
    for i, name in enumerate(("core.1", "core.2")):
        (tmp_path / name).write_bytes(b"\x7fELF")
        os.utime(tmp_path / name, (old + 100 - i * 50, old + 100 - i * 50))
    hogs = {h["key"]: h for h in files.scan(str(tmp_path))["hogs"]}
    assert hogs["core_dumps"]["count"] == 2
    assert hogs["core_dumps"]["oldest"] == old + 50


def test_scan_large_files_and_core_dumps(tmp_path: Path) -> None:
    """Large unknown files are listed, a core dump is a hog, small files are not."""
    big = tmp_path / "www" / "video.mp4"
    big.parent.mkdir()
    with big.open("wb") as fh:
        fh.truncate(files.LARGE_FILE_MIN + 1)
    (tmp_path / "core.123").write_bytes(b"\x7fELF" + b"d" * 6)
    # the user's own file with a matching name is never a dump
    (tmp_path / "core.1.yaml").write_text("homeassistant:\n  name: Home\n")
    (tmp_path / "core").mkdir()  # a directory called core is not a dump
    (tmp_path / ".storage").mkdir()
    with (tmp_path / ".storage" / "huge").open("wb") as fh:
        fh.truncate(files.LARGE_FILE_MIN + 1)
    (tmp_path / "small.txt").write_text("x")
    link = tmp_path / "link.mp4"
    link.symlink_to(big)
    result = files.scan(str(tmp_path))
    assert [f["path"] for f in result["large_files"]] == ["www/video.mp4"]
    hogs = {h["key"]: h for h in result["hogs"]}
    assert hogs["core_dumps"]["size_bytes"] == 10
    assert hogs["core_dumps"]["paths"] == ["core.123"]
    # how many and how old, for the panel's short line
    assert hogs["core_dumps"]["count"] == 1
    assert hogs["core_dumps"]["oldest"] == (tmp_path / "core.123").stat().st_mtime
    assert files._files(tmp_path / "missing") == (0, None)
    unreadable = tmp_path / "core.9"
    unreadable.write_bytes(b"\x7fELF")
    unreadable.chmod(0)
    try:
        assert files.is_core_dump(unreadable) is (os.geteuid() == 0)
    finally:
        unreadable.chmod(0o644)


def test_delete_contents_only_and_errors(tmp_path: Path) -> None:
    """Directories without remove_dir keep the folder; errors are logged."""
    logdir = tmp_path / "zigbee2mqtt" / "log"
    (logdir / "2026-11-01").mkdir(parents=True)
    (logdir / "2026-11-01" / "log.txt").write_bytes(b"l" * 20)
    (logdir / "loose.txt").write_bytes(b"l" * 5)
    freed = files._delete_paths(str(tmp_path), files.HOGS_BY_KEY["zigbee2mqtt_logs"])
    assert freed == 25
    assert logdir.exists() and not any(logdir.iterdir())

    (tmp_path / "home-assistant.log.1").write_bytes(b"x")
    with patch.object(Path, "unlink", side_effect=OSError("denied")):
        assert files._delete_paths(str(tmp_path), files.HOGS_BY_KEY["rotated_logs"]) == 0


def test_size_helpers(tmp_path: Path) -> None:
    """_size ignores symlinks and unreadable paths; _inside rejects the base."""
    target = tmp_path / "t.bin"
    target.write_bytes(b"1234")
    link = tmp_path / "l.bin"
    link.symlink_to(target)
    assert files._size(link) == 0
    assert files._size(tmp_path / "missing") == 0
    assert files._inside(tmp_path, tmp_path) is False
    assert files._inside(tmp_path, tmp_path.parent) is False
    with patch.object(Path, "stat", side_effect=OSError):
        assert files._size(target) == 0


async def test_clean_hog_via_action(prepared_hass: HomeAssistant) -> None:
    """The TTS cache is cleared through tts.clear_cache when available."""
    hass = prepared_hass
    tts_dir = Path(hass.config.config_dir) / "tts"
    tts_dir.mkdir()
    (tts_dir / "a.mp3").write_bytes(b"s" * 30)

    async def _clear(call: ServiceCall) -> None:
        for f in tts_dir.iterdir():
            f.unlink()

    hass.services.async_register("tts", "clear_cache", _clear)
    assert await files.async_clean_hog(hass, "tts_cache") == 30


async def test_clean_hog_without_action(prepared_hass: HomeAssistant) -> None:
    """Without the TTS integration the cache files are deleted directly."""
    tts_dir = Path(prepared_hass.config.config_dir) / "tts"
    tts_dir.mkdir()
    (tts_dir / "a.mp3").write_bytes(b"s" * 7)
    assert await files.async_clean_hog(prepared_hass, "tts_cache") == 7
    assert tts_dir.exists()


def test_core_dump_cleanup_keeps_own_files(tmp_path: Path) -> None:
    """The safe cleanup deletes the dump and leaves a file that only shares the name."""
    (tmp_path / "core.42").write_bytes(b"\x7fELF" + b"x" * 100)
    own = tmp_path / "core.1.yaml"
    own.write_text("sensor: []\n")
    freed = files._delete_paths(str(tmp_path), files.HOGS_BY_KEY["core_dumps"])
    assert freed == 104
    assert not (tmp_path / "core.42").exists()
    assert own.exists()


def test_files_scan_and_safety(tmp_path: Path) -> None:
    """Only catalogued paths inside the config dir are found."""
    (tmp_path / "home-assistant.log.1").write_bytes(b"a" * 100)
    build = tmp_path / "esphome" / ".esphome" / "build" / "dev"
    build.mkdir(parents=True)
    (build / "firmware.bin").write_bytes(b"b" * 300)
    (tmp_path / "home-assistant_v2.db.corrupt.2026").write_bytes(b"c" * 50)
    outside = tmp_path.parent / "outside_target"
    outside.mkdir(exist_ok=True)
    (outside / "keep.txt").write_text("keep")
    (tmp_path / "zigbee2mqtt").mkdir()
    (tmp_path / "zigbee2mqtt" / "log").symlink_to(outside)

    result = files.scan(str(tmp_path))
    hogs = {h["key"]: h for h in result["hogs"]}
    assert hogs["rotated_logs"]["size_bytes"] == 100
    assert hogs["esphome_build"]["size_bytes"] == 300
    assert hogs["corrupt_databases"]["safety"] == "review"
    assert "zigbee2mqtt_logs" not in hogs  # symlink is ignored
    assert hogs["rotated_logs"]["safety"] == "review"
    assert result["reclaimable_safe"] == 300

    freed = files._delete_paths(str(tmp_path), files.HOGS_BY_KEY["esphome_build"])
    assert freed == 300
    assert not (tmp_path / "esphome" / ".esphome" / "build").exists()
    assert (outside / "keep.txt").exists()


def test_scan_skips_known_and_internal(tmp_path: Path) -> None:
    """Large files in skipped folders, the database and hog paths are not listed."""
    for rel in ("backups/b.tar", "home-assistant_v2.db", "esphome/.esphome/build/n/fw.bin"):
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("wb") as fh:
            fh.truncate(files.LARGE_FILE_MIN + 1)
    assert files.scan(str(tmp_path))["large_files"] == []


def test_undo_files_are_not_offered() -> None:
    """Deleting them would take away Undo: they are pruned by age and size instead."""
    assert all("undo" not in h.key for h in files.HOG_DEFINITIONS)


def test_the_preview_says_how_many_matches_it_does_not_list(tmp_path) -> None:
    """Twenty names are listed; the count of all matches goes along for "and N more"."""
    for n in range(25):
        (tmp_path / f"home-assistant.log.{n}").write_text("x")
    hogs = {h["key"]: h for h in files.scan(str(tmp_path))["hogs"]}
    assert len(hogs["rotated_logs"]["paths"]) == 20
    assert hogs["rotated_logs"]["path_count"] == 25


def test_a_file_to_review_written_after_the_scan_stays(tmp_path: Path) -> None:
    """The confirmation showed the scan: a damaged database copy that came later was not shown.

    Before, the deletion matched the pattern again and took it too.
    """
    import os  # noqa: PLC0415
    import time  # noqa: PLC0415

    seen = tmp_path / "home-assistant_v2.db.corrupt.2026-01-01"
    seen.write_bytes(b"c" * 50)
    os.utime(seen, (time.time() - 3600, time.time() - 3600))
    scan = files.scan(str(tmp_path))
    later = tmp_path / "home-assistant_v2.db.corrupt.2026-01-02"
    later.write_bytes(b"c" * 70)
    os.utime(later, (scan["scanned_at"] + 5, scan["scanned_at"] + 5))
    hog = files.HOGS_BY_KEY["corrupt_databases"]
    assert files._delete_paths(str(tmp_path), hog, scan["scanned_at"]) == 50  # noqa: SLF001
    assert not seen.exists()
    assert later.exists()


def test_a_file_to_review_that_vanished_is_skipped(tmp_path: Path) -> None:
    """Gone between the match and the check: nothing to delete, no error."""
    from unittest.mock import patch  # noqa: PLC0415

    (tmp_path / "home-assistant_v2.db.corrupt.2026").write_bytes(b"c" * 50)
    hog = files.HOGS_BY_KEY["corrupt_databases"]
    # with its error number, as the system raises it: Python 3.13 looks at it
    gone = FileNotFoundError(errno.ENOENT, "gone")
    with patch.object(Path, "lstat", side_effect=gone):
        assert files._delete_paths(str(tmp_path), hog, 10**12) == 0  # noqa: SLF001


async def test_a_log_written_after_the_scan_the_person_saw_stays(
    prepared_hass: HomeAssistant, hass_ws_client
) -> None:
    """The panel sends the time of the scan it showed; a newer scan does not widen it.

    Before, the cleanup compared with the latest scan: a refresh between the
    dialog and the click let a log written after the dialog go as well.
    """
    hass = prepared_hass
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    base = Path(hass.config.config_dir)
    old = base / "home-assistant.log.1"
    old.write_text("old")
    seen = time.time() - 100
    os.utime(old, (seen - 100, seen - 100))
    new = base / "home-assistant.log.old"
    new.write_text("written after the dialog")
    os.utime(new, (seen + 50, seen + 50))
    coordinator.invalidate("files")
    await coordinator.async_refresh()  # the newer scan sees both
    client = await hass_ws_client(hass)
    msg = await _ws(
        client,
        {
            "type": f"{DOMAIN}/clean",
            "targets": ["files"],
            "hog_keys": ["rotated_logs"],
            "seen_at": seen,
            "skip_backup": True,
        },
    )
    assert msg["success"], msg
    assert not old.exists()
    assert new.exists()


def test_a_kept_category_does_not_count(tmp_path: Path) -> None:
    """Marked and out of the reclaimable sum; the cached scan stays as it was."""
    (tmp_path / "tts").mkdir()
    (tmp_path / "tts" / "a.mp3").write_bytes(b"s" * 30)
    (tmp_path / "core.42").write_bytes(b"\x7fELF" + b"x" * 6)
    scan = files.scan(str(tmp_path))
    result = files.with_kept(scan, ["tts_cache"])
    assert {h["key"]: h["kept"] for h in result["hogs"]} == {"tts_cache": True, "core_dumps": False}
    assert result["reclaimable_safe"] == 10
    assert scan["reclaimable_safe"] == 40
    assert files.with_kept(scan, [])["reclaimable_safe"] == 40
    # what is only listed for review is never recommended: nothing to keep
    assert "corrupt_databases" not in files.KEEPABLE


@pytest.mark.parametrize("linked", ["zigbee2mqtt/log", "zigbee2mqtt"])
def test_nothing_behind_a_link_is_deleted(tmp_path: Path, linked: str) -> None:
    """A folder that points out of the config folder, itself or through its parent, stays."""
    config, outside = tmp_path / "config", tmp_path / "outside"
    config.mkdir()
    logs = outside / Path("zigbee2mqtt/log").relative_to(linked)
    logs.mkdir(parents=True)
    (logs / "mine.txt").write_text("x" * 1000)
    link = config / linked
    link.parent.mkdir(exist_ok=True)
    link.symlink_to(outside, target_is_directory=True)
    hog = files.HOGS_BY_KEY["zigbee2mqtt_logs"]
    assert (config / "zigbee2mqtt/log/mine.txt").is_file()
    assert files.matches(str(config), hog.key) == []
    assert files._delete_paths(str(config), hog) == 0
    assert (logs / "mine.txt").is_file()


def test_a_link_inside_the_config_folder_is_not_followed(tmp_path: Path) -> None:
    """A link to another folder of the configuration: what it points to is not catalogued."""
    mine = tmp_path / "mine"
    mine.mkdir()
    (mine / "a.txt").write_text("x" * 1000)
    (tmp_path / "zigbee2mqtt").mkdir()
    (tmp_path / "zigbee2mqtt/log").symlink_to(mine, target_is_directory=True)
    assert files._delete_paths(str(tmp_path), files.HOGS_BY_KEY["zigbee2mqtt_logs"]) == 0
    assert (mine / "a.txt").is_file()
