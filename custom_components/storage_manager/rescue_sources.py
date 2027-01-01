"""Where statistics can be brought back from: database files next to the one in use.

Home Assistant puts a damaged database aside and starts an empty one. People
also keep older databases: from before a move to another server, or taken out of
a backup by hand. Any SQLite file in the configuration folder that holds
long-term statistics counts, except the one in use. Looking writes nothing.
"""

from __future__ import annotations

from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import threading
from typing import NotRequired, TypedDict

from homeassistant.util import dt as dt_util

from . import files, salvage

HOG = "corrupt_databases"
MARKER = ".corrupt."
MAGIC = b"SQLite format 3\0"
# written next to a database, never one by themselves
BESIDE = ("-wal", "-shm", "-journal")
# without an index the newest hours are looked for among the rows written last;
# some of those can be older ones brought back, so more than one is looked at
NEWEST_ROWS = 2000
# the hours that were read take at most about a quarter of the database
WORK_SHARE = 4
CHUNK = 8 * 1024 * 1024
DAY = 86400


class Source(TypedDict):
    """A file statistics can come from."""

    # corrupt: put aside by Home Assistant; file: any other database; backup;
    # influx: our copy in InfluxDB (rescue_influx.py)
    kind: str
    name: str
    size: int
    # when the damage happened, or the file was last written
    at: float
    # the newest hour in it; None: cannot be told before it was read
    until: float | None
    # days missing between its end and the first hour of now; None: unknown
    short: int | None
    # room on the disk reading it takes for a while; 0: not known yet
    need: int
    # of a backup: the location it is read from, and whether it needs a key
    place: NotRequired[str]
    locked: NotRequired[bool]


class Sources(TypedDict):
    """Everything the choice shows."""

    sources: list[Source]
    # the first hour there is now
    begins: float | None
    free: int
    # InfluxDB is connected and did not answer
    influx_away: bool


def _in_use(db_url: str) -> Path | None:
    """The file of the database in use; None: it is on a server."""
    prefix = "sqlite:///"
    if not db_url.startswith(prefix):
        return None
    return Path(db_url.removeprefix(prefix).partition("?")[0])


def log_of(path: Path) -> Path | None:
    """The file with changes SQLite had not written into ``path`` yet."""
    log = path.with_name(f"{path.name}-wal")
    try:
        found = os.lstat(log)
    except OSError:
        return None
    return log if stat.S_ISREG(found.st_mode) and found.st_size else None


def _newest(path: Path) -> float | None:
    """The newest hour of a file that SQLite can read."""
    queries: tuple[tuple[str, tuple[int, ...]], ...] = (
        # by the index on it, in an instant
        ("SELECT MAX(start_ts) FROM statistics INDEXED BY ix_statistics_start_ts", ()),
        # a file without that index, or with a broken one: the rows written last
        (
            "SELECT MAX(start_ts) FROM "
            "(SELECT start_ts FROM statistics ORDER BY id DESC LIMIT ?) AS newest",
            (NEWEST_ROWS,),
        ),
    )
    for query, values in queries:
        try:
            with closing(salvage.connect(path)) as conn:
                value = conn.execute(query, values).fetchone()[0]
        except sqlite3.Error:
            continue
        return float(value) if isinstance(value, int | float) else None
    return None


def _has_statistics(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            if handle.read(len(MAGIC)) != MAGIC:
                return False
        with closing(salvage.connect(path)) as conn:
            found = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' "
                "AND name IN ('statistics', 'statistics_meta')"
            ).fetchone()[0]
    except (OSError, sqlite3.Error):
        return False
    return bool(found == 2)


def _damaged_at(name: str) -> float | None:
    """When Home Assistant put a file aside, by its name."""
    try:
        when = dt_util.parse_datetime(name.partition(MARKER)[2])
    except ValueError:  # looks like a date, but is none
        return None
    return dt_util.as_utc(when).timestamp() if when is not None else None


def _source(kind: str, path: Path, info: os.stat_result) -> Source:
    at = _damaged_at(path.name) if kind == "corrupt" else None
    need = info.st_size // WORK_SHARE
    if kind == "file" and (log := log_of(path)) is not None:
        need += info.st_size + log.stat().st_size
    return {
        "kind": kind,
        "name": path.name,
        "size": info.st_size,
        "at": info.st_mtime if at is None else at,
        "until": _newest(path),
        "short": None,
        "need": need,
    }


def find(config_dir: str, db_url: str) -> list[Source]:
    """The files there are, without those of now (blocking)."""
    used = _in_use(db_url)
    corrupt = {path.name for path in files.matches(config_dir, HOG)}
    found: list[Source] = []
    try:
        entries = list(os.scandir(config_dir))
    except OSError:
        return []
    for entry in entries:
        path = Path(entry.path)
        try:
            if not entry.is_file(follow_symlinks=False) or entry.name.endswith(BESIDE):
                continue
            info = entry.stat(follow_symlinks=False)
            if entry.name in corrupt:
                found.append(_source("corrupt", path, info))
            elif (
                used is None or not used.exists() or not os.path.samestat(info, used.stat())
            ) and _has_statistics(path):
                found.append(_source("file", path, info))
        except OSError:
            continue
    return found


def ranked(found: list[Source], begins: float | None) -> list[Source]:
    """The one that reaches closest to the hours of now first."""
    for source in found:
        if begins is not None and source["until"] is not None:
            source["short"] = max(int((begins - source["until"]) // DAY), 0)

    def rank(source: Source) -> tuple[int, float]:
        # what connects, then what ends before it, then what cannot be told, by its date
        if source["until"] is None:
            return (0 if source["kind"] == "corrupt" else 2), -source["at"]
        return (1 if source["short"] else 0), -source["until"]

    return sorted(found, key=rank)


def prepare(
    path: Path, work: Path, stop: threading.Event | None = None, keep_free: int = 0
) -> Path:
    """What to read instead of ``path``: a copy with its open changes written in (blocking).

    Only a file with a ``-wal`` beside it needs one: reading the file alone
    would miss its newest hours without a word, and writing them into it would
    change a file that is not ours.
    """
    log = log_of(path)
    if log is None:
        return path
    copy = work.with_name(f"{work.stem}-source.db")
    try:
        work.parent.mkdir(parents=True, exist_ok=True)
        for source, target in ((path, copy), (log, log_target(copy))):
            with source.open("rb") as read, target.open("wb") as write:
                while chunk := read.read(CHUNK):
                    if stop is not None and stop.is_set():
                        raise salvage.SalvageError("stopped")
                    if shutil.disk_usage(work.parent).free < keep_free + len(chunk):
                        raise salvage.SalvageError("no_space")
                    write.write(chunk)
    except salvage.SalvageError:
        drop(copy)
        raise
    except OSError as err:
        drop(copy)
        raise salvage.SalvageError("unreadable", str(err)) from err
    if not settle(copy):
        drop(copy)
        return path
    return copy


def settle(copy: Path) -> bool:
    """Write the open changes beside ``copy`` into it; not when they are damaged."""
    if log_of(copy) is None:
        return True
    try:
        with closing(sqlite3.connect(copy)) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except sqlite3.Error:
        # what the file itself holds can still be read
        log_target(copy).unlink(missing_ok=True)
        return False
    return True


def log_target(copy: Path) -> Path:
    """Where SQLite looks for the open changes of ``copy``."""
    return copy.with_name(f"{copy.name}-wal")


def drop(copy: Path) -> None:
    """Delete a copy made by ``prepare``, with what SQLite put next to it."""
    for beside in ("", *BESIDE):
        copy.with_name(f"{copy.name}{beside}").unlink(missing_ok=True)
