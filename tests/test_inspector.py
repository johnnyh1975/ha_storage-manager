"""The detail sheet: drivers, raw rows, writers in a period, the busiest hour."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import time
from unittest.mock import patch
from zoneinfo import ZoneInfo

from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_add_external_statistics
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.recorder import get_instance, session_scope
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from sqlalchemy import text

from custom_components.storage_manager import (
    activity,
    database,
)
from custom_components.storage_manager import coordinator as coord_mod
from custom_components.storage_manager.const import DOMAIN

from .conftest import setup_entry
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("prepared_hass")


async def _record(hass: HomeAssistant) -> None:
    # state stays, attributes change: attribute-only updates
    for i in range(30):
        hass.states.async_set("sensor.chatty", "on", {"rssi": -40 - i, "label": "fixed" * 20})
    for i in range(10):
        hass.states.async_set("sensor.counter", str(i))
    # two entities with identical attributes share one attribute row
    hass.states.async_set("sensor.twin_a", "1", {"same": "y" * 300})
    hass.states.async_set("sensor.twin_b", "2", {"same": "y" * 300})
    hass.bus.async_fire("custom_event", {"x": 1})
    await async_wait_recording_done(hass)


BERLIN = ZoneInfo("Europe/Berlin")


async def _rows_at(hass: HomeAssistant, entity_id: str, when: datetime, n: int) -> None:
    """``n`` recorded rows of ``entity_id``, all moved to ``when``."""
    for i in range(n):
        hass.states.async_set(entity_id, str(i))
    await async_wait_recording_done(hass)
    instance = get_instance(hass)

    def _move() -> None:
        with session_scope(session=instance.get_session()) as session:
            session.execute(
                text(
                    "UPDATE states SET last_updated_ts = :ts WHERE metadata_id = "
                    "(SELECT metadata_id FROM states_meta WHERE entity_id = :e)"
                ),
                {"ts": when.timestamp(), "e": entity_id},
            )

    await instance.async_add_executor_job(_move)


async def test_detail_has_drivers(hass: HomeAssistant) -> None:
    """The detail view lists changing attributes and attribute-only rows."""
    await setup_entry(hass)
    await _record(hass)
    detail = await database.async_entity_detail(hass, "sensor.chatty")
    assert detail["drivers"][0]["name"] == "rssi"
    assert detail["drivers"][0]["driver"] is True
    assert detail["sample_rows"] == 30
    assert detail["sample_attr_only"] == 29
    assert sum(detail["hourly"]) == sum(detail["daily"]) == 30, "every row lands on one hour"
    missing = await database.async_entity_detail(hass, "sensor.never")
    assert missing["drivers"] == [] and missing["sample_rows"] == 0
    assert missing["hourly"] == [0] * 24 and missing["busiest_hour"] is None


async def test_raw_rows_pages(hass: HomeAssistant, hass_ws_client) -> None:
    """States come newest first with attributes; the cursor loads older ones."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    for i in range(7):
        hass.states.async_set("sensor.inspect", str(i), {"n": i})
    await async_wait_recording_done(hass)

    page = await coordinator.entity_list.async_raw_rows("sensor.inspect", "states", None, 4)
    assert page["kind"] == "states"
    assert [r["state"] for r in page["rows"]] == ["6", "5", "4", "3"]
    assert '"n":6' in page["rows"][0]["attributes"].replace(" ", "")
    assert page["next"] == page["rows"][-1]["ts"]
    older = await coordinator.entity_list.async_raw_rows(
        "sensor.inspect", "states", page["next"], 4
    )
    assert [r["state"] for r in older["rows"]] == ["2", "1", "0"]
    assert older["next"] is None

    client = await hass_ws_client(hass)
    msg = await _ws(
        client,
        {"type": f"{DOMAIN}/raw_rows", "entity_id": "sensor.inspect", "kind": "states", "limit": 2},
    )
    assert msg["success"]
    assert len(msg["result"]["rows"]) == 2
    msg = await _ws(
        client, {"type": f"{DOMAIN}/raw_rows", "entity_id": "sensor.inspect", "kind": "events"}
    )
    assert not msg["success"]
    with pytest.raises(HomeAssistantError):
        await database.async_raw_rows(hass, "sensor.inspect", "events", None, 5)


async def test_raw_rows_statistics(hass: HomeAssistant, hass_ws_client) -> None:
    """Long-term statistics rows of one statistic id."""
    await setup_entry(hass)
    now = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
    metadata = {
        "source": "demo",
        "statistic_id": "demo:inspect",
        "name": None,
        "unit_of_measurement": "kWh",
        "has_sum": True,
        "mean_type": StatisticMeanType.NONE,
        "unit_class": "energy",
    }
    async_add_external_statistics(
        hass,
        metadata,
        [
            {"start": now - timedelta(hours=h), "sum": float(10 - h), "state": 1.0}
            for h in (3, 2, 1)
        ],
    )
    await async_wait_recording_done(hass)
    client = await hass_ws_client(hass)
    msg = await _ws(
        client,
        {"type": f"{DOMAIN}/raw_rows", "entity_id": "demo:inspect", "kind": "statistics"},
    )
    rows = msg["result"]["rows"]
    assert [r["sum"] for r in rows] == [9.0, 8.0, 7.0]
    assert rows[0]["ts"] > rows[1]["ts"]
    msg = await _ws(
        client,
        {
            "type": f"{DOMAIN}/raw_rows",
            "entity_id": "demo:inspect",
            "kind": "statistics_short_term",
        },
    )
    assert msg["result"]["rows"] == []


async def test_writers_in_period(hass: HomeAssistant, hass_ws_client) -> None:
    """Who wrote in a period: states and events, bytes from the analysis."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    start = time.time() - 1
    for i in range(5):
        hass.states.async_set("sensor.chatty", str(i))
    hass.states.async_set("sensor.quiet", "1")
    hass.bus.async_fire("demo_ping")
    hass.bus.async_fire("demo_ping")
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()

    result = await coordinator.entity_list.async_writers(start, time.time() + 1)
    states = {w["entity_id"]: w for w in result["states"]}
    assert states["sensor.chatty"]["rows"] == 5
    assert states["sensor.chatty"]["bytes"] > 0
    # bytes come from the state part only, not the statistics share
    info = coordinator.store.data.analysis["entities"]["sensor.chatty"]
    info["stat_rows"], info["est_bytes"] = 1000, info["est_state_bytes"] + 10**9
    again = await coordinator.entity_list.async_writers(start, time.time() + 1)
    chatty = next(w for w in again["states"] if w["entity_id"] == "sensor.chatty")
    assert chatty["bytes"] == states["sensor.chatty"]["bytes"]
    assert result["states"][0]["entity_id"] == "sensor.chatty"
    events = {e["event_type"]: e for e in result["events"]}
    assert events["demo_ping"]["rows"] == 2
    keep = coord_mod.get_instance(hass).keep_days
    assert result["complete_from"] == pytest.approx(time.time() - keep * 86400, abs=60)

    # an empty period, and one before anything was written
    with pytest.raises(HomeAssistantError):
        await coordinator.entity_list.async_writers(10.0, 10.0)
    old = await coordinator.entity_list.async_writers(10.0, 20.0)
    assert old["states"] == []
    assert old["events"] == []

    client = await hass_ws_client(hass)
    msg = await _ws(client, {"type": f"{DOMAIN}/writers", "start": start, "end": time.time() + 1})
    assert msg["success"]
    assert msg["result"]["states"][0]["entity_id"] == "sensor.chatty"
    msg = await _ws(client, {"type": f"{DOMAIN}/writers", "start": 5.0, "end": 1.0})
    assert not msg["success"]


async def test_detail_says_when_the_analysis_ran(hass: HomeAssistant) -> None:
    """Size, rows and rate come from the analysis: the detail names its time."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.analysis = {
        "generated_at": 1234.5,
        "entities": {"sensor.a": {"rows": 3}},
    }
    detail = await coordinator.entity_list.async_entity_detail("sensor.a")
    assert detail["analysis_at"] == 1234.5
    assert detail["info"] == {"rows": 3}
    coordinator.store.data.analysis = None
    assert (await coordinator.entity_list.async_entity_detail("sensor.a"))["analysis_at"] is None


def test_busiest_hour_in_local_time() -> None:
    """Hours since the start fold onto the local clock; a clear peak is named."""
    start = datetime(2026, 11, 20, 0, 0, tzinfo=BERLIN).timestamp()
    # every day 10 rows at 07:xx local time and 1 row at 13:xx, for 7 days
    buckets = {}
    for day in range(7):
        buckets[day * 96 + 7 * 4] = 10
        buckets[day * 96 + 13 * 4 + 3] = 1
    result = activity.hours_of_day(buckets, start, BERLIN)
    assert result["hourly"][7] == 70 and result["hourly"][13] == 7
    assert sum(result["hourly"]) == 77
    assert result["busiest_hour"] == 7
    assert result["busiest_share"] == round(70 / 77, 3)
    assert result["busiest_none"] is None


def test_busiest_hour_across_daylight_saving() -> None:
    """After the clocks go back, the same UTC hour shows one hour earlier."""
    start = datetime(2026, 10, 23, 22, 0, tzinfo=UTC).timestamp()  # 24 Oct 00:00 local, summer time
    # 06:30 UTC is 08:30 local on 24 Oct (UTC+2) and 07:30 on 26 Oct (UTC+1)
    buckets = {8 * 4 + 2: 30, (8 + 48) * 4 + 2: 30}
    result = activity.hours_of_day(buckets, start, BERLIN)
    assert result["hourly"][8] == 30 and result["hourly"][7] == 30


def test_busiest_hour_needs_a_peak() -> None:
    """An even spread, too few rows or nothing at all name no busiest hour."""
    start = 0.0
    even = activity.hours_of_day({q: 10 for q in range(96)}, start, UTC)
    assert even["busiest_hour"] is None and sum(even["hourly"]) == 960
    assert even["busiest_none"] == "even"
    few = activity.hours_of_day({12: 5}, start, UTC)
    assert few["busiest_hour"] is None and few["hourly"][3] == 5
    assert few["busiest_none"] == "few_rows"
    empty = activity.hours_of_day({}, start, UTC)
    assert empty == {
        "hourly": [0] * 24,
        "busiest_hour": None,
        "busiest_share": None,
        "busiest_none": "few_rows",
    }
    ignored = activity.hours_of_day({-1: 5, 2: 0}, start, UTC)
    assert sum(ignored["hourly"]) == 0


@pytest.mark.parametrize(
    ("zone", "local", "hour"),
    [("Europe/Berlin", (7, 5), 7), ("Asia/Kolkata", (7, 40), 7), ("Asia/Kolkata", (8, 5), 8)],
)
async def test_busiest_hour_from_the_database(hass: HomeAssistant, zone, local, hour) -> None:
    """Rows land on the hour the clock showed, whatever minute the 14 days start at."""
    await hass.config.async_set_time_zone(zone)
    await setup_entry(hass)
    tz = ZoneInfo(zone)
    now = datetime(2026, 11, 20, 12, 10, 17, tzinfo=tz)  # not on a full hour or quarter
    when = datetime(2026, 11, 19, *local, tzinfo=tz)
    await _rows_at(hass, "sensor.clocked", when, 60)
    with patch.object(database.time, "time", return_value=now.timestamp()):
        detail = await database.async_entity_detail(hass, "sensor.clocked")
    assert detail["hourly"][hour] == 60
    assert detail["busiest_hour"] == hour
