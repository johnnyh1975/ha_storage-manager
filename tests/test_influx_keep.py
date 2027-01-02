"""How long InfluxDB keeps values: preview, the confirmed run, the night, and Undo."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
import time
from typing import Any
from unittest.mock import patch

from homeassistant.components.recorder.util import session_scope
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util
import pytest
from sqlalchemy import text

from custom_components.storage_manager import influx_keep, influx_points, undo
from custom_components.storage_manager.const import CONF_TARGETED_BACKUP, DOMAIN
from custom_components.storage_manager.influx_client import InfluxClient, InfluxError, from_settings
from custom_components.storage_manager.influx_keep import Times, spans
from custom_components.storage_manager.recorder_tasks import async_run_on_recorder
from custom_components.storage_manager.store import ManagerData

from .conftest import setup_entry
from .fake_influx import FakeInflux
from .helpers import _ws, full_disk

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
    await coordinator.influx.async_connect(
        copy=False, url=server.url, verify_ssl=True, database="ha", **signed
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.influx.async_status()
    return coordinator


def _ages(server: FakeInflux, entity: str, source: str = "home") -> list[int]:
    """The ages in days of what is there of an entity."""
    now = time.time()
    return sorted(
        round((now - at / 10**9) / DAY)
        for _name, tags, _fields, at in server.points()
        if tags.get("entity_id") == entity and tags.get("source", "home") == source
    )


async def _statistics(c, statistic_id: str, days: float) -> None:
    """An hour of long-term statistics, so many days ago."""

    def write(instance: Any) -> None:
        with session_scope(session=instance.get_session()) as session:
            session.execute(
                text(
                    "INSERT INTO statistics_meta (statistic_id, source, mean_type, has_sum) "
                    "VALUES (:s, 'recorder', 1, :no)"
                ),
                {"s": statistic_id, "no": False},
            )
            session.execute(
                text(
                    "INSERT INTO statistics (metadata_id, start_ts, created_ts, mean) "
                    "SELECT id, :at, :at, 1 FROM statistics_meta WHERE statistic_id = :s"
                ),
                {"s": statistic_id, "at": time.time() - days * DAY},
            )

    assert await async_run_on_recorder(c.hass, write)


async def _set(c, change: dict[str, Any], **more: Any) -> dict[str, Any]:
    return await c.influx.async_keep(change, dry_run=False, final=more.get("final", False))


async def test_preview_confirm_and_undo(
    hass: HomeAssistant, server: FakeInflux, c, hass_ws_client
) -> None:
    """A time for all deletes what is older, of this Home Assistant only; Undo brings all of it back."""
    client = await hass_ws_client(hass)
    await _statistics(c, "sensor.meter", 1001)
    # begun later than what goes: that says nothing of the time before
    await _statistics(c, "sensor.power", 500)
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
    await c.undo.async_undo(undo_id)
    assert server.points() == before


async def test_exceptions(server: FakeInflux, c) -> None:
    """One entity longer, one shorter, one for ever; only what gets shorter is looked at."""
    await _set(c, {"default": 365, "own": {"sensor.power": 0, "light.hall": 7}})
    assert len(_ages(server, "power")) == 5
    assert _ages(server, "meter") == [1, 10, 100]
    assert _ages(server, "hall") == [1]
    looked = await c.influx.async_keep({"own": {"sensor.meter": 1095}}, dry_run=True, final=False)
    assert looked["points"] == 0
    looked = await c.influx.async_keep({"own": {"sensor.power": None}}, dry_run=True, final=False)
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
        looked = await c.influx.async_keep({"default": 365}, dry_run=True, final=False)
        assert looked["no_undo"] == "too_many"
        with pytest.raises(InfluxError, match="no_undo"):
            await _set(c, {"default": 365})
        assert len(_ages(server, "power")) == 5
        await _set(c, {"default": 365}, final=True)
    assert _ages(server, "power") == [1, 10, 100]
    assert "undo" not in c.store.data.history[-1]["details"]
    c.options[CONF_TARGETED_BACKUP] = False
    assert await c.influx.keep._async_no_undo(1) == "off"
    c.options[CONF_TARGETED_BACKUP] = True
    with patch.object(undo, "kept_bytes", return_value=undo.MAX_TOTAL_BYTES - 10):
        assert await c.influx.keep._async_no_undo(1) == "full"
    with patch.object(undo, "MAX_TOTAL_BYTES", 10):
        # all the room is free: waiting does not help
        assert await c.influx.keep._async_no_undo(1) == "too_many"
    c.data["disk"]["free"] = 1000
    assert await c.influx.keep._async_no_undo(1) == "no_space"


async def test_a_copy_that_fails_changes_nothing(server: FakeInflux, c) -> None:
    """No whole copy, no deletion, and no new time."""
    with patch.object(type(c.influx.keep), "_async_room", side_effect=[10**9, 10, 500]):
        said = await _set(c, {"default": 365})
    assert said["keep"]["last"]["error"] == "undo_full"
    assert said["keep"]["default"] is None
    # it is known now: said before the next try, not after it
    with patch.object(type(c.influx.keep), "_async_room", return_value=500):
        looked = await c.influx.async_keep({"default": 365}, dry_run=True, final=False)
        assert looked["no_undo"] == "full"
        with pytest.raises(InfluxError, match="no_undo"):
            await _set(c, {"default": 365})
    # more room than then: worth another try, also after a restart
    c.store.data.influx = ManagerData.from_dict({"influx": c.store.data.influx}).influx
    assert c.store.data.influx["keep_last"]["too_large"] == [6, 500]
    assert await c.influx.keep._async_no_undo(6) is None
    c.store.data.influx["keep_last"] = None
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
            await c.undo.async_undo(undo_id)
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
        await c.undo.async_undo(undo_id)
    assert c.store.data.history[-1]["details"]["failed"] == "unreachable"
    server.broken.clear()
    await c.undo.async_undo(undo_id)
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
        await c.undo.async_preview(undo_id)
    # a version that knows nothing of InfluxDB refuses it as well
    with pytest.raises(undo.UndoError, match="format"):
        undo.read_header(path)
    other = influx_keep.Target(from_settings({"host": "192.0.2.1"}), {}, bool)
    with (
        patch.object(c.influx.keep, "_target", return_value=other),
        pytest.raises(InfluxError, match="other_database"),
    ):
        await c.undo.async_preview(undo_id)
    whole = undo.read_lines(path)
    lines = list(whole)
    with influx_points._open(path) as out:
        influx_points._put(out, lines[:-2])
    with pytest.raises(HomeAssistantError, match="undo_incomplete"):
        await c.undo.async_preview(undo_id)
    path.unlink()
    with pytest.raises(undo.UndoError, match="missing"):
        influx_points.describe(path)


async def test_another_database_waits(server: FakeInflux, c) -> None:
    """The times were confirmed for one database: in another nothing goes by itself."""
    await _set(c, {"default": 1825})
    data = c.store.data.influx
    data["keep_target"], data["keep"] = "elsewhere", 30
    assert (await c.influx.async_status())["keep"]["paused"]
    await c.influx.keep.async_tick(5)
    assert len(_ages(server, "power")) == 5
    looked = await c.influx.async_keep({}, dry_run=True, final=False)
    assert looked["points"] == 9
    await _set(c, {})
    assert not (await c.influx.async_status())["keep"]["paused"]
    assert _ages(server, "power") == [1, 10]


async def test_where_nothing_can_be_deleted(server: FakeInflux, c) -> None:
    """Version 3 cannot delete values, and without a connection there is nothing to do."""
    with patch.object(InfluxClient, "async_version", return_value="3.12.4"):
        assert not (await c.influx.async_status())["keep"]["possible"]
        with pytest.raises(InfluxError, match="no_delete"):
            await _set(c, {"default": 30})
    with (
        patch.object(c.influx.keep, "_target", return_value=influx_keep.Target(None, {}, bool)),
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
        await c.undo.async_undo(undo_id)
    assert server.points() == before


async def test_statistics_with_a_limit_do_not_cover(server: FakeInflux, c) -> None:
    """Long-term statistics that are deleted earlier say nothing of the time that goes."""
    await _statistics(c, "sensor.meter", 1001)
    await _statistics(c, "sensor.power", 1001)
    c.store.data.stats_keep_months = 6
    looked = await c.influx.async_keep({"default": 365}, dry_run=True, final=False)
    assert looked["uncovered"] == 3
    assert not looked["copied"]
    # a copy that is only switched on holds nothing yet, one with an error not all
    influx = c.store.data.influx
    for state in ({"copy": True}, {"checked_at": 5.0, "error": "unreachable"}):
        influx.update(state)
        looked = await c.influx.async_keep({"default": 365}, dry_run=True, final=False)
        assert (looked["copied"], looked["uncovered"]) == (False, 3)
    influx["error"] = None
    looked = await c.influx.async_keep({"default": 365}, dry_run=True, final=False)
    assert looked["copied"] and looked["uncovered_names"] == ["light.hall"]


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


def _config(hass: HomeAssistant, content: str) -> None:
    (Path(hass.config.config_dir) / "configuration.yaml").write_text(content)


async def test_what_someone_condensed_stays(server: FakeInflux, c) -> None:
    """Means in another measurement, or beside the values, keep the tags and are not ours."""
    old = int(time.time()) - 900 * DAY
    condensed = [
        ("s", f"W_1h,domain=sensor,entity_id=power,source=home mean=5 {old}"),
        ("s", f"daily,domain=sensor,entity_id=power,source=home value=5 {old}"),
        ("s", f"W,domain=sensor,entity_id=other,source=home mean=5 {old}"),
        # beside the entity's own values nothing tells them apart in a deletion
        ("s", f"W,domain=sensor,entity_id=mixed,source=home mean=5 {old}"),
        ("s", f"W,domain=sensor,entity_id=mixed,source=home value=5 {old + 1}"),
    ]
    server.lines += condensed
    looked = await c.influx.async_keep({"default": 365}, dry_run=True, final=False)
    assert looked["points"] == 6
    assert looked["foreign"] == ["W: sensor.mixed", "W_1h", "daily"]
    await _set(c, {"default": 365})
    await c.influx.keep.async_tick(5)
    assert all(line in server.lines for line in condensed)


@pytest.mark.parametrize("takes_policy", [True, False])
async def test_other_retention_policies(server: FakeInflux, c, takes_policy: bool) -> None:
    """Values condensed into another policy stay; where that cannot be, nothing is deleted."""
    server.takes_policy = takes_policy
    old = int(time.time()) - 900 * DAY
    kept = [("s", f"W,domain=sensor,entity_id=power,source=home value=5 {old}")]
    server.policies["years"] = list(kept)
    if takes_policy:
        await _set(c, {"default": 365})
        assert _ages(server, "power") == [1, 10, 100]
    else:
        with pytest.raises(InfluxError, match="policies"):
            await c.influx.async_keep({"default": 365}, dry_run=True, final=False)
        with pytest.raises(InfluxError, match="policies"):
            await _set(c, {"default": 365})
        assert len(_ages(server, "power")) == 5
    assert server.policies["years"] == kept
    # nothing of the kind in there: deleted, with a server of either kind
    server.policies["years"] = []
    await _set(c, {"default": 90})
    assert _ages(server, "power") == [1, 10]


async def test_lines_that_cannot_be_read(server: FakeInflux, c, hass: HomeAssistant) -> None:
    """Without its tag, the values of the second Home Assistant would go too."""
    await _set(c, {"default": 365})
    data = c.store.data.influx
    data["keep_open"] = {"only": None}
    _config(hass, "influxdb:\n  tags: {source: !secret gone}\n")
    with pytest.raises(InfluxError, match="unreadable"):
        await c.influx.async_keep({"default": 90}, dry_run=True, final=False)
    await c.influx.keep.async_tick(5)
    assert data["keep_last"]["error"] == "unreadable"
    assert len(_ages(server, "power", "cabin")) == 5
    assert not (await c.influx.async_status())["keep"]["paused"]
    # other tags than those it was confirmed with: asked again
    _config(hass, "influxdb: {}\n")
    await c.influx.keep.async_tick(5)
    assert len(_ages(server, "power", "cabin")) == 5
    assert (await c.influx.async_status())["keep"]["paused"]
    # one entity alone would confirm the times of all others with it
    with pytest.raises(InfluxError, match="paused"):
        await c.influx.async_keep({"own": {"light.hall": 0}}, dry_run=True, final=False)


async def test_one_entity_while_a_run_is_open(server: FakeInflux, c) -> None:
    """The question then says that it is about all of them."""
    await _set(c, {"default": 365})
    c.store.data.influx["keep_open"] = {"only": None}
    server.lines.append(
        ("s", f"W,domain=sensor,entity_id=power,source=home value=5 {int(time.time()) - 900 * DAY}")
    )
    looked = await c.influx.async_keep({"own": {"light.hall": 0}}, dry_run=True, final=False)
    assert looked["all"] and looked["names"] == ["sensor.power"]


async def test_nothing_to_delete_yet(server: FakeInflux, c) -> None:
    """A shorter time deletes every night from now on: said also when nothing goes today."""
    looked = await c.influx.async_keep({"default": 1825}, dry_run=True, final=False)
    assert looked["points"] == 0 and looked["shorter"]
    await _set(c, {"default": 1825})
    looked = await c.influx.async_keep({"default": None}, dry_run=True, final=False)
    assert not looked["shorter"]


async def test_a_rename_drops_a_shorter_time(server: FakeInflux, c) -> None:
    """What the id was given for another entity is not taken over unasked."""
    data, follow = c.store.data.influx, c.influx.follow_rename
    data.update(keep=365, keep_own={"sensor.a": 7, "sensor.b": 0, "sensor.long": 1825})
    assert follow("sensor.b", "sensor.a")
    assert data["keep_own"]["sensor.a"] == 0
    data["keep_own"]["sensor.a"] = 7
    assert follow("sensor.new", "sensor.a")
    assert "sensor.a" not in data["keep_own"]
    # a longer one costs space only
    assert not follow("sensor.new", "sensor.long")
    data["keep_own"] = {"sensor.a": 7}
    assert c.influx.keep.drop_leftover("sensor.long") is None
    assert c.influx.keep.drop_leftover("sensor.a") == 7
    assert data["keep_own"] == {}


async def test_undo_after_a_rename(server: FakeInflux, c) -> None:
    """The time goes back under the new name too, and what came back stays."""
    await _set(c, {"own": {"sensor.power": 30}})
    undo_id = c.store.data.history[-1]["details"]["undo"]["id"]
    c.store.data.renamed.append(["sensor.power", "sensor.power2", time.time() + 1])
    c.influx.follow_rename("sensor.power", "sensor.power2")
    await c.undo.async_undo(undo_id)
    data = c.store.data.influx
    assert data["keep_own"] == {}
    data.update(keep=30, keep_at=time.time())
    now = time.time()
    server.lines.append(
        ("s", f"W,domain=sensor,entity_id=power,source=home value=5 {int(now - 31 * DAY)}")
    )
    with patch.object(influx_keep.time, "time", return_value=now + DAY / 2):
        await c.influx.keep.async_tick(5)
    assert 31 in _ages(server, "power")


async def test_a_clock_that_is_wrong(server: FakeInflux, c) -> None:
    """Neither far from the clock of InfluxDB nor after a long pause is anything deleted."""
    await _set(c, {"default": 365})
    data = c.store.data.influx
    with patch.object(InfluxClient, "async_away", return_value=DAY):
        await c.influx.keep.async_tick(5)
    assert data["keep_last"]["error"] == "clock"
    later = time.time() + 4000 * DAY
    with patch.object(influx_keep.time, "time", return_value=later):
        await c.influx.keep.async_tick(9)
    assert _ages(server, "power") == [1, 10, 100]
    assert (await c.influx.async_status())["keep"]["paused"]


async def test_an_answer_of_another_shape(server: FakeInflux, c) -> None:
    """Said in the panel; the copy of the statistics goes on."""
    await _set(c, {"default": 365})
    server.broken["SHOW TAG VALUES"] = (200, '{"results":[{"series":[{"name":"W"}]}]}')
    data = c.store.data.influx
    data["keep_at"] -= 2 * DAY
    with patch.object(c.influx, "start") as start:
        await c.influx.async_tick(dt_util.now())
        assert data["keep_last"]["error"] == "answer"
        with patch.object(c.influx.keep, "async_tick", side_effect=RuntimeError("x")):
            await c.influx.async_tick(dt_util.now())
    assert start.call_count == 2


async def test_unloaded_meanwhile(server: FakeInflux, c) -> None:
    """The times may be others by the next start: it stops between two steps."""
    with patch.object(influx_keep.InfluxKeep, "_stopped", return_value=True):
        said = await _set(c, {"default": 365})
    assert said["keep"]["last"]["error"] == "stopped" and said["keep"]["open"]
    assert len(_ages(server, "power")) == 5


def test_names_of_home_assistant() -> None:
    """Units, the names in the lines, and those by entity or kind."""
    named = influx_points.naming(
        {
            "default_measurement": "rest",
            "component_config_glob": {"sensor.x*": {"override_measurement": "apart"}},
            "component_config": {"sensor.y": None},
        },
        {"drops"},
    )
    for name in ("°C", "kWh", "drops", "rest", "apart", "state", "sensor", "sensor.a"):
        assert named(name, "sensor"), name
    assert named("sensor__power", "sensor")
    for name in ("W_1h", "light.a", "light", "sensor_means", "daily"):
        assert not named(name, "sensor"), name


# ---- what the second review found --------------------------------------


async def test_what_is_deleted_is_what_was_counted(server: FakeInflux, c) -> None:
    """Nothing goes that the preview did not name, not even beside a named value."""
    old = int(time.time()) - 900 * DAY
    stays = [
        # someone's means of an entity that has no old values of its own there
        ("s", f"W,domain=sensor,entity_id=means,source=home mean_value=5 {old}"),
        # of a second Home Assistant that has a tag of its own
        ("s", f"W,domain=sensor,entity_id=power,source=home,site=cabin value=5 {old}"),
        ("s", f"W,domain=sensor,entity_id=there,site=cabin value=5 {old}"),
    ]
    server.lines += stays
    looked = await c.influx.async_keep({"default": 365}, dry_run=True, final=False)
    assert looked["points"] == 6 and looked["foreign"] == ["W (site)"]
    await _set(c, {"default": 365})
    assert c.store.data.influx["keep_last"]["error"] is None
    assert all(line in server.lines for line in stays)


async def test_undo_with_several_types_of_a_field(server: FakeInflux, c) -> None:
    """An attribute that was a number once and a text later comes back as both."""
    old = int(time.time()) - 900 * DAY
    server.lines += [
        ("s", f"W,domain=sensor,entity_id=mode,source=home value=1,mode={said} {old + n}")
        for n, said in enumerate(("1.0", '"eco"', "true", "5.0"))
    ]
    before = server.points()
    await _set(c, {"default": 365})
    assert not _ages(server, "mode")
    await c.undo.async_undo(c.store.data.history[-1]["details"]["undo"]["id"])
    after = server.points()
    assert len(after) == len(before) and all(one in after for one in before)


async def test_a_name_that_leads_elsewhere(server: FakeInflux, c) -> None:
    """Version 2 can read another bucket under this name than it writes to: nothing is deleted."""
    if server.major == 1:
        pytest.skip("only version 2 has such mappings")
    server.mapped["ha"] = "old"
    with pytest.raises(InfluxError, match="bucket"):
        await c.influx.async_keep({"default": 365}, dry_run=True, final=False)
    server.mapped.clear()
    server.broken["/api/v2/dbrps"] = (200, "{}")
    with pytest.raises(InfluxError, match="bucket"):
        await c.influx.async_keep({"default": 365}, dry_run=True, final=False)
    assert len(_ages(server, "power")) == 5


async def test_an_answer_cut_short(server: FakeInflux, c) -> None:
    """Half an answer would hide values that must stay."""
    server.rows = 1
    with pytest.raises(InfluxError, match="partial"):
        await _set(c, {"default": 365})
    assert len(_ages(server, "power")) == 5


async def test_a_pause_ends_with_the_confirmation(server: FakeInflux, c) -> None:
    """After sixty days away the same time is confirmed again, and the nights go on."""
    await _set(c, {"default": 365})
    data = c.store.data.influx
    data["keep_at"] -= 60 * DAY
    await c.influx.keep.async_tick(5)
    assert (await c.influx.async_status())["keep"]["paused"]
    await _set(c, {"default": 365})
    assert time.time() - data["keep_at"] < DAY
    await c.influx.keep.async_tick(5)
    assert not (await c.influx.async_status())["keep"]["paused"]


async def test_the_activity_says_what_failed(server: FakeInflux, c) -> None:
    """An entry of a deletion that did not work is no entry of one that did."""
    server.broken["DELETE"] = (500, "boom")
    said = await _set(c, {"default": 365})
    details = c.store.data.history[-1]["details"]
    assert details["failed"] == said["keep"]["last"]["error"] == "answer"
    server.broken.clear()
    await _set(c, {"default": 365})
    assert "failed" not in c.store.data.history[-1]["details"]


async def test_while_the_server_is_away(server: FakeInflux, c) -> None:
    """The times are still shown, and that nothing can be changed now."""
    await _set(c, {"default": 365})
    server.broken["/ping"] = (502, "")
    keep = (await c.influx.async_status())["keep"]
    assert keep["away"] and keep["possible"] and keep["default"] == 365


def test_own_tag_with_the_name_of_a_field() -> None:
    """Without its kind, InfluxDB takes the field and refuses the deletion."""
    span = influx_points.Span("sensor", ("a",), 5.0)
    where = influx_points.condition(span, {"source": "home"}, ["site"])
    assert "(\"source\"::tag = 'home' OR \"source\"::tag = '')" in where
    assert "\"site\"::tag = ''" in where


# ---- what the third review found ---------------------------------------


def _runs(c) -> list[dict[str, Any]]:
    return [h["details"] for h in c.store.data.history if h["action"] == "influx_keep_run"]


async def _night(c, days: float) -> None:
    """The nightly run, so many days after the last one."""
    c.store.data.influx["keep_at"] -= days * DAY
    await c.influx.keep.async_tick(5)


async def test_numbers_and_texts_of_one_entity(server: FakeInflux, c) -> None:
    """5.3, then "low": the preview counts both, and "on", which is both, once."""
    old = int(time.time()) - 900 * DAY
    head = "W,domain=sensor,entity_id=level,source=home"
    server.lines += [("s", f"{head} value={n} {old + n}") for n in range(5)]
    server.lines += [("s", f'{head} state="low" {old + 10 + n}') for n in range(4)]
    looked = await c.influx.async_keep({"default": 365}, dry_run=True, final=False)
    assert looked["points"] == 6 + 9
    said = await _set(c, {"default": 365})
    assert said["keep"]["last"]["points"] == 15 and not _ages(server, "level")


async def test_a_night_that_breaks_off_is_named(server: FakeInflux, c) -> None:
    """What went until then is gone all the same, and the rest goes with the next one."""
    await _set(c, {"default": 365})
    at = int(time.time()) - 366 * DAY
    for name in ("W", "kWh"):
        server.lines.append(("s", f"{name},domain=sensor,entity_id=x,source=home value=1 {at}"))
    real, done = InfluxClient.async_delete, []

    async def once(self, query: str) -> None:
        if "storage_manager_none" not in query:
            done.append(query)
            if len(done) > 1:
                raise InfluxError("unreachable")
        await real(self, query)

    with patch.object(InfluxClient, "async_delete", once):
        await _night(c, 2)
    # what went, and that it broke off
    assert [(r["count"], r.get("failed")) for r in _runs(c)] == [(1, None), (0, "unreachable")]
    await _night(c, 0)
    assert [(r["count"], r.get("failed")) for r in _runs(c)] == [(0, "unreachable"), (2, None)]


async def test_a_stop_in_the_night_loses_no_entry(server: FakeInflux, c) -> None:
    """Named after each table, while the store still takes it."""
    await _set(c, {"default": 365})
    at = int(time.time()) - 366 * DAY
    for name in ("W", "kWh"):
        server.lines.append(("s", f"{name},domain=sensor,entity_id=x,source=home value=1 {at}"))
    seen: list[int] = []
    real = InfluxClient.async_delete

    async def noted(self, query: str) -> None:
        seen.append(sum(r["count"] for r in _runs(c)))
        await real(self, query)

    with patch.object(InfluxClient, "async_delete", noted):
        await _night(c, 2)
    assert seen[-2:] == [0, 1]


async def test_what_stays_stays_at_night(server: FakeInflux, c) -> None:
    """The night looks at a few days, where nothing says that someone else writes there too."""
    now = int(time.time())
    head = "W,domain=sensor,entity_id=mixed,source=home"
    server.lines += [
        ("s", f"{head} mean=5 {now - 900 * DAY}"),
        ("s", f"{head} value=5 {now - 900 * DAY + 1}"),
        ("s", f"{head} value=6 {now - 366 * DAY}"),
    ]
    await _set(c, {"default": 365})
    assert c.store.data.influx["keep_apart"] == ["W: sensor.mixed"]
    await _night(c, 2)
    assert len(_ages(server, "mixed")) == 3 and not _runs(c)
    # cleaned up by hand, and confirmed again: it goes with the others
    server.lines = [one for one in server.lines if "mean=5" not in one[1]]
    await _set(c, {"default": 180})
    assert c.store.data.influx["keep_apart"] == [] and not _ages(server, "mixed")


async def test_a_run_cut_short_is_counted_once(server: FakeInflux, c) -> None:
    """The night does the rest of it and its own part, which can be the same values."""
    await _set(c, {"default": 365})
    at = int(time.time()) - 366 * DAY
    for only in (None, ["sensor.x"]):
        for name in ("x", "y"):
            server.lines.append(("s", f"W,domain=sensor,entity_id={name},source=home value=1 {at}"))
        c.store.data.influx["keep_open"] = {"only": only}
        c.store.data.history.clear()
        await _night(c, 2)
        assert [r["count"] for r in _runs(c)] == [2]
        assert not _ages(server, "x") + _ages(server, "y")


async def test_a_damaged_database_makes_the_night_wait(server: FakeInflux, c) -> None:
    """What is in InfluxDB may be the only good copy then."""
    await _set(c, {"default": 365})
    at = int(time.time()) - 366 * DAY
    server.lines.append(("s", f"W,domain=sensor,entity_id=x,source=home value=1 {at}"))
    c.store.data.integrity = {"result": "corrupt"}
    await _night(c, 2)
    assert _ages(server, "x") == [366]
    c.store.data.integrity = None
    await _night(c, 0)
    assert not _ages(server, "x")


async def test_deleted_but_not_looked_at(server: FakeInflux, c) -> None:
    """The answer that says "nothing was deleted" would be wrong after the deletion."""
    real = influx_points.async_delete

    async def then_cut(*args: Any) -> None:
        await real(*args)
        server.broken["SELECT count"] = (200, '{"results":[{"partial":true}]}')

    with patch.object(influx_points, "async_delete", then_cut):
        said = await _set(c, {"default": 365})
    assert said["keep"]["last"]["error"] == "left" and said["keep"]["open"]


async def test_the_fields_are_asked_for_at_once(server: FakeInflux, c) -> None:
    """Naming many measurements takes InfluxDB minutes (squared, times the shards)."""
    asked: list[str] = []
    real = InfluxClient.async_query

    async def noted(self, query: str, **more: Any) -> Any:
        asked.append(query)
        return await real(self, query, **more)

    with patch.object(InfluxClient, "async_query", noted):
        await c.influx.async_keep({"default": 365}, dry_run=True, final=False)
    assert [q for q in asked if q.startswith("SHOW FIELD KEYS")] == ["SHOW FIELD KEYS"]


async def test_a_way_back_that_cannot_be_noted(server: FakeInflux, c) -> None:
    """No deletion and no new time, and no Undo the next start would delete again."""
    before = server.points()
    with full_disk():
        said = await _set(c, {"default": 365})
    assert said["keep"]["last"]["error"] == "no_copy" and said["keep"]["default"] is None
    assert server.points() == before
    assert not list(undo.undo_dir(c.hass.config.config_dir).glob("*"))

    await _set(c, {"default": 365})
    shorter = server.points()
    undo_id = c.store.data.history[-1]["details"]["undo"]["id"]
    with full_disk(), pytest.raises(HomeAssistantError, match="not_saved"):
        await c.undo.async_undo(undo_id)
    assert server.points() == shorter and c.store.data.influx["keep"] == 365
    await c.undo.async_undo(undo_id)
    assert server.points() == before
