"""The undo files of the changes: written before a deletion, kept as long as they help.

Every part that deletes asks here first. Nothing here brings rows back: that is
undo_service.py, which knows every kind of change, while the parts that delete
know nothing of it.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from . import database, safety, undo
from .const import CONF_BACKUP_BEFORE_DELETE, CONF_TARGETED_BACKUP
from .targets import UNDO_SPACE_MARGIN

if TYPE_CHECKING:
    from .cleanup import Selection
    from .coordinator import StorageCoordinator
    from .store import LogEntry

_LOGGER = logging.getLogger(__name__)


def details_of(entry: LogEntry | None) -> dict[str, Any]:
    """The details of an entry (none when it is unknown or damaged)."""
    return (entry.get("details") if entry else None) or {}


class UndoFiles:
    """Targeted backups, and what the activity knows of them."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: hass, store and the shared data come from it."""
        self._c = coordinator

    def planned(self, db_targets: list[str], *, purges_nightly: bool = True) -> bool:
        """Whether a targeted backup replaces the full one for these targets.

        Outdated rows (``purge``) are never in an undo file. While Home
        Assistant's nightly purge would delete them anyway they need no copy,
        so the other targets keep their Undo; with that purge off they need
        the full backup, and so does the whole selection. Attribute rows no
        state uses belong to nobody's history: nothing to bring back.
        """
        saved = [
            t
            for t in db_targets
            if t != "unused_attributes" and not (t == "purge" and purges_nightly)
        ]
        return (
            undo.AVAILABLE
            and bool(self._c.options[CONF_TARGETED_BACKUP])
            and bool(saved)
            and set(saved) <= undo.UNDO_TARGETS
        )

    def spec_for(self, db_targets: list[str], sel: Selection) -> undo.Spec:
        """The rows a cleanup will delete, from the same selection the cleanup uses."""
        spec = undo.Spec()
        statistics: set[str] = set(sel.statistics)
        spec.states.update(dict.fromkeys(sel.orphans))
        statistics.update(i["statistic_id"] for i in sel.unused)
        spec.compiled_again = sorted(
            i["statistic_id"] for i in sel.unused if i["kind"] in ("noise", "time")
        )
        dead = [i["entity_id"] for i in sel.dead]
        spec.states.update(dict.fromkeys(dead))
        statistics.update(dead)
        spec.event_types = [e["event_type"] for e in sel.events]
        spec.events_max_id = sel.events_max_id
        for item in sel.age["items"] if sel.age else []:
            spec.old_statistics[item["statistic_id"]] = item["cutoff"]
        spec.statistics = sorted(statistics)
        return spec

    async def async_protect(
        self,
        spec: undo.Spec,
        delete_bytes: int,
        skip_backup: bool,
        safety_result: safety.Chain,
    ) -> undo.Saved | None:
        """Write the targeted backup; fall back to the full backup if it fails.

        Raises safety.SafetyError when neither is possible but a backup is
        required, so the deletion does not run.
        """
        if spec.empty():
            return None
        try:
            return await self._async_export(spec, delete_bytes)
        except undo.UndoError as err:
            _LOGGER.warning("Targeted backup not possible (%s), using the full backup", err)
            cause = str(err)  # why, for the dialog: too_many, no_space, no_room ...
        except Exception as err:
            _LOGGER.exception("Targeted backup failed, using the full backup")
            cause = type(err).__name__
        if skip_backup:
            # a run nobody confirms (nightly): it goes ahead without Undo, as documented
            return None
        if not self._c.options[CONF_BACKUP_BEFORE_DELETE]:
            # the preview promised Undo, and no backup is wanted instead: stop
            raise safety.SafetyError("undo_failed", cause)
        if not database.in_backup(self._c.hass):
            # a backup of Home Assistant would hold no copy of these rows
            raise safety.SafetyError("backup_without_database", cause)
        self._c.set_busy("safety_backup")
        addon = database.database_addon(self._c.hass)
        backup = await safety.async_recent_backup(self._c.hass, addon=addon)
        if backup is None:
            # the safety chain checked the space without a backup: check
            # again before the fallback fills the disk
            size, _ = await safety.async_backup_size(
                self._c.hass, int(self._c.data["database"]["size"] or 0)
            )
            need = (
                size
                if database.on_server(self._c.hass)
                else safety.space_needed(
                    live_bytes=self._c.findings.live_bytes(),
                    delete_bytes=delete_bytes,
                    backup_bytes=size,
                )
            )
            free = int(self._c.data["disk"]["free"])
            if free < need:
                raise safety.SafetyError("no_space", str(need))
            backup = await safety.async_create_backup(self._c.hass, addon)
        safety_result["backup"] = backup
        return None

    async def _async_export(self, spec: undo.Spec, delete_bytes: int) -> undo.Saved:
        hass = self._c.hass
        config_dir = hass.config.config_dir
        # the safety chain has just refreshed the numbers
        free = int(self._c.data["disk"]["free"])
        # the undo file is written here; on a database server the deletion
        # itself needs room there, not on this disk
        work = (
            0
            if database.on_server(hass)
            else safety.work_space(self._c.findings.live_bytes(), delete_bytes)
        )
        need = work + delete_bytes // 2 + UNDO_SPACE_MARGIN
        if free < need:
            raise undo.UndoError("no_space", str(need))
        self._c.set_busy("undo_export")
        rows = int(await database.async_read(hass, lambda s: undo.count(s, spec)))
        if rows > undo.MAX_ROWS:
            raise undo.UndoError("too_many", str(rows))
        undo_id = undo.new_id()
        path = undo.path_for(config_dir, undo_id)
        info: undo.Exported = await database.async_read_short(
            hass, lambda s: undo.export(s, path, spec)
        )
        if info["bytes"] > undo.MAX_TOTAL_BYTES:
            # larger than all Undo files may be together: it would go at the next prune,
            # and the deletion would have no way back; the full backup takes over
            await hass.async_add_executor_job(lambda: path.unlink(missing_ok=True))
            raise undo.UndoError("too_large", str(info["bytes"]))
        spare = self.undone_ids()
        kept = await hass.async_add_executor_job(
            lambda: undo.kept_bytes(config_dir, without=undo_id, spare=spare)
        )
        if kept + info["bytes"] > undo.MAX_TOTAL_BYTES:
            # room only by pruning an earlier change's file inside its 14 days:
            # that one keeps its way back, this deletion takes the full backup
            await hass.async_add_executor_job(lambda: path.unlink(missing_ok=True))
            raise undo.UndoError("no_room", str(kept + info["bytes"]))
        await hass.async_add_executor_job(lambda: undo.prune(config_dir, keep=undo_id, spare=spare))
        self._c.invalidate("files")
        return {"id": undo_id, "bytes": info["bytes"], "rows": info["rows"]}

    async def async_noted(self, saved: undo.Saved | None) -> None:
        """Before a change starts: the way back to its file must be able to get to disk.

        Else the file goes again, and the change must not happen (raises).
        """
        if saved is None:
            return
        try:
            await self._c.store.async_save_or_stop()
        except HomeAssistantError:
            await self.async_drop(saved)
            raise

    async def async_drop(self, saved: undo.Saved | None) -> None:
        """Delete the file of a change that did not happen: it has nothing to undo."""
        if saved is None:
            return
        path = undo.path_for(self._c.hass.config.config_dir, saved["id"])
        await self._c.hass.async_add_executor_job(lambda: path.unlink(missing_ok=True))
        self._c.invalidate("files")

    def undone_ids(self) -> set[str]:
        """Undo files of changes already undone: nothing needs them any more."""
        return {
            undo_id
            for undo_id, entry in self._c.store.data.undo_meta.items()
            if isinstance(entry, dict)
            and (entry.get("details") or {}).get("undone")
            and not (entry.get("details") or {}).get("partly")
        }

    async def async_prune(self) -> None:
        """Remove undo files past their age or the size limit (daily)."""
        removed = await self._c.hass.async_add_executor_job(
            undo.prune, self._c.hass.config.config_dir
        )
        if removed:
            _LOGGER.debug("Removed undo files %s", removed)
            self._c.invalidate("files")
        # what Undo knows about a file lives as long as the file
        existing = set(await self.async_available())
        meta = self._c.store.data.undo_meta
        for undo_id in [k for k in meta if k not in existing]:
            meta.pop(undo_id)
        self._c.store.schedule_save()

    async def async_available(self) -> list[str]:
        """Undo ids whose file is still there."""
        return sorted(
            await self._c.hass.async_add_executor_job(undo.existing, self._c.hass.config.config_dir)
        )

    def entry(self, undo_id: str) -> LogEntry | None:
        """The cleanup an undo file belongs to: kept with the file, else in the history."""
        meta = self._c.store.data.undo_meta.get(undo_id)
        if meta is not None:
            return meta
        for entry in reversed(self._c.store.data.history):
            info = details_of(entry).get("undo")
            if isinstance(info, dict) and info.get("id") == undo_id:
                found: LogEntry = entry
                return found
        return None

    def mark_undone(self, undo_id: str, *, partly: bool = False) -> None:
        """The activity says that a change was taken back."""
        entry = self.entry(undo_id)
        if entry is not None and not entry["details"].get("undone"):
            entry["details"]["undone"] = dt_util.utcnow().isoformat()
            if partly:
                # rows that stayed in the file (a statistic created anew): it is
                # no spare, it keeps its days like any other
                entry["details"]["partly"] = True
            # after a restart the history holds its own copy of the entry
            for logged in self._c.store.data.history:
                info = (logged.get("details") or {}).get("undo")
                if logged is not entry and isinstance(info, dict) and info.get("id") == undo_id:
                    logged["details"]["undone"] = entry["details"]["undone"]
            # the space is taken again: the running total should say so
            data = self._c.store.data
            data.freed_total = max(data.freed_total - int(entry.get("freed_bytes") or 0), 0)
