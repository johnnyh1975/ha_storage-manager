"""Which registry entry each entity with a rule on its history is.

Everything Storage Manager keeps per entity is keyed by its entity id. The
registry id noted beside it tells a renamed entity from another one that took its
id, also when the rename happened while Storage Manager was not loaded
(renames.py follows it). Every part that changes such a rule calls ``remember``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.helpers import entity_registry as er

from .const import long_days, tier_days

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator


class EntityRefs:
    """The registry ids, kept up to date with the rules."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: hass, store and the standard come from it."""
        self._c = coordinator
        # until the start looked for renames, the notes of the last run count:
        # an interrupted Undo puts its settings back before that
        self.caught_up = False
        # renames the start could not follow: the next one tries them again
        self.failed: dict[str, str] = {}

    def shortens(self, tier: Any) -> bool:
        """Whether a tier keeps no more than the standard: it can only cost history."""
        days = tier_days(tier)
        return days is not None and days <= self._c.rules.standard()

    def remember(self) -> None:
        """Note the registry id of every entity with a rule on its history."""
        if not self.caught_up:
            return
        data = self._c.store.data
        registry = er.async_get(self._c.hass)
        kept = {
            *(e for e, tier in data.retention.items() if long_days(tier)),
            *data.stats_forever,
            *data.influx["entities"],
            *data.influx["added"],
            *data.influx["keep_own"],
            *data.influx["left_out"],
            *data.influx["archive"]["on"],
            *data.influx["archive"]["held"],
            *data.keep_watch["seen"],
        }
        refs = {
            entity_id: entry.id
            for entity_id in sorted(kept)
            if (entry := registry.async_get(entity_id)) is not None
        }
        refs |= {old: ref for old, ref in self.failed.items() if old in kept}
        if refs != data.entity_refs:
            data.entity_refs = refs
            self._c.store.schedule_save()
        # an entity that is gone keeps its registry id: it can come back
        short = {
            entity_id: entry.id
            if (entry := registry.async_get(entity_id)) is not None
            else data.short_refs.get(entity_id, "")
            for entity_id, tier in sorted(data.retention.items())
            if self.shortens(tier)
        }
        if short != data.short_refs:
            data.short_refs = short
            self._c.store.schedule_save()
