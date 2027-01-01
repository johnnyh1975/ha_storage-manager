"""Which rules the retention runs enforce: use protects, and a first cut waits for its notice.

retention_rules.py says which rule reaches an entity; here it is decided whether the rule
may cut it now. Only the notices are noted, no setting changes and nothing is deleted.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import NOTICE_SECONDS, tier_days
from .retention_rules import Settings, protects, rule_days

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator

_LOGGER = logging.getLogger(__name__)


class RulesEnforced:
    """What the rules per group do to an entity now."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: hass and the store come from it."""
        self._c = coordinator

    async def async_enforced(
        self, settings: Settings | None = None, *, strict: bool = False
    ) -> dict[str, str]:
        """Entity -> tier the retention runs enforce: protected entities left out.

        ``strict``: use that cannot be read now protects nothing, a real
        reader (a dashboard, a history helper) still does.
        """
        resolved = {e: r["tier"] for e, r in self._c.rules.resolve(settings=settings).items()}
        protected = await self._protected(resolved, strict=strict)
        return {e: t for e, t in resolved.items() if e not in protected}

    async def async_due(self) -> dict[str, str]:
        """What the scheduled runs enforce now: ``async_enforced`` less what waits for its notice.

        A rule that reaches an entity for the first time, or keeps it shorter
        than the last run did, would cut history nobody previewed: a new
        device under an integration rule, a dashboard card that no longer
        protects it, an entity moved to another device. When that entity has
        history older than the rule keeps, the cut waits NOTICE_SECONDS and a
        repair issue names it; the user can keep it at the standard meanwhile.
        Young history (a new entity) is simply let through. The first run after
        an update takes what is enforced as known.
        """
        resolved = {e: r["tier"] for e, r in self._c.rules.resolve().items()}
        protected, in_doubt = await self.judge(resolved)
        enforced = {e: t for e, t in resolved.items() if e not in protected}
        watch = self._c.store.data.rule_watch
        now = dt_util.utcnow().timestamp()
        # "don't record" is no cut by the runs: the package file excludes it
        # and one that keeps the standard or longer cuts nothing Home Assistant has not
        standard = self._c.rules.standard()
        days = {
            e: keep
            for e, t in enforced.items()
            if (keep := tier_days(t)) is not None and keep < standard
        }
        # what a rule no longer keeps longer waits for a notice of its own
        waits = self._c.rules.held()
        if watch is None:
            self._c.store.data.rule_watch = {"seen": days, "pending": {}}
            self._c.store.schedule_save()
            return {e: t for e, t in enforced.items() if e not in waits}
        seen = watch["seen"]
        pending = watch["pending"]
        before = (dict(seen), dict(pending))
        for entity_id in [e for e in seen if e not in days and e not in in_doubt]:
            # no longer reached, or protected by a known use: a later return is new
            # again; while its use is in doubt it keeps what the runs knew
            del seen[entity_id]
        for entity_id in [e for e in pending if e not in days]:
            del pending[entity_id]
        held = set(waits)
        for entity_id, keep in days.items():
            if entity_id in seen and seen[entity_id] <= keep:
                seen[entity_id] = keep
                pending.pop(entity_id, None)  # back to what it kept: nothing new to cut
                continue
            since = pending.get(entity_id)
            if (since is not None and now - since >= NOTICE_SECONDS) or self._young(
                entity_id, keep, now
            ):
                seen[entity_id] = keep
                pending.pop(entity_id, None)
                continue
            if since is None or since > now:  # a clock set back counts afresh
                pending[entity_id] = now
            held.add(entity_id)
        if (seen, pending) != before:
            self._c.store.schedule_save()
        return {e: t for e, t in enforced.items() if e not in held}

    async def _protected(self, tiers: dict[str, str], *, strict: bool = False) -> set[str]:
        """Entities a rule must not cut: read for longer, or read by a history helper.

        Read live for every entity (also those the last analysis does not
        know yet). When their use cannot be read, every one counts as
        protected: a rule never cuts what it cannot check.
        """
        protected, _waiting = await self.judge(tiers, strict=strict)
        return protected

    async def judge(
        self, tiers: dict[str, str], *, strict: bool = False
    ) -> tuple[set[str], set[str]]:
        """The protected entities, and those of them protected only because their use is unknown."""
        standard = self._c.rules.standard()
        # one that keeps the standard or longer cuts nothing: nothing to protect from
        tiers = {e: t for e, t in tiers.items() if (rule_days(t) or 0) < standard}
        if not tiers:
            return set(), set()
        try:
            usage = await self._c.usage.async_get(set(tiers))
        except Exception:  # noqa: BLE001 - unknown use: nothing is cut
            _LOGGER.warning(
                "Usage not readable: rules per device and integration wait", exc_info=True
            )
            # strict: unknown use protects nothing (it may be readable tomorrow)
            return (set(), set()) if strict else (set(tiers), set(tiers))
        protected: set[str] = set()
        waiting: set[str] = set()
        for entity_id, tier in tiers.items():
            used = usage.get(entity_id)
            if used is None or used.unknown:
                # unknown use (a dashboard not readable, far fewer entities
                # used than before) protects for now; strict asks what
                # applies once it can be read, and then the rule may apply
                if not strict:
                    protected.add(entity_id)
                    waiting.add(entity_id)
                continue
            if protects(used, tier, standard):
                protected.add(entity_id)
        return protected, waiting

    def _young(self, entity_id: str, keep: int, now: float) -> bool:
        """Whether the entity has no history older than ``keep`` days, so a rule cuts nothing new."""
        limit = now - keep * 86400
        info = ((self._c.store.data.analysis or {}).get("entities") or {}).get(entity_id) or {}
        oldest = info.get("oldest")
        if isinstance(oldest, int | float) and not isinstance(oldest, bool):
            return oldest >= limit
        entry = er.async_get(self._c.hass).async_get(entity_id)
        return entry is not None and entry.created_at.timestamp() >= limit

    def mark_cut(self, by_tier: dict[int, list[str]]) -> None:
        """A change the user previewed has cut these entities: no notice for them afterwards."""
        watch = self._c.store.data.rule_watch
        if watch is None:
            return
        for keep, entity_ids in by_tier.items():
            for entity_id in entity_ids:
                watch["seen"][entity_id] = min(keep, watch["seen"].get(entity_id, keep))
                watch["pending"].pop(entity_id, None)

    def waiting(self) -> list[tuple[str, float]]:
        """Entities whose first cut by a rule waits for its notice, with when it was noticed.

        Only those a rule still reaches: one the user set to "standard" (as the
        notice advises) or whose rule went no longer counts, before the next run.
        """
        watch = self._c.store.data.rule_watch
        pending = watch["pending"] if watch else {}
        if not pending:
            return []
        reached = self._c.rules.resolve()
        return sorted(
            ((e, t) for e, t in pending.items() if e in reached), key=lambda i: (i[1], i[0])
        )
