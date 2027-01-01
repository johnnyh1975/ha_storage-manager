"""What Storage Manager listens to while it is loaded.

Every listener ends with the entry. What starts by the clock is in timed_runs.py.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
)
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, EVENT_STATE_CHANGED
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from . import backups as backup_mod
from . import repairs
from .const import DOMAIN
from .coordinator import StorageCoordinator
from .influx_client import INFLUX_DOMAIN

_LOGGER = logging.getLogger(__name__)


@callback
def async_listen(
    hass: HomeAssistant, entry: ConfigEntry[StorageCoordinator], coordinator: StorageCoordinator
) -> None:
    """Listen to our own updates and to the changes around us."""
    _listen_updates(hass, entry, coordinator)
    _listen_backups(hass, entry, coordinator)
    _listen_renames(hass, entry, coordinator)
    _listen_devices(hass, entry, coordinator)
    _listen_influx(hass, entry, coordinator)


@callback
def _listen_updates(
    hass: HomeAssistant, entry: ConfigEntry[StorageCoordinator], coordinator: StorageCoordinator
) -> None:
    """After every update: repair issues, notifications, and the open panels."""

    @callback
    def _update_issues() -> None:
        repairs.async_update_issues(hass, coordinator)

    _update_issues()
    entry.async_on_unload(coordinator.async_add_listener(_update_issues))

    async def _notify_problems() -> None:
        try:
            await coordinator.notifier.async_check()
        except Exception:  # noqa: BLE001 - a notification never stops the integration
            _LOGGER.warning("Notifications could not be sent", exc_info=True)

    @callback
    def _schedule_notify() -> None:
        entry.async_create_background_task(hass, _notify_problems(), f"{DOMAIN}_notify_problems")

    _schedule_notify()
    entry.async_on_unload(coordinator.async_add_listener(_schedule_notify))
    # every update reaches the panels that subscribed (websocket_api._subscribe)
    entry.async_on_unload(coordinator.async_add_listener(coordinator.notify))


@callback
def _listen_backups(
    hass: HomeAssistant, entry: ConfigEntry[StorageCoordinator], coordinator: StorageCoordinator
) -> None:
    """A backup that starts, ends or fails is read at once."""

    @callback
    def _is_backup(event_data: EventStateChangedData) -> bool:
        found = er.async_get(hass).async_get(event_data["entity_id"])
        return found is not None and found.platform == "backup"

    last_step: list[tuple[Any, ...]] = []

    @callback
    def _backup_changed(event: Any) -> None:
        # a backup started, finished or failed: the backup list, its checks
        # and the problem sensor are read again instead of waiting for the cache.
        # The manager also reports the progress of an upload about once a
        # second: only a new step counts, not the same step again.
        if not isinstance(event, Event):
            step = tuple(
                str(getattr(event, name, "")) for name in ("manager_state", "stage", "state")
            )
            step = (type(event).__name__, *step)
            if last_step and last_step[0] == step:
                return
            last_step[:] = [step]
        coordinator.invalidate("backups", "backup_info", "health")
        entry.async_create_background_task(
            hass, coordinator.async_request_refresh(), "storage_manager_backup_changed"
        )

    # the backup manager's own events, and its entities as a fallback (the
    # manager may load after Storage Manager)
    manager = backup_mod.backup_manager(hass)
    if manager is not None and hasattr(manager, "async_subscribe_events"):
        entry.async_on_unload(manager.async_subscribe_events(_backup_changed))
    entry.async_on_unload(
        hass.bus.async_listen(EVENT_STATE_CHANGED, _backup_changed, event_filter=_is_backup)
    )


@callback
def _listen_renames(
    hass: HomeAssistant, entry: ConfigEntry[StorageCoordinator], coordinator: StorageCoordinator
) -> None:
    """Rules follow an entity that is renamed (renames.py)."""

    @callback
    def _is_rename(event_data: er.EventEntityRegistryUpdatedData) -> bool:
        return event_data["action"] == "update" and "old_entity_id" in event_data

    async def _renamed(event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        data = event.data
        if data["action"] == "update" and "old_entity_id" in data:
            await coordinator.renames.async_follow(data["old_entity_id"], data["entity_id"])

    entry.async_on_unload(
        hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, _renamed, event_filter=_is_rename)
    )


@callback
def _listen_devices(
    hass: HomeAssistant, entry: ConfigEntry[StorageCoordinator], coordinator: StorageCoordinator
) -> None:
    """The rule of a removed device goes with it."""

    @callback
    def _is_device_removal(event_data: dr.EventDeviceRegistryUpdatedData) -> bool:
        return event_data["action"] == "remove"

    async def _sync_after_device() -> None:
        try:
            await coordinator.async_sync_package(automatic=True)
        except Exception:  # noqa: BLE001 - the next start or nightly run writes it
            _LOGGER.warning("Package file not rewritten after a device was removed", exc_info=True)

    @callback
    def _device_removed(event: Event[dr.EventDeviceRegistryUpdatedData]) -> None:
        # a removed device takes its rule along; a re-paired one is a new device
        if coordinator.group_rules.forget_device(event.data["device_id"]):
            coordinator.async_update_listeners()
            if coordinator.store.data.rule_excluded:
                # a "don't record" rule went with it: its entities are recorded again
                hass.async_create_task(_sync_after_device(), "storage_manager_package_after_device")

    entry.async_on_unload(
        hass.bus.async_listen(
            dr.EVENT_DEVICE_REGISTRY_UPDATED, _device_removed, event_filter=_is_device_removal
        )
    )


@callback
def _listen_influx(
    hass: HomeAssistant, entry: ConfigEntry[StorageCoordinator], coordinator: StorageCoordinator
) -> None:
    """The InfluxDB integration was connected or removed."""

    @callback
    def _influx_entry(change: ConfigEntryChange, changed: ConfigEntry) -> None:
        # connected or removed: the filter file goes with the connection
        if changed.domain == INFLUX_DOMAIN and change is not ConfigEntryChange.UPDATED:
            coordinator.influx.follow_soon()

    entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, _influx_entry)
    )


@callback
def async_listen_stop(
    hass: HomeAssistant, entry: ConfigEntry[StorageCoordinator], coordinator: StorageCoordinator
) -> None:
    """Home Assistant stops: end what would hold up the shutdown."""

    @callback
    def _stopping(_event: Event) -> None:
        # the entry is not unloaded when Home Assistant stops: a running
        # analysis would keep reading in the recorder's thread until it closes
        coordinator.stop_analysis()
        # a folder scan (of /media, say) would keep a thread busy in the shutdown
        coordinator.folders.cancel()
        # reading a damaged copy too; hours being written end after a statistic
        coordinator.rescue.stop()
        # written with the time of the stop: notices wait until the next start
        coordinator.store.schedule_save()

    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _stopping))
