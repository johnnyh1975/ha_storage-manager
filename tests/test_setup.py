"""Setting up, unloading and removing the integration; config and options flow, buttons, actions, diagnostics."""

from __future__ import annotations

import asyncio
import contextlib
from datetime import timedelta
import json
from pathlib import Path
import time
from unittest.mock import AsyncMock, patch

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Context, CoreState, HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError, Unauthorized
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
import yaml

from custom_components.storage_manager import (
    button,
    errors,
    recorder_config,
)
from custom_components.storage_manager import coordinator as coordinator_mod
from custom_components.storage_manager import database as database_mod
from custom_components.storage_manager import services as services_mod
from custom_components.storage_manager import store as store_mod
from custom_components.storage_manager.const import DOMAIN, PACKAGE_FILE, STORAGE_KEY
from custom_components.storage_manager.diagnostics import async_get_config_entry_diagnostics

from .conftest import setup_entry


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, title="Storage Manager", data={}, options={"backup_before_delete": False}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    # the first analysis starts in the background; let it finish
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


async def _record(hass: HomeAssistant) -> None:
    for i in range(40):
        hass.states.async_set("sensor.noisy", str(i), {"big": "x" * 400, "n": i})
    for i in range(3):
        hass.states.async_set("sensor.quiet", str(i))
    hass.states.async_set("sensor.gone", "1")
    await async_wait_recording_done(hass)
    hass.states.async_remove("sensor.gone")
    await hass.async_block_till_done()


async def test_panel_registered_once(prepared_hass: HomeAssistant) -> None:
    """Registering twice keeps a single panel."""
    from custom_components.storage_manager import panel

    await setup_entry(prepared_hass)
    await panel.async_register(prepared_hass)
    assert "storage-manager" in prepared_hass.data["frontend_panels"]


@pytest.mark.usefixtures("prepared_hass")
async def test_config_flow(hass: HomeAssistant, setup_hass) -> None:
    """User step creates a single entry."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] == "form"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] == "abort"


@pytest.mark.usefixtures("prepared_hass")
async def test_setup_entities_and_panel(hass: HomeAssistant, setup_hass) -> None:
    """Sensors, buttons and the panel are created."""
    await _setup(hass)
    state = hass.states.get("sensor.storage_manager_free_disk_space")
    assert state is not None
    assert float(state.state) > 0
    assert hass.states.get("button.storage_manager_safe_cleanup") is not None
    assert "storage-manager" in hass.data["frontend_panels"]


@pytest.mark.usefixtures("prepared_hass")
async def test_analysis_and_ws(hass: HomeAssistant, setup_hass, hass_ws_client) -> None:
    """Analysis finds the noisy entity and orphaned data."""
    entry = await _setup(hass)
    await _record(hass)
    coordinator = entry.runtime_data
    result = await coordinator.async_run_analysis()
    noisy = result["entities"]["sensor.noisy"]
    quiet = result["entities"]["sensor.quiet"]
    assert noisy["rows"] == 40
    assert noisy["est_bytes"] > quiet["est_bytes"]
    assert noisy["attr_len"] > 0
    assert "sensor.gone" in coordinator.findings.orphans()["entities"]

    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/overview"})
    msg = await client.receive_json()
    assert msg["success"], msg
    assert msg["result"]["data"]["disk"]["total"] > 0
    ids = [r["id"] for r in msg["result"]["recommendations"]]
    assert "orphans" in ids

    await client.send_json({"id": 2, "type": f"{DOMAIN}/entities"})
    msg = await client.receive_json()
    assert msg["success"], msg
    rows = {r["entity_id"]: r for r in msg["result"]["rows"]}
    assert rows["sensor.noisy"]["rows"] == 40
    assert rows["sensor.gone"]["orphan"] is True
    assert msg["result"]["rows"][0]["est_bytes"] >= msg["result"]["rows"][-1]["est_bytes"]

    await client.send_json({"id": 3, "type": f"{DOMAIN}/preview", "targets": ["orphans", "repack"]})
    msg = await client.receive_json()
    assert msg["success"], msg
    assert "sensor.gone" in msg["result"]["orphans"]["items"]

    await client.send_json({"id": 4, "type": f"{DOMAIN}/clean", "targets": ["orphans"]})
    msg = await client.receive_json()
    assert msg["success"], msg
    assert msg["result"]["blocked"] is None, msg
    await async_wait_recording_done(hass)
    result = await coordinator.async_run_analysis()
    assert "sensor.gone" not in result["entities"]


@pytest.mark.usefixtures("prepared_hass")
async def test_cleanup_action_dry_run(hass: HomeAssistant, setup_hass) -> None:
    """The cleanup action returns a preview."""
    await _setup(hass)
    config_dir = Path(hass.config.config_dir)
    build = config_dir / "esphome" / ".esphome" / "build"
    build.mkdir(parents=True)
    (build / "fw.bin").write_bytes(b"x" * 2048)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    entry.runtime_data.invalidate("files")
    response = await hass.services.async_call(
        DOMAIN,
        "cleanup",
        {"targets": ["files"], "dry_run": True},
        blocking=True,
        return_response=True,
    )
    assert response["dry_run"] is True
    # the action has no use for a plan id: it selects when it runs
    assert "plan_id" not in response
    assert response["files"]["bytes"] >= 2048
    response = await hass.services.async_call(
        DOMAIN, "cleanup", {"targets": ["files"]}, blocking=True, return_response=True
    )
    assert response["results"]["files"] >= 2048
    assert not build.exists()


@pytest.mark.usefixtures("prepared_hass")
async def test_unload(hass: HomeAssistant, setup_hass) -> None:
    """Entry unloads and removes the panel."""
    entry = await _setup(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert "storage-manager" not in hass.data["frontend_panels"]


@pytest.mark.usefixtures("prepared_hass")
async def test_options_flow(hass: HomeAssistant) -> None:
    """Options are stored as integers."""
    entry = await _setup(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == "form"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "low_space_percent": 20.0,
            "forecast_warning_days": 10.0,
            "backup_rotation": True,
            "keep_daily": 5.0,
            "keep_weekly": 2.0,
            "keep_monthly": 1.0,
            "require_offsite": True,
            "update_interval": 30.0,
            "analysis_hour": 2.0,
        },
    )
    # it deletes backups every night from now on: asked first, nothing saved yet
    assert (result["type"], result["step_id"]) == ("form", "thinning")
    assert result["description_placeholders"]["count"] == "?"  # no backups read here
    assert not entry.options.get("backup_rotation")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    assert entry.options["keep_daily"] == 5
    assert isinstance(entry.options["keep_daily"], int)
    # saved with the 2.0 options, which say the rotation thins out every night: agreed
    assert entry.options["nightly_thinning"] is True


@pytest.mark.usefixtures("prepared_hass")
async def test_ws_commands(hass: HomeAssistant, hass_ws_client) -> None:
    """Remaining websocket commands, errors and the subscription."""
    entry = await setup_entry(hass)
    client = await hass_ws_client(hass)
    msg_id = 0

    async def call(payload):
        nonlocal msg_id
        msg_id += 1
        await client.send_json({"id": msg_id, **payload})
        while True:
            msg = await client.receive_json()
            if msg["id"] == msg_id and msg["type"] == "result":
                return msg

    # a background analysis (scheduled by a refresh while none is stored)
    # must not be running: once, on a slow PostgreSQL runner, "analyze" was
    # refused as already running
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not entry.runtime_data.analysis_running
    assert (await call({"type": f"{DOMAIN}/analyze"}))["success"]
    assert (await call({"type": f"{DOMAIN}/orphans"}))["success"]
    assert (await call({"type": f"{DOMAIN}/refresh"}))["result"] == {"ok": True}
    assert (await call({"type": f"{DOMAIN}/backups"}))["success"]
    bad = await call(
        {"type": f"{DOMAIN}/clean", "targets": ["files"], "hog_keys": ["esphome_build"]}
    )
    assert bad["success"]
    # an analysis that cannot run (here: the recorder schema) is an error
    with patch.object(
        entry.runtime_data,
        "async_require_schema",
        AsyncMock(side_effect=HomeAssistantError("schema_unknown")),
    ):
        err = await call({"type": f"{DOMAIN}/analyze"})
    assert err["success"] is False and err["error"]["code"] == "storage_manager_error"

    sub = await call({"type": f"{DOMAIN}/subscribe"})
    assert sub["success"]
    entry.runtime_data.async_set_updated_data(entry.runtime_data.data)
    event = await client.receive_json()
    assert event["type"] == "event" and event["event"] == {"updated": True}
    await call({"type": "unsubscribe_events", "subscription": sub["id"]})

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    err = await call({"type": f"{DOMAIN}/overview"})
    assert err["success"] is False


@pytest.mark.usefixtures("prepared_hass")
async def test_history_names_the_request(hass: HomeAssistant, hass_ws_client) -> None:
    """A history entry carries the panel's request id: after a lost answer
    the panel looks for it to tell whether its action ran."""
    entry = await setup_entry(hass)
    store = entry.runtime_data.store
    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": f"{DOMAIN}/clean",
            "targets": ["files"],
            "hog_keys": ["esphome_build"],
            "request_id": "panel-42",
        }
    )
    msg = await client.receive_json()
    assert msg["success"], msg
    assert store.data.history[-1]["action"] == "cleanup"
    assert store.data.history[-1]["request_id"] == "panel-42"
    # without an id nothing is added, and the id does not stick to later work
    await client.send_json(
        {"id": 2, "type": f"{DOMAIN}/clean", "targets": ["files"], "hog_keys": ["esphome_build"]}
    )
    assert (await client.receive_json())["success"]
    assert "request_id" not in store.data.history[-1]
    store.log("cleanup", 0)
    assert "request_id" not in store.data.history[-1]
    # an id that is not a short string is refused
    await client.send_json({"id": 3, "type": f"{DOMAIN}/refresh", "request_id": "x" * 65})
    assert (await client.receive_json())["success"] is False

    # a change a restart cut short names the request it came from
    token = store_mod.REQUEST_ID.set("panel-43")
    try:
        await store.async_mark_running("cleanup", {"targets": ["orphans"]})
    finally:
        store_mod.REQUEST_ID.reset(token)
    store.log_interrupted()
    assert store.data.history[-1]["action"] == "interrupted"
    assert store.data.history[-1]["request_id"] == "panel-43"


@pytest.mark.usefixtures("prepared_hass")
async def test_subscription_before_the_entry_is_loaded(hass: HomeAssistant, hass_ws_client) -> None:
    """A panel reconnecting while Home Assistant starts subscribes as soon as
    the command exists, which is before the entry is loaded: it still hears
    of the coordinator's updates that follow."""
    assert await async_setup_component(hass, DOMAIN, {})
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/subscribe"})
    assert (await client.receive_json())["success"]

    # the test client has started the web server: no static path for the
    # panel any more, which a real start registers before
    with patch("custom_components.storage_manager.panel.async_register", AsyncMock()):
        entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await hass.async_block_till_done()

    async def drain() -> list[dict]:
        out = []
        with contextlib.suppress(TimeoutError):
            while True:
                out.append(await asyncio.wait_for(client.receive_json(), 0.3))
        return out

    await drain()  # what the setup itself announced
    # a refresh of the coordinator alone, as after its update interval
    coordinator.async_set_updated_data(coordinator.data)
    assert [m["event"] for m in await drain() if m["id"] == 1] == [{"updated": True}]

    # unsubscribed: nothing more arrives on it
    await client.send_json({"id": 2, "type": "unsubscribe_events", "subscription": 1})
    assert [m for m in await drain() if m["id"] == 2][0]["success"]
    coordinator.async_set_updated_data(coordinator.data)
    assert [m for m in await drain() if m["id"] == 1] == []


@pytest.mark.usefixtures("prepared_hass")
async def test_actions(hass: HomeAssistant) -> None:
    """analyze_database, set_retention and errors when not loaded."""
    entry = await setup_entry(hass)
    hass.states.async_set("sensor.a", "1")
    response = await hass.services.async_call(
        DOMAIN, "analyze_database", {}, blocking=True, return_response=True
    )
    assert "top_entities" in response
    await hass.services.async_call(
        DOMAIN,
        "set_retention",
        {"entity_id": ["sensor.a"], "tier": "3", "purge_now": False},
        blocking=True,
    )
    assert entry.runtime_data.store.data.retention == {"sensor.a": "3"}
    response = await hass.services.async_call(
        DOMAIN, "cleanup", {}, blocking=True, return_response=True
    )
    assert response["dry_run"] is False
    assert await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "cleanup", {}, blocking=True, return_response=True)


@pytest.mark.usefixtures("prepared_hass")
async def test_buttons_diagnostics_and_schedules(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """Buttons call the coordinator; diagnostics render; timers fire."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    with patch.object(coordinator.cleanup, "async_clean", AsyncMock()) as clean:
        await hass.services.async_call(
            "button",
            "press",
            {"entity_id": "button.storage_manager_make_database_file_smaller"},
            blocking=True,
        )
        clean.assert_awaited_once_with(["repack"])
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["options"]["low_space_percent"] == 15
    # backup names, paths and own folders stay out of a file meant for an issue
    hass.config_entries.async_update_entry(
        entry,
        options={
            **entry.options,
            "extra_folders": ["/media/private"],
            "notify_services": ["mobile_app_annas_phone"],
        },
    )
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    coordinator.store.log("cleanup", 1, {"backup": "Before moving to Elm Street"})
    # a real scan, with a cache file and a large file of its own
    config = Path(hass.config.config_dir)
    (config / "home-assistant_v2.db.corrupt.secret_name").write_bytes(b"x" * 10)
    (config / "www").mkdir(exist_ok=True)
    (config / "www" / "holiday.mp4").write_bytes(b"x" * 60 * 1024 * 1024)
    coordinator.invalidate("files")
    await coordinator.async_refresh()
    coordinator.data["database"]["schema"] = {
        "ok": False,
        "missing": [],
        "error": "Access denied for user 'anna'@'nas.local'",
    }
    scanned = json.dumps(coordinator.data["files"])
    assert "holiday.mp4" in scanned, scanned
    assert "secret_name" in scanned, scanned
    text = str(await async_get_config_entry_diagnostics(hass, entry))
    for private in (
        "/media/private",
        "annas_phone",
        "nas.local",
        "Elm Street",
        "holiday.mp4",
        "secret_name",
        str(config),
    ):
        assert private not in text, private

    with (
        patch.object(
            coordinator.retention, "async_run_retention", AsyncMock(return_value=0)
        ) as retention,
        patch.object(coordinator, "async_schedule_analysis") as analysis,
    ):
        now = dt_util.now()
        for target in (
            now.replace(minute=17, second=0, microsecond=0) + timedelta(hours=1),
            now.replace(hour=4, minute=37, second=0, microsecond=0) + timedelta(days=1),
            now.replace(hour=3, minute=5, second=0, microsecond=0) + timedelta(days=2),
        ):
            async_fire_time_changed(hass, target)
            await hass.async_block_till_done()
    assert retention.await_count >= 2
    assert analysis.called

    # the hour of the analysis goes through the pause rule (Stop holds for it)
    coordinator._auto_analysis_after = time.time() + 86400  # noqa: SLF001
    with patch.object(coordinator, "async_schedule_analysis") as analysis:
        async_fire_time_changed(
            hass, now.replace(hour=3, minute=5, second=0, microsecond=0) + timedelta(days=3)
        )
        await hass.async_block_till_done()
    analysis.assert_not_called()
    coordinator._auto_analysis_after = 0.0  # noqa: SLF001

    # the hourly run: not without a database, and a failure is logged, not raised
    coordinator.database_ready = False
    with (
        patch.object(
            coordinator.retention, "async_run_retention", AsyncMock(return_value=0)
        ) as retention,
        patch.object(coordinator, "async_nightly", AsyncMock(return_value={})),  # 04:37 passes
    ):
        async_fire_time_changed(
            hass, now.replace(minute=17, second=0, microsecond=0) + timedelta(days=4)
        )
        await hass.async_block_till_done()
    retention.assert_not_awaited()
    coordinator.database_ready = True
    failing = AsyncMock(side_effect=RuntimeError("x"))
    with (
        patch.object(coordinator.retention, "async_run_retention", failing),
        patch.object(coordinator, "async_nightly", AsyncMock(return_value={})),
    ):
        async_fire_time_changed(
            hass, now.replace(minute=17, second=0, microsecond=0) + timedelta(days=5)
        )
        await hass.async_block_till_done()
    failing.assert_awaited()
    assert "Hourly retention run failed" in caplog.text
    # a reload closing the lock meanwhile: stopped, not failed
    caplog.clear()
    stopped = AsyncMock(
        side_effect=HomeAssistantError(translation_domain=DOMAIN, translation_key="not_loaded")
    )
    with (
        patch.object(coordinator.retention, "async_run_retention", stopped),
        patch.object(coordinator, "async_nightly", AsyncMock(return_value={})),
    ):
        async_fire_time_changed(
            hass, now.replace(minute=17, second=0, microsecond=0) + timedelta(days=6)
        )
        await hass.async_block_till_done()
    stopped.assert_awaited()
    assert "Hourly retention run failed" not in caplog.text
    # a real failure while an unload waits is still one
    coordinator.lock.closing = True
    with (
        patch.object(coordinator.retention, "async_run_retention", failing),
        patch.object(coordinator, "async_nightly", AsyncMock(return_value={})),
    ):
        async_fire_time_changed(
            hass, now.replace(minute=17, second=0, microsecond=0) + timedelta(days=7)
        )
        await hass.async_block_till_done()
    coordinator.lock.closing = False
    assert "Hourly retention run failed" in caplog.text
    # the daily steps the same way
    caplog.clear()
    with (
        patch.object(coordinator.retention, "async_run_retention", AsyncMock(return_value=0)),
        patch.object(coordinator.unused, "async_sweep_statistics_off", stopped),
        patch.object(
            coordinator.undo_files, "async_prune", AsyncMock(side_effect=RuntimeError("y"))
        ),
        patch.object(coordinator, "async_nightly", AsyncMock(return_value={})),
    ):
        async_fire_time_changed(
            hass, now.replace(hour=4, minute=37, second=0, microsecond=0) + timedelta(days=8)
        )
        await hass.async_block_till_done()
    assert "Daily step async_sweep_statistics_off failed" not in caplog.text
    assert "Daily step undo_files.async_prune failed" in caplog.text

    # Home Assistant stopping: a running folder scan is cancelled too
    with patch.object(coordinator.folders, "cancel") as cancel:
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await hass.async_block_till_done()
    cancel.assert_called_once()


@pytest.mark.usefixtures("prepared_hass")
async def test_reload_and_remove(hass: HomeAssistant) -> None:
    """Options reload the entry; removal deletes the package file."""
    config = Path(hass.config.config_dir)
    (config / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
    )
    entry = await setup_entry(hass)
    await entry.runtime_data.retention.async_apply_recorder_changes(
        excluded={"sensor.x": True}, purge_now=False
    )
    assert (config / "packages" / PACKAGE_FILE).exists()
    coordinator = entry.runtime_data
    hass.config_entries.async_update_entry(entry, options={**entry.options, "keep_daily": 3})
    await hass.async_block_till_done()
    # taken in place: no reload that waits for a running change meanwhile
    assert entry.runtime_data is coordinator
    assert entry.runtime_data.options["keep_daily"] == 3
    # a new hour for the analysis needs its timer anew: reloaded
    hass.config_entries.async_update_entry(entry, options={**entry.options, "analysis_hour": 1})
    await hass.async_block_till_done()
    assert entry.runtime_data is not coordinator
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert not (config / "packages" / PACKAGE_FILE).exists()


@pytest.mark.usefixtures("prepared_hass")
async def test_removal_keeps_how_long_history_stays(hass: HomeAssistant) -> None:
    """The recorder settings stay in the file, with a notification; the rest goes.

    Before, the file went: the recorder fell back to 10 days, and the next
    nightly purge deleted history the person had chosen to keep for a year.
    """
    config = Path(hass.config.config_dir)
    (config / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
    )
    entry = await setup_entry(hass)
    info = recorder_config.detect_packages(str(config))
    recorder_config.write_package(
        info, {"purge_keep_days": 365, "exclude": {"entities": ["sensor.x"]}}
    )
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert recorder_config.read_package(info) == {"purge_keep_days": 365}
    notes = persistent_notification._async_get_or_create_notifications(hass)
    note = notes[f"{DOMAIN}_removed"]
    assert "purge_keep_days: 365" in note["message"]
    assert f"packages/{PACKAGE_FILE}" in note["message"]


@pytest.mark.usefixtures("prepared_hass")
async def test_removal_leaves_a_package_file_it_cannot_read(hass: HomeAssistant) -> None:
    """Changed by hand into something not readable: it stays, with a notification.

    Before, it read as empty and was deleted, retention days and all.
    """
    config = Path(hass.config.config_dir)
    (config / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
    )
    entry = await setup_entry(hass)
    info = recorder_config.detect_packages(str(config))
    recorder_config.write_package(info, {"purge_keep_days": 365})
    broken = info.file.read_text() + "  db_url: !secret recorder_db\n"
    info.file.write_text(broken)
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert info.file.read_text() == broken
    notes = persistent_notification._async_get_or_create_notifications(hass)
    assert "could not be read" in notes[f"{DOMAIN}_removed"]["message"]


@pytest.mark.usefixtures("prepared_hass")
async def test_actions_and_buttons_need_admin(
    hass: HomeAssistant, hass_read_only_user, hass_admin_user
) -> None:
    """A user without admin rights cannot delete through actions or buttons."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    user = Context(user_id=hass_read_only_user.id)
    for action, data in (
        ("cleanup", {"targets": ["files"], "dry_run": True}),
        ("set_retention", {"entity_id": ["sensor.x"], "tier": "drop"}),
        ("run_nightly", {}),
        ("analyze_database", {}),
    ):
        with pytest.raises(Unauthorized):
            await hass.services.async_call(DOMAIN, action, data, blocking=True, context=user)
    with patch.object(coordinator.cleanup, "async_clean", AsyncMock()) as clean:
        with pytest.raises(Unauthorized):
            await hass.services.async_call(
                "button",
                "press",
                {"entity_id": "button.storage_manager_make_database_file_smaller"},
                blocking=True,
                context=user,
            )
        clean.assert_not_awaited()
        await hass.services.async_call(
            "button",
            "press",
            {"entity_id": "button.storage_manager_make_database_file_smaller"},
            blocking=True,
            context=Context(user_id=hass_admin_user.id),
        )
        clean.assert_awaited_once_with(["repack"])
    response = await hass.services.async_call(
        DOMAIN,
        "cleanup",
        {"targets": ["files"], "dry_run": True},
        blocking=True,
        return_response=True,
        context=Context(user_id=hass_admin_user.id),
    )
    assert response["dry_run"] is True


@pytest.mark.usefixtures("prepared_hass")
async def test_removal_deletes_both_files(hass: HomeAssistant, hass_storage) -> None:
    """Removing the integration leaves neither file behind."""
    entry = await setup_entry(hass)
    entry.runtime_data.store.data.analysis = {"entities": {}}
    await entry.runtime_data.store.async_flush()
    assert STORAGE_KEY in hass_storage and store_mod.ANALYSIS_KEY in hass_storage
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert STORAGE_KEY not in hass_storage
    assert store_mod.ANALYSIS_KEY not in hass_storage


@pytest.mark.usefixtures("prepared_hass")
async def test_button_refuses_other_users(hass: HomeAssistant, hass_read_only_user) -> None:
    """The press itself checks the user, also when the service check let it through."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    entity = button.StorageButton(coordinator, button.BUTTONS[0])
    entity.hass = hass
    entity.async_set_context(Context(user_id=hass_read_only_user.id))
    with (
        patch.object(coordinator.cleanup, "async_clean", AsyncMock()) as clean,
        pytest.raises(Unauthorized),
    ):
        await entity.async_press()
    clean.assert_not_awaited()


@pytest.mark.usefixtures("prepared_hass")
async def test_setup_does_not_wait_for_the_database(hass: HomeAssistant) -> None:
    """A setup during the start reads nothing from the database.

    At startup the recorder can be busy for minutes (a migration, a slow or
    remote database), and many entities are still unavailable. Home
    Assistant's bootstrap cancels a setup that is still running after 300
    seconds, so the database parts come after the start.
    """
    hass.set_state(CoreState.not_running)
    # a YAML entity whose integration is not up yet: a dead-entity candidate
    hass.states.async_set("sensor.still_starting", "unavailable")
    with (
        patch.object(database_mod, "async_last_values", AsyncMock(return_value={})) as values,
        patch.object(
            database_mod, "async_check_schema", wraps=database_mod.async_check_schema
        ) as schema,
        patch.object(database_mod, "async_analyze", wraps=database_mod.async_analyze) as analyze,
    ):
        entry = await setup_entry(hass)
        coordinator = entry.runtime_data
        assert entry.state is ConfigEntryState.LOADED
        schema.assert_not_called()
        values.assert_not_called()
        analyze.assert_not_called()
        assert not coordinator.database_ready
        for key in ("dead_entities", "unused_statistics", "retention_potential"):
            assert coordinator.data[key] is None

        # an update shortly before the start: its debouncer is still cooling down
        await coordinator.async_request_refresh()
        hass.set_state(CoreState.running)
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert coordinator.database_ready
        schema.assert_called()
        assert coordinator.schema is not None and coordinator.schema["ok"]
        values.assert_called()
        # the refresh after the start came right away, with the analysis
        assert coordinator.data["dead_entities"] is not None
        analyze.assert_called()
        assert coordinator.store.data.analysis is not None


@pytest.mark.usefixtures("prepared_hass")
async def test_panel_and_every_command_need_admin(
    hass: HomeAssistant, hass_ws_client, hass_read_only_access_token, hass_read_only_user
) -> None:
    """Without admin rights: no panel and no answer to any command, read or write."""
    from types import SimpleNamespace  # noqa: PLC0415

    from homeassistant.components import frontend  # noqa: PLC0415
    from homeassistant.components.websocket_api.const import (  # noqa: PLC0415
        DOMAIN as WS_DOMAIN,
    )

    from custom_components.storage_manager.const import PANEL_URL_PATH  # noqa: PLC0415

    await setup_entry(hass)
    assert hass.data[frontend.DATA_PANELS][PANEL_URL_PATH].require_admin is True

    # every command of ours refuses a user without admin rights before it does
    # anything (the decorator raises; the connection answers "unauthorized")
    ours = {k: v for k, v in hass.data[WS_DOMAIN].items() if k.startswith(f"{DOMAIN}/")}
    assert len(ours) > 40
    connection = SimpleNamespace(user=hass_read_only_user)
    for command, (handler, _schema) in sorted(ours.items()):
        with pytest.raises(Unauthorized):
            handler(hass, connection, {"id": 1, "type": command})

    # and end to end, with a read-only user's own token
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/overview"})
    msg = await client.receive_json()
    assert msg["success"] is False
    assert msg["error"]["code"] == "unauthorized"


def test_action_offers_every_target_it_accepts() -> None:
    """The cleanup action's selector lists every target it accepts, translated in every language."""
    base = Path(__file__).parent.parent / "custom_components" / "storage_manager"
    spec = yaml.safe_load((base / "services.yaml").read_text(encoding="utf-8"))
    offered = spec["cleanup"]["fields"]["targets"]["selector"]["select"]["options"]
    assert set(offered) == set(services_mod.SERVICE_TARGETS)
    for path in [base / "strings.json", *sorted((base / "translations").glob("*.json"))]:
        labels = json.loads(path.read_text(encoding="utf-8"))["selector"]["cleanup_targets"][
            "options"
        ]
        assert set(labels) == set(offered), path.name


@pytest.mark.usefixtures("prepared_hass")
async def test_reload_waits_for_a_running_change(hass: HomeAssistant) -> None:
    """A reload (options saved) waits until the running change is done.

    The next instance has a lock of its own: it would start a second change
    beside the running one, and the old one would write its history over the
    new instance's.
    """
    entry = await setup_entry(hass)
    old = entry.runtime_data
    gate = asyncio.Event()
    order: list[str] = []

    async def change() -> None:
        async with old.lock:
            await gate.wait()
            order.append("change done")

    running = asyncio.ensure_future(change())
    await asyncio.sleep(0)
    reload = asyncio.ensure_future(hass.config_entries.async_reload(entry.entry_id))
    for _ in range(3):
        await hass.async_block_till_done()
    assert not reload.done()
    assert entry.runtime_data is old

    gate.set()
    await running
    assert await reload
    await hass.async_block_till_done()
    assert order == ["change done"]
    assert entry.runtime_data is not old
    assert old.lock.closed  # the old instance starts no change any more
    assert not entry.runtime_data.lock.locked()


@pytest.mark.usefixtures("prepared_hass")
async def test_actions_and_buttons_fail_when_nothing_was_deleted(hass: HomeAssistant) -> None:
    """A stopped or refused cleanup raises a translated error instead of looking done.

    Before, the cleanup action and the buttons returned the stop in their
    result, and an automation that ignores it took the cleanup for done.
    """
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    stopped = {"blocked": {"reason": "no_space", "detail": str(2 * 1024**3)}}
    with patch.object(coordinator.cleanup, "async_clean", AsyncMock(return_value=stopped)):
        with pytest.raises(HomeAssistantError) as err:
            await hass.services.async_call(
                DOMAIN, "cleanup", {"targets": ["orphans"]}, blocking=True, return_response=True
            )
        assert err.value.translation_key == "cleanup_blocked"
        reason = (err.value.translation_placeholders or {})["reason"]
        assert reason.startswith("Deleting and the safety backup need about 2.0 GB of free space")
        hass.config.language = "de"
        assert (
            "etwa 2,0 GB freier Speicher"
            in (
                await errors.async_blocked(hass, stopped["blocked"], what="cleanup_blocked")
            ).translation_placeholders["reason"]
        )
        # outdated rows go into no undo file: a reason of its own, with the option to change
        purge = {"reason": "undo_failed", "detail": "purge"}
        said = await errors.async_blocked(hass, purge, what="cleanup_blocked")
        assert "Veraltete Einträge" in said.translation_placeholders["reason"]
        # a later reason without a text yet
        later = await errors.async_blocked(hass, {"reason": "new"}, what="cleanup_blocked")
        assert later.translation_placeholders == {"reason": "new"}
        with pytest.raises(HomeAssistantError) as err:
            await hass.services.async_call(
                "button",
                "press",
                {"entity_id": "button.storage_manager_make_database_file_smaller"},
                blocking=True,
            )
        assert err.value.translation_key == "cleanup_blocked"
    busy = AsyncMock(side_effect=HomeAssistantError("Another cleanup is running"))
    with (
        patch.object(coordinator.cleanup, "async_clean", busy),
        pytest.raises(HomeAssistantError) as err,
    ):
        await hass.services.async_call(
            DOMAIN, "cleanup", {"targets": ["orphans"]}, blocking=True, return_response=True
        )
    assert err.value.translation_key == "busy"
    unknown = AsyncMock(side_effect=HomeAssistantError("something else"))
    with (
        patch.object(coordinator.cleanup, "async_clean", unknown),
        pytest.raises(HomeAssistantError) as err,
    ):
        await hass.services.async_call(
            DOMAIN, "cleanup", {"targets": ["orphans"]}, blocking=True, return_response=True
        )
    assert err.value.translation_key is None


@pytest.mark.usefixtures("prepared_hass")
async def test_a_failing_daily_step_does_not_skip_the_nightly_run(hass: HomeAssistant) -> None:
    """Pruning undo files that fails (a file that cannot be removed) is logged, the rest runs."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    with (
        patch.object(coordinator.unused, "async_sweep_statistics_off", AsyncMock()) as sweep,
        patch.object(coordinator.undo_files, "async_prune", AsyncMock(side_effect=OSError("busy"))),
        patch.object(coordinator, "async_nightly", AsyncMock()) as nightly,
    ):
        now = dt_util.now()
        async_fire_time_changed(
            hass, now.replace(hour=4, minute=37, second=0, microsecond=0) + timedelta(days=1)
        )
        await hass.async_block_till_done()
    sweep.assert_awaited_once()
    nightly.assert_awaited_once_with("schedule")


def test_every_action_has_an_icon() -> None:
    """Every action in services.yaml has its icon (run_nightly had none)."""
    base = Path(__file__).parent.parent / "custom_components" / "storage_manager"
    actions = yaml.safe_load((base / "services.yaml").read_text(encoding="utf-8"))
    icons = json.loads((base / "icons.json").read_text(encoding="utf-8"))["services"]
    assert set(actions) <= set(icons)


@pytest.mark.usefixtures("prepared_hass")
async def test_a_refused_selection_deletes_no_files_first(hass: HomeAssistant) -> None:
    """Deleted entities are refused while Home Assistant starts: the files stay too.

    Before, files and backups of the same call went first, then the call failed.
    """
    entry = await setup_entry(hass)
    tts = Path(hass.config.config_dir) / "tts"
    tts.mkdir(exist_ok=True)
    (tts / "a.mp3").write_bytes(b"x" * 4096)
    entry.runtime_data.invalidate("files")
    hass.set_state(CoreState.starting)
    try:
        with pytest.raises(HomeAssistantError) as err:
            await hass.services.async_call(
                DOMAIN,
                "cleanup",
                {"targets": ["files", "orphans"]},
                blocking=True,
                return_response=True,
            )
    finally:
        hass.set_state(CoreState.running)
    assert err.value.translation_key == "orphans_not_ready"
    assert (tts / "a.mp3").exists()


def test_known_errors_become_sentences() -> None:
    """Short keys and the recorder before its first connection read as sentences."""
    from custom_components.storage_manager import errors  # noqa: PLC0415

    with pytest.raises(HomeAssistantError) as err, errors.for_people():
        raise RuntimeError("The database connection has not been established")
    assert err.value.translation_key == "database_unavailable"
    with pytest.raises(HomeAssistantError) as err, errors.for_people():
        raise HomeAssistantError("recorder_stopped")
    assert err.value.translation_key == "recorder_stopped"
    with pytest.raises(HomeAssistantError) as err, errors.for_people():
        raise HomeAssistantError("recorder_stuck")
    assert err.value.translation_key == "recorder_stuck"
    with pytest.raises(RuntimeError), errors.for_people():
        raise RuntimeError("something else")


@pytest.mark.usefixtures("prepared_hass")
async def test_the_start_sweep_waits_for_the_database(hass: HomeAssistant) -> None:
    """Without a database connection the start skips the sweep."""
    from custom_components.storage_manager.coordinator import StorageCoordinator
    from custom_components.storage_manager.unused_statistics import UnusedStatistics

    sweep = AsyncMock()
    with (
        patch.object(StorageCoordinator, "async_start_database", AsyncMock()),
        patch.object(UnusedStatistics, "async_sweep_statistics_off", sweep),
    ):
        entry = await setup_entry(hass)
        await hass.async_block_till_done()
    sweep.assert_not_awaited()  # database_ready stayed False
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.usefixtures("prepared_hass")
async def test_a_failing_start_sweep_is_logged(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """A failing sweep at the start is logged, not an unhandled error in a background task."""
    from custom_components.storage_manager.unused_statistics import UnusedStatistics

    failing = AsyncMock(side_effect=RuntimeError("sweep"))
    with patch.object(UnusedStatistics, "async_sweep_statistics_off", failing):
        entry = await setup_entry(hass)
        await hass.async_block_till_done()
    failing.assert_awaited()
    assert "Clearing switched-off statistics failed" in caplog.text
    assert await hass.config_entries.async_unload(entry.entry_id)
    # stopped by a reload meanwhile: no failure
    caplog.clear()
    stopped = AsyncMock(
        side_effect=HomeAssistantError(translation_domain=DOMAIN, translation_key="not_loaded")
    )
    with patch.object(UnusedStatistics, "async_sweep_statistics_off", stopped):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    stopped.assert_awaited()
    assert "Clearing switched-off statistics failed" not in caplog.text
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.usefixtures("prepared_hass")
async def test_the_unload_closes_the_store(hass: HomeAssistant, hass_storage) -> None:
    """After a reload, a late change of the old instance writes nothing over
    what the new one saved (the Undo history of the new one stays)."""
    from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE

    entry = await setup_entry(hass)
    old = entry.runtime_data.store
    assert await hass.config_entries.async_unload(entry.entry_id)
    new = store_mod.ManagerStore(hass)
    await new.async_load()
    new.data.retention = {"sensor.a": "1"}
    await new.async_save()
    old.log("cleanup", 5, {})
    old.schedule_save()
    hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
    await hass.async_block_till_done()
    assert hass_storage[STORAGE_KEY]["data"]["retention"] == {"sensor.a": "1"}


@pytest.mark.usefixtures("prepared_hass")
async def test_a_reload_keeps_the_restart_that_is_due(hass: HomeAssistant) -> None:
    """The recorder runs with the file as Home Assistant started with it: a
    reload reading the file anew must not lose the pending restart."""
    config = Path(hass.config.config_dir)
    (config / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
    )
    entry = await setup_entry(hass)
    await entry.runtime_data.retention.async_apply_recorder_changes(
        excluded={"sensor.x": True}, purge_now=False
    )
    assert entry.runtime_data.recorder_settings.status()["restart_required"]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.recorder_settings.status()["restart_required"]


@pytest.mark.usefixtures("prepared_hass")
async def test_the_start_writes_a_package_left_unwritten(hass: HomeAssistant) -> None:
    """A change outside the lock that ended after its instance closed stored the
    setting but not the file: the next start writes it."""
    config = Path(hass.config.config_dir)
    (config / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
    )
    entry = await setup_entry(hass)
    entry.runtime_data.store.data.excluded.append("sensor.late")
    entry.runtime_data.store.schedule_save()
    assert not (config / "packages" / PACKAGE_FILE).exists()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert "sensor.late" in (config / "packages" / PACKAGE_FILE).read_text()


@pytest.mark.usefixtures("prepared_hass")
async def test_a_failed_setup_closes_its_store(hass: HomeAssistant) -> None:
    """No unload follows a failed setup: its store is closed (written, and no
    later write lands over what the next attempt saves)."""
    entry = MockConfigEntry(
        domain=DOMAIN, title="Storage Manager", data={}, options={}, minor_version=2
    )
    entry.add_to_hass(hass)
    with (
        patch.object(
            coordinator_mod.StorageCoordinator,
            "async_prepare",
            AsyncMock(side_effect=RuntimeError("broken")),
        ),
        patch.object(store_mod.ManagerStore, "async_close", autospec=True) as close,
    ):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    close.assert_awaited_once()
    # a failing close is logged; the setup's own error stays the one raised
    with (
        patch.object(
            coordinator_mod.StorageCoordinator,
            "async_prepare",
            AsyncMock(side_effect=RuntimeError("broken")),
        ),
        patch.object(store_mod.ManagerStore, "async_close", AsyncMock(side_effect=OSError("disk"))),
    ):
        await hass.config_entries.async_unload(entry.entry_id)
        assert not await hass.config_entries.async_setup(entry.entry_id)


@pytest.mark.usefixtures("prepared_hass")
async def test_a_failing_close_after_a_failed_setup(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """The close failing too is logged; the setup's own error stays the one raised."""
    entry = MockConfigEntry(
        domain=DOMAIN, title="Storage Manager", data={}, options={}, minor_version=2
    )
    entry.add_to_hass(hass)
    with (
        patch.object(
            coordinator_mod.StorageCoordinator,
            "async_prepare",
            AsyncMock(side_effect=RuntimeError("broken")),
        ),
        patch.object(store_mod.ManagerStore, "async_close", AsyncMock(side_effect=OSError("disk"))),
    ):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert "Saving Storage Manager's data failed" in caplog.text
    setup_errors = [
        r for r in caplog.records if r.name == "homeassistant.config_entries" and r.exc_info
    ]
    assert setup_errors, "the setup error was logged"
    assert setup_errors[-1].exc_info[0] is RuntimeError, "the setup's own error is the one raised"


@pytest.mark.usefixtures("prepared_hass")
async def test_a_lost_store_adopts_the_file_as_it_is_now(hass: HomeAssistant) -> None:
    """Removed and added again without a restart: the file now holds only the
    recorder settings; the exclusions it held at the start are not taken back."""
    config = Path(hass.config.config_dir)
    (config / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
    )
    info = recorder_config.detect_packages(str(config))
    recorder_config.write_package(
        info, {"purge_keep_days": 365, "exclude": {"entities": ["sensor.old"]}}
    )
    entry = await setup_entry(hass)
    assert entry.runtime_data.store.data.excluded == ["sensor.old"]
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    again = await setup_entry(hass)
    assert again.runtime_data.store.data.excluded == []
    assert "sensor.old" not in (config / "packages" / PACKAGE_FILE).read_text()


@pytest.mark.usefixtures("prepared_hass")
async def test_a_lost_store_keeps_statistics_switched_off(hass: HomeAssistant) -> None:
    """The file's switched-off statistics are taken back too: the start's write
    keeps them, so they are not compiled again after the next restart."""
    config = Path(hass.config.config_dir)
    (config / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
    )
    info = recorder_config.detect_packages(str(config))
    recorder_config.write_package(
        info,
        recorder_config.build_block(["sensor.x"], {}, {}, ["sensor.energy"]),
    )
    entry = await setup_entry(hass)
    assert entry.runtime_data.store.data.stats_off == ["sensor.energy"]
    assert "sensor.energy" in (config / "packages" / PACKAGE_FILE).read_text()


@pytest.mark.usefixtures("prepared_hass")
async def test_a_full_disk_at_the_start_does_not_stop_the_setup(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """The package file left unwritten cannot be written now either: the panel
    still loads (it shows the file as not written), the log says why."""
    config = Path(hass.config.config_dir)
    (config / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
    )
    entry = await setup_entry(hass)
    entry.runtime_data.store.data.excluded.append("sensor.late")
    with patch.object(recorder_config, "write_package", side_effect=OSError(28, "full")):
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert "Writing the recorder package file failed" in caplog.text
    assert entry.runtime_data.recorder_settings.status()["unwritten"]


@pytest.mark.usefixtures("prepared_hass")
@pytest.mark.parametrize(
    "reverts", [{"statistics_on": 5}, {"retention": {"sensor.a": ["x"]}, "excluded": ["sensor.a"]}]
)
async def test_a_damaged_undo_note_does_not_stop_every_start(
    hass: HomeAssistant, hass_storage, reverts
) -> None:
    """A damaged running note of an Undo must not keep the integration from loading."""
    hass_storage["storage_manager.data"] = {
        "version": 1,
        "key": "storage_manager.data",
        "data": {"running": {"action": "undo", "started": "x", "details": {"reverts": reverts}}},
    }
    entry = MockConfigEntry(domain=DOMAIN, title="Storage Manager", data={}, options={})
    entry.add_to_hass(hass)
    first = await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    if not first:
        # a second start (Home Assistant restarted) loads at least
        await hass.config_entries.async_unload(entry.entry_id)
        assert await hass.config_entries.async_setup(entry.entry_id), "fails on every start"


@pytest.mark.usefixtures("prepared_hass")
async def test_the_start_after_a_cut_undo_names_the_settings_put_back(
    hass: HomeAssistant, hass_storage
) -> None:
    """The activity entry of the cut Undo says how many settings the start put back."""
    hass_storage["storage_manager.data"] = {
        "version": 1,
        "key": "storage_manager.data",
        "data": {
            "retention": {"sensor.a": "1"},
            "event_retention": {"noisy_event": 1},
            "running": {
                "action": "undo",
                "started": "x",
                "details": {
                    "undo_id": "u1",
                    "reverts": {
                        "retention": {"sensor.a": ["7", "1"]},
                        "event_retention": {"noisy_event": [None, 1]},
                    },
                },
            },
        },
    }
    entry = MockConfigEntry(domain=DOMAIN, title="Storage Manager", data={}, options={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    data = entry.runtime_data.store.data
    assert data.event_retention == {}
    cut = next(h for h in data.history if h["action"] == "interrupted")
    assert cut["details"]["interrupted_action"] == "undo"
    assert cut["details"]["settings_back"] == 2
    assert "reverts" not in cut["details"]


@pytest.mark.usefixtures("prepared_hass")
@pytest.mark.parametrize(
    "damage",
    [
        {"settings": ["not", "a", "mapping"]},
        {"settings": None, "filters": None, "excluded": None},
        {"excluded": "sensor.kept", "filters": ["domain"]},
        # readable, but a value the recorder would refuse (it would not load)
        {"settings": {"purge_keep_days": "x", "auto_purge": False}},
        # one filter as text: it would be left out, more would be recorded
        {"filters": {"domains": "camera"}},
        # the stored copy of the file is damaged too: the file itself counts
        {"settings": None, "package_written": ["damaged"]},
    ],
)
async def test_a_damaged_store_keeps_the_recorder_settings(
    hass: HomeAssistant, hass_storage, damage: dict
) -> None:
    """Recorder fields that cannot be read come from the package file last written.

    Written without them, the next restart would bring the recorder back to its
    10 days, and its own nightly purge would delete the older history.
    """
    config = Path(hass.config.config_dir)
    (config / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
    )
    entry = await setup_entry(hass)
    data = entry.runtime_data.store.data
    data.excluded = ["sensor.kept"]
    data.filters = {"domains": ["camera"]}
    data.settings = {"purge_keep_days": 3650, "auto_purge": False}
    data.rule_excluded = ["sensor.by_rule"]
    await entry.runtime_data.async_sync_package()
    package = (config / "packages" / PACKAGE_FILE).read_text()
    assert "purge_keep_days: 3650" in package
    assert await hass.config_entries.async_unload(entry.entry_id)
    hass_storage[STORAGE_KEY]["data"].update(damage)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert (config / "packages" / PACKAGE_FILE).read_text() == package
    data = entry.runtime_data.store.data
    assert data.settings == {"purge_keep_days": 3650, "auto_purge": False}
    assert data.filters["domains"] == ["camera"]
    # a rule's exclusion stays the rule's, not an own one
    assert data.excluded == ["sensor.kept"]
    assert data.unreadable == []


async def _damaged_restart(
    hass: HomeAssistant, hass_storage, damage: dict, *, lose_file=False, rule_in_file=False
):
    """Set recorder settings, damage the store, start again (helper)."""
    config = Path(hass.config.config_dir)
    (config / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
    )
    entry = await setup_entry(hass)
    data = entry.runtime_data.store.data
    data.excluded = ["sensor.kept"]
    data.settings = {"purge_keep_days": 3650, "auto_purge": False}
    data.rule_excluded = ["sensor.by_rule"]
    await entry.runtime_data.async_sync_package()
    package = config / "packages" / PACKAGE_FILE
    assert await hass.config_entries.async_unload(entry.entry_id)
    hass_storage[STORAGE_KEY]["data"].update(damage)
    if lose_file:
        package.unlink()
    if rule_in_file:
        # as a "Don't record" rule writes it: next to the own exclusions
        text = package.read_text()
        package.write_text(
            text.replace("    - sensor.kept\n", "    - sensor.by_rule\n    - sensor.kept\n")
        )
        assert "sensor.by_rule" in package.read_text()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry, package


@pytest.mark.usefixtures("prepared_hass")
async def test_a_damaged_store_restores_own_exclusions_without_the_rules(
    hass: HomeAssistant, hass_storage
) -> None:
    """The package file holds own and rule exclusions alike: only the own ones
    come back as own (a rule's would outlive the rule)."""
    entry, package = await _damaged_restart(
        hass,
        hass_storage,
        {"excluded": None, "rule_excluded": ["sensor.by_rule"]},
        rule_in_file=True,
    )
    assert entry.runtime_data.store.data.excluded == ["sensor.kept"]


@pytest.mark.usefixtures("prepared_hass")
async def test_a_damaged_store_without_the_file_uses_the_stored_copy(
    hass: HomeAssistant, hass_storage
) -> None:
    """The package file is gone too: the copy stored with it still holds the
    retention, and the next write of the file carries it."""
    entry, package = await _damaged_restart(hass, hass_storage, {"settings": None}, lose_file=True)
    data = entry.runtime_data.store.data
    assert data.settings == {"purge_keep_days": 3650, "auto_purge": False}
    data.excluded = ["sensor.kept", "sensor.more"]
    await entry.runtime_data.async_sync_package()
    assert "purge_keep_days: 3650" in package.read_text()


@pytest.mark.usefixtures("prepared_hass")
async def test_the_restored_recorder_settings_are_saved(
    hass: HomeAssistant, hass_storage, freezer
) -> None:
    """What came back from the file is saved, not only held in memory."""
    await _damaged_restart(hass, hass_storage, {"settings": ["damaged"]})
    # twice: near 04:37 the first step also starts the nightly run, whose own
    # change may put the write off by another 10 seconds
    for _ in range(2):
        freezer.tick(timedelta(minutes=5))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert hass_storage[STORAGE_KEY]["data"]["settings"] == {
        "purge_keep_days": 3650,
        "auto_purge": False,
    }
