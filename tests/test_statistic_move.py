"""Tests for moving the statistic of a sensor that is gone to its successor."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from functools import cache
from itertools import count
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import (
    async_import_statistics,
    compile_missing_statistics,
    get_short_term_statistics_run_cache,
)
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
    do_adhoc_statistics,
)
from sqlalchemy import text

from custom_components.storage_manager import database, safety, statistic_move, undo
from custom_components.storage_manager.const import CARRY_TS, DOMAIN
from custom_components.storage_manager.recorder_tasks import async_run_on_recorder

from .conftest import setup_entry
from .helpers import _ws, full_disk

pytestmark = pytest.mark.usefixtures("prepared_hass")

OLD = "sensor.old_meter"
NEW = "sensor.new_meter"


def _meta(statistic_id: str, unit: str = "kWh", *, has_sum: bool = True) -> dict:
    return {
        "has_mean": not has_sum,
        "mean_type": StatisticMeanType.NONE if has_sum else StatisticMeanType.ARITHMETIC,
        "has_sum": has_sum,
        "name": None,
        "source": "recorder",
        "statistic_id": statistic_id,
        "unit_of_measurement": unit,
        "unit_class": "energy" if unit in ("kWh", "Wh") else None,
    }


@cache
def _hour0() -> datetime:
    """Five days ago; the same for the whole run, also when the hour changes within a test."""
    return dt_util.utcnow().replace(minute=0, second=0, microsecond=0) - timedelta(days=5)


def _period() -> datetime:
    """The current 5-minute period, for an ad hoc statistics run."""
    now = dt_util.utcnow()
    return now.replace(minute=now.minute // 5 * 5, second=0, microsecond=0)


async def _import(hass: HomeAssistant, statistic_id: str, hours: range, base: float, **kw) -> None:
    """Hourly rows from five days ago on, a sum (or a mean) per hour."""
    start = _hour0()
    has_sum = kw.get("has_sum", True)
    rows = [
        {"start": start + timedelta(hours=h), "sum": base + n, "state": base + n}
        if has_sum
        else {"start": start + timedelta(hours=h), "mean": 1.0, "min": 0.0, "max": 2.0}
        for n, h in enumerate(hours)
    ]
    async_import_statistics(hass, _meta(statistic_id, kw.get("unit", "kWh"), has_sum=has_sum), rows)
    await async_wait_recording_done(hass)


async def _sql(hass: HomeAssistant, sql: str, params: dict | None = None) -> None:
    def job(instance: Any) -> None:
        database.run_write(instance, lambda s: s.execute(text(sql), params or {}))

    assert await async_run_on_recorder(hass, job)


async def _short(hass: HomeAssistant, statistic_id: str, rows: list[tuple[float, float]]) -> None:
    """5-minute rows (start, sum) for a statistic that exists."""
    for start, value in rows:
        await _sql(
            hass,
            "INSERT INTO statistics_short_term (created_ts, metadata_id, start_ts, state, sum) "
            "SELECT :c, id, :s, :v, :v FROM statistics_meta WHERE statistic_id = :sid",
            {"c": start, "s": start, "v": value, "sid": statistic_id},
        )


async def _rows(hass: HomeAssistant, statistic_id: str, table: str = "statistics") -> list:
    def job(session):
        return [
            (float(r[0]), r[1])
            for r in session.execute(
                text(
                    f"SELECT s.start_ts, s.sum FROM {table} s JOIN statistics_meta m "
                    "ON m.id = s.metadata_id WHERE m.statistic_id = :sid ORDER BY s.start_ts"
                ),
                {"sid": statistic_id},
            )
        ]

    return await database.async_read(hass, job)


def _sums(rows: list) -> list:
    return [s for _, s in rows]


def _sensor(
    hass: HomeAssistant, value: str = "1", unit: str = "kWh", cls: str = "total_increasing"
) -> None:
    hass.states.async_set(NEW, value, {"state_class": cls, "unit_of_measurement": unit})


async def test_successors_same_unit_and_kind_most_similar_first(hass: HomeAssistant) -> None:
    """Sensors of the same unit and kind (meter or average), the most similar name first."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(3), 100.0)
    _sensor(hass)
    for entity_id, value, cls, unit in (
        ("sensor.zzz", "4", "total", "kWh"),
        ("sensor.avg", "1", "measurement", "kWh"),
        ("sensor.watts", "1", "measurement", "W"),
        ("sensor.text", "on", "total", "kWh"),
    ):
        hass.states.async_set(entity_id, value, {"state_class": cls, "unit_of_measurement": unit})
    hass.states.async_set("sensor.plain", "1", {"unit_of_measurement": "kWh"})
    found = await coordinator.statistic_move.async_successors(OLD)
    assert found["unit"] == "kWh"
    assert [i["entity_id"] for i in found["items"]] == [NEW, "sensor.zzz"]
    with pytest.raises(HomeAssistantError, match="move_missing"):
        await coordinator.statistic_move.async_successors("sensor.nothing")


async def test_rename_runs_the_meter_on_and_undo_gives_it_back(hass: HomeAssistant) -> None:
    """No statistic of its own: renamed; the next compile continues the old total."""
    await async_setup_component(hass, "sensor", {})
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(4), 10.0)
    new_entry = er.async_get(hass).async_get_or_create(
        "sensor", "test", "new", suggested_object_id="new_meter"
    )
    _sensor(hass, "1")
    coordinator.statistics_age.set_forever(OLD, True)
    preview = await coordinator.statistic_move.async_move(OLD, NEW, dry_run=True)
    assert preview["mode"] == "rename" and preview["blocked"] is None
    assert preview["old"]["rows"] == 4
    assert preview["continuity"]["sum"] == 13.0 and preview["continuity"]["state"] == 1.0
    result = await coordinator.statistic_move.async_move(
        OLD, NEW, expect={"mode": "rename", "adjustment": 0}
    )
    await async_wait_recording_done(hass)
    assert result["done"] is True
    # "keep forever" goes along
    assert coordinator.store.data.stats_forever == sorted([OLD, NEW])
    # and a rename of the new one is found later, also when it comes while not loaded
    assert coordinator.store.data.entity_refs == {NEW: new_entry.id}
    assert _sums(await _rows(hass, NEW)) == [10.0, 11.0, 12.0, 13.0]
    assert await _rows(hass, OLD) == []
    logged = coordinator.store.data.history[-1]
    assert logged["action"] == "statistic_moved"
    assert logged["details"]["moved"]["mode"] == "rename"

    # the meter reads 3 now: the next 5-minute run adds 2 to the old total, no drop
    _sensor(hass, "3")
    await async_wait_recording_done(hass)
    do_adhoc_statistics(hass, start=_period())
    await async_wait_recording_done(hass)
    assert _sums(await _rows(hass, NEW, "statistics_short_term"))[-1] == pytest.approx(15.0)

    undo_id = result["undo"]["id"]
    preview = await coordinator.undo.async_preview(undo_id)
    assert preview["moved"] == {"statistic_id": OLD, "target": NEW, "mode": "rename"}
    back = await coordinator.undo.async_undo(undo_id)
    await async_wait_recording_done(hass)
    assert back["added"]["statistics"] == 4
    assert _sums(await _rows(hass, OLD)) == [10.0, 11.0, 12.0, 13.0]
    # the added row is gone; what the successor compiled since stays its own, without the
    # old total it carried on (else the energy dashboard shows the whole old total as use)
    assert _sums(await _rows(hass, NEW, "statistics_short_term")) == [pytest.approx(2.0)]
    # the recorder's cache of newest rows was refreshed: the next run works for everyone
    _sensor(hass, "4")
    await async_wait_recording_done(hass)
    do_adhoc_statistics(hass, start=_period() + timedelta(minutes=5))
    await async_wait_recording_done(hass)
    assert _sums(await _rows(hass, NEW, "statistics_short_term"))[-1] == pytest.approx(3.0)


async def test_merge_into_hours_without_5_minute_rows_carries_the_raised_total(
    hass: HomeAssistant,
) -> None:
    """A successor with hours of its own but no 5-minute rows: the sum runs on, no drop."""
    await async_setup_component(hass, "sensor", {})
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(0, 3), 500.0)
    await _import(hass, NEW, range(5, 8), 50.0)
    _sensor(hass, "1")
    preview = await coordinator.statistic_move.async_move(OLD, NEW, dry_run=True)
    assert preview["adjustment"] == 502.0
    assert preview["continuity"]["sum"] == 554.0
    await coordinator.statistic_move.async_move(OLD, NEW)
    await async_wait_recording_done(hass)
    assert _sums(await _rows(hass, NEW))[-1] == 554.0
    _sensor(hass, "3")
    await async_wait_recording_done(hass)
    do_adhoc_statistics(hass, start=_period())
    await async_wait_recording_done(hass)
    assert _sums(await _rows(hass, NEW, "statistics_short_term"))[-1] == pytest.approx(556.0)


async def test_merge_raises_the_new_sums_by_the_newest_old_total(hass: HomeAssistant) -> None:
    """The old hours go in front; 5-minute rows count when they are newer than the hours."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(0, 3), 500.0)
    await _import(hass, NEW, range(5, 8), 0.0)
    # the old meter's last hour was not compiled when it went: 5-minute rows up to 508
    base = _hour0().timestamp()
    await _short(hass, OLD, [(base + 3 * 3600 + 300 * i, 503.0 + i) for i in range(6)])
    await _short(hass, NEW, [(base + 5 * 3600 + 300 * i, float(i)) for i in range(2)])
    _sensor(hass)
    preview = await coordinator.statistic_move.async_move(OLD, NEW, dry_run=True)
    assert preview["mode"] == "merge" and preview["blocked"] is None
    assert preview["adjustment"] == 508.0
    assert preview["continuity"] is None
    result = await coordinator.statistic_move.async_move(OLD, NEW)
    await async_wait_recording_done(hass)
    assert _sums(await _rows(hass, NEW)) == [500.0, 501.0, 502.0, 508.0, 509.0, 510.0]
    assert _sums(await _rows(hass, NEW, "statistics_short_term"))[-2:] == [508.0, 509.0]

    back = await coordinator.undo.async_undo(result["undo"]["id"])
    await async_wait_recording_done(hass)
    assert back["added"]["statistics"] == 3
    assert back["added"]["statistics_short_term"] == 6
    assert _sums(await _rows(hass, OLD)) == [500.0, 501.0, 502.0]
    assert _sums(await _rows(hass, NEW)) == [0.0, 1.0, 2.0]
    history = coordinator.store.data.history
    moved = next(h for h in history if h["action"] == "statistic_moved")
    assert moved["details"].get("undone")
    # a second undo of the same entry is refused
    with pytest.raises(HomeAssistantError, match="move_undo_done"):
        await coordinator.statistic_move.async_revert(moved)


@pytest.mark.parametrize("aged", [False, True])
async def test_merge_in_front_of_a_total_carried_on(hass: HomeAssistant, aged: bool) -> None:
    """The successor's first hours were deleted by age: that total is no hour in the way."""
    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    await _import(hass, OLD, range(0, 3), 500.0)
    await _import(hass, NEW, range(5, 8), 100.0)
    await _sql(
        hass,
        "INSERT INTO statistics (created_ts, metadata_id, start_ts, sum) "
        "SELECT :created, id, :carry, 99 FROM statistics_meta WHERE statistic_id = :e",
        {"created": CARRY_TS + 3600, "carry": CARRY_TS, "e": NEW},
    )
    before = await _rows(hass, NEW)
    _sensor(hass)
    preview = await coordinator.statistic_move.async_move(OLD, NEW, dry_run=True)
    assert preview["blocked"] is None and preview["new"]["rows"] == 3
    result = await coordinator.statistic_move.async_move(OLD, NEW)
    await async_wait_recording_done(hass)
    # the first own hour used 1 before, and does now
    assert _sums(await _rows(hass, NEW)) == [500.0, 501.0, 502.0, 503.0, 504.0, 505.0]

    if aged:
        # the old hours are deleted by age before the move is taken back
        def delete(instance: Any) -> None:
            def write(session: Any) -> int:
                query = text("SELECT id FROM statistics_meta WHERE statistic_id = :e")
                metadata_id = session.execute(query, {"e": NEW}).scalar()
                until = _hour0().timestamp() + 4 * 3600
                return database.delete_statistics_chunk(session, [metadata_id], until, 10)

            assert database.run_write(instance, write) == 3

        assert await async_run_on_recorder(hass, delete)
        assert _sums(await _rows(hass, NEW))[0] == 502.0
    await coordinator.undo.async_undo(result["undo"]["id"])
    await async_wait_recording_done(hass)
    assert await _rows(hass, NEW) == before
    assert _sums(await _rows(hass, OLD)) == ([] if aged else [500.0, 501.0, 502.0])


async def test_5_minute_rows_only_leave_a_total_carried_on(hass: HomeAssistant) -> None:
    """No old hour takes its place: it is raised with the hours after it."""
    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    await _import(hass, OLD, range(0, 1), 500.0)
    base = _hour0().timestamp()
    await _short(hass, OLD, [(base, 500.0)])
    await _sql(hass, "DELETE FROM statistics")
    await _import(hass, NEW, range(5, 8), 100.0)
    await _sql(
        hass,
        "INSERT INTO statistics (created_ts, metadata_id, start_ts, sum) "
        "SELECT :created, id, :carry, 99 FROM statistics_meta WHERE statistic_id = :e",
        {"created": CARRY_TS + 3600, "carry": CARRY_TS, "e": NEW},
    )
    before = await _rows(hass, NEW)
    _sensor(hass)
    result = await coordinator.statistic_move.async_move(OLD, NEW)
    await async_wait_recording_done(hass)
    assert _sums(await _rows(hass, NEW)) == [500.0, 501.0, 502.0, 503.0]
    await coordinator.undo.async_undo(result["undo"]["id"])
    await async_wait_recording_done(hass)
    assert await _rows(hass, NEW) == before


async def test_merge_into_a_statistic_without_rows(hass: HomeAssistant) -> None:
    """A successor the recorder knows but without rows: split at now, the meter carried on."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(0, 3), 40.0)
    await _import(hass, NEW, range(0, 1), 0.0)
    await _sql(
        hass,
        "DELETE FROM statistics WHERE metadata_id = "
        "(SELECT id FROM statistics_meta WHERE statistic_id = :n)",
        {"n": NEW},
    )
    _sensor(hass, "7")
    result = await coordinator.statistic_move.async_move(OLD, NEW)
    await async_wait_recording_done(hass)
    assert result["mode"] == "merge" and result["adjustment"] == 0.0
    assert _sums(await _rows(hass, NEW)) == [40.0, 41.0, 42.0]
    assert _sums(await _rows(hass, NEW, "statistics_short_term")) == [42.0]
    await coordinator.undo.async_undo(result["undo"]["id"])
    await async_wait_recording_done(hass)
    assert _sums(await _rows(hass, OLD)) == [40.0, 41.0, 42.0]
    assert await _rows(hass, NEW) == []
    assert await _rows(hass, NEW, "statistics_short_term") == []


async def test_merge_into_a_successor_with_5_minute_rows_only(hass: HomeAssistant) -> None:
    """A successor younger than an hour has 5-minute rows only: they still rise by the old total."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(0, 3), 40.0)
    await _import(hass, NEW, range(0, 1), 0.0)
    await _sql(
        hass,
        "DELETE FROM statistics WHERE metadata_id = "
        "(SELECT id FROM statistics_meta WHERE statistic_id = :n)",
        {"n": NEW},
    )
    base = _hour0().timestamp()
    await _short(hass, NEW, [(base + 5 * 3600 + 300 * i, float(i)) for i in range(3)])
    _sensor(hass)
    preview = await coordinator.statistic_move.async_move(OLD, NEW, dry_run=True)
    assert preview["blocked"] is None
    assert preview["adjustment"] == 42.0
    assert preview["continuity"] is None
    await coordinator.statistic_move.async_move(OLD, NEW)
    await async_wait_recording_done(hass)
    assert _sums(await _rows(hass, NEW, "statistics_short_term")) == [42.0, 43.0, 44.0]


async def test_merge_of_averages_keeps_the_values(hass: HomeAssistant) -> None:
    """Averages have no sum: the hours are only put together, no row is added."""
    entry = await setup_entry(hass, {"targeted_backup": False})
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(0, 2), 0.0, has_sum=False, unit="°C")
    await _import(hass, NEW, range(3, 5), 0.0, has_sum=False, unit="°C")
    _sensor(hass, "20", "°C", "measurement")
    result = await coordinator.statistic_move.async_move(OLD, NEW)
    await async_wait_recording_done(hass)
    assert result["adjustment"] == 0.0 and result["continuity"] is None
    assert len(await _rows(hass, NEW)) == 4
    # without the targeted backup there is no undo file
    assert result["undo"] is None
    assert "undo" not in coordinator.store.data.history[-1]["details"]


@pytest.mark.parametrize(
    ("new", "sensor", "reason"),
    [
        ({"hours": range(1, 4)}, ("1", "kWh", "total_increasing"), "overlap"),
        ({"hours": range(3, 4), "unit": "Wh"}, ("1", "Wh", "total_increasing"), "unit"),
        ({"hours": range(3, 4), "has_sum": False}, ("1", "kWh", "measurement"), "kind"),
        (None, ("1", "Wh", "total_increasing"), "target"),
        (None, ("1", "kWh", "measurement"), "target"),
        (None, ("unknown", "kWh", "total"), "target"),
    ],
)
async def test_blocked(hass: HomeAssistant, new: dict | None, sensor: tuple, reason: str) -> None:
    """Overlapping hours, another unit or kind, a successor that does not fit: nothing written."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(0, 2), 1.0)
    if new is not None:
        await _import(
            hass,
            NEW,
            new["hours"],
            1.0,
            unit=new.get("unit", "kWh"),
            has_sum=new.get("has_sum", True),
        )
    _sensor(hass, *sensor)
    result = await coordinator.statistic_move.async_move(OLD, NEW)
    assert result["blocked"] == reason
    assert "done" not in result
    assert len(await _rows(hass, OLD)) == 2


async def test_a_move_whose_undo_file_fails_is_explained(hass: HomeAssistant) -> None:
    """The Undo file cannot be written and no backup may stand in: blocked, nothing moved.

    Before, the error went up as a raw "undo_failed".
    """
    entry = await setup_entry(hass, {"targeted_backup": True, "backup_before_delete": False})
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(2), 1.0)
    _sensor(hass)
    before = await _rows(hass, OLD)
    with patch.object(undo, "export", side_effect=undo.UndoError("no_space", "")):
        result = await coordinator.statistic_move.async_move(OLD, NEW)
    assert result["blocked"] == "undo_failed"
    assert result["detail"] == "no_space"
    assert await _rows(hass, OLD) == before


async def test_a_failing_cache_reset_after_the_write_keeps_the_move(hass: HomeAssistant) -> None:
    """Written and committed, then a cache reset fails: the move is logged with its Undo.

    Before, the error counted as "nothing written": the Undo file was deleted
    and no entry written, while the move was in the database.
    """
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(2), 1.0)
    _sensor(hass)
    with (
        patch.object(undo, "reset_caches", side_effect=RuntimeError("cache")),
        # the note is replaced by the entry, never cleared on its own before it
        patch.object(coordinator.store, "async_clear_running", AsyncMock()) as cleared,
    ):
        result = await coordinator.statistic_move.async_move(OLD, NEW)
    cleared.assert_not_awaited()
    assert coordinator.store.data.running is None
    assert result["done"]
    last = coordinator.store.data.history[-1]
    assert last["details"]["moved"]["target"] == NEW
    assert last["details"]["undo"]["id"] == result["undo"]["id"]


async def test_hours_go_to_another_statistic_only_with_the_recorder_cache_reachable(
    hass: HomeAssistant,
) -> None:
    """Home Assistant changed its internal cache: no merge, a rename still works.

    Before, the merge was written and only a debug line said the cache was
    stale, so the next 5-minute run could fail for every sensor.
    """
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(2), 1.0)
    await _import(hass, NEW, range(5, 7), 1.0)
    _sensor(hass)
    with patch.object(statistic_move, "cache_api_available", return_value=False):
        result = await coordinator.statistic_move.async_move(OLD, NEW)
    assert result["blocked"] == "unavailable"
    assert statistic_move.cache_api_available()


async def test_a_statistic_written_in_the_last_day_waits(hass: HomeAssistant) -> None:
    """A sensor whose integration did not load yet is not taken for gone."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(0, 2), 1.0)
    await _short(hass, OLD, [(dt_util.utcnow().timestamp() - 3600, 9.0)])
    _sensor(hass)
    assert (await coordinator.statistic_move.async_move(OLD, NEW))["blocked"] == "recent"


async def test_refused(hass: HomeAssistant) -> None:
    """Only a gone sensor's statistic, after the start, as previewed; not twice at once."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(2), 1.0)
    _sensor(hass)
    hass.states.async_set("sensor.alive", "1")
    with pytest.raises(HomeAssistantError, match="move_not_orphan"):
        await coordinator.statistic_move.async_move("sensor.alive", NEW)
    assert (await coordinator.statistic_move.async_move(OLD, OLD))["blocked"] == "same"
    assert (await coordinator.statistic_move.async_move("sensor.nothing", NEW))[
        "blocked"
    ] == "missing"
    changed = await coordinator.statistic_move.async_move(
        OLD, NEW, expect={"mode": "merge", "adjustment": 1}
    )
    assert changed["blocked"] == "changed"
    async with coordinator.lock:
        with pytest.raises(HomeAssistantError, match="Another cleanup"):
            await coordinator.statistic_move.async_move(OLD, NEW)
    with (
        patch.object(coordinator, "async_schema", AsyncMock(return_value={"ok": False})),
        pytest.raises(HomeAssistantError, match="schema_unknown"),
    ):
        await coordinator.statistic_move.async_move(OLD, NEW)
    with patch.object(
        coordinator.safety,
        "async_safety",
        AsyncMock(side_effect=safety.SafetyError("no_space", "9")),
    ):
        result = await coordinator.statistic_move.async_move(OLD, NEW)
    assert result["blocked"] == "no_space"
    energy = statistic_move.usage_mod
    with patch.object(energy, "async_energy_statistics", AsyncMock(return_value={OLD})):
        assert (await coordinator.statistic_move.async_move(OLD, NEW, dry_run=True))[
            "energy"
        ] is True
    with patch.object(energy, "async_energy_statistics", AsyncMock(side_effect=RuntimeError)):
        assert (await coordinator.statistic_move.async_move(OLD, NEW, dry_run=True))[
            "energy"
        ] is False
    assert len(await _rows(hass, OLD)) == 2
    hass.set_state(CoreState.starting)
    try:
        with pytest.raises(HomeAssistantError, match="move_not_ready"):
            await coordinator.statistic_move.async_move(OLD, NEW)
    finally:
        hass.set_state(CoreState.running)


async def test_a_failing_write_keeps_nothing(hass: HomeAssistant) -> None:
    """The panel gets the code the job raised; the undo file of a move that did not happen goes."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(2), 1.0)
    _sensor(hass)
    real_move = statistic_move.move

    def failing(session, *args):
        real_move(session, *args)
        raise HomeAssistantError("move_overlap")

    with patch.object(statistic_move, "move", failing):
        res = await coordinator.statistic_move.async_move(OLD, NEW)
    # a reason the move does not run comes back as blocked, as from the preview
    assert res["blocked"] == "overlap"
    assert len(await _rows(hass, OLD)) == 2
    assert not list(undo.undo_dir(hass.config.config_dir).glob(f"*{undo.SUFFIX}"))

    def broken(session, *args):
        real_move(session, *args)
        raise HomeAssistantError("move_unexpected")

    with patch.object(statistic_move, "move", broken), pytest.raises(HomeAssistantError) as err:
        await coordinator.statistic_move.async_move(OLD, NEW)
    assert str(err.value) == "move_unexpected"
    assert len(await _rows(hass, OLD)) == 2


async def test_a_move_cut_short_keeps_its_undo(hass: HomeAssistant) -> None:
    """Cancelled in the write (Home Assistant stops): the running note and the entry carry the Undo.

    Before, nothing was written to the history: the "moved" entry the revert
    needs was lost, and nothing pointed to the undo file.
    """
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(2), 1.0)
    _sensor(hass)
    notes: list[dict] = []

    async def cancelled(_hass, _job):
        notes.append(dict(coordinator.store.data.running or {}))
        raise asyncio.CancelledError

    with (
        patch.object(statistic_move, "async_run_on_recorder", cancelled),
        pytest.raises(asyncio.CancelledError),
    ):
        await coordinator.statistic_move.async_move(OLD, NEW)
    undo_id = notes[0]["details"]["undo"]["id"]
    last = coordinator.store.data.history[-1]
    assert last["action"] == statistic_move.ACTION
    assert last["details"]["failed"] == "CancelledError"
    assert last["details"]["undo"]["id"] == undo_id
    assert coordinator.store.data.running is None
    assert coordinator.busy is None
    # cut short before anything was written: Undo is not offered as a restore
    with pytest.raises(HomeAssistantError, match="move_interrupted"):
        await coordinator.undo.async_undo(undo_id)


async def test_a_move_written_after_its_caller_was_cut_short_is_undone_by_moving_back(
    hass: HomeAssistant,
) -> None:
    """The recorder commits the queued write although the caller is gone: Undo moves it back.

    Before, the entry had no "moved": Undo restored the file instead, the old
    hours came back next to the moved ones and the successor kept them.
    """
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(2), 1.0)
    await _import(hass, NEW, range(5, 7), 1.0)
    _sensor(hass)
    before_new = await _rows(hass, NEW)
    before_old = await _rows(hass, OLD)
    real = statistic_move.async_run_on_recorder

    async def written_then_cancelled(hass_, job):
        await real(hass_, job)
        raise asyncio.CancelledError

    with (
        patch.object(statistic_move, "async_run_on_recorder", written_then_cancelled),
        pytest.raises(asyncio.CancelledError),
    ):
        await coordinator.statistic_move.async_move(OLD, NEW)
    await hass.async_block_till_done()
    last = coordinator.store.data.history[-1]
    assert last["details"]["moved"]["target"] == NEW
    await coordinator.undo.async_undo(last["details"]["undo"]["id"])
    await async_wait_recording_done(hass)
    assert await _rows(hass, NEW) == before_new
    assert await _rows(hass, OLD) == before_old


async def test_a_move_still_running_when_its_caller_was_cut_short_is_noted_once_written(
    hass: HomeAssistant,
) -> None:
    """Cut short before the recorder finished: the entry gets "moved" when it commits.

    Only the recorder thread's call back can say so here; the caller is gone.
    """
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(2), 1.0)
    await _import(hass, NEW, range(5, 7), 1.0)
    _sensor(hass)
    real = statistic_move.async_run_on_recorder
    running: list[asyncio.Task] = []

    async def cut_while_running(hass_, job):
        running.append(asyncio.ensure_future(real(hass_, job)))
        raise asyncio.CancelledError  # before the recorder is done

    with (
        patch.object(statistic_move, "async_run_on_recorder", cut_while_running),
        pytest.raises(asyncio.CancelledError),
    ):
        await coordinator.statistic_move.async_move(OLD, NEW)
    last = coordinator.store.data.history[-1]
    assert "moved" not in last["details"]
    with patch.object(coordinator.store, "async_flush", AsyncMock()) as flush:
        await running[0]
        await hass.async_block_till_done()
    assert last["details"]["moved"]["target"] == NEW
    flush.assert_awaited()


async def test_undo_refused_when_the_statistics_changed(hass: HomeAssistant) -> None:
    """Undo only touches the statistic the move wrote to, never a new one of either name."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(2), 1.0)
    await _import(hass, NEW, range(5, 7), 0.0)
    _sensor(hass)
    result = await coordinator.statistic_move.async_move(OLD, NEW)
    await async_wait_recording_done(hass)
    # the old name came back meanwhile
    await _import(hass, OLD, range(10, 11), 1.0)
    with pytest.raises(HomeAssistantError, match="^move_undo_taken$"):
        await coordinator.undo.async_undo(result["undo"]["id"])
    await _sql(hass, "DELETE FROM statistics_meta WHERE statistic_id = :o", {"o": OLD})
    # the successor's statistic was deleted and started again
    await _sql(hass, "DELETE FROM statistics_meta WHERE statistic_id = :n", {"n": NEW})
    await _import(hass, NEW, range(20, 22), 7.0)
    with pytest.raises(HomeAssistantError, match="^move_undo_changed$"):
        await coordinator.undo.async_undo(result["undo"]["id"])
    assert _sums(await _rows(hass, NEW)) == [7.0, 8.0]


async def test_run_cache_is_refreshed(hass: HomeAssistant) -> None:
    """Cached newest 5-minute rows of both statistics are looked up again after a move."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(2), 1.0)
    await _short(hass, OLD, [(_hour0().timestamp() + 600, 2.0)])
    _sensor(hass)
    cache = get_short_term_statistics_run_cache(hass)
    await coordinator.statistic_move.async_move(OLD, NEW)
    await async_wait_recording_done(hass)
    moved = coordinator.store.data.history[-1]["details"]["moved"]
    target = moved["target_metadata_id"]
    newest = await _rows(hass, NEW, "statistics_short_term")
    assert newest[-1][0] == moved["continuity"]["start"]
    assert set(cache.get_latest_ids({target})) == {target}
    # without the internal cache the move still works; Home Assistant looks the row up itself
    with patch.object(
        statistic_move.importlib, "import_module", side_effect=ImportError("changed")
    ):
        statistic_move.forget_latest_rows(hass, None, [target])  # type: ignore[arg-type]


async def test_websocket(hass: HomeAssistant, hass_ws_client) -> None:
    """The panel asks for successors, a preview and the move with what it showed."""
    await setup_entry(hass)
    await _import(hass, OLD, range(2), 1.0)
    _sensor(hass)
    client = await hass_ws_client(hass)
    found = await _ws(client, {"type": f"{DOMAIN}/statistic_successors", "statistic_id": OLD})
    assert found["result"]["items"][0]["entity_id"] == NEW
    preview = await _ws(
        client,
        {"type": f"{DOMAIN}/move_statistic", "statistic_id": OLD, "target": NEW, "dry_run": True},
    )
    assert preview["result"]["mode"] == "rename"
    done = await _ws(
        client,
        {
            "type": f"{DOMAIN}/move_statistic",
            "statistic_id": OLD,
            "target": NEW,
            "expect": {"mode": "rename", "adjustment": 0},
        },
    )
    assert done["result"]["done"] is True


async def test_what_was_confirmed_is_checked_again_in_the_write(hass: HomeAssistant) -> None:
    """A successor compiled its first hour while the backup ran: the confirmed rename would
    now be a merge, so nothing is written. Odd numbers do not pass the check either."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(2), 1.0)
    _sensor(hass)
    expect = {"mode": "rename", "adjustment": 0}
    real = statistic_move.plan
    original_move = statistic_move.move

    def move(session, *args):  # noqa: ANN001, ANN202 - the plan inside the write differs
        def merge(*a):  # noqa: ANN002, ANN202
            return {**real(*a), "mode": "merge"}

        with patch.object(statistic_move, "plan", merge):
            return original_move(session, *args)

    with patch.object(statistic_move, "move", move):
        res = await coordinator.statistic_move.async_move(OLD, NEW, expect=expect)
    assert res["blocked"] == "changed"
    assert len(await _rows(hass, OLD)) == 2
    nan = await coordinator.statistic_move.async_move(
        OLD, NEW, expect={"mode": "rename", "adjustment": float("nan")}
    )
    assert nan["blocked"] == "changed"


async def test_the_backup_before_a_move_is_held_by_the_rotation(hass: HomeAssistant) -> None:
    """Without the targeted backup the full one is the way back: logged by name, held."""
    entry = await setup_entry(hass, {"targeted_backup": False, "backup_before_delete": True})
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(2), 1.0)
    _sensor(hass)
    backup = {"backup_id": "b1", "name": "Before move"}
    with patch.object(safety, "async_run", AsyncMock(return_value={"backup": backup})):
        await coordinator.statistic_move.async_move(OLD, NEW)
    assert coordinator.store.data.history[-1]["details"]["backup"] == "Before move"
    assert "Before move" in coordinator.store.data.change_backups


async def test_the_preview_does_not_wait_for_a_running_change(hass: HomeAssistant) -> None:
    """A dry run reads only: it works while a change runs; the move itself says busy."""
    await async_setup_component(hass, "sensor", {})
    coordinator = (await setup_entry(hass)).runtime_data
    await _import(hass, OLD, range(4), 10.0)
    _sensor(hass, "1")
    async with coordinator.lock:
        preview = await coordinator.statistic_move.async_move(OLD, NEW, dry_run=True)
        assert preview["mode"] == "rename"
        with pytest.raises(HomeAssistantError, match="Another cleanup is running"):
            await coordinator.statistic_move.async_move(
                OLD, NEW, expect={"mode": "rename", "adjustment": 0}
            )


@pytest.mark.parametrize("analysis", ["fresh", "from an older version"])
async def test_an_imported_statistic_is_no_remains_of_a_sensor(
    hass: HomeAssistant, analysis: str
) -> None:
    """The old years of a meter, imported under an id without an entity: never offered."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    for statistic_id, name in ((OLD, "Meter 2015 to 2020"), ("sensor.gone", None)):
        meta = {**_meta(statistic_id), "name": name}
        async_import_statistics(hass, meta, [{"start": _hour0(), "sum": 1.0, "state": 1.0}])
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    if analysis == "fresh":
        assert coordinator.findings.orphans()["statistics"] == ["sensor.gone"]
    else:
        # stored before the update: it does not say which were imported
        del coordinator.store.data.analysis["statistics"][OLD]["imported"]
        assert coordinator.findings.orphans()["statistics"] == ["sensor.gone", OLD]
    preview = await coordinator.cleanup.async_preview(["statistics"])
    assert preview["statistics"]["items"] == ["sensor.gone"]
    await coordinator.cleanup.async_clean(["statistics"])
    await async_wait_recording_done(hass)
    assert len(await _rows(hass, OLD)) == 1
    assert await _rows(hass, "sensor.gone") == []


async def test_a_name_given_later_protects(hass: HomeAssistant) -> None:
    """Imported once more with a name, as the README says."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    rows = [{"start": _hour0(), "sum": 1.0, "state": 1.0}]
    async_import_statistics(hass, _meta(OLD), rows)
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    assert coordinator.findings.orphans()["statistics"] == [OLD]
    async_import_statistics(hass, {**_meta(OLD), "name": "Old meter"}, rows)
    await async_wait_recording_done(hass)
    assert (await coordinator.cleanup.async_preview(["statistics"]))["statistics"]["items"] == []


@pytest.mark.parametrize("analysis", ["fresh", "from an older version"])
async def test_imported_hours_of_a_disabled_meter_stay(hass: HomeAssistant, analysis: str) -> None:
    """The action with "unused_statistics": the import goes on without the entity."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    reg = er.async_get(hass)
    for key, name in (("filled", "Meter, imported"), ("plain", None)):
        entity_id = reg.async_get_or_create(
            "sensor",
            "test",
            key,
            suggested_object_id=key,
            disabled_by=er.RegistryEntryDisabler.USER,
        ).entity_id
        meta = {**_meta(entity_id), "name": name}
        async_import_statistics(hass, meta, [{"start": _hour0(), "sum": 1.0, "state": 1.0}])
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    if analysis != "fresh":
        del coordinator.store.data.analysis["statistics"]["sensor.filled"]["imported"]
    else:
        found = await coordinator.unused.async_unused_statistics()
        assert [i["statistic_id"] for i in found["items"]] == ["sensor.plain"]
    await coordinator.cleanup.async_clean(["unused_statistics"])
    await async_wait_recording_done(hass)
    assert len(await _rows(hass, "sensor.filled")) == 1
    assert await _rows(hass, "sensor.plain") == []


async def test_the_daily_sweep_leaves_an_import_alone(hass: HomeAssistant) -> None:
    """Statistics switched off, and hours imported under the id since."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    rows = [{"start": _hour0(), "sum": 1.0, "state": 1.0}]
    async_import_statistics(hass, {**_meta(OLD), "name": "Old meter"}, rows)
    await async_wait_recording_done(hass)
    hass.states.async_set(OLD, "1")
    coordinator.store.data.stats_off = [OLD]
    coordinator.store.data.stats_off_sweep = {OLD: 0.0}
    assert await coordinator.unused.async_sweep_statistics_off() == []
    await async_wait_recording_done(hass)
    assert len(await _rows(hass, OLD)) == 1


LATE = "sensor.off_for_days"


async def _written(
    hass: HomeAssistant, statistic_id: str, created: str, **values: float | None
) -> None:
    """Set when the hours of a statistic were written (SQL over start_ts)."""
    await _sql(
        hass,
        f"UPDATE statistics SET created_ts = {created} "
        "WHERE metadata_id = (SELECT id FROM statistics_meta WHERE statistic_id = :sid)",
        {"sid": statistic_id, **values},
    )


async def _offered(coordinator: Any) -> tuple[list[str], list[str]]:
    """What the analysis offers as remains, and what a cleanup would take of it now."""
    # the one after a cleanup may have read the rows before an Undo brought them back
    if (running := coordinator._analysis_task) is not None and not running.done():
        await asyncio.wait({running})
    await coordinator.async_run_analysis()
    # as from an older version: does not say which were imported
    analysis = coordinator.store.data.analysis
    listed = coordinator.findings.orphans()["statistics"]
    for info in analysis["statistics"].values():
        info.pop("imported", None)
    taken = (await coordinator.cleanup.async_preview(["statistics"]))["statistics"]["items"]
    return listed, taken


@pytest.mark.parametrize(
    ("hours", "created", "values"),
    [
        # as Home Assistant 2025.1 and newer import: one time for all of them
        (48, None, {}),
        # as older versions did: each row a time of its own, within a second
        (48, ":now + (start_ts - :first) / 360000000", {"back": 800}),
        # written into the database by hand
        (1, "NULL", {}),
    ],
    ids=["one time", "older Home Assistant", "no time"],
)
async def test_hours_imported_without_a_name_are_no_remains(
    hass: HomeAssistant, hours: int, created: str | None, values: dict[str, float]
) -> None:
    """The integration Import Statistics writes no name: told by when the hours were written."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(hours), 10.0)
    if created is not None:
        if back := values.get("back"):
            await _sql(hass, "UPDATE statistics SET start_ts = start_ts - :b", {"b": back * 86400})
            first = (await _rows(hass, OLD))[0][0]
            await _written(hass, OLD, created, now=dt_util.utcnow().timestamp(), first=first)
        else:
            await _written(hass, OLD, created)
    # what a sensor compiled, each hour when it was over
    await _import(hass, "sensor.gone", range(48), 10.0)
    await _written(hass, "sensor.gone", "start_ts + 3610")
    assert await _offered(coordinator) == (["sensor.gone"], ["sensor.gone"])
    await coordinator.cleanup.async_clean(["statistics"])
    await async_wait_recording_done(hass)
    assert len(await _rows(hass, OLD)) == hours
    assert await _rows(hass, "sensor.gone") == []


async def test_hours_caught_up_after_days_off_are_no_import(hass: HomeAssistant, freezer) -> None:
    """Home Assistant itself writes the hours of days it was off late, all in a few seconds."""
    await async_setup_component(hass, "sensor", {})
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    now = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
    freezer.move_to(now - timedelta(days=2))
    hass.states.async_set(
        LATE, "1", {"state_class": "total_increasing", "unit_of_measurement": "kWh"}
    )
    await async_wait_recording_done(hass)
    freezer.move_to(now)
    await _sql(hass, "DELETE FROM statistics_runs")
    # the clock is frozen: each look at it a little later, as in real life
    ticks = count()
    with patch(
        "homeassistant.components.recorder.statistics.time_time",
        lambda: now.timestamp() + next(ticks) / 100,
    ):
        assert await async_run_on_recorder(hass, compile_missing_statistics)
    await async_wait_recording_done(hass)
    assert len(await _rows(hass, LATE)) >= 47
    hass.states.async_remove(LATE)
    await async_wait_recording_done(hass)
    assert await _offered(coordinator) == ([LATE], [LATE])


@pytest.mark.parametrize("own_hours", [False, True], ids=["rename", "merge"])
async def test_a_move_and_its_undo_keep_what_was_imported(
    hass: HomeAssistant, own_hours: bool
) -> None:
    """The rows keep when they were written: with the successor, and back again."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(3), 10.0)
    if own_hours:
        await _import(hass, NEW, range(5, 8), 0.0)
        await _written(hass, NEW, "start_ts + 3610")
    _sensor(hass)
    result = await coordinator.statistic_move.async_move(OLD, NEW)
    await async_wait_recording_done(hass)
    assert await database.async_imported_statistics(hass, [OLD, NEW]) == {NEW}
    await coordinator.undo.async_undo(result["undo"]["id"])
    await async_wait_recording_done(hass)
    assert await database.async_imported_statistics(hass, [OLD, NEW]) == {OLD}


async def test_undo_makes_no_import_of_a_compiled_statistic(hass: HomeAssistant) -> None:
    """Deleted and brought back in one go: the rows keep when they were first written."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(48), 10.0)
    await _written(hass, OLD, "start_ts + 3610")
    await coordinator.async_run_analysis()
    result = await coordinator.cleanup.async_clean(["statistics"])
    await async_wait_recording_done(hass)
    assert await _rows(hass, OLD) == []
    await coordinator.undo.async_undo(result["undo"]["id"])
    await async_wait_recording_done(hass)
    assert len(await _rows(hass, OLD)) == 48
    assert await _offered(coordinator) == ([OLD], [OLD])


async def test_the_daily_sweep_leaves_an_import_without_a_name_alone(hass: HomeAssistant) -> None:
    """Statistics switched off, and hours imported under the id since."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(3), 10.0)
    hass.states.async_set(OLD, "1")
    coordinator.store.data.stats_off = [OLD]
    coordinator.store.data.stats_off_sweep = {OLD: 0.0}
    assert await coordinator.unused.async_sweep_statistics_off() == []
    await async_wait_recording_done(hass)
    assert len(await _rows(hass, OLD)) == 3


async def test_switching_statistics_off_spares_an_import(hass: HomeAssistant) -> None:
    """Imported years of a sensor that counts as noise, unknown to an older analysis."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.packages = SimpleNamespace(available=True)
    for statistic_id in (OLD, "sensor.plain"):
        await _import(hass, statistic_id, range(3), 10.0)
    await _written(hass, "sensor.plain", "start_ts + 3610")
    found = {
        "items": [{"statistic_id": s, "kind": "noise", "bytes": 1} for s in (OLD, "sensor.plain")]
    }
    with patch.object(coordinator.unused, "async_unused_statistics", AsyncMock(return_value=found)):
        chosen = await coordinator.unused.async_unused_selection(None)
    assert [i["statistic_id"] for i in chosen] == ["sensor.plain"]


def _wait_for_sweep(coordinator, since: float) -> None:
    """The sensor OLD was switched off at ``since`` and the restart is still to come."""
    coordinator.store.data.stats_off = [OLD]
    coordinator.store.data.stats_off_sweep = {OLD: since}


async def test_the_sweep_clears_only_what_came_since_the_switch(hass: HomeAssistant) -> None:
    """Hours compiled until the restart go, once; the sensor's id is not swept again."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    imported = patch.object(database, "async_imported_statistics", AsyncMock(return_value=set()))
    await _import(hass, OLD, range(3), 10.0)
    hass.states.async_set(OLD, "1")
    _wait_for_sweep(coordinator, _hour0().timestamp() + 60)
    with imported:
        assert await coordinator.unused.async_sweep_statistics_off() == [OLD]
    await async_wait_recording_done(hass)
    assert await _rows(hass, OLD) == []
    assert coordinator.store.data.stats_off == [OLD]
    # another sensor's history under the id later on
    await _import(hass, OLD, range(3), 10.0)
    with imported:
        assert await coordinator.unused.async_sweep_statistics_off() == []
    await async_wait_recording_done(hass)
    assert len(await _rows(hass, OLD)) == 3


async def test_the_sweep_leaves_older_hours_alone(hass: HomeAssistant) -> None:
    """Hours from before the switch are not what the sensor compiled since."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _import(hass, OLD, range(30), 10.0)
    hass.states.async_set(OLD, "1")
    _wait_for_sweep(coordinator, _hour0().timestamp() + 20 * 3600)
    with patch.object(database, "async_imported_statistics", AsyncMock(return_value=set())):
        assert await coordinator.unused.async_sweep_statistics_off() == []
    await async_wait_recording_done(hass)
    assert len(await _rows(hass, OLD)) == 30
    assert coordinator.store.data.stats_off_sweep == {}


async def test_the_sweep_leaves_a_sensor_renamed_to_the_id_alone(hass: HomeAssistant) -> None:
    """The switched-off sensor is gone, its successor takes the id: its hours stay,
    also when all of them are younger than the switch."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    successor = registry.async_get_or_create(
        "sensor", "demo", "power_2", suggested_object_id="power_2"
    ).entity_id
    await _import(hass, successor, range(30), 10.0)
    _wait_for_sweep(coordinator, _hour0().timestamp() - 86400)
    registry.async_update_entity(successor, new_entity_id=OLD)
    await hass.async_block_till_done(wait_background_tasks=True)
    await async_wait_recording_done(hass)
    assert len(await _rows(hass, OLD)) == 30
    hass.states.async_set(OLD, "1")
    with patch.object(database, "async_imported_statistics", AsyncMock(return_value=set())):
        assert await coordinator.unused.async_sweep_statistics_off() == []
    await async_wait_recording_done(hass)
    assert len(await _rows(hass, OLD)) == 30


async def test_a_total_carried_on_is_no_first_hour(hass: HomeAssistant) -> None:
    """The row the age limit leaves before a meter's hours is not shown as its beginning."""
    await setup_entry(hass)
    await _import(hass, OLD, range(4), 10.0)
    await _sql(
        hass,
        "INSERT INTO statistics (created_ts, metadata_id, start_ts, sum) "
        "SELECT :created, id, :carry, 9 FROM statistics_meta WHERE statistic_id = :e",
        {"created": CARRY_TS + 3600, "carry": CARRY_TS, "e": OLD},
    )
    target = {
        "unit": "kWh",
        "state_class": "total_increasing",
        "reading": 1.0,
        "last_reset_ts": None,
    }
    now = dt_util.utcnow().timestamp()
    plan = await database.async_read(hass, lambda s: statistic_move.plan(s, OLD, NEW, now, target))
    assert plan["blocked"] is None
    assert plan["old"]["first"] == _hour0().timestamp()


async def test_no_move_whose_undo_cannot_be_noted(hass: HomeAssistant) -> None:
    """Nothing is moved, the Undo file goes, and the sweep knows its hours as before."""
    coordinator = (await setup_entry(hass, {"targeted_backup": True})).runtime_data
    await _import(hass, OLD, range(2), 1.0)
    _sensor(hass)
    coordinator.store.data.stats_off_sweep = {NEW: 5.0}
    with full_disk(), pytest.raises(HomeAssistantError, match="not_saved"):
        await coordinator.statistic_move.async_move(OLD, NEW)
    assert len(await _rows(hass, OLD)) == 2
    assert coordinator.store.data.stats_off_sweep == {NEW: 5.0}
    assert coordinator.store.data.running is None
    assert not list(undo.undo_dir(hass.config.config_dir).glob("*"))
