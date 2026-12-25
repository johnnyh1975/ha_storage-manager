"""Keep single entities longer than the standard.

Home Assistant knows one retention for everything (``purge_keep_days``). An
entity with a longer tier (``LONG_TIERS``) raises that number, through the
package file, to the longest one chosen. Everything else keeps the standard:
the daily run deletes what Home Assistant's purge would have deleted, states,
events and 5-minute statistics older than the standard.

Nothing is deleted when a longer tier is set; it only takes effect with the
restart that raises the number. When Storage Manager stops running, the
database grows at most up to the longest tier, because Home Assistant's own
purge stays on. The standard is only enforced here while the raised number is
provably ours (it is in the package file the recorder started with): a number
from the user's own YAML is always the standard itself.
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from homeassistant.core import valid_entity_id
from homeassistant.helpers.recorder import get_instance

from . import database, safety
from .const import HA_DEFAULT_KEEP_DAYS, LONG_TIERS

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator

_LOGGER = logging.getLogger(__name__)

KEEP_DAYS = "purge_keep_days"
# entities per purge: the recorder puts them all into one query
PURGE_CHUNK = 400


class KeepLonger:
    """The standard, the longest retention chosen, and the run that keeps them apart."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: hass, store and the lock come from it."""
        self._c = coordinator

    def _recorder_days(self) -> int:
        return int(get_instance(self._c.hass).keep_days)

    def raised(self) -> bool:
        """Whether the recorder runs with a number Storage Manager raised."""
        standard = self._c.store.data.standard_days
        days = self._recorder_days()
        return (
            standard is not None
            and days > standard
            and KEEP_DAYS not in self._c.locked_settings
            and self._c.package_at_start.get(KEEP_DAYS) == days
        )

    def enforced(self) -> bool:
        """Whether the rest is cut to the standard here: not while the user keeps everything."""
        return self.raised() and bool(get_instance(self._c.hass).auto_purge)

    def standard(self) -> int:
        """Days everything without a setting of its own keeps."""
        standard = self._c.store.data.standard_days
        return int(standard) if standard is not None and self.raised() else self._recorder_days()

    def days(self) -> dict[str, int]:
        """Entity -> days, for the entities with a tier longer than the standard."""
        standard = self.standard()
        return {
            entity_id: LONG_TIERS[tier]
            for entity_id, tier in self._c.store.data.retention.items()
            if LONG_TIERS.get(tier, 0) > standard
        }

    def recorder_setting(self) -> int | None:
        """The ``purge_keep_days`` the package needs; None: nothing to raise."""
        if KEEP_DAYS in self._c.locked_settings:
            return None
        longest = max(self.days().values(), default=0)
        return longest or None

    def unavailable(self) -> str | None:
        """Why a longer tier cannot be set: the reason's key, None when it can."""
        if KEEP_DAYS in self._c.locked_settings:
            return "yaml"
        if not get_instance(self._c.hass).auto_purge:
            return "purge_off"
        if not self._c.packages.available:
            return "packages"
        return None

    def status(self) -> dict[str, Any]:
        """For the panel: why longer is not possible, and whether it is in force."""
        return {"unavailable": self.unavailable(), "raised": self.raised()}

    def note(self) -> None:
        """A tier was stored: remember the standard before the first longer one raises it."""
        data = self._c.store.data
        if data.standard_days is None and any(t in LONG_TIERS for t in data.retention.values()):
            # a global retention chosen here that waits for its restart counts already
            chosen = data.settings.get(KEEP_DAYS)
            data.standard_days = int(chosen) if chosen else self._recorder_days()
            if (
                not chosen
                and data.standard_days != HA_DEFAULT_KEEP_DAYS
                and KEEP_DAYS not in self._c.locked_settings
            ):
                # taken over from a line the user removed for this: from now on it is
                # set here, or the recorder would fall back to its default one day
                data.settings[KEEP_DAYS] = data.standard_days

    def set_standard(self, days: int | None) -> None:
        """The user changed the global retention: that is the standard from now on."""
        data = self._c.store.data
        if data.standard_days is not None:
            data.standard_days = days or HA_DEFAULT_KEEP_DAYS

    def forget_if_unused(self) -> None:
        """At a start: without longer tiers and without a raised number nothing is remembered."""
        data = self._c.store.data
        if (
            data.standard_days is not None
            and not self.raised()
            and not any(t in LONG_TIERS for t in data.retention.values())
        ):
            data.standard_days = None
            self._c.store.schedule_save()

    async def async_run(self) -> int:
        """Delete what the standard no longer keeps; the entities it went through."""
        if not self.enforced():
            return 0
        if (self._c.store.data.integrity or {}).get("result") == safety.RESULT_CORRUPT:
            _LOGGER.warning("The standard retention waits: the database failed its integrity check")
            return 0
        if not (await self._c.async_schema())["ok"]:
            _LOGGER.warning(
                "The standard retention waits: the recorder schema is not the expected one"
            )
            return 0
        async with self._c.lock:
            # as it is once it is this run's turn: a tier set meanwhile holds
            if not self.enforced():
                return 0
            standard = self.standard()
            before = time.time() - standard * 86400
            longer = set(self.days())
            recorded = await database.async_recorded_entities(self._c.hass)
            others = [e for e in recorded if e not in longer and valid_entity_id(e)]
            await self._c.store.async_mark_running("retention", {"entities": len(others)})
            try:
                for start in range(0, len(others), PURGE_CHUNK):
                    await database.async_purge_entities(
                        self._c.hass, others[start : start + PURGE_CHUNK], standard
                    )
                await database.async_delete_events(
                    self._c.hass,
                    await database.async_event_types(self._c.hass),
                    before=before,
                )
                await database.async_delete_short_term(self._c.hass, before)
            finally:
                await self._c.store.async_clear_running()
            self._forget_gone({*recorded, *self._c.known_entities()})
        return len(others)

    def _forget_gone(self, there: set[str]) -> None:
        """Longer tiers of ids without rows and without an entity (left by a rename)."""
        retention = self._c.store.data.retention
        gone = [e for e, tier in retention.items() if tier in LONG_TIERS and e not in there]
        for entity_id in gone:
            del retention[entity_id]
        if gone:
            self._c.store.schedule_save()
