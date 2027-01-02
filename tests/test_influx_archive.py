"""Archived history: copied, compared, and only then shorter in Home Assistant."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
import time
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.components.recorder.util import session_scope
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.loader import async_get_integration
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from sqlalchemy import text
import yaml

from custom_components.storage_manager import influx_archive, influx_check, influx_filter
from custom_components.storage_manager.const import DOMAIN, ISSUE_ARCHIVE
from custom_components.storage_manager.influx_client import InfluxClient, InfluxError
from custom_components.storage_manager.recorder_tasks import async_run_on_recorder
from custom_components.storage_manager.store import ManagerData

from .conftest import setup_entry
from .fake_influx import FakeInflux
from .helpers import Q_STATES, _query, _ws

pytestmark = pytest.mark.usefixtures("socket_enabled", "prepared_hass")

DAY = 86400
AWAY = {"/ping": (503, ""), "/write": (503, ""), "/query": (503, "")}
POWER, DOOR = "sensor.power", "binary_sensor.door"


@pytest.fixture
async def server() -> AsyncIterator[FakeInflux]:
    """An InfluxDB 1 that asks nobody to sign in."""
    fake = FakeInflux(1, data={"ha": {}})
    await fake.start()
    yield fake
    await fake.stop()


async def _age(hass: HomeAssistant, entity_id: str, ages: list[float]) -> None:
    """Give the rows of an entity, oldest first, these ages in days."""

    def write(instance: Any) -> None:
        with session_scope(session=instance.get_session()) as session:
            ids = session.execute(
                text(
                    "SELECT s.state_id FROM states s JOIN states_meta m "
                    "ON m.metadata_id = s.metadata_id WHERE m.entity_id = :e ORDER BY s.state_id"
                ),
                {"e": entity_id},
            ).scalars()
            for state_id, age in zip(list(ids), ages, strict=True):
                at = time.time() - age * DAY
                session.execute(
                    text(
                        "UPDATE states SET last_updated_ts = :at, last_changed_ts = NULL, "
                        "old_state_id = NULL WHERE state_id = :i"
                    ),
                    {"at": at, "i": state_id},
                )

    assert await async_run_on_recorder(hass, write)


async def _record(hass: HomeAssistant, entity_id: str, values: dict[float, str]) -> None:
    """Age in days -> state, oldest first."""
    for n, value in enumerate(values.values()):
        hass.states.async_set(entity_id, value, {"unit_of_measurement": "W", "n": n})
    await async_wait_recording_done(hass)
    await _age(hass, entity_id, list(values))


async def _kept(hass: HomeAssistant, entity_id: str = POWER) -> list[int]:
    """The ages of the rows Home Assistant has, in days."""
    now = time.time()
    return [round((now - at) / DAY) for _s, at, _a in await _query(hass, Q_STATES, entity_id)]


def _there(server: FakeInflux, entity: str = "power") -> list[tuple[int, Any]]:
    """(age in days, value or text) of the points of an entity."""
    now = time.time()
    return [
        (round((now - at / 10**9) / DAY), fields.get("state", fields.get("value")))
        for _name, tags, fields, at in server.points()
        if tags.get("entity_id") == entity
    ]


@pytest.fixture
async def c(hass: HomeAssistant, server: FakeInflux):
    """The coordinator, connected; two entities with history of nine days."""
    if not (await async_get_integration(hass, "influxdb")).config_flow:
        pytest.skip("no dialog before 2026.3")
    config = Path(hass.config.config_dir)
    (config / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
        "influxdb:\n  tags: {source: home}\n  exclude:\n    entities: [sensor.kept_back]\n"
    )
    (config / "packages").mkdir(exist_ok=True)
    coordinator = (await setup_entry(hass)).runtime_data
    await _record(hass, POWER, {9: "1.5", 5: "2.5", 4: "unavailable", 2: "3.5", 1: "4.5"})
    await _record(hass, DOOR, {8: "on", 6: "off", 1: "on"})
    await coordinator.influx.async_connect(
        copy=False, url=server.url, verify_ssl=True, database="ha"
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.influx.async_status()
    await coordinator.async_run_analysis()
    server.lines.clear()
    with patch.object(coordinator, "rules_ready", return_value=True):
        yield coordinator


async def _on(hass: HomeAssistant, c, *names: str, final: bool = False) -> dict[str, Any]:
    await c.influx.archive.async_switch(list(names or (POWER,)), on=True, final=final)
    await hass.async_block_till_done(wait_background_tasks=True)
    return c.store.data.influx["archive"]


async def test_since_when_the_archive_can_have_values(hass: HomeAssistant, c) -> None:
    """As far back as Home Assistant kept them when it began."""
    assert c.influx.archive.status()["from"] is None
    began = (await _on(hass, c))["on"][POWER]["since"]
    assert c.influx.archive.status()["from"] == began - c.rules.standard() * 86400


async def _short(hass: HomeAssistant, c, days: int = 3) -> dict[str, Any]:
    looked = await c.async_influx_archive_shorten(days, dry_run=True, expect={})
    await c.async_influx_archive_shorten(days, dry_run=False, expect=looked["plan"])
    await hass.async_block_till_done(wait_background_tasks=True)
    return looked


async def test_from_the_switch_to_the_night(
    hass: HomeAssistant, server: FakeInflux, c, hass_ws_client
) -> None:
    """Switched on: copied, nothing deleted. Confirmed: shorter, with Undo. Then every night."""
    client = await hass_ws_client(hass)
    found = (await _ws(client, {"type": f"{DOMAIN}/influx_archive"}))["result"]
    assert found["state"] == "ready"
    row = found["rows"][POWER]
    assert (row["on"], row["days"]) == (False, 3) and 0 < row["frees"] < row["bytes"]

    ask = {"type": f"{DOMAIN}/influx_archive_switch", "names": [POWER, DOOR]}
    assert (await _ws(client, {**ask, "on": True}))["success"]
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _there(server) == [(9, 1.5), (5, 2.5), (2, 3.5), (1, 4.5)]
    assert _there(server, "door") == [(8, "on"), (6, "off"), (1, "on")]
    assert await _kept(hass) == [9, 5, 4, 2, 1]
    row = (await _ws(client, {"type": f"{DOMAIN}/influx_archive"}))["result"]["rows"][POWER]
    assert (row["values"], row["without"], row["problem"], row["short"]) == (4, 1, None, False)
    data = c.store.data.influx["archive"]
    assert data["held"] == [] and c.store.data.retention == {}
    # a restart forgets nothing
    assert ManagerData.from_dict(c.store.data.as_dict()).influx["archive"] == data

    ask = {"type": f"{DOMAIN}/influx_archive_shorten", "days": 3}
    looked = (await _ws(client, {**ask, "dry_run": True}))["result"]
    assert looked["entity_ids"] and set(looked["plan"]) == {POWER, DOOR}
    assert (looked["values"], looked["without"], looked["stays"]) == (7, 1, {})
    assert set(looked["no_statistics"]) == {POWER, DOOR} and looked["safety"]
    assert await _kept(hass) == [9, 5, 4, 2, 1]
    done = (await _ws(client, {**ask, "expect": {POWER: 3, DOOR: 3}}))["result"]
    await hass.async_block_till_done(wait_background_tasks=True)
    assert done["options"] == [1, 3, 7] and done["standard"] == 10
    assert await _kept(hass) == [2, 1] and await _kept(hass, DOOR) == [1]
    assert c.store.data.retention == {POWER: "3", DOOR: "3"}
    assert data["held"] == [DOOR, POWER]
    status = (await c.influx.async_status())["archive"]
    assert (status["on"], status["short"], status["error"]) == (2, 2, None)
    assert status["last"]["entities"] == 2 and status["last"]["undo"]
    entry = next(e for e in c.store.data.history if e["action"] == "influx_archive")

    # the night: a day later one more value is old, and one InfluxDB lost is sent again
    await _age(hass, POWER, [3.5, 2])
    server.lines.clear()
    await c.async_nightly("test")
    assert await _kept(hass) == [2]
    assert (4, 3.5) in _there(server)
    ran = c.store.data.history[-1]
    assert (ran["action"], ran["details"]["entities"]) == ("influx_archive_run", 2)

    # Undo: the time before is back, and no run deletes the rows again
    await c.undo.async_undo(entry["details"]["undo"]["id"])
    assert c.store.data.retention == {}
    assert await _kept(hass) == [9, 5, 4, 2]
    await c.async_nightly("test")
    assert await _kept(hass) == [9, 5, 4, 2]
    assert set(data["on"]) == {POWER, DOOR} and data["on"][POWER]["set"] is None


async def test_nothing_goes_that_influxdb_does_not_have(
    hass: HomeAssistant, server: FakeInflux, c
) -> None:
    """A value it does not take keeps the whole entity; the other one is shortened."""
    server.refuses.add("value=2.5")
    data = await _on(hass, c, POWER, DOOR)
    entry = data["on"][POWER]
    assert (entry["problem"], entry["missing"]) == ("refused", 1)
    assert _there(server) == [(9, 1.5), (2, 3.5), (1, 4.5)]
    assert data["failed_since"]
    looked = await _short(hass, c)
    assert (looked["entity_ids"], looked["stays"]) == ([DOOR], {POWER: "refused"})
    assert await _kept(hass) == [9, 5, 4, 2, 1] and await _kept(hass, DOOR) == [1]
    # also where the user sets the shorter time by hand: every run waits
    await c.retention.async_apply_recorder_changes(retention={POWER: "3"})
    await c.async_nightly("test")
    assert await _kept(hass) == [9, 5, 4, 2, 1]
    assert c.store.data.influx["archive"]["run"]["kept"] == 1
    server.refuses.clear()
    await c.async_nightly("test")
    assert await _kept(hass) == [2, 1]
    assert entry["problem"] is None and data["failed_since"] is None


async def test_influxdb_is_away(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """Nothing is deleted meanwhile; the hour after it is back catches up."""
    data = await _on(hass, c)
    await _short(hass, c)
    await _age(hass, POWER, [4, 2])
    server.broken |= AWAY
    await c.async_nightly("test")
    assert await _kept(hass) == [4, 2]
    assert data["error"] == "unreachable"
    archive = c.influx.archive
    # the standard: Home Assistant deletes by itself then
    assert abs(archive.deadline() - time.time() - 7 * DAY) < DAY
    c.store.data.influx["away_since"] = time.time() - DAY
    assert abs(archive.deadline() - time.time() - 9 * DAY) < 60
    with patch.object(c.rules, "enforced", return_value=True):
        assert archive.deadline() is None
    assert not archive.failing_long()
    data["failed_since"] = time.time() - 2 * DAY
    await c.async_refresh()
    issue = ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_ARCHIVE)
    assert issue.translation_key == ISSUE_ARCHIVE
    assert issue.translation_placeholders["panel"].endswith("#longterm")
    sensor = hass.states.get("binary_sensor.storage_manager_problem")
    assert sensor.state == "on" and "influxdb_archive" in sensor.attributes["problems"]
    with pytest.raises(InfluxError, match="unreachable"):
        await c.async_influx_archive_shorten(1, dry_run=False, expect={POWER: 1})
    assert (await c.influx.archive.async_list())["state"] == "unreachable"
    server.broken.clear()
    await c.influx.archive.async_tick()
    assert await _kept(hass) == [2]
    assert data["error"] is None and data["failed_since"] is None
    await c.async_refresh()
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_ARCHIVE) is None


async def test_a_run_uses_the_settings_of_its_moment(
    hass: HomeAssistant, server: FakeInflux, c
) -> None:
    """A longer time chosen while InfluxDB was away: the late run deletes nothing."""
    await _on(hass, c)
    await _short(hass, c)
    await _age(hass, POWER, [4, 2])
    server.broken |= AWAY
    await c.async_nightly("test")
    c.tiers.set_tier(POWER, "7")
    server.broken.clear()
    await c.influx.archive.async_tick()
    assert await _kept(hass) == [4, 2]


async def test_the_standard_is_held_back_too(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """While the recorder keeps more than the standard, our own run spares what is archived."""
    server.refuses.add("value=1.5")
    data = await _on(hass, c, POWER, DOOR)
    await _age(hass, POWER, [12, 11, 5, 4, 3])
    await _age(hass, DOOR, [12, 11, 3])
    with (
        patch.object(c.rules, "enforced", return_value=True),
        patch.object(c.rules, "standard", return_value=10),
    ):
        await c.standard_run.async_run()
        assert await _kept(hass) == [12, 11, 5, 4, 3]
        assert await _kept(hass, DOOR) == [12, 11, 3]
        await c.influx.archive.async_run()
    assert await _kept(hass) == [12, 11, 5, 4, 3]
    assert await _kept(hass, DOOR) == [3]
    assert data["on"][POWER]["problem"] == "refused"


async def test_too_late_or_changed(
    hass: HomeAssistant, server: FakeInflux, c, caplog: pytest.LogCaptureFixture
) -> None:
    """The comparison counts only right after it, and not once Undo wrote rows back."""
    data = await _on(hass, c)
    archive = c.influx.archive
    covers = archive._covers
    with patch.object(archive, "_covers", lambda begun: covers((begun[0] - 5 * 3600, begun[1]))):
        await _short(hass, c)
    assert data["last"]["error"] == "slow" and await _kept(hass) == [9, 5, 4, 2, 1]
    assert c.store.data.retention == {}

    def undone(begun: Any) -> None:
        archive.rows_came_back()
        covers(begun)

    with patch.object(archive, "_covers", undone):
        await _short(hass, c)
    assert data["last"]["error"] == "slow" and await _kept(hass) == [9, 5, 4, 2, 1]
    # the safety chain has the last word
    with patch.object(
        c.purge,
        "async_now",
        return_value={"blocked": {"reason": "no_backup", "detail": "7"}},
    ):
        await _short(hass, c)
    last = data["last"]
    assert (last["error"], last["reason"], last["detail"]) == ("blocked", "no_backup", "7")
    with patch.object(c.purge, "async_now", side_effect=HomeAssistantError("x")):
        await _short(hass, c)
    assert data["last"]["error"] == "failed"

    def chosen(_begun: Any) -> None:
        c.store.data.retention[POWER] = "7"  # right before the deletion

    with patch.object(archive, "_covers", chosen):
        await _short(hass, c)
    assert data["last"]["error"] == "changed" and await _kept(hass) == [9, 5, 4, 2, 1]
    c.store.data.retention.clear()
    # a page of the database, or what a test does not know: said, and logged
    with patch.object(c.purge, "async_now", side_effect=RuntimeError("x")):
        await _short(hass, c)
    assert data["last"]["error"] == "failed" and archive.status()["running"] is None
    assert "not shortened" in caplog.text
    await _short(hass, c)
    assert data["last"]["error"] is None and await _kept(hass) == [2, 1]


async def test_switched_off_again(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """Home Assistant keeps the time from before; what InfluxDB has stays there."""
    data = await _on(hass, c)
    c.store.data.influx["keep_own"] = {POWER: 30}
    assert c.influx.keep._times.of(POWER) is None
    await _short(hass, c)
    assert c.store.data.influx["keep_own"] == {}
    with pytest.raises(InfluxError, match="archived"):
        await c.influx.async_keep({"own": {POWER: 30}}, dry_run=True, final=False)
    # no longer sent: no longer archived either
    await c.influx.async_switch([POWER], on=False)
    assert data["on"] == {} and data["held"] == [POWER]
    assert c.store.data.retention == {}
    times = c.influx.keep._times
    assert times.of(POWER) is None and POWER in times.archived
    await c.async_nightly("test")
    assert await _kept(hass) == [2, 1]


async def test_the_time_of_the_archive(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """The time for all does not touch it; its own one does, with a preview and Undo."""
    await _on(hass, c)
    await _short(hass, c)
    now = int(time.time())
    server.lines += [
        ("s", f"W,domain=sensor,entity_id={e},source=home value=8 {now - 400 * DAY}")
        for e in ("power", "other")
    ]
    await c.influx.async_keep({"default": 30}, dry_run=False, final=False)
    assert (400, 8.0) in _there(server) and not _there(server, "other")
    status = (await c.influx.async_status())["keep"]
    assert (status["archive"], status["archived"]) == (None, 1)
    looked = await c.influx.async_keep({"archive": 365}, dry_run=True, final=False)
    assert (looked["points"], looked["archived"], looked["names"]) == (1, 1, [POWER])
    with pytest.raises(HomeAssistantError, match="Unsupported"):
        await c.influx.async_keep({"archive": 7}, dry_run=True, final=False)
    await c.influx.async_keep({"archive": 365}, dry_run=False, final=False)
    assert (400, 8.0) not in _there(server)
    archive = c.store.data.influx["archive"]
    assert archive["keep"] == 365
    entry = c.store.data.history[-1]
    assert entry["details"]["archive"] == 365
    await c.undo.async_undo(entry["details"]["undo"]["id"])
    assert (400, 8.0) in _there(server) and archive["keep"] is None


async def test_what_cannot_be_archived(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """Every reason has a name, and nothing is switched on."""
    data = c.store.data
    archive = c.influx.archive

    async def why() -> str:
        with pytest.raises(InfluxError) as err:
            await c.influx.archive.async_switch([POWER], on=True)
        assert data.influx["archive"]["on"] == {}
        return err.value.key

    server.retention = "720h0m0s"
    assert await why() == "keeps"
    assert (await c.influx.archive.async_list())["state"] == "keeps"
    server.retention = "0s"
    data.integrity = {"result": "corrupt"}
    assert await why() == "damaged"
    data.integrity = None
    data.retention[POWER] = "drop"
    assert await why() == "not_recorded"
    data.retention.clear()
    with patch.object(c.influx.watch, "sender", return_value=(None, False)):
        assert await why() == "not_sending"
    with patch.object(c.influx.watch, "sender", return_value=(None, True)):
        assert await why() == "version"
    with patch.object(influx_archive.InfluxClient, "async_away", return_value=DAY):
        assert await why() == "clock"
    with patch.object(c, "database_ready", False):
        assert await why() == "database"
    with pytest.raises(HomeAssistantError, match="Unsupported"):
        await c.async_influx_archive_shorten(5, dry_run=True, expect={})
    # one that is not sent is sent from now on
    await _record(hass, "sensor.kept_back", {2: "1", 1: "2"})
    await _on(hass, c, "sensor.kept_back")
    assert data.influx["added"] == ["sensor.kept_back"]
    assert _there(server, "kept_back") == [(2, 1.0), (1, 2.0)]
    with (
        patch.object(c.influx.pick, "async_unsent", return_value=[POWER]),
        pytest.raises(InfluxError, match="lines"),
    ):
        await c.influx.archive.async_switch([POWER], on=True)
    # it records nothing any more: no longer archived
    c.tiers.set_tier("sensor.kept_back", "drop")
    assert data.influx["archive"]["on"] == {}
    rows = (await c.influx.archive.async_list())["rows"]
    assert archive.status()["on"] == 0 and rows[POWER]["on"] is False


async def test_who_reads_it_keeps_it(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """A dashboard or a helper that needs more days keeps them."""
    usage = await c.usage.async_get({POWER, DOOR})
    fits = c.influx.archive._fits
    used = usage[POWER]
    assert fits(3, None, None) == (None, "unknown")
    assert fits(3, None, used) == (3, None)
    assert fits(3, 1, used) == (None, None)
    assert fits(3, 365, used) == (3, None)
    used.dashboards.append({"days": 5, "title": "x"})
    assert fits(3, None, used) == (7, "dashboard")
    assert fits(3, 7, used) == (None, None)
    used.dashboards.append({"days": 9, "title": "x"})
    assert fits(3, None, used) == (None, "dashboard")
    used.helpers.append({"domain": "statistics", "entity_id": "sensor.mean", "name": "x"})
    assert fits(3, None, used) == (None, "reader")
    used.helpers.clear()
    used.outside.append({"reads": "history", "name": "x"})
    assert fits(3, None, used) == (None, "outside")


async def test_renamed(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """The switch follows; the time in InfluxDB holds for both names."""
    data = await _on(hass, c)
    await _short(hass, c)
    c.influx.archive._due[POWER] = 3
    assert c.influx.follow_rename(POWER, "sensor.new")
    assert list(data["on"]) == ["sensor.new"] and data["held"] == ["sensor.new", POWER]
    assert c.influx.archive._due == {"sensor.new": 3}
    assert not c.influx.archive.follow_rename("sensor.a", "sensor.b")


async def test_values_compared(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """In pages, never half a second; times cut off by an earlier setting count as well."""
    archive = c.influx.archive
    way = await archive._async_way()
    now = time.time()
    await _record(hass, "sensor.many", {n: str(n) for n in range(9, 0, -1)})
    # four within one second: one page has to grow
    same = (int(now) - 5 * DAY + 0.1 - now) / -DAY
    await _age(hass, "sensor.many", [9, 8, *(same - n / 10 / DAY for n in range(4)), 3, 2, 1])
    with patch.object(influx_check, "ROWS", 2):
        found = await influx_check.async_check(hass, way, "sensor.many", now)
        assert (found.values, found.written, found.missing) == (9, 9, 0)
        again = await influx_check.async_check(hass, way, "sensor.many", now)
        assert (again.values, again.written) == (9, 0)
    # written with a time in whole seconds: there, and not sent twice
    kept = [(name, tags, fields, at) for name, tags, fields, at in server.points()]
    server.lines = [
        ("s", f"W,domain=sensor,entity_id=many,source=home value={fields['value']} {at // 10**9}")
        for _name, tags, fields, at in kept
        if tags["entity_id"] == "many" and fields["value"] in (9.0, 8.0)
    ]
    again = await influx_check.async_check(hass, way, "sensor.many", now)
    assert (again.values, again.written) == (9, 7)
    # another Home Assistant's value is no proof
    server.lines = [(p, line.replace("source=home", "source=cabin")) for p, line in server.lines]
    again = await influx_check.async_check(hass, way, "sensor.many", now)
    assert again.written == 9
    # an answer cut off, or too much for the server: asked in halves
    calls = []
    query = way.client.async_query

    async def short(asked: str, epoch: str = "s") -> list[dict[str, Any]]:
        calls.append(asked)
        if len(calls) == 1:
            raise InfluxError("partial")
        return await query(asked, epoch)

    with patch.object(influx_check.InfluxClient, "async_query", side_effect=short):
        again = await influx_check.async_check(hass, way, "sensor.many", now)
    assert (again.written, len(calls)) == (0, 3)
    with (
        patch.object(influx_check.InfluxClient, "async_query", side_effect=InfluxError("answer")),
        pytest.raises(InfluxError),
    ):
        await influx_check.async_check(hass, way, "sensor.many", now)
    with pytest.raises(InfluxError, match="stopped"):
        await influx_check.async_check(hass, way, "sensor.many", now, lambda: True)
    # no number, and not sent at all
    await _record(hass, "sensor.odd", {3: "nan", 2: "", 1: "5"})
    found = await influx_check.async_check(hass, way, "sensor.odd", now)
    assert (found.values, found.without, found.problem) == (1, 2, None)
    await _record(hass, "sensor.kept_back", {2: "1", 1: "2"})
    found = await influx_check.async_check(hass, way, "sensor.kept_back", now)
    assert found.problem == "not_sent"


async def test_stored_nonsense(hass: HomeAssistant) -> None:
    """A damaged note falls back to nothing archived."""
    kept = ManagerData.from_dict(
        {"influx": {"archive": {"days": 0, "keep": "x", "on": {"a.b": 5, "a.c": {}}, "held": 4}}}
    ).influx["archive"]
    assert (kept["days"], kept["keep"], kept["held"], kept["last"]) == (3, None, [], None)
    assert list(kept["on"]) == ["a.c"] and kept["on"]["a.c"]["before"] == "default"


async def test_a_rule_waits_too(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """What a rule per device or integration cuts goes through the comparison as well."""
    await _on(hass, c)
    rule = {POWER: {"tier": "3", "rule": "integration:demo"}}
    with (
        patch.object(c.rules_enforced, "async_due", return_value={POWER: "3"}),
        patch.object(c.rules, "resolve", return_value=rule),
    ):
        await c.retention.async_run_retention(include_drop=False, include_daily=True)
        assert await _kept(hass) == [9, 5, 4, 2, 1]
        await c.influx.archive.async_run()
    assert await _kept(hass) == [2, 1]
    # the rule went before the late run came
    await _age(hass, POWER, [4, 2])
    c.influx.archive._due[POWER] = 3
    await c.influx.archive.async_run()
    assert await _kept(hass) == [4, 2]
    # it is still there, but a dashboard needs more days by now, or nobody can tell
    for due in ({"return_value": {}}, {"side_effect": RuntimeError}):
        c.influx.archive._due[POWER] = 3
        with (
            patch.object(c.rules_enforced, "async_due", **due),
            patch.object(c.rules, "resolve", return_value=rule),
        ):
            await c.influx.archive.async_run()
        assert await _kept(hass) == [4, 2]


async def test_something_unexpected(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """It is said, nothing is deleted, and the next hour tries again."""
    archive = c.influx.archive
    with patch.object(archive, "_async_check", side_effect=RuntimeError):
        data = await _on(hass, c)
    assert data["error"] == "failed" and data["on"][POWER]["checked"] is None
    looked = await c.async_influx_archive_shorten(3, dry_run=True, expect={})
    assert looked["stays"] == {POWER: "unchecked"} and looked["safety"] is None
    async with archive._lock:
        with pytest.raises(HomeAssistantError, match="Another cleanup"):
            await c.async_influx_archive_shorten(3, dry_run=False, expect={POWER: 3})
        assert await archive.async_run() == 0
    await archive.async_tick()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert data["error"] is None and data["on"][POWER]["checked"]
    with patch.object(archive, "async_run", side_effect=RuntimeError):
        await c.async_nightly("test")
        data["error"] = "x"
        await c.influx.async_tick(dt_util.now())
    # switched off: nothing fails any more
    await c.influx.archive.async_switch([POWER], on=False)
    assert data["error"] is None and archive.deadline() is None


async def test_influxdb_3(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """It speaks like version 2, but has no mapping between databases to look at."""
    asked = AsyncMock(side_effect=InfluxError("answer"))
    with (
        patch.object(InfluxClient, "async_version", return_value="3.12.4"),
        patch.object(InfluxClient, "async_same_place", asked),
    ):
        data = await _on(hass, c)
        assert data["error"] is None and data["on"][POWER]["values"] == 4
    with patch.object(InfluxClient, "async_same_place", asked):
        assert (await c.influx.archive.async_list(3))["state"] == "answer"


async def test_what_was_to_stay_longer_is_named(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """A longer time is not proposed away, the preview names it, and it comes back."""
    c.store.data.retention[POWER] = "400"
    with patch.object(influx_archive, "WORTH_BYTES", 1):
        rows = (await c.influx.archive.async_list(3))["rows"]
    assert rows[POWER]["longer"] == 400 and "worth" not in rows[POWER]
    assert "longer" not in rows[DOOR] and rows[DOOR]["worth"]
    # held for a day because a rule stopped, and nobody was asked yet
    with patch.object(c.rules, "held", return_value={DOOR: 90}):
        rows = (await c.influx.archive.async_list(3))["rows"]
    assert (rows[POWER]["longer"], rows[DOOR]["longer"]) == (400, 90)
    await _on(hass, c, POWER, DOOR)
    looked = await _short(hass, c)
    assert looked["were_longer"] == {POWER: 400}
    assert c.store.data.retention == {POWER: "3", DOOR: "3"}
    rows = (await c.influx.archive.async_list(3))["rows"]
    assert (rows[POWER]["before"], rows[DOOR]["before"]) == (400, 10)
    # a file of the settings holds the times from before: elsewhere there is no archive
    assert c.settings_copy.export()["content"]["settings"]["retention"] == {POWER: "400"}
    # loaded here again, it changes nothing: the archive stays
    looked = await c.settings_copy.async_preview(content=c.settings_copy.export()["content"])
    assert looked["changes"] == []
    # one without a time of its own goes back to its rule
    rule = {DOOR: {"tier": "90", "rule": "area:hall"}}
    with patch.object(c.rules, "resolve", return_value=rule):
        rows = (await c.influx.archive.async_list(3))["rows"]
    assert (rows[POWER]["before"], rows[DOOR]["before"]) == (400, 90)
    # and after a restart it is known as well
    kept = ManagerData.from_dict(c.store.data.as_dict()).influx["archive"]["on"]
    assert kept[POWER]["before"] == "400"
    await c.influx.archive.async_switch([POWER, DOOR], on=False)
    assert c.store.data.retention == {POWER: "400"}


async def test_other_previews_say_what_goes_at_night(
    hass: HomeAssistant, server: FakeInflux, c
) -> None:
    """A shorter time for an archived entity deletes nothing at once, but says so."""
    await _on(hass, c)
    await _short(hass, c, 7)
    looked = await c.retention.async_apply_preview(retention={POWER: "1"}, excluded={})
    assert looked["entities"] == 0 and looked["safety"] is None
    assert (looked["archived"]["entities"], looked["archived"]["names"]) == (1, [POWER])
    looked = await c.retention.async_apply_preview(retention={DOOR: "1"}, excluded={})
    assert looked["entities"] == 1 and looked["archived"] is None
    content = c.settings_copy.export()["content"]
    content["settings"]["retention"] = {POWER: "1"}
    looked = await c.settings_copy.async_preview(content=content)
    assert looked["entities"] == 0 and looked["archived"]["names"] == [POWER]


# ---- the only copy stays, wherever it is -----------------------------------


def _old(server: FakeInflux, age: float) -> None:
    """A value of POWER only InfluxDB has."""
    at = int(time.time() - age * DAY)
    server.lines.append(("s", f"W,domain=sensor,entity_id=power,source=home value=8 {at}"))


async def _night(c) -> None:
    """The daily deletion in InfluxDB, a day later."""
    c.store.data.influx["keep_at"] = time.time() - DAY
    await c.influx.keep.async_tick(5)


async def test_never_shortened_and_no_longer_archived(
    hass: HomeAssistant, server: FakeInflux, c
) -> None:
    """Home Assistant's own purge took old values: the time for all does not take the copy."""
    await c.influx.async_keep({"default": 30}, dry_run=False, final=False)
    await _on(hass, c)
    _old(server, 30.5)
    await c.influx.archive.async_switch([POWER], on=False)
    assert c.store.data.influx["archive"]["held"] == [POWER]
    await _night(c)
    assert 8.0 in [value for _at, value in _there(server)]


async def test_never_shortened_and_renamed(hass: HomeAssistant, server: FakeInflux, c) -> None:
    await c.influx.async_keep({"default": 30}, dry_run=False, final=False)
    data = await _on(hass, c)
    _old(server, 30.5)
    assert c.influx.follow_rename(POWER, "sensor.new")
    assert data["held"] == ["sensor.new", POWER]
    await _night(c)
    assert 8.0 in [value for _at, value in _there(server)]
    # nothing recorded any more ends it: what InfluxDB has stays there as well
    c.tiers.set_tier("sensor.new", "drop")
    assert data["on"] == {} and data["held"] == ["sensor.new", POWER]
    assert c.store.data.history[-1]["action"] == "influx_archive_off"


async def test_switched_on_and_off_at_once_holds_nothing(
    hass: HomeAssistant, server: FakeInflux, c
) -> None:
    """Nothing was compared: InfluxDB has nothing Home Assistant does not have."""
    server.broken |= AWAY
    with patch.object(c.influx.archive, "_async_way", return_value=None):
        data = await _on(hass, c)
    data["on"][POWER]["checked"] = None
    with patch.object(c.rules, "enforced", return_value=True):
        await c.influx.archive.async_switch([POWER], on=False)
    assert data["on"] == {} and data["held"] == []


async def test_the_archive_has_a_shorter_time(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """Kept for ever in InfluxDB so far, and 365 days in the archive: said, and confirmed."""
    await _on(hass, c, DOOR)
    await c.influx.async_keep({"archive": 365}, dry_run=False, final=False)
    _old(server, 365.5)
    rows = (await c.influx.archive.async_list(3))["rows"]
    assert rows[POWER]["ends"] == 365 and "ends" not in rows[DOOR]
    with pytest.raises(InfluxError, match="archive_ends"):
        await _on(hass, c)
    await _night(c)
    assert 8.0 in [value for _at, value in _there(server)]
    await c.influx.archive.async_switch([POWER], on=True, final=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    await _night(c)
    assert 8.0 not in [value for _at, value in _there(server)]
    # one that InfluxDB keeps no longer than the archive needs no question
    await c.influx.archive.async_switch([POWER, DOOR], on=False)
    rows = (await c.influx.archive.async_list(3))["rows"]
    assert "ends" not in rows[POWER]


async def test_off_while_values_wait(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """InfluxDB lacks a value, so older ones wait here: off means they go, which is asked first."""
    server.refuses.add("value=2.5")
    await _on(hass, c)
    rows = (await c.influx.archive.async_list(3))["rows"]
    assert "loses" not in rows[POWER]  # only Home Assistant's own purge, as without archive
    await c.retention.async_apply_recorder_changes(retention={POWER: "3"})
    await c.async_nightly("test")
    assert await _kept(hass) == [9, 5, 4, 2, 1]
    loses = (await c.influx.archive.async_list(3))["rows"][POWER]["loses"]
    assert loses["days"] == 3 and loses["bytes"] > 0
    for switch in (c.influx.archive.async_switch, c.influx.async_switch):
        with pytest.raises(InfluxError, match="archive_loses"):
            await switch([POWER], on=False)
    await c.async_nightly("test")
    assert await _kept(hass) == [9, 5, 4, 2, 1]
    # nothing here is older than the time that then applies
    entities = c.store.data.analysis["entities"]
    with patch.dict(entities[POWER], {"oldest": time.time() - 2 * DAY}):
        assert await c.influx.archive._async_loses([POWER]) == {}
    # the standard counts where it is enforced here, a rule where one reaches it
    c.store.data.retention.clear()
    archive = c.influx.archive
    with patch.dict(entities[POWER], {"oldest": time.time() - 40 * DAY}):
        assert await archive._async_loses([POWER]) == {}
        with patch.object(c.rules, "enforced", return_value=True):
            assert (await archive._async_loses([POWER]))[POWER]["days"] == c.rules.standard()
        with patch.object(c.rules_enforced, "async_enforced", return_value={POWER: "5"}):
            assert (await archive._async_loses([POWER]))[POWER]["days"] == 5
    c.store.data.retention[POWER] = "3"
    await c.influx.archive.async_switch([POWER], on=False, final=True)
    await c.async_nightly("test")
    assert await _kept(hass) == [2, 1]


async def test_a_longer_time_chosen_while_it_compares(
    hass: HomeAssistant, server: FakeInflux, c
) -> None:
    await _on(hass, c, POWER, DOOR)
    archive, check = c.influx.archive, c.influx.archive._async_check

    async def meanwhile(*args: Any) -> Any:
        found = await check(*args)
        c.tiers.set_tier(POWER, "400")
        return found

    with patch.object(archive, "_async_check", meanwhile):
        await _short(hass, c)
    assert c.store.data.retention == {POWER: "400", DOOR: "3"}
    assert await _kept(hass) == [9, 5, 4, 2, 1] and await _kept(hass, DOOR) == [1]
    last = c.store.data.influx["archive"]["last"]
    assert (last["entities"], last["left_out"], last["error"]) == (1, 1, None)


async def test_fewer_days_than_shown(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """The dashboard that needed 7 days goes before the click: not 3 days instead."""
    await _on(hass, c)
    with patch.object(c.influx.archive, "_async_days", return_value={POWER: (7, "dashboard")}):
        looked = await c.async_influx_archive_shorten(3, dry_run=True, expect={})
    assert looked["longer"] == {POWER: 7} and looked["plan"] == {POWER: 7}
    await c.async_influx_archive_shorten(3, dry_run=False, expect=looked["plan"])
    await hass.async_block_till_done(wait_background_tasks=True)
    assert await _kept(hass) == [5, 4, 2, 1]
    # and a time chosen between the preview and the click counts
    looked = await c.async_influx_archive_shorten(3, dry_run=True, expect={})
    c.tiers.set_tier(POWER, "30")
    await c.async_influx_archive_shorten(3, dry_run=False, expect=looked["plan"])
    await hass.async_block_till_done(wait_background_tasks=True)
    assert await _kept(hass) == [5, 4, 2, 1]


async def test_a_rule_for_the_last_hour(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """It means a day for an archived entity, compared first; its own setting ends archiving."""
    await _on(hass, c)
    c.store.data.group_rules["integration:demo"] = "drop"
    rule = {POWER: {"tier": "drop", "rule": "integration:demo"}}
    server.broken |= AWAY
    with (
        patch.object(c.rules_enforced, "async_due", return_value={POWER: "drop"}),
        patch.object(c.rules, "resolve", return_value=rule),
    ):
        await c.retention.async_run_retention(include_drop=True, include_daily=False)
        assert c.influx.archive._due == {POWER: 1}
        await c.influx.archive.async_run()
        assert await _kept(hass) == [9, 5, 4, 2, 1]
        await _age(hass, POWER, [9, 5, 4, 2, 0.5])
        server.broken.clear()
        await c.influx.archive.async_run()
    assert POWER in c.store.data.influx["archive"]["on"]
    now = time.time()
    left = [round((now - at) / DAY, 1) for _s, at, _a in await _query(hass, Q_STATES, POWER)]
    assert left == [0.5]


async def test_the_preview_of_a_rule_for_the_last_hour(
    hass: HomeAssistant, server: FakeInflux, c
) -> None:
    await _on(hass, c)
    before = c.rules.settings()
    for tier, later in (("drop", {1: [POWER]}), ("excluded", {})):
        after = before.with_rule("integration:demo", tier)

        def resolve(settings: Any = None, tier: str = tier, **_more: Any) -> dict[str, Any]:
            rule = {"tier": tier, "rule": "integration:demo"}
            return {POWER: rule, DOOR: rule} if settings is not None and settings.rules else {}

        with (
            patch.object(c.rules, "resolve", side_effect=resolve),
            patch.object(
                c.rules_enforced,
                "async_enforced",
                side_effect=lambda s=None, *_a, **_k: {e: r["tier"] for e, r in resolve(s).items()},
            ),
        ):
            now, night = await c.shortening.async_split(after, {POWER, DOOR})
        assert (now, night) == ({0: [DOOR]}, later)


async def test_compared_further_than_it_deletes(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """What a run could still reach until it is done is compared before."""
    await _on(hass, c)
    c.tiers.set_tier(POWER, "3")
    await _age(hass, POWER, [9, 5, 4, 2.9, 1])
    server.lines.clear()
    server.refuses.add("value=3.5")
    await c.async_nightly("test")
    assert c.store.data.influx["archive"]["on"][POWER]["problem"] == "refused"
    assert await _kept(hass) == [9, 5, 4, 3, 1]


async def test_said_before_home_assistant_deletes_it(
    hass: HomeAssistant, server: FakeInflux, c
) -> None:
    """Not shortened, so its own purge comes: a value that is missing is said days before."""
    data = await _on(hass, c)
    archive = c.influx.archive
    server.lines.clear()
    server.refuses.add("value=2.5")
    await _age(hass, POWER, [9, 7.5, 4, 2, 1])
    await c.async_nightly("test")
    assert data["on"][POWER]["problem"] == "refused"
    assert abs(archive.deadline() - time.time() - 2.5 * DAY) < 60
    await c.async_refresh()
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_ARCHIVE)
    # held back here: nothing goes
    with patch.object(c.rules, "enforced", return_value=True):
        assert archive.deadline() is None and not archive.failing_long()
    # overdue: the next purge
    data["on"][POWER]["oldest"] = 1.0
    assert abs(archive.deadline() - time.time()) < 60


async def test_a_time_chosen_while_the_night_compares(
    hass: HomeAssistant, server: FakeInflux, c
) -> None:
    await _on(hass, c)
    c.tiers.set_tier(POWER, "3")
    archive, check = c.influx.archive, c.influx.archive._async_check

    async def meanwhile(*args: Any) -> Any:
        found = await check(*args)
        c.tiers.set_tier(POWER, "7")
        return found

    archive._due[POWER] = 3
    with patch.object(archive, "_async_check", meanwhile):
        await archive.async_run()
    assert await _kept(hass) == [9, 5, 4, 2, 1]


async def test_an_old_note_against_a_notice(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """It waits for an answer (rules.held): what a run noted before does not cut it."""
    await _on(hass, c)
    await _age(hass, POWER, [30, 20, 4, 2, 1])
    c.influx.archive._due[POWER] = 10
    c.store.data.keep_watch = {
        "seen": {POWER: [400, "area:x"]},
        "pending": {POWER: time.time()},
        "let": [],
    }
    with (
        patch.object(c.rules, "enforced", return_value=True),
        patch.object(c.rules, "standard", return_value=10),
    ):
        await c.influx.archive.async_run()
    assert await _kept(hass) == [30, 20, 4, 2, 1]


async def test_an_unknown_recorder_schema(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """As for every other run: nothing is read or deleted."""
    await _on(hass, c)
    c.tiers.set_tier(POWER, "3")
    c.influx.archive._due[POWER] = 3
    with patch.object(c, "async_schema", return_value={"ok": False}):
        assert await c.influx.archive.async_run() == 0
    assert await _kept(hass) == [9, 5, 4, 2, 1]


async def test_a_cleanup_names_what_is_not_in_the_archive(
    hass: HomeAssistant, server: FakeInflux, c
) -> None:
    """Cleaning up runs Home Assistant's own purge, which cannot wait for the archive."""
    server.refuses.add("value=1.5")
    await _on(hass, c, POWER, DOOR)
    await _age(hass, POWER, [12, 11, 4, 2, 1])
    await c.async_run_analysis()
    purge = (await c.cleanup.async_preview(["purge"]))["purge"]
    assert purge["archived"] == {"entities": 1, "names": [POWER]}
    await _age(hass, POWER, [9, 8, 4, 2, 1])
    await c.async_run_analysis()
    assert c.influx.archive.unproven() is None


async def test_a_server_that_does_not_say_how_long_it_keeps(
    hass: HomeAssistant, server: FakeInflux, c
) -> None:
    """Unknown is not "for ever": nothing is archived there."""
    with patch.object(InfluxClient, "async_duration", return_value=(False, None)):
        assert (await c.influx.archive.async_list())["state"] == "keeps_unknown"


async def test_the_very_value(hass: HomeAssistant, c) -> None:
    """Every version of InfluxDB gives back the number it got."""
    way = await c.influx.archive._async_way()
    assert not influx_check._same({"value": 1735689600.0}, 1735689601.0, None)
    assert influx_check._same({"value": 1735689600.0}, 1735689600, None)
    assert not influx_check._same({"value": 0.1}, 0.1 + 1e-12, None)
    # a value every second, two in a page: none between two pages is left out
    await _record(hass, "sensor.fast", {n: str(n) for n in range(6, 0, -1)})
    base = 5 * DAY
    await _age(hass, "sensor.fast", [(base - n) / DAY for n in range(6)])
    with patch.object(influx_check, "ROWS", 2):
        found = await influx_check.async_check(hass, way, "sensor.fast", time.time())
    assert (found.values, found.oldest) == (6, None)


async def test_a_file_of_the_settings_keeps_the_standard(
    hass: HomeAssistant, server: FakeInflux, c
) -> None:
    """Kept at the standard on purpose before it was archived: the file says so."""
    c.store.data.group_optout = [POWER]
    await _on(hass, c)
    await _short(hass, c)
    content = c.settings_copy.export()["content"]
    settings = content["settings"]
    assert settings["standard_kept"] == [POWER] and settings["retention"] == {}
    assert (await c.settings_copy.async_preview(content=content))["changes"] == []


async def test_undo_never_shortens_an_archived_one(
    hass: HomeAssistant, server: FakeInflux, c
) -> None:
    """Its values go at night, but they go: counted like any other."""
    await _on(hass, c)
    c.store.data.retention[POWER] = "7"
    back, kept, _again = await c.undo.async_without_shortening({"retention": {POWER: ["1", "7"]}})
    assert (kept, back["retention"]) == (1, {})


async def test_archived_with_lines_in_yaml(hass: HomeAssistant, server: FakeInflux) -> None:
    """Without a dialog (before 2026.3) the lines are all there is: from the switch to the night."""
    if (await async_get_integration(hass, "influxdb")).config_flow:
        pytest.skip("the dialog takes the lines over")
    config = Path(hass.config.config_dir)
    host, _, port = server.url.removeprefix("http://").partition(":")
    lines = {"host": host, "port": int(port), "database": "ha", "tags": {"source": "home"}}
    (config / "configuration.yaml").write_text(
        yaml.safe_dump({"homeassistant": {}, "influxdb": lines}).replace(
            "homeassistant: {}", "homeassistant:\n  packages: !include_dir_named packages"
        )
    )
    (config / "packages").mkdir(exist_ok=True)
    assert await async_setup_component(hass, "influxdb", {"influxdb": lines})
    c = (await setup_entry(hass)).runtime_data
    await _record(hass, POWER, {9: "1.5", 5: "2.5", 4: "unavailable", 2: "3.5", 1: "4.5"})
    await c.influx.async_status()
    await c.async_run_analysis()
    server.lines.clear()
    with patch.object(c, "rules_ready", return_value=True):
        assert (await c.influx.archive.async_list())["state"] == "ready"
        data = await _on(hass, c)
        assert (data["on"][POWER]["values"], data["on"][POWER]["problem"]) == (4, None)
        assert _there(server) == [(9, 1.5), (5, 2.5), (2, 3.5), (1, 4.5)]
        await _short(hass, c)
        assert await _kept(hass) == [2, 1]
        await _age(hass, POWER, [4, 2])
        server.lines.clear()
        await c.async_nightly("test")
        assert await _kept(hass) == [2]
        assert (4, 3.5) in _there(server)


async def test_the_rules_are_read_once_for_all(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """Read per entity, a night with hundreds of them stopped Home Assistant for seconds."""
    await _on(hass, c, POWER, DOOR)
    with patch.object(c.rules, "resolve", return_value={}) as resolve:
        assert c.influx.archive._still(dict.fromkeys((POWER, DOOR), 3), set()) == {}
    assert resolve.call_count == 1
    plan = c.influx.pick.plan((await c.influx.pick._read())[1])
    with patch.object(influx_filter, "is_glob") as looked:
        for _ in range(3):
            plan.why(POWER)
            plan.sends(DOOR)
        assert looked.call_count <= len(plan.out)


async def test_a_rule_that_keeps_longer_since_the_preview(
    hass: HomeAssistant, server: FakeInflux, c
) -> None:
    """Set while the archive compares: the entity is left as it is, like with a time of its own."""
    hass.states.async_remove(POWER)
    entry = er.async_get(hass).async_get_or_create(
        "sensor", "demo", "p", suggested_object_id="power"
    )
    assert entry.entity_id == POWER
    await _on(hass, c)
    archive, real = c.influx.archive, c.influx.archive._async_check

    async def check(*args: Any) -> Any:
        found = await real(*args)
        await c.async_group_rule("integration:demo", "400")
        return found

    looked = await c.async_influx_archive_shorten(3, dry_run=True, expect={})
    assert looked["plan"] == {POWER: 3}
    with patch.object(archive, "_async_check", check):
        await c.async_influx_archive_shorten(3, dry_run=False, expect=looked["plan"])
        await hass.async_block_till_done(wait_background_tasks=True)
    assert c.store.data.group_rules == {"integration:demo": "400"}
    assert POWER not in c.store.data.retention
    assert {9, 5, 4, 2, 1} <= set(await _kept(hass))
