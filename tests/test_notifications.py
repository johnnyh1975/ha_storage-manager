"""Notifications to phones and other notify services (notifications.py)."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.notifications import Notifier, targets

from .conftest import setup_entry

pytestmark = pytest.mark.usefixtures("prepared_hass")


async def _problems(
    hass: HomeAssistant, coordinator: Any, *problems: str, days: Any = None
) -> None:
    """New data with these problems; the listener announces them in the background."""
    data = dict(coordinator.data)
    data["problems"] = list(problems)
    data["forecast"] = {**data["forecast"], "days_until_full": days}
    data["disk"] = {**data["disk"], "free": 2 * 1024**3, "percent_used": 95.0}
    data["reclaimable"] = {**data["reclaimable"], "total": 3 * 1024**3}
    coordinator.async_set_updated_data(data)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_a_problem_is_announced_once_until_it_was_gone(hass: HomeAssistant) -> None:
    """Once when it starts, again only after it was gone; a phone gets the panel link and a tag."""
    phone = async_mock_service(hass, "notify", "mobile_app_phone")
    mail = async_mock_service(hass, "notify", "email")
    entry = await setup_entry(hass, {"notify_services": ["mobile_app_phone", "email"]})
    coordinator = entry.runtime_data
    await _problems(hass, coordinator, "low_space")
    assert len(phone) == 1 and len(mail) == 1
    call = phone[0].data
    assert call["title"] == "Storage Manager: disk almost full"
    assert "Only 2.0 GB free (5 %)" in call["message"]
    assert "can free 3.0 GB" in call["message"]
    assert call["data"] == {"url": "/storage-manager", "tag": "storage_manager_low_space"}
    assert "data" not in mail[0].data
    # still there: not again
    await _problems(hass, coordinator, "low_space")
    assert len(phone) == 1
    # gone, then back: again
    await _problems(hass, coordinator)
    assert coordinator.store.data.notified == []
    await _problems(hass, coordinator, "low_space")
    assert len(phone) == 2


async def test_a_restart_does_not_repeat_it(hass: HomeAssistant) -> None:
    """What was announced is stored: a new notifier on the same store stays quiet."""
    phone = async_mock_service(hass, "notify", "mobile_app_phone")
    entry = await setup_entry(hass, {"notify_services": ["mobile_app_phone"]})
    coordinator = entry.runtime_data
    await _problems(hass, coordinator, "backups", "database_damaged")
    assert len(phone) == 2
    assert coordinator.store.data.notified == ["backups", "database_damaged"]
    assert await Notifier(coordinator).async_check() == []
    assert len(phone) == 2
    titles = {c.data["title"] for c in phone}
    assert titles == {"Storage Manager: backups need a look", "Storage Manager: database damaged"}


async def test_the_forecast_and_the_switches(hass: HomeAssistant) -> None:
    """Full soon by the days of the options; a switched-off kind is not announced."""
    phone = async_mock_service(hass, "notify", "mobile_app_phone")
    entry = await setup_entry(
        hass,
        {
            "notify_services": ["mobile_app_phone"],
            "forecast_warning_days": 14,
            "notify_backups": False,
        },
    )
    coordinator = entry.runtime_data
    await _problems(hass, coordinator, "backups", days=20)
    assert phone == []
    await _problems(hass, coordinator, "backups", days=9.6)
    assert len(phone) == 1
    assert phone[0].data["title"] == "Storage Manager: disk full soon"
    assert "in about 10 days" in phone[0].data["message"]


async def test_nothing_without_services_and_a_failing_phone_does_not_stop_the_others(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """No services, no messages; a missing or failing service is logged and skipped."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _problems(hass, coordinator, "low_space")
    assert coordinator.store.data.notified == []

    def broken(call: ServiceCall) -> None:
        raise RuntimeError("offline")

    hass.services.async_register("notify", "mobile_app_broken", broken)
    good = async_mock_service(hass, "notify", "mobile_app_good")
    hass.config_entries.async_update_entry(
        entry,
        options={
            **entry.options,
            "notify_services": ["mobile_app_gone", "mobile_app_broken", "mobile_app_good"],
        },
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data
    coordinator.store.data.notified = []
    await _problems(hass, coordinator, "low_space")
    assert len(good) == 1
    assert "notify.mobile_app_gone is missing" in caplog.text
    assert "Notification to notify.mobile_app_gone failed" not in caplog.text
    assert "Notification to notify.mobile_app_broken failed" in caplog.text


async def test_the_test_action_and_the_language(hass: HomeAssistant) -> None:
    """The action needs a chosen service; the text follows Home Assistant's language."""
    phone = async_mock_service(hass, "notify", "mobile_app_phone")
    entry = await setup_entry(hass)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "send_test_notification", {}, blocking=True, return_response=True
        )
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "notify_services": ["mobile_app_phone"]}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    hass.config.language = "de"
    res = await hass.services.async_call(
        DOMAIN, "send_test_notification", {}, blocking=True, return_response=True
    )
    assert res == {"sent": ["mobile_app_phone"]}
    assert phone[-1].data["title"] == "Storage Manager: Test"
    assert phone[-1].data["message"].startswith("Das ist eine Testbenachrichtigung")
    hass.config.language = "xx"
    await entry.runtime_data.notifier.async_test()
    assert phone[-1].data["title"] == "Storage Manager: test"


async def test_the_options_offer_the_services_and_send_a_test(hass: HomeAssistant) -> None:
    """Phones to choose from; a test after saving, and a save that keeps no test flag."""
    phone = async_mock_service(hass, "notify", "mobile_app_phone")
    async_mock_service(hass, "notify", "persistent_notification")
    entry = await setup_entry(hass)
    assert targets(hass) == ["mobile_app_phone"]

    def broken(call: ServiceCall) -> None:
        raise RuntimeError("offline")

    hass.services.async_register("notify", "mobile_app_broken", broken)
    base = {
        "low_space_percent": 15,
        "forecast_warning_days": 14,
        "backup_rotation": False,
        "keep_daily": 7,
        "keep_weekly": 4,
        "keep_monthly": 6,
        "require_offsite": True,
        "update_interval": 15,
        "analysis_hour": 3,
    }
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    # a test without a chosen service: said, not saved
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"], {**base, "notify_services": [], "notify_test": True}
    )
    assert result["errors"] == {"notify_services": "notify_no_services"}
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"], {**base, "notify_services": ["mobile_app_broken"], "notify_test": True}
    )
    assert result["errors"] == {"notify_services": "notify_test_failed"}
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"], {**base, "notify_services": ["mobile_app_phone"], "notify_test": True}
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(phone) == 1
    assert entry.options["notify_services"] == ["mobile_app_phone"]
    assert "notify_test" not in entry.options
