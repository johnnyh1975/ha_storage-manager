"""Small backups between the daily ones, and the action that creates a backup.

Home Assistant has one schedule for backups. A second one here makes small
ones every few hours: the configuration, without add-ons and folders and, by
default, without the database. They keep their own number of copies and never
take the place of a full backup in the rotation.

- Only a backup made and found in the list right now lets older ones go, per
  location: a failed backup deletes nothing, and a location that did not get
  the new one keeps all it has.
- The backup manager does one thing at a time. A small backup running at the
  moment of Home Assistant's own would make that one fail, so it waits.
- Switching them on in the panel is the consent for deleting the older ones.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta
from fnmatch import fnmatchcase
import logging
from typing import TYPE_CHECKING, Any
import uuid

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from . import addons as addons_mod
from . import backups as backup_mod
from . import safety
from .const import DOMAIN, NAME

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator

_LOGGER = logging.getLogger(__name__)

DEFAULTS: dict[str, Any] = {
    "on": False,
    "every": 4,
    "keep": 12,
    "database": False,
    "agents": [],
}
# the tick comes once an hour: a few minutes early still count as "due"
SLACK = timedelta(minutes=10)
# no small backup this close before Home Assistant's own
AHEAD_OF_SCHEDULE = timedelta(minutes=60)
SPACE_MIN = 1024**3
SPACE_FACTOR = 2
ERROR_LENGTH = 200

META_ID = "storage_manager.id"
# the action's names -> the Supervisor's; it always adds "ssl" itself
FOLDERS = {"share": "share", "media": "media", "local_addons": "addons/local"}


class BackupError(HomeAssistantError):
    """A backup that could not be made; ``reason`` is a key the panel knows."""

    def __init__(self, reason: str, detail: str = "") -> None:
        """Keep the reason, and what Home Assistant said."""
        super().__init__(
            translation_domain=DOMAIN,
            translation_key=f"backup_{reason}",
            translation_placeholders={"detail": detail},
        )
        self.reason = reason
        self.detail = detail


async def async_create(
    hass: HomeAssistant,
    *,
    agent_ids: list[str],
    name: str,
    kind: str,
    database: bool,
    password: str | None,
    addons: list[str] | None = None,
    folders: list[str] | None = None,
) -> dict[str, Any]:
    """Create a backup and find it in the list; BackupError when it is not there."""
    manager = backup_mod.backup_manager(hass)
    if manager is None:
        raise BackupError("unavailable")
    if not agent_ids:
        raise BackupError("no_location")
    if str(getattr(manager, "state", "idle")) != "idle":
        raise BackupError("busy")
    mark = uuid.uuid4().hex
    try:
        await manager.async_create_backup(
            agent_ids=agent_ids,
            extra_metadata={safety.BACKUP_META_KEY: kind, META_ID: mark},
            include_addons=addons or None,
            include_all_addons=False,
            include_database=database,
            include_folders=_folders(folders),
            include_homeassistant=True,
            name=name,
            password=password,
        )
    except Exception as err:  # noqa: BLE001 - reported as the reason
        raise BackupError("failed", str(err)[:ERROR_LENGTH]) from err
    listed, _errors = await manager.async_get_backups()
    for backup in listed.values():
        if (backup.extra_metadata or {}).get(META_ID) != mark:
            continue
        failed = sorted(set(getattr(backup, "failed_agent_ids", None) or []))
        stored = sorted(set(backup.agents) - set(failed))
        if stored and backup.homeassistant_included and (backup.database_included or not database):
            return {
                "backup_id": backup.backup_id,
                "name": backup.name,
                "date": backup.date,
                "size": max((s.size for s in backup.agents.values()), default=0),
                "locations": stored,
                "failed_locations": sorted(set(failed) | (set(agent_ids) - set(stored))),
            }
    raise BackupError("not_verified")


def _folders(names: list[str] | None) -> list[Any] | None:
    if not names:
        return None
    from homeassistant.components.backup import Folder  # noqa: PLC0415

    return [Folder(FOLDERS[n]) for n in names]


def is_small(backup: Any) -> bool:
    """Made by the small schedule."""
    meta = getattr(backup, "extra_metadata", None) or {}
    return bool(meta.get(safety.BACKUP_META_KEY) == backup_mod.SMALL)


class SmallBackups:
    """The second schedule."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: store, options and disk come from it."""
        self._c = coordinator

    @property
    def settings(self) -> dict[str, Any]:
        """The settings, with the defaults for what was never set."""
        stored = self._c.store.data.small_backups
        return {k: stored.get(k, default) for k, default in DEFAULTS.items()}

    @property
    def on(self) -> bool:
        """Whether they are switched on."""
        return bool(self.settings["on"])

    def status(self) -> dict[str, Any]:
        """Settings, places and the last result for the panel and the checks."""
        manager = backup_mod.backup_manager(self._c.hass)
        stored = self._c.store.data.small_backups
        places: list[dict[str, Any]] = []
        if manager is not None:
            local = backup_mod.local_agent_ids(manager)
            places = [
                {"id": agent_id, "name": getattr(agent, "name", ""), "local": agent_id in local}
                for agent_id, agent in sorted((manager.backup_agents or {}).items())
            ]
        settings = self.settings
        if not settings["agents"]:
            settings["agents"] = self._agents(manager)
        return {
            "available": manager is not None,
            **settings,
            "places": places,
            **{k: stored.get(k) for k in ("last", "size", "error", "detail", "failed_at")},
        }

    def _agents(self, manager: Any) -> list[str]:
        """Where they go: the chosen places that exist, else this device."""
        if manager is None:
            return []
        available = set(manager.backup_agents or {})
        chosen = self.settings["agents"]
        if found := [a for a in chosen if a in available]:
            return found
        local = backup_mod.local_agent_ids(manager)
        # nothing chosen yet: this device. Chosen places that are gone: nowhere.
        return [] if chosen else sorted(a for a in available if a in local)[:1]

    def configure(self, changes: dict[str, Any]) -> dict[str, Any]:
        """Change the settings; the next tick follows them."""
        agents = changes.get("agents")
        if agents is not None:
            manager = backup_mod.backup_manager(self._c.hass)
            known = set(getattr(manager, "backup_agents", None) or {})
            if not agents or set(agents) - known:
                raise BackupError("no_location")
        self._c.store.data.small_backups.update(changes)
        self._c.store.schedule_save()
        self._c.invalidate("backups", "backup_info", "health")
        return self.status()

    def _due(self, now: datetime) -> bool:
        last = dt_util.parse_datetime(self._c.store.data.small_backups.get("last") or "")
        return last is None or now - last >= timedelta(hours=self.settings["every"]) - SLACK

    def _waits(self, manager: Any, now: datetime) -> bool:
        """Something else needs the backup manager now or soon; the next hour will do."""
        if str(getattr(manager, "state", "idle")) != "idle" or self._c.lock.locked():
            return True
        schedule = getattr(getattr(manager.config, "data", None), "schedule", None)
        upcoming = getattr(schedule, "next_automatic_backup", None)
        return (
            isinstance(upcoming, datetime) and timedelta(0) <= upcoming - now <= AHEAD_OF_SCHEDULE
        )

    async def async_tick(self, now: datetime) -> bool:
        """Once an hour: make a backup when one is due. True when one was made."""
        manager = backup_mod.backup_manager(self._c.hass)
        if not self.on or manager is None or self._c.lock.closed:
            return False
        if not self._due(now) or self._waits(manager, now):
            return False
        try:
            await self.async_run()
        except BackupError as err:
            _LOGGER.warning("Small backup not made: %s %s", err.reason, err.detail)
            return False
        return True

    async def async_run(self) -> dict[str, Any]:
        """Make one now and let the oldest go; the result stays for the panel."""
        stored = self._c.store.data.small_backups
        try:
            made = await self._async_make()
        except BackupError as err:
            stored.update(
                error=err.reason, detail=err.detail, failed_at=dt_util.utcnow().isoformat()
            )
            raise
        else:
            stored.update(last=made["date"], size=made["size"])
            if made["failed_locations"]:
                # made, but not everywhere it should be
                stored.update(
                    error="location",
                    detail=", ".join(made["failed_locations"]),
                    failed_at=dt_util.utcnow().isoformat(),
                )
            else:
                stored.update(error=None, detail=None, failed_at=None)
            await self._async_thin(made)
            return made
        finally:
            self._c.store.schedule_save()
            self._c.invalidate("backups", "backup_info", "health")

    async def _async_make(self) -> dict[str, Any]:
        hass = self._c.hass
        manager = backup_mod.backup_manager(hass)
        if manager is None:
            raise BackupError("unavailable")
        free = int(((self._c.data or {}).get("disk") or {}).get("free") or 0)
        size = int(self._c.store.data.small_backups.get("size") or 0)
        if free < max(SPACE_MIN, size * SPACE_FACTOR):
            raise BackupError("no_space")
        now = dt_util.now()
        return await async_create(
            hass,
            agent_ids=self._agents(manager),
            name=f"{NAME} small {now.strftime('%Y-%m-%d %H:%M')}",
            kind=backup_mod.SMALL,
            database=self.settings["database"],
            password=safety.backup_targets(manager)[1],
        )

    async def _async_thin(self, made: dict[str, Any]) -> None:
        """Per location that got the new one: the copies beyond the number go."""
        manager = backup_mod.backup_manager(self._c.hass)
        if manager is None:
            return
        listed, _errors = await manager.async_get_backups()
        damaged = (self._c.store.data.integrity or {}).get("result") == safety.RESULT_CORRUPT
        ours = [
            (when, b)
            for b in listed.values()
            if is_small(b) and (when := dt_util.parse_datetime(str(b.date))) is not None
        ]
        ours.sort(key=lambda item: item[0], reverse=True)
        gone: dict[str, list[str]] = {}
        for agent_id in made["locations"]:
            here = [b for _when, b in ours if agent_id in b.agents]
            for backup in here[self.settings["keep"] :]:
                if damaged and backup.database_included:
                    continue  # an older one may hold the last healthy database
                gone.setdefault(backup.backup_id, []).append(agent_id)
        for backup_id, agent_ids in gone.items():
            for agent_id, err in (
                await manager.async_delete_backup(backup_id, agent_ids=agent_ids)
            ).items():
                _LOGGER.warning("Old small backup not deleted at %s: %s", agent_id, err)


# ----------------------------------------------------------------------
# the action
# ----------------------------------------------------------------------


def pick(names: Iterable[str], installed: list[dict[str, Any]]) -> tuple[set[str], list[str]]:
    """The add-ons meant by names, slugs or slugs with wildcards; and what meant none."""
    found: set[str] = set()
    missing: list[str] = []
    for name in names:
        wanted = name.strip().casefold()
        hits = {
            a["slug"]
            for a in installed
            if a["name"].casefold() == wanted or fnmatchcase(a["slug"].casefold(), wanted)
        }
        found |= hits
        if not hits:
            missing.append(name)
    return found, missing


def places(names: Iterable[str], manager: Any) -> tuple[list[str], list[str]]:
    """The locations meant by id or name; and what meant none."""
    agents = dict(manager.backup_agents or {})
    found: list[str] = []
    missing: list[str] = []
    for name in names:
        wanted = name.strip().casefold()
        hits = [
            agent_id
            for agent_id, agent in agents.items()
            if wanted in (agent_id.casefold(), str(getattr(agent, "name", "")).casefold())
        ]
        found.extend(h for h in hits if h not in found)
        if not hits:
            missing.append(name)
    return found, missing


async def async_create_from_action(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, Any]:
    """The action ``create_backup``: everything, minus what is excluded.

    What is excluded or listed but not there is reported in the answer
    instead of stopping the backup: an add-on removed last week must not end
    the backups. Nothing is deleted.
    """
    manager = backup_mod.backup_manager(hass)
    if manager is None:
        raise BackupError("unavailable")
    not_found: list[str] = []
    installed = await addons_mod.async_installed(hass)
    chosen_addons: list[str] = []
    chosen_folders: list[str] = []
    asked = any(
        data.get(k)
        for k in ("include_addons", "include_folders", "exclude_addons", "exclude_folders")
    )
    if installed is not None:
        only = "include_addons" in data or "include_folders" in data
        picked = {a["slug"] for a in installed}
        if only:
            picked, missing = pick(data.get("include_addons", []), installed)
            not_found += missing
        out, missing = pick(data.get("exclude_addons", []), installed)
        not_found += missing
        chosen_addons = sorted(picked - out)
        folders = data.get("include_folders", [] if only else list(FOLDERS))
        chosen_folders = [f for f in folders if f not in data.get("exclude_folders", [])]
    elif asked:
        raise BackupError("no_supervisor")
    if locations := data.get("locations"):
        agent_ids, missing = places(locations, manager)
        not_found += missing
    else:
        agent_ids = safety.backup_targets(manager)[0]
    made = await async_create(
        hass,
        agent_ids=agent_ids,
        name=data.get("name") or f"Backup {dt_util.now().strftime('%Y-%m-%d %H:%M')}",
        kind="action",
        database=data["include_database"],
        password=safety.backup_targets(manager)[1],
        addons=chosen_addons,
        folders=chosen_folders,
    )
    if not_found:
        _LOGGER.warning("Backup made, but nothing is called %s", ", ".join(not_found))
    return {**made, "addons": chosen_addons, "folders": chosen_folders, "not_found": not_found}
