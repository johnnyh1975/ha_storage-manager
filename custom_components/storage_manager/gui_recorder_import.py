"""Taking over GUI Recorder's exclusions, each judged first."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, TypedDict

from homeassistant.core import valid_entity_id
from homeassistant.helpers.storage import Store

from .retention import Applied

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator
    from .usage import EntityUsage

# where GUI Recorder keeps its exclusions
GUI_RECORDER_STORE = "gui_recorder.data"


class Judged(TypedDict):
    """An exclusion of GUI Recorder (see async_gui_recorder_preview)."""

    entity_id: str
    # take, record, unknown, gone or already
    group: str
    reasons: list[str]


class GuiRecorder(TypedDict):
    """GUI Recorder's exclusions."""

    items: list[Judged]


class Imported(Applied):
    """How taking over GUI Recorder's exclusions went."""

    imported: int


class GuiRecorderImport:
    """What GUI Recorder excludes, and taking it over."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: hass and the store come from it."""
        self._c = coordinator

    async def _excluded(self) -> list[str]:
        store: Store[dict[str, Any]] = Store(self._c.hass, 1, GUI_RECORDER_STORE)
        stored = await store.async_load()
        found = stored.get("excluded_entities") if isinstance(stored, dict) else None
        # a foreign file: only a list of entity ids counts, never the letters of a string
        if not isinstance(found, list):
            return []
        return sorted({e for e in found if isinstance(e, str) and valid_entity_id(e)})

    async def async_preview(self) -> GuiRecorder:
        """GUI Recorder's exclusions, each judged before the import.

        ``take``: nothing speaks against it. ``record``: Storage Manager
        recommends recording it again, with the reasons (the Energy dashboard,
        a statistics card or a card's history needs it, a history helper reads
        it, a custom card of an unknown kind names it). ``unknown``: its use
        cannot be read now, so nothing is recommended. ``gone``: no such entity
        any more. ``already``: Storage Manager excludes it already.
        """
        excluded = await self._excluded()
        known = self._c.known_entities()
        data = self._c.store.data
        alive = {e for e in excluded if e in known and e not in data.excluded}
        usage = await self._c.usage.async_get(alive) if alive else {}
        items: list[Judged] = []
        for entity_id in excluded:
            used = usage.get(entity_id)
            reasons = self._record_reasons(used) if used is not None else []
            if entity_id not in known:
                group = "gone"
            elif entity_id in data.excluded:
                group = "already"
            elif reasons:
                # what is known to need it counts, also while other use cannot be read
                group = "record"
            elif used is not None and used.unknown:
                group = "unknown"
            else:
                group = "take"
            items.append({"entity_id": entity_id, "group": group, "reasons": reasons})
        return {"items": items}

    @staticmethod
    def _record_reasons(used: EntityUsage) -> list[str]:
        """Why recording the entity again is better: what needs its history (known use only)."""
        return [
            reason
            for reason, applies in (
                # an Energy dashboard that cannot be read may need any total
                ("energy_maybe" if used.energy_unknown else "energy", used.energy),
                ("statistics", bool(used.statistics_cards)),
                ("history", used.min_days > 0),
                ("helper", bool(used.history_readers)),
                ("outside", used.outside_statistics),
                ("custom_card", bool(used.custom_cards)),
            )
            if applies
        ]

    async def async_import(self, entity_ids: list[str]) -> Imported:
        """Take the chosen ones of GUI Recorder's exclusions over (none: the notice goes).

        Only entities GUI Recorder excludes are taken; nothing is deleted.
        """
        excluded = await self._excluded()
        wanted = set(entity_ids)
        chosen = [e for e in excluded if e in wanted]
        result = await self._c.retention.async_apply_recorder_changes(
            excluded={e: True for e in chosen}, purge_now=False
        )
        data = self._c.store.data
        if "gui_recorder" not in data.migrated_from:
            data.migrated_from.append("gui_recorder")
            self._c.store.schedule_save()
        return {**result, "imported": len(chosen)}
