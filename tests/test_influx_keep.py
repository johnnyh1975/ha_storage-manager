"""How long InfluxDB keeps values: preview, the confirmed run, the night, and Undo."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
import time
from typing import Any
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.loader import async_get_integration
import pytest

from custom_components.storage_manager import influx_keep, influx_points, undo
from custom_components.storage_manager.const import CONF_TARGETED_BACKUP, DOMAIN
from custom_components.storage_manager.influx_client import InfluxClient, InfluxError, from_settings
from custom_components.storage_manager.influx_keep import Times, spans
from custom_components.storage_manager.store import ManagerData

from .conftest import setup_entry
from .fake_influx import FakeInflux
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("socket_enabled", "prepared_hass")

DAY = 86400


@pytest.fixture(params=[1, 2])
async def server(request: pytest.FixtureRequest) -> AsyncIterator[FakeInflux]:
    """An InfluxDB with values of three years and of others."""
    fake = FakeInflux(
        request.param, data={"ha": {}}, shards={"1": ("2026-01-05", "2026-01-12", 5000)}
    )
    if request.param == 2:
        fake.tokens.add("tok")
    now = int(time.time())
    for days in (1000, 400, 100, 10, 1):
        at = now - days * DAY
        fake.lines += [
            (
                "s",
                f'W,domain=sensor,entity_id=power,source=home value={days},friendly_name_str="A \\"b\\" \\\\, c" {at}',
            ),
            ("s", f"W,domain=sensor,entity_id=meter,source=home value=1.5,tries=3i,ok=true {at}"),
            ("s", f'state,domain=light,entity_id=hall value=1,state="on" {at}'),
            # a second Home Assistant, another program, and a value without an entity
            ("s", f"W,domain=sensor,entity_id=power,source=cabin value=7 {at}"),
            ("s", f"cpu,host=nas value=3 {at}"),
            ("s", f"W,domain=sensor value=3 {at}"),
        ]
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture
async def c(hass: HomeAssistant, server: FakeInflux):
    """The coordinator, connected."""
    if not (await async_get_integration(hass, "influxdb")).config_flow:
        pytest.skip("no dialog before 2026.3")
    (Path(hass.config.config_dir) / "configuration.yaml").write_text(
        "influxdb:\n  tags: {source: home}\n"
    )
    coordinator = (await setup_entry(hass)).runtime_data
    signed = {"token": "tok"} if server.major == 2 else {}
    await coordinator.async_influx_connect(
        copy=False, url=server.url, verify_ssl=True, database="ha", **signed
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_influx_status()
    return coordinator


def _ages(server: FakeInflux, entity: str, source: str = "home") -> list[int]:
    """The ages in days of what is there of an entity."""
    now = time.time()
    return sorted(
        round((now - at / 10**9) / DAY)
        for _name, tags, _fields, at in server.points()
        if tags.get("entity_id") == entity and tags.get("source", "home") == source
    )


async def _set(c, change: dict[str, Any], **more: Any) -> dict[str, Any]:
    return await c.async_influx_keep(change, dry_run=False, final=more.get("final", False))


async def test_preview_confirm_and_undo(
    hass: HomeAssistant, server: FakeInflux, c, hass_ws_client
) -> None:
    """A time for all deletes what is older, of this Home Assistant only; Undo brings all of it back."""
    client = await hass_ws_client(hass)
    c.store.data.analysis = {
        **(c.store.data.analysis or {}),
        "statistics": {"sensor.meter": {"rows": 5}},
    }
    before = server.points()
    ask = {"type": f"{DOMAIN}/influx_keep", "default": 365}
    looked = (await _ws(client, {**ask, "dry_run": True}))["result"]
    assert looked["points"] == 6
    assert looked["entities"] == 3
    assert set(looked["names"]) == {"sensor.power", "sensor.meter", "light.hall"}
    assert looked["uncovered_names"] == ["light.hall", "sensor.power"]
    assert looked["no_undo"] is None
    assert looked["size"] == 5000
    assert looked["bytes"] == 5000 * 6 // 30
    assert server.points() == before
    assert c.store.data.influx["keep"] is None

    said = (await _ws(client, ask))["result"]["keep"]
    assert said["default"] == 365
    assert said["running"] is None and not said["open"] and not said["paused"]
    assert said["last"]["points"] == 6 and said["last"]["error"] is None
    for name in ("power", "meter", "hall"):
        assert _ages(server, name) == [1, 10, 100]
    assert len(_ages(server, "power", "cabin")) == 5
    assert sum(p[0] == "cpu" for p in server.points()) == 5
    assert sum("entity_id" not in p[1] for p in server.points()) == 10

    entry = c.store.data.history[-1]
    assert entry["action"] == "influx_keep"
    undo_id = entry["details"]["undo"]["id"]
    assert entry["details"]["undo"]["rows"] == {"influx": 6}
    back = (await _ws(client, {"type": f"{DOMAIN}/undo_preview", "undo_id": undo_id}))["result"]
    assert back["rows"] == {"influx": 6}
    assert back["influx"] == {"entities": 3, "times": True}
    done = (await _ws(client, {"type": f"{DOMAIN}/undo", "undo_id": undo_id}))["result"]
    assert done == {"added": {"influx": 6}}
    assert server.points() == before
    assert c.store.data.influx["keep"] is None
    assert entry["details"]["undone"]
    # a second time changes nothing
    await c.async_undo(undo_id)
    assert server.points() == before


async def test_exceptions(server: FakeInflux, c) -> None:
    """One entity longer, one shorter, one for ever; only what gets shorter is looked at."""
    await _set(c, {"default": 365, "own": {"sensor.power": 0, "light.hall": 7}})
    assert len(_ages(server, "power")) == 5
    assert _ages(server, "meter") == [1, 10, 100]
    assert _ages(server, "hall") == [1]
    looked = await c.async_influx_keep({"own": {"sensor.meter": 1095}}, dry_run=True, final=False)
    assert looked["points"] == 0
    looked = await c.async_influx_keep({"own": {"sensor.power": None}}, dry_run=True, final=False)
    assert (looked["points"], looked["names"]) == (2, ["sensor.power"])
    await _set(c, {"own": {"sensor.power": 30}})
    assert _ages(server, "power") == [1, 10]
    assert c.store.data.influx["keep_own"] == {"sensor.power": 30, "light.hall": 7}
    with pytest.raises(HomeAssistantError, match="Unsupported"):
        await _set(c, {"default": 5})
    with pytest.raises(InfluxError, match="answer"):
        await _set(c, {"own": {"sensor.a) OR 1": 7}})


async def test_the_night(server: FakeInflux, c) -> None:
    """What passed the limit since goes; something old that turned up later stays."""
    await c.influx.keep.async_tick(5)
    assert not any(q.startswith("DELETE") for q in server.queries)
    await _set(c, {"default": 90})
    data = c.store.data.influx
    assert _ages(server, "power") == [1, 10]
    now = time.time()
    server.lines += [
        ("s", f"W,domain=sensor,entity_id=power,source=home value=1 {int(now - days * DAY)}")
        for days in (700, 89.5)
    ]
    asked = len(server.queries)
    await c.influx.keep.async_tick(9)
    assert len(server.queries) == asked
    with patch.object(influx_keep.time, "time", return_value=now + DAY):
        await c.influx.keep.async_tick(5)
    assert _ages(server, "power") == [1, 10, 700]
    assert data["keep_at"] == now + DAY
    assert c.store.data.history[-1]["action"] == "influx_keep_run"
    assert c.store.data.history[-1]["details"] == {"count": 1, "automatic": True}
    # away: said, and tried again within the day
    server.broken["/ping"] = (503, "")
    with patch.object(influx_keep.time, "time", return_value=now + 3 * DAY):
        await c.influx.keep.async_tick(9)
        assert data["keep_last"]["error"] == "unreachable"
        server.broken.clear()
        await c.influx.keep.async_tick(10)
    assert data["keep_last"] is None
    assert data["keep_at"] == now + 3 * DAY


async def test_cut_short_goes_on_at_night(server: FakeInflux, c) -> None:
    """The time is confirmed and the way back is there; the night deletes the rest."""
    server.broken["DELETE"] = (503, "")
    said = await _set(c, {"own": {"sensor.power": 30}})
    data = c.store.data.influx
    assert said["keep"]["last"]["error"] == "unreachable"
    assert said["keep"]["open"]
    assert data["keep_open"] == {"only": ["sensor.power"]}
    assert ManagerData.from_dict(c.store.data.as_dict()).influx["keep_open"] == data["keep_open"]
    assert "undo" in c.store.data.history[-1]["details"]
    server.broken.clear()
    data["keep_at"] -= 2 * DAY
    await c.influx.keep.async_tick(9)
    assert _ages(server, "power") == [1, 10]
    assert len(_ages(server, "meter")) == 5
    assert data["keep_open"] is None
    # a server that says yes and does nothing
    server.keeps_all = True
    said = await _set(c, {"default": 365})
    assert said["keep"]["last"]["error"] == "left"


async def test_without_a_way_back(server: FakeInflux, c, hass: HomeAssistant) -> None:
    """Too much to save, or no Undo wanted: only with a confirmation of its own."""
    with patch.object(undo, "MAX_ROWS", 3):
        looked = await c.async_influx_keep({"default": 365}, dry_run=True, final=False)
        assert looked["no_undo"] == "too_many"
        with pytest.raises(InfluxError, match="no_undo"):
            await _set(c, {"default": 365})
        assert len(_ages(server, "power")) == 5
        await _set(c, {"default": 365}, final=True)
    assert _ages(server, "power") == [1, 10, 100]
    assert "undo" not in c.store.data.history[-1]["details"]
    c.options[CONF_TARGETED_BACKUP] = False
    assert c.influx.keep._no_undo(1) == "off"
    c.options[CONF_TARGETED_BACKUP] = True
    c.data["disk"]["free"] = 1000
    assert c.influx.keep._no_undo(1) == "no_space"


async def test_a_copy_that_fails_changes_nothing(server: FakeInflux, c) -> None:
    """No whole copy, no deletion, and no new time."""
    with patch.object(undo, "MAX_TOTAL_BYTES", 10):
        said = await _set(c, {"default": 365})
    assert said["keep"]["last"]["error"] == "no_copy"
    assert said["keep"]["default"] is None
    with patch.object(influx_points, "_open", side_effect=OSError("full")):
        said = await _set(c, {"default": 365})
    assert said["keep"]["last"]["error"] == "no_copy"
    with patch.object(influx_points, "_checked", return_value=1):
        said = await _set(c, {"default": 365})
    assert said["keep"]["last"]["error"] == "no_copy"
    assert len(_ages(server, "power")) == 5
    folder = undo.undo_dir(c.hass.config.config_dir)
    assert not list(folder.glob("*"))


async def test_one_at_a_time(server: FakeInflux, c) -> None:
    """While a run is at work there is no other, and no Undo."""
    keep = c.influx.keep
    with patch.object(influx_keep, "WAIT", 0):
        said = await _set(c, {"default": 365})
        if said["keep"]["running"]:
            with pytest.raises(HomeAssistantError, match="running"):
                await _set(c, {"default": 730})
        await keep._task
    undo_id = c.store.data.history[-1]["details"]["undo"]["id"]
    async with keep._lock:
        with pytest.raises(HomeAssistantError, match="running"):
            await c.async_undo(undo_id)
        asked = len(server.queries)
        await keep.async_tick(5)
        assert len(server.queries) == asked


async def test_undo_leaves_a_later_choice(server: FakeInflux, c) -> None:
    """A time chosen since stays; what came back is not deleted at night."""
    await _set(c, {"default": 365, "own": {"light.hall": 30}})
    undo_id = c.store.data.history[-1]["details"]["undo"]["id"]
    await _set(c, {"default": 730})
    server.broken["/write"] = (503, "")
    with pytest.raises(InfluxError):
        await c.async_undo(undo_id)
    assert c.store.data.history[-1]["details"]["failed"] == "unreachable"
    server.broken.clear()
    await c.async_undo(undo_id)
    data = c.store.data.influx
    assert (data["keep"], data["keep_own"]) == (730, {})
    with patch.object(influx_keep.time, "time", return_value=time.time() + DAY):
        await c.influx.keep.async_tick(5)
    assert len(_ages(server, "power")) == 5


async def test_damaged_and_foreign_files(server: FakeInflux, c, hass: HomeAssistant) -> None:
    """A file that is not whole, or of another database, is refused with the reason."""
    await _set(c, {"default": 365})
    undo_id = c.store.data.history[-1]["details"]["undo"]["id"]
    path = undo.path_for(hass.config.config_dir, undo_id)
    with (
        patch.object(influx_points, "FORMAT", 9),
        pytest.raises(HomeAssistantError, match="undo_format"),
    ):
        await c.async_undo_preview(undo_id)
    # a version that knows nothing of InfluxDB refuses it as well
    with pytest.raises(undo.UndoError, match="format"):
        undo.read_header(path)
    other = from_settings({"host": "192.0.2.1"}), {}
    with (
        patch.object(c.influx.keep, "_target", return_value=other),
        pytest.raises(InfluxError, match="other_database"),
    ):
        await c.async_undo_preview(undo_id)
    whole = undo.read_lines(path)
    lines = list(whole)
    with influx_points._open(path) as out:
        influx_points._put(out, lines[:-2])
    with pytest.raises(HomeAssistantError, match="undo_incomplete"):
        await c.async_undo_preview(undo_id)
    path.unlink()
    with pytest.raises(undo.UndoError, match="missing"):
        influx_points.describe(path)


async def test_another_database_waits(server: FakeInflux, c) -> None:
    """The times were confirmed for one database: in another nothing goes by itself."""
    await _set(c, {"default": 1825})
    data = c.store.data.influx
    data["keep_target"], data["keep"] = "elsewhere", 30
    assert (await c.async_influx_status())["keep"]["paused"]
    await c.influx.keep.async_tick(5)
    assert len(_ages(server, "power")) == 5
    looked = await c.async_influx_keep({}, dry_run=True, final=False)
    assert looked["points"] == 9
    await _set(c, {})
    assert not (await c.async_influx_status())["keep"]["paused"]
    assert _ages(server, "power") == [1, 10]


async def test_where_nothing_can_be_deleted(server: FakeInflux, c) -> None:
    """Version 3 cannot delete values, and without a connection there is nothing to do."""
    with patch.object(InfluxClient, "async_version", return_value="3.12.4"):
        assert not (await c.async_influx_status())["keep"]["possible"]
        with pytest.raises(InfluxError, match="no_delete"):
            await _set(c, {"default": 30})
    with (
        patch.object(c.influx.keep, "_target", return_value=(None, {})),
        pytest.raises(InfluxError, match="not_connected"),
    ):
        await _set(c, {"default": 30})


async def test_a_rename_keeps_the_exception(c) -> None:
    """What was sent under the old name keeps its time too."""
    data = c.store.data.influx
    data["keep_own"] = {"sensor.power": 0}
    assert c.influx.follow_rename("sensor.power", "sensor.power_new")
    assert data["keep_own"] == {"sensor.power": 0, "sensor.power_new": 0}
    assert not c.influx.follow_rename("sensor.power", "sensor.power_new")


async def test_pages(server: FakeInflux, c) -> None:
    """More values than one question reads arrive all, in order."""
    before = server.points()
    with patch.object(influx_points, "PAGE", 1):
        await _set(c, {"default": 7})
        undo_id = c.store.data.history[-1]["details"]["undo"]["id"]
        assert _ages(server, "meter") == [1]
        await c.async_undo(undo_id)
    assert server.points() == before


async def test_statistics_with_a_limit_do_not_cover(server: FakeInflux, c) -> None:
    """Long-term statistics that are deleted earlier say nothing of the time that goes."""
    c.store.data.analysis = {"statistics": {"sensor.meter": {}, "sensor.power": {}}}
    c.store.data.stats_keep_months = 6
    looked = await c.async_influx_keep({"default": 365}, dry_run=True, final=False)
    assert looked["uncovered"] == 3
    c.store.data.influx["copy"] = True
    looked = await c.async_influx_keep({"default": 365}, dry_run=True, final=False)
    assert looked["uncovered_names"] == ["light.hall"]


def test_spans() -> None:
    """Each entity is in one span only."""
    now = 1000.0 * DAY
    times = Times(365, {"sensor.a": 7, "sensor.b": 0, "gone.x": 7})
    found = spans(times, ["light", "sensor"], now, since=now - DAY)
    assert [(s.domain, s.names, s.but, (now - s.end) / DAY) for s in found] == [
        ("sensor", ("a",), False, 7),
        ("light", (), True, 365),
        ("sensor", ("a", "b"), True, 365),
    ]
    assert found[0].start == now - 10 * DAY
    assert spans(times, ["sensor"], now, only=["sensor.b", "sensor.c"])[0].names == ("c",)


def test_condition_refuses_nothing_named() -> None:
    """An empty list never means everything."""
    with pytest.raises(InfluxError):
        influx_points.condition(influx_points.Span("sensor", (), 5.0), {})


def test_stored_times() -> None:
    """What has the wrong shape falls back to for ever."""
    kept = ManagerData.from_dict(
        {"influx": {"keep": "x", "keep_own": {"a.b": -1, "a.c": True, "a.d": 7}, "keep_open": 5}}
    ).influx
    assert (kept["keep"], kept["keep_own"], kept["keep_open"]) == (None, {"a.d": 7}, None)
