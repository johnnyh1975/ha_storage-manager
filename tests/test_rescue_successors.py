"""Tests for the hours of an old entity that go to its successor (rescue_successors.py)."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
import sqlite3
from typing import Any
from unittest.mock import patch

from homeassistant.components.recorder.db_schema import Base
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from sqlalchemy import create_engine

from custom_components.storage_manager import rescue_influx, rescue_successors, usage
from custom_components.storage_manager.const import DOMAIN

from .conftest import setup_entry
from .helpers import _ws
from .test_rescue import HOUR, METER, TEMP, _hours, _meta, _top
from .test_rescue_influx import GONE, _meter, c, server  # noqa: F401 - fixtures

pytestmark = pytest.mark.usefixtures("socket_enabled", "prepared_hass")

SOURCE = "before.db"
OLD = "sensor.meter_old"
OLDER = "sensor.meter_2019"
TRIAL = "sensor.meter_trial"
OLD_TEMP = "sensor.temperature_old"
DAY = 24 * HOUR


def _source(path: Path, start: int, **series: tuple[str, int, int, float, float]) -> None:
    """A database: name -> unit, first hour, hours, per hour (0: a temperature), first reading."""
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    engine.dispose()
    with closing(sqlite3.connect(path)) as conn:
        for number, (name, (unit, first, hours, one, reading)) in enumerate(series.items(), 1):
            conn.execute(
                "INSERT INTO statistics_meta (id, statistic_id, source, unit_of_measurement, "
                "has_mean, has_sum, mean_type) VALUES (?, ?, 'recorder', ?, ?, ?, ?)",
                (number, f"sensor.{name}", unit, not one, bool(one), not one),
            )
            conn.executemany(
                "INSERT INTO statistics (created_ts, metadata_id, start_ts, mean, state, sum) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (
                        at + 3610,
                        number,
                        at,
                        *((None, reading + h * one, h * one) if one else (15.0, None, None)),
                    )
                    for h in range(hours)
                    if (at := start + (first + h) * HOUR)
                ],
            )
        conn.commit()


async def _now(hass: HomeAssistant, start: int, hours: list[int]) -> None:
    """The successors: a meter that uses 0.5 an hour and a temperature, with states."""
    times = [dt_util.utc_from_timestamp(start + h * HOUR) for h in hours]
    async_import_statistics(
        hass,
        _meta(METER, "kWh", has_sum=True),
        [{"start": t, "sum": (n + 1) / 2, "state": 1100 + n / 2} for n, t in enumerate(times)],
    )
    async_import_statistics(
        hass,
        _meta(TEMP, "°C", has_sum=False),
        [{"start": t, "mean": 5.0, "min": 5.0, "max": 5.0} for t in times],
    )
    await async_wait_recording_done(hass)
    hass.states.async_set(METER, "1110", {"state_class": "total_increasing"})
    hass.states.async_set(TEMP, "5", {"state_class": "measurement"})


@pytest.fixture
def start(hass: HomeAssistant) -> Any:
    """A database of before the swap. Hours count from its first one.

    The 2019 meter counts in Wh and ran ten hours beside the next one; the
    trial one ran within the time of that. The new meter began in it, too.
    """
    path, first = Path(hass.config.path(SOURCE)), _top() - 400 * HOUR
    _source(
        path,
        first,
        meter_2019=("Wh", 0, 110, 500.0, 7e6),
        meter_old=("kWh", 100, 100, 0.5, 1000.0),
        meter_trial=("kWh", 120, 30, 9.0, 3.0),
        temperature_old=("°C", 0, 50, 0, 0),
        meter=("kWh", 210, 40, 0.5, 1060.0),
        gas_old=("m³", 0, 50, 1.0, 5.0),
    )
    yield first
    path.unlink(missing_ok=True)


def _steps(rows: list[tuple[Any, ...]]) -> list[float]:
    return [round(b[1] - a[1], 6) for a, b in zip(rows, rows[1:], strict=False)]


def _line(answer: Any, name: str) -> dict[str, Any]:
    return next(o for o in answer["olds"] if o["statistic_id"] == name)


async def test_three_meters_become_one(
    hass: HomeAssistant, hass_ws_client: Any, start: int
) -> None:
    """Every hour keeps its use over two swaps, also in the own hours; Undo restores what was."""
    coordinator = (await setup_entry(hass)).runtime_data
    # own hours of the source end at 250, those of now have a gap of their own
    await _now(hass, start, [*range(300, 320), *range(380, 397)])
    was = (await _hours(hass, METER), await _hours(hass, TEMP))
    client = await hass_ws_client(hass)

    async def ask(what: str, **more: Any) -> Any:
        answer = await _ws(client, {"type": f"{DOMAIN}/rescue_{what}", **more})
        return answer["result"] if answer["success"] else answer["error"]["message"]

    first = await ask("preview", name=SOURCE)
    assert first["hours"] == 40 and first["left"] == {}
    # longest first; none has a successor by itself
    assert [(o["statistic_id"], o["hours"], o["target"]) for o in first["olds"]] == [
        (OLDER, 110, None),
        (OLD, 100, None),
        ("sensor.gas_old", 50, None),
        (OLD_TEMP, 50, None),
        (TRIAL, 30, None),
    ]
    found = await ask("successors", scan=first["id"], statistic_id=OLDER)
    assert found == {"items": [{"entity_id": METER, "name": "meter"}]}
    assert (await ask("successors", scan=first["id"], statistic_id="sensor.gas_old"))["items"] == []

    pairs = {OLDER: METER, OLD: METER, TRIAL: METER, OLD_TEMP: TEMP}
    shown = await ask("assign", scan=first["id"], successors=pairs)
    assert (shown["hours"], shown["statistics"], shown["converted"]) == (100 + 100 + 40 + 50, 2, 1)
    older, old, trial = (_line(shown, name) for name in (OLDER, OLD, TRIAL))
    assert (older["next"], older["brought"], older["both_days"]) == (OLD, 100, 0)
    assert (old["next"], old["next_start"], old["brought"]) == (METER, start + 210 * HOUR, 100)
    assert (trial["next"], trial["brought"]) == (OLD, 0)
    assert older["then"] == pytest.approx(12) and old["then"] == pytest.approx(12)
    assert old["now"] == pytest.approx(36 / 2 / (96 / 24)) and not old["far"] and trial["far"]
    assert older["unit"] == "Wh" and older["unit_now"] == "kWh"
    assert _line(shown, OLD_TEMP)["empty_days"] == 10
    # the answer that was shown first no longer counts
    assert await ask("statistics", scan=first["id"]) == "rescue_expired"
    # read once more, what was chosen is still there
    again = await ask("preview", name=SOURCE)
    assert (again["id"], again["olds"]) == (shown["id"], shown["olds"])

    brought = await ask("statistics", scan=shown["id"])
    assert (brought["done"], brought["hours"]) == (True, 290)
    meter = await _hours(hass, METER)
    expected = [*range(200), *range(210, 250), *range(300, 320), *range(380, 397)]
    assert [r[0] for r in meter] == [start + h * HOUR for h in expected]
    steps = _steps(meter)
    # its reading says what it used while nothing was recorded: from 1079.5 to 1100
    assert steps.pop(239) == 20.5
    # each new device began at 0: its first hour used nothing anyone knows of
    assert [steps.pop(199), steps.pop(99)] == [0.0, 0.0]
    assert set(steps) == {0.5}
    assert [r[2] for r in await _hours(hass, TEMP)] == [15.0] * 50 + [5.0] * 37
    details = coordinator.store.data.history[-1]["details"]
    assert details["successors"] == {OLDER: METER, OLD: METER, OLD_TEMP: TEMP}
    await coordinator.undo.async_undo(brought["undo"]["id"])
    assert (await _hours(hass, METER), await _hours(hass, TEMP)) == was


async def test_the_swap_after_the_source(hass: HomeAssistant, start: int) -> None:
    """Without own hours in the source: the readings of two devices are not compared."""
    coordinator = (await setup_entry(hass)).runtime_data
    path = Path(hass.config.path(SOURCE))
    path.unlink()
    # the new device happens to show 50 more than the old one did last
    _source(path, start, meter_old=("kWh", 0, 100, 0.5, 1000.5))
    await _now(hass, start, list(range(300, 397)))
    was = await _hours(hass, METER)
    first = await coordinator.rescue.async_preview(SOURCE)
    assert first["hours"] == 0 and first["items"] == []
    shown = await coordinator.rescue.async_assign(first["id"], {OLD: METER})
    assert _line(shown, OLD)["empty_days"] == 8
    brought = await coordinator.rescue.async_bring(shown["id"])
    meter = await _hours(hass, METER)
    assert len(meter) == 197 and set(_steps(meter)) == {0.5}
    await coordinator.undo.async_undo(brought["undo"]["id"])
    assert await _hours(hass, METER) == was
    # taken back before it was written: nothing comes
    first = await coordinator.rescue.async_preview(SOURCE)
    await coordinator.rescue.async_assign(first["id"], {OLD: METER})
    scan = coordinator.rescue._scan
    assert scan is not None
    none = await coordinator.rescue.async_assign(scan["id"], {})
    assert none["hours"] == 0 and _line(none, OLD) == _line(first, OLD)
    with pytest.raises(HomeAssistantError, match="rescue_nothing"):
        await coordinator.rescue.async_bring(none["id"])


async def test_who_can_be_a_successor(hass: HomeAssistant, start: int) -> None:
    """Only entities that are there, with hours of the same kind; anything else is refused."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _now(hass, start, list(range(300, 397)))
    hass.states.async_set("sensor.gas_old", "5", {"unit_of_measurement": "m³"})
    hass.states.async_set(OLD_TEMP, "unavailable", {"restored": True})
    first = await coordinator.rescue.async_preview(SOURCE)
    # one that works without a statistic is not gone; one only remembered is
    assert first["left"] == {"bare": {"count": 1, "names": ["sensor.gas_old"]}}
    assert OLD_TEMP in {o["statistic_id"] for o in first["olds"]}

    def ids(name: str) -> list[str]:
        return [s["entity_id"] for s in coordinator.rescue.successors(first["id"], name)]

    assert ids(OLD) == [METER] and ids(OLD_TEMP) == [TEMP]
    for pairs in ({OLD: TEMP}, {"sensor.gas_old": METER}, {OLD: "sensor.nothing"}):
        with pytest.raises(HomeAssistantError, match="rescue_expired"):
            await coordinator.rescue.async_assign(first["id"], pairs)
    with pytest.raises(HomeAssistantError, match="rescue_expired"):
        ids("sensor.gas_old")
    with pytest.raises(HomeAssistantError, match="rescue_expired"):
        coordinator.rescue.successors("0" * 16, OLD)
    hass.states.async_set(METER, "unavailable", {"restored": True})
    assert ids(OLD) == []


async def test_a_choice_that_comes_too_late(hass: HomeAssistant, start: int) -> None:
    """Thrown away meanwhile, or still being put together: nothing is written."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _now(hass, start, list(range(300, 397)))
    first = await coordinator.rescue.async_preview(SOURCE)
    async with coordinator.rescue._choosing:
        with pytest.raises(HomeAssistantError, match="rescue_expired"):
            await coordinator.rescue.async_bring(first["id"])
    roles = usage.async_energy_roles

    async def slow(hass: HomeAssistant) -> dict[str, str]:
        coordinator.rescue._scan = None
        return await roles(hass)

    with (
        patch.object(usage, "async_energy_roles", slow),
        pytest.raises(HomeAssistantError, match="rescue_expired"),
    ):
        await coordinator.rescue.async_assign(first["id"], {OLD: METER})


async def test_no_room_to_put_them_together(hass: HomeAssistant, start: int) -> None:
    """The disk is full just then: said, and what was read stays as it was."""
    coordinator = (await setup_entry(hass)).runtime_data
    await _now(hass, start, list(range(300, 397)))
    first = await coordinator.rescue.async_preview(SOURCE)
    scan = coordinator.rescue._scan
    assert scan is not None
    with closing(sqlite3.connect(scan["work"])) as conn:
        conn.execute("DROP TABLE hours")
    with (
        patch.object(rescue_successors.salvage, "hours", return_value=[]),
        pytest.raises(HomeAssistantError, match="rescue_no_space"),
    ):
        await coordinator.rescue.async_assign(first["id"], {OLD: METER})
    assert coordinator.rescue._scan is scan


async def test_from_influx(hass: HomeAssistant, server: Any, c: Any) -> None:  # noqa: F811
    """An entity that is gone is read from InfluxDB too, each hour with the unit it had."""
    first = _top() - GONE - 200 * HOUR
    old = _meter(first, 50, state=10)
    # the database was lost then: the sum began anew, the reading went on
    old |= _meter(first + 50 * HOUR, 50, state=35000, unit="Wh", one=500)
    # and an hour that is no meter's
    old[first + 99 * HOUR] = {"mean": 3.0, "min": 3.0, "max": 3.0, "unit": "kWh"}
    server.data["ha"] |= {OLD: old, "tibber:energy": _meter(first, 3, state=1)}
    hass.states.async_set(METER, "1222", {"state_class": "total_increasing"})
    was = await _hours(hass, METER)
    shown = await c.rescue.async_preview(rescue_influx.NAME)
    assert list(shown["left"]) == ["external"]
    assert _line(shown, OLD)["hours"] == 99
    shown = await c.rescue.async_assign(shown["id"], {OLD: METER})
    assert _line(shown, OLD)["brought"] == 99
    brought = await c.rescue.async_bring(shown["id"])
    rows = await _hours(hass, METER)
    steps = _steps(rows)
    assert len(rows) == 99 + 100 + 5
    # the new device, and then what its own reading counted while nothing was recorded
    assert [steps.pop(198), steps.pop(98)] == [20.0, 0.0]
    assert set(steps) == {0.5}
    await c.undo.async_undo(brought["undo"]["id"])
    assert await _hours(hass, METER) == was


# ---- the arithmetic ------------------------------------------------------


def _rows(first: int, hours: int, one: float = 0.5, total: float = 0.0) -> list[Any]:
    return [
        {"start": float((first + h) * HOUR), "sum": total + h * one, "state": 5 + h * one}
        | {"last_reset_ts": None, "created_ts": 0.0}
        | dict.fromkeys(("mean", "mean_weight", "min", "max"))
        for h in range(hours)
    ]


def _old(name: str, rows: list[Any], unit: str = "kWh") -> Any:
    old = {"old_id": 1, "statistic_id": name, "unit": unit, "sum": True, "mean_type": 0}
    (line,) = rescue_successors.shown(
        [old],  # type: ignore[list-item]
        {1: (len(rows), rows[0]["start"], rows[-1]["start"])},
        (),
    )
    return old, line, rows


def _target(before: int, **more: Any) -> Any:
    return {
        "statistic_id": METER,
        "unit": "kWh",
        "before": float(before * HOUR),
        "first": {"start_ts": before * HOUR, "state": 30.0, "sum": 0.5, "last_reset_ts": None}
        | {"most": 0.5},
        "carried": 0.0,
        "falls": False,
        "since": 0.0,
        "own": [],
        "fit": (0.0, 0.0),
        "per_day": 12.0,
        "role": None,
        **more,
    }


def test_what_is_older_than_kept_stays_out() -> None:
    target = _target(200, since=50.0 * HOUR)
    put, (line,) = rescue_successors.put_together(target, [_old(OLD, _rows(0, 100))], {}, False)
    assert put is not None and put["rows"][0]["start"] == 50 * HOUR
    # a total that began long before does not stand in the first hour
    assert put["rows"][0]["sum"] == 0.0
    assert (line["brought"], line["aged"], line["empty_days"]) == (50, True, 4)
    target["since"] = 150.0 * HOUR
    put, (line,) = rescue_successors.put_together(target, [_old(OLD, _rows(0, 100))], {}, False)
    assert put is None and (line["brought"], line["aged"]) == (0, True)


def test_never_into_the_time_of_the_successor() -> None:
    """Hours after its first own one stay out, also when the old device ran on."""
    chosen = [_old(OLD, _rows(0, 300))]
    put, (line,) = rescue_successors.put_together(_target(200), chosen, {}, False)
    assert put is not None and len(put["rows"]) == 200
    assert (line["both_days"], line["next"], line["empty_days"]) == (4, METER, 0)
    assert put["shift"] == 99.5  # goes on from 99.5; the first hour of now keeps its 0.5
    put, (line,) = rescue_successors.put_together(_target(0), chosen, {}, False)
    assert put is None and (line["brought"], line["next"]) == (0, METER)


def test_two_over_the_same_time() -> None:
    """One of them comes back, not both and not none."""
    chosen = [_old("sensor.a", _rows(0, 50)), _old("sensor.b", _rows(0, 50, 2.0))]
    put, lines = rescue_successors.put_together(_target(60), chosen, {}, False)
    assert put is not None and len(put["rows"]) == 50
    assert {line["statistic_id"]: line["brought"] for line in lines} == {
        "sensor.a": 50,
        "sensor.b": 0,
    }


def test_a_successor_without_a_total() -> None:
    put, _ = rescue_successors.put_together(
        _target(60, first=None), [_old(OLD, _rows(0, 50))], {}, False
    )
    assert put is not None and put["shift"] == 0.0


def test_a_history_deleted_elsewhere_is_no_use_of_one_hour() -> None:
    """The first total of now is large: it does not stand in the graphs as a jump."""
    first = {"start_ts": 60 * HOUR, "state": 9.0, "sum": 800.0, "last_reset_ts": None, "most": 0.5}
    put, _ = rescue_successors.put_together(
        _target(60, first=first), [_old(OLD, _rows(0, 50))], {}, False
    )
    assert put is not None and put["shift"] == 24.5 - 800


@pytest.mark.parametrize(
    ("then", "now", "far"),
    [(9, 11, False), (9, 310, True), (9, 0, True), (0, 0, False), (None, 5, False)],
)
def test_far_apart(then: Any, now: Any, far: bool) -> None:
    assert rescue_successors._far(then, now) is far


def test_a_wrong_jump_is_no_use_of_a_day() -> None:
    """The meter showed 0 for a moment: the 900 counted once more are left out."""
    rows = [
        {**r, "state": 900 + r["sum"], "sum": r["sum"] + (900 if at >= 60 else 0)}
        for at, r in enumerate(_rows(0, 97))
    ]
    used: Any = rescue_successors._per_day(rows)  # type: ignore[arg-type]
    assert used == pytest.approx(rescue_successors._per_day(_rows(0, 97)))


def test_short_lives_say_nothing_of_a_day() -> None:
    _put, (line,) = rescue_successors.put_together(
        _target(60), [_old(OLD, _rows(0, 20))], {}, False
    )
    assert (line["then"], line["far"]) == (None, False)


def test_another_direction() -> None:
    """Bought and sold energy look alike: the Energy dashboard knows which is which."""
    chosen = [_old(OLD, _rows(0, 50))]
    for now, told in (("return", ("grid", "return")), ("grid", (None, None)), (None, (None, None))):
        _put, (line,) = rescue_successors.put_together(
            _target(60, role=now), chosen, {OLD: "grid"}, False
        )
        assert (line["role"], line["role_now"]) == told


def test_names_with_other_numbers() -> None:
    """Phase 2 does not go in front of phase 1, and a name without a number is fine."""
    names = ["sensor.meter_l2_energy", "sensor.power_l1", "sensor.meter_energy"]
    names.sort(key=lambda n: -rescue_successors.closeness("sensor.meter_l1_energy", n))
    assert names == ["sensor.meter_energy", "sensor.power_l1", "sensor.meter_l2_energy"]


def test_the_cost_of_an_old_meter() -> None:
    olds: Any = [
        {"old_id": n, "statistic_id": name, "unit": "kWh", "sum": True, "mean_type": 0}
        for n, name in enumerate((OLD, f"{OLD}_cost", TRIAL))
    ]
    lines = rescue_successors.shown(olds, {n: (1, 0.0, 0.0) for n in range(3)}, {TRIAL})
    assert [(o["statistic_id"], o["cost"]) for o in lines] == [
        (TRIAL, None),
        (OLD, f"{OLD}_cost"),
        (f"{OLD}_cost", None),
    ]


@pytest.mark.parametrize("legacy", [True, False])
async def test_what_the_energy_dashboard_uses_a_meter_for(
    hass: HomeAssistant, legacy: bool
) -> None:
    both = {"stat_energy_from": "sensor.in", "stat_energy_to": "sensor.out"}
    grid = (
        {
            "flow_from": [{"stat_energy_from": "sensor.in"}],
            "flow_to": [{"stat_energy_to": "sensor.out"}],
        }
        if legacy
        else both
    )
    sources = [
        {"type": "grid", **grid},
        {"type": "solar", "stat_energy_from": "sensor.sun"},
        {"type": "battery", **both},
    ]

    class Manager:
        data = {"energy_sources": sources[:2] + [{"type": "gas", "stat_energy_from": "sensor.gas"}]}

    async def manager(_hass: HomeAssistant) -> Any:
        return Manager

    with patch("homeassistant.components.energy.data.async_get_manager", manager):
        assert await usage.async_energy_roles(hass) == {
            "sensor.in": "grid",
            "sensor.out": "return",
            "sensor.sun": "solar",
        }
    with patch("homeassistant.components.energy.data.async_get_manager", side_effect=ValueError):
        assert await usage.async_energy_roles(hass) == {}


async def test_energy_roles_since_2027_1(hass: HomeAssistant) -> None:
    """A source names its resource and its type; a gas meter is a meter too, but not of the grid."""

    class Manager:
        data = {
            "sources": [
                {
                    "resource": "electricity",
                    "type": "meter",
                    "stat_energy_from": "sensor.in",
                    "stat_energy_to": "sensor.out",
                },
                # a connection that only feeds in
                {
                    "resource": "electricity",
                    "type": "meter",
                    "stat_energy_from": None,
                    "stat_energy_to": "sensor.out2",
                },
                {"resource": "electricity", "type": "production", "stat_energy_from": "sensor.sun"},
                {
                    "resource": "electricity",
                    "type": "storage",
                    "stat_energy_from": "sensor.battery_out",
                    "stat_energy_to": "sensor.battery_in",
                },
                {"resource": "gas", "type": "meter", "stat_energy_from": "sensor.gas"},
            ],
            "devices": [],
            "fixed_costs": [],
        }

    async def manager(_hass: HomeAssistant) -> Any:
        return Manager

    with patch("homeassistant.components.energy.data.async_get_manager", manager):
        assert await usage.async_energy_roles(hass) == {
            "sensor.in": "grid",
            "sensor.out": "return",
            "sensor.out2": "return",
            "sensor.sun": "solar",
        }
