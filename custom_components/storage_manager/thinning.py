"""Thin out local backup copies on their own, every night.

With the backup rotation switched on in the options, the nightly run applies
the rotation plan: the local copies the plan no longer keeps go. The plan
already keeps the only copy of a backup while ``require_offsite`` is on, and
holds every backup while the last integrity check found the database
damaged. Each run is written to the history (the panel's activity), marked
as automatic. Switching the rotation on in the options is the consent.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .const import CONF_BACKUP_ROTATION, CONF_NIGHTLY_THINNING

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator


class BackupThinning:
    """Apply the backup rotation plan without asking, when the options say so."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: options, plan and cleanup come from it."""
        self._c = coordinator

    def paused(self) -> bool:
        """The rotation is on from 1.x, where it ran only in a cleanup: not every night
        until the person agrees (the repair issue, or switching the rotation off and on).

        Without the key the options were written by 1.x: every way 2.0 switches the
        rotation on writes it. That holds after a round trip too (back to 1.9.1,
        options saved there, forward again), when no migration runs any more.
        """
        return bool(self._c.options[CONF_BACKUP_ROTATION]) and not self._c.options.get(
            CONF_NIGHTLY_THINNING, False
        )

    def due_if_on(self) -> int:
        """How many local copies the nightly thinning would delete once agreed."""
        return sum(1 for p in self._c.backup_plan() if p["action"] == "delete_local")

    def due(self) -> int:
        """How many local copies the plan would delete now (0 with the rotation off)."""
        if not self._c.options[CONF_BACKUP_ROTATION] or self.paused():
            return 0
        return sum(1 for p in self._c.backup_plan() if p["action"] == "delete_local")

    def preview(self, options: dict[str, Any]) -> dict[str, Any]:
        """What these settings would delete, before anybody agrees to them."""
        plan = self._c.emergency.backup_plan(options=options)
        gone = [p for p in plan if p["action"] == "delete_local"]
        return {
            "count": len(gone),
            "bytes": sum(p["local_size"] for p in gone),
            # deleted here and stored nowhere else: lost for good
            "only_here": sum(1 for p in gone if not p["remote_agents"]),
            "backups": [{"name": p["name"], "date": p["date"]} for p in gone],
            "held": any(p["reason"] == "db_damaged" for p in plan),
        }

    async def async_configure(self, on: bool, options: dict[str, Any]) -> dict[str, Any]:
        """Switch the rotation on, change it or switch it off from the panel.

        The panel showed what goes: that is the yes for every night, also for a
        rotation from 1.x that still waits for it.
        """
        entry = self._c.config_entry
        chosen = {**entry.options, **options, CONF_BACKUP_ROTATION: on}
        if on:
            chosen[CONF_NIGHTLY_THINNING] = True
        self._c.hass.config_entries.async_update_entry(entry, options=chosen)
        self._c.options_in_place(entry.options)
        await self._c.async_refresh()
        return self.preview({})

    async def async_run(self, errors: list[str] | None = None) -> int:
        """Delete the local copies the plan no longer keeps; the bytes freed.

        A copy that could not be deleted, or a stop of the safety chain, goes
        into ``errors`` (the nightly event reports them).
        """
        if not self.due():
            return 0
        result = await self._c.async_clean(["backups"], automatic=True)
        if errors is not None:
            errors.extend(f"backups: {e}" for e in result.get("errors") or [])
            if blocked := result.get("blocked"):
                errors.append(f"backups: blocked ({blocked.get('reason')})")
        return int((result.get("results") or {}).get("backups") or 0)
