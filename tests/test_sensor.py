"""Every sensor from its source to the state people see.

The sources are set (disk, files, backups, the analysis, the samples); the
expected values are worked out by hand from them, not read from a run.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest

from custom_components.storage_manager import backups, database, disk
from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.sensor import SENSORS

from .conftest import setup_entry

pytestmark = pytest.mark.usefixtures("prepared_hass")

MB = 10**6
GB = 10**9
DAY = 86400


def _backup(number: int, *places: str) -> SimpleNamespace:
    return SimpleNamespace(
        backup_id=f"b{number}",
        name=f"Backup {number}",
        date=(dt_util.utcnow() - timedelta(days=number)).isoformat(),
        agents={place: SimpleNamespace(size=number * GB) for place in places},
        with_automatic_settings=True,
        homeassistant_included=True,
        database_included=True,
        extra_metadata={},
    )


async def _states(hass: HomeAssistant) -> dict[str, State]:
    """The sensors by key, after a refresh with every source set."""
    # one backup is kept; 2 is stored elsewhere too and may go here, 3 has no other copy
    stored = {
        b.backup_id: b
        for b in (
            _backup(1, "hassio.local", "cloud.cloud"),
            _backup(2, "hassio.local", "cloud.cloud"),
            _backup(3, "hassio.local"),
        )
    }
    manager = SimpleNamespace(
        async_get_backups=AsyncMock(return_value=(stored, {})), local_backup_agents={}
    )
    # the speech cache: made again by itself, so it counts as reclaimable
    cache = Path(hass.config.config_dir) / "tts"
    cache.mkdir()
    (cache / "hello.mp3").write_bytes(b"x" * 5 * MB)

    entry = await setup_entry(
        hass, {"backup_rotation": True, "keep_daily": 1, "keep_weekly": 0, "keep_monthly": 0}
    )
    coordinator = entry.runtime_data
    now = time.time()
    data = coordinator.store.data
    # 2 GB more each day, up to the 60 GB of today
    data.samples = [[now - d * DAY, (60 - 2 * d) * GB, 100 * GB] for d in (4, 3, 2, 1, 0)]
    data.freed_total = 7 * GB
    data.analysis = {
        "generated_at": now,
        "dialect": "sqlite",
        "entities": {
            "sensor.gone": {
                "rows": 10,
                "rows_24h": 0,
                "est_state_bytes": 4 * MB,
                "est_bytes": 4 * MB,
            }
        },
        "statistics": {},
        "table_sizes": {"states": 500 * MB, "events": 12 * MB},
        "freelist_bytes": 60 * MB,
        "totals": {"loose_attribute_bytes": 3 * MB, "loose_attribute_rows": 9},
    }
    for source in ("backups", "files"):
        coordinator.invalidate(source)
    with (
        patch.object(
            disk,
            "local_disk_usage",
            return_value={"total": 100 * GB, "used": 60 * GB, "free": 40 * GB},
        ),
        patch.object(backups, "backup_manager", return_value=manager),
        # as with a database server: the size comes from the analysis, on every engine
        patch.object(database, "sqlite_path", return_value=None),
        patch.object(coordinator, "async_schedule_analysis"),
    ):
        await coordinator.async_refresh()
        await hass.async_block_till_done()
    assert coordinator.last_update_success
    registry = er.async_get(hass)
    found = {}
    for description in SENSORS:
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{DOMAIN}_{description.key}")
        assert entity_id is not None, description.key
        state = hass.states.get(entity_id)
        assert state is not None, description.key
        found[description.key] = state
    return found


# key -> state, unit, attributes (those that are data, not presentation)
EXPECTED: dict[str, tuple[float, str | None, dict[str, Any]]] = {
    "disk_free": (40, "GB", {"total_bytes": 100 * GB, "used_bytes": 60 * GB}),
    "disk_used_percent": (60, "%", {}),
    # 40 GB free, 2 GB more a day
    "days_until_full": (20, "d", {}),
    "growth_per_day": (2000, "MB", {}),
    "database_size": (512, "MB", {"dialect": "sqlite", "keep_days": 10, "orphan_entities": 1}),
    "local_backups_size": (6, "GB", {"local_backups": 3, "only_local": 1}),
    "reclaimable": (
        2.072,
        "GB",
        {
            "backups": 2 * GB,
            "files": 5 * MB,
            "orphans": 4 * MB,
            "unused_attributes": 3 * MB,
            "repack": 60 * MB,
            "complete": True,
        },
    ),
    "open_recommendations": (
        5,
        None,
        {"recommendations": ["backups", "files", "orphans", "unused_attributes", "repack"]},
    ),
    "freed_total": (7, "GB", {}),
}
PRESENTATION = {
    "device_class",
    "friendly_name",
    "icon",
    "state_class",
    "unit_of_measurement",
}


async def test_every_sensor_shows_what_its_source_says(hass: HomeAssistant) -> None:
    """State, unit and attributes of all sensors; a new one needs its line in EXPECTED."""
    states = await _states(hass)
    assert set(states) == set(EXPECTED)
    for key, (value, unit, attributes) in EXPECTED.items():
        state = states[key]
        assert float(state.state) == pytest.approx(value, rel=1e-3), key
        assert state.attributes.get("unit_of_measurement") == unit, key
        shown = {k: v for k, v in state.attributes.items() if k not in PRESENTATION}
        if isinstance(shown.get("recommendations"), list):
            shown["recommendations"] = sorted(shown["recommendations"])
            attributes = {"recommendations": sorted(attributes["recommendations"])}
        assert shown == attributes, key
