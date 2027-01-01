"""What a change of the settings makes entities keep less of.

Every change that could cut history is judged here first: by a rule, by an entity's own
setting, by settings that are loaded, by an Undo.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import TYPE_CHECKING

from .const import TIER_EXCLUDED
from .retention_rules import Settings, rule_days

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator


class Shortening:
    """Compares the effective retention before and after a change."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: hass and the store come from it."""
        self._c = coordinator

    async def async_find(
        self, after: Settings, entities: set[str] | None = None, *, strict: bool = False
    ) -> dict[int, list[str]]:
        """Days kept -> entities that keep less after a change than now.

        Effective retention: excluded keeps nothing, then the own tier, then
        an enforced rule (usage protection applied), else the standard. Only
        a shortening deletes anything; ``entities`` limits the comparison to
        those a change can touch (None: every entity a rule reaches).

        With ``strict`` (use not readable) both sides ignore usage protection.
        That can call a change a lengthening that in fact cuts: undoing 3 -> 1
        days for an entity a 2-day dashboard reads keeps 3 days instead of the
        standard. Accepted: the rule restored is one the user confirmed with a
        preview, the Undo dialog names what goes again, and the rule notice
        (``rule_watch``) usually holds a first or shorter cut for a day.

        Not among them: archived entities. They are cut once InfluxDB has
        every value, not at once (``async_split``).
        """
        return (await self.async_split(after, entities, strict=strict))[0]

    async def async_split(
        self,
        after: Settings,
        entities: set[str] | None = None,
        *,
        strict: bool = False,
        confirms: Collection[str] = (),
    ) -> tuple[dict[int, list[str]], dict[int, list[str]]]:
        """``async_find``; and the same for archived entities, which go at night.

        ``confirms``: the entities whose notice this change ends (``KeepLonger.confirm``).
        """
        before = self._c.rules.settings()
        # both judged the same way: with strict, use that cannot be read now
        # protects nothing on either side
        before_rules = await self._c.rules_enforced.async_enforced(before, strict=strict)
        # a rule's cut that waits for its notice has not cut yet: the entity
        # still keeps what the last run kept (the standard when it was new to
        # the rule). An own setting the change gives it cuts at once, so that
        # one is compared with what it keeps; a rule's tier still waits for
        # the notice and is compared with the rule in force
        watch = self._c.store.data.rule_watch
        held = watch["pending"] if watch else {}
        kept_before = {e: d for e, d in watch["seen"].items() if e in held} if watch else {}
        # strict: use that cannot be read now protects nothing (it would let
        # a shortening through that applies once it can be read again); a
        # dashboard or history helper reading for longer still protects
        after_rules = await self._c.rules_enforced.async_enforced(after, strict=strict)

        def keep(view: Settings, rules: dict[str, str], entity_id: str) -> int | None:
            if entity_id in view.excluded:
                return 0
            tier = view.retention.get(entity_id) or rules.get(entity_id)
            return rule_days(tier) if tier else None

        scope = entities if entities is not None else {*before_rules, *after_rules}
        standard = self._c.rules.standard()
        waits = self._c.rules.held()
        archived = self._c.influx.archive.archives
        out: dict[int, list[str]] = {}
        for entity_id in sorted(scope):
            new = keep(after, after_rules, entity_id)
            old = keep(before, before_rules, entity_id)
            # not for an Undo (strict): it puts back a setting confirmed with a
            # preview, compared with the rule in force (see above)
            if (
                not strict
                and entity_id in held
                and entity_id not in before.own()
                and (entity_id in after.retention or entity_id in after.excluded)
            ):
                old = kept_before.get(entity_id)
            if entity_id in waits and (
                entity_id in confirms or entity_id in after.own() or new != old
            ):
                # no rule keeps it longer any more, but it still is kept (rules.held),
                # and this change is the answer that ends it
                old = max(waits[entity_id], old or 0)
            if new is None and old is not None and old > standard and self._c.rules.enforced():
                new = standard  # back from a longer tier: the rest goes now
            if new is not None and new >= standard and old is None:
                continue  # kept longer than before
            if new is not None and (old is None or new < old):
                if not new and archived(entity_id) and entity_id not in after.own():
                    if after_rules[entity_id] == TIER_EXCLUDED:
                        continue  # nothing new comes; what is there stays its time
                    new = 1  # a rule never takes what is not compared
                out.setdefault(new, []).append(entity_id)
        return self._c.influx.archive.split(out)
