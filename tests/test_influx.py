"""The copy of the long-term statistics to InfluxDB, and the choice of entities."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import json
from pathlib import Path
import time
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import label_registry as lr
from homeassistant.helpers.recorder import get_instance, session_scope
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from sqlalchemy import text

from custom_components.storage_manager import diagnostics, influx, repairs
from custom_components.storage_manager.const import CARRY_TS, DOMAIN, ISSUE_INFLUX
from custom_components.storage_manager.influx_archive import new_entry
from custom_components.storage_manager.influx_client import InfluxError
from custom_components.storage_manager.store import ManagerData

from .conftest import setup_entry
from .fake_influx import FakeInflux
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("socket_enabled", "prepared_hass")

HOUR = 3600
HOURS = 24 * 40  # three blocks
FILTER = "storage_manager_influxdb.yaml"


@pytest.fixture
async def server() -> AsyncIterator[FakeInflux]:
    """An InfluxDB 1 with a database, asking nobody to sign in."""
    fake = FakeInflux(1, data={"ha": {}})
    await fake.start()
    yield fake
    await fake.stop()


async def _sql(hass: HomeAssistant, *statements: tuple[str, Any]) -> None:
    def run() -> None:
        with session_scope(hass=hass) as session:
            for statement, values in statements:
                session.execute(text(statement), values)

    await get_instance(hass).async_add_executor_job(run)


HOUR_ROW = (
    "INSERT INTO statistics (metadata_id, start_ts, created_ts, mean, min, max, sum, state) "
    "SELECT id, :at, :at, :mean, :min, :max, :sum, :state FROM statistics_meta "
    "WHERE statistic_id = :sid"
)


def _hour(sid: str, at: float, value: float) -> dict[str, Any]:
    meter = "meter" in sid
    return {
        "sid": sid,
        "at": at,
        "mean": None if meter else value,
        "min": None if meter else value - 1,
        "max": None if meter else value + 1 / 3,
        "sum": value * 1000 if meter else None,
        "state": value if meter else None,
    }


async def _history(hass: HomeAssistant, *names: str, hours: int = HOURS) -> int:
    """Statistics up to the last whole hour; returns the hour after them."""
    now = int(time.time()) // HOUR * HOUR
    statements: list[tuple[str, Any]] = []
    for name in names:
        source = "recorder" if "." in name else name.partition(":")[0]
        meter = "meter" in name
        statements.append(
            (
                "INSERT INTO statistics_meta (statistic_id, source, unit_of_measurement, "
                "has_sum, mean_type) VALUES (:sid, :source, 'kWh', :meter, :mean)",
                {"sid": name, "source": source, "meter": meter, "mean": 0 if meter else 1},
            )
        )
        rows = [_hour(name, now - (hours - h) * HOUR, h * 0.1 + 0.2) for h in range(hours)]
        statements.append((HOUR_ROW, rows))
    await _sql(hass, *statements)
    return now


def _connected(hass: HomeAssistant, server: FakeInflux, database: str = "ha") -> MockConfigEntry:
    """Home Assistant's own integration, as its dialog leaves it (not started)."""
    host, _, port = server.url.removeprefix("http://").partition(":")
    entry = MockConfigEntry(
        domain="influxdb",
        data={"api_version": "1", "host": host, "port": int(port), "database": database},
    )
    entry.add_to_hass(hass)
    return entry


async def _run(coordinator, *, full: bool = True) -> dict[str, Any]:
    coordinator.influx.start(full=full)
    await coordinator.influx._task
    return coordinator.store.data.influx


@pytest.fixture
async def c(hass: HomeAssistant, server: FakeInflux):
    """The coordinator, connected, copy switched on but not yet run."""
    entry = await setup_entry(hass)
    _connected(hass, server)
    await hass.async_block_till_done(wait_background_tasks=True)
    entry.runtime_data.store.data.influx["copy"] = True
    return entry.runtime_data


# ---- the copy ---------------------------------------------------------------


async def test_every_hour_arrives_once(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """The first copy, one with nothing to do, a new hour, a correction, deleted hours."""
    now = await _history(hass, "sensor.power", "sensor.meter")
    await _sql(hass, (HOUR_ROW, _hour("sensor.meter", CARRY_TS, 7)))
    data = await _run(c)
    assert (data["hours"], data["statistics"], data["error"]) == (2 * HOURS, 2, None)
    held = server.data["ha"]
    assert {len(h) for h in held.values()} == {HOURS}
    # the row that carries a total on is no hour
    assert CARRY_TS not in held["sensor.meter"]
    last = held["sensor.power"][now - HOUR]
    assert last["mean"] == (HOURS - 1) * 0.1 + 0.2 and last["unit"] == "kWh"

    server.writes.clear()
    await _run(c)
    assert not server.writes

    await _sql(
        hass,
        (HOUR_ROW, _hour("sensor.power", now, 5)),
        (
            "UPDATE statistics SET sum = sum + 0.000001 WHERE sum IS NOT NULL "
            "AND start_ts >= :a AND start_ts < :b",
            {"a": now - 500 * HOUR, "b": now - 490 * HOUR},
        ),
        ("DELETE FROM statistics WHERE start_ts < :b", {"b": now - 900 * HOUR}),
    )
    await _run(c, full=False)
    assert server.writes == [1]  # hourly: only what is new
    data = await _run(c)
    assert sum(server.writes) == 1 + 10  # nightly: the correction as well
    # what Home Assistant deleted stays
    assert len(held["sensor.power"]) == HOURS + 1 and len(held["sensor.meter"]) == HOURS
    assert data["copied_to"] == now + HOUR
    # InfluxDB reaches further back than Home Assistant now
    copy = (await c.influx.async_status())["copy"]
    assert (copy["since"], copy["first"]) == (now - HOURS * HOUR, now - 900 * HOUR)
    # and a restart forgets nothing of it
    again = ManagerData.from_dict(json.loads(json.dumps(c.store.data.as_dict())))
    assert again.influx == c.store.data.influx and again.influx["copy"]


async def test_goes_on_after_an_outage(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """Cut off half way: the error is kept, the next run writes only the rest."""
    await _history(hass, "sensor.power")
    real, count = influx.InfluxClient.async_write, 0

    async def once(self, lines):
        nonlocal count
        count += 1
        if count > 1:
            raise InfluxError("unreachable")
        await real(self, lines)

    with patch.object(influx.InfluxClient, "async_write", once):
        data = await _run(c)
    assert data["error"] == "unreachable" and data["checked_at"] is None
    since = data["failed_since"]
    assert since
    first = sum(server.writes)
    assert 0 < first < HOURS
    with patch.object(influx.InfluxClient, "async_version", side_effect=InfluxError("denied")):
        status = await c.influx.async_status()
    assert status["server"]["error"] == "denied" and status["copy"]["error"] == "unreachable"
    assert not c.influx.failing_long()
    data["failed_since"] = time.time() - 25 * HOUR
    repairs.async_update_issues(hass, c)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_INFLUX)
    assert issue.translation_placeholders["panel"].endswith("#longterm")
    assert c.influx.problems() == ["influxdb"]
    data = await _run(c)
    assert data["error"] is None and sum(server.writes) == HOURS
    repairs.async_update_issues(hass, c)
    assert not ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_INFLUX)


@pytest.mark.parametrize("why", ["not_connected", "damaged", "database", "not_kept", "failed"])
async def test_what_stops_the_copy(hass: HomeAssistant, server: FakeInflux, c, why: str) -> None:
    """Each reason has its key; nothing counts as checked."""
    await _history(hass, "sensor.power", hours=30)
    if why == "not_connected":
        await hass.config_entries.async_remove(
            hass.config_entries.async_entries("influxdb")[0].entry_id
        )
    elif why == "damaged":
        c.store.data.integrity = {"result": "corrupt"}
    elif why == "database":
        c.database_ready = False
    elif why == "not_kept":
        server.loses.add("sensor.power")
    with patch.object(
        influx,
        "_statistics",
        side_effect=ZeroDivisionError if why == "failed" else influx._statistics,
    ):
        data = await _run(c)
    assert (data["error"], data["checked_at"]) == (why, None)


async def test_server_that_deletes(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """Hours older than InfluxDB keeps are not sent again every night."""
    await _history(hass, "sensor.power")
    server.retention = "240h0m0s"
    data = await _run(c)
    assert 235 <= data["hours"] <= 240 and data["error"] is None
    assert len(server.data["ha"]["sensor.power"]) == data["hours"]
    shown = (await c.influx.async_status())["server"]
    assert (shown["keeps"], shown["keeps_known"]) == (10 * 24 * HOUR, True)


async def test_a_server_that_does_not_say_how_long_it_keeps(
    hass: HomeAssistant, server: FakeInflux, c
) -> None:
    """Version 2 with api_version 1: unknown, also while it is away, and not for ever."""
    shown = (await c.influx.async_status())["server"]
    assert (shown["keeps"], shown["keeps_known"]) == (None, True)
    with patch.object(influx.InfluxClient, "async_version", return_value="2.10.3"):
        shown = (await c.influx.async_status())["server"]
        assert (shown["keeps"], shown["keeps_known"]) == (None, False)
    await server.stop()
    shown = (await c.influx.async_status())["server"]
    assert (shown["error"], shown["keeps_known"]) == ("unreachable", False)


async def test_another_database_starts_anew(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """A new target gets everything, also in an hourly run."""
    await _history(hass, "sensor.power")
    await _run(c)
    await hass.config_entries.async_remove(
        hass.config_entries.async_entries("influxdb")[0].entry_id
    )
    server.data["two"] = {}
    _connected(hass, server, "two")
    await _run(c, full=False)
    assert len(server.data["two"]["sensor.power"]) == HOURS


async def test_nothing_to_copy_yet(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """A new Home Assistant without a single hour is no error."""
    data = await _run(c)
    assert data["error"] is None and not server.writes


async def test_renames(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """The copied hours follow a new entity id, also through two renames in a row."""
    now = await _history(hass, "sensor.power")
    await _run(c)
    # the oldest hours are gone here, only InfluxDB still has them
    await _sql(hass, ("DELETE FROM statistics WHERE start_ts < :b", {"b": now - 100 * HOUR}))
    for old, new in (("sensor.power", "sensor.b"), ("sensor.b", "sensor.c")):
        await _sql(
            hass,
            (
                "UPDATE statistics_meta SET statistic_id = :n WHERE statistic_id = :o",
                {"o": old, "n": new},
            ),
        )
        assert not c.influx.follow_rename(old, new)
    data = await _run(c, full=False)
    held = server.data["ha"]
    assert held["sensor.c"] == held["sensor.power"] and len(held["sensor.c"]) == HOURS
    assert data["renamed"] == []
    # a statistic Home Assistant did not move is not copied over
    c.influx.follow_rename("sensor.x", "sensor.y")
    assert (await _run(c))["renamed"] == []


async def test_hourly_run(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """Only at night, or after a day without one, everything is compared."""
    noon = dt_util.now().replace(hour=12)
    with patch.object(c.influx, "start") as start:
        for checked, hour, full in (
            (None, 12, True),
            (time.time(), 12, False),
            (time.time(), influx.CHECK_HOUR, True),
            (time.time() - 27 * HOUR, 12, True),
        ):
            c.store.data.influx["checked_at"] = checked
            await c.influx.async_tick(noon.replace(hour=hour))
            assert start.call_args.kwargs == {"full": full}
        c.store.data.influx["mode"] = "chosen"
        with patch.object(c.influx, "async_follow_choice", side_effect=OSError):
            await c.influx.async_tick(noon)
        assert start.call_count == 5


async def test_switch_on_and_off(
    hass: HomeAssistant, server: FakeInflux, c, hass_ws_client
) -> None:
    """Off stops a run at work; what is copied stays."""
    await _history(hass, "sensor.power")
    client = await hass_ws_client(hass)
    waits = asyncio.Event()

    async def slow(self, start, end):
        await waits.wait()
        return {}

    with patch.object(influx.InfluxClient, "async_totals", slow):
        said = await _ws(client, {"type": f"{DOMAIN}/influx_check"})
        assert said["result"]["copy"]["running"]
        await asyncio.sleep(0)
        task = c.influx._task
        c.influx.start()  # one at a time
        assert c.influx._task is task
        said = await _ws(client, {"type": f"{DOMAIN}/influx_copy", "on": False})
        assert not said["result"]["copy"]["on"] and not said["result"]["copy"]["running"]
    c.influx.start()
    assert not c.influx.running
    await _ws(client, {"type": f"{DOMAIN}/influx_copy", "on": True})
    await c.influx._task
    assert len(server.data["ha"]["sensor.power"]) == HOURS
    actions = [e["action"] for e in c.store.data.history]
    assert {"influx_copy_off", "influx_copy_on", "influx_copied"} <= set(actions)


# ---- which entities ---------------------------------------------------------


def _packages(hass: HomeAssistant) -> Path:
    config = Path(hass.config.config_dir)
    (config / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
    )
    (config / "packages").mkdir(exist_ok=True)
    return config / "packages" / FILTER


async def _entities(hass: HomeAssistant) -> dict[str, str]:
    """One entity per way to be chosen."""
    config = MockConfigEntry(domain="demo")
    config.add_to_hass(hass)
    areas, labels = ar.async_get(hass), lr.async_get(hass)
    label = labels.async_create("Keep").label_id
    kitchen = areas.async_create("Kitchen").id
    cellar = areas.async_create("Cellar", labels={label}).id
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=config.entry_id, identifiers={("demo", "1")}
    )
    dr.async_get(hass).async_update_device(device.id, area_id=kitchen)
    entities = er.async_get(hass)
    for name in ("by_device", "by_area", "by_label", "in_labelled_area", "other"):
        entity_id = entities.async_get_or_create(
            "sensor",
            "demo",
            name,
            suggested_object_id=name,
            device_id=device.id if name == "by_device" else None,
            config_entry=config,
        ).entity_id
        if name == "by_area":
            entities.async_update_entity(entity_id, area_id=kitchen)
        if name == "in_labelled_area":
            entities.async_update_entity(entity_id, area_id=cellar)
        if name == "by_label":
            entities.async_update_entity(entity_id, labels={label})
    return {"kitchen": kitchen, "label": label}


async def test_choice(hass: HomeAssistant, server: FakeInflux, hass_ws_client) -> None:
    """By area, label and one by one; imported statistics always come along."""
    file = _packages(hass)
    entry = await setup_entry(hass)
    c = entry.runtime_data
    _connected(hass, server)
    ids = await _entities(hass)
    await _history(
        hass, "sensor.by_area", "sensor.other", "sensor.single", "import:meter", hours=30
    )
    c.store.data.influx["copy"] = True
    client = await hass_ws_client(hass)
    choice = {
        "type": f"{DOMAIN}/influx_choose",
        "mode": "chosen",
        "entities": ["sensor.single"],
        "areas": [ids["kitchen"]],
        "labels": [ids["label"]],
    }
    counted = await _ws(client, {**choice, "dry_run": True})
    assert counted["result"] == {"entities": 5, "statistics": 3}
    assert c.store.data.influx["mode"] == "all" and not file.exists()
    everything = await _ws(client, {"type": choice["type"], "mode": "all", "dry_run": True})
    assert everything["result"]["statistics"] == 4

    status = (await _ws(client, choice))["result"]["choice"]
    assert (status["state"], status["count"], status["yaml"]) == ("active", 5, None)
    assert "sensor.in_labelled_area" in file.read_text()
    assert "sensor.other" not in file.read_text()
    await c.influx._task
    assert set(server.data["ha"]) == {"sensor.by_area", "sensor.single", "import:meter"}

    # an entity that comes to the area later comes along by itself
    er.async_get(hass).async_update_entity("sensor.other", area_id=ids["kitchen"])
    await c.influx.async_tick(dt_util.now())
    assert "sensor.other" in file.read_text()
    # connection removed: the filter alone would start the integration again
    await hass.config_entries.async_remove(
        hass.config_entries.async_entries("influxdb")[0].entry_id
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not file.exists()


async def test_choice_by_hand(hass: HomeAssistant, server: FakeInflux) -> None:
    """A filter of one's own, a file someone else wrote, no packages: text to copy."""
    entry = await setup_entry(hass)
    c = entry.runtime_data
    _connected(hass, server)

    async def choose() -> dict[str, Any]:
        status = await c.influx.async_choose("chosen", ["sensor.a"], [], [], dry_run=False)
        return status["choice"]

    status = await choose()
    assert status["state"] == "packages" and "sensor.a" in status["yaml"]
    file = _packages(hass)
    await c.async_detect_packages()
    file.write_text("# mine\n")
    assert (await choose())["state"] == "by_hand"
    assert file.read_text() == "# mine\n"
    file.unlink()
    assert (await choose())["state"] == "active" and file.exists()
    (file.parent / "own.yaml").write_text("influxdb:\n  exclude:\n    domains: [sun]\n")
    status = await choose()
    # beside it the choice is for the copy of the statistics; the list has the rest
    assert (status["state"], status["own_filter"], file.exists()) == ("active", True, False)


async def test_home_assistant_takes_the_filter(hass: HomeAssistant, server: FakeInflux) -> None:
    """The integration is reloaded; a filter it refuses is taken back."""
    if not (await async_get_integration(hass, "influxdb")).config_flow:
        pytest.skip("no dialog before 2026.3")
    file = _packages(hass)
    entry = await setup_entry(hass)
    c = entry.runtime_data
    await c.influx.async_connect(copy=False, url=server.url, verify_ssl=True, database="ha")
    theirs = hass.config_entries.async_entries("influxdb")[0]
    assert theirs.state is ConfigEntryState.LOADED
    await c.influx.async_choose("chosen", ["sensor.a"], [], [], dry_run=False)
    assert theirs.state is ConfigEntryState.LOADED
    kept = file.read_text()

    async def refused(entry_id: str) -> None:
        object.__setattr__(theirs, "state", ConfigEntryState.SETUP_ERROR)

    with (
        patch.object(hass.config_entries, "async_reload", side_effect=refused) as reload,
        pytest.raises(InfluxError, match="influx_filter"),
    ):
        await c.influx.async_choose("chosen", ["sensor.b"], [], [], dry_run=False)
    assert file.read_text() == kept and reload.await_count == 2
    assert c.store.data.influx["entities"] == ["sensor.a"]
    object.__setattr__(theirs, "state", ConfigEntryState.LOADED)
    # removing Storage Manager takes the filter along
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not file.exists() and theirs.state is ConfigEntryState.LOADED


async def test_a_chosen_entity_is_renamed(
    hass: HomeAssistant, server: FakeInflux, caplog: pytest.LogCaptureFixture
) -> None:
    """The choice follows; several renames at once are one reload."""
    file = _packages(hass)
    c = (await setup_entry(hass)).runtime_data
    _connected(hass, server)
    reg = er.async_get(hass)
    old = reg.async_get_or_create("sensor", "demo", "1", suggested_object_id="old").entity_id
    await c.influx.async_choose("chosen", [old], [], [], dry_run=False)
    with patch.object(influx, "RENAMES_PAUSE", 0):
        reg.async_update_entity(old, new_entity_id="sensor.new")
        await hass.async_block_till_done(wait_background_tasks=True)
    assert c.store.data.influx["entities"] == ["sensor.new"]
    assert "sensor.new" in file.read_text() and "sensor.old" not in file.read_text()
    with patch.object(c.influx, "async_follow_choice", AsyncMock(side_effect=OSError)) as follow:
        c.influx.follow_soon()
        c.influx.follow_soon()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert follow.await_count == 1
    assert "The filter for InfluxDB was not brought up to date" in caplog.text


# ---- connection and status ---------------------------------------------------


async def test_connect_from_the_panel(
    hass: HomeAssistant, server: FakeInflux, hass_ws_client
) -> None:
    """Probe, connect and the first copy, as the panel asks for them."""
    if not (await async_get_integration(hass, "influxdb")).config_flow:
        pytest.skip("no dialog before 2026.3")
    c = (await setup_entry(hass)).runtime_data
    await _history(hass, "sensor.power", hours=30)
    client = await hass_ws_client(hass)
    status = (await _ws(client, {"type": f"{DOMAIN}/influx_status"}))["result"]
    assert (status["connected"], status["server"], status["restart"]) == (False, None, False)
    probe = await _ws(client, {"type": f"{DOMAIN}/influx_probe", "url": server.url})
    assert probe["result"]["needs"] == "nothing"
    wrong = await _ws(client, {"type": f"{DOMAIN}/influx_probe", "url": "http://"})
    assert wrong["error"]["message"] == "influx_address"
    said = await _ws(client, {"type": f"{DOMAIN}/influx_setup", "url": server.url})
    assert (said["success"], said["result"]["setup"]) == (True, None) or said["result"][
        "setup_running"
    ]
    await c.influx.setup.async_wait()
    await c.influx._task
    assert len(server.data["home_assistant"]["sensor.power"]) == 30
    status = await c.influx.async_status()
    assert status["server"]["version"] == "1.13.2" and status["copy"]["hours"] == 30


async def test_connection_from_yaml(hass: HomeAssistant, server: FakeInflux) -> None:
    """Before 2026.3 the connection is in configuration.yaml only: a restart is needed."""
    c = (await setup_entry(hass)).runtime_data
    host, _, port = server.url.removeprefix("http://").partition(":")
    (Path(hass.config.config_dir) / "configuration.yaml").write_text(
        f"influxdb:\n  host: {host}\n  port: {port}\n  database: ha\n"
    )
    # with the dialog Home Assistant did not take the lines over: it sends nothing, restart or not
    for dialog, expected in ((True, (False, False)), (False, (None, True))):
        with patch.object(
            influx, "async_get_integration", return_value=AsyncMock(config_flow=dialog)
        ):
            status = await c.influx.async_status()
        assert status["connected"] and status["server"]["database"] == "ha"
        assert (status["sending"], status["restart"]) == expected


async def test_stored_and_in_diagnostics(hass: HomeAssistant, c) -> None:
    """Damaged stored values fall back; diagnostics name no entity and no target."""
    loaded = ManagerData.from_dict(
        {
            "influx": {
                "mode": 3,
                "copy": "yes",
                "entities": "x",
                "since": True,
                "hours": "a",
                "renamed": [["a"], ["a", "b"]],
                "checked_at": 5,
            }
        }
    ).influx
    assert loaded == {
        **ManagerData.from_dict({}).influx,
        "renamed": [["a", "b"]],
        "checked_at": 5.0,
    }
    tags = {"house": "seaside"}
    c.store.data.influx.update(entities=["sensor.secret"], target="abc", keep_tags=tags)
    archive = c.store.data.influx["archive"]
    archive["on"]["sensor.secret"] = new_entry(1.0)
    archive["held"] = ["sensor.secret", "sensor.other"]
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    said = (await diagnostics.async_get_config_entry_diagnostics(hass, entry))["influx"]
    assert said["entities"] == 1 and "target" not in said and "seaside" not in str(said)
    assert (said["archive"]["on"], said["archive"]["held"]) == (1, 2)
    assert "secret" not in str(said)
