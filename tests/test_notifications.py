"""Notifications to phones and other notify services (notifications.py)."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any
from unittest.mock import patch

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.storage_manager import notifications
from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.notifications import COOL_DOWN, Notifier, targets

from .conftest import setup_entry

pytestmark = pytest.mark.usefixtures("prepared_hass")


async def _problems(
    hass: HomeAssistant,
    coordinator: Any,
    *problems: str,
    days: Any = None,
    unknown: tuple[str, ...] = (),
) -> None:
    """New data with these problems; the listener announces them in the background.

    The background work of the start (analysis, refresh) is done first: it would
    replace these data with the machine's own (AGENTS rule 15).
    """
    await hass.async_block_till_done(wait_background_tasks=True)
    data = dict(coordinator.data)
    data["problems"] = list(problems)
    data["problems_unknown"] = list(unknown)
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
    # gone and back within a day, as a value wavering at the threshold: not again
    for _ in range(5):
        await _problems(hass, coordinator)
        await _problems(hass, coordinator, "low_space")
    assert len(phone) == 1
    # gone: the cool-down starts, and the first time it was seen gone counts
    await _problems(hass, coordinator)
    gone = coordinator.store.data.notified["low_space"]
    assert isinstance(gone, float)
    await _problems(hass, coordinator)
    assert coordinator.store.data.notified == {"low_space": gone}
    # gone for a day: forgotten, and a message when it comes back
    coordinator.store.data.notified["low_space"] = gone - COOL_DOWN
    await _problems(hass, coordinator)
    assert coordinator.store.data.notified == {}
    await coordinator.store.async_save()
    assert coordinator.store._store._delay_handle is None
    await _problems(hass, coordinator, "low_space")
    assert len(phone) == 2
    assert coordinator.store.data.notified == {"low_space": None}
    # written soon, not only at the next unload
    assert coordinator.store._store._delay_handle is not None
    # a cool-down stamp from the future (the clock went back) does not hold for ever
    await _problems(hass, coordinator)
    coordinator.store.data.notified["low_space"] = gone + 10 * COOL_DOWN
    await _problems(hass, coordinator)
    assert coordinator.store.data.notified == {}


async def test_a_problem_not_judged_keeps_its_state(hass: HomeAssistant) -> None:
    """The backup list not readable is no 'gone': red again later sends nothing new."""
    phone = async_mock_service(hass, "notify", "mobile_app_phone")
    entry = await setup_entry(hass, {"notify_services": ["mobile_app_phone"]})
    coordinator = entry.runtime_data
    await _problems(hass, coordinator, "backups")
    assert len(phone) == 1
    await _problems(hass, coordinator, unknown=("backups",))
    assert coordinator.store.data.notified == {"backups": None}
    await _problems(hass, coordinator, "backups")
    assert len(phone) == 1


async def test_checks_never_overlap(hass: HomeAssistant) -> None:
    """Two updates while a slow phone takes the message: still one message."""
    release = asyncio.Event()
    calls: list[ServiceCall] = []

    async def slow(call: ServiceCall) -> None:
        calls.append(call)
        await release.wait()

    hass.services.async_register("notify", "mobile_app_slow", slow)
    entry = await setup_entry(hass, {"notify_services": ["mobile_app_slow"]})
    coordinator = entry.runtime_data
    data = {**coordinator.data, "problems": ["low_space"]}

    async def texts(problem: str, placeholders: dict[str, str]) -> tuple[str, str]:
        return problem, problem

    coordinator.notifier._texts = texts  # the texts come at once: nothing else to wait for
    coordinator.async_set_updated_data(data)
    for _ in range(1000):
        if calls:
            break
        await asyncio.sleep(0)
    assert len(calls) == 1
    # meanwhile the database turns out damaged: the check asked for now runs after the first
    data = {**data, "problems": ["low_space", "database_damaged"]}
    coordinator.async_set_updated_data(dict(data))
    coordinator.async_set_updated_data(dict(data))
    # the two later checks have every chance to reach the phone before it answers
    for _ in range(50):
        await asyncio.sleep(0)
    assert len(calls) == 1
    release.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    # the check asked for meanwhile ran after the first one, and only once
    assert [c.data["title"] for c in calls] == ["low_space", "database_damaged"]
    assert coordinator.store.data.notified == {"low_space": None, "database_damaged": None}


async def test_a_check_asked_for_during_the_rerun_is_not_lost(hass: HomeAssistant) -> None:
    """Every request while checks run leads to one more check after them."""
    coordinator = (await setup_entry(hass)).runtime_data
    notifier = coordinator.notifier
    runs: list[int] = []
    gates = [asyncio.Event() for _ in range(4)]

    async def once() -> list[str]:
        runs.append(len(runs))
        await gates[len(runs) - 1].wait()
        return []

    async def until(count: int) -> None:
        for _ in range(1000):
            if len(runs) >= count:
                return
            await asyncio.sleep(0)
        raise AssertionError(f"runs: {runs}")

    notifier._async_check_once = once  # type: ignore[method-assign]
    first = asyncio.ensure_future(notifier.async_check())
    await until(1)
    assert await notifier.async_check() == []  # running: asked for again
    gates[0].set()
    await until(2)
    assert await notifier.async_check() == []  # asked for during the rerun
    gates[1].set()
    await until(3)
    gates[2].set()
    gates[3].set()
    await first
    assert runs == [0, 1, 2]


async def test_a_hanging_phone_is_given_up(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """A service that never answers does not hold the others or the next check."""
    never = asyncio.Event()

    async def hang(call: ServiceCall) -> None:
        await never.wait()

    hass.services.async_register("notify", "mobile_app_hang", hang)
    good = async_mock_service(hass, "notify", "mobile_app_good")
    entry = await setup_entry(hass, {"notify_services": ["mobile_app_hang", "mobile_app_good"]})
    coordinator = entry.runtime_data
    with patch.object(notifications, "SEND_TIMEOUT", 0.01):
        await _problems(hass, coordinator, "low_space")
    assert len(good) == 1
    assert "Notification to notify.mobile_app_hang failed" in caplog.text
    assert coordinator.store.data.notified == {"low_space": None}


async def test_a_phone_that_comes_late_still_gets_it(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """Nothing took the message: not counted as announced, sent once the phone is there."""
    entry = await setup_entry(hass, {"notify_services": ["mobile_app_late"]})
    coordinator = entry.runtime_data
    await _problems(hass, coordinator, "database_damaged")
    await _problems(hass, coordinator, "database_damaged")
    assert coordinator.store.data.notified == {}
    # named in the log once, not at every update
    assert caplog.text.count("notify.mobile_app_late is missing") == 1
    phone = async_mock_service(hass, "notify", "mobile_app_late")
    await _problems(hass, coordinator, "database_damaged")
    assert len(phone) == 1
    assert coordinator.store.data.notified == {"database_damaged": None}
    # gone again later: named in the log again
    hass.services.async_remove("notify", "mobile_app_late")
    await _problems(hass, coordinator, "low_space")
    assert caplog.text.count("notify.mobile_app_late is missing") == 2


async def test_a_restart_does_not_repeat_it(hass: HomeAssistant) -> None:
    """What was announced is stored: a new notifier on the same store stays quiet."""
    phone = async_mock_service(hass, "notify", "mobile_app_phone")
    entry = await setup_entry(hass, {"notify_services": ["mobile_app_phone"]})
    coordinator = entry.runtime_data
    await _problems(hass, coordinator, "backups", "database_damaged")
    assert len(phone) == 2
    assert coordinator.store.data.notified == {"backups": None, "database_damaged": None}
    assert await Notifier(coordinator).async_check() == []
    assert len(phone) == 2
    # a real restart: the state is written at unload and read again
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.runtime_data is not coordinator
    # read back (the start's check may already have seen one of them gone)
    assert set(entry.runtime_data.store.data.notified) == {"backups", "database_damaged"}
    await _problems(hass, entry.runtime_data, "backups", "database_damaged")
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
    assert "full at the current growth: about 10." in phone[0].data["message"]
    assert "can free 3.0 GB" in phone[0].data["message"]


async def test_a_day_and_nothing_to_free_read_right(hass: HomeAssistant) -> None:
    """One day left reads as a count, never "1 days"; nothing to free points to the tab."""
    phone = async_mock_service(hass, "notify", "mobile_app_phone")
    entry = await setup_entry(hass, {"notify_services": ["mobile_app_phone"]})
    coordinator = entry.runtime_data
    data = dict(coordinator.data)
    data["reclaimable"] = {**data["reclaimable"], "total": 0}
    data["forecast"] = {**data["forecast"], "days_until_full": 0.3}
    data["problems"] = []
    coordinator.async_set_updated_data(data)
    await hass.async_block_till_done(wait_background_tasks=True)
    message = phone[0].data["message"]
    assert message == (
        "Days until the disk is full at the current growth: about 1. "
        "Open Storage Manager → Cleanup to see what takes the space."
    )
    assert "0.0 GB" not in message and "1 days" not in message


async def test_nothing_without_services_and_a_failing_phone_does_not_stop_the_others(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """No services, no messages; a missing or failing service is logged and skipped."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _problems(hass, coordinator, "low_space")
    assert coordinator.store.data.notified == {}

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
    coordinator.store.data.notified = {}
    await _problems(hass, coordinator, "low_space")
    assert len(good) == 1
    assert "notify.mobile_app_gone is missing" in caplog.text
    assert "Notification to notify.mobile_app_gone failed" not in caplog.text
    assert "Notification to notify.mobile_app_broken failed" in caplog.text
    # tried again at the next update, the traceback logged once only
    await _problems(hass, coordinator)
    await _problems(hass, coordinator, "database_damaged")
    assert caplog.text.count("Notification to notify.mobile_app_broken failed\n") == 1
    # the missing one comes back broken: its failure is a warning of its own
    hass.services.async_register("notify", "mobile_app_gone", broken)
    await _problems(hass, coordinator, "backups")
    assert "Notification to notify.mobile_app_gone failed\n" in caplog.text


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


async def test_a_test_message_while_storage_manager_is_not_running(hass: HomeAssistant) -> None:
    """The options open also then: the test is refused with the reason, not saved."""
    entry = await setup_entry(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    with contextlib.suppress(AttributeError):  # newer versions take it off themselves
        del entry.runtime_data
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"], {"notify_services": [], "notify_test": True}
    )
    assert result["errors"] == {"notify_services": "notify_no_services"}
    async_mock_service(hass, "notify", "mobile_app_phone")
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"], {"notify_services": ["mobile_app_phone"], "notify_test": True}
    )
    assert result["errors"] == {"base": "notify_not_loaded"}
