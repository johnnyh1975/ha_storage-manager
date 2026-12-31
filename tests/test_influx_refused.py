"""Values InfluxDB does not take: found, explained, and the way out."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
import time
from typing import Any
from unittest.mock import patch

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers.recorder import get_instance
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util
import pytest
import yaml

from custom_components.storage_manager import influx_refused
from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.influx_client import InfluxError
from custom_components.storage_manager.influx_refused import explain
from custom_components.storage_manager.store import ManagerData

from .conftest import setup_entry
from .fake_influx import FakeInflux
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("socket_enabled", "prepared_hass")

DAY = 86400
BAD, GOOD, LIGHT = "sensor.bad", "sensor.good", "sensor.light"


@pytest.fixture
async def server() -> AsyncIterator[FakeInflux]:
    """An InfluxDB 1 whose tables hold a text in "state" and whole numbers in "lx"."""
    fake = FakeInflux(1, data={"ha": {}}, typed=True)
    old = int(time.time() - 40 * DAY)
    fake.lines = [
        ("s", f'W,domain=other,entity_id=x state="on" {old}'),
        ("s", f"lx,domain=other,entity_id=x value=3i {old}"),
    ]
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture
async def c(hass: HomeAssistant, server: FakeInflux):
    """The coordinator, with Home Assistant's own integration sending."""
    if not (await async_get_integration(hass, "influxdb")).config_flow:
        pytest.skip("no dialog before 2026.3")
    config = Path(hass.config.config_dir)
    (config / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
    )
    (config / "packages").mkdir(exist_ok=True)
    coordinator = (await setup_entry(hass)).runtime_data
    await coordinator.influx.async_connect(
        copy=False, url=server.url, verify_ssl=True, database="ha"
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    return coordinator


def _file(hass: HomeAssistant) -> Path:
    return Path(hass.config.config_dir) / "packages" / "storage_manager_influxdb.yaml"


def _of(server: FakeInflux, name: str) -> list[str]:
    return [text for _precision, text in server.lines if f"entity_id={name}," in f"{text},"[:200]]


def _held(server: FakeInflux, name: str) -> list[float]:
    """The values InfluxDB has of an entity."""
    return [
        fields["value"]
        for _name, tags, fields, _when in server.points()
        if tags["entity_id"] == name and "value" in fields
    ]


async def _states(hass: HomeAssistant, *values: str) -> None:
    for value in values:
        # an attribute called "state" is a number, the field holds texts here
        hass.states.async_set(BAD, value, {"unit_of_measurement": "W", "state": 5})
        hass.states.async_set(GOOD, value, {"unit_of_measurement": "W"})
        hass.states.async_set(LIGHT, value, {"unit_of_measurement": "lx"})
    await hass.async_block_till_done()
    await get_instance(hass).async_block_till_done()


async def _look(c, later: float = 120) -> dict[str, Any]:
    """Look, so much later: what is young may still be on its way."""
    now = time.time
    with patch.object(influx_refused, "time") as clock:
        clock.time.side_effect = lambda: now() + later
        await c.async_influx_refused()
        return c.influx.refused.status()


async def test_found_explained_and_left_out(
    hass: HomeAssistant, server: FakeInflux, c, hass_ws_client
) -> None:
    """The attribute is named; without it everything arrives, also what was missed."""
    await _states(hass, "1", "2", "3")
    server.lines = [one for one in server.lines if "entity_id=bad" not in one[1]]
    status = await _look(c)
    assert status["error"] is None and status["at"] and not status["running"]
    bad, light = status["rows"]
    assert (bad["id"], bad["reason"], bad["name"]) == (BAD, "attribute", "state")
    assert (bad["sent"], bad["held"], bad["never"], bad["since"]) == ("float", "string", True, None)
    assert (light["id"], light["reason"], light["name"]) == (LIGHT, "value", "lx")
    assert (light["sent"], light["held"]) == ("float", "integer")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert "influxdb_refused" in c.data["problems"]
    # a restart forgets nothing
    kept = ManagerData.from_dict(c.store.data.as_dict()).influx["refused"]
    assert kept == c.store.data.influx["refused"]

    client = await hass_ws_client(hass)
    asked = {"type": f"{DOMAIN}/influx_refused", "attribute": "state"}
    found = (await _ws(client, asked))["result"]
    assert found["refused"]["ignored"] == ["state"]
    assert yaml.safe_load(_file(hass).read_text())["influxdb"]["ignore_attributes"] == ["state"]
    await hass.async_block_till_done(wait_background_tasks=True)
    status = c.influx.refused.status()
    assert [row["id"] for row in status["rows"]] == [LIGHT]
    assert status["healed"][BAD]["attribute"] == "state"
    assert status["healed"][BAD]["points"] >= 2
    assert _held(server, "bad") == [1.0, 2.0, 3.0]
    assert c.store.data.history[-1]["action"] == "influx_attribute_out"

    # beside "send less" both are left out
    await c.async_influx_sparse(True)
    left = yaml.safe_load(_file(hass).read_text())["influxdb"]["ignore_attributes"]
    assert "state" in left and "friendly_name" in left
    await c.async_influx_sparse(False)

    # and back: our file holds nothing any more
    found = (await _ws(client, {**asked, "out": False}))["result"]
    assert found["refused"]["ignored"] == [] and found["refused"]["healed"] == {}
    assert not _file(hass).exists()
    await hass.async_block_till_done(wait_background_tasks=True)
    # nothing to change: nothing is written
    entries = len(c.store.data.history)
    await _ws(client, {**asked, "out": False})
    assert len(c.store.data.history) == entries


async def test_version_three_names_its_reason(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """One refused value takes the others of the write along: each is found all the same."""
    await _states(hass, "1")
    server.major = 3
    server.lines = [one for one in server.lines if "domain=other" in one[1]]
    status = await _look(c)
    assert [(r["id"], r["sent"], r["held"]) for r in status["rows"]] == [
        (BAD, "float", "string"),
        (LIGHT, "float", "integer"),
    ]
    assert _held(server, "good") == [1.0]


async def test_version_three_beside_the_statistics(
    hass: HomeAssistant, server: FakeInflux, c
) -> None:
    """The copied statistics have a number in "state": version 3 refuses to be asked for both."""
    await _states(hass, "1")
    hass.states.async_set("sensor.words", "fine")
    await hass.async_block_till_done()
    server.major = 3
    now = int(time.time())
    server.lines.append(("s", f"ha_statistics,statistic_id=sensor.good state=5.0,sum=2.0 {now}"))
    server.lines.append(("s", f"kWh,domain=other,entity_id=x state=5.0 {now}"))
    status = await _look(c)
    assert status["error"] is None and status["at"]
    assert [row["id"] for row in status["rows"]] == [BAD, LIGHT]


async def test_arrives_again_by_itself(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """The table holds something else now: nothing is refused, what was missed is added."""
    await _states(hass, "1", "2")
    since = (await _look(c))["rows"]
    server.lines = [one for one in server.lines if "domain=other" not in one[1]]
    # looked at however old the state is
    status = await _look(c, 2 * DAY)
    assert since and status["rows"] == []
    assert status["healed"][LIGHT]["attribute"] is None
    assert _held(server, "light") == [1.0, 2.0]
    assert "influxdb_refused" not in c.influx.problems()


async def test_since_when(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """The last value that arrived says since when; later looks keep it."""
    await _states(hass, "1")
    at = int(time.time() - 3 * DAY)
    server.lines = [one for one in server.lines if "entity_id=bad" not in one[1]]
    server.lines.append(("s", f"W,domain=sensor,entity_id=bad value=7 {at}"))
    first = (await _look(c))["rows"][0]
    assert (first["since"], first["never"]) == (at, False)
    server.lines.pop()
    assert (await _look(c))["rows"][0]["since"] == at
    # not known: said so, not "never"
    c.store.data.influx["refused"]["entities"].clear()
    server.broken = {"ORDER BY time DESC": (400, "no")}
    again = (await _look(c))["rows"][0]
    assert (again["since"], again["never"]) == (None, False)


async def test_what_is_not_a_refusal(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """Away, another database, no value just now: nothing is claimed, nothing forgotten."""
    await _states(hass, "1")
    rows = (await _look(c))["rows"]
    assert len(rows) == 2
    server.broken = {"/write": (503, "")}
    status = await _look(c)
    assert status["error"] and status["rows"] == rows
    server.broken = {"/ping": (503, "")}
    assert (await _look(c))["error"] == "unreachable"
    server.broken = {}
    hass.states.async_set(BAD, "unavailable")
    assert [r["id"] for r in (await _look(c))["rows"]] == [BAD, LIGHT]
    hass.states.async_remove(BAD)
    assert [r["id"] for r in (await _look(c))["rows"]] == [LIGHT]
    c.influx.refused.follow_rename(LIGHT, "sensor.lamp")
    assert [r["id"] for r in c.influx.refused.status()["rows"]] == ["sensor.lamp"]
    assert not c.influx.refused.follow_rename("sensor.a", "sensor.b")
    # what the database before refused says nothing about another one
    c.store.data.influx["refused"]["target"] = "http://192.0.2.1 ha"
    server.typed = False
    status = await _look(c)
    assert status["rows"] == [] and status["healed"] == {}


async def test_nothing_sent_nothing_looked_for(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """Without Home Assistant sending there is no way to try."""
    for sender, error in (((None, False), "not_sending"), ((None, True), "version")):
        with patch.object(c.influx.watch, "sender", return_value=sender):
            assert (await _look(c))["error"] == error
    with patch.object(c.influx.refused, "_async_way", side_effect=RuntimeError):
        assert (await _look(c))["error"] == "failed"


async def test_leaving_out_that_fails(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """Not taken: as it was before; and where the lines are the user's to write."""
    with (
        patch.object(c.influx, "_async_take", side_effect=InfluxError("filter")),
        pytest.raises(InfluxError),
    ):
        await c.influx.async_ignore("state", out=True)
    assert c.influx.refused.status()["ignored"] == []
    assert not _file(hass).exists()
    with patch.object(type(c.packages), "available", False), pytest.raises(InfluxError) as err:
        await c.influx.async_ignore("state", out=True)
    assert err.value.key == "lines"
    with (
        patch.object(c.influx, "_async_connection", return_value=(None, {})),
        pytest.raises(InfluxError) as err,
    ):
        await c.influx.async_ignore("state", out=True)
    assert err.value.key == "not_connected"


async def test_looks_every_night(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """The nightly run looks; between them it does not."""
    stored = c.store.data.influx["refused"]
    with patch.object(c.influx.refused, "start") as start:
        stored["at"] = time.time()
        with patch("custom_components.storage_manager.influx.CHECK_HOUR", 99):
            await c.influx.async_tick(dt_util.now())
            assert not start.called
            stored["at"] = time.time() - 2 * DAY
            await c.influx.async_tick(dt_util.now())
        assert start.call_count == 1


@pytest.mark.parametrize(
    ("detail", "reason", "name", "said"),
    [
        (
            '400 {"error":"partial write: max-values-per-tag limit exceeded (1/1)"}',
            "limit",
            "W",
            "partial write: max-values-per-tag limit exceeded (1/1)",
        ),
        ('400 {"error":"points beyond retention policy"}', "other", "W", None),
        ("422 something else", "other", "W", "something else"),
        (
            '400 {"error":"input field \\"level_str\\" on measurement \\"W\\" is type string, '
            'already exists as type float dropped=1"}',
            "attribute",
            "level",
            None,
        ),
        (
            '400 {"error":"input field \\"alien\\" on measurement \\"W\\" is type string, '
            'already exists as type float dropped=1"}',
            "other",
            "W",
            None,
        ),
    ],
)
def test_reasons(detail: str, reason: str, name: str, said: str | None) -> None:
    """InfluxDB's words become a reason, or are passed on."""
    state = State(BAD, "1", {"level": "high"})
    found = explain(state, {"measurement": "W"}, detail, {"value"})
    assert (found["reason"], found["name"]) == (reason, name)
    if said:
        assert found["detail"] == said


def test_stored_nonsense_is_dropped() -> None:
    """What is not what we wrote is left aside."""
    refused = {
        "at": "x",
        "entities": {"a.b": 1, "c.d": {"reason": "odd"}, "e.f": {"reason": "other"}},
        "healed": {"a.b": {}, "c.d": {"at": 5}},
        "ignored": ["b", "a", "a"],
    }
    found = ManagerData.from_dict({"influx": {"refused": refused}}).influx["refused"]
    assert found["at"] is None and list(found["entities"]) == ["e.f"]
    assert found["healed"] == {"c.d": {"at": 5.0, "points": 0, "attribute": None}}
    assert found["ignored"] == ["a", "b"]
