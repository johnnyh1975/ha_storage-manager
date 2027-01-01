"""Tests for bringing statistics back from the copy in InfluxDB (rescue_influx.py)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from copy import deepcopy
import sqlite3
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
import pytest

from custom_components.storage_manager import rescue, rescue_fit, rescue_influx, rescue_sources
from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.influx_client import InfluxClient, InfluxError

from .conftest import setup_entry
from .fake_influx import FakeInflux
from .helpers import _ws
from .test_influx import _connected
from .test_rescue import HOUR, METER, TEMP, _hours, _today, _top

pytestmark = pytest.mark.usefixtures("socket_enabled", "prepared_hass")

OLD = 100
GONE = 10 * 24 * HOUR


def _meter(
    start: int, hours: int, *, state: float, total: float = 0.0, unit: str = "kWh", one: float = 0.5
) -> dict[int, dict[str, Any]]:
    """A meter that counts ``one`` an hour."""
    return {
        start + h * HOUR: {"state": state + h * one, "sum": total + h * one, "unit": unit}
        for h in range(hours)
    }


def _warm(start: int, hours: int, unit: str = "°C", **more: float) -> dict[int, dict[str, Any]]:
    return {
        start + h * HOUR: {"mean": 20.0, "min": 19.0, "max": 21.0, "unit": unit, **more}
        for h in range(hours)
    }


@pytest.fixture
async def server() -> AsyncIterator[FakeInflux]:
    """What the copy holds: until ten days ago, and the hours of now."""
    begins = _top() - 5 * HOUR
    first = _top() - GONE - OLD * HOUR
    held = {
        # its display went on by 20 until now
        METER: {**_meter(first, OLD, state=1150), **_meter(begins, 5, state=1219.5)},
        TEMP: {**_warm(first, OLD), **_warm(begins, 5)},
    }
    fake = FakeInflux(1, data={"ha": held})
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture
async def c(hass: HomeAssistant, server: FakeInflux) -> Any:
    coordinator = (await setup_entry(hass)).runtime_data
    _connected(hass, server)
    await _today(hass)
    return coordinator


def _nothing_left(hass: HomeAssistant) -> None:
    assert not list(rescue.work_dir(hass.config.config_dir).glob("*"))


async def test_from_influx(
    hass: HomeAssistant, hass_ws_client: Any, server: FakeInflux, c: Any
) -> None:
    """The hours come back in front, the meter runs on, and InfluxDB stays as it is."""
    begins = _top() - 5 * HOUR
    server.data["ha"] |= {
        "sensor.gone": _warm(begins - GONE, 3),
        "tibber:energy": _meter(begins - GONE, 3, state=1),
    }
    was = deepcopy(server.data)
    before = (await _hours(hass, METER), await _hours(hass, TEMP))
    client = await hass_ws_client(hass)

    async def ask(what: str, **more: Any) -> Any:
        return (await _ws(client, {"type": f"{DOMAIN}/{what}", **more}))["result"]

    assert (await ask("rescue_sources"))["sources"] == []
    assert not server.calls, "only the choice asks InfluxDB"
    found = await ask("rescue_sources", backups=True)
    assert found["influx_away"] is False
    (source,) = found["sources"]
    assert (source["kind"], source["until"]) == ("influx", _top() - GONE - HOUR)
    # it stopped ten days ago
    assert source["short"] == 9
    # nobody knows how much there is: the copy was made by another installation
    assert source["need"] == 0
    c.store.data.influx |= {"since": float(_top() - GONE - OLD * HOUR), "statistics": 2}
    (source,) = (await ask("rescue_sources", backups=True))["sources"]
    assert source["need"] == 2 * OLD * rescue_influx.HOUR_BYTES

    preview = await ask("rescue_preview", name=source["name"])
    assert (preview["statistics"], preview["hours"], preview["bad"]) == (2, 2 * OLD, 0)
    assert {k: v["names"] for k, v in preview["left"].items()} == {
        "external": ["tibber:energy"],
    }
    assert [(o["statistic_id"], o["hours"]) for o in preview["olds"]] == [("sensor.gone", 3)]
    brought = await ask("rescue_statistics", scan=preview["id"])
    assert brought["done"] and brought["hours"] == 2 * OLD
    sums = [row[1] for row in await _hours(hass, METER)]
    # 20 by the display between the last hour of the copy and the first of now
    assert sums == [h / 2 for h in range(OLD)] + [69.5 + h / 2 for h in range(5)]
    await c.undo.async_undo(brought["undo"]["id"])
    assert (await _hours(hass, METER), await _hours(hass, TEMP)) == before
    assert server.data == was and not server.writes
    _nothing_left(hass)


async def test_the_copy_of_several_databases(
    hass: HomeAssistant, server: FakeInflux, c: Any
) -> None:
    """A database was lost before: the sum began anew in the copy, and runs on here."""
    first = _top() - GONE - OLD * HOUR
    held = server.data["ha"][METER]
    # three days before, with a display that counted 10 in between
    held |= _meter(first - 120 * HOUR, 48, state=1116.5, total=5000)
    preview = await c.rescue.async_preview(rescue_influx.NAME)
    assert preview["hours"] == 2 * OLD + 48
    await c.rescue.async_bring(preview["id"])
    sums = [row[1] for row in await _hours(hass, METER)]
    assert sums == [h / 2 for h in range(48)] + [33.5 + h / 2 for h in range(OLD)] + [
        103 + h / 2 for h in range(5)
    ]


def _rows(*rows: tuple[float, float | None]) -> list[Any]:
    return [
        {"start": n * HOUR, "sum": total, "state": state, "last_reset_ts": None}
        for n, (total, state) in enumerate(rows)
    ]


@pytest.mark.parametrize(
    ("rows", "falls", "wanted"),
    [
        pytest.param([], False, [], id="nothing"),
        pytest.param([(1, 1), (2, 2)], False, [1, 2], id="one database"),
        # a meter that feeds in and takes out counts backwards: that is no new beginning
        pytest.param([(5, 5), (3, 3), (4, 4)], True, [5, 3, 4], id="counts backwards"),
        pytest.param([(5, None), (3, None)], True, [5, 3], id="counts backwards unseen"),
        pytest.param([(5, 15), (6, 16), (0, 17), (1, 18)], True, [5, 6, 7, 8], id="display ran on"),
        pytest.param([(5, None), (6, None), (1, None)], False, [5, 6, 7], id="no display"),
        # lost twice
        pytest.param(
            [(5, 15), (6, 16), (0, 17), (1, 18), (0, 19)], False, [5, 6, 7, 8, 9], id="twice"
        ),
    ],
)
def test_one_total(rows: Any, falls: bool, wanted: list[float]) -> None:
    """Sums that began anew run on."""
    assert [row["sum"] for row in rescue_fit.one_total(_rows(*rows), falls)] == wanted


async def test_renamed(hass: HomeAssistant, server: FakeInflux, c: Any) -> None:
    """Hours under an old name go to the statistic they belong to, hour by hour."""
    held = server.data["ha"]
    first = _top() - GONE - OLD * HOUR
    turn = first + 50 * HOUR
    whole = held.pop(TEMP)
    # renamed half way, and the copy took the last ten hours before it along
    held["sensor.before"] = {t: p for t, p in whole.items() if t < turn}
    held[TEMP] = {t: p for t, p in whole.items() if t >= turn - 10 * HOUR}
    # the old name was given to another entity afterwards, which is gone by now
    held["sensor.before"] |= _warm(turn + 20 * HOUR, 3, unit="%")
    c.store.data.renamed = [["sensor.before", TEMP, float(turn)]]
    preview = await c.rescue.async_preview(rescue_influx.NAME)
    lines = {i["statistic_id"]: i["rows"] for i in preview["items"]}
    assert lines == {METER: OLD, TEMP: OLD}
    assert "unit" not in preview["left"]


async def test_units_and_kinds(hass: HomeAssistant, server: FakeInflux, c: Any) -> None:
    """Each hour has its own unit; what does not fit what is there now stays out."""
    held = server.data["ha"]
    first = _top() - GONE - OLD * HOUR
    for at, point in held[METER].items():
        if at < first + 40 * HOUR:
            point.update(unit="Wh", state=point["state"] * 1000, sum=point["sum"] * 1000)
    for at, point in held[TEMP].items():
        if at < first + 10 * HOUR:
            point["unit"] = "%"
        elif at < first + 20 * HOUR:
            point["mean_weight"] = 1.0
    preview = await c.rescue.async_preview(rescue_influx.NAME)
    lines = {i["statistic_id"]: i["rows"] for i in preview["items"]}
    assert lines == {METER: OLD, TEMP: OLD - 20}
    assert preview["converted"] == 1
    assert preview["left"] == {"unit": {"count": 1, "names": [TEMP]}}
    await c.rescue.async_bring(preview["id"])
    sums = [row[1] for row in await _hours(hass, METER)]
    assert sums == pytest.approx([h / 2 for h in range(OLD)] + [69.5 + h / 2 for h in range(5)])


async def test_without_an_hour_yet(hass: HomeAssistant, server: FakeInflux, c: Any) -> None:
    """A statistic that has no hour of its own yet is named, and waits."""
    server.data["ha"]["sensor.new"] = _warm(_top() - GONE, 3)
    with patch.object(
        rescue,
        "_now",
        lambda session, now=rescue._now: {
            **now(session),
            "sensor.new": {
                "id": 99,
                "unit": "°C",
                "has_sum": False,
                "mean_type": 1,
                "first": None,
                "carry": None,
                "gaps": [],
            },
        },
    ):
        preview = await c.rescue.async_preview(rescue_influx.NAME)
    assert preview["left"] == {"new": {"count": 1, "names": ["sensor.new"]}}


async def test_only_what_can_be_missing_is_read(
    hass: HomeAssistant, server: FakeInflux, c: Any
) -> None:
    """Without a gap nothing behind the first hour of now is asked for."""
    await c.rescue.async_preview(rescue_influx.NAME)
    asked = [q for q in server.queries if 'SELECT "mean", "mean_weight"' in q or '"unit"' in q]
    assert asked
    assert all(int(q.split("time < ")[1].split("s")[0]) <= _top() - 5 * HOUR for q in asked)


async def test_sources(hass: HomeAssistant, server: FakeInflux, c: Any) -> None:
    """What the choice says about the copy."""

    async def look() -> Any:
        return await c.rescue.async_sources(backups=True)

    # version 3 is asked in small steps, and its newest hour is still the right one
    server.longest = 20 * 86400
    (source,) = (await look())["sources"]
    assert source["until"] == _top() - GONE - HOUR
    server.longest = None
    # only what there is now: it can still fill gaps
    for hours in server.data["ha"].values():
        for at in [t for t in hours if t < _top() - GONE]:
            del hours[at]
    (source,) = (await look())["sources"]
    assert (source["until"], source["short"]) == (None, None)
    server.data["ha"].clear()
    assert (await look())["sources"] == []

    async def slow(*_: Any) -> None:
        await asyncio.sleep(60)

    with (
        patch.object(rescue_influx, "LOOK_TIMEOUT", 0.01),
        patch.object(InfluxClient, "async_newest", slow),
    ):
        (source,) = (await look())["sources"]
    assert source["until"] is None
    await server.stop()
    found = await look()
    assert (found["sources"], found["influx_away"]) == ([], True)
    with pytest.raises(HomeAssistantError, match="rescue_influx"):
        await c.rescue.async_preview(rescue_influx.NAME)
    await server.start()


async def test_not_connected(hass: HomeAssistant, server: FakeInflux) -> None:
    """Without InfluxDB there is nothing to ask, and nothing to say about it."""
    coordinator = (await setup_entry(hass)).runtime_data
    found = await coordinator.rescue.async_sources(backups=True)
    assert (found["sources"], found["influx_away"]) == ([], False)
    with pytest.raises(HomeAssistantError, match="rescue_gone"):
        await coordinator.rescue.async_preview(rescue_influx.NAME)


@pytest.mark.parametrize(
    ("where", "raises", "reason"),
    [
        ("async_points", InfluxError("unreachable"), "rescue_influx"),
        ("async_points", asyncio.CancelledError(), None),
    ],
)
async def test_ends_half_way(
    hass: HomeAssistant, server: FakeInflux, c: Any, where: str, raises: Any, reason: str | None
) -> None:
    """Nothing is left behind, and a cancelled task stays cancelled."""
    with (
        patch.object(InfluxClient, where, side_effect=raises),
        pytest.raises(HomeAssistantError if reason else asyncio.CancelledError, match=reason),
    ):
        await c.rescue.async_preview(rescue_influx.NAME)
    _nothing_left(hass)


async def test_no_room(hass: HomeAssistant, server: FakeInflux, c: Any) -> None:
    """A full disk ends the reading before it is full."""
    with (
        patch.object(rescue_influx.shutil, "disk_usage", return_value=SimpleNamespace(free=1)),
        pytest.raises(HomeAssistantError, match="rescue_no_space"),
    ):
        await c.rescue.async_preview(rescue_influx.NAME)
    with (
        patch.object(rescue_influx._File, "create", side_effect=sqlite3.OperationalError),
        pytest.raises(HomeAssistantError, match="rescue_no_space"),
    ):
        await c.rescue.async_preview(rescue_influx.NAME)
    _nothing_left(hass)


async def test_connection_goes_meanwhile(hass: HomeAssistant, server: FakeInflux, c: Any) -> None:
    """InfluxDB was disconnected between the choice and the reading."""
    connection = await c.influx.async_connection()
    with (
        patch.object(c.influx, "async_connection", side_effect=[connection, None]),
        pytest.raises(HomeAssistantError, match="rescue_gone"),
    ):
        await c.rescue.async_preview(rescue_influx.NAME)


async def test_stop(hass: HomeAssistant, server: FakeInflux, c: Any) -> None:
    """Stop ends a wait for an answer that does not come."""
    waits = asyncio.Event()

    async def never(*_: Any) -> None:
        waits.set()
        await asyncio.Event().wait()

    with patch.object(InfluxClient, "async_points", never):
        reading = hass.async_create_task(c.rescue.async_preview(rescue_influx.NAME))
        await asyncio.wait_for(waits.wait(), 10)
        assert c.rescue.status()["step"] == "fetch"
        await asyncio.wait_for(c.rescue.async_stop_reading(), 10)
        with pytest.raises(HomeAssistantError, match="rescue_stopped"):
            await reading
    # between two questions
    totals = InfluxClient.async_totals

    async def then_stop(self: InfluxClient, start: float, end: float) -> Any:
        found = await totals(self, start, end)
        c.rescue._stop.set()
        return found

    with (
        patch.object(InfluxClient, "async_totals", then_stop),
        pytest.raises(HomeAssistantError, match="rescue_stopped"),
    ):
        await c.rescue.async_preview(rescue_influx.NAME)
    _nothing_left(hass)


def test_name_is_no_file() -> None:
    """A file in the configuration folder can never be taken for the copy."""
    assert ":" in rescue_influx.NAME and not rescue_influx.NAME.startswith("backup:")
    assert rescue_sources.Source.__annotations__["kind"]
