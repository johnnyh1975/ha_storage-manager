"""The package file held settings at the start, and the recorder runs without them."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.recorder import get_instance
import pytest

from custom_components.storage_manager import recorder_config, recorder_settings
from custom_components.storage_manager.const import DOMAIN, ISSUE_NOT_TAKEN_OVER, ISSUE_PACKAGES

from .test_keep_longer import PACKAGES_YAML, _block, _coordinator, _start, _write_config, _yaml

pytestmark = pytest.mark.usefixtures("prepared_hass")


def _issue(hass: HomeAssistant) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_NOT_TAKEN_OVER)


async def test_a_number_the_recorder_ignores_is_said(hass: HomeAssistant) -> None:
    """A year chosen, restarted, and the recorder still runs with 10 days."""
    coordinator = await _coordinator(hass)
    assert coordinator.recorder_settings.status()["not_taken_over"] is None
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    # only written: the restart is what is missing, and that is said already
    assert coordinator.recorder_settings.status()["not_taken_over"] is None
    assert _issue(hass) is None

    coordinator = await _start(hass, coordinator, 10)
    assert coordinator.recorder_settings.status()["not_taken_over"] == {
        "days": {"wanted": 365, "running": 10}
    }
    issue = _issue(hass)
    assert issue is not None
    assert issue.severity is ir.IssueSeverity.ERROR
    assert issue.translation_placeholders == {"settings": "- *purge_keep_days*: 365 → 10"}
    entry = coordinator.config_entry
    assert entry is not None
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.config_entries.async_remove(entry.entry_id)
    assert _issue(hass) is None, "gone with the integration"


async def test_the_message_goes_once_it_is_in_force(hass: HomeAssistant) -> None:
    """The next start with the number wanted ends the message."""
    coordinator = await _coordinator(hass)
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    coordinator = await _start(hass, coordinator, 10)
    assert _issue(hass) is not None

    coordinator = await _start(hass, coordinator, 365)
    assert coordinator.recorder_settings.status()["not_taken_over"] is None
    assert _issue(hass) is None


async def test_an_exclusion_that_is_still_recorded(hass: HomeAssistant) -> None:
    """An excluded entity the recorder's filter lets through; one gone from it is fine."""
    coordinator = await _coordinator(hass)
    await coordinator.retention.async_apply_recorder_changes(
        excluded={"sensor.a": True, "sensor.b": True}
    )
    coordinator = await _start(hass, coordinator, 10)
    instance = get_instance(hass)
    with patch.object(instance, "entity_filter", None):
        assert coordinator.recorder_settings.status()["not_taken_over"] == {"entities": 2}
    with patch.object(instance, "entity_filter", lambda e: e == "sensor.b"):
        assert coordinator.recorder_settings.status()["not_taken_over"] == {"entities": 1}
        # included by name in the user's own YAML: recorded on purpose
        coordinator.yaml_filters = {"include": {"entities": ["sensor.b"]}}
        assert coordinator.recorder_settings.status()["not_taken_over"] is None
    with patch.object(instance, "entity_filter", lambda _e: False):
        assert coordinator.recorder_settings.status()["not_taken_over"] is None


async def test_an_own_line_makes_home_assistant_skip_the_file(hass: HomeAssistant) -> None:
    """The same key twice: the exclusions of the file are gone as well, until the next restart."""
    coordinator = await _coordinator(hass)
    await coordinator.retention.async_apply_recorder_changes(
        retention={"sensor.keep": "365"}, excluded={"sensor.a": True}
    )
    _write_config(hass, _yaml(40))
    with patch.object(get_instance(hass), "entity_filter", None):
        coordinator = await _start(hass, coordinator, 40)
        status = coordinator.recorder_settings.status()
        assert status["not_taken_over"] == {
            "days": {"wanted": 365, "running": 40},
            "entities": 1,
        }
        # the key left the file with this start: the pending restart solves it
        assert status["restart_required"] is True
    with patch.object(get_instance(hass), "entity_filter", lambda _e: False):
        coordinator = await _start(hass, coordinator, 40)
        assert coordinator.recorder_settings.status()["not_taken_over"] is None


@pytest.mark.parametrize("block", [{}, {"exclude": {"domains": ["sun"]}}, {"commit_interval": 5}])
def test_nothing_of_it_in_the_file_is_nothing_missing(block: dict[str, Any]) -> None:
    """Without a number and without entities there is nothing to compare."""
    settings = recorder_settings.RecorderSettings(
        SimpleNamespace(
            package_expected=block,
            yaml_filters={},
            hass=None,
            keep_longer=SimpleNamespace(dropped=lambda: None),
        )  # type: ignore[arg-type]
    )
    running = SimpleNamespace(keep_days=10, entity_filter=None)
    with patch.object(recorder_settings, "get_instance", lambda _hass: running):
        assert settings.not_taken_over() is None


@pytest.mark.parametrize("line", [True, False])
async def test_a_missing_package_file_is_said_and_written_again(
    hass: HomeAssistant, line: bool
) -> None:
    """Deleted, or not in the restored backup: no endless "restart required" over an empty file."""
    coordinator = await _coordinator(hass)
    await coordinator.recorder_settings.async_apply(settings={"purge_keep_days": 60})
    await coordinator.retention.async_apply_recorder_changes(
        retention={"sensor.keep": "365"}, excluded={"sensor.a": True}
    )
    with patch.object(get_instance(hass), "entity_filter", lambda _e: False):
        coordinator = await _start(hass, coordinator, 365)
        assert coordinator.recorder_settings.status()["not_taken_over"] is None
    file = coordinator.packages.file
    assert file is not None
    file.unlink()
    if not line:
        _write_config(hass, "")
    coordinator = await _start(hass, coordinator, 10)
    status = coordinator.recorder_settings.status()
    assert status["not_taken_over"]["days"] == {"wanted": 365, "running": 10}
    assert _issue(hass) is not None
    if not line:
        # nowhere to write it: the packages line is what is asked for
        assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_PACKAGES) is not None
        assert status["restart_required"] is False
        return
    assert _block(hass)["purge_keep_days"] == 365
    assert _block(hass)["exclude"]["entities"] == ["sensor.a"]
    assert status["restart_required"] is True
    with patch.object(get_instance(hass), "entity_filter", lambda _e: False):
        coordinator = await _start(hass, coordinator, 365)
        assert coordinator.recorder_settings.status()["not_taken_over"] is None
        assert coordinator.recorder_settings.status()["restart_required"] is False
        assert coordinator.rules.standard() == 60


async def test_a_recorder_without_a_filter_attribute(hass: HomeAssistant) -> None:
    """A later Home Assistant may have none: not checked, and nothing breaks."""
    running = SimpleNamespace(keep_days=10)
    settings = recorder_settings.RecorderSettings(
        SimpleNamespace(  # type: ignore[arg-type]
            package_expected={"exclude": {"entities": ["sensor.a"]}},
            yaml_filters={},
            hass=None,
            keep_longer=SimpleNamespace(dropped=lambda: None),
        )
    )
    with patch.object(recorder_settings, "get_instance", lambda _hass: running):
        assert settings.not_taken_over() is None


def test_one_value_without_a_list() -> None:
    """``entities: sensor.b`` is one entity, not eight letters."""
    found = recorder_config.summarize_filters({"include": {"entities": "sensor.b"}})
    assert found["include"]["entities"] == ["sensor.b"]


async def test_the_packages_line_is_gone_for_one_start(hass: HomeAssistant) -> None:
    """Back again the same day: 60 days stay the standard, and what was chosen meanwhile holds."""
    coordinator = await _coordinator(hass)
    await coordinator.recorder_settings.async_apply(settings={"purge_keep_days": 60})
    await coordinator.retention.async_apply_recorder_changes(
        retention={"sensor.keep": "365"}, excluded={"sensor.a": True, "sensor.b": True}
    )
    coordinator = await _start(hass, coordinator, 365)
    _write_config(hass, "")
    coordinator = await _start(hass, coordinator, 10)
    assert coordinator.store.data.standard_days == 60
    await coordinator.retention.async_apply_recorder_changes(
        excluded={"sensor.a": False, "sensor.c": True}
    )
    _write_config(hass, PACKAGES_YAML)
    coordinator = await _start(hass, coordinator, 365)
    assert coordinator.rules.standard() == 60
    assert coordinator.store.data.settings == {"purge_keep_days": 60}
    assert _block(hass)["exclude"]["entities"] == ["sensor.b", "sensor.c"]
    assert _block(hass)["purge_keep_days"] == 365


async def test_a_file_that_cannot_be_read_is_left_alone(hass: HomeAssistant) -> None:
    """Edited by hand into something with a tag: not taken for a missing file."""
    coordinator = await _coordinator(hass)
    await coordinator.recorder_settings.async_apply(settings={"purge_keep_days": 60})
    file = coordinator.packages.file
    assert file is not None
    file.write_text("recorder:\n  db_url: !secret url\n")
    await _start(hass, coordinator, 60)
    assert "!secret" in file.read_text()


@pytest.mark.parametrize("chosen_before", [True, False])
async def test_the_step_named_without_the_packages_line(
    hass: HomeAssistant, chosen_before: bool
) -> None:
    """Followed, then one more choice before the restart: the panel's 60 days stay."""
    coordinator = await _coordinator(hass)
    await coordinator.recorder_settings.async_apply(settings={"purge_keep_days": 60})
    if chosen_before:
        await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    _write_config(hass, "")
    coordinator = await _start(hass, coordinator, 10)
    _write_config(hass, "recorder:\n  purge_keep_days: 365\n")
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.b": "365"})
    coordinator = await _start(hass, coordinator, 10)  # only reloaded
    coordinator = await _start(hass, coordinator, 365)
    assert coordinator.rules.standard() == 60


@pytest.mark.parametrize("config", ["recorder:\n  purge_keep_days: 60\n", ""])
async def test_the_users_own_raised_number_is_lost(hass: HomeAssistant, config: str) -> None:
    """An older configuration.yaml restored, or the line deleted: said before the first night."""
    get_instance(hass).keep_days = 60
    coordinator = await _coordinator(hass, _yaml(60))
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    _write_config(hass, _yaml(365))
    coordinator = await _start(hass, coordinator, 365)
    assert _issue(hass) is None
    _write_config(hass, PACKAGES_YAML + config)
    running = 60 if config else 10
    coordinator = await _start(hass, coordinator, running)
    expected = {"days": {"wanted": 365, "running": running}}
    assert coordinator.recorder_settings.status()["not_taken_over"] == expected
    assert _issue(hass) is not None
    if config:
        # a second restart the same day does not make it right
        coordinator = await _start(hass, coordinator, running)
        assert coordinator.recorder_settings.status()["not_taken_over"] == expected
        assert _issue(hass) is not None
    else:
        # without a line of the user's own the package file carries the number again
        assert _block(hass)["purge_keep_days"] == 365
        coordinator = await _start(hass, coordinator, 365)
        assert coordinator.recorder_settings.status()["not_taken_over"] is None
        assert _issue(hass) is None
    # nobody needs the higher number any more: nothing to say
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "default"})
    assert coordinator.recorder_settings.status()["not_taken_over"] is None


async def test_a_lower_number_nobody_misses_is_no_warning(hass: HomeAssistant) -> None:
    """The user's own line went from 60 to 10, and a longer time is chosen only afterwards."""
    coordinator = await _coordinator(hass, _yaml(60))
    get_instance(hass).keep_days = 60
    coordinator = await _start(hass, coordinator, 60)
    _write_config(hass, _yaml(10))
    coordinator = await _start(hass, coordinator, 10)
    assert coordinator.store.data.ran_with == 10
    await coordinator.retention.async_apply_recorder_changes(retention={"sensor.keep": "365"})
    assert coordinator.recorder_settings.status()["not_taken_over"] is None
