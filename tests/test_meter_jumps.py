"""Tests for hours in which a meter seems to have used too much (meter_jumps.py)."""

from __future__ import annotations

from datetime import timedelta
import random
from typing import Any
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
import pytest
from sqlalchemy import text

from custom_components.storage_manager import database, meter_jumps, safety, statistics_check, undo
from custom_components.storage_manager.const import DOMAIN

from .conftest import setup_entry
from .helpers import _ws, full_disk
from .test_influx import _sql
from .test_rescue import HOUR, _top

pytestmark = pytest.mark.usefixtures("prepared_hass")

POWER, COST, GAS = "sensor.power_meter", "sensor.power_meter_cost", "sensor.gas_meter"
HOURS = 400
AT = 300


def _readings(seed: int = 1, hours: int = HOURS, start: float = 5000.0) -> list[float]:
    """What the display of a meter says each minute: little use, and a heavy hour now and then."""
    rnd = random.Random(seed)
    out, total = [], start
    for hour in range(hours):
        use = rnd.choice([0.2, 0.3, 0.5, 2.5])
        for _ in range(60):
            total += use / 60
            out.append(total)
        if hour % 24 == 3:
            total += 0.0
    return out


def _compiled(readings: list[float]) -> list[meter_jumps.Hour]:
    """The hours as Home Assistant's sensor recorder makes them (total_increasing)."""
    rows, total, old, new = [], 0.0, None, None
    for minute, value in enumerate(readings):
        if old is None:
            old = value
        elif value < 0.9 * new:
            total, old = total + new - old, 0.0
        new = value
        if minute % 60 == 59:
            rows.append((float(minute // 60 * HOUR), new, total + new - old))
    return rows


def _broken(readings: list[float], first: int, minutes: int, turn: Any) -> list[float]:
    return [turn(v) if first <= i < first + minutes else v for i, v in enumerate(readings)]


@pytest.mark.parametrize(
    ("minutes", "turn"),
    [
        pytest.param(1, lambda v: 0.0, id="0 for a moment"),
        pytest.param(200, lambda v: 0.0, id="0 for hours"),
        pytest.param(1, lambda v: v / 2, id="half"),
        pytest.param(1, lambda v: v * 10, id="ten times"),
        pytest.param(200, lambda v: v * 10, id="ten times for hours"),
    ],
)
def test_found(minutes: int, turn: Any) -> None:
    """Each way a reading can be off for a while is found, where it was, and how much it was."""
    readings = _readings()
    good = _compiled(readings)
    rows = _compiled(_broken(readings, AT * 60 + 20, minutes, turn))
    (jump,) = meter_jumps.find(rows)
    assert jump["first"] < jump["at"] <= jump["last"]
    assert jump["first"] == AT - 1
    assert jump["last"] == AT + (minutes + 20) // 60
    assert rows[-1][2] - jump["extra"] == pytest.approx(good[-1][2])


@pytest.mark.parametrize(
    "readings",
    [
        pytest.param(_readings(), id="a meter"),
        pytest.param([v % 7 for v in _readings()], id="starts again at 0 often"),
        # the old one is taken out, a new one begins at 3
        pytest.param(_readings(hours=200) + _readings(2, 200, 3.0), id="another device"),
        pytest.param([5000.0] * 60 * HOURS, id="never used"),
        pytest.param([0.0] * 60 * HOURS, id="always 0"),
        # away for days: all of it stands in one hour, and was used
        pytest.param(
            [5000.0] * 60 * 72 + [v + 90 for v in _readings()], id="came back with the use of days"
        ),
        pytest.param([], id="nothing"),
    ],
)
def test_not_a_jump(readings: list[float]) -> None:
    """What really was used, and what a new beginning is, stays alone."""
    assert meter_jumps.find(_compiled(readings)) == []


def test_too_little_to_tell() -> None:
    """Without enough normal hours nobody can say what is normal; hours without reading pass."""
    rows = _compiled(_broken(_readings(hours=20), 600, 1, lambda v: 0.0))
    assert meter_jumps.find(rows) == []
    rows = _compiled(_broken(_readings(), AT * 60, 1, lambda v: 0.0))
    rows[AT] = (rows[AT][0], None, rows[AT][2])
    (jump,) = meter_jumps.find(rows)
    assert jump["last"] == AT + 1


async def _meter(
    hass: HomeAssistant, name: str, readings: list[float], *, price: float = 1.0, unit: str = "kWh"
) -> None:
    """A meter in the database, its last hour just over; of the last ten hours 5-minute rows."""
    start = _top() - len(readings) // 60 * HOUR
    rows = _compiled(readings)
    fine: list[dict[str, Any]] = []
    old: float | None = None
    new = total = 0.0
    for minute, value in enumerate(readings):
        if old is None:
            old = value
        elif value < 0.9 * new:
            total, old = total + new - old, 0.0
        new = value
        if minute % 5 == 4 and minute >= len(readings) - 600 - 6000:
            fine.append(
                {
                    "s": name,
                    "at": start + (minute - 4) * 60,
                    "v": new,
                    "t": (total + new - old) * price,
                }
            )
    insert = (
        "INSERT INTO {} (metadata_id, start_ts, created_ts, state, sum) SELECT id, :at, :at, :v, :t "
        "FROM statistics_meta WHERE statistic_id = :s"
    )
    await _sql(
        hass,
        (
            "INSERT INTO statistics_meta (statistic_id, source, unit_of_measurement, has_sum, "
            "mean_type) VALUES (:s, 'recorder', :u, :yes, 0)",
            {"s": name, "u": unit, "yes": True},
        ),
        (
            insert.format("statistics"),
            [{"s": name, "at": start + at, "v": v, "t": t * price} for at, v, t in rows],
        ),
        (insert.format("statistics_short_term"), fine),
    )


async def _sums(hass: HomeAssistant, name: str, table: str = "statistics") -> list[float]:
    return await database.async_read(
        hass,
        lambda s: [
            row[0]
            for row in s.execute(
                text(
                    f"SELECT x.sum FROM {table} x JOIN statistics_meta m ON m.id = x.metadata_id "
                    "WHERE m.statistic_id = :s ORDER BY x.start_ts"
                ),
                {"s": name},
            )
        ],
    )


@pytest.fixture
async def c(hass: HomeAssistant) -> Any:
    return (await setup_entry(hass)).runtime_data


async def _statistics(c: Any) -> Any:
    checks = (await c.health.async_health())["database"]["checks"]
    return next(check for check in checks if check["key"] == "statistics")


@pytest.mark.parametrize("minutes", [1, 200])
async def test_correct_and_undo(
    hass: HomeAssistant, hass_ws_client: Any, c: Any, minutes: int
) -> None:
    """The hour and all later totals are right again, also of the cost; Undo puts all back."""
    readings = _readings()
    bad = _broken(readings, AT * 60 + 20, minutes, lambda v: 0.0)
    for name, values, price, unit in (
        (POWER, readings, 1.0, "kWh"),
        (COST, readings, 0.3, "EUR"),
    ):
        await _meter(hass, name, values, price=price, unit=unit)
    wanted = {
        (name, table): await _sums(hass, name, table)
        for name in (POWER, COST)
        for table in ("statistics", "statistics_short_term")
    }
    await _sql(
        hass,
        ("DELETE FROM statistics", {}),
        ("DELETE FROM statistics_short_term", {}),
        ("DELETE FROM statistics_meta", {}),
    )
    await _meter(hass, POWER, bad)
    await _meter(hass, COST, bad, price=0.3, unit="EUR")
    await _meter(hass, GAS, _readings(3))
    # the reading of the cost goes on: Home Assistant adds the whole reading to it
    await _sql(hass, ("UPDATE statistics SET state = sum WHERE metadata_id = 2", {}))
    hass.data["energy"] = {"cost_sensors": {POWER: COST}}
    before = {key: await _sums(hass, *key) for key in wanted}
    client = await hass_ws_client(hass)

    async def ask(what: str, **more: Any) -> Any:
        return (await _ws(client, {"type": f"{DOMAIN}/{what}", **more}))["result"]

    check = await _statistics(c)
    assert check["status"] == "warning"
    (jump,) = check["values"]["jumps"]["items"]
    assert (jump["statistic_id"], check["values"]["jumps"]["count"]) == (POWER, 1)
    assert jump["use"] == pytest.approx(5000, rel=0.1)
    which = {"metadata_id": jump["metadata_id"], "at": jump["at"]}
    shown = await ask("meter_jump", **which)
    assert len(shown["hours"]) == 12
    assert max(h["now"] for h in shown["hours"]) == jump["use"]
    assert max(h["then"] for h in shown["hours"]) < 20
    assert shown["day_now"] > 5000 > 100 > shown["day_then"] > 0
    assert shown["cost"]["now"] > 1000 > 30 > shown["cost"]["then"] > 0

    done = await ask("meter_jump_correct", **which)
    for (name, table), sums in wanted.items():
        found = await _sums(hass, name, table)
        if minutes == 1:
            assert found == pytest.approx(sums, abs=0.5), (name, table)
        # while the meter said 0 nothing was counted: that use stands in the hour it came back
        assert found[-1] == pytest.approx(sums[-1], abs=0.5), (name, table)
        assert all(b >= a - 1e-6 for a, b in zip(found, found[1:], strict=False)), (name, table)
    check = await _statistics(c)
    assert check["values"]["jumps"] == {"items": [], "count": 0, "hidden": 0}
    with pytest.raises(HomeAssistantError, match="jump_gone"):
        await c.meter_jumps.async_correct(**which)

    preview = await ask("undo_preview", undo_id=done["undo"]["id"])
    assert preview["corrected"] == {"statistic_id": POWER, "at": jump["at"]}
    await c.undo.async_undo(done["undo"]["id"])
    for key, sums in before.items():
        assert await _sums(hass, *key) == pytest.approx(sums)
    assert (await _statistics(c))["values"]["jumps"]["count"] == 1
    # the same once more adds nothing twice
    path = undo.path_for(hass.config.config_dir, done["undo"]["id"])
    assert undo.head(path)["format"] == 4  # 2.2 does not know it and refuses
    header = undo.describe(path)
    assert await c.meter_jumps.async_revert(header["spec"]["corrected"], 0) == 0
    assert await _sums(hass, POWER) == pytest.approx(before[(POWER, "statistics")])


async def _one(hass: HomeAssistant, c: Any) -> dict[str, Any]:
    await _meter(hass, POWER, _broken(_readings(), AT * 60 + 20, 1, lambda v: 0.0))
    (jump,) = (await c.meter_jumps.async_list())["items"]
    return {"metadata_id": jump["metadata_id"], "at": jump["at"]}


async def test_taken_for_right(hass: HomeAssistant, hass_ws_client: Any, c: Any) -> None:
    """One that is right is no longer reported, also after a restart, and can be shown again."""
    which = await _one(hass, c)
    client = await hass_ws_client(hass)

    async def hide(hidden: bool) -> Any:
        msg = {"type": f"{DOMAIN}/meter_jump_hide", **which, "hidden": hidden}
        checks = (await _ws(client, msg))["result"]["database"]["checks"]
        return next(x for x in checks if x["key"] == "statistics")

    check = await hide(True)
    jumps = check["values"]["jumps"]
    assert (jumps["count"], jumps["hidden"], jumps["items"][0]["hidden"]) == (0, 1, True)
    assert (await c.meter_jumps.async_preview(**which))["hidden"] is True
    data = c.store.data
    assert type(data).from_dict(data.as_dict()).jumps_fine == data.jumps_fine != []
    assert (await hide(False))["values"]["jumps"]["count"] == 1


async def test_what_keeps_it_from_running(hass: HomeAssistant, c: Any) -> None:
    """Nothing is written when a safety step fails or the sums changed since."""
    which = await _one(hass, c)
    before = await _sums(hass, POWER)
    with patch.object(c.safety, "async_safety", side_effect=safety.SafetyError("damaged")):
        assert (await c.meter_jumps.async_correct(**which))["blocked"] == "damaged"
    with (
        patch.object(c, "async_schema", return_value={"ok": False}),
        pytest.raises(HomeAssistantError, match="schema_unknown"),
    ):
        await c.meter_jumps.async_correct(**which)
    plan, calls = meter_jumps.plan, []

    def once(*args: Any) -> Any:
        calls.append(args)
        return plan(*args) if len(calls) < 2 else None

    with (
        patch.object(meter_jumps, "plan", once),
        pytest.raises(HomeAssistantError, match="jump_gone"),
    ):
        await c.meter_jumps.async_correct(**which)
    assert await _sums(hass, POWER) == before
    assert c.store.data.history[-1]["details"]["failed"] == "jump_gone"
    assert c.store.data.running is None
    with pytest.raises(HomeAssistantError, match="jump_gone"):
        await c.meter_jumps.async_preview(metadata_id=999, at=0)


@pytest.mark.parametrize("how", ["renamed", "another unit", "hours deleted", "imported"])
async def test_undo_of_what_changed(hass: HomeAssistant, c: Any, how: str) -> None:
    """A new name is followed; a statistic that is no longer as it was left stays as it is."""
    before = None
    which = await _one(hass, c)
    before = await _sums(hass, POWER)
    done = await c.meter_jumps.async_correct(**which)
    change = {
        "renamed": "UPDATE statistics_meta SET statistic_id = 'sensor.new'",
        "another unit": "UPDATE statistics_meta SET unit_of_measurement = 'Wh'",
        "hours deleted": f"DELETE FROM statistics WHERE start_ts < {which['at']}",
        "imported": f"UPDATE statistics SET sum = sum + 99999 WHERE start_ts >= {which['at']}",
    }[how]
    await _sql(hass, (change, {}))
    if how == "renamed":
        c.store.data.renamed = [[POWER, "sensor.new", float(_top() + 9 * HOUR)]]
    name = "sensor.new" if how == "renamed" else POWER
    was = await _sums(hass, name)
    result = await c.undo.async_undo(done["undo"]["id"])
    assert result["changed"] == (how != "renamed")
    assert await _sums(hass, name) == (pytest.approx(before) if how == "renamed" else was)


@pytest.mark.parametrize(
    ("price", "then"),
    [
        # not touched by the jump
        pytest.param("SELECT 0.3", None, id="cost went on"),
        pytest.param("free", "stays", id="price unknown"),
        pytest.param("odd", "stays", id="something else"),
    ],
)
async def test_cost_that_cannot_be_told(
    hass: HomeAssistant, c: Any, price: str, then: str | None
) -> None:
    """Only a cost that jumped by the use times the price is corrected; else it is named."""
    which = await _one(hass, c)
    good = _readings()
    await _meter(hass, COST, good, price=0.3, unit="EUR")
    hour = which["at"]
    if price == "free":
        await _sql(
            hass,
            (f"UPDATE statistics SET sum = 0 WHERE metadata_id = 2 AND start_ts < {hour}", {}),
            (f"UPDATE statistics SET sum = 9 WHERE metadata_id = 2 AND start_ts >= {hour}", {}),
        )
    elif price == "odd":
        await _sql(
            hass,
            (
                "UPDATE statistics SET sum = sum + 90000 "
                f"WHERE metadata_id = 2 AND start_ts >= {hour}",
                {},
            ),
        )
    hass.data["energy"] = {"cost_sensors": {POWER: COST}}
    was = await _sums(hass, COST)
    cost = (await c.meter_jumps.async_preview(**which))["cost"]
    if then is None:
        assert cost is None
    else:
        assert (cost["statistic_id"], cost["then"]) == (COST, None)
    await c.meter_jumps.async_correct(**which)
    assert await _sums(hass, COST) == was
    # a cost sensor without statistics says nothing
    hass.data["energy"] = {"cost_sensors": {POWER: "sensor.none"}}
    assert meter_jumps._cost_sensors(hass)


@pytest.mark.parametrize(
    ("step", "back", "left"),
    [
        pytest.param(4000, True, 0, id="as it was left"),
        pytest.param(9000, False, 0, id="taken back already"),
        pytest.param(-1000, False, 1, id="changed downwards"),
        pytest.param(14000, False, 1, id="changed upwards"),
    ],
)
async def test_only_what_is_as_it_was_left_is_taken_back(
    hass: HomeAssistant, c: Any, step: int, back: bool, left: int
) -> None:
    """Also for a meter that used about as much in these hours as the jump was."""
    await _meter(hass, POWER, [0.0] * 60 * 4)
    start = _top() - 4 * HOUR
    later = f"start_ts >= {start + 2 * HOUR}"
    await _sql(hass, (f"UPDATE statistics SET sum = {100 + step} WHERE {later}", {}))
    was = await _sums(hass, POWER)
    done: Any = {
        "statistic_id": POWER,
        "metadata_id": 1,
        "unit": "kWh",
        "hours": [],
        "short": [],
        "start": float(start + HOUR),
        "later": float(start + 2 * HOUR),
        "by": -5000.0,
        "step": 4100.0,
    }
    assert await c.meter_jumps.async_revert([done], 0) == left
    assert await _sums(hass, POWER) == ([*was[:2], *(v + 5000 for v in was[2:])] if back else was)


async def test_price_of_a_cost_that_began_long_ago(hass: HomeAssistant, c: Any) -> None:
    """The price comes from what was paid in the month before, not from the whole total."""
    which = await _one(hass, c)
    bad = _broken(_readings(), AT * 60 + 20, 1, lambda v: 0.0)
    await _meter(hass, COST, bad, price=0.3, unit="EUR")
    hass.data["energy"] = {"cost_sensors": {POWER: COST}}
    wanted = (await c.meter_jumps.async_preview(**which))["cost"]
    assert wanted["then"] < 30 < 1000 < wanted["now"]
    await _sql(hass, ("UPDATE statistics SET sum = sum + 50000 WHERE metadata_id = 2", {}))
    assert (await c.meter_jumps.async_preview(**which))["cost"] == pytest.approx(wanted)


def test_the_use_of_a_day() -> None:
    """From its first hour to its last, by the local clock."""
    noon = dt_util.start_of_local_day(dt_util.now() - timedelta(days=3)).timestamp() + 12 * HOUR
    first = int(noon) - 36 * HOUR
    rows = [(float(first + h * HOUR), None, float(h * h)) for h in range(72)]
    # the day is hours 24 to 47; what the first of them used began at the hour before
    assert meter_jumps._of_day(rows, [r[2] for r in rows], noon) == 47**2 - 23**2


async def test_not_readable(hass: HomeAssistant, c: Any) -> None:
    """The check goes on without them."""
    with patch.object(meter_jumps, "_all", side_effect=ValueError):
        assert (await _statistics(c))["values"]["jumps"] is None
    assert statistics_check.Report.__annotations__["jumps"]


async def test_no_correction_whose_undo_cannot_be_noted(hass: HomeAssistant, c: Any) -> None:
    """Nothing is written, and the Undo file goes again."""
    jump = await _one(hass, c)
    before = await _sums(hass, POWER)
    with full_disk(), pytest.raises(HomeAssistantError, match="not_saved"):
        await c.meter_jumps.async_correct(jump["metadata_id"], jump["at"])
    assert await _sums(hass, POWER) == before and c.store.data.running is None
    assert not list(undo.undo_dir(hass.config.config_dir).glob("*"))
