"""Cut history at once after a change a person confirmed: safety chain, undo file, purge.

Every change of a retention comes through here, whoever offers it: an entity's own
setting, a rule, settings that are loaded, the archive in InfluxDB.
"""

from __future__ import annotations

from collections.abc import Callable
import time
from typing import TYPE_CHECKING, Any, NotRequired, TypedDict

from . import database, safety, undo
from .const import CONF_TARGETED_BACKUP
from .errors import raise_if_busy
from .targets import LOG_IDS_MAX, UNDO_CUTOFF_MARGIN

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator


class Purged(TypedDict):
    """How a purge at once went. ``blocked``: nothing was changed, and why."""

    blocked: safety.Blocked | None
    backup: safety.Copy | None
    undo: undo.Saved | None
    # rough bytes it frees
    estimate: int
    # Home Assistant goes on with these by itself
    rows_left: NotRequired[int]


class Purge:
    """The one way to delete history right away."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: hass, store and the lock come from it."""
        self._c = coordinator

    async def async_now(
        self,
        by_tier: dict[int, list[str]],
        *,
        apply: Callable[[], None],
        action: str,
        details: dict[str, Any],
        revert: undo.Revert | None = None,
        skip_backup: bool = False,
    ) -> Purged:
        """Change settings and purge what they no longer keep, after the safety chain.

        One lock from the safety chain to the end of the purge: no other run
        deletes in between. ``apply`` saves the settings only once the chain
        passed; when it stops, nothing is changed. The activity gets the entry
        also when the purge fails, and a restart in the middle keeps the Undo
        (it is in the running note).
        """
        by_tier = {k: sorted(set(v)) for k, v in by_tier.items() if v}
        result: Purged = {"blocked": None, "backup": None, "undo": None, "estimate": 0}
        if not by_tier:
            apply()
            return result
        raise_if_busy(self._c.lock)
        expected = self._c.rules.estimate_purge(by_tier)
        result["estimate"] = expected
        async with self._c.lock:
            try:
                planned = undo.AVAILABLE and bool(self._c.options[CONF_TARGETED_BACKUP])
                chain = await self._c.safety.async_safety(
                    skip_backup=skip_backup or planned, delete_bytes=expected
                )
                if planned:
                    spec = undo.Spec()
                    cutoff = time.time() + UNDO_CUTOFF_MARGIN
                    # the shortest keep wins when an entity is named twice
                    for keep_days, ids in sorted(by_tier.items(), reverse=True):
                        before = None if keep_days == 0 else cutoff - keep_days * 86400
                        spec.states.update(dict.fromkeys(ids, before))
                    result["undo"] = await self._c.undo_files.async_protect(
                        spec, expected, skip_backup, chain
                    )
                result["backup"] = chain["backup"]
            except safety.SafetyError as err:
                result["blocked"] = {"reason": err.reason, "detail": err.detail}
                return result
            finally:
                self._c.set_busy(None)
            # asked before the settings change
            await self._c.undo_files.async_noted(result["undo"])
            # what waited for its notice until this change: Undo puts the notice back
            cut = {e for ids in by_tier.values() for e in ids}
            waited = {e: seen for e, seen in self._c.rules.waiting().items() if e in cut}
            apply()
            self._c.store.schedule_save()
            info: dict[str, Any] = {
                **details,
                "entities": sum(len(v) for v in by_tier.values()),
                "deleted": {str(k): v[:LOG_IDS_MAX] for k, v in sorted(by_tier.items())},
            }
            if result["backup"]:
                info["backup"] = result["backup"]["name"]
            if result["undo"]:
                info["undo"] = result["undo"]
                if revert:
                    info["revert"] = {**revert, "held": waited} if waited else revert
            await self._c.store.async_mark_running(action, info)
            failure: BaseException | None = None
            try:
                left = 0
                for keep_days, entity_ids in by_tier.items():
                    left += await database.async_purge_entities(self._c.hass, entity_ids, keep_days)
                if left:
                    # Home Assistant goes on by itself: noted, not shown as done
                    info["rows_left"] = left
                    result["rows_left"] = left
                # previewed and cut: a rule that keeps them so needs no notice later
                self._c.rules_enforced.mark_cut(by_tier)
            except BaseException as err:
                failure = err
                raise
            finally:
                if failure is not None:
                    info["failed"] = str(failure)[:200] or type(failure).__name__
                # note cleared and entry logged together (one with an Undo is
                # written at once); also a purge that failed half way: its Undo
                # must stay reachable
                self._c.store.data.running = None
                self._c.store.log(action, expected, info)
        self._c.adjust_analysis(by_tier)
        self._c.schedule_reanalysis()
        return result
