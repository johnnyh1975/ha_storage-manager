"""Small backups between the daily ones, and the action that creates a backup."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest

from custom_components.storage_manager import addons, backups, health, safety, small_backups
from custom_components.storage_manager.const import CONF_BACKUP_ROTATION, DOMAIN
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
        self.now = NOW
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
            kwargs["extra_metadata"],
            kwargs["name"],
            kwargs["include_database"],
            failed_agent_ids=[a for a in kwargs["agent_ids"] if a in self.down],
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
            {DOMAIN: backups.SMALL} if small else {},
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
    with patch.object(backups, "backup_manager", return_value=fake):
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
    c.store.data.integrity = {"result": safety.RESULT_CORRUPT, "at": 0}
    manager.add("s0", 4)
    manager.add("with", 8, database_included=True)
    manager.add("without", 12)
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
    plan = {p["backup_id"]: (p["action"], p["reason"]) for p in c.backup_plan(listed)}
    assert plan["full0"] == ("keep", "newest")
    assert plan["full1"] == ("keep", "daily")
    assert {plan[f"s{i}"] for i in range(3)} == {("keep", "small")}
    # switched off: the rotation takes care of what is left
    c.store.data.small_backups["on"] = False
    plan = {p["backup_id"]: p["reason"] for p in c.backup_plan(listed)}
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
