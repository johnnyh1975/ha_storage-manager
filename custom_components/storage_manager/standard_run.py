"""The daily run that deletes what the standard no longer keeps.

Only while something is kept longer than the standard (keep_longer.py): then Home
Assistant's own purge has to leave that time alone, and this run takes its place.
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from homeassistant.core import valid_entity_id

from . import database
from .const import long_days
from .store import is_damaged

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator

_LOGGER = logging.getLogger(__name__)

# entities per purge: the recorder puts them all into one query
PURGE_CHUNK = 400


class StandardRun:
    """Cuts the rest to the standard."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: hass and the store come from it."""
        self._c = coordinator

    async def async_run(self) -> int:
        """Delete what the standard no longer keeps; the entities it went through."""
        self._c.keep_longer.check()
        if not self._c.rules.enforced():
            return 0
        if is_damaged(self._c.store.data.integrity):
            _LOGGER.warning("The standard retention waits: the database failed its integrity check")
            return 0
        if not (await self._c.async_schema())["ok"]:
            _LOGGER.warning(
                "The standard retention waits: the recorder schema is not the expected one"
            )
            return 0
        async with self._c.lock:
            # as it is once it is this run's turn: a tier set meanwhile holds
            self._c.keep_longer.check()
            if not self._c.rules.enforced():
                return 0
            standard = self._c.rules.standard()
            before = time.time() - standard * 86400
            longer = set(self._c.rules.days())
            recorded = await database.async_recorded_entities(self._c.hass)
            others = [e for e in recorded if e not in longer and valid_entity_id(e)]
            others = self._c.influx.archive.hold_back({standard: others}).get(standard, [])
            details: dict[str, Any] = {"entities": len(others), "days": standard}

            def write(failed: dict[str, Any]) -> None:
                self._c.store.log("standard_run", 0, {**details, **failed})

            async with self._c.store.async_scheduled("retention", {"entities": len(others)}, write):
                left = 0
                for start in range(0, len(others), PURGE_CHUNK):
                    left += await database.async_purge_entities(
                        self._c.hass, others[start : start + PURGE_CHUNK], standard
                    )
                if left:
                    details["rows_left"] = left
                await database.async_delete_events(
                    self._c.hass,
                    await database.async_event_types(self._c.hass),
                    before=before,
                )
                await database.async_delete_short_term(self._c.hass, before)
            self._forget_gone({*recorded, *self._c.known_entities()})
        return len(others)

    def _forget_gone(self, there: set[str]) -> None:
        """Longer tiers of ids without rows and without an entity (left by a rename)."""
        retention = self._c.store.data.retention
        gone = [e for e, tier in retention.items() if long_days(tier) and e not in there]
        for entity_id in gone:
            del retention[entity_id]
        if gone:
            self._c.store.schedule_save()
