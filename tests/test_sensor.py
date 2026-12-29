"""Every sensor from what the coordinator collects to the state people see.

The disk, files, backups, the analysis and the samples are set; the expected
values are worked out by hand from them, not read from a run. How each of them
is read is tested with its module (test_disk, test_backups, test_database ...).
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


def _state(hass: HomeAssistant, key: str) -> State:
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{DOMAIN}_{key}")
    assert entity_id is not None, key
    state = hass.states.get(entity_id)
    assert state is not None, key
    return state


async def _states(hass: HomeAssistant) -> dict[str, State]:
    """The sensors by key, after a refresh with every source set."""
    # one backup is kept; 2 is stored elsewhere too and may go here, 3 has no other copy
    stored = {
        b.backup_id: b
        for b in (
            _backup(1, "hassio.local", "cloud.cloud"),
            _backup(2, "hassio.local", "cloud.cloud"),
            _backup(3, "hassio.local"),
            # not on this device: no part of the local ones
            _backup(4, "cloud.cloud"),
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
                # 2 MB of it are long-term statistics
                "est_bytes": 6 * MB,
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
    return {description.key: _state(hass, description.key) for description in SENSORS}


# key -> state, unit, state class, device class, the other attributes
EXPECTED: dict[str, tuple[float, str | None, str | None, str | None, dict[str, Any]]] = {
    "disk_free": (
        40,
        "GB",
        "measurement",
        "data_size",
        {"total_bytes": 100 * GB, "used_bytes": 60 * GB},
    ),
    "disk_used_percent": (60, "%", "measurement", None, {}),
    # 40 GB free, 2 GB more a day
    "days_until_full": (20, "d", None, "duration", {}),
    "growth_per_day": (2000, "MB", "measurement", "data_size", {}),
    "database_size": (
        512,
        "MB",
        "measurement",
        "data_size",
        {"dialect": "sqlite", "keep_days": 10, "orphan_entities": 1},
    ),
    "local_backups_size": (
        6,
        "GB",
        "measurement",
        "data_size",
        {"local_backups": 3, "only_local": 1},
    ),
    "reclaimable": (
        2.072,
        "GB",
        "measurement",
        "data_size",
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
        "measurement",
        None,
        {"recommendations": ["backups", "files", "orphans", "repack", "unused_attributes"]},
    ),
    # an Undo takes space again: "total_increasing" would read that as a new meter
    "freed_total": (7, "GB", "total", "data_size", {}),
}


async def test_every_sensor_shows_what_its_source_says(hass: HomeAssistant) -> None:
    """State, unit and attributes of all sensors; a new one needs its line in EXPECTED."""
    states = await _states(hass)
    assert set(states) == set(EXPECTED)
    for key, (value, unit, state_class, device_class, attributes) in EXPECTED.items():
        state = states[key]
        assert float(state.state) == pytest.approx(value, rel=1e-3), key
        shown = dict(state.attributes)
        for name in ("friendly_name", "icon"):
            shown.pop(name, None)
        assert shown.pop("unit_of_measurement", None) == unit, key
        assert shown.pop("state_class", None) == state_class, key
        assert shown.pop("device_class", None) == device_class, key
        if "recommendations" in shown:
            shown["recommendations"] = sorted(shown["recommendations"])
        assert shown == attributes, key


async def test_unknown_is_not_zero(hass: HomeAssistant) -> None:
    """No backups to read, no analysis and one sample only: unknown, never 0."""
    coordinator = (await setup_entry(hass)).runtime_data
    coordinator.store.data.analysis = None
    coordinator.store.data.samples = []
    coordinator.invalidate("backups")
    with (
        patch.object(backups, "backup_manager", return_value=None),
        patch.object(database, "sqlite_path", return_value=None),
        patch.object(coordinator, "async_schedule_analysis"),
    ):
        await coordinator.async_refresh()
        await hass.async_block_till_done()
    for key in ("days_until_full", "growth_per_day", "database_size", "local_backups_size"):
        assert _state(hass, key).state == "unknown", key


async def test_a_refresh_notes_the_disk_for_the_forecast(hass: HomeAssistant) -> None:
    """The growth is worked out from these samples: time, used, total."""
    coordinator = (await setup_entry(hass)).runtime_data
    coordinator.store.data.samples = []
    coordinator._last_sample = 0.0
    usage = {"total": 100 * GB, "used": 60 * GB, "free": 35 * GB}
    with patch.object(disk, "local_disk_usage", return_value=usage):
        await coordinator.async_refresh()
    (sample,) = coordinator.store.data.samples
    assert sample[0] == pytest.approx(time.time(), abs=60)
    assert sample[1:] == [60 * GB, 100 * GB]
