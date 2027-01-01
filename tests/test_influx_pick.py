"""The list of entities for InfluxDB and its switches."""

from __future__ import annotations

from collections.abc import AsyncIterator
from itertools import product
from pathlib import Path
import time
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.helpers.recorder import get_instance
from homeassistant.loader import async_get_integration
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
import yaml

from custom_components.storage_manager import influx_filter, influx_pick, influx_watch, influx_yaml
from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.influx_client import InfluxError
from custom_components.storage_manager.influx_pick import Plan

from .conftest import setup_entry
from .fake_influx import FakeInflux
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("socket_enabled", "prepared_hass")

ENTITIES = [f"{d}.{n}" for d in ("sensor", "light", "climate") for n in ("a", "b", "x_max")]
GLOB = "sensor.job_[0-9]*"


# ---- what goes into the file, against Home Assistant's own filter ------------


def _plan(own: dict[str, Any], **more: Any) -> Plan:
    values: dict[str, Any] = {"chosen": None, "along": {}, "added": (), "out": (), **more}
    return Plan(
        own=own,
        names=influx_yaml.names(own),
        theirs=influx_yaml.sends(own),
        chosen=values["chosen"],
        along=values["along"],
        added=frozenset(values["added"]),
        out=frozenset(values["out"]),
    )


def _sent(plan: Plan, entities: list[str]) -> set[str]:
    """What Home Assistant sends with the user's lines and ours."""
    both: dict[str, Any] = {}
    influx_filter.merge(both, plan.own)
    influx_filter.merge(both, plan.lines() or {})
    sends = influx_yaml.sends(both)
    assert sends is not None
    return {e for e in entities if sends(e)}


def test_every_switch_beside_every_kind_of_filter() -> None:
    """One switched on, one switched off: exactly these two change, whatever the YAML says."""
    kinds = {
        ("include", "domains"): ["sensor"],
        ("include", "entities"): ["light.a"],
        ("include", "entity_globs"): ["*.x_max"],
        ("exclude", "domains"): ["climate"],
        ("exclude", "entities"): ["sensor.b"],
        ("exclude", "entity_globs"): ["sensor.x*"],
    }
    tried = 0
    for used in product((False, True), repeat=len(kinds)):
        own: dict[str, Any] = {}
        for (side, kind), use in zip(kinds, used, strict=True):
            if use:
                own.setdefault(side, {})[kind] = list(kinds[side, kind])
        start = _sent(_plan(own), ENTITIES)
        single = own.get("include", {}).get("entities", [])
        held = {e for e in ENTITIES if _plan(own).shut_out(e)}
        # by name, beside something broader and no include of it: some versions only
        wide = own.get("include", {})
        assert held <= {"sensor.b"}
        assert not held or not (wide.get("domains") or wide.get("entity_globs"))
        for on in [None, *(set(ENTITIES) - start - held)]:
            for off in [None, *(start - set(single))]:
                added, out = ({e} - {None} for e in (on, off))
                for along in ({}, dict.fromkeys(added, ("area", "Kitchen"))):
                    plan = _plan(own, out=out, **({"along": along} if along else {"added": added}))
                    wanted = (start | added) - out
                    assert _sent(plan, ENTITIES) == wanted, (own, on, off, along)
                    assert {e for e in ENTITIES if plan.sends(e)} == wanted
                    tried += 1
    assert tried > 1000


def test_patterns() -> None:
    """Left out together; one of them switched on goes all the same."""
    jobs = ["sensor.job_1", "sensor.job_2", "sensor.a", "light.a"]
    for own in ({}, {"include": {"domains": ["sensor"]}}, {"exclude": {"entities": ["light.a"]}}):
        base = _sent(_plan(own), jobs)
        plan = _plan(own, out=[GLOB], added=["sensor.job_2"])
        assert _sent(plan, jobs) == base - {"sensor.job_1"}
        assert plan.why("sensor.job_1") == ("off", None)
        assert plan.why("sensor.job_2") == ("on", None)
    # beside single entities only it would mean "all except"
    plan = _plan({"include": {"entities": ["sensor.job_1"]}}, out=[GLOB], added=["sensor.a"])
    assert _sent(plan, jobs) == {"sensor.job_1", "sensor.a"} and not plan.takes_patterns
    chosen = _plan({}, chosen=frozenset(jobs), out=[GLOB, "light.a"], added=["sensor.job_2"])
    assert _sent(chosen, jobs) == {"sensor.job_2", "sensor.a"}
    assert _sent(_plan({}, chosen=frozenset()), jobs) == set()


def test_why() -> None:
    """The line that lets an entity through, or that nothing does."""
    own = {"include": {"domains": ["sensor"], "entity_globs": ["light.x*"], "entities": ["sun.a"]}}
    plan = _plan(own, along={"light.b": ("label", "Long")})
    assert [plan.why(e) for e in ("sensor.a", "light.x_max", "sun.a", "light.b", "light.a")] == [
        ("domain", "sensor"),
        ("glob", "light.x*"),
        ("named", None),
        ("label", "Long"),
        ("absent", None),
    ]
    rest = _plan({"exclude": {"domains": ["sun"]}})
    assert (rest.why("light.a"), rest.why("sun.a")) == (("rest", None), ("excluded", None))
    assert _plan({}).why("light.a") == ("all", None)
    chosen = _plan({}, chosen=frozenset(["light.a"]))
    assert (chosen.why("light.a")[0], chosen.why("light.b")[0]) == ("chosen", "not_chosen")


# ---- in Home Assistant -------------------------------------------------------


@pytest.fixture
async def server() -> AsyncIterator[FakeInflux]:
    """An InfluxDB 1 with a database, asking nobody to sign in."""
    fake = FakeInflux(1, data={"ha": {}})
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture
async def c(hass: HomeAssistant, server: FakeInflux):
    """The coordinator beside a filter in YAML, with Home Assistant's integration sending."""
    if not (await async_get_integration(hass, "influxdb")).config_flow:
        pytest.skip("no dialog before 2026.3")
    (Path(hass.config.config_dir) / "packages").mkdir(exist_ok=True)
    _yaml(hass, "  include:\n    domains: [sensor]\n    entities: [light.named]\n")
    coordinator = (await setup_entry(hass)).runtime_data
    await coordinator.influx.async_connect(
        copy=False, url=server.url, verify_ssl=True, database="ha"
    )
    for name in ("sensor.a", "sensor.b", "light.named", "light.off"):
        hass.states.async_set(name, "5")
    await hass.async_block_till_done(wait_background_tasks=True)
    return coordinator


def _yaml(hass: HomeAssistant, lines: str) -> None:
    (Path(hass.config.config_dir) / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
        + (f"influxdb:\n{lines}" if lines else "")
    )


def _file(hass: HomeAssistant) -> Path:
    return Path(hass.config.config_dir) / "packages" / "storage_manager_influxdb.yaml"


def _lines(hass: HomeAssistant) -> dict[str, Any]:
    return yaml.safe_load(_file(hass).read_text())["influxdb"]


def _row(found: dict[str, Any], entity_id: str) -> dict[str, Any]:
    return next(row for row in found["rows"] if row["id"] == entity_id)


async def test_switch_beside_a_filter(hass: HomeAssistant, c, hass_ws_client) -> None:
    """On and off through the panel; the user's lines stay as they are."""
    client = await hass_ws_client(hass)

    async def ask(kind: str, **more: Any) -> dict[str, Any]:
        return await _ws(client, {"type": f"{DOMAIN}/{kind}", **more})

    mine = (Path(hass.config.config_dir) / "configuration.yaml").read_text()
    found = (await ask("influx_entities"))["result"]
    assert (found["state"], found["pending"]) == ("ready", False)
    before = found["sent"]
    assert _row(found, "sensor.a") == {
        "id": "sensor.a",
        "sent": True,
        "why": "domain",
        "by": "sensor",
    }
    assert _row(found, "light.named")["locked"]
    assert (_row(found, "light.off")["sent"], _row(found, "light.off")["why"]) == (False, "absent")
    assert found["auto"]["kind"] == "some" and found["auto"]["yaml"] == ["sensor"]

    await ask("influx_switch", names=["light.off"], on=True)
    found = (await ask("influx_switch", names=["sensor.a"], on=False))["result"]
    assert found["pending"] and found["sent"] == before
    assert _row(found, "light.off") == {
        "id": "light.off",
        "sent": True,
        "why": "on",
        "changed": True,
        "pending": True,
    }
    assert not _file(hass).exists()
    await c.influx.pick.async_apply()
    assert _lines(hass) == {
        "include": {"entities": ["light.off"]},
        "exclude": {"entities": ["sensor.a"]},
    }
    status = (await ask("influx_status"))["result"]
    assert status["sent"]["count"] == before == status["yaml"]["sent"]
    found = (await ask("influx_entities"))["result"]
    assert not found["pending"] and _row(found, "sensor.a")["why"] == "off"
    actions = [(h["action"], h["details"]) for h in c.store.data.history[-2:]]
    assert actions == [("influx_left_out", {"count": 1}), ("influx_sent_again", {"count": 1})]

    # what their lines name can only be changed there
    refused = await ask("influx_switch", names=["light.named"], on=False)
    assert refused["error"]["message"] == "influx_named"
    assert (await ask("influx_switch", names=["*"], on=False))["success"] is False
    # gone since: still in the list, so that it can be taken back
    hass.states.async_remove("light.off")
    found = (await ask("influx_entities"))["result"]
    assert _row(found, "light.off")["gone"] and found["sent"] == before - 1

    await ask("influx_switch", names=["light.off"], on=False)
    await ask("influx_switch", names=["sensor.a"], on=True)
    await c.influx.pick.async_apply()
    data = c.store.data.influx
    assert (data["added"], data["left_out"]) == ([], []) and not _file(hass).exists()
    assert (Path(hass.config.config_dir) / "configuration.yaml").read_text() == mine


async def test_off_and_on_at_once_is_nothing(hass: HomeAssistant, c) -> None:
    """Several switches are one reload; one that is back as it was is none."""
    pick = c.influx.pick
    with patch.object(hass.config_entries, "async_reload", AsyncMock()) as reload:
        with patch.object(influx_pick, "SETTLE", 0.05):
            await c.influx.async_switch(["sensor.a"], on=False)
            await c.influx.async_switch(["sensor.a"], on=True)
            assert pick.pending
            await hass.async_block_till_done(wait_background_tasks=True)
        assert not pick.pending and reload.await_count == 0 and not _file(hass).exists()
        history = len(c.store.data.history)
        with patch.object(influx_pick, "SETTLE", 0.05):
            await c.influx.async_switch(["sensor.a"], on=False)
            await c.influx.async_switch(["sensor.b"], on=False)
            await hass.async_block_till_done(wait_background_tasks=True)
        assert reload.await_count == 1
        assert _lines(hass) == {"exclude": {"entities": ["sensor.a", "sensor.b"]}}
        assert len(c.store.data.history) == history + 1


async def _off_and_on(hass: HomeAssistant, c, away: float) -> None:
    """Switched off, a value meanwhile, and on again ``away`` seconds later."""
    await c.influx.async_switch(["sensor.a"], on=False)
    await c.influx.pick.async_apply()
    data = c.store.data.influx
    assert set(data["off_at"]) == {"sensor.a"}
    for value in ("7", "8"):
        for name in ("sensor.a", "sensor.b"):
            hass.states.async_set(name, value)
    await hass.async_block_till_done()
    await get_instance(hass).async_block_till_done()
    data["off_at"]["sensor.a"] -= away
    await c.influx.async_switch(["sensor.a"], on=True)
    await c.influx.pick.async_apply()
    assert data["off_at"] == {}


async def test_off_for_a_moment_is_made_up_for(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """Within the hour what was recorded meanwhile is sent, and only of that entity."""
    await c.influx.async_watch()
    await _off_and_on(hass, c, 600)
    data = c.store.data.influx
    assert data["refill"]["entities"] == ["sensor.a"]
    server.lines.clear()
    await c.influx.async_watch()
    assert data["refill"]
    with patch.object(influx_watch.time, "time", return_value=time.time() + 120):
        await c.influx.async_watch()
    assert data["refill"] is None
    sent = [text for _precision, text in server.lines]
    assert sum("entity_id=a " in text and "value=7" in text for text in sent) == 1
    assert sum("entity_id=a " in text and "value=8" in text for text in sent) == 1
    assert not any("entity_id=b " in text for text in sent)
    assert data["filled"]["points"] == len(sent)
    assert c.store.data.history[-1]["action"] == "influx_filled"


async def test_off_for_long_stays_a_gap(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """It was meant."""
    await _off_and_on(hass, c, 3700)
    assert c.store.data.influx["refill"] is None


async def test_made_up_for_later(hass: HomeAssistant, server: FakeInflux, c) -> None:
    """InfluxDB is away again meanwhile, or Home Assistant makes its points differently."""
    await c.influx.async_watch()
    await _off_and_on(hass, c, 600)
    data = c.store.data.influx
    server.broken["/write"] = (503, "")
    with patch.object(influx_watch.time, "time", return_value=time.time() + 120):
        await c.influx.async_watch()
        assert data["refill"]
        with patch.object(c.influx.watch, "sender", return_value=(None, False)):
            await c.influx.async_watch()
        assert data["refill"]
        with patch.object(c.influx.watch, "sender", return_value=(None, True)):
            await c.influx.async_watch()
    assert data["refill"] is None and data["filled"] is None


async def test_refused_is_taken_back(hass: HomeAssistant, c) -> None:
    """Home Assistant does not take it, or a file of someone else is there."""
    pick = c.influx.pick
    data = c.store.data.influx
    await c.influx.async_switch(["sensor.a"], on=False)
    with patch.object(pick, "_follow", AsyncMock(side_effect=[InfluxError("filter"), False])):
        await pick.async_apply()
    found = await c.influx.pick.async_list()
    assert (found["error"], data["left_out"]) == ("filter", [])
    await c.influx.async_switch(["sensor.a"], on=False)
    assert (await c.influx.pick.async_list())["error"] is None
    _file(hass).write_text("# mine\n")
    await pick.async_apply()
    assert (await c.influx.pick.async_list())["error"] == "lines"
    assert data["left_out"] == [] and _file(hass).read_text() == "# mine\n"


async def test_where_nothing_can_be_switched(hass: HomeAssistant, c) -> None:
    """The list says why; what the user's lines send is shown all the same."""
    for lines, state in (
        ("  include:\n    entities: sensor.a\n", "by_hand"),
        ("  include:\n    entities: [nothing like it]\n", "refused"),
        ("  include: [\n", "unreadable"),
    ):
        _yaml(hass, lines)
        found = await c.influx.pick.async_list()
        assert found["state"] == state
        assert [r["id"] for r in found["rows"] if r["sent"]] == (
            ["sensor.a"] if state == "by_hand" else []
        )
        with pytest.raises(InfluxError, match="influx_lines"):
            await c.influx.async_switch(["sensor.b"], on=True)
    _yaml(hass, "")
    entry = hass.config_entries.async_entries("influxdb")[0]
    await hass.config_entries.async_remove(entry.entry_id)
    assert (await c.influx.pick.async_list())["state"] == "not_connected"
    with pytest.raises(InfluxError, match="influx_not_connected"):
        await c.influx.pick.async_along([], [])


async def test_areas_labels_and_new_devices(hass: HomeAssistant, c) -> None:
    """They come along beside the user's filter; one of them can be switched off."""
    kitchen = ar.async_get(hass).async_create("Kitchen").id
    label = lr.async_get(hass).async_create("Keep").label_id
    home = MockConfigEntry(domain="demo")
    home.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=home.entry_id, identifiers={("demo", "1")}, name="Washer"
    )
    dr.async_get(hass).async_update_device(device.id, area_id=kitchen)
    registry = er.async_get(hass)
    door, lamp = (
        registry.async_get_or_create(
            "light", "demo", name, suggested_object_id=name, device_id=device_id
        ).entity_id
        for name, device_id in (("door", device.id), ("lamp", None))
    )
    registry.async_update_entity(lamp, labels={label})
    hass.states.async_set(door, "on")
    hass.states.async_set(lamp, "on")
    found = await c.influx.pick.async_along([kitchen], [label])
    row = _row(found, door)
    assert (row["sent"], row["why"], row["by"]) == (True, "area", "Kitchen")
    assert (row["device"], row["device_id"]) == ("Washer", device.id)
    assert time.time() - row["new"] < 60
    assert (_row(found, lamp)["why"], _row(found, lamp)["by"]) == ("label", "Keep")
    assert found["auto"] == {
        "kind": "some",
        "yaml": ["sensor"],
        "area_ids": [kitchen],
        "label_ids": [label],
        "areas": ["Kitchen"],
        "labels": ["Keep"],
    }
    await c.influx.async_switch([door], on=False)
    await c.influx.pick.async_apply()
    assert _lines(hass)["include"] == {"entities": [lamp]}
    # renamed: the switch follows
    assert c.influx.follow_rename(door, "light.gate")
    c.influx._following.cancel()
    assert c.store.data.influx["left_out"] == ["light.gate"]


async def test_without_a_filter_in_yaml(hass: HomeAssistant, c) -> None:
    """Everything goes, or what was chosen: the same switches."""
    _yaml(hass, "")
    data = c.store.data.influx
    found = await c.influx.async_switch(["sensor.a", GLOB], on=False)
    assert found["auto"]["kind"] == "all" and _row(found, "sensor.b")["why"] == "all"
    assert found["sent"] == found["total"] - 1
    assert found["patterns"] == [
        {"id": GLOB, "example": GLOB, "count": 0, "share": None, "sent": False}
    ]
    # one of a pattern that is left out
    hass.states.async_set("sensor.job_3", "1")
    found = await c.influx.async_switch(["sensor.job_3"], on=True)
    assert _row(found, "sensor.job_3")["why"] == "on" and data["added"] == ["sensor.job_3"]
    await c.influx.async_switch(["sensor.a", "sensor.job_3", GLOB], on=True)
    await c.influx.async_switch(["sensor.job_3"], on=False)
    await c.influx.async_switch(["sensor.job_3"], on=True)
    assert (data["left_out"], data["added"]) == ([], [])

    # with a choice the switch changes it, and the copy covers what is chosen now
    await c.influx.async_choose("chosen", ["sensor.a"], [], [], dry_run=False)
    data["checked_at"] = 5.0
    found = await c.influx.async_switch(["sensor.b"], on=True)
    assert found["auto"]["kind"] == "some" and _row(found, "light.off")["why"] == "not_chosen"
    await c.influx.async_switch(["sensor.a"], on=False)
    await c.influx.pick.async_apply()
    assert (data["entities"], data["left_out"], data["checked_at"]) == (["sensor.b"], [], None)
    assert _lines(hass) == {"include": {"entities": ["sensor.b"]}}


async def test_suggestions(hass: HomeAssistant, c) -> None:
    """What is of little use there says so, single or as a pattern; new names of the YAML too."""
    names = ("sensor.a_uptime", "light.named", *(f"sensor.job_{n}" for n in range(6)))
    c.store.data.analysis = {
        "entities": {
            n: {"rows": 900, "rows_24h": 100, "oldest_ts": 100.0, "newest_ts": 200.0} for n in names
        }
    }
    hass.states.async_set("sensor.a_uptime", "5")
    found = await c.influx.pick.async_list()
    row = _row(found, "sensor.a_uptime")
    assert found["analysed"] and row["hint"] == "noise" and 0 < row["share"] < 1
    assert "hint" not in _row(found, "light.named")
    with patch.object(
        influx_pick.influx_advice,
        "candidates",
        return_value=[
            {
                "id": GLOB,
                "example": "sensor.job_5",
                "count": 6,
                "reason": "short_lived",
                "share": 0.5,
                "by_hand": False,
            }
        ],
    ):
        found = await c.influx.pick.async_list()
    assert found["patterns"] == [
        {"id": GLOB, "example": "sensor.job_5", "count": 6, "share": 0.5, "sent": True}
    ]
    _yaml(hass, "  exclude:\n    domains: [sun]\n")
    assert (await c.influx.pick.async_list())["auto"]["kind"] == "rest"


async def test_the_hour_waits_for_a_switch(hass: HomeAssistant, c) -> None:
    """The hourly look does not apply half of what is being switched."""
    await c.influx.async_switch(["sensor.a"], on=False)
    with patch.object(c.influx, "async_follow_choice", AsyncMock()) as follow:
        await c.influx.async_tick(influx_watch.dt_util.now())
        assert follow.await_count == 0
    # another setting applies it first
    await c.influx.async_sparse(True)
    assert not c.influx.pick.pending
    assert _lines(hass)["exclude"] == {"entities": ["sensor.a"]}


def test_left_out_by_name_where_home_assistant_keeps_to_it() -> None:
    """Whether the switch works is asked of Home Assistant's filter, which differs by version."""
    own = {"exclude": {"domains": ["climate"], "entities": ["sensor.b"]}}
    plan = _plan(own, added=["sensor.b"])
    with patch.object(influx_yaml, "sends", return_value=lambda e: e != "sensor.b"):
        assert plan.shut_out("sensor.b") and not plan.sends("sensor.b")
        assert plan.why("sensor.b") == ("shut_out", None)
    plan = _plan(own, added=["sensor.b"])
    with patch.object(influx_yaml, "sends", return_value=lambda _e: True):
        assert not plan.shut_out("sensor.b") and plan.sends("sensor.b")
    assert not _plan({"exclude": {"entities": ["sensor.b"]}}).shut_out("sensor.b")


async def test_never_more_than_was_meant(hass: HomeAssistant, c, caplog) -> None:
    """Home Assistant would send more with our lines than the switches say: none of ours then."""
    hass.states.async_set("sensor.a", "1")
    hass.states.async_set("sensor.b", "1")
    pick = c.influx.pick
    _connected, about = await pick._read()
    about = {**about, "own": {"exclude": {"entities": ["sensor.b"]}}}
    c.store.data.influx["left_out"] = ["sensor.a"]
    assert pick.lines(about, None) == influx_filter.lines(None, ["sensor.a"], None)

    def sends(filters: dict[str, Any]) -> Any:
        ours = "sensor.a" in filters.get("exclude", {}).get("entities", [])
        return lambda e: ours or e != "sensor.b"

    with patch.object(influx_yaml, "sends", side_effect=sends):
        assert pick.lines(about, None) == influx_filter.lines(None, (), None)
    assert "do not fit" in caplog.text
