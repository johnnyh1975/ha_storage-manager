"""Coordinator and actions for Storage Manager."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from datetime import timedelta
from functools import partial
import logging
import time
from typing import Any, NotRequired, TypedDict

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CoreState, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    entity_registry as er,
)
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.hassio import is_hassio
from homeassistant.helpers.recorder import get_instance
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import (
    addons,
    cleanup,
    database,
    db_storage_import,
    disk,
    estimate,
    external_backups,
    files,
    folder_explorer,
    grafana,
    group_rules,
    health,
    influx_archive,
    influx_types,
    logs,
    meter_jumps,
    network_search,
    recorder_config,
    recorder_usage,
    repack,
    rescue,
    rescue_sources,
    safety,
    settings_copy,
    statistic_move,
    write_heatmap,
)
from . import backups as backup_mod
from .advice import NOTHING_FREE, Advice, free_now
from .analysis_types import Analysis, Progress
from .cleanup import CleanupService
from .const import (
    ADDONS_MAX_AGE,
    ANALYSIS_MAX_AGE,
    ANALYSIS_PAUSE_AFTER_FAILURE,
    ANALYSIS_PAUSE_AFTER_STOP,
    BACKUPS_MAX_AGE,
    BREAKDOWN_MAX_AGE,
    CONF_ANALYSIS_HOUR,
    CONF_BACKUP_ROTATION,
    CONF_LOW_SPACE_PERCENT,
    CONF_UPDATE_INTERVAL,
    DEFAULT_OPTIONS,
    DOMAIN,
    EVENT_NIGHTLY_RUN,
    FILES_MAX_AGE,
    HA_DEFAULT_KEEP_DAYS,
    PACKAGE_AT_START,
    PACKAGE_DAYS_OURS,
    PACKAGE_EXPECTED,
    RULES_START_GRACE,
    SAMPLE_INTERVAL_MIN,
    SCHEMA_MAX_AGE,
    SIGNAL_UPDATED,
)
from .dead import DeadEntities
from .emergency import Emergency
from .entity_list import EntityList
from .entity_refs import EntityRefs
from .errors import ClosingLock, stopped_by_unload
from .event_retention import EventRetention
from .findings import Findings
from .group_rules import GroupRules
from .gui_recorder_import import GuiRecorderImport
from .health_service import HealthService
from .influx import Influx
from .keep_longer import KeepLonger
from .lean_templates import LeanTemplates
from .notifications import Notifier
from .outlook import Outlook
from .overview_types import Overview
from .purge import Purge
from .purge_watch import PurgeWatch
from .recorder_settings import (
    RecorderSettings,
)
from .renames import Renames
from .retention import Retention
from .retention_rules import Rules
from .rules_enforced import RulesEnforced
from .safety_service import Safety
from .shortening import Shortening
from .small_backups import SmallBackups
from .standard_run import StandardRun
from .statistics_age import StatisticsAge
from .store import ManagerStore, is_damaged
from .switched_off import SwitchedOff
from .thinning import BackupThinning
from .tiers import Tiers
from .undo_files import UndoFiles
from .undo_service import UndoService
from .unused_statistics import UnusedStatistics
from .usage_lookup import UsageLookup
from .watch import PostDisableWatch

_LOGGER = logging.getLogger(__name__)

# seconds an open repair is given before a needed number of days is written
REPAIR_OPEN = 600


class NightlyRun(TypedDict):
    """What a nightly run did, also the data of its event."""

    trigger: str
    # entities purged by their retention, and those archived
    entities: int
    archived: int
    statistics_rows: int
    event_rows: int
    backups_bytes: int
    seconds: float
    errors: list[str]
    # cut short by a reload
    interrupted: NotRequired[bool]


class StorageCoordinator(DataUpdateCoordinator[Overview]):
    """Collects disk/database/backup data and executes cleanups."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, store: ManagerStore) -> None:
        """Initialize."""
        self.options = {**DEFAULT_OPTIONS, **entry.options}
        self.setup_at = time.time()
        self.rules = Rules(self)
        self.findings = Findings(self)
        self.usage = UsageLookup(self)
        self.rules_enforced = RulesEnforced(self)
        self.shortening = Shortening(self)
        self.tiers = Tiers(self)
        self.purge = Purge(self)
        self.standard_run = StandardRun(self)
        self.gui_recorder = GuiRecorderImport(self)
        self.undo_files = UndoFiles(self)
        self.entity_refs = EntityRefs(self)
        self.health = HealthService(self)
        self.undo = UndoService(self)
        self.dead = DeadEntities(self)
        self.statistics_age = StatisticsAge(self)
        self.recorder_settings = RecorderSettings(self)
        self.db_storage_import = db_storage_import.DbStorageImport(self)
        self.renames = Renames(self)
        self.thinning = BackupThinning(self)
        self.small_backups = SmallBackups(self)
        self.group_rules = GroupRules(self)
        self.notifier = Notifier(self)
        self.event_retention = EventRetention(self)
        self.keep_longer = KeepLonger(self)
        self.purge_watch = PurgeWatch(self)
        self.outlook = Outlook(self)
        self.statistic_move = statistic_move.StatisticMove(self)
        self.rescue = rescue.Rescue(self)
        self.meter_jumps = meter_jumps.MeterJumps(self)
        self.influx = Influx(self)
        self.grafana = grafana.Grafana(self)
        self.lean_templates = LeanTemplates(self)
        self.folders = folder_explorer.FolderExplorer(self)
        self.emergency = Emergency(self)
        self.retention = Retention(self)
        self.safety = Safety(self)
        self.entity_list = EntityList(self)
        self.unused = UnusedStatistics(self)
        self.advice = Advice(self)
        self.cleanup = CleanupService(self)
        self.watch = PostDisableWatch(self)
        self.switched_off = SwitchedOff(self)
        self.settings_copy = settings_copy.SettingsCopy(self)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=int(self.options[CONF_UPDATE_INTERVAL])),
        )
        self.store = store
        self._lock = ClosingLock()
        self._cache: dict[str, Any] = {}
        self._cache_at: dict[str, float] = {}
        self._last_sample = 0.0
        self.packages = recorder_config.PackagesInfo(mode=None, directory=None, file=None)
        self.excluded_at_start: list[str] = []
        self.package_at_start: dict[str, Any] = {}
        self.package_expected: dict[str, Any] = {}
        # the package file as it is now
        self.package_found: dict[str, Any] = {}
        # the user's own line is gone, and the number is not in the package file yet
        self.days_to_write = False
        # when the repair last asked about it: it may still be open
        self._days_asked_at: float | None = None
        # whether Storage Manager wrote the number of days the recorder started with
        self.package_days_ours = True
        self.locked_settings: dict[str, Any] = {}
        self.core_entity_options = recorder_config.core_entity_options()
        self.yaml_filters: recorder_config.YamlFilters = {}
        # the recorder schema check (async_schema); None until it ran
        self.schema: database.Schema | None = None
        # The database is read only once Home Assistant has started and the
        # recorder is connected (async_start_database): at startup the
        # recorder can be busy for minutes (a migration, a slow or remote
        # database), and a setup that waits on it is cancelled by Home
        # Assistant's bootstrap after 300 seconds.
        self.database_ready = False
        # a failing background analysis is logged as a warning once
        self._analysis_warned = False
        self.analysis_running = False
        # the analysis runs as a task of its own; who asks meanwhile joins it
        self._analysis_task: asyncio.Task[Analysis] | None = None
        self._analysis_forced = False
        # no scheduled analysis before this time (after a stop or a failure)
        self._auto_analysis_after = 0.0
        # set by Stop alone: it holds for the measurement after a change too
        self._stopped_until = 0.0
        # when Home Assistant had started (0: before this instance; a reload)
        self._running_since: float | None = 0.0 if hass.state is CoreState.running else None
        self.busy: str | None = None
        self._analysis_control: database.AnalysisControl | None = None
        self._failing: set[str] = set()  # cached parts that could not be read last time
        self.analysis_progress: Progress | None = None
        self._progress_sent = 0.0

    # ------------------------------------------------------------------
    # setup
    # ------------------------------------------------------------------

    async def async_detect_packages(self) -> None:
        """(Re-)detect the packages directory."""
        self.packages = await self.hass.async_add_executor_job(
            recorder_config.detect_packages, self.hass.config.config_dir, self.packages
        )
        self.package_found = await self.hass.async_add_executor_job(
            recorder_config.read_package, self.packages
        )

    async def async_look_at_package(self) -> None:
        """The packages line and the file as they are now (a repair is open)."""
        await self.async_detect_packages()
        await self.async_refresh_locked(ask=True)
        await self.async_read_package()
        await self.recorder_settings.async_look_who_waits()

    async def async_read_package(self) -> None:
        """The file as it is now, not as the start found it (a write comes)."""
        self.package_found = await self.hass.async_add_executor_job(
            recorder_config.read_package, self.packages
        )
        await self._async_forget_missing_file()

    async def _async_forget_missing_file(self) -> None:
        # with a folder, but without the file (one that cannot be read stays as it is)
        gone = self.packages.available and not await self.hass.async_add_executor_job(
            recorder_config.package_exists, self.packages
        )
        if gone and self.store.data.package_written:
            # deleted, or not restored with a backup: what is stored as written is
            # not there, so the next write brings the file back
            _LOGGER.warning("The recorder package file is missing; it is written again")
            self.store.data.package_written = {}
            self.store.schedule_save()

    async def async_prepare(self) -> None:
        """One-time preparation before the first refresh."""
        await self.async_detect_packages()
        hass = self.hass
        current = self.package_found
        # what the recorder runs with: the file as it was when Home Assistant
        # started, not as a reload finds it (the restart is still due then)
        self.package_at_start = hass.data.setdefault(PACKAGE_AT_START, current)
        self.excluded_at_start = recorder_config.block_entities(self.package_at_start)
        self.locked_settings = await hass.async_add_executor_job(
            recorder_config.user_locked_settings, hass.config.config_dir
        )
        data = self.store.data
        if not data.package_written and data.excluded_written:
            # stored by 0.1.x: only entities were managed
            data.package_written = recorder_config.build_block(data.excluded_written, {}, {})
        adopted = not data.package_written and bool(current)
        if adopted:
            # package file exists but the store was lost: adopt the file
            data.excluded = recorder_config.block_entities(current)
            data.filters = recorder_config.block_filters(current)
            data.settings = recorder_config.block_settings(current)
            # statistics switched off (customize: state_class null) stay off
            data.stats_off = sorted(
                e for e in current.get(recorder_config.CUSTOMIZE_KEY) or [] if isinstance(e, str)
            )
            self.lean_templates.adopt(current)
            # templates of the user's own are not taken over: they stay in the file
            data.package_written = recorder_config.build_block(
                data.excluded,
                data.filters,
                data.settings,
                data.stats_off,
                self.recorder_settings.desired_block().get(recorder_config.TEMPLATE_KEY),
            )
        try:
            # types and ranges only: a setting locked in YAML since is no damage
            recorder_config.validate_settings(data.settings, set())
        except ValueError:
            # a value the recorder would refuse: it would not load at all
            if "settings" not in data.unreadable:
                data.unreadable.append("settings")
        written = current or data.package_written
        if data.unreadable and written:
            # a damaged store: the recorder keeps what the file says (above
            # all its retention) instead of losing it with the next write; the
            # file as found at the start, which also holds when the stored copy
            # of it is damaged too
            _LOGGER.warning(
                "Stored %s could not be read; taken from the recorder package file",
                ", ".join(data.unreadable),
            )
            if "excluded" in data.unreadable:
                rules = set(data.rule_excluded)
                data.excluded = [
                    e for e in recorder_config.block_entities(written) if e not in rules
                ]
            if "filters" in data.unreadable:
                data.filters = recorder_config.block_filters(written)
            if "settings" in data.unreadable:
                data.settings = recorder_config.block_settings(written)
            kept = recorder_config.block_settings(written).get("purge_keep_days")
            if "retention" in data.unreadable and kept:
                # who is kept longer is not known: the raised number stays for everyone
                data.settings["purge_keep_days"] = kept
            data.unreadable = []
            self.store.schedule_save()
        # a file taken over: only the number an entity kept longer needs is ours
        ours = self.rules.needed() if adopted else None
        self.package_days_ours = hass.data.setdefault(
            PACKAGE_DAYS_OURS,
            current.get("purge_keep_days") == (ours or data.package_written.get("purge_keep_days")),
        )
        self.recorder_settings.forget_sweeps()
        # what should have been in force since the start, also when the file is gone
        self.package_expected = hass.data.setdefault(
            PACKAGE_EXPECTED, current or dict(data.package_written)
        )
        await self._async_forget_missing_file()
        data.excluded_written = recorder_config.block_entities(data.package_written)
        self.yaml_filters = recorder_config.summarize_filters(
            await recorder_config.async_yaml_recorder_config(self.hass)
        )

    async def async_start_database(self) -> None:
        """The database parts, once the recorder is connected (after the start)."""
        if not await get_instance(self.hass).async_db_ready:
            # the recorder gave up connecting: every database read would fail
            _LOGGER.warning(
                "The recorder has no database connection; Storage Manager's "
                "database functions stay off until Home Assistant restarts"
            )
            # the parts outside the database (the file scan waited for the start)
            await self.async_refresh()
            return
        self.database_ready = True
        self.keep_longer.settle()
        try:
            await self.async_sync_package(automatic=True)  # the standard it took over
        except OSError:
            # a full disk: the panel shows the file as not written
            _LOGGER.warning("Writing the recorder package file failed", exc_info=True)
        await self.async_schema()
        # directly, not through the debouncer: in its cool-down the refresh
        # (and the analysis it starts) would come seconds later, unawaited
        await self.async_refresh()

    # ------------------------------------------------------------------
    # data collection
    # ------------------------------------------------------------------

    def _stale(self, key: str, max_age: float) -> bool:
        return time.time() - self._cache_at.get(key, 0) > max_age

    async def cached(self, key: str, max_age: float, factory: Callable[[], Awaitable[Any]]) -> Any:
        if key not in self._cache or self._stale(key, max_age):
            try:
                self._cache[key] = await factory()
            except Exception as err:  # noqa: BLE001 - keep other data flowing
                # tried again with later updates: said once, and when it works again
                level = logging.DEBUG if key in self._failing else logging.WARNING
                _LOGGER.log(level, "Collecting %s failed: %s", key, err)
                self._failing.add(key)
                self._cache.setdefault(key, None)
            else:
                if key in self._failing:
                    self._failing.discard(key)
                    _LOGGER.info("Collecting %s works again", key)
            self._cache_at[key] = time.time()
        return self._cache[key]

    def cached_value(self, key: str) -> Any:
        """The last value a cached collector returned, without running it."""
        return self._cache.get(key)

    def invalidate(self, *keys: str) -> None:
        """Force re-collection of cached parts on the next refresh."""
        for key in keys or tuple(self._cache_at):
            self._cache_at.pop(key, None)

    async def _async_update_data(self) -> Overview:
        hass = self.hass
        try:
            usage = await hass.async_add_executor_job(disk.local_disk_usage, hass.config.config_dir)
        except OSError as err:
            raise UpdateFailed(f"Cannot read disk usage: {err}") from err

        if self.database_ready and self.schema is not None and not self.schema["ok"]:
            # a failed check (the recorder starting, a database restarting)
            # is repeated with every update until it passes
            await self.async_schema()

        if self.days_to_write and (
            self._days_asked_at is None or time.monotonic() - self._days_asked_at > REPAIR_OPEN
        ):
            # the repair was closed without a yes, or the disk was full
            await self.async_refresh_locked()

        now = time.time()
        if now - self._last_sample >= SAMPLE_INTERVAL_MIN * 60 - 30:
            self.store.add_sample(usage["used"], usage["total"])
            self._last_sample = now

        breakdown: disk.Node | None = await self.cached(
            "breakdown",
            BREAKDOWN_MAX_AGE,
            lambda: disk.async_supervisor_breakdown(hass),
        )
        installed: list[addons.Installed] | None = await self.cached(
            "addons", ADDONS_MAX_AGE, lambda: addons.async_installed(hass)
        )
        if self._running_since is None and "files" not in self._cache:
            # the walk through the config folder waits until Home Assistant has
            # started: it does not slow the start (the panel says "not known yet")
            files_scan: files.Scan | None = None
        else:
            files_scan = await self.cached(
                "files",
                FILES_MAX_AGE,
                lambda: hass.async_add_executor_job(files.scan, hass.config.config_dir),
            )
        if files_scan is not None:
            files_scan = files.with_kept(files_scan, self.store.data.kept_files)
        backup_list: backup_mod.Listing | None = await self.cached(
            "backups", BACKUPS_MAX_AGE, lambda: backup_mod.async_list(hass)
        )

        analysis = self.store.data.analysis
        db_size = await database.async_database_size(hass, analysis)
        if not self.analysis_paused() and (
            analysis is None or now - float(analysis.get("generated_at", 0)) > ANALYSIS_MAX_AGE
        ):
            self.async_schedule_analysis()

        listed = backup_list["backups"] if backup_list else []
        plan = self.findings.backup_plan(backup_list)
        plan_deletable = sum(p["local_size"] for p in plan if p["action"] == "delete_local")
        backup_deletable = plan_deletable if self.options[CONF_BACKUP_ROTATION] else 0
        file_safe = files_scan["reclaimable_safe"] if files_scan is not None else 0
        orphans = self.findings.orphans()
        # attribute rows no state uses: nothing of Home Assistant removes them
        totals = (analysis or {}).get("totals") or {}
        unused_attributes = int(totals.get("loose_attribute_bytes") or 0)
        freelist = int((analysis or {}).get("freelist_bytes") or 0)
        repack_plan = await repack.async_plan(hass, database.sqlite_path(hass), usage["free"])
        if repack_plan is not None:
            freelist = repack_plan["free_pages_bytes"]
        # parts of the reclaimable space not known yet: they count as 0 in the
        # total, and the panel, the sensor and the repair issue say so
        unknown = [
            part
            for part, known in (
                ("backups", backup_list is not None),
                ("files", files_scan is not None),
                ("orphans", analysis is not None),
                ("unused_attributes", analysis is not None),
                ("repack", repack_plan is not None or analysis is not None),
            )
            if not known
        ]

        # read from the database: only after the start (see database_ready)
        potential = unused = dead = switched_off = None
        if self.database_ready:
            potential = await self.advice.async_retention_potential()
            unused = await self.unused.async_summary()
            dead = await self.dead.async_summary()
            switched_off = await self.switched_off.async_summary()
        self.keep_longer.check()
        # neighbours of entities disabled lately: did one fail since?
        self.watch.check(now)
        backup_info: health.BackupInfo | None = await self.cached(
            "backup_info", BACKUPS_MAX_AGE, lambda: health.async_backup_info(hass)
        )

        fc = disk.forecast(self.store.data.samples, now)
        percent_used = round(usage["used"] / usage["total"] * 100, 1) if usage["total"] else 0
        problems = self.problems(percent_used, usage["free"], backup_info)

        result: Overview = {
            "updated_at": dt_util.utcnow().isoformat(),
            "is_hassio": is_hassio(hass),
            "disk": {**usage, "percent_used": percent_used},
            "breakdown": breakdown,
            "addon_names": addons.names(installed),
            "addons": addons.sizes(breakdown, installed),
            "lean_templates": self.lean_templates.summary(),
            "forecast": fc,
            "database": {
                "size": db_size,
                "dialect": (analysis or {}).get("dialect"),
                "engine": database.engine(hass),
                "schema": self.schema,
                "keep_days": self.rules.standard(),
                "analysis_at": (analysis or {}).get("generated_at"),
                "analysis_running": self.analysis_running,
                "analysis_progress": self.analysis_progress,
                "freelist_bytes": freelist,
                "orphan_entities": len(orphans["entities"]) if analysis else None,
                "orphan_entity_bytes": orphans["entity_bytes"] if analysis else None,
                "orphan_statistics": len(orphans["statistics"]) if analysis else None,
                "orphan_statistic_bytes": orphans["statistic_bytes"] if analysis else None,
                "obsolete": (analysis or {}).get("obsolete"),
                "unused_attribute_rows": (
                    int(totals.get("loose_attribute_rows") or 0) if analysis else None
                ),
                "repack": repack_plan,
                "integrity": self.store.data.integrity,
            },
            "backups": {
                "available": backup_list is not None,
                "count": len(listed),
                "local_count": sum(1 for b in listed if b["local_agents"]),
                "local_total": backup_list["local_total"] if backup_list else 0,
                "small": backup_list["small"] if backup_list else {},
                "rotation_enabled": bool(self.options[CONF_BACKUP_ROTATION]),
                "thinning_paused": self.thinning.paused(),
                "deletable_bytes": plan_deletable,
                "deletable_count": sum(1 for p in plan if p["action"] == "delete_local"),
                "only_local_count": sum(1 for p in plan if not p.get("remote_agents")),
            },
            "files": files_scan,
            "reclaimable": {
                "backups": backup_deletable,
                "files": file_safe,
                "orphans": orphans["entity_bytes"],
                "unused_attributes": unused_attributes,
                "repack": freelist,
                "total": (
                    backup_deletable
                    + file_safe
                    + orphans["entity_bytes"]
                    + unused_attributes
                    + freelist
                ),
                "unknown": unknown,
            },
            "free_now": NOTHING_FREE,
            "recorder": self.recorder_settings.status(),
            "emergency": usage["free"] < safety.EMERGENCY_BELOW,
            "retention_potential": potential,
            "logging": {
                "debug": logs.debug_sources(hass),
                "log_bytes": await hass.async_add_executor_job(
                    logs.log_file_size, hass.config.config_dir
                ),
            },
            "heavy_writers": self.store.data.heavy_writers,
            "nightly_purge": self.purge_watch.status(),
            "unused_statistics": unused,
            "dead_entities": dead,
            "switched_off": switched_off,
            "post_disable": self.watch.summary(),
            "problems": problems,
            "problems_unknown": [] if backup_info is not None else ["backups"],
            "usage_unknown": self.usage.unknown(),
            "usage_unseen": self.usage.unseen(),
            "system_log": self.findings.system_log_events(),
            "freed_total": self.store.data.freed_total,
            "busy": self.busy,
            "open_recommendations": [],
        }
        recommended = self.advice.recommendations(result)
        result["open_recommendations"] = [r["id"] for r in recommended]
        result["free_now"] = free_now(
            result["reclaimable"], recommended, damaged=is_damaged(self.store.data.integrity)
        )
        fc["after"] = disk.after_cleanup(fc, usage["free"], result["free_now"]["total"])
        return result

    def problems(
        self, percent_used: float, free: int, backup_info: health.BackupInfo | None
    ) -> list[str]:
        """What needs a look now, for automations (the problem sensor).

        - low_space: free space below the warning threshold of the options
        - backups: the backup protection is red (no backup with the
          database, or the last one failed)
        - database_damaged: the last integrity check found damage
        - small_backups: the small backups failed several times in a row
        - influxdb: InfluxDB has not answered for an hour, or the copy of the
          long-term statistics has not worked for a day
        - influxdb_archive: archived history could not be confirmed there for
          a day, or a value goes before it is
        - influxdb_refused: InfluxDB does not take the values of an entity
        """
        found = []
        if 100 - percent_used < float(self.options[CONF_LOW_SPACE_PERCENT]):
            found.append("low_space")
        if backup_info is not None:
            checks = health.backup_checks(
                backup_info,
                disk_free=free,
                attestations=self.store.data.attestations,
                now=dt_util.utcnow(),
                external=self.external_backups(),
            )
            if health.summary(checks) == health.ERROR:
                found.append("backups")
        if is_damaged(self.store.data.integrity):
            found.append("database_damaged")
        if self.small_backups.failing:
            found.append("small_backups")
        return found + self.influx.problems()

    # ------------------------------------------------------------------
    # analysis
    # ------------------------------------------------------------------

    @callback
    def async_schedule_analysis(self) -> None:
        """Run the database analysis in the background (joins a running one)."""
        self.config_entry.async_create_background_task(
            self.hass, self._async_analysis_quietly(), f"{DOMAIN}_analysis"
        )

    async def _async_analysis_quietly(self) -> None:
        """Background analysis: a stop or a shutting-down recorder is not an error."""
        try:
            await self.async_run_analysis()
        except database.AnalysisCancelled:
            _LOGGER.debug("Background analysis stopped")
        except Exception as err:  # noqa: BLE001 - e.g. recorder shutting down
            if self.hass.is_stopping or not self.database_ready:
                _LOGGER.debug("Background analysis failed: %s", err)
            elif not self._analysis_warned:
                # a real fault (a query, not an away database) shows once in the log;
                # the analysis tries again every hour, the panel keeps the last sizes
                self._analysis_warned = True
                _LOGGER.warning("Background analysis failed: %s", err, exc_info=True)
            else:
                _LOGGER.debug("Background analysis failed again: %s", err)

    def stop_analysis(self) -> bool:
        """Ask a running analysis to stop after the current chunk."""
        if self._analysis_control is None:
            return False
        self._analysis_control.stop.set()
        return True

    async def async_finish_changes(self) -> None:
        """Let a running change of the database finish and start no new one.

        Unloading (a reload after the options were saved) waits here: the next
        instance has a lock of its own and would start a second change beside
        this one, and this one would write its history over the next one's.
        Then the lock is closed: a change still waiting for it stops (see
        ClosingLock); this instance changes nothing any more.
        """
        self.stop_analysis()
        self.rescue.stop()
        await self.folders.async_close()
        if self._lock.closed:
            return  # closed already (an unload tried before)
        if self._lock.locked():
            _LOGGER.info("Waiting for the running change to finish before unloading")
        await self._lock.async_close()
        await self.rescue.async_close()

    def reopen_changes(self) -> None:
        """The unload failed: this instance stays and may change the database again."""
        self._lock.reopen()
        # the store is closed only after the platforms unloaded, so a failed
        # unload never closed it: nothing to reopen there
        self.folders.reopen()

    async def async_shutdown(self) -> None:
        """Stop a running analysis when the entry unloads."""
        self.stop_analysis()
        self.grafana.stop()
        await super().async_shutdown()

    def _on_progress(self, phase: str, share: float) -> None:
        """Progress from the executor thread."""
        self.hass.loop.call_soon_threadsafe(self._set_progress, phase, share)

    @callback
    def _set_progress(self, phase: str, share: float) -> None:
        if not self.analysis_running:
            return
        self.analysis_progress = {"phase": phase, "share": share}
        now = time.monotonic()
        if now - self._progress_sent >= 1 or share >= 1:
            self._progress_sent = now
            self.notify()

    async def async_schema(self, *, force: bool = False) -> database.Schema:
        """Whether the recorder schema has what Storage Manager's SQL needs.

        A recorder update can rename or drop a column. Then the functions with
        their own SQL (analysis, cleanups in the database, statistics by age,
        undo) are switched off with a repair issue instead of failing halfway.
        """
        cached = self.schema
        if (
            force
            or cached is None
            or not cached["ok"]
            or time.time() - float(cached.get("checked_at", 0)) > SCHEMA_MAX_AGE
        ):
            previous = self.schema
            try:
                cached = await database.async_check_schema(self.hass)
            except Exception as err:  # noqa: BLE001 - a check that fails must not break setup
                _LOGGER.debug("Could not read the recorder schema", exc_info=True)
                cached = {"ok": False, "missing": [], "error": str(err), "version": None}
            # a failed check is repeated with every update: said once, not each time
            same = previous is not None and all(
                previous.get(key) == cached.get(key) for key in ("ok", "missing", "error")
            )
            if not cached["ok"] and not same:
                _LOGGER.warning(
                    "The recorder schema lacks what Storage Manager needs (%s); "
                    "its database functions are off until an update",
                    ", ".join(cached["missing"]) or cached.get("error"),
                )
            self.schema = cached
        return cached

    async def async_require_schema(self) -> None:
        """Raise when the schema check failed (for actions started by a person)."""
        schema = await self.async_schema()
        if not schema["ok"]:
            raise HomeAssistantError("schema_unknown")

    async def async_run_analysis(self, *, force_sizes: bool = False) -> Analysis:
        """Analyze the recorder database now (stoppable, in chunks).

        Asked while an analysis runs, it waits for that one and returns its
        result: the analysis after a cleanup, the first after the start or
        the scheduled one often runs just when a person or an automation asks
        for one, which used to be refused as "already running". Asked to
        measure the table sizes again while a run without that is on, it
        waits for that run and then starts its own. The analysis is a task of
        its own: a caller that goes away (a closed panel) does not stop it;
        Stop does, for everyone waiting.
        """
        # a finished task is not running (the last one stays referenced)
        while (running := self._analysis_task) is not None and not running.done():
            if self._analysis_forced or not force_sizes:
                return await asyncio.shield(running)
            await asyncio.wait({running})
        task = self.config_entry.async_create_background_task(
            self.hass, self._async_analyze(force_sizes), f"{DOMAIN}_analysis_run"
        )
        self._analysis_task = task
        self._analysis_forced = force_sizes
        return await asyncio.shield(task)

    async def _async_analyze(self, force_sizes: bool) -> Analysis:
        """One analysis run (async_run_analysis starts it and lets others join)."""
        if self.hass.is_stopping:
            raise database.AnalysisCancelled("Analysis stopped")
        await self.async_require_schema()
        self.analysis_running = True
        self.analysis_progress = {"phase": "states", "share": 0.0}
        control = database.AnalysisControl(progress=self._on_progress)
        self._analysis_control = control
        self.notify()
        try:
            result = await database.async_analyze(
                self.hass, control, self.store.data.analysis, force_sizes=force_sizes
            )
            # bytes as Home Assistant measures them itself, where it offers its report
            self._set_progress("recorder", 0.0)
            try:
                if not control.stop.is_set():
                    await recorder_usage.async_adopt(self.hass, result)
            except Exception:  # noqa: BLE001 - an internal report: the own figures stay
                _LOGGER.debug("Recorder's usage report not taken over", exc_info=True)
            self.store.data.analysis = result
            self.store.analysis_changed()
            self.statistics_age.forget_gone()
            file_bytes = await database.async_database_size(self.hass, result)
            table_sizes = result.get("table_sizes") or {}
            freelist = result.get("freelist_bytes")
            if file_bytes and freelist is not None:
                # bytes in use: fresh from the page counts, unlike the cached
                # table sizes, and without the free pages a purge leaves behind
                self.store.add_db_sample(file_bytes, max(file_bytes - freelist, 0), live=True)
            else:
                self.store.add_db_sample(
                    file_bytes, int(sum(table_sizes.values())) if table_sizes else file_bytes
                )
            self.usage.invalidate()
            await self.purge_watch.async_update(result)
            self.advice.update_writers(result)  # also asks for new health checks
            self.store.schedule_save()
            # it ran through: a Stop or failure before is over
            self._auto_analysis_after = self._stopped_until = 0.0
        except database.AnalysisCancelled:
            # stopped (too heavy now?): the scheduled start waits a day instead
            # of running again with the next update
            self._auto_analysis_after = time.time() + ANALYSIS_PAUSE_AFTER_STOP
            self._stopped_until = self._auto_analysis_after
            raise
        except Exception:
            # failing again with every update would read the database each time
            self._auto_analysis_after = time.time() + ANALYSIS_PAUSE_AFTER_FAILURE
            raise
        finally:
            self.analysis_running = False
            self.analysis_progress = None
            self._analysis_control = None
            await self.async_refresh()
        try:
            await self.advice.async_apply_kind_auto()
        except Exception:  # noqa: BLE001 - the analysis itself succeeded
            _LOGGER.warning("Could not apply the rules to new sensors", exc_info=True)
        return result

    # ------------------------------------------------------------------
    # recorder: retention tiers and exclusions
    # ------------------------------------------------------------------

    def schedule_reanalysis(self) -> None:
        """Measure the effect once the queued purges are done.

        With fresh table sizes: the ones kept for a day still hold what was
        deleted, and would be spread over the entities that are left.
        """
        self._forget_table_sizes()

        async def _run() -> None:
            await database.async_wait_idle(self.hass)
            # a run that started before the change measures the old sizes:
            # wait for it, then measure again (two changes share that run)
            if (running := self._analysis_task) is not None and not running.done():
                await asyncio.wait({running})
                self._forget_table_sizes()
            if self.analysis_paused(after_change=True):
                # stopped (or Home Assistant stopping): a Stop holds for this too
                return
            await self._async_analysis_quietly()

        self.config_entry.async_create_background_task(self.hass, _run(), f"{DOMAIN}_reanalysis")

    def _forget_table_sizes(self) -> None:
        """The next analysis measures the table sizes again, also after a restart."""
        analysis = self.store.data.analysis
        if analysis is not None and analysis.get("table_sizes_at"):
            analysis["table_sizes_at"] = 0
            self.store.analysis_changed()

    def analysis_paused(self, *, after_change: bool = False) -> bool:
        """No analysis on its own now: stopped or failed lately, the database
        not ready, or Home Assistant stopping. A person can start one any time.

        After a change only a Stop holds, not a failure: the sizes shown
        must follow what was deleted.
        """
        until = self._stopped_until if after_change else self._auto_analysis_after
        return time.time() < until or not self.database_ready or self.hass.is_stopping

    def options_in_place(self, new: Mapping[str, Any]) -> bool:
        """Take changed options without a reload when that is enough.

        False when the hour of the analysis changed: its timer is set at setup.
        """
        merged = {**DEFAULT_OPTIONS, **new}
        if merged.get(CONF_ANALYSIS_HOUR) != self.options.get(CONF_ANALYSIS_HOUR):
            return False
        self.options = merged
        self.update_interval = timedelta(minutes=int(merged[CONF_UPDATE_INTERVAL]))
        # every cached part may depend on an option (thresholds, rotation)
        self.invalidate()
        return True

    def mark_started(self) -> None:
        """Home Assistant has started (called once by setup)."""
        if self._running_since is None:
            self._running_since = time.time()

    def rules_ready(self) -> bool:
        """Whether rules per device and integration may cut history now.

        Not while Home Assistant starts, and not in the minutes after: YAML
        helpers that read history (statistics, history_stats, filter) may
        not be set up yet, and an entity they read would look unused.
        """
        return (
            self.hass.state is CoreState.running
            and self._running_since is not None
            and time.time() - self._running_since >= RULES_START_GRACE
        )

    def schedule_daily_analysis(self) -> None:
        """The analysis at the chosen hour, unless paused."""
        if not self.analysis_paused():
            self.async_schedule_analysis()

    async def async_nightly(self, trigger: str) -> NightlyRun:
        """Retention tiers, statistics limits and backup thinning, then the event for own automations."""
        started = time.time()
        errors: list[str] = []
        # a step stopped by a reload (not one that ran while the unload waited)
        cut_short = False
        entities = statistics_rows = 0
        # one failing step must not stop the other or the event
        try:
            entities = await self.retention.async_run_retention(
                include_drop=False, include_daily=True
            )
        except Exception as err:  # noqa: BLE001 - reported in the event and the log
            if not stopped_by_unload(err):  # a reload stopped it: no failure
                _LOGGER.warning("Nightly retention run failed: %s", err)
                errors.append(f"retention: {err}")
            else:
                cut_short = True
        archived = 0
        try:
            archived = await self.influx.archive.async_run()
        except Exception as err:  # noqa: BLE001 - reported in the event and the log
            if not stopped_by_unload(err):  # a reload stopped it: no failure
                _LOGGER.warning("Nightly archive run failed: %s", err)
                errors.append(f"archive: {err}")
            else:
                cut_short = True
        try:
            statistics_rows = await self.statistics_age.async_run()
        except Exception as err:  # noqa: BLE001 - reported in the event and the log
            if not stopped_by_unload(err):  # a reload stopped it: no failure
                _LOGGER.warning("Nightly statistics run failed: %s", err)
                errors.append(f"statistics: {err}")
            else:
                cut_short = True
        event_rows = 0
        try:
            event_rows = await self.event_retention.async_run()
        except Exception as err:  # noqa: BLE001 - reported in the event and the log
            if not stopped_by_unload(err):  # a reload stopped it: no failure
                _LOGGER.warning("Nightly event retention failed: %s", err)
                errors.append(f"events: {err}")
            else:
                cut_short = True
        backups = 0
        try:
            backups = await self.thinning.async_run(errors)
        except Exception as err:  # noqa: BLE001 - reported in the event and the log
            if not stopped_by_unload(err):  # a reload stopped it: no failure
                _LOGGER.warning("Nightly backup thinning failed: %s", err)
                errors.append(f"backups: {err}")
            else:
                cut_short = True
        summary: NightlyRun = {
            "trigger": trigger,
            "entities": entities,
            "archived": archived,
            "statistics_rows": statistics_rows,
            "event_rows": event_rows,
            "backups_bytes": backups,
            "seconds": round(time.time() - started, 1),
            "errors": errors,
        }
        if cut_short:
            # cut short by a reload: the next instance runs tomorrow
            summary["interrupted"] = True
        self.hass.bus.async_fire(EVENT_NIGHTLY_RUN, summary)
        return summary

    # ------------------------------------------------------------------
    # statistics nobody needs
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # inspector and time window
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # folder explorer
    # ------------------------------------------------------------------

    async def async_refresh_locked(self, *, ask: bool = False) -> None:
        """Read again which recorder settings the user's own YAML sets.

        A line removed there frees the setting before the restart: entities kept
        longer then need the number in the package file, or the recorder would
        come back with its default. ``ask``: a repair is open and asks before it
        writes over an edited file; closed without a yes, the next call writes
        (the entities page, or an update once the repair had its time).
        """
        before, standard = "purge_keep_days" in self.locked_settings, self.rules.standard()
        try:
            self.locked_settings = await self.hass.async_add_executor_job(
                partial(
                    recorder_config.user_locked_settings, self.hass.config.config_dir, strict=True
                )
            )
        except Exception:  # noqa: BLE001 - being edited: what was read before holds
            _LOGGER.debug("configuration.yaml not readable now", exc_info=True)
            return
        if "purge_keep_days" in self.locked_settings:
            self.days_to_write = False
            return
        if before:
            self.keep_longer.take_over(standard)
            self.days_to_write = True
        if not self.days_to_write:
            return
        if ask:
            self._days_asked_at = time.monotonic()
        # a number of the user's own in the file, or a purge switched off, waits for
        # the repair; without them the recorder would come back with its default.
        # A number that is no higher protects nothing, so it waits too
        needed = int(self.recorder_settings.desired_block().get("purge_keep_days") or 0)
        waits = (
            ask
            or needed <= HA_DEFAULT_KEEP_DAYS
            or self.locked_settings.get("auto_purge", True) is False
            or await self.hass.async_add_executor_job(recorder_config.settles_days, self.packages)
        )
        try:
            if waits:
                written = await self.async_sync_package(automatic=True)
            else:
                written = await self.recorder_settings.async_add_days(needed)
        except OSError:
            # a full disk: tried again with the next update or opening of the page
            _LOGGER.warning("Writing the recorder package file failed", exc_info=True)
            return
        # without the packages line nothing was written: it stays due
        self.days_to_write = not written or (ask and self.recorder_settings.file_edited())

    def known_entities(self) -> set[str]:
        known = set(self.hass.states.async_entity_ids())
        known.update(er.async_get(self.hass).entities)
        return known

    # ------------------------------------------------------------------
    # backups
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # entity table for the panel
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # recommendations
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # cleanup
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # health
    # ------------------------------------------------------------------

    def adjust_analysis(self, by_tier: dict[int, list[str]]) -> None:
        """Update cached sizes after a purge so the UI reflects it at once."""
        analysis = self.store.data.analysis
        if not analysis:
            return
        entities = analysis.get("entities") or {}
        for keep_days, entity_ids in by_tier.items():
            for entity_id in entity_ids:
                info = entities.get(entity_id)
                if not info or not info.get("rows"):
                    continue
                share = estimate.kept_share(info, keep_days)
                kept = info["rows"] * share
                state_bytes = estimate.state_bytes(info)
                stat_bytes = info.get("est_bytes", 0) - state_bytes
                info["rows"] = int(kept)
                info["rows_24h"] = min(info["rows_24h"], int(kept))
                info["est_state_bytes"] = int(state_bytes * share)
                info["est_bytes"] = info["est_state_bytes"] + stat_bytes
                # the next estimate counts from here; "oldest" stays as it was read:
                # after an Undo the older rows are back, and a rule must see them
                info["cut_from"] = max(info.get("cut_from", 0), time.time() - keep_days * 86400)
        self.store.analysis_changed()
        self.store.schedule_save()

    def drop_from_analysis(self, entity_ids: list[str]) -> None:
        analysis = self.store.data.analysis
        if not analysis:
            return
        for entity_id in entity_ids:
            analysis.get("entities", {}).pop(entity_id, None)
        self.store.analysis_changed()
        self.store.schedule_save()

    # ------------------------------------------------------------------
    # cleanup and undo: the services do the work, the API stays here
    # ------------------------------------------------------------------

    def cleanup_running(self) -> cleanup.Shown | None:
        """The cleanup that runs now: its targets and since when."""
        return self.cleanup.running

    # ---- dead entities (dead.py) -----------------------------------------

    # ---- after disabling: the neighbours (watch.py) -----------------------

    async def async_watch_dismiss(self, watch_id: str) -> bool:
        """The user says it is fine: end the watch."""
        done = self.watch.dismiss(watch_id)
        if done:
            await self.async_refresh()
        return done

    # ---- switched-off left-overs (switched_off.py) ------------------------

    # ---- long-term statistics by age (statistics_age.py) ------------------

    # ---- recorder settings and exclusions (recorder_settings.py) ----------

    async def async_sync_package(self, *, automatic: bool = False) -> bool:
        """Write the package file if it differs. False when packages are missing.

        The exclusions of "don't record" rules are brought up to date first.
        ``automatic``: nobody changed anything in the panel (a start, a rename,
        the nightly run); a file edited by hand then waits for its repair.
        """
        await self.group_rules.async_refresh_excluded()
        return await self.recorder_settings.async_sync_package(automatic=automatic)

    async def async_rewrite_package(self) -> bool:
        """Write the package file again although it was edited by hand (the repair asks first)."""
        await self.group_rules.async_refresh_excluded()
        written = await self.recorder_settings.async_sync_package(force=True)
        await self.async_refresh()
        return written

    # ---- states of the settings (settings_copy.py) ---------------------------

    # ---- what CleanupService and UndoService use ---------------------------

    @property
    def lock(self) -> ClosingLock:
        """The one lock every change of the database runs under."""
        return self._lock

    def set_busy(self, value: str | None) -> None:
        """Name what runs now (panel banner), or None when it is done."""
        self.busy = value
        self.notify()

    def notify(self) -> None:
        """Tell the panel to reload."""
        async_dispatcher_send(self.hass, SIGNAL_UPDATED)

    # ---- retention per event type (event_retention.py) ------------------

    async def async_write_heatmap(self) -> write_heatmap.Heatmap:
        """New states per local hour over the last seven days (write_heatmap.py)."""
        return await write_heatmap.async_heatmap(self.hass)

    # ---- statistic to a successor (statistic_move.py) ------------------

    # ---- meters that jumped (meter_jumps.py) -----------------------------

    # ---- statistics out of another database (rescue.py) ----------------

    async def async_rescue_sources(self, *, backups: bool = False) -> rescue_sources.Sources:
        """The files statistics can come back from, and the backups."""
        return await self.rescue.async_sources(backups=backups)

    async def async_rescue_stop(self) -> rescue.Waiting:
        """End a reading the person no longer wants."""
        return await self.rescue.async_stop_reading()

    def rescue_status(self) -> rescue.Waiting:
        """Which file is being read or was read."""
        return self.rescue.status()

    async def async_rescue_preview(self, name: str, key: str | None = None) -> rescue.Preview:
        """Read a source and say what it would bring back."""
        return await self.rescue.async_preview(name, key)

    async def async_rescue(self, scan_id: str) -> rescue.Brought:
        """Bring back the hours a preview showed."""
        return await self.rescue.async_bring(scan_id)

    # ---- InfluxDB (influx.py) ------------------------------------------

    async def async_network_search(self, what: str) -> network_search.Search:
        """Look for InfluxDB or Grafana in the network around Home Assistant."""
        return await (self.grafana if what == "grafana" else self.influx).async_search()

    async def async_influx_refused(
        self, attribute: str | None = None, *, out: bool = True
    ) -> influx_types.Status:
        """Look for refused values, or leave an attribute out that causes them."""
        if attribute is None:
            return await self.influx.async_look_refused()
        return await self.influx.async_ignore(attribute, out=out)

    async def async_influx_archive_shorten(
        self, days: int, *, dry_run: bool, expect: dict[str, int]
    ) -> influx_archive.Preview | influx_archive.Status:
        """Keep fewer days of the archived entities in Home Assistant."""
        archive = self.influx.archive
        if dry_run:
            return await archive.async_preview(days)
        return await archive.async_shorten(days, expect)

    # ---- Grafana (grafana.py) ------------------------------------------

    # ---- rules per device and integration (group_rules.py) -------------

    async def async_group_rule(
        self,
        key: str,
        tier: str | None,
        *,
        dry_run: bool = False,
        expect: list[str] | None = None,
    ) -> group_rules.RulePreview:
        """Preview or set the retention rule of a device or an integration.

        ``expect``: the entities the preview showed as deleted now; no other
        entity's history goes right away (a later one: the nightly run).
        """
        if dry_run:
            return await self.group_rules.async_preview(key, tier)
        return await self.group_rules.async_set(key, tier, expect=expect)

    # ---- Advice (advice.py)

    # ---- UnusedStatistics (unused_statistics.py)

    # ---- EntityList (entity_list.py)

    # ---- Safety (safety_service.py)

    def external_backups(self) -> list[external_backups.Tool]:
        """Tools that make backups past Home Assistant's schedule, newest first."""
        tools, changed = external_backups.current(self.hass, self.store.data)
        if changed:
            self.store.schedule_save()
        return tools

    # ---- Retention (retention.py)

    # ---- Emergency (emergency.py)
