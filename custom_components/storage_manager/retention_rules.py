"""What applies to an entity: the standard, its own setting, the rules that reach it.

Everything here reads and answers. Nothing is changed, saved or deleted, so any part
may ask. What changes the settings is in retention.py (per entity), group_rules.py (per
device, area, kind of sensor and integration) and keep_longer.py (longer than the standard).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, TypedDict

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.recorder import get_instance

from . import estimate
from .const import (
    HA_DEFAULT_KEEP_DAYS,
    TIER_DEFAULT,
    TIER_EXCLUDED,
    TIER_STANDARD,
    long_days,
    tier_days,
)

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator
    from .usage import EntityUsage

KEEP_DAYS = "purge_keep_days"
DEVICE = "device"
AREA = "area"
CLASS = "class"
INTEGRATION = "integration"
KINDS = (DEVICE, AREA, CLASS, INTEGRATION)
# whose device class tells the kind of sensor
CLASS_DOMAINS = ("sensor", "binary_sensor")


class NamedBy(TypedDict):
    """A rule that names an entity."""

    # "device:<id>", "integration:<domain>", ...
    rule: str
    tier: str


@dataclass(frozen=True)
class Settings:
    """The settings that decide an entity's retention, as stored or as a change would leave them."""

    rules: dict[str, str]
    retention: dict[str, str]
    excluded: frozenset[str]
    optout: frozenset[str]

    def own(self) -> set[str]:
        """Entities with a setting of their own: no rule reaches them."""
        return {*self.retention, *self.excluded, *self.optout}

    def with_rule(self, key: str, tier: str | None) -> Settings:
        rules = dict(self.rules)
        if tier is None:
            rules.pop(key, None)
        else:
            rules[key] = tier
        return replace(self, rules=rules)

    def with_entities(self, tiers: dict[str, str], excluded: dict[str, bool]) -> Settings:
        """As ``Retention.set_tier`` and the exclusions would leave them."""
        retention = dict(self.retention)
        optout = set(self.optout)
        for entity_id, tier in tiers.items():
            retention.pop(entity_id, None)
            optout.discard(entity_id)
            if tier == TIER_STANDARD:
                optout.add(entity_id)
            elif tier_days(tier) is not None:
                retention[entity_id] = tier
        out = set(self.excluded)
        for entity_id, flag in excluded.items():
            (out.add if flag else out.discard)(entity_id)
        return replace(self, retention=retention, excluded=frozenset(out), optout=frozenset(optout))


def split_key(key: str) -> tuple[str, str]:
    kind, _, ref = key.partition(":")
    if kind not in KINDS or not ref:
        raise HomeAssistantError(f"Unknown rule key {key}")
    return kind, ref


def rule_days(tier: str) -> int | None:
    """Days of history a tier keeps ("don't record" keeps none); None for no tier at all."""
    return 0 if tier == TIER_EXCLUDED else tier_days(tier)


def sensor_class(entry: er.RegistryEntry) -> str | None:
    """The kind of sensor a rule can name: "sensor.temperature", from the registry only."""
    found = entry.device_class or entry.original_device_class
    return f"{entry.domain}.{found}" if found and entry.domain in CLASS_DOMAINS else None


def _less(tier: str) -> tuple[bool, int]:
    """Sort key: the tier that keeps longest first."""
    return tier == TIER_EXCLUDED, -(rule_days(tier) or 0)


def protects(used: EntityUsage, tier: str, standard: int) -> bool:
    """Whether this use keeps a rule of ``tier`` away from the entity (use known).

    Never away from a rule that keeps at least the standard: without it the
    entity would keep less.

    History read for longer than the rule keeps, by a history helper or by a
    program outside Home Assistant;
    for "don't record" also any history a dashboard shows, the long-term
    statistics the Energy dashboard or a statistics card needs, and an
    entity a custom card of an unknown kind names (it may draw history).
    """
    if (rule_days(tier) or 0) >= standard:
        return False
    if used.history_readers or used.outside_history or used.min_days > (rule_days(tier) or 0):
        return True
    return tier == TIER_EXCLUDED and (
        used.min_days > 0 or used.needs_statistics or bool(used.custom_cards)
    )


class Rules:
    """The settings as they stand, and what follows from them for an entity."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: hass, the stored settings and the recorder's own come from it."""
        self._c = coordinator

    # the standard, and what is kept longer

    def recorder_days(self) -> int:
        return int(get_instance(self._c.hass).keep_days)

    @property
    def locked(self) -> int | None:
        """The number the user's own YAML sets."""
        try:
            return int(self._c.locked_settings[KEEP_DAYS])
        except (KeyError, TypeError, ValueError):
            return None

    def chosen(self) -> int:
        """The standard as it was chosen, also while the recorder does not run with it yet."""
        data = self._c.store.data
        if data.standard_days is not None:
            return data.standard_days
        panel = int(data.settings.get(KEEP_DAYS) or 0) if self.locked is None else 0
        return panel or self.recorder_days()

    def longest(self) -> int:
        """The longest tier above the standard (0: none), also what an answer is still open for."""
        longest = self.needed() or 0
        return longest if longest > min(self.chosen(), self.coming()) else 0

    def needed(self) -> int | None:
        """The longest tier, whatever the standard is: the number that is ours in a file taken over."""
        data = self._c.store.data
        tiers = (*data.retention.values(), *data.group_rules.values())
        return max((*map(long_days, tiers), *self.held().values()), default=0) or None

    def coming(self) -> int:
        """What the recorder keeps from the next start on, as it is written now."""
        panel = self._c.store.data.settings.get(KEEP_DAYS)
        return self.locked or int(panel or 0) or HA_DEFAULT_KEEP_DAYS

    def is_longer(self, tier: Any) -> bool:
        """Whether a tier keeps more than the standard."""
        return long_days(tier) > self.standard()

    @property
    def by_hand(self) -> bool:
        """The number is the user's to write: it is in their YAML, or there is no package file."""
        return KEEP_DAYS in self._c.locked_settings or not self._c.packages.available

    def raised(self) -> bool:
        """Whether the recorder runs with a number Storage Manager wrote or asked for.

        Only what it runs with counts, not what stands in a file by now: an
        edit there means nothing before the restart.
        """
        data = self._c.store.data
        days = self.recorder_days()
        if data.standard_days is None or days <= data.standard_days:
            return False
        if days in data.standard_asked:
            return True
        # the same number written by the user, unasked, is theirs, and so is one
        # they wrote into the package file: the rest is not cut to the standard then
        return (
            self._c.package_days_ours
            and self._c.package_at_start.get(KEEP_DAYS) == days
            and self.locked != days
        )

    def enforced(self) -> bool:
        """Whether the rest is cut to the standard here: not while the user keeps everything."""
        return self.raised() and bool(get_instance(self._c.hass).auto_purge)

    def standard(self) -> int:
        """Days everything without a setting of its own keeps."""
        standard = self._c.store.data.standard_days
        return int(standard) if standard is not None and self.raised() else self.recorder_days()

    def days(self) -> dict[str, int]:
        """Entity -> days, for the entities kept longer than the standard."""
        standard = self.standard()
        days = self.rule_days()
        for entity_id, kept in self.held().items():
            days[entity_id] = max(kept, days.get(entity_id, 0))
        for entity_id, tier in self._c.store.data.retention.items():
            if long_days(tier) > standard:
                days[entity_id] = long_days(tier)
        return days

    def by_rule(self) -> dict[str, tuple[int, str]]:
        """Entity -> days and the rule, for those a rule keeps longer than the standard."""
        if not any(map(long_days, self._c.store.data.group_rules.values())):
            return {}
        standard = self.standard()
        return {
            entity_id: (days, found["rule"])
            for entity_id, found in self.resolve().items()
            if (days := long_days(found["tier"])) > standard
        }

    def rule_days(self) -> dict[str, int]:
        """Entity -> days, for those a rule keeps longer than the standard."""
        return {entity_id: days for entity_id, (days, _rule) in self.by_rule().items()}

    def held(self) -> dict[str, int]:
        """Entity -> days, for those no rule keeps that long any more and nobody was asked."""
        watch = self._c.store.data.keep_watch
        return {e: watch["seen"][e][0] for e in watch["pending"]}

    def waiting(self) -> dict[str, list[Any]]:
        """Entity -> [days, rule], for those that wait for their notice."""
        watch = self._c.store.data.keep_watch
        return {e: list(watch["seen"][e]) for e in watch["pending"]}

    def recorder_setting(self) -> int | None:
        """The ``purge_keep_days`` the package needs; None: nothing to raise there.

        Never less than without it: the package's own number, or the recorder's
        default. That would cut everything else at the next restart.
        """
        without = int(self._c.store.data.settings.get(KEEP_DAYS) or HA_DEFAULT_KEEP_DAYS)
        longest = self.longest()
        return longest if longest > without and not self.by_hand else None

    def unavailable(self) -> str | None:
        """Why a longer tier cannot be set: the reason's key, None when it can."""
        return None if get_instance(self._c.hass).auto_purge else "purge_off"

    def locked_settings(self) -> dict[str, Any]:
        """What the panel shows as locked: a number raised by hand is not the standard."""
        raised = self.raised()
        return {
            key: value
            for key, value in self._c.locked_settings.items()
            if key != KEEP_DAYS or not raised
        }

    # rules per device, area, kind of sensor and integration

    def stored(self) -> dict[str, str]:
        """The rules as stored: ``device:<id>``, ``area:<id>``, ``class:<domain>.<class>`` or
        ``integration:<domain>`` -> tier."""
        return dict(self._c.store.data.group_rules)

    def members(self, key: str) -> list[str]:
        """The entities a rule key names, whatever their own tier."""
        kind, ref = split_key(key)
        reg = er.async_get(self._c.hass)
        if kind == DEVICE:
            return sorted(e.entity_id for e in er.async_entries_for_device(reg, ref, True))
        areas = self._areas()
        return sorted(e.entity_id for e in reg.entities.values() if key in self._keys(e, areas))

    def _areas(self) -> dict[str, str]:
        """Device -> its area."""
        # typed as a collection of devices, a mapping by id at run time
        items: Any = dr.async_get(self._c.hass).devices
        devices = items.values() if isinstance(items, Mapping) else items
        return {d.id: d.area_id for d in devices if d.area_id}

    @staticmethod
    def _keys(entry: er.RegistryEntry, areas: dict[str, str]) -> list[str]:
        """Every rule key that names an entity, its device's first."""
        area = entry.area_id or areas.get(entry.device_id or "")
        kind = sensor_class(entry)
        return [
            *([f"{DEVICE}:{entry.device_id}"] if entry.device_id else []),
            *([f"{AREA}:{area}"] if area else []),
            *([f"{CLASS}:{kind}"] if kind else []),
            f"{INTEGRATION}:{entry.platform}",
        ]

    def ranked(self, rules: dict[str, str]) -> dict[str, list[NamedBy]]:
        """Entity -> the rules that name it, the one that applies first."""
        areas = self._areas() if any(k.startswith(f"{AREA}:") for k in rules) else {}
        standard = self.standard()
        out: dict[str, list[NamedBy]] = {}
        for entry in er.async_get(self._c.hass).entities.values():
            found: list[NamedBy] = [
                {"tier": rules[key], "rule": key}
                for key in self._keys(entry, areas)
                if key in rules
                and (
                    not key.startswith((f"{AREA}:", f"{CLASS}:"))
                    or long_days(rules[key]) > standard
                )
            ]
            if found:
                # stable: with the same time the area comes before the kind, then the integration
                found.sort(key=lambda r: (not r["rule"].startswith(f"{DEVICE}:"), _less(r["tier"])))
                out[entry.entity_id] = found
        return out

    def settings(self) -> Settings:
        """The settings as stored now."""
        data = self._c.store.data
        return Settings(
            rules=dict(data.group_rules),
            retention=dict(data.retention),
            excluded=frozenset(data.excluded),
            optout=frozenset(data.group_optout),
        )

    def resolve(
        self, *, own_too: bool = False, settings: Settings | None = None
    ) -> dict[str, NamedBy]:
        """Entity -> {"tier", "rule"} for entities a rule reaches and nothing more exact does.

        An entity's own tier, its exclusion, or "standard" set on purpose
        (``group_optout``) is more exact than any rule. ``own_too`` lists
        those as well: the rule that would apply without their own setting.
        """
        view = settings or self.settings()
        rules = view.rules
        if not rules:
            return {}
        own = set() if own_too else view.own()
        return {e: found[0] for e, found in self.ranked(rules).items() if e not in own}

    def reaching(self) -> dict[str, list[NamedBy]]:
        """Entity -> every rule that names it, the one that applies first.

        The first one applies unless the entity has a setting of its own;
        the others are overridden. Explains "why" in the panel.
        """
        rules = self.settings().rules
        return self.ranked(rules) if rules else {}

    # one entity, and a group of them

    def tier_of(self, entity_id: str) -> str:
        """The entity's own setting: a tier, "standard" against a rule, or "default"."""
        data = self._c.store.data
        if entity_id in data.retention:
            return data.retention[entity_id]
        return TIER_STANDARD if entity_id in data.group_optout else TIER_DEFAULT

    def estimate_purge(self, by_tier: dict[int, list[str]]) -> int:
        """Rough bytes freed when purging entities down to keep_days."""
        analysis = self._c.store.data.analysis or {}
        entities = analysis.get("entities") or {}
        total = 0
        for keep_days, entity_ids in by_tier.items():
            for entity_id in entity_ids:
                # long-term statistics are not touched by purge_entities
                total += estimate.freed_bytes(entities.get(entity_id) or {}, keep_days)
        return total
