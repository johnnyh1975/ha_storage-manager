"""Helpers several test files use."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import Any
from unittest.mock import patch

from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_add_external_statistics
from homeassistant.core import HomeAssistant
from homeassistant.helpers.recorder import session_scope
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.file import WriteError
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from sqlalchemy import text

from custom_components.storage_manager import (
    advisor,
    database,
    repack,
    undo,
)


async def _ws(client, payload, _ids=[0]):  # noqa: B006 - simple counter
    _ids[0] += 1
    await client.send_json({"id": _ids[0], **payload})
    while True:
        msg = await client.receive_json()
        if msg.get("id") == _ids[0] and msg["type"] == "result":
            return msg


@contextmanager
def full_disk(after: int = 0) -> Iterator[list[str]]:
    """Saving our files fails as from Home Assistant 2027.1 on, whichever version runs here.

    ``after``: so many saves still go through. Yields the keys of those that failed.
    """
    real, failed, left = Store.async_save, [], [after]

    async def save(self: Store[Any], data: Any) -> None:
        if not self.key.startswith("storage_manager"):
            return await real(self, data)
        if left[0] > 0:
            left[0] -= 1
            return await real(self, data)
        failed.append(self.key)
        raise WriteError("No space left on device")

    with patch.object(Store, "async_save", save):
        yield failed


async def _seed(hass: HomeAssistant) -> None:
    for i in range(60):
        hass.states.async_set("sensor.kitchen_rssi", str(-60 - i % 5), {"big": "y" * 300, "n": i})
    hass.states.async_set("sensor.calm", "1")
    await async_wait_recording_done(hass)


MB = 1024 * 1024


def _facts(entity_id: str, **kwargs: Any) -> advisor.EntityFacts:
    base: dict[str, Any] = {
        "entity_id": entity_id,
        "rows": 10_000,
        "rows_24h": 1000,
        "attr_len": 0,
        "state_len": 10,
        "est_state_bytes": 50 * MB,
        "est_bytes": 50 * MB,
        "stat_rows": 0,
        "est_attr_bytes": 0,
        "state_class": None,
        "device_class": None,
        "entity_category": None,
        "current": "default",
    }
    base.update(kwargs)
    return advisor.EntityFacts(**base)


def _event_rows(hass: HomeAssistant, event_type: str) -> int:
    with session_scope(hass=hass, read_only=True) as session:
        return int(
            session.execute(
                text(
                    "SELECT COUNT(*) FROM events e JOIN event_types t "
                    "ON t.event_type_id = e.event_type_id WHERE t.event_type = :t"
                ),
                {"t": event_type},
            ).scalar()
        )


Q_STATES = (
    "SELECT s.state, s.last_updated_ts, a.shared_attrs FROM states s "
    "JOIN states_meta m ON m.metadata_id = s.metadata_id "
    "LEFT JOIN state_attributes a ON a.attributes_id = s.attributes_id "
    "WHERE m.entity_id = :e ORDER BY s.last_updated_ts"
)


Q_STATS = (
    "SELECT s.start_ts, s.sum, s.state FROM statistics s "
    "JOIN statistics_meta m ON m.id = s.metadata_id "
    "WHERE m.statistic_id = :e ORDER BY s.start_ts"
)


Q_EVENTS = (
    "SELECT e.time_fired_ts, d.shared_data FROM events e "
    "JOIN event_types t ON t.event_type_id = e.event_type_id "
    "LEFT JOIN event_data d ON d.data_id = e.data_id "
    "WHERE t.event_type = :e ORDER BY e.time_fired_ts"
)


async def _query(hass: HomeAssistant, sql: str, key: str) -> list[tuple]:
    return await database.async_read(
        hass, lambda s: [tuple(r) for r in s.execute(text(sql), {"e": key})]
    )


async def _seed_undo(hass: HomeAssistant) -> None:
    for value in ("1", "2", "3"):
        hass.states.async_set("sensor.gone", value, {"unit_of_measurement": "W", "v": value})
    hass.states.async_set("sensor.keep", "9")
    for n in range(3):
        hass.bus.async_fire("noisy_event", {"n": n})
    start = dt_util.utcnow().replace(minute=0, second=0, microsecond=0) - timedelta(days=3)
    metadata = {
        "has_mean": False,
        "mean_type": StatisticMeanType.NONE,
        "has_sum": True,
        "name": "Import",
        "source": "demo",
        "statistic_id": "demo:import",
        "unit_of_measurement": "kWh",
        "unit_class": "energy",
    }
    rows = [
        {"start": start + timedelta(hours=h), "sum": float(h), "state": float(h)} for h in range(4)
    ]
    async_add_external_statistics(hass, metadata, rows)
    await async_wait_recording_done(hass)


async def _snapshot(hass: HomeAssistant) -> tuple:
    return (
        await _query(hass, Q_STATES, "sensor.gone"),
        await _query(hass, Q_STATS, "demo:import"),
        await _query(hass, Q_EVENTS, "noisy_event"),
    )


async def _delete(hass: HomeAssistant) -> None:
    await database.async_purge_entities(hass, ["sensor.gone"], 0)
    await database.async_clear_statistics(hass, ["demo:import"])
    await database.async_delete_events(hass, ["noisy_event"])
    await database.async_wait_idle(hass)
    await async_wait_recording_done(hass)


async def _restore(hass: HomeAssistant, path) -> dict:
    result: dict = {}

    def job(instance) -> None:
        result.update(database.run_write(instance, lambda s: undo.restore(s, path)))
        undo.reset_caches(instance)

    assert await repack.async_run_on_recorder(hass, job)
    await async_wait_recording_done(hass)
    return result
