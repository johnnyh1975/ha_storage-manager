"""Tests for what differs between Home Assistant versions."""

from __future__ import annotations

from homeassistant.helpers import config_validation as cv
import pytest

from custom_components.storage_manager.compat import vol


def test_validation_is_the_library_home_assistant_uses() -> None:
    """With the other one, what Home Assistant refuses would be an unknown error."""
    with pytest.raises(vol.Invalid):
        cv.boolean("neither yes nor no")
    with pytest.raises(vol.Invalid):
        vol.Schema({vol.Required("on"): cv.boolean})({"on": "neither yes nor no"})
