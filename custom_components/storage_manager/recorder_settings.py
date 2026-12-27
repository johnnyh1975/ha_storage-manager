"""Recorder settings and exclusions: the package file Storage Manager writes."""

from __future__ import annotations

import asyncio
from fnmatch import fnmatch
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import valid_entity_id
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.recorder import get_instance
from homeassistant.helpers.storage import Store

from . import recorder_config
from .const import RETENTION_TIERS

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator
    from .usage import EntityUsage

_LOGGER = logging.getLogger(__name__)

# where GUI Recorder keeps its exclusions
GUI_RECORDER_STORE = "gui_recorder.data"


class RecorderSettings:
    """Exclusions, filters and recorder settings, written to the package file."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: data, store and hass come from it."""
        self._c = coordinator
        self._package_lock = asyncio.Lock()

    def desired_block(self) -> dict[str, Any]:
        """The recorder block the package file should contain."""
        data = self._c.store.data
        templates = [
            block
            for entity_id in sorted(data.lean_templates)
            for block in data.lean_templates[entity_id]["blocks"]
        ]
        # own exclusions and those of "don't record" rules per device or integration
        excluded = sorted({*data.excluded, *data.rule_excluded})
        # what the user's own YAML sets is theirs: twice the same key breaks the configuration
        settings = {k: v for k, v in data.settings.items() if k not in self._c.locked_settings}
        if longest := self._c.keep_longer.recorder_setting():
            # entities kept longer: Home Assistant's purge must not take their history
            settings["purge_keep_days"] = max(longest, int(settings.get("purge_keep_days") or 0))
        return recorder_config.build_block(
            excluded, data.filters, settings, data.stats_off, templates
        )

    def not_taken_over(self) -> dict[str, Any] | None:
        """What should be in force since the start and is not; None: all is well.

        Home Assistant drops the recorder part of the package file when the
        user's own YAML sets the same key, the file or the packages line can be
        gone, and a future version may keep these settings somewhere else.
        Without a word the entities kept longer would then lose their history,
        and excluded ones would be recorded.
        """
        block, instance = self._c.package_expected, get_instance(self._c.hass)
        out: dict[str, Any] = {}
        wanted = recorder_config.block_settings(block).get("purge_keep_days")
        if wanted is not None and int(wanted) != int(instance.keep_days):
            out["days"] = {"wanted": int(wanted), "running": int(instance.keep_days)}
        elif dropped := self._c.keep_longer.dropped():
            out["days"] = dropped
        # an entity the user's own YAML includes by name is recorded all the same
        own = set((self._c.yaml_filters.get("include") or {}).get("entities") or [])
        excluded = [e for e in recorder_config.block_entities(block) if e not in own]
        # without the attribute (a later Home Assistant) this cannot be checked
        recorded = getattr(instance, "entity_filter", lambda _entity_id: False)
        still = [e for e in excluded if recorded is None or recorded(e)]
        if still:
            out["entities"] = len(still)
        return out or None

    def status(self) -> dict[str, Any]:
        """Status of tiers/exclusions/settings incl. pending restart."""
        data = self._c.store.data
        written = recorder_config.block_items(data.package_written)
        at_start = recorder_config.block_items(self._c.package_at_start)
        if not self._c.packages.available or self._c.package_by_hand:
            # nothing is read from the file: no restart helps, the packages line does;
            # nor does one when the file is the user's and is not written again
            written = at_start = set()
        desired = recorder_config.block_items(self.desired_block())
        instance = get_instance(self._c.hass)
        return {
            "packages": self._c.packages.as_dict(),
            "excluded_count": len(data.excluded),
            "rule_excluded_count": len(data.rule_excluded),
            "core_entity_options": self._c.core_entity_options,
            "retention_count": len(data.retention),
            "restart_required": written != at_start,
            "not_taken_over": self.not_taken_over(),
            "pending_restart": sorted(written ^ at_start),
            "unwritten": sorted(desired ^ written),
            "yaml_filters": self._c.yaml_filters,
            "keep_days": self._c.standard_days(),
            "tiers": dict(RETENTION_TIERS),
            "filters": {k: data.filters.get(k, []) for k in recorder_config.FILTER_KEYS},
            "exclusion_orphans": self.exclusion_orphans(),
            "settings": data.settings,
            "locked_settings": self._c.keep_longer.locked_settings(),
            "keep_longer": self._c.keep_longer.status(),
            "effective_settings": {
                "purge_keep_days": self._c.standard_days(),
                "commit_interval": instance.commit_interval,
                "auto_purge": instance.auto_purge,
                "auto_repack": instance.auto_repack,
            },
        }

    async def async_compare_file(self, current: dict[str, Any]) -> None:
        """At a start: the package file is not the one stored as written.

        Edited or emptied by hand, or a crash between writing the file and
        saving the store. No restart brings the two together, so the file is
        written again by the sync of this start; the restart after that ends
        the notice. History comes first: a longer retention found in the file
        is kept. A file with something of the user's own in it stays as it is.
        """
        data = self._c.store.data
        written = data.package_written
        if recorder_config.block_items(current) == recorder_config.block_items(written):
            return
        ours = await self._c.hass.async_add_executor_job(
            recorder_config.package_only_ours, self._c.packages
        )
        templates = written.get(recorder_config.TEMPLATE_KEY) or []
        added = [t for t in current.get(recorder_config.TEMPLATE_KEY) or [] if t not in templates]
        if not ours or added:
            self._c.package_by_hand = True
            _LOGGER.warning(
                "%s was edited by hand and is left as it is; the next change in "
                "Storage Manager writes it again",
                self._c.packages.file,
            )
            return
        longer = {
            key: value
            for key, value in recorder_config.longer_settings(current, self.desired_block()).items()
            if key not in self._c.locked_settings
        }
        data.settings = {**data.settings, **longer}
        if days := longer.get("purge_keep_days"):
            self._c.keep_longer.set_standard(days)
        _LOGGER.warning(
            "%s is not as Storage Manager wrote it; it is written again%s",
            self._c.packages.file,
            f", keeping {longer} from it" if longer else "",
        )
        data.package_written = dict(current)
        self._c.store.schedule_save()

    async def async_sync_package(self) -> bool:
        """Write the package file if it differs. False when packages are missing.

        One write at a time, each with the settings as they are when its turn
        comes: several renames at once (a device renamed with its entities)
        must not write over each other.
        """
        async with self._package_lock:
            return await self._async_sync_package()

    async def _async_sync_package(self) -> bool:
        if self._c.store.closed:
            # unloaded (a reload, the removal): the next instance writes the file
            return False
        data = self._c.store.data
        desired = self.desired_block()
        if (
            recorder_config.block_items(desired)
            == recorder_config.block_items(data.package_written)
            and desired == data.package_written
        ):
            return True
        if not self._c.packages.available:
            return False
        await self._c.hass.async_add_executor_job(
            recorder_config.write_package, self._c.packages, desired
        )
        self._c.package_by_hand = False
        data.package_written = desired
        data.excluded_written = list(data.excluded)
        self._c.store.schedule_save()
        return True

    async def async_apply(
        self,
        *,
        filters: dict[str, list[str]] | None = None,
        settings: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Change exclusion filters and/or global recorder settings."""
        data = self._c.store.data
        if filters is not None and (unknown := set(filters) - set(recorder_config.FILTER_KEYS)):
            raise HomeAssistantError(f"Unknown filter {', '.join(sorted(unknown))}")
        before = data.settings.get("purge_keep_days")
        standard = None
        if settings is not None:
            # all of it is checked before any of it changes
            try:
                settings, standard = self._c.keep_longer.split_standard(settings)
                if (
                    before
                    and "purge_keep_days" not in settings
                    and "purge_keep_days" not in self._c.locked_settings
                ):
                    # a form opened before the number was stored here: not cleared (that is None)
                    settings = {**settings, "purge_keep_days": before}
                settings = recorder_config.validate_settings(settings, set(self._c.locked_settings))
            except ValueError as err:
                raise HomeAssistantError(str(err)) from err
        if filters is not None:
            data.filters = {
                key: sorted({str(v).strip() for v in values if str(v).strip()})
                for key, values in filters.items()
            }
        if settings is not None:
            data.settings = settings
            if standard is not None:
                self._c.keep_longer.set_standard(standard)
            elif "purge_keep_days" in self._c.locked_settings:
                pass  # not set here: the standard is not this setting
            elif data.settings.get("purge_keep_days") != before:
                # only a change of this number, not every save, moves the standard
                self._c.keep_longer.set_standard(data.settings.get("purge_keep_days"))
        self._c.store.schedule_save()
        written = await self.async_sync_package()
        self._c.store.log("recorder_changes", 0, {"settings": True})
        await self._c.async_refresh()
        status = self.status()
        return {
            "packages_missing": not written,
            "restart_required": status["restart_required"],
            "status": status,
        }

    def exclusion_orphans(self) -> dict[str, list[str]]:
        """Our exclusions that match nothing that exists any more."""
        known = self._c.known_entities()
        data = self._c.store.data
        domains = {e.split(".", 1)[0] for e in known}
        globs = [
            g for g in data.filters.get("entity_globs", []) if not any(fnmatch(e, g) for e in known)
        ]
        return {
            "entities": sorted(e for e in data.excluded if e not in known),
            "domains": sorted(d for d in data.filters.get("domains", []) if d not in domains),
            "entity_globs": sorted(globs),
        }

    async def async_remove_exclusion_orphans(self) -> dict[str, Any]:
        """Drop exclusions that match nothing."""
        orphans = self.exclusion_orphans()
        data = self._c.store.data
        data.excluded = [e for e in data.excluded if e not in orphans["entities"]]
        for key in ("domains", "entity_globs"):
            data.filters[key] = [v for v in data.filters.get(key, []) if v not in orphans[key]]
        self._c.store.schedule_save()
        written = await self.async_sync_package()
        await self._c.async_refresh()
        return {"removed": sum(map(len, orphans.values())), "packages_missing": not written}

    # ---- GUI Recorder's exclusions -------------------------------------------

    async def _gui_recorder_excluded(self) -> list[str]:
        store: Store[dict[str, Any]] = Store(self._c.hass, 1, GUI_RECORDER_STORE)
        stored = await store.async_load()
        found = stored.get("excluded_entities") if isinstance(stored, dict) else None
        # a foreign file: only a list of entity ids counts, never the letters of a string
        if not isinstance(found, list):
            return []
        return sorted({e for e in found if isinstance(e, str) and valid_entity_id(e)})

    async def async_gui_recorder_preview(self) -> dict[str, Any]:
        """GUI Recorder's exclusions, each judged before the import.

        ``take``: nothing speaks against it. ``record``: Storage Manager
        recommends recording it again, with the reasons (the Energy dashboard,
        a statistics card or a card's history needs it, a history helper reads
        it, a custom card of an unknown kind names it). ``unknown``: its use
        cannot be read now, so nothing is recommended. ``gone``: no such entity
        any more. ``already``: Storage Manager excludes it already.
        """
        excluded = await self._gui_recorder_excluded()
        known = self._c.known_entities()
        data = self._c.store.data
        alive = {e for e in excluded if e in known and e not in data.excluded}
        usage = await self._c.async_usage(alive) if alive else {}
        items: list[dict[str, Any]] = []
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

    async def async_import_gui_recorder(self, entity_ids: list[str]) -> dict[str, Any]:
        """Take the chosen ones of GUI Recorder's exclusions over (none: the notice goes).

        Only entities GUI Recorder excludes are taken; nothing is deleted.
        """
        excluded = await self._gui_recorder_excluded()
        wanted = set(entity_ids)
        chosen = [e for e in excluded if e in wanted]
        result = await self._c.async_apply_recorder_changes(
            excluded={e: True for e in chosen}, purge_now=False
        )
        data = self._c.store.data
        if "gui_recorder" not in data.migrated_from:
            data.migrated_from.append("gui_recorder")
            self._c.store.schedule_save()
        return {"imported": len(chosen), **result}

    def mark_migration_seen(self, source: str) -> None:
        """A switch-over notice was read: it does not show again."""
        data = self._c.store.data
        if source not in data.migrated_from:
            data.migrated_from.append(source)
            self._c.store.schedule_save()
