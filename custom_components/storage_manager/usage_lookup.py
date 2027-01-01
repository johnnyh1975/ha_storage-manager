"""What uses an entity, read once for everybody who asks (usage.py reads it)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import time
from typing import TYPE_CHECKING

from homeassistant.util import dt as dt_util

from . import usage as usage_mod
from .const import USAGE_MAX_AGE

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator
    from .grafana_dashboard import Reads


class UsageLookup:
    """The last read of the use of entities; read again when it is too old."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: hass and the store come from it."""
        self._c = coordinator
        self._found: dict[str, usage_mod.EntityUsage] = {}
        self._at = 0.0
        # Grafana registers here: which dashboards read these entities
        self.dashboards: Callable[[set[str]], Awaitable[Reads]] | None = None

    def invalidate(self) -> None:
        """Something changed that usage depends on: read again next time."""
        self._at = 0.0

    async def async_get(self, entity_ids: set[str]) -> dict[str, usage_mod.EntityUsage]:
        """Usage of entities, cached for USAGE_MAX_AGE seconds."""
        missing = entity_ids - set(self._found)
        if missing or time.time() - self._at > USAGE_MAX_AGE:
            check = self._c.store.data.usage_check
            folders = self._c.store.data.outside_folders
            before = (dict(check), dict(folders))
            every = entity_ids | set(self._found)
            grafana = await self.dashboards(every) if self.dashboards else None
            self._found = await usage_mod.async_collect(
                self._c.hass, every, check, dt_util.utcnow().timestamp(), folders, grafana
            )
            self._at = time.time()
            if (check, folders) != before:
                self._c.store.schedule_save()
        return self._found

    def unknown(self) -> bool:
        """The last read of the use could not tell everything (a dashboard unreadable, the lock)."""
        return any(u.unknown for u in self._found.values())

    def unseen(self) -> list[str]:
        """Apps that may use entities, but whose files or settings cannot be read.

        Those whose notice was hidden are left out; the detail sheet names them all.
        """
        hidden = self._c.store.data.hidden_unseen
        return sorted({n for u in self._found.values() for n in u.unseen if n not in hidden})
