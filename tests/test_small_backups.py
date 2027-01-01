"""Small backups between the daily ones, and the action that creates a backup."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed
import voluptuous as vol

from custom_components.storage_manager import (
    addons,
    backups,
    database,
    external_backups,
    health,
    safety,
    small_backups,
)
from custom_components.storage_manager.const import CONF_BACKUP_ROTATION, DOMAIN
from custom_components.storage_manager.diagnostics import async_get_config_entry_diagnostics
from custom_components.storage_manager.small_backups import BackupError
from custom_components.storage_manager.store import ManagerData

from .conftest import setup_entry
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("prepared_hass")

NOW = datetime(2026, 12, 25, 12, 52, tzinfo=dt_util.UTC)
HERE, NAS = "hassio.local", "hassio.nas"


@dataclass
class _Backup:
    backup_id: str
    date: str
    agents: dict[str, Any]
    extra_metadata: dict[str, Any] = field(default_factory=dict)
    name: str = "x"
    database_included: bool = False
    homeassistant_included: bool = True
    with_automatic_settings: bool = False
    failed_agent_ids: list[str] = field(default_factory=list)
    failed_folders: list[str] = field(default_factory=list)
    addons: list[Any] = field(default_factory=list)


def _addons(*slugs: str) -> list[Any]:
    return [SimpleNamespace(slug=s) for s in slugs]


class _Manager:
    """The parts of Home Assistant's backup manager that are used."""

    def __init__(self, **kwargs: Any) -> None:
        self.state = "idle"
        self.backup_agents = {
            HERE: SimpleNamespace(name="local"),
            NAS: SimpleNamespace(name="My NAS"),
        }
        self.local_backup_agents: dict[str, Any] = {}
        self.items: dict[str, _Backup] = {}
        self.created: list[dict[str, Any]] = []
        self.deleted: list[tuple[str, list[str]]] = []
        self.down: list[str] = []
        self.next: datetime | None = None
        self.key = "KEY"
        self.fail: Exception | None = None
        self.lose = False
        self.unsaved: set[str] = set()
        self.now = NOW
        self.instance = "HERE"
        for name, value in kwargs.items():
            setattr(self, name, value)

    @property
    def config(self) -> Any:
        create = SimpleNamespace(agent_ids=[HERE], password=self.key, include_database=True)
        schedule = SimpleNamespace(next_automatic_backup=self.next, recurrence="daily")
        return SimpleNamespace(
            data=SimpleNamespace(
                create_backup=create,
                schedule=schedule,
                agents={},
                last_attempted_automatic_backup=None,
                last_completed_automatic_backup=None,
            )
        )

    async def async_create_backup(self, **kwargs: Any) -> None:
        self.created.append(kwargs)
        if self.fail:
            raise self.fail
        if self.lose:
            return
        n = f"new{len(self.created)}"
        up = [a for a in kwargs["agent_ids"] if a not in self.down]
        self.items[n] = _Backup(
            n,
            self.now.isoformat(),
            {a: SimpleNamespace(size=100, protected=True) for a in up},
            {"instance_id": self.instance, **kwargs["extra_metadata"]},
            kwargs["name"],
            kwargs["include_database"],
            failed_agent_ids=[a for a in kwargs["agent_ids"] if a in self.down],
            addons=_addons(*(set(kwargs["include_addons"] or []) - self.unsaved)),
        )

    async def async_get_backups(self) -> tuple[dict[str, _Backup], dict[str, Any]]:
        return dict(self.items), {}

    async def async_delete_backup(self, backup_id: str, *, agent_ids: list[str]) -> dict[str, Any]:
        self.deleted.append((backup_id, sorted(agent_ids)))
        for agent_id in agent_ids:
            del self.items[backup_id].agents[agent_id]
        if not self.items[backup_id].agents:
            del self.items[backup_id]
        return {}

    def add(self, name: str, hours: float, small: bool = True, **kwargs: Any) -> None:
        agents = kwargs.pop("agents", [HERE])
        self.items[name] = _Backup(
            name,
            (NOW - timedelta(hours=hours)).isoformat(),
            {a: SimpleNamespace(size=100, protected=True) for a in agents},
            {
                "instance_id": self.instance,
                **kwargs.pop("meta", {DOMAIN: backups.SMALL} if small else {}),
            },
            name,
            **kwargs,
        )


async def _setup(hass: HomeAssistant, manager: _Manager, **settings: Any) -> Any:
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.small_backups = {"on": True, **settings}
    coordinator.data["disk"]["free"] = 10**11
    return coordinator


@pytest.fixture
def manager() -> Any:
    """A backup manager in place of Home Assistant's."""
    fake = _Manager()
    with (
        patch.object(backups, "backup_manager", return_value=fake),
        patch.object(small_backups.instance_id, "async_get", AsyncMock(return_value="HERE")),
    ):
        yield fake


# ----------------------------------------------------------------------
# the schedule
# ----------------------------------------------------------------------


async def test_made_when_due(hass: HomeAssistant, manager: _Manager) -> None:
    """Configuration only, on this device, with the key of the automatic backups."""
    c = await _setup(hass, manager)
    assert await c.small_backups.async_tick(NOW)
    [made] = manager.created
    assert made["agent_ids"] == [HERE]
    assert made["include_homeassistant"] is True
    assert made["include_database"] is False
    assert (made["include_addons"], made["include_all_addons"], made["include_folders"]) == (
        None,
        False,
        None,
    )
    assert made["password"] == "KEY"
    stored = c.store.data.small_backups
    assert (stored["last"], stored["size"], stored["error"]) == (NOW.isoformat(), 100, None)

    # every four hours, a tick that comes a little early included
    for hours, due in ((1, False), (3, False), (3.9, True)):
        assert await c.small_backups.async_tick(NOW + timedelta(hours=hours)) is due, hours


async def test_off_or_not_now(hass: HomeAssistant, manager: _Manager) -> None:
    """Off, another backup, a running change, or Home Assistant's own backup soon."""
    c = await _setup(hass, manager)
    tick = c.small_backups.async_tick
    c.store.data.small_backups["on"] = False
    assert not await tick(NOW)
    c.store.data.small_backups["on"] = True
    manager.state = "create_backup"
    assert not await tick(NOW)
    manager.state = "idle"
    async with c.lock:
        assert not await tick(NOW)
    manager.next = NOW + timedelta(minutes=40)
    assert not await tick(NOW)
    assert not manager.created
    assert c.store.data.small_backups.get("error") is None, "waiting is no failure"
    manager.next = NOW + timedelta(hours=2)
    assert await tick(NOW)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"fail": RuntimeError("disk on fire")}, "failed"),
        ({"lose": True}, "not_verified"),
        ({"down": [HERE]}, "not_verified"),
        ({"backup_agents": {NAS: SimpleNamespace(name="")}}, "no_location"),
    ],
)
async def test_a_failure_deletes_nothing(
    hass: HomeAssistant, manager: _Manager, change: dict[str, Any], reason: str
) -> None:
    """The reason is kept for the panel, and all older ones stay."""
    c = await _setup(hass, manager, keep=2)
    for i in range(5):
        manager.add(f"s{i}", 4 * i + 4)
    for name, value in change.items():
        setattr(manager, name, value)
    assert not await c.small_backups.async_tick(NOW)
    assert c.store.data.small_backups["error"] == reason
    assert manager.deleted == []
    status = c.small_backups.status()
    assert status["error"] == reason
    # it works again: the note is gone
    fresh = _Manager()
    with patch.object(backups, "backup_manager", return_value=fresh):
        assert await c.small_backups.async_tick(NOW)
    assert c.small_backups.status()["error"] is None


async def test_no_space(hass: HomeAssistant, manager: _Manager) -> None:
    """A nearly full disk gets no backup on top."""
    c = await _setup(hass, manager, size=10**10)
    c.data["disk"]["free"] = 10**10
    assert not await c.small_backups.async_tick(NOW)
    assert c.store.data.small_backups["error"] == "no_space"
    assert not manager.created


async def test_only_its_own_go(hass: HomeAssistant, manager: _Manager) -> None:
    """The number counts small ones; a full or foreign backup is never touched."""
    c = await _setup(hass, manager, keep=3)
    for i in range(5):
        manager.add(f"s{i}", 4 * i + 4)
        manager.add(f"full{i}", 24 * i + 5, small=False, database_included=True)
    manager.add("no date", 99)
    manager.items["no date"].date = "?"
    assert await c.small_backups.async_tick(NOW)
    # the new one and the two before it stay
    assert sorted(manager.deleted) == [("s2", [HERE]), ("s3", [HERE]), ("s4", [HERE])]


async def test_what_went_is_in_the_activity_once_a_day(
    hass: HomeAssistant, manager: _Manager
) -> None:
    """Deleted without asking, so it is listed; one line a day, with the room it made here."""
    c = await _setup(hass, manager, keep=2, agents=[HERE, NAS])
    c.store.data.history.clear()
    c.store.data.freed_total = 0
    for i in range(3):
        manager.add(f"s{i}", 4 * i + 4, agents=[HERE, NAS])
    today = dt_util.now().replace(hour=12)
    with patch.object(dt_util, "utcnow", return_value=dt_util.as_utc(today)):
        await c.small_backups.async_run()  # s1 and s2 go
        c.store.log("rename_followed", 0)
        manager.now = NOW + timedelta(hours=4)
        await c.small_backups.async_run()  # s0 goes
        await _call(hass, series="daily", keep=1)
        manager.now = NOW + timedelta(hours=5)
        await _call(hass, series="daily", keep=1)
    entries = [h for h in c.store.data.history if h["action"] != "rename_followed"]
    assert [(h["action"], h["freed_bytes"], h["details"]) for h in entries] == [
        ("small_backups", 300, {"count": 3, "automatic": True}),
        ("backup_series", 100, {"count": 1, "automatic": True, "series": "daily"}),
    ]
    assert c.store.data.freed_total == 400
    # the next day starts a new line
    with patch.object(dt_util, "now", return_value=today + timedelta(days=1)):
        c.store.log_daily("small_backups", 10, 1)
    assert [h["details"].get("count") for h in c.store.data.history][-1] == 1


async def test_a_place_that_missed_it_keeps_all(hass: HomeAssistant, manager: _Manager) -> None:
    """Each location counts for itself; the one that is down is reported."""
    c = await _setup(hass, manager, keep=2, agents=[HERE, NAS])
    for i in range(3):
        manager.add(f"s{i}", 4 * i + 4, agents=[HERE, NAS])
    manager.down = [NAS]
    assert await c.small_backups.async_tick(NOW)
    assert sorted(manager.deleted) == [("s1", [HERE]), ("s2", [HERE])]
    stored = c.store.data.small_backups
    assert (stored["error"], stored["detail"]) == ("location", NAS)
    assert stored["last"] == NOW.isoformat()


async def test_a_damaged_database_holds_those_with_it(
    hass: HomeAssistant, manager: _Manager
) -> None:
    """An older one may hold the last healthy database; without it, it may go."""
    c = await _setup(hass, manager, keep=2)
    # clean at the last check a month ago: asked again right before older ones go
    c.store.data.integrity = {"result": "ok", "at": time.time() - 30 * 86400}
    manager.add("s0", 4)
    manager.add("with", 8, database_included=True)
    manager.add("without", 12)
    corrupt = {"result": "corrupt", "details": []}
    with (
        patch.object(safety, "integrity_check", return_value=corrupt),
        patch.object(database, "sqlite_path", return_value=Path("/x.db")),
    ):
        assert await c.small_backups.async_tick(NOW)
    assert manager.deleted == [("without", [HERE])]


async def test_chosen_place_is_gone(hass: HomeAssistant, manager: _Manager) -> None:
    """They do not quietly move to this device."""
    c = await _setup(hass, manager, agents=["webdav.gone"])
    assert not await c.small_backups.async_tick(NOW)
    assert c.store.data.small_backups["error"] == "no_location"


# ----------------------------------------------------------------------
# next to the full backups
# ----------------------------------------------------------------------


async def test_they_take_no_place_in_the_rotation(hass: HomeAssistant, manager: _Manager) -> None:
    """A small one with the database is not the backup of its day."""
    c = await _setup(hass, manager)
    for i in range(3):
        manager.add(f"full{i}", 24 * i + 12, small=False, database_included=True)
        manager.add(f"s{i}", 24 * i + 1, database_included=True)
    c.options = {**c.options, CONF_BACKUP_ROTATION: True, "keep_daily": 2, "require_offsite": False}
    c.options |= {"keep_weekly": 1, "keep_monthly": 1}
    listed = await backups.async_list(hass)
    plan = {p["backup_id"]: (p["action"], p["reason"]) for p in c.findings.backup_plan(listed)}
    assert plan["full0"] == ("keep", "newest")
    assert plan["full1"] == ("keep", "daily")
    assert {plan[f"s{i}"] for i in range(3)} == {("keep", "small")}
    # switched off: the rotation takes care of what is left
    c.store.data.small_backups["on"] = False
    plan = {p["backup_id"]: p["reason"] for p in c.findings.backup_plan(listed)}
    assert "small" not in plan.values()


async def test_they_say_nothing_about_the_full_ones(hass: HomeAssistant, manager: _Manager) -> None:
    """Neither the checks nor the safety steps take one for a full backup."""
    manager.add("s0", 0.5, agents=[HERE, NAS], database_included=True)
    info = await health.async_backup_info(hass)
    assert info is not None
    assert info["backups"] == []
    day = timedelta(days=1)
    with patch.object(dt_util, "utcnow", return_value=NOW):
        assert await safety.async_recent_backup(hass, day) is None
    assert await safety.async_backup_size(hass, 7) == (7, "file")
    manager.add("full", 1, small=False, database_included=True)
    with patch.object(dt_util, "utcnow", return_value=NOW):
        assert (await safety.async_recent_backup(hass, day) or {})["backup_id"] == "full"


def _check(**small: Any) -> dict[str, Any]:
    info = {
        "recurrence": "daily",
        "last_attempted": None,
        "last_completed": None,
        "include_database": True,
        "agent_ids": [HERE],
        "protected": {},
        "local_ids": [HERE],
        "agent_errors": [],
        "backups": [],
    }
    state = {"every": 4, "last": None, "error": None, "detail": None, "failed_at": None, **small}
    checks = health.backup_checks(
        info, disk_free=10**12, attestations={}, now=NOW, small=state if small else None
    )
    return next((c for c in checks if c["key"] == "small"), {})


def test_its_own_check() -> None:
    """In time, late, failed, or not made yet."""

    def ago(hours: float) -> str:
        return (NOW - timedelta(hours=hours)).isoformat()

    assert _check() == {}
    assert _check(last=None)["status"] == health.INFO
    assert _check(last=ago(4))["status"] == health.OK
    assert _check(last=ago(10))["status"] == health.OK
    assert _check(last=ago(12))["status"] == health.WARNING
    failed = _check(last=ago(1), error="failed", detail="full", failed_at=ago(0))
    assert failed["status"] == health.WARNING
    assert failed["values"] == {"reason": "failed", "detail": "full", "date": ago(0)}


# ----------------------------------------------------------------------
# settings
# ----------------------------------------------------------------------


async def test_settings_over_the_websocket(
    hass: HomeAssistant, manager: _Manager, hass_ws_client: Any
) -> None:
    """Switched on, changed and tried from the panel; a wrong value changes nothing."""
    entry = await setup_entry(hass)
    c = entry.runtime_data
    client = await hass_ws_client(hass)

    async def ask(command: str, **data: Any) -> dict[str, Any]:
        return await _ws(client, {"type": f"{DOMAIN}/{command}", **data})

    first = (await ask("small_backups"))["result"]
    assert (first["on"], first["every"], first["keep"], first["agents"]) == (False, 4, 12, [HERE])
    assert [p["id"] for p in first["places"]] == [HERE, NAS]
    done = (await ask("small_backups_set", on=True, every=6, agents=[HERE, NAS]))["result"]
    assert (done["on"], done["every"], done["agents"]) == (True, 6, [HERE, NAS])
    for wrong in ({"every": 5}, {"keep": 1}, {"agents": []}, {"agents": ["nowhere"]}):
        assert not (await ask("small_backups_set", **wrong))["success"], wrong
    assert c.small_backups.settings["every"] == 6
    c.data["disk"]["free"] = 10**11
    ran = (await ask("small_backups_run"))["result"]
    assert ran["last"] == NOW.isoformat()
    # kept across a restart, and a damaged file falls back to the defaults
    again = ManagerData.from_dict(c.store.data.as_dict())
    assert again.small_backups["agents"] == [HERE, NAS]
    broken = ManagerData.from_dict({"small_backups": {"every": 5, "keep": True, "on": "yes"}})
    assert not {"every", "keep", "on"} & set(broken.small_backups)


# ----------------------------------------------------------------------
# the action
# ----------------------------------------------------------------------

INSTALLED = [
    {"slug": "core_mariadb", "name": "MariaDB"},
    {"slug": "core_mosquitto", "name": "Mosquitto broker"},
    {"slug": "a0d7b954_grafana", "name": "Grafana"},
]


async def _call(hass: HomeAssistant, **data: Any) -> dict[str, Any]:
    answer = await hass.services.async_call(
        DOMAIN, "create_backup", data, blocking=True, return_response=True
    )
    assert isinstance(answer, dict)
    return answer


async def test_action_takes_all_but_the_excluded(hass: HomeAssistant, manager: _Manager) -> None:
    """Names, slugs and wildcards; places by name; nothing is deleted."""
    await setup_entry(hass)
    with patch.object(addons, "async_installed", AsyncMock(return_value=INSTALLED)):
        answer = await _call(hass)
        assert manager.created[-1]["include_addons"] == sorted(a["slug"] for a in INSTALLED)
        assert [str(f) for f in manager.created[-1]["include_folders"]] == [
            "share",
            "media",
            "addons/local",
        ]
        assert manager.created[-1]["include_database"] is True

        answer = await _call(
            hass,
            name="Trip",
            exclude_addons=["mariadb", "*_grafana", "gone"],
            exclude_folders="media",
            include_database=False,
            locations=["my nas", HERE],
        )
    made = manager.created[-1]
    assert made["name"] == "Trip"
    assert made["include_addons"] == ["core_mosquitto"]
    assert [str(f) for f in made["include_folders"]] == ["share", "addons/local"]
    assert made["agent_ids"] == [NAS, HERE]
    assert answer["not_found"] == ["gone"]
    assert answer["locations"] == [HERE, NAS]
    assert manager.deleted == []


async def test_action_with_only_some(hass: HomeAssistant, manager: _Manager) -> None:
    """Choosing apps leaves out the folders, and the other way round."""
    await setup_entry(hass)
    with patch.object(addons, "async_installed", AsyncMock(return_value=INSTALLED)):
        await _call(hass, include_addons=["core_*"], exclude_addons=["MariaDB"])
        assert manager.created[-1]["include_addons"] == ["core_mosquitto"]
        assert manager.created[-1]["include_folders"] is None
        await _call(hass, include_folders=["share"])
        assert manager.created[-1]["include_addons"] is None
        assert [str(f) for f in manager.created[-1]["include_folders"]] == ["share"]


async def test_action_errors(hass: HomeAssistant, manager: _Manager) -> None:
    """An automation must see that there is no backup."""
    await setup_entry(hass)
    # no Supervisor: a plain call works, apps cannot be chosen
    await _call(hass)
    assert manager.created[-1]["include_addons"] is None
    with pytest.raises(BackupError, match="Supervised"):
        await _call(hass, exclude_addons=["MariaDB"])
    with pytest.raises(BackupError, match="None of the backup locations"):
        await _call(hass, locations=["nowhere"])
    manager.state = "restore_backup"
    with pytest.raises(BackupError, match="already"):
        await _call(hass)
    manager.state = "idle"
    manager.fail = RuntimeError("no room")
    with pytest.raises(HomeAssistantError, match="no room"):
        await _call(hass)
    with (
        patch.object(backups, "backup_manager", return_value=None),
        pytest.raises(BackupError, match="not available"),
    ):
        await _call(hass)


async def test_action_keeps_a_number_of_its_series(hass: HomeAssistant, manager: _Manager) -> None:
    """Only its own series goes, only after a complete new one; without a number nothing."""
    await setup_entry(hass)
    key = backups.META_SERIES
    for i in range(4):
        manager.add(f"d{i}", 24 * i + 1, meta={DOMAIN: "action", key: "daily"})
        manager.add(f"m{i}", 24 * i + 1, meta={DOMAIN: "action", key: "monthly"})
        manager.add(f"s{i}", 24 * i + 1)
        manager.add(f"o{i}", 24 * i + 1, small=False)
    with pytest.raises(BackupError, match="name in series"):
        await _call(hass, keep=2)
    assert not manager.created
    assert (await _call(hass, series="daily"))["deleted"] == []

    manager.fail = RuntimeError("no")
    with pytest.raises(BackupError):
        await _call(hass, series="daily", keep=1)
    assert manager.deleted == []
    manager.fail = None

    # the one before and the new one stay
    answer = await _call(hass, series="daily", keep="2")
    assert sorted(answer["deleted"]) == ["d0", "d1", "d2", "d3"]
    assert {b for b, _ in manager.deleted} == {"d0", "d1", "d2", "d3"}
    # an app is missing in the new one: no complete one goes for it
    manager.unsaved = {"core_mariadb"}
    with patch.object(addons, "async_installed", AsyncMock(return_value=INSTALLED)):
        answer = await _call(hass, series="monthly", keep=1)
    assert (answer["missing_addons"], answer["deleted"]) == (["core_mariadb"], [])
    for wrong in ({"keep": 0, "series": "x"}, {"series": ""}):
        with pytest.raises(vol.Invalid):
            await _call(hass, **wrong)


# ----------------------------------------------------------------------
# a database that is not a file in the configuration folder
# ----------------------------------------------------------------------


async def test_the_database_addon_comes_along(hass: HomeAssistant, manager: _Manager) -> None:
    """With the MariaDB add-on "with the database" means the add-on."""
    c = await _setup(hass, manager, database=True, keep=2, addons=["core_mosquitto", "gone"])
    manager.add("s0", 4)
    manager.add("with", 8, database_included=True, addons=_addons("core_mariadb"))
    manager.add("without", 12, database_included=True)
    with (
        patch.object(database, "database_addon", return_value="core_mariadb"),
        patch.object(database, "in_backup", return_value=True),
        patch.object(small_backups, "async_damaged", AsyncMock(return_value=True)),
        patch.object(addons, "async_installed", AsyncMock(return_value=INSTALLED)),
    ):
        assert c.small_backups.status()["database_addon"] == "core_mariadb"
        assert await c.small_backups.async_tick(NOW)
        assert manager.created[-1]["include_addons"] == ["core_mariadb", "core_mosquitto"]
        # damaged: only the one that really holds the database is kept
        assert manager.deleted == [("without", [HERE])]

        # the action: left out with include_database off, unless it is named
        answer = await _call(hass)
        assert (answer["database"], "core_mariadb" in answer["addons"]) == (True, True)
        answer = await _call(hass, include_database=False)
        assert (answer["database"], "core_mariadb" in answer["addons"]) == (False, False)
        answer = await _call(hass, include_addons=["Grafana"])
        assert answer["addons"] == ["a0d7b954_grafana", "core_mariadb"]
        answer = await _call(hass, include_addons=["MariaDB"], include_database=False)
        assert answer["addons"] == ["core_mariadb"]
        manager.unsaved = {"core_mariadb"}
        assert (await _call(hass))["database"] is False


async def test_a_database_elsewhere_is_never_claimed(
    hass: HomeAssistant, manager: _Manager
) -> None:
    """A server of its own: no backup of Home Assistant holds the history."""
    c = await _setup(hass, manager, database=True)
    with patch.object(database, "in_backup", return_value=False):
        status = c.small_backups.status()
        assert (status["database"], status["database_possible"]) == (False, False)
        assert await c.small_backups.async_tick(NOW)
        assert manager.created[-1]["include_database"] is False
        assert (await _call(hass))["database"] is False


# ----------------------------------------------------------------------
# apps, and failures in a row
# ----------------------------------------------------------------------


async def test_an_app_that_was_not_saved(hass: HomeAssistant, manager: _Manager) -> None:
    """Home Assistant goes on without it: said, and the complete older ones stay."""
    c = await _setup(hass, manager, keep=2, addons=["core_mosquitto"])
    for i in range(3):
        manager.add(f"s{i}", 4 * i + 4)
    manager.unsaved = {"core_mosquitto"}
    with patch.object(addons, "async_installed", AsyncMock(return_value=INSTALLED)):
        assert await c.small_backups.async_tick(NOW)
    stored = c.store.data.small_backups
    assert (stored["error"], stored["detail"]) == ("apps", "core_mosquitto")
    assert manager.deleted == []


async def test_several_failures_are_a_problem(hass: HomeAssistant, manager: _Manager) -> None:
    """Not the first one; the problem sensor and the notifications name it, a success ends it."""
    c = await _setup(hass, manager)
    manager.fail = RuntimeError("no")
    for expected in (False, False, True):
        assert not await c.small_backups.async_tick(NOW)
        assert ("small_backups" in c.problems(10, 10**12, None)) is expected
    c.data = {**c.data, "problems": ["small_backups"]}
    assert c.notifier.current() == {"small_backups": {}}
    title, message = await c.notifier._texts("small_backups", {})
    assert "small backups fail" in title
    assert "nothing was deleted" in message
    c.store.data.small_backups["on"] = False
    assert c.problems(10, 10**12, None) == []
    c.store.data.small_backups["on"] = True
    manager.fail = None
    assert await c.small_backups.async_tick(NOW)
    assert c.problems(10, 10**12, None) == []


# ----------------------------------------------------------------------
# with Home Assistant's own backup manager
# ----------------------------------------------------------------------


async def test_with_the_real_manager(hass: HomeAssistant) -> None:
    """Made, found, counted and thinned out by Home Assistant itself (no Supervisor)."""
    assert await async_setup_component(hass, "backup", {})
    await hass.async_block_till_done()
    entry = await setup_entry(hass)
    c = entry.runtime_data
    c.data["disk"]["free"] = 10**11
    c.small_backups.configure({"on": True, "keep": 2})
    names = [(await c.small_backups.async_run())["backup_id"] for _ in range(3)]
    answer = await _call(hass, name="By hand", include_database=False)
    listed = await backups.async_list(hass)
    assert listed is not None
    left = {b["backup_id"]: b["small"] for b in listed["backups"]}
    assert left == {names[1]: True, names[2]: True, answer["backup_id"]: False}
    assert small_backups.is_small(backups.backup_manager(hass)) is False


async def test_sensor_of_the_last_one(hass: HomeAssistant) -> None:
    """The sensor appears once small backups are in use, and names the time of the last one."""
    entity_id = "sensor.storage_manager_last_small_backup"
    coordinator = (await setup_entry(hass)).runtime_data
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(entity_id) is None
    coordinator.store.data.small_backups = {"on": True}
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "unknown"
    coordinator.store.data.small_backups.update(
        last="2026-12-25T10:52:00+00:00", size=25_000_000, failed_at=None
    )
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    state = hass.states.get(entity_id)
    assert state.state == "2026-12-25T10:52:00+00:00"
    assert state.attributes["device_class"] == "timestamp"
    assert state.attributes["size_bytes"] == 25_000_000


async def test_backups_of_another_installation_stay(hass: HomeAssistant, manager: _Manager) -> None:
    """Two Home Assistants store in one place: each lets only its own go."""
    coordinator = await _setup(hass, manager, keep=2)
    series = {DOMAIN: "action", backups.META_SERIES: "daily"}
    for name, hours, meta in (
        ("theirs1", 30, {DOMAIN: backups.SMALL}),
        ("theirs2", 20, {DOMAIN: backups.SMALL}),
        ("series1", 30, series),
    ):
        manager.add(name, hours, meta={**meta, "instance_id": "THE OTHER HOUSE"})
    manager.add("nobodys", 40, meta={DOMAIN: backups.SMALL, "instance_id": None})
    manager.add("ours1", 25)
    manager.add("ours2", 15)
    await coordinator.small_backups.async_run()
    assert manager.deleted == [("ours1", [HERE])]
    answer = await _call(hass, series="daily", keep=1)
    assert answer["deleted"] == []


async def test_clock_set_back(hass: HomeAssistant, manager: _Manager) -> None:
    """The one just made never goes, and a last one in the future does not end them."""
    coordinator = await _setup(hass, manager, keep=2, last=(NOW + timedelta(days=400)).isoformat())
    manager.add("ahead1", -1000)
    manager.add("ahead2", -2000)
    assert await coordinator.small_backups.async_tick(NOW) is True
    assert "new1" in manager.items
    assert manager.deleted == [("ahead1", [HERE])]


async def test_a_folder_that_failed_keeps_the_older_ones(
    hass: HomeAssistant, manager: _Manager
) -> None:
    """Home Assistant goes on without a folder: reported, and nothing older goes for it."""
    await setup_entry(hass)
    manager.add("good", 24, meta={DOMAIN: "action", backups.META_SERIES: "daily"})
    make = manager.async_create_backup

    async def partly(**kwargs: Any) -> None:
        await make(**kwargs)
        manager.items["new1"].failed_folders = ["media", "ssl"]

    with (
        patch.object(manager, "async_create_backup", partly),
        patch.object(addons, "async_installed", AsyncMock(return_value=[])),
    ):
        answer = await _call(hass, series="daily", keep=1)
    assert answer["missing_folders"] == ["media", "ssl"]
    assert "media" not in answer["folders"] and "share" in answer["folders"]
    assert answer["deleted"] == [] and manager.deleted == []


@pytest.mark.parametrize("small_on", [True, False])
def test_small_ones_never_take_the_place_of_a_full_one(small_on: bool) -> None:
    """Also switched off, and with the database in them: the full ones keep their own days."""

    def item(name: str, hours: float, small: bool) -> dict[str, Any]:
        return {
            "backup_id": name,
            "name": name,
            "date": (NOW - timedelta(hours=hours)).isoformat(),
            "local_agents": [HERE],
            "remote_agents": [],
            "full": True,
            "small": small,
        }

    listed = [item(f"full{n}", 24 * n + 8, False) for n in range(3)]
    listed += [item(f"small{n}", 4 * n, True) for n in range(18)]
    plan = backups.plan_rotation(
        listed,
        keep_daily=3,
        keep_weekly=0,
        keep_monthly=0,
        require_offsite=False,
        small_on=small_on,
    )
    kept = {p["name"] for p in plan if p["action"] == "keep"}
    assert {"full0", "full1", "full2"} <= kept
    # switched off, the small ones are thinned by their own days
    assert len({n for n in kept if n.startswith("small")}) == (18 if small_on else 3)


async def test_a_removed_app_keeps_its_last_backup(hass: HomeAssistant, manager: _Manager) -> None:
    """Uninstalled, still chosen: the backups go on, and the newest copy with it stays."""
    c = await _setup(hass, manager, keep=1, addons=["core_mosquitto", "gone"])
    for hours in (4, 8, 12):
        manager.add(f"s{hours}", hours, addons=_addons("gone"))
    with patch.object(addons, "async_installed", AsyncMock(return_value=INSTALLED)):
        assert await c.small_backups.async_tick(NOW)
    assert manager.created[-1]["include_addons"] == ["core_mosquitto"]
    assert [name for name, _ in manager.deleted] == ["s8", "s12"]
    status = c.small_backups.status()
    assert (status["gone_addons"], status["error"]) == (["gone"], None)


async def test_a_chosen_place_that_is_away_is_said(hass: HomeAssistant, manager: _Manager) -> None:
    """Signed out: the one here is made, the missing copy counts as a failure."""
    c = await _setup(hass, manager, agents=[HERE, "webdav.gone"])
    assert await c.small_backups.async_tick(NOW)
    stored = c.store.data.small_backups
    assert (stored["error"], stored["detail"], stored["failures"]) == ("location", "webdav.gone", 1)


async def test_a_series_keeps_the_old_ones_while_an_app_is_missing(
    hass: HomeAssistant, manager: _Manager
) -> None:
    """An app that is called something else now: said, and nothing older goes."""
    await setup_entry(hass)
    series = {DOMAIN: backups.CHOSEN, backups.META_SERIES: "daily"}
    manager.add("old", 24, meta=series, addons=_addons("a0d7b954_grafana"))
    call = {"series": "daily", "keep": 1, "include_addons": ["Grafana Labs"]}
    with patch.object(addons, "async_installed", AsyncMock(return_value=INSTALLED)):
        answer = await _call(hass, **call)
    assert (answer["not_found"], answer["deleted"], manager.deleted) == (["Grafana Labs"], [], [])


async def test_the_action_waits_for_the_supervisor(hass: HomeAssistant, manager: _Manager) -> None:
    """No list of apps: no backup that only looks complete."""
    await setup_entry(hass)
    manager.add("old", 24, meta={DOMAIN: backups.CHOSEN, backups.META_SERIES: "daily"})
    with (
        patch.object(small_backups, "is_hassio", return_value=True),
        patch.object(addons, "async_installed", AsyncMock(return_value=None)),
        pytest.raises(BackupError) as err,
    ):
        await _call(hass, series="daily", keep=1)
    assert err.value.reason == "supervisor"
    assert (manager.created, manager.deleted) == ([], [])


async def test_what_protects_a_deletion_is_our_own_and_stays(
    hass: HomeAssistant, manager: _Manager
) -> None:
    """Not another installation's, not a small one, not one a series deletes again."""
    now = dt_util.utcnow()
    age = (NOW - now).total_seconds() / 3600
    manager.add("series", age + 0.05, meta={backups.META_SERIES: "daily"}, database_included=True)
    manager.add("small", age, database_included=True)
    manager.add("holiday home", age, small=False, database_included=True)
    manager.items["holiday home"].extra_metadata["instance_id"] = "THERE"
    assert await safety.async_recent_backup(hass) is None
    manager.items["holiday home"].agents[HERE].size = 9000
    assert await safety.async_backup_size(hass, 7) == (110, "previous")  # the series one
    manager.add("own", age, small=False, database_included=True)
    found = await safety.async_recent_backup(hass)
    assert found is not None
    assert found["name"] == "own"
    # without an id (the action hassio.backup_full) it may be the holiday home's
    del manager.items["own"].extra_metadata["instance_id"]
    assert await safety.async_recent_backup(hass) is None
    assert await safety.async_backup_size(hass, 7) == (110, "previous")


async def test_backups_of_the_action_do_not_take_the_day_of_a_full_one(
    hass: HomeAssistant, manager: _Manager
) -> None:
    """The action may leave apps out: its backups follow the schedule on their own."""
    for day in range(6):
        manager.add(f"full{day}", 24 * day + 3, small=False, database_included=True)
        manager.add(
            f"act{day}", 24 * day + 1, meta={DOMAIN: backups.CHOSEN}, database_included=True
        )
    listed = await backups.async_list(hass)
    assert listed is not None
    plan = backups.plan_rotation(
        listed["backups"], keep_daily=3, keep_weekly=0, keep_monthly=0, require_offsite=False
    )
    kept = {i["name"] for i in plan if i["action"] == "keep"}
    assert kept == {"full0", "full1", "full2", "act0", "act1", "act2"}


async def test_encrypted_also_while_the_usual_place_is_away(
    hass: HomeAssistant, manager: _Manager
) -> None:
    """The cloud signed out: the copy on the NAS still gets the key of the automatic backups."""
    c = await _setup(hass, manager, agents=[NAS])
    del manager.backup_agents[HERE]  # where the automatic backups go
    assert await c.small_backups.async_tick(NOW)
    await _call(hass, locations=[NAS])
    assert [(m["agent_ids"], m["password"]) for m in manager.created] == [([NAS], "KEY")] * 2


async def test_the_hour_makes_one(hass: HomeAssistant, manager: _Manager) -> None:
    """The schedule itself: at minute 52, and at no other."""
    # not while the real clock passes it: the run would then be due during the test
    while (
        abs((dt_util.utcnow() - dt_util.utcnow().replace(minute=52, second=0)).total_seconds()) < 5
    ):
        await asyncio.sleep(1)
    await _setup(hass, manager)
    due = dt_util.utcnow().replace(minute=52, second=0, microsecond=0)
    if due <= dt_util.utcnow():
        due += timedelta(hours=1)
    async_fire_time_changed(hass, due - timedelta(seconds=5))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert manager.created == []
    async_fire_time_changed(hass, due + timedelta(seconds=1))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(manager.created) == 1


async def test_a_reload_stops_it(hass: HomeAssistant, manager: _Manager) -> None:
    """Closed: none is started, and one that was running deletes nothing any more."""
    c = await _setup(hass, manager, keep=1)
    manager.add("old", 4)
    create = manager.async_create_backup

    async def reload_meanwhile(**kwargs: Any) -> None:
        await create(**kwargs)
        await c.lock.async_close()

    with patch.object(manager, "async_create_backup", reload_meanwhile):
        await c.small_backups.async_run()
    assert manager.deleted == []
    assert not await c.small_backups.async_tick(NOW + timedelta(days=1))
    assert len(manager.created) == 1


async def test_switched_on_again_starts_without_old_failures(
    hass: HomeAssistant, manager: _Manager
) -> None:
    """Three failures, off, and on again a month later: no problem yet."""
    c = await _setup(hass, manager, failures=3, error="failed", detail="x")
    assert c.small_backups.failing
    c.small_backups.configure({"keep": 5})
    assert c.small_backups.failing, "another number settles nothing"
    c.small_backups.configure({"on": False})
    c.small_backups.configure({"on": True})
    assert not c.small_backups.failing
    assert c.small_backups.status()["error"] is None


async def test_the_action_keeps_the_healthy_one(hass: HomeAssistant, manager: _Manager) -> None:
    """A damaged database: an older backup of the series may hold the last good copy."""
    await setup_entry(hass)
    series = {DOMAIN: backups.CHOSEN, backups.META_SERIES: "daily"}
    manager.add("with", 24, meta=series, database_included=True)
    manager.add("without", 48, meta=series, database_included=False)
    corrupt = {"result": "corrupt", "details": []}
    with (
        patch.object(safety, "integrity_check", return_value=corrupt),
        patch.object(database, "sqlite_path", return_value=Path("/x.db")),
    ):
        answer = await _call(hass, series="daily", keep=1)
    assert answer["deleted"] == ["without"]


async def test_diagnostics_leave_the_places_out(hass: HomeAssistant, manager: _Manager) -> None:
    """The names of network storage are the user's; how many is enough."""
    c = await _setup(hass, manager, agents=[NAS], detail="x")
    found = (await async_get_config_entry_diagnostics(hass, c.config_entry))["small_backups"]
    assert found["agents"] == 1
    assert "detail" not in found


@pytest.mark.parametrize(
    "lesser",
    [
        {"series": "zigbee"},
        {"include_addons": ["Zigbee2MQTT"]},
        {"include_database": False},
        {"exclude_folders": ["media"]},
    ],
)
async def test_every_kind_of_the_action_keeps_its_own_days(
    hass: HomeAssistant, manager: _Manager, lesser: dict[str, Any]
) -> None:
    """A smaller one made later the same day must not push out the full ones."""
    await setup_entry(hass)
    names = []
    with patch.object(addons, "async_installed", AsyncMock(return_value=INSTALLED)):
        for day in range(5, -1, -1):
            for kind, hours, call in (("full", 3, {}), ("less", 1, lesser)):
                manager.now = NOW - timedelta(hours=24 * day + hours)
                await _call(hass, name=f"{kind}{day}", **call)
                names.append(f"{kind}{day}")
        listed = await backups.async_list(hass)
    assert listed is not None
    assert {i["name"] for i in listed["backups"]} == set(names)
    plan = backups.plan_rotation(
        listed["backups"], keep_daily=3, keep_weekly=0, keep_monthly=0, require_offsite=False
    )
    kept = {i["name"] for i in plan if i["action"] == "keep"}
    assert kept == {f"{kind}{day}" for kind in ("full", "less") for day in range(3)}


async def test_an_app_installed_later_makes_no_other_kind(
    hass: HomeAssistant, manager: _Manager
) -> None:
    """The same call is the same kind, whatever is installed: old ones still go."""
    await setup_entry(hass)
    for installed in (INSTALLED[:1], INSTALLED):
        manager.now += timedelta(hours=1)
        with patch.object(addons, "async_installed", AsyncMock(return_value=installed)):
            await _call(hass)
    listed = await backups.async_list(hass)
    assert listed is not None
    assert len({i["chosen"] for i in listed["backups"]}) == 1


async def test_the_database_is_checked_only_when_a_copy_of_it_would_go(
    hass: HomeAssistant, manager: _Manager
) -> None:
    """The check reads the whole file: not for backups that hold only the configuration."""
    c = await _setup(hass, manager, keep=1)
    manager.add("old", 4)
    asked = AsyncMock(return_value=True)
    with patch.object(small_backups, "async_damaged", asked):
        assert await c.small_backups.async_tick(NOW)
        assert [name for name, _ in manager.deleted] == ["old"]
        asked.assert_not_awaited()
        manager.add("with", 3, database_included=True)
        await c.small_backups.async_run()
    asked.assert_awaited_once()
    assert "with" in manager.items


async def test_other_settings_while_a_chosen_place_is_away(
    hass: HomeAssistant, manager: _Manager
) -> None:
    """The NAS is off: its choice stays, and the number can still be changed."""
    c = await _setup(hass, manager, agents=[HERE, "webdav.gone"])
    status = c.small_backups.configure({"keep": 5, "agents": [HERE, "webdav.gone"]})
    assert (status["keep"], status["agents"]) == (5, [HERE, "webdav.gone"])
    with pytest.raises(BackupError):
        c.small_backups.configure({"agents": [HERE, "webdav.never"]})


@pytest.mark.parametrize("second", ["timeout", "error"])
async def test_damaged_stays_damaged_until_a_check_says_otherwise(
    hass: HomeAssistant, manager: _Manager, second: str
) -> None:
    """A check that ran out of time on a slow card must not let the last healthy copy go."""
    c = await _setup(hass, manager, keep=1)
    manager.add("healthy", 4, database_included=True)
    c.store.data.integrity = {"result": "corrupt", "details": ["x"], "at": 1.0}
    with patch.object(database, "sqlite_path", return_value=Path("/x.db")):
        with patch.object(
            safety, "integrity_check", return_value={"result": second, "details": []}
        ):
            assert await c.small_backups.async_tick(NOW)
        assert manager.deleted == []
        assert c.store.data.integrity["result"] == "corrupt", "the other runs wait as well"
        with patch.object(safety, "integrity_check", return_value={"result": "ok", "details": []}):
            await c.small_backups.async_run()
    assert c.store.data.integrity["result"] == "ok"
    assert "healthy" not in manager.items


async def test_a_check_that_fails_lets_nothing_go(hass: HomeAssistant, manager: _Manager) -> None:
    """The file cannot be read: older copies of it stay; out of time alone is no sign of damage."""
    c = await _setup(hass, manager, keep=1)
    manager.add("old", 4, database_included=True)
    with patch.object(database, "sqlite_path", return_value=Path("/x.db")):
        with patch.object(
            safety, "integrity_check", return_value={"result": "error", "details": []}
        ):
            await c.small_backups.async_run()
        assert manager.deleted == []
        with patch.object(
            safety, "integrity_check", return_value={"result": "timeout", "details": []}
        ):
            await c.small_backups.async_run()
    assert "old" not in manager.items


async def test_the_action_names_an_automatic_place_that_is_away(
    hass: HomeAssistant, manager: _Manager
) -> None:
    """Without locations it goes where the automatic ones go; what is not there is said."""
    await setup_entry(hass)
    del manager.backup_agents[HERE]
    manager.backup_agents["backup.local"] = SimpleNamespace(name="local")
    answer = await _call(hass)
    assert (answer["locations"], answer["failed_locations"]) == (["backup.local"], [HERE])


def test_a_removed_app_is_remembered() -> None:
    """The note in the plan is still there after a restart."""
    stored = ManagerData.from_dict({"small_backups": {"gone_addons": ["x", 5]}}).as_dict()
    assert stored["small_backups"]["gone_addons"] == ["x"]


async def test_what_the_dialog_needs_to_say_what_goes(
    hass: HomeAssistant, manager: _Manager
) -> None:
    """How many small ones lie at each location, and whether they are readable there."""
    c = await _setup(hass, manager, on=False)
    manager.add("a", 1, agents=[HERE, NAS])
    manager.add("b", 2, agents=[NAS])
    manager.add("holiday home", 3, agents=[NAS])
    manager.items["holiday home"].extra_metadata["instance_id"] = "THERE"
    manager.add("full", 4, small=False, agents=[NAS])
    listed = await backups.async_list(hass)
    assert listed is not None
    assert listed["small"] == {HERE: 1, NAS: 2}
    assert c.small_backups.status()["encrypted"] is True
    manager.key = None
    assert c.small_backups.status()["encrypted"] is False


async def test_the_activity_says_what_the_thinning_did(
    hass: HomeAssistant, manager: _Manager
) -> None:
    """The names of what went; or which location did not answer, so nothing went."""
    entry = await setup_entry(
        hass, {CONF_BACKUP_ROTATION: True, "keep_daily": 1, "keep_weekly": 0, "keep_monthly": 0}
    )
    c = entry.runtime_data
    for day in range(3):
        manager.add(f"full{day}", 24 * day, small=False, agents=[HERE, NAS], database_included=True)
    with patch.object(
        manager, "async_get_backups", AsyncMock(return_value=(manager.items, {NAS: 1}))
    ):
        await c.cleanup.async_clean(["backups"], automatic=True)
    assert c.store.data.history[-1]["details"]["deleted"] == {"backups_skipped": [NAS]}
    assert manager.deleted == []
    await c.cleanup.async_clean(["backups"], automatic=True)
    assert c.store.data.history[-1]["details"]["deleted"] == {
        "backups": ["full1", "full2"],
        "backups_count": 2,
    }


async def test_health_sees_what_is_in_the_backups(hass: HomeAssistant, manager: _Manager) -> None:
    """From the backup manager to the checks: the configuration, the apps, the small ones."""
    c = await _setup(hass, manager, on=False)
    now = dt_util.utcnow()
    age = (NOW - now).total_seconds() / 3600
    manager.add("app only", age, small=False, agents=[HERE, NAS], database_included=True)
    manager.items["app only"].homeassistant_included = False
    manager.add("small", age, agents=[NAS])
    create = SimpleNamespace(
        agent_ids=[HERE],
        password="KEY",  # noqa: S106 - a test value
        include_database=True,
        include_all_addons=False,
        include_addons=["core_mosquitto"],
    )
    config = manager.config
    config.data.create_backup = create
    apps = {"items": [{"slug": a["slug"]} for a in INSTALLED]}

    async def checks() -> dict[str, Any]:
        c.invalidate("backups", "backup_info", "health")
        await c.async_refresh()
        c.data["addons"] = apps
        found = await c.health.async_health()
        return {i["key"]: i for i in found["backups"]["checks"]}

    with patch.object(_Manager, "config", config):
        found = await checks()
        assert found["newest"]["values"] == {"partial": True}
        assert found["apps_included"]["values"]["count"] == len(INSTALLED) - 1
        assert c.data["backups"]["small"] == {NAS: 1}
        # an old one with the configuration: that is the newest, however old
        manager.add("full", age + 24 * 30, small=False, database_included=True)
        create.include_all_addons = True
        found = await checks()
        assert found["newest"]["status"] == "warning"
        assert "partial" not in found["newest"]["values"]
        assert "apps_included" not in found
        # the configuration without the database: said as that
        manager.items["full"].database_included = False
        found = await checks()
        assert (found["newest"]["status"], found["newest"]["values"]) == ("error", {})


async def test_nothing_readable_leaves_this_device(hass: HomeAssistant, manager: _Manager) -> None:
    """Home Assistant's backup setup never done: no key, and it would upload as it is."""
    manager.key = None
    c = await _setup(hass, manager, agents=[HERE, NAS])
    assert await c.small_backups.async_tick(NOW)
    assert manager.created[-1]["agent_ids"] == [HERE]
    assert (c.small_backups.status()["error"], c.small_backups.status()["detail"]) == (
        "no_key",
        NAS,
    )
    # a disk plugged into this device is no foreign place, whatever its name
    manager.backup_agents["usb.disk"] = SimpleNamespace(name="USB")
    manager.local_backup_agents["usb.disk"] = object()
    c.store.data.small_backups["agents"] = ["usb.disk"]
    await c.small_backups.async_run()
    assert manager.created.pop()["agent_ids"] == ["usb.disk"]
    c.store.data.small_backups["agents"] = [NAS]
    with pytest.raises(BackupError) as err:
        await c.small_backups.async_run()
    assert (err.value.reason, err.value.detail) == ("no_key", NAS)
    assert c.small_backups.status()["error"] == "no_key"
    with pytest.raises(BackupError) as err:
        await _call(hass, locations=[HERE, NAS])
    assert err.value.reason == "no_key"
    assert len(manager.created) == 1
    await _call(hass, locations=[HERE])
    assert manager.created[-1]["agent_ids"] == [HERE]


async def test_one_that_is_not_found_is_not_made_again_every_hour(
    hass: HomeAssistant, manager: _Manager
) -> None:
    """Stored perhaps, but the list does not show it: the next one at its time."""
    c = await _setup(hass, manager, every=12)
    manager.lose = True
    now = dt_util.utcnow()
    assert not await c.small_backups.async_tick(now)
    for hours in (1, 2, 11):
        assert not await c.small_backups.async_tick(now + timedelta(hours=hours))
    assert len(manager.created) == 1
    manager.lose = False
    assert await c.small_backups.async_tick(now + timedelta(hours=12))
    assert "tried" not in c.store.data.small_backups
    # any other failure is tried again the next hour
    manager.fail = RuntimeError("x")
    later = dt_util.utcnow() + timedelta(days=2)
    assert not await c.small_backups.async_tick(later)
    assert not await c.small_backups.async_tick(later + timedelta(hours=1))
    assert len(manager.created) == 4


async def test_a_location_that_signs_out_while_thinning(
    hass: HomeAssistant, manager: _Manager
) -> None:
    """One copy cannot go: the others do, and the new backup counts as made."""
    c = await _setup(hass, manager, keep=1)
    for hours in (4, 8):
        manager.add(f"s{hours}", hours)
    real = manager.async_delete_backup

    async def delete(backup_id: str, *, agent_ids: list[str]) -> dict[str, Any]:
        if backup_id == "s4":
            raise KeyError("gone")
        return await real(backup_id, agent_ids=agent_ids)

    with patch.object(manager, "async_delete_backup", delete):
        await c.small_backups.async_run()
    assert [name for name, _ in manager.deleted] == ["s8"]
    assert c.small_backups.status()["error"] is None
    assert c.store.data.history[-1]["details"]["count"] == 1


@pytest.mark.parametrize("wrong", ["database", "homeassistant", "place"])
async def test_only_a_complete_one_counts_as_made(
    hass: HomeAssistant, manager: _Manager, wrong: str
) -> None:
    """Found in the list, but without what was asked for: older ones stay."""
    c = await _setup(hass, manager, keep=1, database=True, agents=[HERE, NAS])
    manager.add("old", 4, agents=[HERE, NAS], database_included=True)
    create = manager.async_create_backup

    async def make(**kwargs: Any) -> None:
        await create(**kwargs)
        new = manager.items["new1"]
        if wrong == "database":
            new.database_included = False
        elif wrong == "homeassistant":
            new.homeassistant_included = False
        else:
            new.failed_agent_ids = [NAS]  # listed there, but not stored whole

    with patch.object(manager, "async_create_backup", make):
        if wrong == "place":
            made = await c.small_backups.async_run()
            assert (made["locations"], made["failed_locations"]) == ([HERE], [NAS])
            assert manager.deleted == [("old", [HERE])]
        else:
            with pytest.raises(BackupError) as err:
                await c.small_backups.async_run()
            assert err.value.reason == "not_verified"
            assert manager.deleted == []


async def test_backups_from_before_the_damage_stay(
    hass: HomeAssistant, manager: _Manager, tmp_path: Path
) -> None:
    """Home Assistant put the damaged file aside: the new one is healthy, and empty."""
    c = await _setup(hass, manager, keep=1, database=True)
    damaged = NOW - timedelta(hours=10)
    copy = tmp_path / f"home-assistant_v2.db.corrupt.{damaged.isoformat()}"
    copy.touch()
    for hours in (2, 6, 12, 16, 40, 200, 300):
        manager.add(f"s{hours}", hours, database_included=True)
    healthy = {"result": "ok", "details": []}
    with (
        patch.object(database, "sqlite_path", return_value=tmp_path / "home-assistant_v2.db"),
        patch.object(safety, "integrity_check", return_value=healthy),
    ):
        await c.small_backups.async_run()
        # right before it, a day before it, a week before it
        assert {"s12", "s40", "s200"} <= set(manager.items)
        assert not {"s2", "s6", "s16", "s300"} & set(manager.items)
        # the thinning holds them as well
        listed = await backups.async_list(hass)
        assert listed is not None
        plan = backups.plan_rotation(
            [{**b, "small": False} for b in listed["backups"]],
            keep_daily=1,
            keep_weekly=0,
            keep_monthly=0,
            require_offsite=False,
            damaged=listed["damaged"],
        )
        held = {i["name"] for i in plan if i["reason"] == "before_damage"}
        assert held == {"s12", "s40", "s200"}
        copy.unlink()  # the user deleted the damaged copy
        await c.small_backups.async_run()
    assert not {"s12", "s40", "s200"} & set(manager.items)


def _plan(kinds: dict[str, dict[str, Any]], days: range, **keep: int) -> dict[str, list[int]]:
    """Which days stay, per kind of backup; one of each kind a day, the first kind earliest."""
    items = []
    for day in days:
        for hour, (kind, values) in enumerate(kinds.items()):
            when = NOW - timedelta(days=day) - timedelta(hours=8 - hour)
            if day % values.get("every", 1):
                continue
            items.append(
                {
                    "backup_id": f"{kind}{day}",
                    "name": kind,
                    "day": day,
                    "date": when.isoformat(),
                    "local_agents": [HERE],
                    "remote_agents": [],
                    "local_size": 1,
                    "full": True,
                    **values,
                }
            )
    plan = backups.plan_rotation(
        items,
        **{"keep_daily": 3, "keep_weekly": 0, "keep_monthly": 0, **keep},
        require_offsite=False,
    )
    return {k: [i["day"] for i in plan if i["name"] == k and i["action"] == "keep"] for k in kinds}


def test_a_backup_without_apps_takes_no_day_of_a_complete_one() -> None:
    """Before every cleanup, or made by hand: later the same day, and with less in it."""
    complete, bare = {"apps": True}, {"apps": False}
    before = {"apps": False, "before_cleanup": True}
    found = _plan({"complete": complete, "bare": bare, "before": before}, range(10))
    assert found == {"complete": [0, 1, 2], "bare": [0, 1, 2], "before": [0, 1, 2]}
    # rarely made ones do not pile up beside the complete ones: the newest, no more
    found = _plan({"complete": complete, "before": {**before, "every": 5}}, range(20))
    assert found == {"complete": [0, 1, 2], "before": [0]}
    # nor do they shorten how far back the complete ones go
    found = _plan({"complete": {**complete, "every": 5}, "before": before}, range(20))
    assert found["complete"] == [0, 5, 10]
    # nothing else there: they keep the schedule on their own
    assert _plan({"before": before}, range(10)) == {"before": [0, 1, 2]}


async def test_the_nightly_thinning_from_the_manager_to_what_is_left(
    hass: HomeAssistant, manager: _Manager, tmp_path: Path
) -> None:
    """Complete ones, one before each cleanup, one bare by hand, and an old damage."""
    options = {
        CONF_BACKUP_ROTATION: True,
        "keep_daily": 2,
        "keep_weekly": 0,
        "keep_monthly": 0,
        "require_offsite": False,
    }
    c = (await setup_entry(hass, options)).runtime_data
    full = {"small": False, "database_included": True}
    for day in range(6):
        manager.add(f"complete{day}", 24 * day + 9, addons=_addons("mqtt"), **full)
        manager.add(f"bare{day}", 24 * day + 8, **full)
        manager.add(f"cleanup{day}", 24 * day + 7, meta={DOMAIN: backups.BEFORE_CLEANUP}, **full)
    damage = NOW - timedelta(days=30)
    manager.add("healthy", 24 * 31, addons=_addons("mqtt"), **full)
    manager.add("older", 24 * 60, addons=_addons("mqtt"), **full)
    (tmp_path / f"ha.db.corrupt.{damage.isoformat()}").touch()
    with (
        patch.object(database, "sqlite_path", return_value=tmp_path / "ha.db"),
        patch.object(safety, "integrity_check", return_value={"result": "ok", "details": []}),
    ):
        await c.cleanup.async_clean(["backups"], automatic=True)
    kept = {f"{kind}{day}" for kind in ("complete", "bare", "cleanup") for day in range(2)}
    # "older" is the newest from a week before the damage
    assert set(manager.items) == {*kept, "healthy", "older"}


async def test_what_is_held_after_a_damage_is_looked_at_per_location(
    hass: HomeAssistant, manager: _Manager, tmp_path: Path
) -> None:
    """The NAS has its own newest one; one without the database protects nothing."""
    c = await _setup(hass, manager, keep=1, agents=[HERE, NAS])
    damaged = NOW - timedelta(hours=10)
    (tmp_path / f"ha.db.corrupt.{damaged.isoformat()}").touch()
    (tmp_path / "ha.db.corrupt.2026-13-45T10:00:00").symlink_to(tmp_path / "nowhere")
    manager.add("here", 11, agents=[HERE], database_included=True)
    manager.add("nas", 13, agents=[NAS], database_included=True)
    manager.add("configuration only", 10.5, agents=[HERE, NAS])
    with (
        patch.object(database, "sqlite_path", return_value=tmp_path / "ha.db"),
        patch.object(safety, "integrity_check", return_value={"result": "ok", "details": []}),
    ):
        assert await backups.async_damage_times(hass) == [damaged]
        await c.small_backups.async_run()
    assert set(manager.items) == {"here", "nas", "new1"}


async def test_diagnostics_hold_no_names_of_backups(hass: HomeAssistant, manager: _Manager) -> None:
    """They are posted in issues: numbers are enough."""
    c = (await setup_entry(hass, {CONF_BACKUP_ROTATION: True, "keep_daily": 1})).runtime_data
    for day in range(40):
        manager.add(f"Private {day}", 24 * day, small=False, agents=[HERE, NAS])
    manager.add("small", 1, agents=[NAS])
    manager.next = None
    await c.cleanup.async_clean(["backups"], automatic=True)
    with patch.object(
        manager, "async_get_backups", AsyncMock(return_value=(manager.items, {NAS: 1}))
    ):
        await c.cleanup.async_clean(["backups"], automatic=True)
    c.store.log("cleanup", 0, {"targets": ["backups"], "failed": "/backup/Private_7.tar"})
    c.store.log_daily("backup_series", 1, 1, series="private series")
    c.invalidate("backups")
    await c.async_refresh()
    found = await async_get_config_entry_diagnostics(hass, c.config_entry)
    text = str(found)
    assert "Private" not in text
    assert "private series" not in text
    assert NAS not in text
    assert found["data"]["backups"]["small"] == [1]
    skipped, thinned = found["history"][-3], found["history"][-4]
    assert skipped["details"]["deleted"] == {"backups_skipped": 1}
    assert (
        thinned["details"]["deleted"]["backups"] == thinned["details"]["deleted"]["backups_count"]
    )


async def test_an_app_that_counts_them_is_named(
    hass: HomeAssistant, manager: _Manager, hass_ws_client: Any
) -> None:
    """Before they are switched on, and in the checks while they are on."""
    entry = await setup_entry(hass)
    c = entry.runtime_data
    client = await hass_ws_client(hass)
    counted = {"slug": "x_hassio_google_drive_backup", "read": True}
    found = AsyncMock(return_value=counted)

    async def checks() -> dict[str, Any]:
        health_now = await c.health.async_health(force=True)
        return {i["key"]: i for i in health_now["backups"]["checks"]}

    with patch.object(external_backups, "async_counts_ours", found):
        asked = await _ws(client, {"type": f"{DOMAIN}/small_backups"})
        assert asked["result"]["counted_by"] == counted
        assert "small_counted" not in await checks(), "they are off: nothing to push out"
        done = await _ws(
            client, {"type": f"{DOMAIN}/small_backups_set", "on": True, "accept_counted": True}
        )
        assert done["result"]["counted_by"] == counted
        check = (await checks())["small_counted"]
        assert (check["status"], check["values"]) == (health.WARNING, counted)
        hidden: dict[str, str] = {}
        assert health.hide([check], "small_counted", hidden)
        # its settings cannot be read for a while: nothing new
        unread = {**check, "values": {**counted, "read": False}}
        assert not health.mark_hidden([unread], hidden)
        # "may count them" was hidden, now it is certain
        unsure = {"small_counted": "unread"}
        assert health.mark_hidden([check], unsure)
        assert "hidden" not in check
        # not on this device: the app does not see them
        manager.backup_agents["cloud.x"] = SimpleNamespace(name="x")
        c.small_backups.configure({"agents": ["cloud.x"]})
        assert "small_counted" not in await checks()
        c.small_backups.configure({"agents": [HERE]})
        # no app list is no finding, and has no app to open
        found.return_value = {"slug": None, "read": False}
        c.invalidate("counted_by")
        assert "small_counted" not in await checks()
        found.return_value = None  # its setting is on now
        assert "small_counted" not in await checks()


async def test_small_backups_an_app_counts_need_a_yes(
    hass: HomeAssistant, manager: _Manager, hass_ws_client: Any
) -> None:
    """The app deletes full backups for them: not switched on, and not moved to
    where it sees them, without a yes of its own (#26)."""
    c = (await setup_entry(hass)).runtime_data
    client = await hass_ws_client(hass)
    found = AsyncMock(return_value={"slug": "x_hassio_google_drive_backup", "read": True})
    cloud = "cloud.x"
    manager.backup_agents[cloud] = SimpleNamespace(name="x")

    async def save(**changes: Any) -> dict[str, Any]:
        return await _ws(client, {"type": f"{DOMAIN}/small_backups_set", **changes})

    with patch.object(external_backups, "async_counts_ours", found):
        refused = await save(on=True, agents=[NAS])
        assert not refused["success"]
        assert refused["error"]["message"] == "small_counted"
        assert not c.small_backups.on
        # settings alone delete nothing, and in a cloud the app does not see them
        assert (await save(every=4))["success"]
        assert (await save(on=True, agents=[cloud]))["success"]
        assert not (await save(agents=[cloud, NAS]))["success"]
        assert c.store.data.small_backups["agents"] == [cloud]
        assert (await save(agents=[cloud, NAS], accept_counted=True))["success"]
        assert "accept_counted" not in c.store.data.small_backups
        # they run there already: a change does not ask again
        assert (await save(keep=8))["success"]
        assert (await save(on=False))["success"]
        assert not (await save(on=True))["success"], "a new start asks again"
        # its setting was changed a moment ago: asked now, not taken from before
        found.return_value = None
        assert (await save(on=True))["success"]


async def test_the_dialog_reads_the_apps_setting_anew(
    hass: HomeAssistant, manager: _Manager, hass_ws_client: Any
) -> None:
    """A setting changed in the app a moment ago shows, also in the checks (#26)."""
    c = (await setup_entry(hass)).runtime_data
    client = await hass_ws_client(hass)
    counted = {"slug": "x_hassio_google_drive_backup", "read": True}
    found = AsyncMock(return_value=None)

    async def warned() -> bool:
        checks = (await c.health.async_health())["backups"]["checks"]
        return "small_counted" in [i["key"] for i in checks]

    with patch.object(external_backups, "async_counts_ours", found):
        c.small_backups.configure({"on": True, "agents": [NAS]})
        assert not await warned()
        found.return_value = counted
        asked = await _ws(client, {"type": f"{DOMAIN}/small_backups"})
        assert asked["result"]["counted_by"] is None, "a look at the page may be a minute old"
        asked = await _ws(client, {"type": f"{DOMAIN}/small_backups", "fresh": True})
        assert asked["result"]["counted_by"] == counted
        assert await warned()


async def test_a_kept_small_backup_stays_at_every_location(
    hass: HomeAssistant, manager: _Manager
) -> None:
    """Beyond the number it stays, here and elsewhere, and takes no place of the newer ones."""
    c = await _setup(hass, manager, keep=2, agents=[HERE, NAS])
    for hours in (4, 8, 12):
        manager.add(f"s{hours}", hours, agents=[HERE, NAS])
    await c.thinning.async_keep("s12", True)
    await c.thinning.async_keep("s4", True)
    plan = {p["backup_id"]: p for p in c.findings.backup_plan()}
    assert (plan["s12"]["reason"], plan["s12"]["goes_unkept"]) == ("kept", True)
    assert (plan["s4"]["reason"], plan["s4"]["goes_unkept"]) == ("kept", False)
    assert plan["s8"]["reason"] == backups.SMALL
    await c.small_backups.async_run()
    assert [name for name, _ in manager.deleted] == ["s8"]
    await c.thinning.async_keep("s12", False)
    await c.small_backups.async_run()
    assert ("s12", [HERE, NAS]) in manager.deleted


async def test_the_action_leaves_a_kept_backup(hass: HomeAssistant, manager: _Manager) -> None:
    """A series with a number of its own deletes around it."""
    c = await _setup(hass, manager, on=False)
    meta = {DOMAIN: backups.CHOSEN, backups.META_SERIES: "weekly"}
    for hours in (24, 48):
        manager.add(f"w{hours}", hours, meta=meta)
    await c.thinning.async_keep("w48", True)
    await hass.services.async_call(
        DOMAIN,
        "create_backup",
        {"series": "weekly", "keep": 1, "locations": [HERE]},
        blocking=True,
        return_response=True,
    )
    assert [name for name, _ in manager.deleted] == ["w24"]
