"""What the last analysis and refresh mean: what is left over, what a backup plan would delete.

Everything here reads and answers, like retention_rules.py: nothing is changed, saved or
deleted, so any part may ask.
"""

from __future__ import annotations

from collections.abc import Mapping
import time
from typing import TYPE_CHECKING, Any, TypedDict

from homeassistant.const import ATTR_RESTORED
from homeassistant.core import CoreState
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from . import advisor, database, undo
from . import backups as backup_mod
from .analysis_types import EntityInfo, EventInfo
from .const import (
    CONF_KEEP_DAILY,
    CONF_KEEP_MONTHLY,
    CONF_KEEP_WEEKLY,
    CONF_REQUIRE_OFFSITE,
    LOGBOOK_EVENT_TYPES,
    ORPHAN_QUIET_HOURS,
    SYSTEM_LOG_EVENT,
    SYSTEM_LOG_MIN_ROWS,
    TIER_DEFAULT,
)
from .store import is_damaged

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator

# the integration behind the sensors the Energy dashboard makes
ENERGY = "energy"


class Orphans(TypedDict):
    """Recorded entities and statistics whose entity no longer exists."""

    entities: list[str]
    entity_bytes: int
    statistics: list[str]
    statistic_bytes: int


class EventType(EventInfo):
    """A recorded event type, and what deleting it would mean."""

    # not recorded any more
    excluded: bool
    # the logbook shows it
    logbook: bool
    deletable: bool


class SystemLog(TypedDict):
    """The events system_log fires for each entry in the log."""

    fire_event: bool
    rows: int
    bytes: int


class Findings:
    """Figures from the last analysis and refresh."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: hass, store and the shared data come from it."""
        self._c = coordinator

    def orphans(self) -> Orphans:
        """Recorded entities / statistics whose entity no longer exists."""
        analysis = self._c.store.data.analysis or {}
        known = self._c.known_entities()
        # one that recorded lately is not taken for gone: an integration that
        # retries its setup (a device offline at the start) has no entity now.
        # Counted back from when the analysis looked, not from now: its
        # "newest" is only as new as the analysis, which may be a day old
        measured = analysis.get("generated_at")
        measured = float(measured) if isinstance(measured, int | float) else time.time()
        # its "newest" values were read from the start of the analysis on
        took = analysis.get("duration_s")
        measured -= float(took) if isinstance(took, int | float) else 0.0
        lately = min(measured, time.time()) - ORPHAN_QUIET_HOURS * 3600

        def quiet(last: Any) -> bool:
            return not isinstance(last, int | float) or last < lately

        # kept on purpose, also after the entity is gone: not offered
        longer = self._c.rules.days()
        forever = set(self._c.store.data.stats_forever)
        entities = analysis.get("entities") or {}
        orphan_entities = sorted(
            e
            for e, info in entities.items()
            if e not in known and e not in longer and quiet(info.get("newest"))
        )
        stats = analysis.get("statistics") or {}
        orphan_stats = sorted(
            s
            for s, info in stats.items()
            if info.get("source") == "recorder"
            # imported under a sensor's id (a meter's old years): never had an entity
            and not info.get("imported")
            and s not in known
            and s not in forever
            and quiet(info.get("last"))
        )
        return {
            "entities": orphan_entities,
            "entity_bytes": sum(
                entities[e].get("est_state_bytes", entities[e].get("est_bytes", 0))
                for e in orphan_entities
            ),
            "statistics": orphan_stats,
            "statistic_bytes": sum(int(stats[s].get("est_bytes") or 0) for s in orphan_stats),
        }

    def backup_plan(
        self,
        backup_list: backup_mod.Listing | None = None,
        options: Mapping[str, Any] | None = None,
        small: Mapping[str, Any] | None = None,
    ) -> list[backup_mod.Planned]:
        """Rotation plan for local backup copies, with other ``options`` for a preview.

        ``small``: other settings of the small backups; switched off, theirs are thinned out too.
        """
        options = {**self._c.options, **(options or {})}
        small = {**self._c.small_backups.settings, **(small or {})}
        if backup_list is None:
            backup_list = self._c.cached_value("backups")
        if not backup_list:
            return []
        return backup_mod.plan_rotation(
            backup_list["backups"],
            keep_daily=int(options[CONF_KEEP_DAILY]),
            keep_weekly=int(options[CONF_KEEP_WEEKLY]),
            keep_monthly=int(options[CONF_KEEP_MONTHLY]),
            require_offsite=bool(options[CONF_REQUIRE_OFFSITE]),
            hold="db_damaged" if self._database_damaged() else None,
            recent=self._backups_before_changes(),
            small_on=bool(small["on"]),
            damaged=backup_list.get("damaged") or (),
            kept=self._c.store.data.kept_backups,
            small_keep=int(small["keep"]),
        )

    def _backups_before_changes(self) -> frozenset[str]:
        """Backups the safety chain made before a change within the Undo window."""
        since = dt_util.utcnow().timestamp() - undo.KEEP_DAYS * 86400
        return frozenset(
            name for name, when in self._c.store.data.change_backups.items() if when >= since
        )

    def _database_damaged(self) -> bool:
        """The last integrity check found damage: older backups may be the healthy copy."""
        return is_damaged(self._c.store.data.integrity)

    def events_overview(self) -> list[EventType]:
        """Recorded event types with what deleting them would mean."""
        events = (self._c.store.data.analysis or {}).get("events") or []
        excluded = set(self._c.store.data.filters.get("event_types", []))
        excluded |= set(((self._c.yaml_filters or {}).get("exclude") or {}).get("event_types", []))
        return [
            {
                **event,
                "excluded": event["event_type"] in excluded,
                "logbook": event["event_type"] in LOGBOOK_EVENT_TYPES,
                "deletable": event["event_type"] not in database.PROTECTED_EVENT_TYPES,
            }
            for event in events
        ]

    def system_log_events(self) -> SystemLog | None:
        """system_log_event rows pile up when system_log fires an event per log entry."""
        handler = self._c.hass.data.get("system_log")
        fire_event = bool(getattr(handler, "fire_event", False))
        events = (self._c.store.data.analysis or {}).get("events") or []
        row = next((e for e in events if e["event_type"] == SYSTEM_LOG_EVENT), None)
        rows = int(row["rows"]) if row else 0
        if not fire_event and rows < SYSTEM_LOG_MIN_ROWS:
            return None
        return {
            "fire_event": fire_event,
            "rows": rows,
            "bytes": int(row.get("est_bytes") or 0) if row else 0,
        }

    def events_selection(self, event_types: list[str] | None) -> list[EventType]:
        """Event types to delete: every excluded type for None, the given ones otherwise
        (an empty list names none)."""
        events = [e for e in self.events_overview() if e["deletable"]]
        if event_types is not None:
            wanted = set(event_types)
            return [e for e in events if e["event_type"] in wanted]
        return [e for e in events if e["excluded"]]

    def entity_facts(self, entity_id: str, info: EntityInfo) -> advisor.EntityFacts:
        state = self._c.hass.states.get(entity_id)
        entry = er.async_get(self._c.hass).async_get(entity_id)
        attrs = state.attributes if state is not None else {}
        capabilities = (entry.capabilities or {}) if entry else {}
        data = self._c.store.data
        current = (
            advisor.EXCLUDED
            if entity_id in data.excluded
            else data.retention.get(entity_id, TIER_DEFAULT)
        )
        category = entry.entity_category if entry else None
        return advisor.EntityFacts(
            entity_id=entity_id,
            rows=int(info.get("rows", 0)),
            rows_24h=int(info.get("rows_24h", 0)),
            attr_len=int(info.get("attr_len", 0)),
            state_len=int(info.get("state_len", 0)),
            est_state_bytes=int(info.get("est_state_bytes", info.get("est_bytes", 0))),
            est_bytes=int(info.get("est_bytes", 0)),
            stat_rows=int(info.get("stat_rows", 0)),
            est_attr_bytes=int(info.get("est_attr_bytes", 0)),
            oldest=info.get("oldest"),
            newest=info.get("newest"),
            cut_from=info.get("cut_from"),
            attr_only=int(info.get("attr_only", 0)),
            platform=entry.platform if entry else None,
            unit=attrs.get("unit_of_measurement"),
            source_type=attrs.get("source_type"),
            state_class=attrs.get("state_class") or capabilities.get("state_class"),
            device_class=attrs.get("device_class")
            or (entry.device_class or entry.original_device_class if entry else None),
            entity_category=str(category.value if hasattr(category, "value") else category)
            if category
            else None,
            current=current,
        )

    def energy_ready(self) -> bool:
        """Home Assistant runs and the energy sensors are set up.

        Before that every one of them still lacks its state.
        """
        hass = self._c.hass
        return hass.state is CoreState.running and f"{ENERGY}.sensor" in hass.config.components

    def energy_left_over(self, entity_id: str) -> bool:
        """The Energy dashboard no longer makes this sensor.

        Home Assistant writes the "restored" placeholder for a registry entry
        nothing provides, at the start and when an entity goes at run time.
        No state at all is something else: a sensor enabled again that only
        comes back with the next restart.
        """
        if not self.energy_ready():
            return False
        entry = er.async_get(self._c.hass).async_get(entity_id)
        if entry is None or entry.platform != ENERGY:
            return False
        state = self._c.hass.states.get(entity_id)
        return state is not None and bool(state.attributes.get(ATTR_RESTORED))

    def is_backup_kept(self, backup_id: str) -> bool:
        """A person keeps this backup: nothing here deletes it."""
        return backup_id in self._c.store.data.kept_backups

    def repack_possible(self) -> bool:
        """Whether a repack fits on the disk (SQLite: measured page layout)."""
        if not self._c.data:
            return False
        plan = self._c.data["database"].get("repack")
        if plan is not None:
            return plan["method"] is not None
        size = float(self._c.data["database"]["size"] or 0)
        return bool(self._c.data["disk"]["free"] > size * 1.1)

    def live_bytes(self) -> int:
        """Data in the database file (without free pages) as far as known."""
        repack_plan = self._c.data["database"].get("repack")
        if repack_plan is not None:
            return int(repack_plan["live_bytes"])
        return int(self._c.data["database"]["size"] or 0)
