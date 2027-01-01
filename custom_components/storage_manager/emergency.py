"""The emergency plan, orphans, events and the backup plan as the overview shows them."""

from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict

from . import (
    database,
    safety,
)
from .const import (
    CONF_BACKUP_ROTATION,
)
from .repack import Plan as RepackPlan

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator


class OrphanSize(TypedDict):
    """The history of an entity that no longer exists."""

    entity_id: str
    bytes: int


class EventSize(TypedDict):
    """The rows of an event type."""

    event_type: str
    rows: int
    bytes: int


class Plan(TypedDict):
    """The emergency path (see Emergency.async_emergency_plan)."""

    active: bool
    free: int
    total: int
    # it starts with less free space than this
    below: int
    # and a step needs at least this
    step_floor: int
    files: int
    backups: int
    # what the rotation would free if it were on (it is off by default)
    backups_if_on: int
    rotation: bool
    docker: bool
    orphans: list[OrphanSize]
    orphan_bytes: int
    events: list[EventSize]
    event_bytes: int
    repack: RepackPlan | None
    repack_possible: bool
    # the database is on another machine: nothing here gets free
    server: bool


class Emergency:
    """The emergency plan, orphans, events and the backup plan as the overview shows them."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: hass, store and the shared data come from it."""
        self._c = coordinator

    async def async_emergency_plan(self) -> Plan:
        """The emergency path when the disk is nearly full, step by step.

        1. What frees disk space without touching the database: caches and
           logs, local backup copies the rotation may delete, Docker images.
        2. The biggest causes in the database that nothing needs (history of
           deleted entities, event types that are excluded), deleted in small
           steps without a backup. This makes room inside the database, so it
           stops growing; the file itself does not shrink yet.
        3. Repacking gives that room back to the disk, if a method fits.

        Built from the last refresh: the panel asks for it after every update,
        and a refresh here would trigger the next one.
        """
        data = self._c.data
        free = int(data["disk"]["free"])
        analysis = self._c.store.data.analysis or {}
        entities = analysis.get("entities") or {}
        orphans: list[OrphanSize] = [
            {
                "entity_id": e,
                "bytes": int(entities[e].get("est_state_bytes", entities[e].get("est_bytes", 0))),
            }
            for e in self._c.findings.orphans()["entities"]
        ]
        orphans.sort(key=lambda i: i["bytes"], reverse=True)
        events: list[EventSize] = [
            {
                "event_type": e["event_type"],
                "rows": e["rows"],
                "bytes": int(e.get("est_bytes") or 0),
            }
            for e in self._c.findings.events_overview()
            if e["excluded"] and e["deletable"]
        ]
        return {
            "active": free < safety.EMERGENCY_BELOW,
            "free": free,
            "total": int(data["disk"]["total"]),
            "below": safety.EMERGENCY_BELOW,
            "step_floor": safety.EMERGENCY_MIN_FREE,
            "files": int(data["reclaimable"]["files"]),
            "backups": int(data["reclaimable"]["backups"]),
            "backups_if_on": data["backups"]["deletable_bytes"],
            "rotation": bool(self._c.options[CONF_BACKUP_ROTATION]),
            "docker": bool(data["is_hassio"]),
            "orphans": orphans,
            "orphan_bytes": sum(i["bytes"] for i in orphans),
            "events": events,
            "event_bytes": sum(i["bytes"] for i in events),
            "repack": data["database"]["repack"],
            "repack_possible": self._c.findings.repack_possible(),
            "server": not await database.async_frees_here(self._c.hass),
        }
