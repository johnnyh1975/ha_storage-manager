"""The recorded answers the panel tests replay have the fields the backend sends today.

The panel tests run without Home Assistant, on ``frontend/test/fixtures/ws.json``.
A field that is new, renamed or gone in the backend must show up there, or
those tests check a panel that no longer exists. Values may differ, fields not.

After a change on purpose: ``UPDATE_PANEL_FIXTURES=1 pytest tests/test_panel_fixtures.py``
adds the missing fields with the values of this small instance. Look at them
and make them fit the example data. A field that is gone is taken out by hand.
"""

from __future__ import annotations

from collections.abc import Iterator
import json
import os
from pathlib import Path
import time
from typing import Any

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.storage_manager.const import DOMAIN

from .conftest import setup_entry

FIXTURES = Path(__file__).parent.parent / "frontend" / "test" / "fixtures" / "ws.json"

# keys that are names (an entity, a domain, a table, a tier, a setting), not fields
NAMES = {
    "entities.rows[].frees",
    "entities.yaml_filters",
    "overview.data.recorder.locked_settings",
    "overview.data.recorder.settings",
    "overview.data.recorder.yaml_filters",
    "entities.integration_names",
    "entities.table_sizes",
    "health.database.checks[].values.types",
    # each entry of the log has its own
    "overview.history[].details",
    "undo_preview.retention",
}
# fields the backend sends in some situations only, which this instance is not in
SOMETIMES = {
    # only on some recommendations
    "entities.rows[].advice.conflict",
    "entities.rows[].advice.group",
    "entities.rows[].advice.group_member",
    "entity_detail.advice.group",
    "entity_detail.advice.group_member",
    # the growth needs measurements of several days
    "health.database.checks[].values.before_per_day",
    "health.database.checks[].values.bytes",
    "health.database.checks[].values.per_day",
}


def _missing(have: Any, want: Any, path: str) -> Iterator[tuple[dict[str, Any], str, str, Any]]:
    """Fields of ``want`` that an object at the same place in ``have`` lacks."""
    if path[1:] in NAMES:
        return
    if isinstance(have, dict) and isinstance(want, dict):
        for key, value in want.items():
            if key in have:
                yield from _missing(have[key], value, f"{path}.{key}")
            else:
                yield have, key, f"{path}.{key}", value
    elif isinstance(have, list) and isinstance(want, list):
        for one in have:
            for other in want:
                if _alike(one, other):
                    yield from _missing(one, other, f"{path}[]")


def _alike(one: Any, other: Any) -> bool:
    """Checks, recommendations and log entries differ by kind: compare like with like."""
    if not isinstance(one, dict) or not isinstance(other, dict):
        return False
    return all(one.get(kind) == other.get(kind) for kind in ("key", "id", "action"))


async def _record(hass: HomeAssistant, hass_ws_client: Any) -> dict[str, Any]:
    """The same commands as scripts/capture_panel_fixtures.py, on a small instance."""
    old = Path(hass.config.config_dir) / "home-assistant.log.1"
    old.write_text("x" * 2000, encoding="utf-8")
    for value in range(30):
        hass.states.async_set(
            "sensor.big",
            str(value),
            {
                "unit_of_measurement": "W",
                "device_class": "power",
                "state_class": "measurement",
                "blob": "x" * 500 + str(value),
            },
        )
        hass.states.async_set("sensor.gone", str(value))
    hass.bus.async_fire("demo_noise", {"a": 1})
    await async_wait_recording_done(hass)
    hass.states.async_remove("sensor.gone")
    coordinator = (await setup_entry(hass)).runtime_data
    await coordinator.async_run_analysis()
    await hass.async_block_till_done(wait_background_tasks=True)
    client = await hass_ws_client(hass)

    async def call(command: str, **fields: Any) -> Any:
        await client.send_json_auto_id({"type": f"{DOMAIN}/{command}", **fields})
        answer = await client.receive_json()
        assert answer["success"], (command, answer)
        return answer["result"]

    out = {
        command: await call(command)
        for command in (
            "overview",
            "entities",
            "backups",
            "health",
            "dead_entities",
            "unused_statistics",
            "kind_rules",
            "statistics_retention",
            "folder_roots",
            "outlook",
        )
    }
    big = {"entity_id": "sensor.big"}
    now = time.time()
    out["entity_detail"] = await call("entity_detail", **big)
    out["raw_rows"] = await call("raw_rows", **big, kind="states", limit=5)
    out["writers"] = await call("writers", start=now - 86400, end=now + 5)
    out["retention_whatif"] = await call("retention_whatif", days=[3, 30])
    out["statistics_age_plan"] = await call("statistics_age_plan", stats_months=12)
    out["preview"] = await call("preview", targets=["files", "orphans", "statistics"])
    out["apply_preview"] = await call("apply_preview", retention={"sensor.big": "drop"})
    out["folder_scan"] = await call("folder_scan", root=out["folder_roots"]["roots"][0]["path"])
    # an entry with an Undo, and what the Undo would bring back
    await call("apply", retention={"sensor.big": "drop"}, purge_now=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    history = (await call("overview"))["history"]
    out["overview"]["history"] = history
    undo = next(h["details"]["undo"]["id"] for h in history if h["details"].get("undo"))
    out["undo_preview"] = await call("undo_preview", undo_id=undo)
    return out


# the example data was recorded on SQLite; a server database has other fields in places
@pytest.mark.sqlite_only
@pytest.mark.usefixtures("prepared_hass")
async def test_the_panel_tests_replay_what_the_backend_sends(
    hass: HomeAssistant, hass_ws_client: Any
) -> None:
    """No field is missing in the recorded answers, and none is left that is gone."""
    sent = await _record(hass, hass_ws_client)
    recorded = json.loads(FIXTURES.read_text(encoding="utf-8"))
    if os.environ.get("UPDATE_PANEL_FIXTURES"):
        for place, key, _path, value in list(_missing(recorded, sent, "")):
            place.setdefault(key, value)
        text = json.dumps(recorded, indent=1, sort_keys=True, ensure_ascii=False)
        FIXTURES.write_text(text + "\n", encoding="utf-8")
    missing = {path[1:] for _, _, path, _ in _missing(recorded, sent, "")}
    assert sorted(missing) == [], (
        "The backend sends fields the panel tests do not know. Add them with "
        "UPDATE_PANEL_FIXTURES=1 pytest tests/test_panel_fixtures.py and check the values."
    )
    gone = {path[1:] for _, _, path, _ in _missing(sent, recorded, "")} - SOMETIMES
    assert sorted(gone) == [], "The panel tests replay fields the backend no longer sends."
