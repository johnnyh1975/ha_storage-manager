"""Retention rules for a whole device, area, kind of sensor or integration.

A rule gives every entity of its group a retention tier, also entities that are
added later. An entity's own tier or exclusion comes first, then its device's
rule. Area, kind of sensor and integration name an entity equally exactly: of
these the one that keeps longest applies. Then the standard; "standard" set for
one entity on purpose keeps it out of every rule. Rules for an area or a kind of
sensor only ever keep longer than the standard, so they never cut anything: with
a higher standard they simply do not count.

A group is what the registries say (``sensor_class``, the area of the entity or
of its device), never the state: that is missing at a start, and a rule that
does not reach an entity for a moment would cost its history. What a rule stops
keeping longer waits for its notice (keep_longer.py).

Usage protection: an entity a dashboard, an automation or a history
helper (statistics, history_stats, filter) reads for longer than the rule
keeps stays at the standard; when its use cannot be read, it stays too.

Any change of a setting is judged by what it does to each entity's effective
retention (``Settings`` before and after): whatever then keeps less than
before, also because removing a device rule lets a shorter integration rule
apply, is deleted right away, after a preview and the safety chain (saved
first, Undo in the activity); when the chain stops, nothing is changed. After that the
scheduled retention runs enforce it (nightly, and hourly for "only the last
hour"), like the tiers per entity. A removed device takes its rule along.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING, Any, NotRequired, TypedDict

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.recorder import get_instance

from . import estimate, safety, undo
from .const import (
    CONF_TARGETED_BACKUP,
    TIER_EXCLUDED,
    is_rule_tier,
    long_days,
    tier_days,
)
from .retention_rules import (
    AREA,
    CLASS,
    DEVICE,
    INTEGRATION,
    Settings,
    protects,
    split_key,
)

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator
    from .influx_archive import Later

_LOGGER = logging.getLogger(__name__)


class OtherRule(TypedDict):
    """Another rule that names the same entities, and how many."""

    rule: str
    tier: str
    entities: int


class RulePreview(TypedDict):
    """What a rule would reach and delete now, and how setting it went."""

    key: str
    tier: str | None
    forecast: dict[str, int] | None
    # members that keep less under it
    entities: int
    # members that lose rows now, also those that fall back to a shorter rule
    deletes: int
    # members with a setting or a rule of their own
    own: list[str]
    # named by another rule too: one that keeps longer applies, one that keeps less gives way
    longer: list[OtherRule]
    shorter: list[OtherRule]
    # the recorder takes the higher number in at its next start
    restart: bool
    protected: list[str]
    # their use is not known yet
    waiting: list[str]
    bytes: int
    # days kept -> entities; gone once the rule is set
    by_tier: NotRequired[dict[str, list[str]]]
    # deleted at night, once InfluxDB has every value
    archived: Later | None
    # None: nothing to delete
    safety: safety.ChainPlan | None
    # once it is set (or not: then "blocked" says why)
    blocked: NotRequired[safety.Blocked | None]
    undo: NotRequired[undo.Saved | None]
    # all the rules there are now
    rules: NotRequired[dict[str, str]]


@dataclass(frozen=True)
class _Reached:
    """The members of a rule's group, by what decides how long they stay."""

    governed: list[str]
    own: list[str]
    # by the other rule: one that keeps longer, and one that gives way
    longer: dict[str, list[str]]
    shorter: dict[str, list[str]]


class GroupRules:
    """Rules per device, area, kind of sensor and integration, and the entities they reach."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: hass and the store come from it."""
        self._c = coordinator

    async def _forecast(self, key: str, after: Settings) -> dict[str, int] | None:
        """State history the rule's members hold for good, without and with the change.

        Per member: bytes per row x rows per day x the days it keeps (the
        effective retention: excluded keeps nothing, then its own tier, then
        an enforced rule, else the recorder's standard). Steady state at
        the average rate of writing; statistics and events are not included.
        None before the first analysis.
        """
        entities = (self._c.store.data.analysis or {}).get("entities") or {}
        if not entities:
            return None
        standard = float(self._c.rules.standard())
        before = self._c.rules.settings()
        rules_before = await self._c.rules_enforced.async_enforced(before)
        rules_after = await self._c.rules_enforced.async_enforced(after)

        def window(view: Settings, rules: dict[str, str], entity_id: str) -> float:
            if entity_id in view.excluded:
                return 0.0
            tier = view.retention.get(entity_id) or rules.get(entity_id)
            if tier is None:
                return standard
            # "last hour only" keeps one hour; no tier keeps more than the standard
            if tier == TIER_EXCLUDED:
                return 0.0
            if long_days(tier):
                return float(long_days(tier))
            days = tier_days(tier)
            if days is None:  # "standard" against rules, or a hand-edited value
                return standard
            return min(days or 1 / 24, standard)

        total_before = total_after = now = 0.0
        for entity_id in self._c.rules.members(key):
            info = entities.get(entity_id) or {}
            rows = int(info.get("rows") or 0)
            size = estimate.state_bytes(info)
            if not rows or not size:
                continue
            per_day_bytes = size / rows * estimate.rate(info)
            now += size
            total_before += per_day_bytes * window(before, rules_before, entity_id)
            total_after += per_day_bytes * window(after, rules_after, entity_id)
        return {"now": int(now), "before": int(total_before), "after": int(total_after)}

    def _reached(self, key: str, tier: str | None) -> _Reached:
        """Members a rule would govern, those with something more exact, and what else names them."""
        view = self._c.rules.settings()
        rules = view.with_rule(key, tier or view.rules.get(key) or "1").rules
        ranked, exact = self._c.rules.ranked(rules), view.own()
        found = _Reached([], [], {}, {})
        for entity_id in self._c.rules.members(key):
            order = ranked.get(entity_id, [])
            first = order[0]["rule"] if order else key
            if entity_id in exact or (first != key and first.startswith(f"{DEVICE}:")):
                found.own.append(entity_id)
            elif first != key:
                found.longer.setdefault(first, []).append(entity_id)
            else:
                found.governed.append(entity_id)
                for other in order[1:2]:
                    found.shorter.setdefault(other["rule"], []).append(entity_id)
        return found

    def _others(self, found: dict[str, list[str]]) -> list[OtherRule]:
        """Other rules that name the same entities, for the preview."""
        rules = self._c.store.data.group_rules
        return [{"rule": k, "tier": rules[k], "entities": len(v)} for k, v in found.items()]

    async def async_preview(self, key: str, tier: str | None) -> RulePreview:
        """What a rule would reach and delete now: members, the more exact, the protected."""
        if long_days(tier) or self._c.rules.by_hand:
            await self._c.async_refresh_locked()
        self._check(key, tier)
        reached = self._reached(key, tier)
        governed, own = reached.governed, reached.own
        protected: set[str] = set()
        waiting: set[str] = set()
        cut: list[str] = []
        if tier is not None:
            protected, waiting = await self._c.rules_enforced.judge(dict.fromkeys(governed, tier))
            cut = [e for e in governed if e not in protected]
        # what keeps less afterwards: also members that fall back to a shorter rule
        members = set(self._c.rules.members(key))
        by_tier, archived = await self._c.shortening.async_split(
            self._c.rules.settings().with_rule(key, tier), members, confirms=members
        )
        return {
            "key": key,
            "tier": tier,
            "forecast": await self._forecast(key, self._c.rules.settings().with_rule(key, tier)),
            "entities": len(cut),
            "deletes": sum(len(v) for v in by_tier.values()),
            "own": own,
            "longer": self._others(reached.longer),
            "shorter": self._others(reached.shorter),
            "restart": bool(governed)
            and long_days(tier) > int(get_instance(self._c.hass).keep_days),
            "protected": sorted(protected - waiting),
            "waiting": sorted(waiting),
            "bytes": self._c.rules.estimate_purge(by_tier) if by_tier else 0,
            "by_tier": {str(k): v for k, v in by_tier.items()},
            "archived": self._c.influx.archive.later(archived),
            "safety": (
                await self._c.safety.async_safety_plan(
                    delete_bytes=self._c.rules.estimate_purge(by_tier),
                    undo=undo.AVAILABLE and bool(self._c.options[CONF_TARGETED_BACKUP]),
                )
                if by_tier
                else None
            ),
        }

    async def async_refresh_excluded(self, previewed: set[str] | None = None) -> bool:
        """Bring the entities "don't record" rules exclude up to date; True when they changed.

        Sticky while in doubt: an entity stays excluded as long as such a
        rule reaches it and nothing known needs its history; one is added
        only once its use is known and while rules may act (not right after
        a start). So a use that cannot be read for a while does not flip the
        package file (and ask for a restart) back and forth.
        """
        data = self._c.store.data
        current = set(data.rule_excluded)
        view = self._c.rules.settings()
        reached = {
            e for e, r in self._c.rules.resolve(settings=view).items() if r["tier"] == TIER_EXCLUDED
        }
        if not reached and not current:
            return False
        keep = current & reached
        if reached:
            try:
                usage = await self._c.usage.async_get(reached)
            except Exception:  # noqa: BLE001 - unknown use: nothing is added or lifted
                _LOGGER.warning('Usage not readable: "don\'t record" rules wait', exc_info=True)
                usage = {}
            ready = self._c.rules_ready()
            for entity_id in reached:
                used = usage.get(entity_id)
                if used is None or used.unknown or used.energy_unknown:
                    continue  # stays as it is: the package file does not flip
                if protects(used, TIER_EXCLUDED, self._c.rules.standard()):
                    keep.discard(entity_id)
                elif ready or entity_id in (previewed or set()):
                    # a cut the user previewed: excluded also right after a start
                    keep.add(entity_id)
        # a rule changed while the use was read (the panel, an Undo): only what still applies
        reached_now = {e for e, r in self._c.rules.resolve().items() if r["tier"] == TIER_EXCLUDED}
        keep &= reached_now
        current = set(data.rule_excluded)
        if keep == current:
            return False
        data.rule_excluded = sorted(keep)
        self._c.store.schedule_save()
        return True

    async def async_set(
        self, key: str, tier: str | None, *, expect: list[str] | None = None
    ) -> RulePreview:
        """Set or remove a rule. What keeps less afterwards is deleted right away, after
        the safety chain (saved first, Undo in the activity); when the chain stops, the
        rule stays as it was.

        ``expect``: what the confirmed preview listed. An entity that joined the
        device since, or lost its protection, is not purged at once: the
        nightly run applies the rule to it as to any later entity.
        """
        preview = await self.async_preview(key, tier)
        rules = self._c.store.data.group_rules
        previous = rules.get(key)
        by_tier = {int(k): v for k, v in preview.pop("by_tier").items()}
        joined: set[str] = set()
        if expect is not None:
            shown = set(expect)
            joined = {e for v in by_tier.values() for e in v} - shown
            by_tier = {
                k: kept for k, v in by_tier.items() if (kept := [e for e in v if e in shown])
            }

        def save() -> None:
            if tier is None:
                rules.pop(key, None)
            else:
                rules[key] = tier
            # previewed, except what joined since
            self._c.keep_longer.confirm(set(self._c.rules.members(key)) - joined)
            self._c.keep_longer.note()

        details: dict[str, Any] = {
            "key": key,
            "tier": tier,
            "previous": previous,
            "reached": preview["entities"],
        }
        purge = await self._c.purge.async_now(
            by_tier,
            apply=save,
            action="group_rule",
            details=details,
            revert={"group_rules": {key: [previous, tier]}},
        )
        if purge["blocked"]:
            return {**preview, "blocked": purge["blocked"], "rules": self._c.rules.stored()}
        if previous != tier and not by_tier:
            self._c.store.log("group_rule", 0, {**details, "entities": preview["entities"]})
        if TIER_EXCLUDED in (previous, tier):
            # the package file follows; the recorder takes it in at the next restart
            await self.async_refresh_excluded(set(by_tier.get(0, [])) if tier else None)
            await self._c.async_sync_package()
        elif long_days(previous) or long_days(tier):
            # the recorder's own purge has to leave the longest time alone
            await self._c.async_sync_package()
        self._c.store.schedule_save()
        self._c.usage.invalidate()
        await self._c.async_refresh()
        return {**preview, "blocked": None, "undo": purge["undo"], "rules": self._c.rules.stored()}

    async def async_answer(self, entity_ids: list[str], *, keep: bool) -> None:
        """Keep the history of these entities as long as before, or let it go when its time is up."""
        watch = self._c.store.data.keep_watch
        waiting = {e: str(watch["seen"][e][0]) for e in entity_ids if e in watch["pending"]}
        if not waiting:
            return  # answered already, or back under its rule
        if not keep:
            watch["let"] = sorted({*watch["let"], *waiting})
            self._c.store.schedule_save()
            await self._c.async_refresh()
            return
        entry = er.async_get(self._c.hass).async_get(next(iter(waiting)))
        tier = next(iter(waiting.values()))
        if entry and entry.device_id:
            key = f"device:{entry.device_id}"
            there = set(self._c.rules.members(key))
            # one rule for the device, when it is all about this device and shortens nothing
            if set(waiting) <= there and len(set(waiting.values())) == 1:
                shown = await self.async_preview(key, tier)
                if key not in self._c.rules.stored() and not shown["by_tier"]:
                    await self.async_set(key, tier, expect=[])
                    return
        await self._c.retention.async_apply_recorder_changes(retention=waiting)

    def forget_device(self, device_id: str) -> bool:
        """A removed device takes its rule with it (a re-paired one is a new device)."""
        key = f"{DEVICE}:{device_id}"
        rules = self._c.store.data.group_rules
        if key not in rules:
            return False
        tier = rules.pop(key)
        self._c.keep_longer.check()  # what it kept longer waits for an answer
        self._c.store.log(
            "group_rule", 0, {"key": key, "tier": None, "previous": tier, "gone": True}
        )
        self._c.store.schedule_save()
        return True

    def _check(self, key: str, tier: str | None) -> None:
        kind, ref = split_key(key)
        if tier is None:
            # removing works also when the device or integration is gone
            return
        if not is_rule_tier(tier):
            raise HomeAssistantError(f"Unknown tier {tier}")
        standard = self._c.rules.standard()
        if long_days(tier) > standard and (reason := self._c.rules.unavailable()):
            raise HomeAssistantError(f"keep_longer_{reason}")
        if kind in (AREA, CLASS) and long_days(tier) <= standard:
            raise HomeAssistantError("keep_longer_only")
        if kind == AREA and ar.async_get(self._c.hass).async_get_area(ref) is None:
            raise HomeAssistantError(f"Unknown area {ref}")
        if tier == TIER_EXCLUDED and not self._c.packages.available:
            raise HomeAssistantError("Not recording needs the packages folder")
        if kind == DEVICE and dr.async_get(self._c.hass).async_get(ref) is None:
            raise HomeAssistantError(f"Unknown device {ref}")
        if kind == INTEGRATION and not any(
            e.platform == ref for e in er.async_get(self._c.hass).entities.values()
        ):
            raise HomeAssistantError(f"Unknown integration {ref}")
