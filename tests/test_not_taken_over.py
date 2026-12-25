"""The package file held settings at the start, and the recorder runs without them."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.recorder import get_instance
import pytest

from custom_components.storage_manager import recorder_settings
from custom_components.storage_manager.const import DOMAIN, ISSUE_NOT_TAKEN_OVER

from .test_keep_longer import _coordinator, _start, _write_config, _yaml

pytestmark = pytest.mark.usefixtures("prepared_hass")


def _issue(hass: HomeAssistant) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_NOT_TAKEN_OVER)


async def test_a_number_the_recorder_ignores_is_said(hass: HomeAssistant) -> None:
    """A year chosen, restarted, and the recorder still runs with 10 days."""
    coordinator = await _coordinator(hass)
    assert coordinator.recorder_status()["not_taken_over"] is None
    await coordinator.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    # only written: the restart is what is missing, and that is said already
    assert coordinator.recorder_status()["not_taken_over"] is None
    assert _issue(hass) is None

    coordinator = await _start(hass, coordinator, 10)
    assert coordinator.recorder_status()["not_taken_over"] == {
        "days": {"wanted": 365, "running": 10}
    }
    issue = _issue(hass)
    assert issue is not None
    assert issue.severity is ir.IssueSeverity.ERROR
    entry = coordinator.config_entry
    assert entry is not None
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.config_entries.async_remove(entry.entry_id)
    assert _issue(hass) is None, "gone with the integration"


async def test_the_message_goes_once_it_is_in_force(hass: HomeAssistant) -> None:
    """The next start with the number wanted ends the message."""
    coordinator = await _coordinator(hass)
    await coordinator.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    coordinator = await _start(hass, coordinator, 10)
    assert _issue(hass) is not None

    coordinator = await _start(hass, coordinator, 365)
    assert coordinator.recorder_status()["not_taken_over"] is None
    assert _issue(hass) is None


async def test_an_exclusion_that_is_still_recorded(hass: HomeAssistant) -> None:
    """An excluded entity the recorder's filter lets through; one gone from it is fine."""
    coordinator = await _coordinator(hass)
    await coordinator.async_apply_recorder_changes(excluded={"sensor.a": True, "sensor.b": True})
    coordinator = await _start(hass, coordinator, 10)
    instance = get_instance(hass)
    with patch.object(instance, "entity_filter", None):
        assert coordinator.recorder_status()["not_taken_over"] == {"entities": 2}
    with patch.object(instance, "entity_filter", lambda e: e == "sensor.b"):
        assert coordinator.recorder_status()["not_taken_over"] == {"entities": 1}
        # included by name in the user's own YAML: recorded on purpose
        coordinator.yaml_filters = {"include": {"entities": ["sensor.b"]}}
        assert coordinator.recorder_status()["not_taken_over"] is None
    with patch.object(instance, "entity_filter", lambda _e: False):
        assert coordinator.recorder_status()["not_taken_over"] is None


async def test_an_own_line_makes_home_assistant_skip_the_file(hass: HomeAssistant) -> None:
    """The same key twice: the exclusions of the file are gone as well, until the next restart."""
    coordinator = await _coordinator(hass)
    await coordinator.async_apply_recorder_changes(
        retention={"sensor.keep": "365"}, excluded={"sensor.a": True}
    )
    _write_config(hass, _yaml(40))
    with patch.object(get_instance(hass), "entity_filter", None):
        coordinator = await _start(hass, coordinator, 40)
        status = coordinator.recorder_status()
        assert status["not_taken_over"] == {
            "days": {"wanted": 365, "running": 40},
            "entities": 1,
        }
        # the key left the file with this start: the pending restart solves it
        assert status["restart_required"] is True
    with patch.object(get_instance(hass), "entity_filter", lambda _e: False):
        coordinator = await _start(hass, coordinator, 40)
        assert coordinator.recorder_status()["not_taken_over"] is None


@pytest.mark.parametrize("block", [{}, {"exclude": {"domains": ["sun"]}}, {"commit_interval": 5}])
def test_nothing_of_it_in_the_file_is_nothing_missing(block: dict[str, Any]) -> None:
    """Without a number and without entities there is nothing to compare."""
    settings = recorder_settings.RecorderSettings(
        SimpleNamespace(package_at_start=block, yaml_filters={}, hass=None)  # type: ignore[arg-type]
    )
    running = SimpleNamespace(keep_days=10, entity_filter=None)
    with patch.object(recorder_settings, "get_instance", lambda _hass: running):
        assert settings.not_taken_over() is None
