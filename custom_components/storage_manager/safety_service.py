"""The safety chain and the health checks as the coordinator offers them."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import (
    database,
    safety,
)
from .const import (
    CONF_BACKUP_BEFORE_DELETE,
    CONF_BACKUP_ROTATION,
    CONF_TARGETED_BACKUP,
)
from .errors import raise_if_busy
from .targets import (
    UNDO_SPACE_MARGIN,
)

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator


class Safety:
    """The safety chain and the health checks as the coordinator offers them."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: hass, store and the shared data come from it."""
        self._c = coordinator

    async def async_safety_plan(
        self, *, delete_bytes: int = 0, backup_needed: bool = True, undo: bool = False
    ) -> safety.ChainPlan:
        """Preview of the safety chain for the current state.

        With a targeted backup the full backup is only the fallback: the plan
        shows the targeted one and how much space it needs.
        """
        plan = await self._safety_plan(
            delete_bytes=delete_bytes, backup_needed=backup_needed and not undo
        )
        in_backup = database.in_backup(self._c.hass)
        if undo:
            # what happens when the undo file is not possible: the full backup,
            # or the deletion stops (no backup wanted, or none holds the database)
            plan["backup"] = {
                "action": "undo",
                "fallback": bool(self._c.options[CONF_BACKUP_BEFORE_DELETE]) and in_backup,
            }
            plan["space"]["undo"] = delete_bytes // 2 + UNDO_SPACE_MARGIN
        elif (
            plan["backup"]["action"] == "disabled"
            and backup_needed
            and self._c.options[CONF_TARGETED_BACKUP]
        ):
            # rows no undo file takes (outdated rows with the nightly purge off),
            # and no full backup wanted: the run stops and asks (cleanup.py)
            plan["backup"] = {"action": "stop_no_copy"}
        elif plan["backup"]["action"] in ("create", "reuse") and not in_backup:
            # the run stops: the preview says so instead of promising a backup
            plan["backup"] = {"action": "without_database"}
        return plan

    async def _safety_plan(
        self, *, delete_bytes: int = 0, backup_needed: bool = True
    ) -> safety.ChainPlan:
        return await safety.async_plan(
            self._c.hass,
            path=database.sqlite_path(self._c.hass),
            store=self._c.store,
            db_size=int(self._c.data["database"]["size"] or 0),
            live_bytes=self._c.findings.live_bytes(),
            delete_bytes=delete_bytes,
            disk_free=int(self._c.data["disk"]["free"]),
            backup_enabled=bool(self._c.options[CONF_BACKUP_BEFORE_DELETE]),
            backup_needed=backup_needed,
            server=database.on_server(self._c.hass),
            addon=database.database_addon(self._c.hass),
        )

    async def async_safety(
        self,
        *,
        skip_backup: bool,
        delete_bytes: int = 0,
        backup_needed: bool = True,
        emergency: bool = False,
    ) -> safety.Chain:
        """Run the safety chain on fresh numbers; raises safety.SafetyError."""
        await self._c.async_refresh()
        try:
            return await safety.async_run(
                self._c.hass,
                path=database.sqlite_path(self._c.hass),
                store=self._c.store,
                db_size=int(self._c.data["database"]["size"] or 0),
                live_bytes=self._c.findings.live_bytes(),
                delete_bytes=delete_bytes,
                disk_free=int(self._c.data["disk"]["free"]),
                backup=bool(self._c.options[CONF_BACKUP_BEFORE_DELETE])
                and backup_needed
                and not skip_backup,
                on_step=lambda key: self._c.set_busy(f"safety_{key}"),
                server=database.on_server(self._c.hass),
                emergency=emergency,
                addon=database.database_addon(self._c.hass),
                in_backup=database.in_backup(self._c.hass),
            )
        finally:
            self._c.set_busy(None)

    async def async_check_integrity(self) -> safety.Checked:
        """Run the integrity check now (from the panel)."""
        raise_if_busy(self._c.lock)
        async with self._c.lock:
            self._c.set_busy("safety_integrity")
            try:
                result = await safety.async_integrity(
                    self._c.hass, database.sqlite_path(self._c.hass), self._c.store, force=True
                )
            finally:
                self._c.set_busy(None)
        self._c.invalidate("health")
        await self._c.async_refresh()
        return result

    def safe_targets(self) -> list[str]:
        """Targets of the one-click safe cleanup (backups only with rotation on)."""
        targets = ["files"]
        if self._c.options[CONF_BACKUP_ROTATION]:
            targets.insert(0, "backups")
        return targets
