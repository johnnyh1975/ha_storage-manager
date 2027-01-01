"""The safety chain: room, backups and the integrity check before a deletion."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.storage_manager import (
    database,
    safety,
)
from custom_components.storage_manager import database as database_mod
from custom_components.storage_manager import safety as safety_mod
from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.store import ManagerStore

from .conftest import setup_entry

pytestmark = pytest.mark.usefixtures("prepared_hass")


MB = 1024**2


def _make_db(path: Path, *, rows: int = 4000, incremental: bool = False) -> Path:
    conn = sqlite3.connect(path)
    if incremental:
        conn.execute("PRAGMA auto_vacuum=INCREMENTAL")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("create table s(id integer primary key, v text)")
    conn.executemany("insert into s(v) values(?)", (("x" * 1000,) for _ in range(rows)))
    conn.commit()
    conn.execute(f"delete from s where id < {rows * 3 // 4}")
    conn.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    return path


HERE = "this installation"


@pytest.fixture(autouse=True)
def installation() -> Any:
    """The id Home Assistant writes into the backups of this installation."""
    found = SimpleNamespace(async_get=AsyncMock(return_value=HERE))
    with patch.object(safety.backup_mod, "instance_id", found):
        yield


def _backup(
    backup_id: str,
    *,
    age: timedelta = timedelta(minutes=5),
    database: bool = True,
    agents: tuple[str, ...] = ("backup.local",),
    failed: tuple[str, ...] = (),
    meta: dict[str, Any] | None = None,
    name: str | None = None,
) -> Any:
    return SimpleNamespace(
        backup_id=backup_id,
        name=name or f"Backup {backup_id}",
        date=(dt_util.utcnow() - age).isoformat(),
        database_included=database,
        homeassistant_included=True,
        agents={a: SimpleNamespace(size=1, protected=False) for a in agents},
        failed_agent_ids=list(failed),
        extra_metadata={"instance_id": HERE, **(meta or {})},
    )


class _Manager:
    def __init__(
        self,
        backups: list[Any],
        *,
        agents: tuple[str, ...] = ("backup.local", "cloud.x"),
        configured: tuple[str, ...] = ("cloud.x",),
        create: Any = None,
    ) -> None:
        self.backups = {b.backup_id: b for b in backups}
        self.backup_agents = dict.fromkeys(agents)
        self.local_backup_agents = {a: None for a in agents if a.endswith("local")}
        self.config = SimpleNamespace(
            data=SimpleNamespace(
                create_backup=SimpleNamespace(agent_ids=list(configured), password="pw")
            )
        )
        self.created: list[dict[str, Any]] = []
        self._create = create

    async def async_get_backups(self) -> tuple[dict[str, Any], dict[str, Any]]:
        return self.backups, {}

    async def async_create_backup(self, **kwargs: Any) -> Any:
        self.created.append(kwargs)
        if self._create is not None:
            return self._create(self, kwargs)
        backup = _backup(
            "new",
            age=timedelta(0),
            agents=tuple(kwargs["agent_ids"]),
            meta=kwargs["extra_metadata"],
        )
        self.backups[backup.backup_id] = backup
        return SimpleNamespace(backup_job_id="job")


def test_space_needed() -> None:
    """Work space follows the deletion, capped at half the data, at least 512 MB."""
    assert safety.work_space(4000 * MB, 10 * MB) == safety.MIN_FREE
    assert safety.work_space(4000 * MB, 600 * MB) == 1800 * MB
    assert safety.work_space(4000 * MB, 5000 * MB) == 2000 * MB
    assert (
        safety.space_needed(live_bytes=4000 * MB, delete_bytes=10 * MB, backup_bytes=3000 * MB)
        == safety.MIN_FREE + 3000 * MB
    )


async def test_backup_size(hass: HomeAssistant) -> None:
    """A new backup is expected as large as the newest one with the database."""
    with patch.object(safety.backup_mod, "backup_manager", return_value=None):
        assert await safety.async_backup_size(hass, 123) == (123, "file")
    manager = _Manager(
        [_backup("old", age=timedelta(days=3)), _backup("new"), _backup("nodb", database=False)]
    )
    manager.backups["old"].agents["backup.local"].size = 500
    manager.backups["new"].agents["backup.local"].size = 1000
    with patch.object(safety.backup_mod, "backup_manager", return_value=manager):
        assert await safety.async_backup_size(hass, 123) == (1100, "previous")
    empty = _Manager([_backup("zero")])
    empty.backups["zero"].agents["backup.local"].size = 0
    with patch.object(safety.backup_mod, "backup_manager", return_value=empty):
        assert await safety.async_backup_size(hass, 123) == (123, "file")


def test_integrity_check_results(tmp_path: Path) -> None:
    """ok, damaged, timed out and unreadable files are told apart."""
    good = _make_db(tmp_path / "good.db", rows=3000)
    assert safety.integrity_check(good) == {"result": "ok", "details": []}
    assert safety.integrity_check(good, timeout=-1)["result"] == safety.RESULT_TIMEOUT
    # too large for the full check in time: SQLite's quick check decides
    real = safety._pragma

    def slow_full(path: Path, pragma: str, timeout: float) -> dict[str, Any]:
        if pragma == "integrity_check":
            return {"result": safety.RESULT_TIMEOUT, "details": []}
        return real(path, pragma, timeout)

    with patch.object(safety, "_pragma", slow_full):
        assert safety.integrity_check(good) == {"result": "ok", "details": [], "quick": True}
    assert safety.integrity_check(tmp_path / "missing.db")["result"] == safety.RESULT_ERROR

    bad = tmp_path / "bad.db"
    raw = bytearray(good.read_bytes())
    for offset in range(4096 * 3, len(raw) - 4096, 4096 * 2):
        raw[offset : offset + 200] = b"\xff" * 200
    bad.write_bytes(bytes(raw))
    result = safety.integrity_check(bad)
    assert result["result"] == safety.RESULT_CORRUPT
    assert result["details"]

    junk = tmp_path / "junk.db"
    junk.write_bytes(b"x" * 8192)
    assert safety.integrity_check(junk)["result"] == safety.RESULT_CORRUPT


def test_integrity_check_other_errors(tmp_path: Path) -> None:
    """An operational error that is not an interrupt is reported as error."""
    good = _make_db(tmp_path / "g.db", rows=10)

    class _Conn:
        def set_progress_handler(self, *args: Any) -> None:
            return None

        def execute(self, sql: str) -> Any:
            raise sqlite3.OperationalError("database is locked")

        def close(self) -> None:
            return None

    with patch.object(safety.sqlite3, "connect", return_value=_Conn()):
        assert safety.integrity_check(good)["result"] == safety.RESULT_ERROR


async def test_integrity_cache(hass: HomeAssistant, tmp_path: Path) -> None:
    """A clean result is reused for three days unless forced."""
    store = ManagerStore(hass)
    assert (await safety.async_integrity(hass, None, store))["result"] == "unsupported"
    db = _make_db(tmp_path / "c.db", rows=10)
    first = await safety.async_integrity(hass, db, store)
    assert first["result"] == "ok" and first["cached"] is False
    second = await safety.async_integrity(hass, db, store)
    assert second["cached"] is True
    forced = await safety.async_integrity(hass, db, store, force=True)
    assert forced["cached"] is False
    assert not safety.integrity_fresh(None, 0)
    assert not safety.integrity_fresh({"result": "ok", "at": 0}, safety.INTEGRITY_MAX_AGE + 1)
    assert not safety.integrity_fresh({"result": "corrupt", "at": 0}, 1)


def test_backup_targets() -> None:
    """Automatic-backup locations first (with password), else the local agent."""
    manager = _Manager([])
    assert safety.backup_targets(manager) == (["cloud.x"], "pw")
    manager = _Manager([], configured=("gone.agent",))
    assert safety.backup_targets(manager) == (["backup.local"], None)
    manager = _Manager([], agents=("hassio.local",), configured=())
    manager.local_backup_agents = {}
    assert safety.backup_targets(manager) == (["hassio.local"], None)
    assert safety.backup_targets(SimpleNamespace()) == ([], None)


async def test_recent_backup(hass: HomeAssistant) -> None:
    """Only a recent backup with the database on a working location counts."""
    with patch.object(safety.backup_mod, "backup_manager", return_value=None):
        assert await safety.async_recent_backup(hass) is None
    manager = _Manager(
        [
            # an hour old misses the rows written since: no longer reused
            _backup("old", age=timedelta(hours=1)),
            # newer than the good ones: only what is wrong with them rules them out
            _backup("nodb", age=timedelta(minutes=1), database=False),
            _backup("failed", age=timedelta(minutes=1), failed=("backup.local",)),
            _backup("ok1", age=timedelta(minutes=8)),
            _backup("ok2", age=timedelta(minutes=2)),
            SimpleNamespace(**{**vars(_backup("bad")), "date": "not a date"}),
        ]
    )
    with patch.object(safety.backup_mod, "backup_manager", return_value=manager):
        recent = await safety.async_recent_backup(hass)
    assert recent is not None
    assert recent["backup_id"] == "ok2"
    assert recent["agents"] == ["backup.local"]
    assert recent["created"] is False


@pytest.mark.parametrize(
    ("age", "reused"),
    [(timedelta(minutes=9), True), (timedelta(minutes=11), False), (timedelta(hours=1), False)],
)
async def test_only_a_backup_of_minutes_ago_stands_in(
    hass: HomeAssistant, age: timedelta, reused: bool
) -> None:
    """A backup older than ten minutes misses rows written since: a new one is made.
    (Before: up to six hours old was reused.)"""
    manager = _Manager([_backup("only", age=age)])
    with patch.object(safety.backup_mod, "backup_manager", return_value=manager):
        recent = await safety.async_recent_backup(hass)
    assert (recent is not None) is reused


async def test_create_backup(hass: HomeAssistant) -> None:
    """The backup includes HA and the database and is verified afterwards."""
    with (
        patch.object(safety.backup_mod, "backup_manager", return_value=None),
        pytest.raises(safety.SafetyError) as err,
    ):
        await safety.async_create_backup(hass)
    assert err.value.reason == "backup_unavailable"

    manager = _Manager([])
    with patch.object(safety.backup_mod, "backup_manager", return_value=manager):
        info = await safety.async_create_backup(hass)
    assert info["created"] is True
    call = manager.created[0]
    assert call["include_database"] is True and call["include_homeassistant"] is True
    assert call["agent_ids"] == ["cloud.x"] and call["password"] == "pw"
    assert call["extra_metadata"] == {"storage_manager": "before_cleanup"}

    empty = _Manager([], agents=(), configured=())
    with (
        patch.object(safety.backup_mod, "backup_manager", return_value=empty),
        pytest.raises(safety.SafetyError) as err,
    ):
        await safety.async_create_backup(hass)
    assert err.value.reason == "backup_no_location"

    def _fail(manager: Any, kwargs: Any) -> Any:
        raise RuntimeError("no space left")

    failing = _Manager([], create=_fail)
    with (
        patch.object(safety.backup_mod, "backup_manager", return_value=failing),
        pytest.raises(safety.SafetyError) as err,
    ):
        await safety.async_create_backup(hass)
    assert err.value.reason == "backup_failed"
    assert "no space left" in str(err.value)

    lost = _Manager([], create=lambda manager, kwargs: None)
    with (
        patch.object(safety.backup_mod, "backup_manager", return_value=lost),
        pytest.raises(safety.SafetyError) as err,
    ):
        await safety.async_create_backup(hass)
    assert err.value.reason == "backup_not_verified"


async def test_plan_and_run(hass: HomeAssistant, tmp_path: Path) -> None:
    """Preview of the chain and its run with every way to stop."""
    store = ManagerStore(hass)
    db = _make_db(tmp_path / "p.db", rows=10)
    manager = _Manager([_backup("recent")])
    with patch.object(safety.backup_mod, "backup_manager", return_value=manager):
        plan = await safety.async_plan(
            hass,
            path=db,
            store=store,
            db_size=10 * MB,
            live_bytes=10 * MB,
            delete_bytes=0,
            disk_free=10_000 * MB,
            backup_enabled=True,
        )
        assert plan["backup"]["action"] == "reuse"
        assert plan["integrity"] == "run"
        assert plan["space"]["ok"] is True
        result = await safety.async_run(
            hass,
            path=db,
            store=store,
            db_size=10 * MB,
            live_bytes=10 * MB,
            delete_bytes=0,
            disk_free=10_000 * MB,
            backup=True,
        )
        assert result["backup"]["backup_id"] == "recent"
        assert [s["step"] for s in result["steps"]] == ["space", "integrity", "backup"]
        plan = await safety.async_plan(
            hass,
            path=db,
            store=store,
            db_size=10 * MB,
            live_bytes=10 * MB,
            delete_bytes=0,
            disk_free=1,
            backup_enabled=True,
        )
        assert plan["integrity"] == "cached"
        assert plan["space"]["ok"] is False

    manager = _Manager([])
    steps: list[str] = []
    with patch.object(safety.backup_mod, "backup_manager", return_value=manager):
        plan = await safety.async_plan(
            hass,
            path=None,
            store=store,
            db_size=10 * MB,
            live_bytes=10 * MB,
            delete_bytes=0,
            disk_free=10_000 * MB,
            backup_enabled=True,
        )
        assert plan["backup"] == {"action": "create", "agents": ["cloud.x"]}
        assert plan["integrity"] == "unsupported"
        result = await safety.async_run(
            hass,
            path=db,
            store=store,
            db_size=10 * MB,
            live_bytes=10 * MB,
            delete_bytes=0,
            disk_free=10_000 * MB,
            backup=True,
            on_step=steps.append,
        )
        assert result["backup"]["created"] is True
        assert steps == ["integrity", "backup"]
        with pytest.raises(safety.SafetyError) as err:
            await safety.async_run(
                hass,
                path=db,
                store=store,
                db_size=10 * MB,
                live_bytes=10 * MB,
                delete_bytes=0,
                disk_free=1,
                backup=True,
            )
        assert err.value.reason == "no_space"

    with patch.object(safety.backup_mod, "backup_manager", return_value=_Manager([], agents=())):
        plan = await safety.async_plan(
            hass,
            path=None,
            store=store,
            db_size=0,
            live_bytes=0,
            delete_bytes=0,
            disk_free=0,
            backup_enabled=True,
        )
    assert plan["backup"] == {"action": "unavailable"}
    with patch.object(safety.backup_mod, "backup_manager", return_value=None):
        plan = await safety.async_plan(
            hass,
            path=None,
            store=store,
            db_size=0,
            live_bytes=0,
            delete_bytes=0,
            disk_free=0,
            backup_enabled=True,
        )
    assert plan["backup"] == {"action": "unavailable"}
    plan = await safety.async_plan(
        hass,
        path=None,
        store=store,
        db_size=0,
        live_bytes=0,
        delete_bytes=0,
        disk_free=0,
        backup_enabled=False,
    )
    assert plan["backup"] == {"action": "disabled"}

    store.data.integrity = None
    with (
        patch.object(
            safety, "integrity_check", return_value={"result": "corrupt", "details": ["page 3"]}
        ),
        pytest.raises(safety.SafetyError) as err,
    ):
        await safety.async_run(
            hass,
            path=db,
            store=store,
            db_size=0,
            live_bytes=0,
            delete_bytes=0,
            disk_free=10_000 * MB,
            backup=False,
        )
    assert err.value.reason == "corrupt"
    assert err.value.detail == "page 3"


async def test_clean_runs_chain_and_logs(hass: HomeAssistant) -> None:
    """Database deletions wait for the chain; the log names backup and ids."""
    entry = await setup_entry(hass, {"backup_before_delete": True, "targeted_backup": False})
    coordinator = entry.runtime_data
    backup = {
        "backup_id": "b1",
        "name": "Storage Manager test",
        "date": "x",
        "agents": [],
        "created": True,
    }
    run = AsyncMock(return_value={"steps": [], "backup": backup})
    with (
        patch.object(safety_mod, "async_run", run),
        patch.object(
            coordinator.findings,
            "orphans",
            return_value={
                "entities": ["sensor.gone"],
                "statistics": ["sensor:x"],
                "entity_bytes": 5,
            },
        ),
        patch.object(database_mod, "async_purge_entities", AsyncMock(return_value=0)) as purge,
        patch.object(database_mod, "async_clear_statistics", AsyncMock()) as clear,
        patch.object(database_mod, "async_wait_idle", AsyncMock(return_value=True)),
    ):
        result = await coordinator.cleanup.async_clean(["orphans", "statistics"])
    assert result["blocked"] is None
    assert result["backup"]["name"] == "Storage Manager test"
    assert run.await_args.kwargs["backup"] is True
    purge.assert_awaited_once()
    clear.assert_awaited_once()
    entry_log = coordinator.store.data.history[-1]
    assert entry_log["details"]["backup"] == "Storage Manager test"
    assert entry_log["details"]["deleted"] == {
        "entities": ["sensor.gone"],
        "statistics": ["sensor:x"],
    }

    # skip_backup turns the backup off for this run only
    with (
        patch.object(safety_mod, "async_run", run),
        patch.object(database_mod, "async_clear_statistics", AsyncMock()),
    ):
        await coordinator.cleanup.async_clean(
            ["statistics"], statistic_ids=["a:b"], skip_backup=True
        )
    assert run.await_args.kwargs["backup"] is False


async def test_clean_blocked_keeps_safe_part(hass: HomeAssistant) -> None:
    """A stopped chain still frees files first and touches no database rows."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    with (
        patch.object(
            safety_mod,
            "async_run",
            AsyncMock(side_effect=safety.SafetyError("no_space", "9")),
        ),
        patch.object(database_mod, "async_purge", AsyncMock()) as purge,
    ):
        result = await coordinator.cleanup.async_clean(["files", "purge"])
    assert result["blocked"] == {"reason": "no_space", "detail": "9"}
    assert "files" in result["results"]
    purge.assert_not_awaited()
    assert coordinator.store.data.history[-1]["details"]["blocked"] == "no_space"
    # purging outdated rows alone runs without a backup
    run = AsyncMock(return_value={"steps": [], "backup": None})
    with (
        patch.object(safety_mod, "async_run", run),
        patch.object(database_mod, "async_purge", AsyncMock()),
        patch.object(database_mod, "async_wait_idle", AsyncMock(return_value=True)),
    ):
        await coordinator.cleanup.async_clean(["purge"])
    assert run.await_args.kwargs["backup"] is False


async def test_ws_integrity_and_safety_preview(
    hass: HomeAssistant, hass_ws_client, tmp_path: Path
) -> None:
    """The panel can run the check and sees the chain in the preview."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    db = _make_db(tmp_path / "ws.db", rows=10)
    client = await hass_ws_client(hass)
    with patch.object(database_mod, "sqlite_path", return_value=db):
        await client.send_json({"id": 1, "type": f"{DOMAIN}/check_integrity"})
        msg = await client.receive_json()
        assert msg["success"], msg
        assert msg["result"]["result"] == "ok"
        await client.send_json({"id": 2, "type": f"{DOMAIN}/preview", "targets": ["purge"]})
        msg = await client.receive_json()
        assert msg["success"], msg
        # outdated rows go in Home Assistant's nightly purge anyway: no backup
        assert msg["result"]["safety"]["backup"] == {"action": "not_needed"}
        assert msg["result"]["safety"]["space"]["backup"] == 0
        await client.send_json({"id": 4, "type": f"{DOMAIN}/preview", "targets": ["orphans"]})
        msg = await client.receive_json()
        # the targeted backup runs even with the full backup turned off
        assert msg["result"]["safety"]["backup"] == {"action": "undo", "fallback": False}
        assert msg["result"]["safety"]["integrity"] == "cached"

    await coordinator._lock.acquire()
    try:
        with pytest.raises(HomeAssistantError, match="Another cleanup"):
            await coordinator.safety.async_check_integrity()
        with pytest.raises(HomeAssistantError, match="Another cleanup"):
            await coordinator.retention.async_apply_recorder_changes(retention={"sensor.a": "1"})
    finally:
        coordinator._lock.release()


async def test_fallback_backup_checks_space(hass: HomeAssistant) -> None:
    """When the targeted backup has no room, the full backup is not tried blindly."""
    entry = await setup_entry(hass, {"backup_before_delete": True})
    coordinator = entry.runtime_data
    hass.states.async_set("sensor.gone", "1")
    await async_wait_recording_done(hass)
    hass.states.async_remove("sensor.gone")
    await coordinator.async_run_analysis()
    with (
        patch("custom_components.storage_manager.undo_files.UNDO_SPACE_MARGIN", 1 << 60),
        patch.object(safety, "async_recent_backup", AsyncMock(return_value=None)),
        patch.object(safety, "async_backup_size", AsyncMock(return_value=(1 << 60, "file"))),
        patch.object(safety, "async_create_backup", AsyncMock()) as create,
        patch.object(database, "async_purge_entities", AsyncMock(return_value=0)) as purge,
    ):
        result = await coordinator.cleanup.async_clean(["orphans"])
    assert result["blocked"]["reason"] == "no_space"
    create.assert_not_awaited()
    purge.assert_not_awaited()


async def test_integrity_error_blocks(hass: HomeAssistant, tmp_path: Path) -> None:
    """A check that could not run does not count as clean."""
    entry = await setup_entry(hass)
    store = entry.runtime_data.store
    store.data.integrity = None
    db = tmp_path / "db.sqlite"
    db.write_bytes(b"")
    with (
        patch.object(
            safety, "integrity_check", return_value={"result": "error", "details": ["locked"]}
        ),
        pytest.raises(safety.SafetyError) as err,
    ):
        await safety.async_run(
            hass,
            path=db,
            store=store,
            db_size=0,
            live_bytes=0,
            delete_bytes=0,
            disk_free=1 << 40,
            backup=False,
        )
    assert err.value.reason == "integrity_error"
    assert err.value.detail == "locked"


async def test_an_integrity_check_out_of_time_blocks_except_in_an_emergency(
    hass: HomeAssistant, tmp_path: Path
) -> None:
    """Neither the full nor the quick check finished: no deletion on a guess, except the
    emergency path (a full disk puts the database at risk anyway)."""
    entry = await setup_entry(hass)
    store = entry.runtime_data.store
    store.data.integrity = None
    db = tmp_path / "db.sqlite"
    db.write_bytes(b"")
    args = {
        "path": db,
        "store": store,
        "db_size": 0,
        "live_bytes": 0,
        "delete_bytes": 0,
        "disk_free": 1 << 40,
        "backup": False,
    }
    with patch.object(safety, "integrity_check", return_value={"result": "timeout", "details": []}):
        with pytest.raises(safety.SafetyError) as err:
            await safety.async_run(hass, **args)
        assert err.value.reason == "integrity_timeout"
        store.data.integrity = None
        result = await safety.async_run(hass, **args, emergency=True)
    assert result["steps"][-1]["result"] == "timeout"


async def test_server_space_is_not_checked_here(hass: HomeAssistant) -> None:
    """On MariaDB/PostgreSQL only what is written here counts against this disk."""
    await setup_entry(hass)
    store = SimpleNamespace(data=SimpleNamespace(integrity=None))
    args = {
        "path": None,
        "store": store,
        "db_size": 10**10,
        "live_bytes": 10**10,
        "delete_bytes": 10**9,
        "disk_free": 10**6,
    }
    local = await safety.async_plan(hass, **args, backup_enabled=False)
    assert not local["space"]["ok"]
    server = await safety.async_plan(hass, **args, backup_enabled=False, server=True)
    assert server["space"] == {**server["space"], "ok": True, "work": 0, "need": 0, "server": True}
    with pytest.raises(safety.SafetyError):
        await safety.async_run(hass, **args, backup=False)
    with patch.object(safety, "async_integrity", AsyncMock(return_value={"result": "ok"})):
        result = await safety.async_run(hass, **args, backup=False, server=True)
    assert result["steps"][0] == {
        "step": "space",
        "result": "ok",
        "need": 0,
        "free": 10**6,
        "server": True,
        "emergency": False,
    }


async def test_coordinator_passes_the_server_flag(hass: HomeAssistant) -> None:
    """The preview and the chain say whether the database is a server."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    with patch.object(database, "on_server", return_value=True):
        plan = await coordinator.safety.async_safety_plan(delete_bytes=10**9, backup_needed=False)
        assert plan["space"]["server"] is True and plan["space"]["work"] == 0
        with patch.object(safety, "async_integrity", AsyncMock(return_value={"result": "ok"})):
            result = await coordinator.safety.async_safety(
                skip_backup=True, delete_bytes=10**9, backup_needed=False
            )
        assert result["steps"][0]["server"] is True


@pytest.mark.database_not_in_backup
async def test_a_backup_without_the_database_stops_the_deletion(hass: HomeAssistant) -> None:
    """A database server elsewhere is in no backup of Home Assistant.

    Before, the chain reported a backup as protection although it held no
    copy of the rows that were about to go.
    """
    await setup_entry(hass)
    instance = SimpleNamespace(
        dialect_name="postgresql", db_url="postgresql://u:p@db.example.org/ha"
    )
    with (
        patch.object(database, "get_instance", return_value=instance),
        patch.object(database, "is_hassio", return_value=True),
    ):
        assert database.in_backup(hass) is False
        instance.db_url = "postgresql://u:p@localhost/ha"  # another container: not in the backup
        assert database.in_backup(hass) is False
        instance.dialect_name, instance.db_url = "mysql", "mysql://u:p@core-mariadb/ha"
        assert database.in_backup(hass) is True
        instance.dialect_name = "sqlite"
        instance.db_url = f"sqlite:///{hass.config.config_dir}/home-assistant_v2.db"
        assert database.in_backup(hass) is True
        instance.db_url = "sqlite:////var/lib/ha/recorder.db"
        assert database.in_backup(hass) is False
    create = AsyncMock()
    with (
        patch.object(safety, "async_create_backup", create),
        pytest.raises(safety.SafetyError) as err,
    ):
        await safety.async_run(
            hass,
            path=None,
            store=MagicMock(),
            db_size=0,
            live_bytes=0,
            delete_bytes=0,
            disk_free=10**12,
            backup=True,
            in_backup=False,
        )
    assert err.value.reason == "backup_without_database"
    create.assert_not_awaited()
    # the plan the preview shows says so before
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    with (
        patch.object(database, "in_backup", return_value=False),
        patch.object(
            safety, "async_plan", AsyncMock(return_value={"backup": {"action": "create"}})
        ),
    ):
        plan = await coordinator.safety.async_safety_plan(delete_bytes=10, undo=False)
    assert plan["backup"] == {"action": "without_database"}


async def test_a_database_add_on_counts_as_this_disk(hass: HomeAssistant) -> None:
    """MariaDB add-on: room checked here, and the safety backup includes the add-on."""
    await setup_entry(hass)
    instance = SimpleNamespace(dialect_name="mysql", db_url="mysql://u:p@core-mariadb/ha")
    with (
        patch.object(database, "get_instance", return_value=instance),
        patch.object(database, "is_hassio", return_value=True),
    ):
        assert database.database_addon(hass) == "core_mariadb"
        assert database.on_server(hass) is False
        instance.db_url = "mysql://u:p@db.example.org/ha"
        assert database.database_addon(hass) is None
        assert database.on_server(hass) is True
        instance.db_url = "mysql://u:p@localhost/ha"
        assert database.on_server(hass) is False
        instance.db_url = "not a url"
        assert database.on_server(hass) is False
    with (
        patch.object(database, "get_instance", return_value=instance),
        patch.object(database, "is_hassio", return_value=False),
    ):
        instance.db_url = "mysql://u:p@nas/ha"
        assert database.database_addon(hass) is None

    with_addon = SimpleNamespace(
        database_included=True,
        homeassistant_included=True,
        agents={"backup.local": 1},
        failed_agent_ids=[],
        addons=[SimpleNamespace(slug="core_mariadb")],
    )
    without = SimpleNamespace(**{**with_addon.__dict__, "addons": []})
    assert safety._usable(with_addon, "core_mariadb")
    assert not safety._usable(without, "core_mariadb")
    assert safety._usable(without)
    manager = SimpleNamespace(async_create_backup=AsyncMock(side_effect=RuntimeError("x")))
    with (
        patch.object(safety.backup_mod, "backup_manager", return_value=manager),
        patch.object(safety, "backup_targets", return_value=(["backup.local"], None)),
        pytest.raises(safety.SafetyError),
    ):
        await safety.async_create_backup(hass, "core_mariadb")
    assert manager.async_create_backup.await_args.kwargs["include_addons"] == ["core_mariadb"]
