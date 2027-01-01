"""An InfluxDB that is away, what it missed, how it grows, and sending less."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
import time
from typing import Any
from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.core import HomeAssistant
from homeassistant.helpers.recorder import get_instance
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util
import pytest
import yaml

from custom_components.storage_manager import influx_watch
from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.influx import Influx
from custom_components.storage_manager.influx_client import InfluxClient, InfluxError
from custom_components.storage_manager.store import ManagerData

from .conftest import setup_entry
from .fake_influx import FakeInflux
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("socket_enabled", "prepared_hass")

DAY = 86400
AWAY = {"/ping": (503, ""), "/write": (503, "")}


@pytest.fixture
async def server() -> AsyncIterator[FakeInflux]:
    """An InfluxDB 1 with a database, asking nobody to sign in."""
    fake = FakeInflux(1, data={"ha": {}}, shards={"1": ("2026-01-05", "2026-01-12", 5000)})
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
        "influxdb:\n  tags: {source: home}\n  exclude:\n    entities: [sensor.kept_back]\n"
    )
    (config / "packages").mkdir(exist_ok=True)
    coordinator = (await setup_entry(hass)).runtime_data
    await coordinator.influx.async_connect(
        copy=False, url=server.url, verify_ssl=True, database="ha"
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_influx_status()
    return coordinator


def _file(hass: HomeAssistant) -> Path:
    return Path(hass.config.config_dir) / "packages" / "storage_manager_influxdb.yaml"


def _of(server: FakeInflux, name: str) -> list[str]:
    return [text for _precision, text in server.lines if f"entity_id={name}," in text]


async def _later(c, seconds: float) -> None:
    """The next look, so much later."""
    with patch.object(influx_watch.time, "time", return_value=time.time() + seconds):
        await c.async_influx_watch()


async def test_what_was_missed_is_made_up_for(
    hass: HomeAssistant, server: FakeInflux, c, hass_ws_client
) -> None:
    """Every value of the time away arrives with its own time; the filter still holds."""
    await c.async_influx_watch()
    assert c.store.data.influx["away_since"] is None
    server.broken |= AWAY
    await c.async_influx_watch()
    data = c.store.data.influx
    since = data["away_since"]
    assert since and data["gap"][1] is None
    await c.async_influx_watch()
    assert data["away_since"] == since
    server.lines.clear()
    for value in ("1", "2", "unavailable", "3"):
        for name in ("sensor.away", "sensor.kept_back"):
            hass.states.async_set(name, value, {"unit_of_measurement": "W", "level": 7})
    times = {hass.states.get("sensor.away").last_updated}
    await hass.async_block_till_done()
    await get_instance(hass).async_block_till_done()
    client = await hass_ws_client(hass)
    status = (await _ws(client, {"type": f"{DOMAIN}/influx_status"}))["result"]
    assert status["away_since"] == since and status["server"]["error"] == "unreachable"
    # a restart of Home Assistant meanwhile forgets nothing
    assert ManagerData.from_dict(c.store.data.as_dict()).influx == data
    assert not _of(server, "away")

    server.broken.clear()
    await c.async_influx_watch()
    assert data["away_since"] is None and data["gap"][1]
    assert (await c.async_influx_status())["filling"]
    await _later(c, 10)
    assert data["gap"] and not _of(server, "away")
    with patch.object(influx_watch, "ROWS", 3):
        await _later(c, 120)
    lines = [text for text in _of(server, "away")]
    assert len(lines) == 3 and "level=7.0" in lines[0] and "source=home" in lines[0]
    assert [text.split("value=")[1].split(" ")[0].split(",")[0] for text in lines] == [
        "1.0",
        "2.0",
        "3.0",
    ]
    last = times.pop()
    whole = int(last.replace(microsecond=0).timestamp()) * 10**9 + last.microsecond * 1000
    assert lines[-1].endswith(f" {whole}")
    assert not _of(server, "kept_back")
    status = await c.async_influx_status()
    assert not status["filling"] and status["filled"]["points"] >= 3
    assert abs(status["filled"]["from"] - since) < 60
    assert c.store.data.history[-1]["action"] == "influx_filled"


async def test_what_keeps_it_from_filling(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """Away again, refused, damaged, or a Home Assistant that works differently."""
    data = c.store.data.influx
    hass.states.async_set("sensor.away", "1")
    await hass.async_block_till_done()
    await get_instance(hass).async_block_till_done()
    now = time.time()

    def gap() -> None:
        data.update(gap=[now - 60, now], filled=None)

    gap()
    with patch.object(InfluxClient, "async_write", side_effect=InfluxError("unreachable")):
        await _later(c, 120)
    assert data["gap"] and data["filled"] is None
    c.store.data.integrity = {"result": "corrupt"}
    await _later(c, 120)
    assert data["gap"]
    c.store.data.integrity = None
    # one value InfluxDB does not take holds nothing up
    with patch.object(InfluxClient, "async_write", side_effect=InfluxError("answer", "413 x")):
        await _later(c, 120)
    assert data["gap"]
    with patch.object(InfluxClient, "async_write", side_effect=InfluxError("answer", "400 x")):
        await _later(c, 120)
    assert data["gap"] is None and data["filled"]["points"] == 0
    gap()
    entry = hass.config_entries.async_entries("influxdb")[0]
    with patch.object(entry.runtime_data, "event_to_json", None):
        await _later(c, 120)
    assert data["gap"] is None and data["filled"] is None

    # away a second time before the first was made up for: one time in all
    gap()
    server.broken |= AWAY
    await c.async_influx_watch()
    assert data["gap"] == [now - 60, None]
    await c.async_influx_watch()
    # switched off meanwhile: what comes after was not missed
    server.broken.clear()
    from homeassistant.config_entries import ConfigEntryDisabler  # noqa: PLC0415

    await hass.config_entries.async_set_disabled_by(entry.entry_id, ConfigEntryDisabler.USER)
    await c.async_influx_watch()
    assert data["gap"][1]
    # connection removed: nothing left to look after
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await c.influx.async_watch()
    assert data["gap"] is None


async def test_one_look_at_a_time(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """A slow answer is not asked for twice; one that is refused is not away."""
    waits = asyncio.Event()
    asked = 0

    async def slow(self) -> None:
        nonlocal asked
        asked += 1
        await waits.wait()
        raise InfluxError("denied")

    with patch.object(InfluxClient, "async_version", slow):
        first = hass.async_create_task(c.async_influx_watch())
        await asyncio.sleep(0)
        await c.async_influx_watch()
        waits.set()
        await first
    assert asked == 1 and c.store.data.influx["away_since"] is None


async def test_size_and_growth(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """Measured once a day, over a whole week; before that the last full week of InfluxDB."""
    data = c.store.data.influx
    assert (await c.async_influx_status())["size"]["bytes"] == 5000
    assert len(data["sizes"]) == 1
    now = time.time()
    start = dt_util.utc_from_timestamp(now - 9 * DAY)
    end = dt_util.utc_from_timestamp(now - 2 * DAY)
    server.shards = {"1": (start.isoformat(), end.isoformat(), 70_000)}
    data.update(sizes=[])
    size = (await c.async_influx_status())["size"]
    assert size["per_day"] == pytest.approx(10_000)
    assert size["per_year"] == pytest.approx(3_650_000)

    data.update(sizes=[[now - (8 - d) * DAY, 1000.0 * d] for d in range(8)])
    data["steady_since"] = now - 9 * DAY
    server.shards = {"1": ("", "", 8000)}
    await c.async_influx_tick(dt_util.now())
    size = (await c.async_influx_status())["size"]
    assert size["bytes"] == 8000 and size["per_day"] == pytest.approx(1000, rel=0.01)
    # what is deleted after a while does not grow by the year
    server.retention = "720h0m0s"
    size = (await c.async_influx_status())["size"]
    assert size["per_day"] is None and size["per_year"] is None
    # another database begins anew
    server.data["two"] = {}
    entry = hass.config_entries.async_entries("influxdb")[0]
    hass.config_entries.async_update_entry(entry, data={**entry.data, "database": "two"})
    server.shards = None
    status = await c.async_influx_status()
    assert status["size"] is None and data["sizes"] == []
    server.broken["SHOW STATS"] = (503, "")
    await c.async_influx_tick(dt_util.now())
    assert data["sizes"] == []


async def test_send_less_and_back(
    hass: HomeAssistant, server: FakeInflux, c, hass_ws_client
) -> None:
    """One switch: our own file beside the user's lines, and gone again."""
    client = await hass_ws_client(hass)
    hass.states.async_set("sensor.power", "5", {"friendly_name": "Power", "level": 3})
    c.store.data.analysis = {"entities": {"sensor.power": {"rows": 10, "rows_24h": 10}}}
    status = (await _ws(client, {"type": f"{DOMAIN}/influx_status"}))["result"]
    assert status["sparse"]["state"] == "ready" and not status["sparse"]["on"]
    assert "friendly_name" in status["sparse"]["attributes"]
    assert status["sparse"]["expected"] == pytest.approx(0.4257 / (1 + 2 * 0.4257))

    data = c.store.data.influx
    now = time.time()
    data["sizes"] = [[now - 8 * DAY, 0.0], [now - 1, 8000.0]]
    data["steady_since"] = now - 9 * DAY
    status = (await _ws(client, {"type": f"{DOMAIN}/influx_sparse", "on": True}))["result"]
    lines = yaml.safe_load(_file(hass).read_text())["influxdb"]
    assert lines["precision"] == "ms" and "friendly_name" in lines["ignore_attributes"]
    assert "exclude" not in lines
    sparse = status["sparse"]
    assert sparse["on"] and sparse["before"] == pytest.approx(1000, rel=0.01)
    # 0.23 stays away: two attributes of the entity, one of which only describes it
    assert sparse["year"] == pytest.approx(365_000, rel=0.01)
    assert sparse["year_less"] == pytest.approx(281_000, rel=0.01)
    assert sparse["now"] is None and sparse["measured_at"] - now == pytest.approx(7 * DAY, abs=60)

    server.lines.clear()
    hass.states.async_set("sensor.power", "6", {"friendly_name": "Power", "level": 3})
    await hass.async_block_till_done()
    for _ in range(50):
        if _of(server, "power"):
            break
        await asyncio.sleep(0.1)
    assert "friendly_name" not in _of(server, "power")[0] and "level=3.0" in _of(server, "power")[0]
    assert {precision for precision, _text in server.lines} == {"ms"}

    data["sizes"] = [[now - 8 * DAY, 0.0], [now, 2400.0]]
    data["steady_since"] = now - 9 * DAY
    assert (await c.async_influx_status())["sparse"]["now"] == pytest.approx(300)
    # a value of theirs added since: ours gives way with the next hour
    own = Path(hass.config.config_dir) / "configuration.yaml"
    own.write_text(own.read_text() + "  precision: s\n")
    await c.async_influx_tick(dt_util.now())
    assert "precision" not in yaml.safe_load(_file(hass).read_text())["influxdb"]

    status = (await _ws(client, {"type": f"{DOMAIN}/influx_sparse", "on": False}))["result"]
    assert not status["sparse"]["on"] and not _file(hass).exists()
    actions = [entry["action"] for entry in c.store.data.history]
    assert actions[-2:] == ["influx_sparse_on", "influx_sparse_off"]


async def test_where_nothing_can_be_written(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """No folder, a file of someone else, lines that cannot be read, no connection."""

    async def refused(key: str) -> None:
        with pytest.raises(InfluxError, match=key):
            await c.async_influx_sparse(True)
        with pytest.raises(InfluxError, match=key):
            await c.async_influx_switch(["sensor.a"], on=False)
        data = c.store.data.influx
        assert not data["sparse"] and data["left_out"] == []

    _file(hass).write_text("# mine\n")
    await refused("influx_lines")
    assert _file(hass).read_text() == "# mine\n"
    assert (await c.async_influx_status())["sparse"]["state"] == "ready"
    c.store.data.influx["mode"] = "chosen"  # a choice that waits for the file
    await c.influx.async_follow_choice()
    c.store.data.influx["mode"] = "all"
    _file(hass).unlink()
    own = Path(hass.config.config_dir) / "configuration.yaml"
    own.write_text("influxdb: [\n")
    with pytest.raises(InfluxError, match="influx_lines"):
        await c.async_influx_sparse(True)
    assert (await c.async_influx_status())["sparse"]["state"] == "unreadable"
    own.write_text("frontend:\n")
    await c.async_detect_packages()
    await refused("influx_lines")
    status = await c.async_influx_status()
    assert status["sparse"]["state"] == "packages" and "friendly_name" in status["sparse"]["yaml"]
    await hass.config_entries.async_remove(
        hass.config_entries.async_entries("influxdb")[0].entry_id
    )
    with pytest.raises(InfluxError, match="influx_not_connected"):
        await c.async_influx_sparse(True)


async def test_a_failed_look_is_logged(
    hass: HomeAssistant, c, caplog: pytest.LogCaptureFixture
) -> None:
    """The timer goes on after an error."""
    from pytest_homeassistant_custom_component.common import (  # noqa: PLC0415
        async_fire_time_changed,
    )

    with patch.object(c, "async_influx_watch", side_effect=ZeroDivisionError):
        async_fire_time_changed(hass, dt_util.utcnow().replace(second=59) + _minute())
        await hass.async_block_till_done()
    assert "Looking after InfluxDB failed" in caplog.text


def _minute() -> Any:
    from datetime import timedelta  # noqa: PLC0415

    return timedelta(minutes=1)


async def test_unreadable_lines_change_nothing(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """Half an edit in configuration.yaml must not end what Home Assistant sends."""
    await c.async_influx_sparse(True)
    held = _file(hass).read_text()
    config = Path(hass.config.config_dir) / "configuration.yaml"
    good = config.read_text()
    config.write_text(good + "\nbroken: !secret gone\n")
    with patch.object(hass.config_entries, "async_reload") as reload:
        await c.async_influx_tick(dt_util.now())
    assert not reload.called and _file(hass).read_text() == held
    assert (await c.async_influx_status())["sparse"]["state"] == "unreadable"
    # after a start nothing is known yet: a gap of before stays as it is
    data = c.store.data.influx
    data["gap"] = [1.0, 2.0]
    fresh = Influx(c)
    await fresh.async_watch()
    assert data["gap"] == [1.0, 2.0]
    config.write_text(good)
    data["gap"] = None
    await fresh.async_watch()
    assert not fresh._merged  # not looked at again every 15 seconds
    fresh._tried = float("-inf")
    await fresh.async_watch()
    assert fresh._merged["precision"] == "ms"


async def test_a_proxy_in_front(server: FakeInflux, c) -> None:
    """Its page about an InfluxDB that is away is no sign of life."""
    server.broken["/ping"] = (502, "<html>Bad Gateway</html>")
    await c.async_influx_watch()
    assert c.store.data.influx["away_since"]


async def test_a_pattern_beside_single_entities(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """Named one by one since: a pattern of ours would turn that into "all except"."""
    await c.async_influx_switch(["sensor.job_[0-9]*"], on=False)
    await c.influx.pick.async_apply()
    assert "exclude" in yaml.safe_load(_file(hass).read_text())["influxdb"]
    hass.states.async_set("sensor.one", "1")
    hass.states.async_set("sensor.two", "2")
    config = Path(hass.config.config_dir) / "configuration.yaml"
    config.write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
        "influxdb:\n  include:\n    entities: [sensor.one]\n"
    )
    await c.influx.async_follow_choice()
    assert not _file(hass).exists()
    assert (await c.async_influx_status())["sent"]["count"] == 1


async def test_away_for_an_hour_is_a_problem(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """The problem sensor names it after an hour, not after a restart, and not switched off."""

    async def problems() -> list[str]:
        await c.async_refresh()
        await hass.async_block_till_done()
        state = hass.states.get("binary_sensor.storage_manager_problem")
        assert state.state == ("on" if state.attributes["problems"] else "off")
        return [p for p in state.attributes["problems"] if p.startswith("influx")]

    server.broken |= AWAY
    await c.async_influx_watch()
    data = c.store.data.influx
    data["away_since"] = time.time() - 3500
    assert await problems() == []
    data["away_since"] = time.time() - 3700
    assert await problems() == ["influxdb"]
    # stored before a restart: nobody has looked yet
    c.influx.watch = influx_watch.InfluxWatch(c)
    assert await problems() == []
    await c.async_influx_watch()
    assert await problems() == ["influxdb"]
    entry = hass.config_entries.async_entries("influxdb")[0]
    await hass.config_entries.async_set_disabled_by(entry.entry_id, ConfigEntryDisabler.USER)
    assert await problems() == []
    await hass.config_entries.async_set_disabled_by(entry.entry_id, None)
    assert await problems() == ["influxdb"]
    server.broken.clear()
    await c.async_influx_watch()
    assert await problems() == []


async def test_another_influxdb_is_not_away(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """Without a connection nothing is missing."""
    server.broken |= AWAY
    await c.async_influx_watch()
    c.store.data.influx["away_since"] = time.time() - 3700
    assert c.influx.problems() == ["influxdb"]
    await c.influx.watch.async_look(None, "ns")
    assert c.influx.problems() == []
