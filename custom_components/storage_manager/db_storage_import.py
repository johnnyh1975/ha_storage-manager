"""Taking over DB Storage Manager's rules, each judged first.

DB Storage Manager keeps a retention in days per entity and limits for
long-term statistics in months, in Home Assistant's storage folder. Storage
Manager knows the tiers 1, 3 and 7 days: a rule is rounded up to the next
tier, so never less stays than before. A rule longer than 7 days, or one that
keeps at least as long as the standard, has no tier and is left out. Nothing
is deleted by the import: the tiers apply from the next nightly run, the
statistics limits only once they are confirmed on the Rules page.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.helpers.recorder import get_instance
from homeassistant.helpers.storage import Store

from .const import RETENTION_TIERS, TIER_DEFAULT
from .statistics_age import STATS_KEEP_MONTHS

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator
    from .usage import EntityUsage

SOURCE = "db_storage_manager"
RETENTION_STORE = "db_storage_manager.retention"
SETTINGS_STORE = "db_storage_manager.settings"
# the tiers a rule in days can go to, shortest first
DAY_TIERS = sorted((days, tier) for tier, days in RETENTION_TIERS.items() if days > 0)


def tier_for(days: int) -> str | None:
    """The shortest tier that keeps at least ``days`` (None: no tier is that long)."""
    return next((tier for limit, tier in DAY_TIERS if limit >= days), None)


def months_for(months: int | None) -> int | None:
    """The shortest statistics limit that keeps at least ``months`` (None: no limit)."""
    if months is None:
        return None
    return next((m for m in STATS_KEEP_MONTHS if m >= months), None)


class DbStorageImport:
    """Preview and import of DB Storage Manager's rules."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: data, store and hass come from it."""
        self._c = coordinator

    def installed(self) -> bool:
        """Whether DB Storage Manager is set up (the banner shows then)."""
        return bool(self._c.hass.config_entries.async_entries(SOURCE))

    async def _stored(self) -> tuple[dict[str, int], dict[str, Any]]:
        hass = self._c.hass
        retention = await Store[dict[str, Any]](hass, 1, RETENTION_STORE).async_load() or {}
        settings = await Store[dict[str, Any]](hass, 1, SETTINGS_STORE).async_load() or {}
        rules: dict[str, int] = {}
        for entity_id, days in (retention.get("rules") or {}).items():
            try:
                rules[str(entity_id)] = int(days)
            except TypeError, ValueError:
                continue
        return rules, settings if isinstance(settings, dict) else {}

    @staticmethod
    def _reasons(used: EntityUsage, tier: str) -> list[str]:
        """Why this tier is too short: what reads the history longer (known use only).

        The same use that keeps a rule per device or integration away
        (group_rules.protects): a card showing more days, a history helper.
        """
        return [
            reason
            for reason, applies in (
                ("history", used.min_days > RETENTION_TIERS[tier]),
                ("helper", bool(used.history_readers)),
            )
            if applies
        ]

    async def async_preview(self) -> dict[str, Any]:
        """DB Storage Manager's rules, each with the tier it would get and a group.

        ``take``: nothing speaks against it (ticked). ``keep``: something reads
        the history longer than the tier keeps (unticked, with the reasons).
        ``unknown``: the use cannot be read now (ticked, no recommendation).
        ``longer``: no tier keeps this long, or the standard keeps no longer;
        left out. ``own``: Storage Manager has a setting of its own for it;
        left out. ``gone``: no such entity any more.
        """
        rules, settings = await self._stored()
        known = self._c.known_entities()
        keep_days = int(get_instance(self._c.hass).keep_days)
        data = self._c.store.data
        candidates = {
            e
            for e, days in rules.items()
            if e in known and self._c.tier_of(e) == TIER_DEFAULT and e not in data.excluded
        }
        usage = await self._c.async_usage(candidates) if candidates else {}
        items: list[dict[str, Any]] = []
        for entity_id, days in sorted(rules.items()):
            tier = tier_for(days)
            reasons: list[str] = []
            if entity_id not in known:
                group = "gone"
            elif self._c.tier_of(entity_id) != TIER_DEFAULT or entity_id in data.excluded:
                group = "own"
            elif tier is None or RETENTION_TIERS[tier] >= keep_days:
                group, tier = "longer", None
            elif (used := usage.get(entity_id)) is not None and (
                reasons := self._reasons(used, tier)
            ):
                group = "keep"
            elif used is not None and used.unknown:
                group = "unknown"
            else:
                group = "take"
            items.append(
                {
                    "entity_id": entity_id,
                    "days": days,
                    "tier": tier,
                    "group": group,
                    "reasons": reasons,
                }
            )
        stats = {
            "stats_months": months_for(settings.get("stats_keep_months")),
            "energy_months": months_for(settings.get("energy_stats_keep_months")),
            # Storage Manager's own limits are not overwritten
            "own": data.stats_keep_months is not None or data.energy_stats_keep_months is not None,
        }
        return {"items": items, "statistics": stats, "keep_days": keep_days}

    async def async_import(self, entity_ids: list[str], statistics: bool) -> dict[str, Any]:
        """Take the chosen rules (and the statistics limits) over; nothing is deleted now."""
        preview = await self.async_preview()
        wanted = set(entity_ids)
        retention = {
            i["entity_id"]: i["tier"]
            for i in preview["items"]
            if i["entity_id"] in wanted and i["group"] in ("take", "keep", "unknown") and i["tier"]
        }
        result: dict[str, Any] = {}
        if retention:
            result = await self._c.async_apply_recorder_changes(
                retention=retention, purge_now=False
            )
        stats = preview["statistics"]
        limits = (
            statistics
            and not stats["own"]
            and any(stats[k] is not None for k in ("stats_months", "energy_months"))
        )
        data = self._c.store.data
        if limits:
            self._c.set_statistics_retention(stats["stats_months"], stats["energy_months"])
            # limits applied once and switched off later would count as confirmed
            # again: imported ones wait for their own confirmation
            data.stats_limits_applied = None
        if SOURCE not in data.migrated_from:
            data.migrated_from.append(SOURCE)
        self._c.store.schedule_save()
        return {**result, "imported": len(retention), "statistics": bool(limits)}
