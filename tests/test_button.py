"""Every button starts its own work and no other."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest

from custom_components.storage_manager.const import DOMAIN

from .conftest import setup_entry

pytestmark = pytest.mark.usefixtures("prepared_hass")


async def test_every_button_does_its_own_work(hass: HomeAssistant) -> None:
    """Safe cleanup takes the safe targets only; the analysis cleans nothing."""
    coordinator = (await setup_entry(hass)).runtime_data
    for key, cleans, analyses in (
        ("safe_cleanup", ["files"], 0),
        ("analyze_database", None, 1),
        ("repack_database", ["repack"], 0),
    ):
        entity_id = er.async_get(hass).async_get_entity_id("button", DOMAIN, f"{DOMAIN}_{key}")
        with (
            patch.object(coordinator.safety, "safe_targets", return_value=["files"]),
            patch.object(coordinator.cleanup, "async_clean", AsyncMock()) as clean,
            patch.object(coordinator, "async_run_analysis", AsyncMock()) as analysis,
        ):
            await hass.services.async_call(
                "button", "press", {"entity_id": entity_id}, blocking=True
            )
        assert [c.args[0] for c in clean.await_args_list] == ([cleans] if cleans else []), key
        assert analysis.await_count == analyses, key
