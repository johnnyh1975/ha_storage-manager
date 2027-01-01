"""Health checks of database and backups."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
import pytest

from custom_components.storage_manager import database as database_mod
from custom_components.storage_manager import health, health_service, statistics_check
from custom_components.storage_manager.const import DOMAIN

from .conftest import setup_entry

pytestmark = pytest.mark.usefixtures("prepared_hass")


MB = 1024**2


DAY = 86400


NOW = 1_800_000_000.0
# what statistics_check.async_report says about healthy statistics
NO_ISSUES: statistics_check.Report = {
    "types": {},
    "items": [],
    "more": 0,
    "gaps": None,
    "duplicates": 0,
}


def _by_key(checks: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {c["key"]: c for c in checks}


UTC_NOW = datetime(2026, 11, 14, 12, 0, tzinfo=dt_util.UTC)


def _backup(
    hours: float,
    *,
    size: int = 100 * MB,
    agents: dict[str, bool] | None = None,
    database: bool = True,
    failed: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "date": (UTC_NOW - timedelta(hours=hours)).isoformat(),
        "size": size,
        "database_included": database,
        "agents": agents if agents is not None else {"backup.local": False, "cloud.x": True},
        "failed_agent_ids": failed or [],
        "automatic": True,
    }


def _info(**kwargs: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "recurrence": "daily",
        "last_attempted": (UTC_NOW - timedelta(hours=10)).isoformat(),
        "last_completed": (UTC_NOW - timedelta(hours=10)).isoformat(),
        "include_database": True,
        "agent_ids": ["backup.local", "cloud.x"],
        "protected": {"backup.local": False, "cloud.x": True},
        "local_ids": ["backup.local"],
        "agent_errors": [],
        "backups": [_backup(10 + 24 * i) for i in range(6)],
    }
    base.update(kwargs)
    return base


def test_growth_reads_fresh_samples() -> None:
    """SQLite stores fresh samples with a fourth element: growth is measured from them."""
    fresh = [[NOW - d * DAY, 1, 100 + (40 - d) * 50, 1.0] for d in range(40, -1, -1)]
    trend = health.growth(fresh, NOW)
    assert trend is not None
    assert trend["recent_bytes"] == 350
    # fresh samples of only two days next to older ones: the older kind until a week is covered
    older = [[NOW - d * DAY, 1, 1000 + (40 - d) * 10] for d in range(40, 2, -1)]
    mixed = [*older, [NOW - DAY, 1, 5, 1.0], [NOW, 1, 6, 1.0]]
    assert health.growth(mixed, NOW)["recent_bytes"] == 40


def test_growth_trend() -> None:
    """Recent growth is compared with the four weeks before."""
    assert health.growth([], NOW) is None
    assert health.growth([[NOW - DAY, 1, 1], [NOW, 1, 2]], NOW) is None  # no week yet
    steady = [[NOW - d * DAY, 0, (40 - d) * 10 * MB] for d in range(40, -1, -1)]
    trend = health.growth(steady, NOW)
    assert trend is not None
    assert trend["recent_bytes"] == 70 * MB
    assert trend["recent_rate"] == pytest.approx(10 * MB)
    assert trend["before_rate"] == pytest.approx(10 * MB)
    short = [[NOW - 8 * DAY, 0, 0], [NOW, 0, 500 * MB]]
    assert health.growth(short, NOW)["before_rate"] is None


def test_database_checks() -> None:
    """WAL, growth, integrity and statistics checks."""
    samples = [[NOW - d * DAY, 0, 100 * MB] for d in range(40, 8, -1)]
    samples += [[NOW - 7 * DAY, 0, 100 * MB], [NOW, 0, 400 * MB]]
    checks = _by_key(
        health.database_checks(
            dialect="sqlite",
            file_bytes=3000 * MB,
            wal_bytes=1200 * MB,
            samples=samples,
            integrity={"result": "corrupt", "details": ["page 4"], "at": NOW},
            statistics_issues={**NO_ISSUES, "types": {"units_changed": 2}},
            now=NOW,
        )
    )
    assert checks["wal"]["status"] == health.WARNING
    assert checks["growth"]["status"] == health.WARNING
    assert checks["growth"]["values"]["bytes"] == 300 * MB
    assert checks["integrity"]["status"] == health.ERROR
    assert checks["statistics"]["status"] == health.WARNING
    assert checks["statistics"]["values"]["count"] == 2

    quiet = _by_key(
        health.database_checks(
            dialect="sqlite",
            file_bytes=1000 * MB,
            wal_bytes=10 * MB,
            samples=[[NOW - d * DAY, 0, 100 * MB] for d in range(40, -1, -1)],
            integrity={"result": "ok", "at": NOW - DAY},
            statistics_issues=NO_ISSUES,
            now=NOW,
            writers=[],
            purge={"state": "ok"},
        )
    )
    assert {c["status"] for c in quiet.values()} == {health.OK}

    # a new installation: the buffer is as large as the database, and small
    small = _by_key(
        health.database_checks(
            dialect="sqlite",
            file_bytes=1 * MB,
            wal_bytes=1 * MB // 2,
            samples=[],
            integrity=None,
            statistics_issues=None,
            now=NOW,
        )
    )
    assert small["wal"]["status"] == health.OK

    unknown = _by_key(
        health.database_checks(
            dialect="sqlite",
            file_bytes=None,
            wal_bytes=None,
            samples=[],
            integrity={"result": "timeout"},
            statistics_issues=None,
            now=NOW,
        )
    )
    assert "wal" not in unknown
    assert unknown["growth"]["status"] == health.UNKNOWN
    assert unknown["integrity"]["status"] == health.UNKNOWN
    assert unknown["statistics"]["status"] == health.UNKNOWN

    stale = _by_key(
        health.database_checks(
            dialect="sqlite",
            file_bytes=1,
            wal_bytes=0,
            samples=[],
            integrity={"result": "ok", "at": NOW - 40 * DAY},
            statistics_issues=NO_ISSUES,
            now=NOW,
        )
    )
    assert stale["integrity"]["status"] == health.INFO

    mariadb = _by_key(
        health.database_checks(
            dialect="mysql",
            file_bytes=1,
            wal_bytes=None,
            samples=[],
            integrity=None,
            statistics_issues=NO_ISSUES,
            now=NOW,
        )
    )
    assert "integrity" not in mariadb and "wal" not in mariadb


def test_statistics_check_row() -> None:
    """Reported problems or duplicate hours need a look; hours without statistics inform."""
    gaps = {"hours": 5, "spans": [{"start": 0, "end": 18000, "hours": 5}], "days": 30}
    row = health.statistics_check_row({**NO_ISSUES, "gaps": gaps})
    assert row["status"] == health.INFO
    assert row["values"]["gaps"] == gaps
    twice = health.statistics_check_row({**NO_ISSUES, "duplicates": 3})
    assert twice["status"] == health.WARNING
    assert twice["values"]["duplicates"] == 3
    item = {"statistic_id": "sensor.a", "type": "units_changed", "data": {}}
    found = health.statistics_check_row(
        {**NO_ISSUES, "types": {"units_changed": 1}, "items": [item], "more": 2}
    )
    assert found["status"] == health.WARNING
    assert found["values"]["items"] == [item] and found["values"]["more"] == 2
    assert health.statistics_check_row(NO_ISSUES)["status"] == health.OK


def test_backup_checks_healthy() -> None:
    """A daily, encrypted, offsite setup with confirmations is all green."""
    attest = {
        "emergency_kit": UTC_NOW.isoformat(),
        "restore_test": (UTC_NOW - timedelta(days=30)).isoformat(),
    }
    checks = _by_key(
        health.backup_checks(_info(), disk_free=10_000 * MB, attestations=attest, now=UTC_NOW)
    )
    assert {k: c["status"] for k, c in checks.items()} == dict.fromkeys(checks, health.OK)
    assert health.summary(list(checks.values())) == health.OK


def test_running_backup_is_not_a_failed_attempt() -> None:
    """An automatic backup that runs now: attempt newer than completion, no error."""
    started = dict(
        last_attempted=(UTC_NOW - timedelta(minutes=5)).isoformat(),
        last_completed=(UTC_NOW - timedelta(days=1)).isoformat(),
    )
    attest = {"restore_test": (UTC_NOW - timedelta(days=10)).isoformat()}
    running = _by_key(
        health.backup_checks(
            _info(**started, creating=True), disk_free=10_000 * MB, attestations=attest, now=UTC_NOW
        )
    )
    assert running["last_attempt"]["status"] == health.OK
    done = _by_key(
        health.backup_checks(
            _info(**started, creating=False),
            disk_free=10_000 * MB,
            attestations=attest,
            now=UTC_NOW,
        )
    )
    assert done["last_attempt"]["status"] == health.ERROR
    # running for more than six hours: stuck (an upload that never returns)
    stuck = _by_key(
        health.backup_checks(
            _info(
                last_attempted=(UTC_NOW - timedelta(hours=7)).isoformat(),
                last_completed=(UTC_NOW - timedelta(days=1)).isoformat(),
                creating=True,
            ),
            disk_free=10_000 * MB,
            attestations=attest,
            now=UTC_NOW,
        )
    )
    assert stuck["last_attempt"]["status"] == health.ERROR


def test_backup_checks_problems() -> None:
    """Every problem is reported with its own status."""
    info = _info(
        recurrence="never",
        last_attempted=(UTC_NOW - timedelta(hours=2)).isoformat(),
        last_completed=(UTC_NOW - timedelta(days=3)).isoformat(),
        include_database=False,
        protected={"backup.local": False, "cloud.x": False},
        agent_errors=["cloud.x"],
        backups=[_backup(80, size=10 * MB, agents={"backup.local": False}, failed=["nas.y"])]
        + [_backup(100 + 24 * i, agents={"backup.local": False}) for i in range(4)],
    )
    attest = {"restore_test": (UTC_NOW - timedelta(days=400)).isoformat()}
    checks = _by_key(health.backup_checks(info, disk_free=1, attestations=attest, now=UTC_NOW))
    assert checks["schedule"]["status"] == health.WARNING
    assert checks["newest"]["status"] == health.OK  # 80 h is fine without a daily schedule
    assert checks["last_attempt"]["status"] == health.ERROR
    assert checks["offsite"]["status"] == health.WARNING
    assert checks["size"]["status"] == health.WARNING
    assert checks["size"]["values"]["ratio"] == 0.1
    # no schedule and no copy elsewhere: its settings say nothing about encryption
    assert checks["encryption"]["status"] == health.UNKNOWN
    # no schedule: "include the database" says nothing yet
    assert checks["database_included"]["status"] == health.INFO
    assert checks["space"]["status"] == health.WARNING
    assert checks["agents"]["values"]["agents"] == ["cloud.x", "nas.y"]
    assert checks["emergency_kit"]["status"] == health.INFO
    assert checks["restore_test"]["status"] == health.WARNING
    assert health.summary(list(checks.values())) == health.ERROR


def test_backup_checks_edges() -> None:
    """No integration, no backups, old offsite copies, unknown values."""
    assert health.backup_checks(None, disk_free=0, attestations={}, now=UTC_NOW) == [
        {"key": "backup_integration", "status": health.UNKNOWN, "values": {}}
    ]
    empty = _by_key(
        health.backup_checks(
            _info(backups=[], last_attempted=None, last_completed=None),
            disk_free=0,
            attestations={},
            now=UTC_NOW,
        )
    )
    assert empty["newest"]["status"] == health.ERROR
    assert empty["last_attempt"]["status"] == health.UNKNOWN
    assert empty["size"]["status"] == health.UNKNOWN
    assert empty["space"]["status"] == health.UNKNOWN
    assert empty["restore_test"]["status"] == health.INFO

    old_offsite = _info(
        backups=[_backup(5, agents={"backup.local": False}), _backup(24 * 20)]
        + [{**_backup(1), "date": "not a date"}],
        recurrence="custom_days",
    )
    checks = _by_key(
        health.backup_checks(old_offsite, disk_free=10_000 * MB, attestations={}, now=UTC_NOW)
    )
    assert checks["offsite"]["status"] == health.WARNING
    assert checks["offsite"]["values"]["days"] == 20
    assert checks["newest"]["status"] == health.OK
    assert health.summary([{"status": health.WARNING}, {"status": health.INFO}]) == health.WARNING
    late = _by_key(
        health.backup_checks(
            _info(backups=[_backup(40)]), disk_free=10_000 * MB, attestations={}, now=UTC_NOW
        )
    )
    assert late["newest"]["status"] == health.WARNING
    assert late["newest"]["values"]["hours"] == 40
    local_only = _by_key(
        health.backup_checks(
            _info(agent_ids=["backup.local"]), disk_free=0, attestations={}, now=UTC_NOW
        )
    )
    assert local_only["encryption"]["status"] == health.UNKNOWN
    # scheduled backups without the database: a real warning
    no_db = _by_key(
        health.backup_checks(
            _info(include_database=False), disk_free=10_000 * MB, attestations={}, now=UTC_NOW
        )
    )
    assert no_db["database_included"]["status"] == health.WARNING


async def test_backup_info(hass: HomeAssistant) -> None:
    """Facts are read from the backup manager into plain data."""
    with patch.object(health.backup_mod, "backup_manager", return_value=None):
        assert await health.async_backup_info(hass) is None

    class _Manager:
        local_backup_agents = {"backup.local": None}
        config = SimpleNamespace(
            data=SimpleNamespace(
                schedule=SimpleNamespace(recurrence=SimpleNamespace(value="daily")),
                last_attempted_automatic_backup=UTC_NOW,
                last_completed_automatic_backup=None,
                create_backup=SimpleNamespace(include_database=True, agent_ids=["cloud.x"]),
                agents={"cloud.x": SimpleNamespace(protected=True)},
            )
        )

        async def async_get_backups(self) -> Any:
            backup = SimpleNamespace(
                date="2026-11-14T10:00:00+00:00",
                agents={"cloud.x": SimpleNamespace(size=5, protected=True)},
                homeassistant_included=True,
                database_included=True,
                failed_agent_ids=[],
                with_automatic_settings=None,
            )
            return {"a": backup}, {"nas.y": RuntimeError("down")}

    with patch.object(health.backup_mod, "backup_manager", return_value=_Manager()):
        info = await health.async_backup_info(hass)
    assert info is not None
    assert info["recurrence"] == "daily"
    assert info["last_completed"] is None
    assert info["agent_errors"] == ["nas.y"]
    assert info["backups"][0]["agents"] == {"cloud.x": True}
    assert info["holds"] == [{"date": "2026-11-14T10:00:00+00:00", "apps": [], "folders": []}]
    assert "backup.local" in info["local_ids"]
    assert info["creating"] is False

    # while it creates a backup that has not failed, the attempt is not a failure
    running = _Manager()
    running.state = "create_backup"  # type: ignore[attr-defined]
    running.last_event = SimpleNamespace(state="in_progress")  # type: ignore[attr-defined]
    with patch.object(health.backup_mod, "backup_manager", return_value=running):
        info = await health.async_backup_info(hass)
    assert info is not None
    assert info["creating"] is True
    running.last_event = SimpleNamespace(state="failed")  # type: ignore[attr-defined]
    with patch.object(health.backup_mod, "backup_manager", return_value=running):
        info = await health.async_backup_info(hass)
    assert info is not None
    assert info["creating"] is False

    broken = _Manager()
    broken.async_get_backups = AsyncMock(side_effect=RuntimeError("agent down"))  # type: ignore[method-assign]
    with patch.object(health.backup_mod, "backup_manager", return_value=broken):
        assert await health.async_backup_info(hass) is None


@pytest.mark.sqlite_only
async def test_health_ws_and_attestations(
    hass: HomeAssistant, hass_ws_client, tmp_path: Path
) -> None:
    """The panel reads the checks and records confirmations."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    client = await hass_ws_client(hass)
    db = tmp_path / "home-assistant_v2.db"
    db.write_bytes(b"x" * 10)
    (tmp_path / "home-assistant_v2.db-wal").write_bytes(b"y" * 5)
    with (
        patch.object(database_mod, "sqlite_path", return_value=db),
        patch.object(statistics_check, "async_report", AsyncMock(return_value=NO_ISSUES)),
    ):
        await client.send_json({"id": 1, "type": f"{DOMAIN}/health", "force": True})
        msg = await client.receive_json()
    assert msg["success"], msg
    result = msg["result"]
    db_checks = _by_key(result["database"]["checks"])
    assert db_checks["wal"]["values"]["bytes"] == 5
    assert result["backups"]["checks"][0]["key"] == "backup_integration"

    await client.send_json(
        {"id": 2, "type": f"{DOMAIN}/attest", "key": "restore_test", "done": True}
    )
    msg = await client.receive_json()
    assert msg["success"], msg
    assert "restore_test" in coordinator.store.data.attestations
    await client.send_json(
        {"id": 3, "type": f"{DOMAIN}/attest", "key": "restore_test", "done": False}
    )
    msg = await client.receive_json()
    assert "restore_test" not in coordinator.store.data.attestations
    with pytest.raises(HomeAssistantError, match="Unknown confirmation"):
        coordinator.health.attest("pinky_promise", True)

    assert health_service._wal_size(None) is None
    assert health_service._wal_size(tmp_path / "missing.db") == 0


async def test_a_failed_health_check_is_tried_again_at_once(hass: HomeAssistant) -> None:
    """One failure no longer breaks the health view for ten minutes."""
    coordinator = (await setup_entry(hass)).runtime_data
    with (
        patch.object(
            coordinator.health, "_async_build_health", AsyncMock(side_effect=RuntimeError("x"))
        ),
        pytest.raises(HomeAssistantError, match="health_unavailable"),
    ):
        await coordinator.health.async_health()
    healthy = {"database": {}, "backups": {}}
    with patch.object(coordinator.health, "_async_build_health", AsyncMock(return_value=healthy)):
        assert await coordinator.health.async_health() == healthy


def test_a_database_elsewhere_is_never_called_backed_up() -> None:
    """No backup of Home Assistant holds it, whatever its switch says: a warning one can hide."""
    checks = health.backup_checks(
        _info(database_possible=False, backups=[_backup(10, database=False)]),
        disk_free=10_000 * MB,
        attestations={},
        now=UTC_NOW,
    )
    found = _by_key(checks)
    assert found["newest"]["status"] == health.OK
    assert found["newest"]["values"]["elsewhere"] is True
    assert found["database_included"]["status"] == health.WARNING
    assert found["database_included"]["values"] == {"elsewhere": True}
    hidden: dict[str, str] = {}
    assert health.hide(checks, "database_included", hidden) is True
    # another reason later (moved back, and left out): seen again
    again = health.backup_checks(
        _info(include_database=False), disk_free=1, attestations={}, now=UTC_NOW
    )
    assert health.mark_hidden(again, hidden) is True
    assert "hidden" not in _by_key(again)["database_included"]


async def test_backup_facts_are_this_installations(hass: HomeAssistant) -> None:
    """Another Home Assistant on the same share protects nothing here; an add-on is the database."""

    def backup(name: str, instance: str | None, *slugs: str) -> SimpleNamespace:
        return SimpleNamespace(
            backup_id=name,
            name=name,
            date=UTC_NOW.isoformat(),
            agents={"hassio.nas": SimpleNamespace(size=5, protected=True)},
            database_included=True,
            failed_agent_ids=[],
            with_automatic_settings=True,
            homeassistant_included=True,
            addons=[SimpleNamespace(slug=s) for s in slugs],
            extra_metadata={"instance_id": instance} if instance else {},
        )

    create = SimpleNamespace(
        include_database=True, include_all_addons=False, include_addons=["x"], agent_ids=[]
    )
    listed = [
        backup("theirs", "THERE"),
        backup("ours", "HERE"),
        backup("old", None, "core_mariadb"),
    ]
    manager = SimpleNamespace(
        async_get_backups=AsyncMock(return_value=({b.name: b for b in listed}, {})),
        local_backup_agents={},
        state="idle",
        config=SimpleNamespace(
            data=SimpleNamespace(
                schedule=SimpleNamespace(recurrence="daily"),
                last_attempted_automatic_backup=None,
                last_completed_automatic_backup=None,
                create_backup=create,
                agents={},
            )
        ),
    )
    with (
        patch.object(health.backup_mod, "backup_manager", return_value=manager),
        patch.object(health.backup_mod.instance_id, "async_get", AsyncMock(return_value="HERE")),
    ):
        info = await health.async_backup_info(hass)
        assert info is not None
        assert len(info["backups"]) == 2
        assert info["include_database"] is True
        with (
            patch.object(database_mod, "database_addon", return_value="core_mariadb"),
            patch.object(database_mod, "in_backup", return_value=True),
        ):
            info = await health.async_backup_info(hass)
            assert info is not None
            assert info["include_database"] is False, "only with the add-on chosen"
            assert [b["database_included"] for b in info["backups"]] == [False, True]
            create.include_addons = ["core_mariadb"]
            info = await health.async_backup_info(hass)
            assert info is not None
            assert info["include_database"] is True


def test_a_backup_without_the_configuration_protects_nothing() -> None:
    """Every night the database app alone, here and on a NAS: nothing to restore from."""
    app_only = [
        {**_backup(10 + 24 * i), "homeassistant_included": False, "automatic": False}
        for i in range(6)
    ]
    info = _info(recurrence="never", database_addon="core_mariadb", backups=app_only)
    checks = health.backup_checks(info, disk_free=10_000 * MB, attestations={}, now=UTC_NOW)
    found = _by_key(checks)
    assert found["newest"]["status"] == health.ERROR
    assert found["newest"]["values"] == {"partial": True}
    assert found["offsite"]["status"] == health.WARNING
    assert found["schedule"]["status"] == health.WARNING, "no rhythm of anything useful"
    assert health.summary(checks) == health.ERROR
    # full ones here, one app on the NAS: no copy elsewhere
    here = [_backup(10 + 24 * i, agents={"backup.local": False}) for i in range(3)]
    found = _by_key(
        health.backup_checks(
            _info(backups=[*here, app_only[0]]), disk_free=1, attestations={}, now=UTC_NOW
        )
    )
    assert found["newest"]["status"] == health.OK
    assert found["offsite"]["status"] == health.WARNING


def test_apps_left_out_of_the_automatic_backup() -> None:
    """Said by the verdict, to be hidden for a reason, and seen again with another app."""

    def found(**kwargs: Any) -> list[dict[str, Any]]:
        info = _info(**{"apps": ["mqtt"], "database_addon": None, **kwargs})
        return health.backup_checks(
            info,
            disk_free=10_000 * MB,
            attestations={},
            now=UTC_NOW,
            installed=["mqtt", "zigbee", "core_mariadb"],
        )

    checks = found(database_addon="core_mariadb")
    check = _by_key(checks)["apps_included"]
    assert (check["status"], check["values"]) == (health.WARNING, {"count": 1, "apps": ["zigbee"]})
    hidden: dict[str, str] = {}
    assert health.hide(checks, "apps_included", hidden)
    again = found()  # another one is missing now
    assert health.mark_hidden(again, hidden)
    assert "hidden" not in _by_key(again)["apps_included"]
    assert (
        _by_key(found(apps=["mqtt", "zigbee", "core_mariadb"]))["apps_included"]["status"] == "ok"
    )
    assert "apps_included" not in _by_key(found(apps=None))
    # fewer missing than when it was hidden: nothing new
    hidden = {"apps_included": "core_mariadb,zigbee"}
    fewer = found(apps=["mqtt", "zigbee"])
    assert not health.mark_hidden(fewer, hidden)
    assert _by_key(fewer)["apps_included"]["hidden"] is True


def test_apps_missing_from_backups_somebody_else_makes() -> None:
    """Without Home Assistant's schedule the newest backup says what is in it."""
    made = [{**_backup(10 + 24 * i), "automatic": False, "apps": ["mqtt"]} for i in range(6)]

    def found(**kwargs: Any) -> dict[str, dict[str, Any]]:
        info = _info(**{"recurrence": "never", "apps": [], "backups": made, **kwargs})
        return _by_key(
            health.backup_checks(
                info,
                disk_free=10_000 * MB,
                attestations={},
                now=UTC_NOW,
                installed=["mqtt", "zigbee"],
            )
        )

    check = found()["apps_included"]
    assert check["status"] == health.WARNING
    assert check["values"] == {"count": 1, "apps": ["zigbee"], "newest": True}
    made[0]["apps"] = ["mqtt", "zigbee"]
    assert found()["apps_included"]["values"] == {"newest": True}
    # one before an update or a cleanup is newer, and never holds them
    before = {**made[0], **_backup(1), "automatic": False, "apps": [], "routine": False}
    assert found(backups=[before, *made])["apps_included"]["status"] == health.OK
    assert "apps_included" not in found(backups=[]), "nothing to look into"


def _made(hours: float, **kwargs: Any) -> dict[str, Any]:
    """A backup Home Assistant made itself: it knows what failed in it."""
    return {**_backup(hours), "made_here": True, "apps": ["mqtt", "zigbee"], **kwargs}


def _found(
    backups: list[dict[str, Any]], installed: tuple[str, ...] = ("mqtt", "zigbee"), **kwargs: Any
) -> dict[str, dict[str, Any]]:
    holds = [
        {
            "date": b["date"],
            "apps": sorted(set(b.get("apps", [])) - set(b.get("failed_apps", []))),
            "folders": b.get("folders", []),
        }
        for b in backups
    ]
    info = _info(**{"backups": backups, "holds": holds, **kwargs})
    return _by_key(
        health.backup_checks(
            info,
            disk_free=10_000 * MB,
            attestations={},
            now=UTC_NOW,
            installed=list(installed),
        )
    )


async def test_a_real_backup_that_lost_an_app_and_a_folder(hass: HomeAssistant) -> None:
    """Home Assistant finishes such a backup without an error; the check says what is missing."""
    from homeassistant.components.backup import (  # noqa: PLC0415
        AddonInfo,
        AgentBackup,
        Folder,
    )
    from homeassistant.components.backup import manager as ha  # noqa: PLC0415

    stored: list[AgentBackup] = []

    class _Writer:
        """Stands for the Supervisor: one app and the media folder cannot be saved."""

        async def async_create_backup(self, *, extra_metadata: Any, **_: Any) -> Any:
            backup = AgentBackup(
                addons=[AddonInfo(name="MQTT", slug="mqtt", version="1")],
                backup_id="b1",
                date=(UTC_NOW - timedelta(hours=1)).isoformat(),
                database_included=True,
                extra_metadata=extra_metadata,
                folders=[Folder.SHARE],
                homeassistant_included=True,
                homeassistant_version="2026.10.4",
                name="Automatic backup",
                protected=True,
                size=5,
            )

            async def written() -> Any:
                zigbee = AddonInfo(name="Zigbee", slug="zigbee", version="2")
                return ha.WrittenBackup(
                    addon_errors={
                        "zigbee": ha.AddonErrorData(addon=zigbee, errors=[("BackupError", "x")])
                    },
                    backup=backup,
                    folder_errors={Folder.MEDIA: [("BackupError", "x")]},
                    open_stream=AsyncMock(),
                    release_stream=AsyncMock(),
                )

            return ha.NewBackup(backup_job_id="j"), hass.async_create_task(written())

    class _Agent:
        name = "nas"

        async def async_upload_backup(self, *, backup: AgentBackup, **_: Any) -> None:
            stored.append(backup)

        async def async_list_backups(self, **_: Any) -> list[AgentBackup]:
            return stored

    manager = ha.BackupManager(hass, _Writer())  # type: ignore[arg-type]
    manager.last_event = ha.IdleEvent()  # set up, and nothing is running
    manager.backup_agents = {"test.nas": _Agent()}  # type: ignore[dict-item]
    await manager.async_create_backup(
        agent_ids=["test.nas"],
        include_addons=None,
        include_all_addons=True,
        include_database=True,
        include_folders=[Folder.SHARE, Folder.MEDIA],
        include_homeassistant=True,
        name=None,
        password=None,
        with_automatic_settings=True,
    )
    assert manager.config.data.last_completed_automatic_backup is not None, "a success to it"

    with patch.object(health.backup_mod, "backup_manager", return_value=manager):
        info = await health.async_backup_info(hass)
    assert info is not None
    checks = _by_key(
        health.backup_checks(
            info,
            disk_free=10_000 * MB,
            attestations={},
            now=UTC_NOW,
            installed=["mqtt", "zigbee"],
        )
    )
    assert checks["parts"] == {
        "key": "parts",
        "status": health.WARNING,
        "values": {"date": stored[0].date, "apps": ["zigbee"], "folders": ["media"]},
    }
    assert info["holds"] == [{"date": stored[0].date, "apps": ["mqtt"], "folders": ["share"]}]
    # said once: it was not left out on purpose
    assert "apps_included" not in checks


def test_parts_that_could_not_be_saved() -> None:
    """Reported until a newer backup holds them, or the app is gone."""
    lost = _made(10, apps=["mqtt"], failed_apps=["zigbee"], failed_folders=["media"])
    older = [_made(34), _made(58)]
    check = _found([lost, *older])["parts"]
    assert check["status"] == health.WARNING
    assert check["values"] == {"date": lost["date"], "apps": ["zigbee"], "folders": ["media"]}
    assert not health.hide([check], "parts", {}), "a gap in the backup cannot be hidden"

    # one by hand, or before a cleanup, that does not hold them settles nothing
    by_hand = _made(2, automatic=False, apps=[])
    assert _found([by_hand, lost, *older])["parts"]["values"]["apps"] == ["zigbee"]
    before = _made(1, automatic=False, routine=False, apps=[])
    assert _found([before, lost, *older])["parts"]["values"]["apps"] == ["zigbee"]
    # one that holds the app: only the folder is left, then nothing
    by_hand["apps"] = ["zigbee"]
    values = _found([by_hand, lost, *older])["parts"]["values"]
    assert (values["apps"], values["folders"]) == ([], ["media"])
    by_hand["folders"] = ["media"]
    assert _found([by_hand, lost, *older])["parts"]["status"] == health.OK
    # the next one of the schedule went through: an older failure is over
    assert _found([_made(1), lost])["parts"]["status"] == health.OK
    # the app alone, or in a small backup: not in this list, but it is saved
    single = {"date": _backup(3)["date"], "apps": ["zigbee"], "folders": []}
    assert _found([lost, *older], holds=[single])["parts"]["values"]["apps"] == []
    too_old = {**single, "date": _backup(20)["date"], "folders": ["media"]}
    assert _found([lost, *older], holds=[too_old])["parts"]["values"]["apps"] == ["zigbee"]
    # by hand one app failed, in the schedule another: both are named
    other = _made(2, automatic=False, apps=[], failed_apps=["mqtt"])
    lost_both = {**lost, "apps": []}
    values = _found([other, lost_both, *older])["parts"]["values"]
    assert (values["apps"], values["date"]) == (["mqtt", "zigbee"], other["date"])
    # uninstalled since
    gone = _made(10, failed_apps=["zigbee"])
    assert _found([gone], installed=("mqtt",))["parts"]["status"] == health.OK
    # without the Supervisor there are no apps: no line about them
    assert "parts" not in _found([_made(10, apps=[])], installed=())


def test_parts_of_backups_another_tool_makes() -> None:
    """Home Assistant does not hear what failed there: neither a warning nor a green tick."""
    theirs = [{**_backup(5 + 24 * i), "automatic": False, "apps": ["mqtt"]} for i in range(5)]
    found = _found(theirs, recurrence="never")
    assert "parts" not in found
    assert found["apps_included"]["values"]["apps"] == ["zigbee"]
    # an old failure of the schedule from before that is not today's state
    lost = _made(24 * 30, apps=["mqtt"], failed_apps=["zigbee"])
    assert "parts" not in _found([*theirs, lost], recurrence="never")
    # without a schedule, but made through Home Assistant: failed is not left out
    ours = [
        {**b, "made_here": True, "failed_apps": ["zigbee"] if i == 0 else []}
        for i, b in enumerate(theirs)
    ]
    found = _found(ours, recurrence="never", installed=("mqtt", "zigbee", "grafana"))
    assert found["parts"]["values"]["apps"] == ["zigbee"]
    assert found["apps_included"]["values"]["apps"] == ["grafana"]
    assert "apps_included" not in _found(ours, recurrence="never")


def _two_places(nas_days: float | None) -> dict[str, Any]:
    """A fresh copy in the cloud every day, and one on the NAS that long ago."""
    backups = [_backup(10 + 24 * i, agents={"cloud.x": True}) for i in range(6)]
    if nas_days is not None:
        backups.append(_backup(24 * nas_days, agents={"hassio.nas": True}))
    return {"backups": backups, "agent_ids": ["backup.local", "cloud.x", "hassio.nas"]}


def test_an_outdated_copy_at_a_second_place() -> None:
    """The newest copy is fresh, the one on the NAS three weeks old: that is said."""
    checks = _found(**_two_places(21))
    offsite = checks["offsite"]
    assert offsite["status"] == health.WARNING
    assert offsite["values"]["days"] == 0
    assert offsite["values"]["stale"] == ["hassio.nas"]
    assert [(p["agent"], p["old"]) for p in offsite["values"]["places"]] == [
        ("cloud.x", False),
        ("hassio.nas", True),
    ]
    fine = _found(**_two_places(8.5))["offsite"]
    assert fine["status"] == health.OK
    assert len(fine["values"]["places"]) == 2, "the age of each is shown"
    # hidden for this place; another one that falls behind is seen
    hidden: dict[str, str] = {}
    assert health.hide([offsite], "offsite", hidden)
    assert not health.mark_hidden([offsite], hidden)
    assert offsite["hidden"] is True
    other = {**offsite, "values": {**offsite["values"], "stale": ["cloud.x"]}}
    del other["hidden"]
    assert health.mark_hidden([other], hidden)
    assert "hidden" not in other


def test_places_nobody_expects_a_copy_at() -> None:
    """Shown, but no warning: not used any more, new, not reachable, or no schedule."""
    setup = _two_places(21)
    unused = _found(**{**setup, "agent_ids": ["cloud.x"]})["offsite"]
    assert unused["status"] == health.OK
    assert unused["values"]["places"][1]["unused"] is True
    # another tool makes the backups: Home Assistant's settings say nothing
    off = _found(**setup, recurrence="never")["offsite"]
    assert off["status"] == health.OK
    assert not any(p["old"] or p.get("unused") for p in off["values"]["places"])
    new = _found(**_two_places(None))["offsite"]
    assert new["status"] == health.OK
    assert new["values"]["places"][1] == {"agent": "hassio.nas", "date": None, "old": False}
    away = _found(**_two_places(None), agent_errors=["hassio.nas"])
    assert away["offsite"]["values"]["places"][1]["unreachable"] is True
    assert away["agents"]["status"] == health.WARNING
    # an upload that broke off is no copy there
    broken = _two_places(21)
    broken["backups"][0] = _backup(
        10, agents={"cloud.x": True, "hassio.nas": True}, failed=["hassio.nas"]
    )
    assert _found(**broken)["offsite"]["values"]["stale"] == ["hassio.nas"]
    # one place, or everything old: as before
    assert "places" not in _found([_backup(5)])["offsite"]["values"]
    old = _found([_backup(24 * 20)])["offsite"]
    assert old["status"] == health.WARNING and "stale" not in old["values"]
