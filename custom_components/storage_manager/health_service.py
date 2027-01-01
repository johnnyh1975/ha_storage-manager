"""The health checks for the database and the backups, gathered from every part."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from . import database, external_backups, health, statistics_check
from .const import (
    BACKUPS_MAX_AGE,
    CONF_BACKUP_ROTATION,
    HEALTH_MAX_AGE,
    STATISTICS_CHECK_MAX_AGE,
)

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator


def _wal_size(path: Any) -> int | None:
    """Size of the SQLite write-ahead log (blocking)."""
    if path is None:
        return None
    try:
        return int(path.with_name(path.name + "-wal").stat().st_size)
    except OSError:
        return 0


class HealthService:
    """The health checks, cached, and what a person confirmed or hid."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: hass, store and the shared data come from it."""
        self._c = coordinator

    async def async_health(self, *, force: bool = False) -> health.Health:
        """Health checks for the database and the backups (cached)."""
        if force:
            self._c.invalidate(
                "health", "statistics_issues", "meter_jumps", "backup_info", "counted_by"
            )
        found: health.Health | None = await self._c.cached(
            "health", HEALTH_MAX_AGE, self._async_build_health
        )
        if found is None:
            # failed (logged): tried again with the next look, not in ten minutes
            self._c.invalidate("health")
            raise HomeAssistantError("health_unavailable")
        return found.copy()

    async def _async_build_health(self) -> health.Health:
        hass = self._c.hass
        stat_issues: statistics_check.Report | None = await self._c.cached(
            "statistics_issues",
            STATISTICS_CHECK_MAX_AGE,
            lambda: statistics_check.async_report(hass),
        )
        if stat_issues:
            # which statistics belong to no entity Home Assistant knows: those can move
            known = self._c.known_entities()
            for item in stat_issues["items"]:
                item["orphan"] = item["statistic_id"] not in known
            stat_issues = {**stat_issues, "jumps": await self._c.meter_jumps.async_list()}
        info: health.BackupInfo | None = await self._c.cached(
            "backup_info", BACKUPS_MAX_AGE, lambda: health.async_backup_info(hass)
        )
        path = database.sqlite_path(hass)
        wal = await hass.async_add_executor_job(_wal_size, path)
        data = self._c.data
        addons = data["addons"] if data else None
        db_checks = health.database_checks(
            dialect=(self._c.store.data.analysis or {}).get("dialect"),
            file_bytes=data["database"]["size"] if data else None,
            wal_bytes=wal,
            samples=self._c.store.data.db_samples,
            integrity=self._c.store.data.integrity,
            statistics_issues=stat_issues,
            now=time.time(),
            writers=self._c.store.data.heavy_writers,
            purge=self._c.purge_watch.status(),
        )
        backup_checks = health.backup_checks(
            info,
            disk_free=data["disk"]["free"] if data else 0,
            attestations=self._c.store.data.attestations,
            now=dt_util.utcnow(),
            external=self._c.external_backups(),
            auto=external_backups.auto_backup(self._c.hass),
            rotation=bool(self._c.options[CONF_BACKUP_ROTATION]) and not self._c.thinning.paused(),
            small=await self._c.async_small_backups_status() if self._c.small_backups.on else None,
            installed=[a["slug"] for a in (addons["items"] if addons else [])],
        )
        if health.mark_hidden(backup_checks, self._c.store.data.hidden_checks):
            self._c.store.schedule_save()
        return {
            "database": {"status": health.summary(db_checks), "checks": db_checks},
            "backups": {"status": health.summary(backup_checks), "checks": backup_checks},
            "checked_at": dt_util.utcnow().isoformat(),
        }

    def attest(self, key: str, done: bool) -> None:
        """Record (or clear) a user confirmation such as a restore test."""
        if key not in health.ATTESTATIONS:
            raise HomeAssistantError(f"Unknown confirmation {key}")
        if done:
            self._c.store.data.attestations[key] = dt_util.utcnow().isoformat()
        else:
            self._c.store.data.attestations.pop(key, None)
        self._c.store.schedule_save()
        self._c.invalidate("health")

    async def async_hide_check(self, key: str, hidden: bool) -> health.Health:
        """Hide a backup warning until its situation changes, or show it again."""
        data = self._c.store.data
        if hidden:
            checks = (await self.async_health())["backups"]["checks"]
            if not health.hide(checks, key, data.hidden_checks):
                raise HomeAssistantError(f"Cannot hide {key}")
        else:
            data.hidden_checks.pop(key, None)
        self._c.store.schedule_save()
        self._c.invalidate("health")
        return await self.async_health()
