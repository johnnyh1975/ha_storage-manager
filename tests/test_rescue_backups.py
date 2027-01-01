"""Tests for bringing statistics back from a backup (rescue_backups.py)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Generator
import io
import json
from pathlib import Path
import shutil
import tarfile
from typing import Any
from unittest.mock import patch

from homeassistant.components.backup import DOMAIN as BACKUP_DOMAIN
from homeassistant.components.backup import (
    AgentBackup,
    BackupAgent,
    BackupNotFound,
)
from homeassistant.components.backup.const import DATA_MANAGER
from homeassistant.components.backup.util import EncryptedBackupStreamer, read_backup
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest

from custom_components.storage_manager import rescue, rescue_backups, rescue_sources, salvage

from .conftest import setup_entry
from .helpers import _ws
from .test_rescue import HOUR, METER, TEMP, _hours, _old_file, _today, _top
from .test_rescue_sources import _with_open_changes

pytestmark = pytest.mark.usefixtures("prepared_hass")

KEY = "ABCD-EFGH-1234"


@pytest.fixture
def folder(prepared_hass: HomeAssistant) -> Generator[Path]:
    path = Path(prepared_hass.config.path("backups"))
    shutil.rmtree(path, ignore_errors=True)
    path.mkdir()
    yield path
    shutil.rmtree(path)


@pytest.fixture
def aside(tmp_path: Path) -> Path:
    """Not in the configuration folder itself: files there are sources too."""
    path = tmp_path / "aside"
    path.mkdir()
    return path


def _add(tar: tarfile.TarFile, name: str, content: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(content)
    tar.addfile(info, io.BytesIO(content))


def _backup(
    target: Path,
    slug: str,
    *files: Path,
    date: float | None = None,
    inner: str = "homeassistant.tar.gz",
    **meta: Any,
) -> Path:
    """A backup as Home Assistant writes it, with ``files`` as its database."""
    part = io.BytesIO()
    with tarfile.open(fileobj=part, mode="w:gz" if inner.endswith("gz") else "w") as tar:
        _add(tar, "data/configuration.yaml", b"default_config:\n")
        for file in files:
            suffix = "-wal" if file.name.endswith("-wal") else ""
            _add(tar, f"data/home-assistant_v2.db{suffix}", file.read_bytes())
        _add(tar, "data/secrets.yaml", b"")
    when = _top() - 10 * 24 * HOUR if date is None else date
    described = {
        "slug": slug,
        "name": slug,
        "date": dt_util.utc_from_timestamp(when).isoformat(),
        "type": "partial",
        "folders": ["media"],
        "addons": [],
        "homeassistant": {"version": "2026.1.0", "exclude_database": not files},
        "protected": False,
        "compressed": True,
        **meta,
    }
    path = target / f"{slug}.tar"
    with tarfile.open(path, "w") as tar:
        _add(tar, "./backup.json", json.dumps(described).encode())
        _add(tar, inner, part.getvalue())
        _add(tar, "media.tar.gz", b"not read at all")
    return path


async def _encrypt(hass: HomeAssistant, path: Path, key: str) -> None:
    """Encrypt a backup with Home Assistant's own code."""

    async def opened() -> AsyncIterator[bytes]:
        async def chunks() -> AsyncIterator[bytes]:
            yield plain

        return chunks()

    plain = path.read_bytes()
    streamer = EncryptedBackupStreamer(hass, read_backup(path), opened, key)
    data = b"".join([chunk async for chunk in await streamer.open_stream()])
    await streamer.wait()
    path.write_bytes(data)


async def _start(hass: HomeAssistant) -> Any:
    assert await async_setup_component(hass, BACKUP_DOMAIN, {})
    await hass.async_block_till_done()
    coordinator = (await setup_entry(hass)).runtime_data
    await _today(hass)
    return coordinator


def _nothing_left(hass: HomeAssistant) -> None:
    assert not list(rescue.work_dir(hass.config.config_dir).glob("*"))


@pytest.mark.parametrize("inner", ["homeassistant.tar.gz", "homeassistant.tar"])
async def test_from_a_backup(
    hass: HomeAssistant, hass_ws_client: Any, folder: Path, aside: Path, inner: str
) -> None:
    """The hours come out of a backup, its open changes too, and the backup stays as it is."""
    old = aside / "old.db"
    _with_open_changes(old, 100, 30)
    path = _backup(folder, "before", old, aside / "old.db-wal", inner=inner)
    _backup(folder, "settings")
    _backup(folder, "later", old, date=_top())
    _backup(folder, "other", old, extra={"instance_id": "another one"})
    was = path.read_bytes()
    coordinator = await _start(hass)
    client = await hass_ws_client(hass)
    plain = await _ws(client, {"type": "storage_manager/rescue_sources"})
    assert plain["result"]["sources"] == [], "the locations are only asked for the choice"
    listed = await _ws(client, {"type": "storage_manager/rescue_sources", "backups": True})
    sources = listed["result"]["sources"]
    assert [(s["name"], s["short"], s["locked"]) for s in sources] == [
        ("backup:before", 9, False),
        ("backup:later", None, False),
    ]
    assert sources[0]["place"] == "backup.local"
    preview = await coordinator.rescue.async_preview("backup:before")
    assert preview["hours"] == 200
    assert preview["missing_days"] == 9
    result = await coordinator.rescue.async_bring(preview["id"])
    assert len(await _hours(hass, METER)) == len(await _hours(hass, TEMP)) == 105
    assert (await coordinator.undo.async_undo(result["undo"]["id"]))["removed"] == 200
    assert path.read_bytes() == was
    _nothing_left(hass)


async def test_an_encrypted_backup(hass: HomeAssistant, folder: Path, aside: Path) -> None:
    """Home Assistant's own key first; else the one typed, which is not kept."""
    _old_file(aside / "old.db", 100)
    path = _backup(folder, "locked", aside / "old.db")
    await _encrypt(hass, path, KEY)
    coordinator = await _start(hass)
    config = hass.data[DATA_MANAGER].config.data.create_backup
    name = "backup:locked"
    found = (await coordinator.rescue.async_sources(backups=True))["sources"]
    assert [s["locked"] for s in found] == [True]
    with pytest.raises(HomeAssistantError, match="rescue_key_needed"):
        await coordinator.rescue.async_preview(name)
    with pytest.raises(HomeAssistantError, match="rescue_key_wrong"):
        await coordinator.rescue.async_preview(name, "nope")
    _nothing_left(hass)
    assert (await coordinator.rescue.async_preview(name, KEY))["hours"] == 200
    assert KEY not in str(coordinator.rescue._scan)
    await coordinator.rescue.async_forget()
    with patch.object(config, "password", KEY):
        assert (await coordinator.rescue.async_preview(name))["hours"] == 200


class _Away(BackupAgent):
    """A location elsewhere, which sends what ``send`` yields."""

    domain = "test"
    name = unique_id = "nas"

    def __init__(self, backup: AgentBackup, send: Any) -> None:
        self._backup, self._send = backup, send

    async def async_download_backup(self, backup_id: str, **kwargs: Any) -> AsyncIterator[bytes]:
        return self._send()

    async def async_upload_backup(self, **kwargs: Any) -> None: ...

    async def async_delete_backup(self, backup_id: str, **kwargs: Any) -> None: ...

    async def async_list_backups(self, **kwargs: Any) -> list[AgentBackup]:
        return [self._backup]

    async def async_get_backup(self, backup_id: str, **kwargs: Any) -> AgentBackup:
        if backup_id != self._backup.backup_id:
            raise BackupNotFound
        return self._backup


async def test_a_backup_elsewhere(hass: HomeAssistant, folder: Path, aside: Path) -> None:
    """It is fetched; a location that fails, hangs or sends half of it is said."""
    _old_file(aside / "old.db", 100)
    path = _backup(aside, "away", aside / "old.db")
    data = path.read_bytes()
    waiting = asyncio.Event()

    async def whole() -> AsyncIterator[bytes]:
        for i in range(0, len(data), 5000):
            yield data[i : i + 5000]

    async def half() -> AsyncIterator[bytes]:
        yield data[: len(data) // 3]

    async def fails() -> AsyncIterator[bytes]:
        yield data[:5000]
        raise TimeoutError

    async def hangs() -> AsyncIterator[bytes]:
        yield data[:5000]
        waiting.set()
        await asyncio.Event().wait()

    coordinator = await _start(hass)
    agents = hass.data[DATA_MANAGER].backup_agents
    agent = agents["test.nas"] = _Away(read_backup(path), whole)
    name = "backup:away"
    for send, reason in ((half, "backup_damaged"), (fails, "backup_unreachable")):
        agent._send = send
        with pytest.raises(HomeAssistantError, match=f"rescue_{reason}"):
            await coordinator.rescue.async_preview(name)
        _nothing_left(hass)
    agent._send = hangs
    reading = hass.async_create_task(coordinator.rescue.async_preview(name))
    await waiting.wait()
    assert coordinator.rescue.status()["step"] == "fetch"
    await asyncio.wait_for(coordinator.rescue.async_stop_reading(), 20)
    with pytest.raises(HomeAssistantError, match="rescue_stopped"):
        await reading
    _nothing_left(hass)
    agent._send = whole
    assert (await coordinator.rescue.async_preview(name))["hours"] == 200


async def test_what_a_backup_may_lack(hass: HomeAssistant, folder: Path, aside: Path) -> None:
    """No database in it, no room for it, or the backup is gone."""
    _old_file(aside / "old.db", 100)
    empty = _backup(folder, "empty", homeassistant={"version": "2026.1.0"})
    _backup(folder, "full", aside / "old.db")
    coordinator = await _start(hass)
    with pytest.raises(HomeAssistantError, match="rescue_no_database"):
        await coordinator.rescue.async_preview("backup:empty")
    usage = shutil.disk_usage(folder)._replace(free=1000)
    with (
        patch.object(rescue_backups.shutil, "disk_usage", return_value=usage),
        pytest.raises(HomeAssistantError, match="rescue_no_space"),
    ):
        await coordinator.rescue.async_preview("backup:full")
    _nothing_left(hass)
    source = (await coordinator.rescue.async_sources(backups=True))["sources"][0]
    empty.unlink()
    (folder / "full.tar").unlink()
    for place in ("backup.local", "test.gone"):
        fetch = rescue_backups.Fetch(
            hass, {**source, "place": place}, coordinator.rescue._stop, lambda share: None
        )
        with pytest.raises(salvage.SalvageError) as err:
            await fetch.async_run(aside / "x.db", None, 0)
        assert err.value.reason == "gone"
    with pytest.raises(HomeAssistantError, match="rescue_gone"):
        await coordinator.rescue.async_preview("backup:full")


async def test_without_the_backup_integration(hass: HomeAssistant) -> None:
    """The files are still there to choose from."""
    with patch.object(rescue_backups.backups, "backup_manager", return_value=None):
        assert await rescue_backups.async_find(hass, None) == []


def test_damaged_changes_beside_a_copy(tmp_path: Path) -> None:
    """What the file itself holds is still read."""
    path = tmp_path / "x.db"
    _with_open_changes(path, 20, 5)
    path.write_bytes(b"no database" * 1000)
    assert not rescue_sources.settle(path)
    assert not rescue_sources.log_target(path).exists()
    assert rescue_sources.settle(path)
