"""An entity's own setting, stored, and what follows from it."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from .const import TIER_DEFAULT, TIER_STANDARD

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator


class Tiers:
    """Stores the settings per entity; deletes nothing."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: the store comes from it."""
        self._c = coordinator
        self._followers: list[Callable[[], None]] = []

    def follow(self, settle: Callable[[], None]) -> None:
        """Call ``settle`` whenever the settings changed."""
        self._followers.append(settle)

    def set_tier(self, entity_id: str, tier: str, *, settle: bool = True) -> None:
        """Store an entity's own setting (no purge, no save).

        For many at once: ``settle=False``, and ``settled`` after the last.
        """
        data = self._c.store.data
        optout = set(data.group_optout)
        optout.discard(entity_id)
        data.retention.pop(entity_id, None)
        if tier == TIER_STANDARD:
            optout.add(entity_id)
        elif tier != TIER_DEFAULT:
            data.retention[entity_id] = tier
        data.group_optout = sorted(optout)
        if settle:
            self.settled()

    def settled(self) -> None:
        """What follows from the tiers: the number of days, and what a rename has to find."""
        for settle in self._followers:
            settle()
        self._c.keep_longer.note()
        self._c.entity_refs.remember()
