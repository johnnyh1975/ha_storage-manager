"""The outside interface stays as it is: WebSocket commands, actions, overview fields.

The panel and people's automations rely on these. A change on purpose
updates tests/interface.json with ``UPDATE_INTERFACE=1 pytest tests/test_interface.py``
and says so in the changelog.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
import pytest

from custom_components.storage_manager.compat import vol
from custom_components.storage_manager.const import DOMAIN

from .conftest import setup_entry

pytestmark = pytest.mark.usefixtures("prepared_hass")

SNAPSHOT = Path(__file__).parent / "interface.json"


def _fields(schema: Any) -> dict[str, str]:
    """Field name -> required/optional of a voluptuous schema (top level)."""
    inner = getattr(schema, "schema", schema)
    if not isinstance(inner, dict):
        return {}
    out = {}
    for key in inner:
        name = str(getattr(key, "schema", key))
        if name in ("id", "type"):
            continue
        out[name] = "required" if isinstance(key, vol.Required) else "optional"
    return dict(sorted(out.items()))


async def _interface(hass: HomeAssistant, hass_ws_client) -> dict[str, Any]:
    entry = await setup_entry(hass)
    commands = {
        command: _fields(schema)
        for command, (_handler, schema) in hass.data["websocket_api"].items()
        if command.startswith(f"{DOMAIN}/")
    }
    services = {
        name: _fields(service.schema)
        for name, service in hass.services.async_services_for_domain(DOMAIN).items()
    }
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/overview"})
    overview = (await client.receive_json())["result"]
    return {
        "websocket": dict(sorted(commands.items())),
        "actions": dict(sorted(services.items())),
        "overview": sorted(overview),
        "coordinator_data": sorted(entry.runtime_data.data),
    }


async def test_interface_unchanged(hass: HomeAssistant, hass_ws_client) -> None:
    """Commands, their fields, actions and overview fields match the snapshot."""
    found = await _interface(hass, hass_ws_client)
    if os.environ.get("UPDATE_INTERFACE"):
        SNAPSHOT.write_text(json.dumps(found, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    expected = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert found == expected, (
        "The outside interface changed. If that is on purpose, run "
        "UPDATE_INTERFACE=1 pytest tests/test_interface.py and note it in the changelog."
    )
