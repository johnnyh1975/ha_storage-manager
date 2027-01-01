"""Storage Manager: understand and reclaim Home Assistant disk space."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import translation
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.typing import ConfigType

from . import (
    folder_explorer,
    influx_filter,
    listeners,
    panel,
    recorder_config,
    repairs,
    rescue,
    services,
    settings_copy,
    timed_runs,
    websocket_api,
)
from .const import (
    CONF_BACKUP_ROTATION,
    CONF_NIGHTLY_THINNING,
    DOMAIN,
)
from .coordinator import StorageCoordinator
from .influx_client import INFLUX_DOMAIN
from .store import ManagerStore
from .undo_service import REVERTS_KEY as UNDO_REVERTS

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type StorageConfigEntry = ConfigEntry[StorageCoordinator]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up actions and the websocket API once."""
    services.async_setup_services(hass)
    websocket_api.async_setup(hass)
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: StorageConfigEntry) -> bool:
    """From 1.x: a rotation that ran only in a cleanup does not start deleting every night.

    1.x thinned out local backups only when a cleanup ran. 2.0 also does it
    every night; with the rotation already on, that waits until the person
    agrees in the repair issue (or switches the rotation off and on again).
    """
    if entry.version == 1 and entry.minor_version < 2:
        options = dict(entry.options)
        if options.get(CONF_BACKUP_ROTATION):
            options[CONF_NIGHTLY_THINNING] = False
        hass.config_entries.async_update_entry(entry, options=options, minor_version=2)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: StorageConfigEntry) -> bool:
    """Set up Storage Manager from a config entry."""
    store = ManagerStore(hass)
    await store.async_load()
    try:
        return await _async_setup_entry(hass, entry, store)
    except BaseException:
        # no unload follows a failed setup: a pending write of this store
        # would land over what the next attempt saves
        try:
            await store.async_close()
        except Exception:  # noqa: BLE001 - logged; the setup's own error is raised
            _LOGGER.warning("Saving Storage Manager's data failed", exc_info=True)
        raise


async def _async_after_cut(coordinator: StorageCoordinator, store: ManagerStore) -> None:
    """Finish what a stop cut short, before any run starts, and note it."""
    # the note of a change a stop cut short stays until its settings are back:
    # a setup that fails before keeps it for the next start
    running = store.data.running if isinstance(store.data.running, dict) else None
    details: Any = running.get("details") if running else None
    reverts: Any = details.get(UNDO_REVERTS) if isinstance(details, dict) else None
    settings_back = 0
    undoing = running is not None and running.get("action") == "undo" and isinstance(reverts, dict)
    if undoing:
        # before any sweep or purge runs: they would delete the rows put back
        settings_back = await coordinator.undo.async_settings_after_cut(reverts)
    else:
        # a change outside the lock that ended after the last instance closed
        # wrote its settings but not the file
        try:
            await coordinator.async_sync_package(automatic=True)
        except OSError:
            # a full disk must not keep the panel away; it shows the file as
            # not written, and the next change writes it again
            _LOGGER.warning("Writing the recorder package file failed", exc_info=True)
    # the activity says how many settings the start put back
    extra = {"settings_back": settings_back} if settings_back else None
    if (running := store.log_interrupted(extra)) is not None:
        _LOGGER.warning(
            "Storage Manager was interrupted during %s (started %s)",
            running.get("action"),
            running.get("started"),
        )


async def _async_setup_entry(
    hass: HomeAssistant, entry: StorageConfigEntry, store: ManagerStore
) -> bool:
    coordinator = StorageCoordinator(hass, entry, store)
    await coordinator.async_prepare()
    # what a restart left behind while a damaged copy was read
    await hass.async_add_executor_job(rescue.clear_work, hass.config.config_dir)
    await _async_after_cut(coordinator, store)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    # before any run: what was renamed while this was not loaded keeps its rules
    try:
        await coordinator.renames.async_catch_up()
    except Exception:  # noqa: BLE001 - logged; the next start tries again
        _LOGGER.warning("Renames made meanwhile were not followed", exc_info=True)

    # the last states of the settings, noted with every update from here on
    await coordinator.settings_copy.async_start()
    entry.async_on_unload(coordinator.async_add_listener(coordinator.settings_copy.note))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await panel.async_register(hass)

    listeners.async_listen(hass, entry, coordinator)
    runs = timed_runs.TimedRuns(coordinator)

    async def _started(_hass: HomeAssistant) -> None:
        coordinator.mark_started()
        # not during setup: Home Assistant cancels a setup that waits on a
        # busy recorder; in the background it does not hold up the start
        entry.async_create_background_task(
            hass, runs.async_database_start(), f"{DOMAIN}_database_start"
        )

    entry.async_on_unload(async_at_started(hass, _started))
    for action, when in runs.schedule():
        entry.async_on_unload(async_track_time_change(hass, action, **when))
    listeners.async_listen_stop(hass, entry, coordinator)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: StorageConfigEntry) -> None:
    coordinator = entry.runtime_data
    if coordinator.options_in_place(entry.options):
        # thresholds, keep counts, switches: read where they are used, so no
        # reload (which would wait for a running change and say "not loaded"
        # meanwhile); only the hour of the analysis needs its timer anew
        await coordinator.async_refresh()
        return
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: StorageConfigEntry) -> bool:
    """Unload a config entry."""
    await entry.runtime_data.async_finish_changes()
    try:
        unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    except BaseException:
        # this instance stays: it may change the database again
        entry.runtime_data.reopen_changes()
        raise
    if unloaded:
        # written now, and no later write of this instance overwrites what
        # the instance after a reload saves
        await entry.runtime_data.settings_copy.async_close()
        await entry.runtime_data.store.async_close()
        panel.async_unregister(hass)
    else:
        entry.runtime_data.reopen_changes()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: StorageConfigEntry) -> None:
    """Remove the managed package file, stored data and repairs."""
    repairs.async_clear_issues(hass)
    info = await hass.async_add_executor_job(
        recorder_config.detect_packages, hass.config.config_dir
    )
    if info.file is not None and not await hass.async_add_executor_job(
        recorder_config.package_readable, info
    ):
        # edited by hand and not readable: what it keeps is unknown, so it stays
        _LOGGER.warning("%s is not valid YAML and was left as it is", info.file)
        await _async_tell_settings_kept(hass, info, None)
    elif info.file is not None:
        block = await hass.async_add_executor_job(recorder_config.read_package, info)
        # how long history is kept stays: without it the recorder falls back to
        # its default, and the next nightly purge deletes what was meant to stay
        kept = {k: block[k] for k in recorder_config.SETTING_KEYS if k in block}
        # something of the user's own in it stays beside it
        written: dict[str, Any] = {}
        try:
            written = (await ManagerStore(hass).async_load()).package_written
        except Exception:  # noqa: BLE001 - not readable: a copy too many does no harm
            _LOGGER.warning("The stored settings could not be read", exc_info=True)
        await hass.async_add_executor_job(recorder_config.keep_edited, info, written)
        await hass.async_add_executor_job(recorder_config.write_package, info, kept)
        if kept:
            await _async_tell_settings_kept(hass, info, kept)
    if await hass.async_add_executor_job(influx_filter.write, info, None) is not None:
        for influx in hass.config_entries.async_loaded_entries(INFLUX_DOMAIN):
            hass.config_entries.async_schedule_reload(influx.entry_id)
    # all files: the settings and history, the analysis, and the earlier states
    await ManagerStore(hass).async_remove()
    await settings_copy.async_remove_store(hass)
    await folder_explorer.async_remove_store(hass)


async def _async_tell_settings_kept(
    hass: HomeAssistant, info: recorder_config.PackagesInfo, kept: dict[str, Any] | None
) -> None:
    """A notification: the package file with the recorder settings stays.

    ``kept`` None: the file could not be read and stays whole.
    """
    texts = await translation.async_get_translations(
        hass, hass.config.language, "exceptions", {DOMAIN}
    )
    key = "removed_package_unreadable" if kept is None else "removed_settings_kept"
    message = texts.get(f"component.{DOMAIN}.exceptions.{key}.message") or (
        "Storage Manager was removed. Its recorder settings ({settings}) stay in {file}."
    )
    kept = kept or {}
    try:
        where = str(Path(str(info.file)).relative_to(hass.config.config_dir))
    except ValueError:
        where = str(info.file)
    settings = ", ".join(f"{k}: {v}" for k, v in kept.items())
    persistent_notification.async_create(
        hass,
        message.format(settings=settings, file=where),
        title="Storage Manager",
        notification_id=f"{DOMAIN}_removed",
    )
