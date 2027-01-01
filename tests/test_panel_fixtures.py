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
from unittest.mock import patch

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.storage_manager import influx_archive, influx_pick, influx_refused
from custom_components.storage_manager.const import DOMAIN

from .conftest import setup_entry
from .fake_influx import FakeInflux
from .test_influx_archive import DAY, DOOR, POWER, _on, _short, c, server  # noqa: F401
from .test_influx_archive import _record as _states

FIXTURES = Path(__file__).parent.parent / "frontend" / "test" / "fixtures" / "ws.json"
# the lists of InfluxDB are built in harness.mjs; only their fields are recorded
FIELDS = FIXTURES.with_name("influx_fields.json")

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


def _fields(found: Any) -> Any:
    """Which fields there are, without the values: what a list holds counts together."""
    if isinstance(found, dict):
        return {key: _fields(value) for key, value in sorted(found.items())}
    if isinstance(found, list):
        both: dict[str, Any] = {}
        for one in found:
            if isinstance(one, dict):
                both |= _fields(one)
        return [both] if both else []
    return None


@pytest.mark.usefixtures("socket_enabled", "prepared_hass")
async def test_what_influxdb_shows_is_what_the_panel_tests_replay(
    hass: HomeAssistant,
    server: FakeInflux,  # noqa: F811
    c: Any,  # noqa: F811
) -> None:
    """The names of the fields of both lists; the replay in harness.mjs has no others."""
    archive = c.influx.archive
    c.store.data.retention["sensor.long"] = "400"
    for name, state in (("sensor.long", "1"), ("sensor.out", "2")):
        await _states(hass, name, {9: state, 1: "5"})
    c.store.data.excluded = ["sensor.out"]
    c.influx.archive._data["keep"] = 365  # noqa: SLF001
    await _on(hass, c, POWER, DOOR, final=True)
    preview = await _short(hass, c)
    await c.async_run_analysis()
    server.refuses.add("value=")
    archive._on[POWER].update({"problem": "refused", "before": "1"})  # noqa: SLF001
    with (
        patch.object(influx_archive, "WORTH_BYTES", 0),
        patch.object(archive, "_async_loses", return_value={POWER: {"days": 1, "bytes": 5}}),
        patch.object(archive, "_fits", return_value=(3, "dashboard")),
    ):
        listed = await c.influx.archive.async_list(3)
    sent = await c.influx.pick.async_list()
    found = {
        "influx_archive": _fields({**listed, "rows": list(listed["rows"].values())}),
        "influx_archive_shorten": sorted(preview),
        "influx_entities": sorted(sent),
        "influx_refused": sorted(influx_refused.Status.__annotations__),
        "influx_refused_row": sorted(influx_refused.Row.__annotations__),
        "influx_entities_row": sorted(influx_pick.Row.__annotations__),
    }
    assert {key for row in sent["rows"] for key in row} <= {*found["influx_entities_row"]}
    recorded = json.loads(FIELDS.read_text(encoding="utf-8")) if FIELDS.exists() else None
    if os.environ.get("UPDATE_PANEL_FIXTURES"):
        FIELDS.write_text(json.dumps(found, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        recorded = found
    assert found == recorded, "UPDATE_PANEL_FIXTURES=1 pytest tests/test_panel_fixtures.py"
