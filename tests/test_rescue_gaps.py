"""Tests for hours that come back into a gap between hours of now (rescue.py, rescue_fit.py)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from sqlalchemy import text

from custom_components.storage_manager import database, rescue_fit, undo
from custom_components.storage_manager.recorder_tasks import async_run_on_recorder

from .conftest import setup_entry
from .test_rescue import DAMAGED, HOUR, METER, TEMP, _hours, _meta, _old_file, _top

pytestmark = pytest.mark.usefixtures("prepared_hass")

ALL = 100
# what Home Assistant has now: two stretches, nothing in front and nothing in between
KEPT = (*range(40, 60), *range(80, 97))


@pytest.fixture
def start(hass: HomeAssistant) -> Any:
    """A copy with every hour; returns its first one."""
    path = Path(hass.config.path(DAMAGED))
    yield _old_file(path, ALL, ends=_top() - 3 * HOUR)
    path.unlink(missing_ok=True)


async def _now(
    hass: HomeAssistant, start: int, sums: Any, kept: Any = KEPT, unit: str = "kWh", factor: int = 1
) -> None:
    """The hours of now: the display as in the copy, the total as ``sums`` says."""
    at = {h: dt_util.utc_from_timestamp(start + h * HOUR) for h in kept}
    async_import_statistics(
        hass,
        _meta(METER, unit, has_sum=True),
        [
            {"start": t, "state": (1000 + h / 2) * factor, "sum": sums(h) * factor}
            for h, t in at.items()
        ],
    )
    async_import_statistics(
        hass,
        _meta(TEMP, "°C", has_sum=False),
        [{"start": t, "mean": 5.0, "min": 4.0, "max": 6.0} for t in at.values()],
    )
    await async_wait_recording_done(hass)


async def _sql(hass: HomeAssistant, query: str, **values: Any) -> None:
    def job(instance: Any) -> None:
        database.run_write(instance, lambda s: s.execute(text(query), values))

    assert await async_run_on_recorder(hass, job)


def _steps(rows: list[tuple[Any, ...]]) -> list[float]:
    return [round(b[1] - a[1], 6) for a, b in zip(rows, rows[1:], strict=False)]


@pytest.mark.parametrize(
    "sums",
    [
        pytest.param(lambda h: (h - 40) / 2, id="counted on over the gap"),
        pytest.param(lambda h: (h - 40) / 2 - (10 if h >= 80 else 0), id="left the gap out"),
        pytest.param(lambda h: (h - 40) / 2 if h < 80 else (h - 80) / 2, id="began anew"),
    ],
)
async def test_every_hour_keeps_its_use(hass: HomeAssistant, start: int, sums: Any) -> None:
    """In front and in the gap: each hour shows half a kilowatt hour; Undo restores what was."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _now(hass, start, sums)
    old = (await _hours(hass, METER), await _hours(hass, TEMP))
    preview = await coordinator.rescue.async_preview(DAMAGED)
    # the hours behind the last one of now are not touched
    assert preview["hours"] == 2 * 60 and preview["statistics"] == 2 and preview["meters"] == 1
    assert [i["rows"] for i in preview["items"]] == [60, 60]
    assert (await _hours(hass, METER), await _hours(hass, TEMP)) == old
    result = await coordinator.rescue.async_bring(preview["id"])
    assert (result["done"], result["hours"], result["statistics"]) == (True, 120, 2)
    meter = await _hours(hass, METER)
    assert [r[0] for r in meter] == [start + h * HOUR for h in range(97)]
    assert meter[0][1] == 0.0 and set(_steps(meter)) == {0.5}
    means = [r[2] for r in await _hours(hass, TEMP)]
    assert means == [5.0 if h in KEPT else 20.0 for h in range(97)]
    # nothing left to bring
    assert (await coordinator.rescue.async_preview(DAMAGED))["hours"] == 0
    shown = await coordinator.undo.async_preview(result["undo"]["id"])
    assert shown["rescued"]["hours"] == 120
    assert (await coordinator.undo.async_undo(result["undo"]["id"]))["removed"] == 120
    assert (await _hours(hass, METER), await _hours(hass, TEMP)) == old


async def test_another_unit_of_the_same_kind(hass: HomeAssistant, start: int) -> None:
    """A meter that counts in Wh today gets the copy's kWh converted."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _now(hass, start, lambda h: h / 2, unit="Wh", factor=1000)
    preview = await coordinator.rescue.async_preview(DAMAGED)
    assert preview["left"] == {} and preview["converted"] == 1
    await coordinator.rescue.async_bring(preview["id"])
    meter = await _hours(hass, METER)
    assert len(meter) == 97 and set(_steps(meter)) == {500.0}


async def test_a_gap_that_changed_since_the_preview(hass: HomeAssistant, start: int) -> None:
    """One place is no longer as shown: the statistic is left alone as a whole."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _now(hass, start, lambda h: h / 2)
    preview = await coordinator.rescue.async_preview(DAMAGED)
    await _sql(
        hass,
        "UPDATE statistics SET sum = sum + 3 WHERE sum IS NOT NULL AND start_ts >= :s",
        s=float(start + 80 * HOUR),
    )
    old = await _hours(hass, METER)
    result = await coordinator.rescue.async_bring(preview["id"])
    assert (result["statistics"], result["changed"]) == (1, 1)
    path = undo.path_for(hass.config.config_dir, result["undo"]["id"])
    assert undo.head(path)["format"] == 4  # 2.2 does not know gaps and refuses
    assert await _hours(hass, METER) == old
    await coordinator.undo.async_undo(result["undo"]["id"])
    assert await _hours(hass, METER) == old


async def test_a_gap_without_a_total_at_its_edge(hass: HomeAssistant, start: int) -> None:
    """A meter without a sum next to the gap has nothing to fit the hours to."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _now(hass, start, lambda h: h / 2)
    await _sql(
        hass,
        "UPDATE statistics SET sum = NULL WHERE sum IS NOT NULL AND start_ts = :s",
        s=float(start + 59 * HOUR),
    )
    items = (await coordinator.rescue.async_preview(DAMAGED))["items"]
    assert {i["statistic_id"]: i["rows"] for i in items} == {METER: 40, TEMP: 60}


async def test_a_gap_the_copy_does_not_know(hass: HomeAssistant, start: int) -> None:
    """The copy ends before the gap: only the hours in front come."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _now(hass, start, lambda h: h / 2, kept=(*range(40, 60), *range(61, 110)))
    path = Path(hass.config.path(DAMAGED))
    path.unlink()
    _old_file(path, 50, ends=start + 50 * HOUR)
    preview = await coordinator.rescue.async_preview(DAMAGED)
    assert [i["rows"] for i in preview["items"]] == [40, 40]


async def test_health_knows_at_once(hass: HomeAssistant, start: int) -> None:
    """The gap is no longer reported after it was filled, and is again after Undo."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _now(hass, start, lambda h: h / 2)

    async def missing() -> Any:
        found = await coordinator.health.async_health()
        check = next(c for c in found["database"]["checks"] if c["key"] == "statistics")
        return check["values"]["gaps"]["hours"]

    before = await missing()
    assert before
    preview = await coordinator.rescue.async_preview(DAMAGED)
    result = await coordinator.rescue.async_bring(preview["id"])
    assert not await missing()
    await coordinator.undo.async_undo(result["undo"]["id"])
    assert await missing() == before


@pytest.mark.parametrize("committed", [True, False])
async def test_undo_of_a_gap_after_a_crash(
    hass: HomeAssistant, start: int, committed: bool
) -> None:
    """Home Assistant stopped while a statistic was written: all its places went in, or none."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _now(hass, start, lambda h: (h - 40) / 2 if h < 80 else (h - 80) / 2)
    old = (await _hours(hass, METER), await _hours(hass, TEMP))
    result = await coordinator.rescue.async_bring(
        (await coordinator.rescue.async_preview(DAMAGED))["id"]
    )
    details = coordinator.store.data.history[-1]["details"]
    entry = next(k for k in details["written"] if ":" in k).split(":")[0]
    if not committed:
        await coordinator.undo.async_undo(result["undo"]["id"])
        assert (await _hours(hass, METER), await _hours(hass, TEMP)) == old
    details["written"] = {k: v for k, v in details["written"].items() if k.split(":")[0] != entry}
    details["open"] = int(entry)
    await coordinator.undo.async_undo(result["undo"]["id"])
    assert (await _hours(hass, METER), await _hours(hass, TEMP)) == old


# ---- the arithmetic ------------------------------------------------------


def _edge(hour: int, total: float, state: float | None, reset: float | None = None) -> Any:
    return {"start": hour * HOUR, "sum": total, "state": state, "last_reset_ts": reset}


@pytest.mark.parametrize(
    ("states", "same", "after", "before", "falls", "expected"),
    [
        # the copy does not know the hour in front: the reading says what was between
        ((12.0, 13.0), None, _edge(0, 5, 10), _edge(4, 7, 14), False, (10.0, 2.0)),
        # without a reading a step large enough is taken to hold the hours
        ((None, None), _edge(0, 10, None), _edge(0, 5, None), _edge(4, 9, None), False, (10, 0.0)),
        # and a smaller one is not
        ((None, None), _edge(0, 10, None), _edge(0, 5, None), _edge(4, 6, None), False, (10, 3)),
        # a step larger than the reading explains is an hour of now and stays
        ((12.0, 13.0), _edge(0, 10, 10), _edge(0, 5, 10), _edge(4, 90, 14), False, (10, 0.0)),
        # a meter that counts backwards is put right downwards too
        ((12.0, 13.0), _edge(0, 10, 10), _edge(0, 5, 10), _edge(4, 90, 14), True, (10, -81.0)),
        # it began anew and the hour behind used more than any in the copy: its own total is that
        ((12.0, 13.0), _edge(0, 10, 10), _edge(0, 50, 10), _edge(4, 4, 17), False, (10, 53.0)),
        # a total far beyond the use of an hour is not taken for one
        ((12.0, 13.0), _edge(0, 10, 10), _edge(0, 50, 10), _edge(4, 40, 17), False, (10, 13.0)),
    ],
)
def test_fit_gap(
    states: tuple[Any, Any], same: Any, after: Any, before: Any, falls: bool, expected: Any
) -> None:
    rows: Any = [_edge(2, 12.0, states[0]), _edge(3, 13.0, states[1])]
    assert rescue_fit.fit_gap(rows, same, after, before, 1.0, falls) == pytest.approx(expected)


def _row(hour: int, state: float | None, total: float, reset: float | None = None) -> Any:
    return {"start": hour * HOUR, "state": state, "sum": total, "last_reset_ts": reset}


@pytest.mark.parametrize(
    ("rows", "most"),
    [
        # no reading: the sums are all there is
        ([_row(0, None, 0), _row(1, None, 7)], 7),
        # a wrong jump: the reading says it was 1
        ([_row(0, 900, 0), _row(1, 901, 901)], 1),
        # the meter showed 0 for an hour and came back: 1 as well
        ([_row(0, 900, 0), _row(1, 0, 0), _row(2, 901, 901)], 1),
        # it starts at 0 every day, the day before yesterday's top is no limit
        ([_row(0, 9, 0), _row(1, 3, 3), _row(2, 5, 5), _row(3, 1, 6, 1.0)], 3),
        # counting backwards, and a reading of two hours
        ([_row(0, 9, 9), _row(1, 5, 5), _row(3, 7, 7)], 4),
        ([_row(0, 1, 1)], 0),
    ],
)
def test_most_used(rows: Any, most: float) -> None:
    """Only a use the reading confirms says what the meter can use in an hour."""
    assert rescue_fit.most_used(rows) == pytest.approx(most)


def test_join_after_a_wrong_jump_in_the_copy() -> None:
    """The copy starts without a jump, and the total of another device is no use."""
    rows = [_row(h, 1000 + h / 2, 300 + h / 2 + (1200 if h > 50 else 0)) for h in range(100)]
    first: Any = {"start_ts": 130 * HOUR, "state": 20, "sum": 900.0, "last_reset_ts": None}
    base, shift = rescue_fit.join(rows, {**first, "most": 0.5}, False)
    assert base == 300
    assert 900 + shift == rows[-1]["sum"] - base


def test_join_counts_no_more_than_the_hours_between_can_hold() -> None:
    """Four hours at 0.5 are 2 at most: 10 more on the reading is another device."""
    rows = [_row(h, 1000 + h / 2, h / 2) for h in range(100)]
    first: Any = {"start_ts": 103 * HOUR, "sum": 0.0, "last_reset_ts": None, "most": 0.5}
    last = rows[-1]["sum"]
    assert rescue_fit.join(rows, {**first, "state": 1049.5 + 10}, False) == (0, last)
    assert rescue_fit.join(rows, {**first, "state": 1049.5 + 2}, False) == (0, last + 2)


def test_join_when_the_meter_stood_still_in_the_copy() -> None:
    """What the reading counted since is there when now shows that it can be."""
    rows = [_row(h, 50, 0) for h in range(10)]
    first: Any = {"start_ts": 20 * HOUR, "state": 58, "sum": 2.0, "last_reset_ts": None}
    assert rescue_fit.join(rows, {**first, "most": 2.0}, False) == (0, 6.0)
    assert rescue_fit.join(rows, {**first, "state": 900, "most": 2.0}, False) == (0, 0.0)


@pytest.mark.parametrize(
    ("old", "new", "value"),
    [
        ("kWh", "Wh", 2000.0),
        ("°C", "°F", 35.6),
        ("EUR", "EUR", 2.0),
        (None, None, 2.0),
        ("kWh", "W", None),
        ("EUR", "USD", None),
        ("kWh/100km", "km/kWh", None),
    ],
)
def test_converter(old: str | None, new: str | None, value: float | None) -> None:
    """Only units whose mean can be converted too."""
    convert = rescue_fit.converter(old, new)
    assert (convert(2.0) if convert else None) == (value if value is None else pytest.approx(value))
