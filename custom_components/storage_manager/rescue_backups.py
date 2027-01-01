"""The database out of a backup, for bringing statistics back (rescue.py).

Home Assistant knows its backups and where they are, can open an encrypted one
and fetches those of other places. Only the database is taken out of the
stream, so a backup with films in it needs no more room than the database.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Coroutine
import logging
from pathlib import Path, PurePath
import shutil
import tarfile
import threading
from typing import IO, TYPE_CHECKING, Any, cast
import zlib

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from homeassistant.util.async_iterator import Abort, AsyncIteratorReader

from . import backups, rescue_sources, salvage

if TYPE_CHECKING:
    from homeassistant.components.backup import AgentBackup

_LOGGER = logging.getLogger(__name__)

# what a backup is called among the sources, in front of its id
PREFIX = "backup:"
CHUNK = 1024 * 1024
HOUR = 3600
# Home Assistant's own folder in a backup, and the database in it
INNER = ("homeassistant.tar.gz", "homeassistant.tar")
DATABASE = "home-assistant_v2.db"


async def async_find(hass: HomeAssistant, begins: float | None) -> list[rescue_sources.Source]:
    """The backups of this installation that hold the history."""
    manager = backups.backup_manager(hass)
    if manager is None:
        return []
    known, _errors = await manager.async_get_backups()
    own = await backups.async_own(hass)
    local = backups.local_agent_ids(manager)
    found: list[rescue_sources.Source] = []
    for backup in known.values():
        when = dt_util.parse_datetime(backup.date)
        if when is None or not backup.agents or not backup.database_included or not own(backup):
            continue
        at = dt_util.as_utc(when).timestamp()
        # the nearest place, and there is less to do without a key
        agent = min(
            backup.agents, key=lambda a: (a not in local, bool(backup.agents[a].protected), a)
        )
        found.append(
            {
                "kind": "backup",
                "name": f"{PREFIX}{backup.backup_id}",
                "size": int(backup.agents[agent].size),
                "at": at,
                # one made after the hours of now began holds those, not the lost ones
                "until": at if begins is None or at <= begins + HOUR else None,
                "short": None,
                # how large the database in it is shows only once it is open
                "need": 0,
                "place": agent,
                "locked": bool(backup.agents[agent].protected),
            }
        )
    return found


class Fetch:
    """Takes the database out of one backup."""

    def __init__(
        self,
        hass: HomeAssistant,
        source: rescue_sources.Source,
        stop: threading.Event,
        done: Callable[[float], None],
    ) -> None:
        self._hass = hass
        self._source = source
        self._stop = stop
        self._done = done
        self._reader: AsyncIteratorReader | None = None

    def abort(self) -> None:
        """End a wait for data that does not come."""
        if self._reader is not None:
            self._reader.abort()

    async def async_run(self, target: Path, key: str | None, keep_free: int) -> None:
        """Write the database to ``target``; raises SalvageError with the reason."""
        from homeassistant.components.backup import (  # noqa: PLC0415 - optional integration
            BackupNotFound,
        )
        from homeassistant.components.backup.util import (  # noqa: PLC0415
            DecryptedBackupStreamer,
        )

        manager = backups.backup_manager(self._hass)
        backup_id = self._source["name"].removeprefix(PREFIX)
        agent_id = self._source.get("place", "")
        if manager is None or (agent := manager.backup_agents.get(agent_id)) is None:
            raise salvage.SalvageError("gone")
        streamer: DecryptedBackupStreamer | None = None
        try:
            backup: AgentBackup | None = await agent.async_get_backup(backup_id)
            if backup is None:
                raise salvage.SalvageError("gone")

            async def opened() -> AsyncIterator[bytes]:
                if agent_id in manager.local_backup_agents:
                    path = manager.local_backup_agents[agent_id].get_backup_path(backup_id)
                    return _chunks(self._hass, path)
                return cast(AsyncIterator[bytes], await agent.async_download_backup(backup_id))

            opener: Callable[[], Coroutine[Any, Any, AsyncIterator[bytes]]] = opened
            if backup.protected:
                fits = await self._async_key(manager, backup_id, agent_id, key)
                streamer = DecryptedBackupStreamer(self._hass, backup, opened, fits)
                opener = streamer.open_stream
            self._reader = AsyncIteratorReader(self._hass.loop, await opener())
            await self._hass.async_add_executor_job(
                self._extract, self._reader, backup.size, target, keep_free
            )
        except BackupNotFound as err:
            raise salvage.SalvageError("gone") from err
        except salvage.SalvageError:
            raise
        except (HomeAssistantError, OSError, TimeoutError) as err:
            # a place that cannot be reached; its error can hold addresses
            _LOGGER.debug("Backup at %s could not be read: %s", agent_id, err)
            raise salvage.SalvageError("backup_unreachable", type(err).__name__) from err
        finally:
            self.abort()
            if streamer is not None:
                await streamer.wait()

    async def _async_key(
        self, manager: Any, backup_id: str, agent_id: str, given: str | None
    ) -> str:
        """The key that opens it: the one Home Assistant has, or the one typed."""
        from homeassistant.components.backup import (  # noqa: PLC0415 - optional integration
            IncorrectPasswordError,
        )
        from homeassistant.components.backup.manager import (  # noqa: PLC0415
            DecryptOnDowloadNotSupported,
        )

        own = manager.config.data.create_backup.password
        for key in dict.fromkeys(k for k in (given, own) if k):
            try:
                await manager.async_can_decrypt_on_download(
                    backup_id, agent_id=agent_id, password=key
                )
            except IncorrectPasswordError:
                continue
            except DecryptOnDowloadNotSupported as err:
                raise salvage.SalvageError("backup_old") from err
            return key
        raise salvage.SalvageError("key_wrong" if given else "key_needed")

    # ---- in a thread -----------------------------------------------------

    def _extract(
        self, reader: AsyncIteratorReader, size: int, target: Path, keep_free: int
    ) -> None:
        """Walk through the stream up to the end of Home Assistant's part (blocking)."""
        source = _Counted(reader, size, self._stop, self._done)
        target.parent.mkdir(parents=True, exist_ok=True)
        found = False
        try:
            with tarfile.open(fileobj=cast(IO[bytes], source), mode="r|", bufsize=CHUNK) as outer:
                for part in outer:
                    if PurePath(part.name).name not in INNER:
                        continue
                    inner = outer.extractfile(part)
                    if inner is not None:
                        found = self._take(inner, target, keep_free)
                    break
        except (tarfile.TarError, zlib.error, EOFError, Abort) as err:
            rescue_sources.drop(target)
            # an aborted stream looks like a broken one
            reason = "stopped" if self._stop.is_set() else "backup_damaged"
            raise salvage.SalvageError(reason, str(err)) from err
        except BaseException:
            rescue_sources.drop(target)
            raise
        if not found:
            rescue_sources.drop(target)
            raise salvage.SalvageError("no_database")
        rescue_sources.settle(target)

    def _take(self, inner: IO[bytes], target: Path, keep_free: int) -> bool:
        """The database, and changes it had not taken in yet."""
        found = False
        wanted = {
            PurePath("data", DATABASE): target,
            PurePath("data", f"{DATABASE}-wal"): rescue_sources.log_target(target),
        }
        with tarfile.open(fileobj=inner, mode="r|*", bufsize=CHUNK) as part:
            for member in part:
                place = wanted.get(PurePath(member.name))
                content = part.extractfile(member) if place is not None else None
                if place is None or content is None:
                    continue
                # known before the first byte: better refused now than half way
                room = member.size + member.size // rescue_sources.WORK_SHARE
                if shutil.disk_usage(target.parent).free < keep_free + room:
                    raise salvage.SalvageError("no_space")
                with place.open("wb") as write:
                    shutil.copyfileobj(content, write, CHUNK)
                found = found or place == target
        return found


class _Counted:
    """The stream, with how much of it went by, and an end when told to stop."""

    def __init__(
        self,
        reader: AsyncIteratorReader,
        size: int,
        stop: threading.Event,
        done: Callable[[float], None],
    ) -> None:
        self._reader = reader
        self._size = size
        self._stop = stop
        self._done = done
        self._read = 0

    def read(self, n: int = -1) -> bytes:
        if self._stop.is_set():
            raise salvage.SalvageError("stopped")
        data = self._reader.read(n)
        self._read += len(data)
        if self._size:
            self._done(min(self._read / self._size, 1.0))
        return data


async def _chunks(hass: HomeAssistant, path: Path) -> AsyncIterator[bytes]:
    """A file of this machine as the stream another place would send."""
    handle = await hass.async_add_executor_job(path.open, "rb")
    try:
        while chunk := await hass.async_add_executor_job(handle.read, CHUNK):
            yield chunk
    finally:
        handle.close()
