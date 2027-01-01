"""Recommendations: rules, kinds, the inbox and its savings."""

from __future__ import annotations

from dataclasses import replace
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.storage_manager import advice, advisor, database, usage
from custom_components.storage_manager import backups as backup_mod
from custom_components.storage_manager import database as database_mod
from custom_components.storage_manager import disk as disk_mod
from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.usage import EntityUsage

from .conftest import setup_entry
from .helpers import MB, _facts, _seed, _ws

BASE = advisor.EntityFacts(
    entity_id="sensor.power",
    rows=10_000,
    rows_24h=1_000,
    attr_len=0,
    state_len=40_000,
    est_state_bytes=5 * MB,
    est_bytes=5 * MB,
    stat_rows=0,
    est_attr_bytes=0,
    state_class=None,
    device_class=None,
    entity_category=None,
    current="default",
)


def _rec(facts, use=None, **kw):
    return advisor.recommend(
        facts,
        use,
        keep_days=kw.get("keep_days", 10),
        total_bytes=kw.get("total", 50 * MB),
        dismissed=kw.get("dismissed"),
    )


GB = 1024**3


def _analysis(entities: dict, statistics: dict | None = None, freelist: int = 0) -> dict:
    return {
        "generated_at": dt_util.utcnow().timestamp(),
        "dialect": "sqlite",
        "entities": entities,
        "statistics": statistics or {},
        "events": [],
        "table_sizes": {"states": 1},
        "freelist_bytes": freelist,
        "totals": {"calibrated": True},
    }


def _info(rows: int, est: int, rows_24h: int = 0) -> dict:
    return {
        "rows": rows,
        "rows_24h": rows_24h,
        "state_len": 0,
        "attr_len": 0,
        "oldest": None,
        "stat_rows": 0,
        "est_state_bytes": est,
        "est_bytes": est,
    }


def _plan_item(i: int, action: str, reason: str, remote: bool = True) -> dict:
    return {
        "backup_id": f"b{i}",
        "name": f"B{i}",
        "date": "2026-11-13T00:00:00+00:00",
        "local_agents": ["hassio.local"],
        "remote_agents": ["hassio.nas"] if remote else [],
        "local_size": GB,
        "action": action,
        "reason": reason,
    }


def _attribute_facts(**kwargs: Any) -> advisor.EntityFacts:
    base: dict[str, Any] = {
        "entity_id": "sensor.power_meter",
        "rows": 10_000,
        "rows_24h": 1000,
        "attr_len": 0,
        "state_len": 10,
        "est_state_bytes": 50 * 1024 * 1024,
        "est_bytes": 50 * 1024 * 1024,
        "stat_rows": 0,
        "est_attr_bytes": 0,
        "state_class": None,
        "device_class": None,
        "entity_category": None,
        "current": "default",
    }
    base.update(kwargs)
    return advisor.EntityFacts(**base)


def _rule(facts: advisor.EntityFacts) -> tuple[str, str] | None:
    return advisor.base_rule(facts)


def _row(entity_id: str, saving: int, **advice: Any) -> dict[str, Any]:
    return {
        "entity_id": entity_id,
        "name": entity_id,
        "advice": {
            "action": "3",
            "reason": "power_statistics",
            "saving": saving,
            "notes": [],
            "facts": {},
            **advice,
        },
    }


@pytest.mark.parametrize(
    ("changes", "action", "reason"),
    [
        ({"entity_id": "sensor.kitchen_rssi"}, "excluded", "noise"),
        ({"entity_category": "diagnostic"}, "excluded", "noise"),
        ({"device_class": "timestamp"}, "excluded", "noise"),
        (
            {"entity_id": "sensor.plug_uptime", "state_class": "measurement"},
            "1",
            "noise_statistics",
        ),
        ({"est_attr_bytes": 4 * MB}, "1", "attributes"),
        ({"est_attr_bytes": 4 * MB, "state_class": "measurement"}, "3", "attributes"),
        ({"state_class": "measurement"}, "3", "statistics_kept"),
        ({}, "3", "frequent"),
    ],
)
def test_rules(changes, action, reason) -> None:
    """Each rule produces the expected action and reason."""
    result = _rec(replace(BASE, **changes))
    assert (result["action"], result["reason"]) == (action, reason)
    assert result["saving"] > 0


def test_no_advice_cases() -> None:
    """Small, slow, already strict and longer-than-global cases give nothing."""
    assert _rec(replace(BASE, est_state_bytes=MB // 2))["action"] is None
    assert _rec(replace(BASE, rows_24h=10))["action"] is None
    assert _rec(replace(BASE, current="1"))["action"] is None
    assert _rec(BASE, keep_days=3)["action"] is None
    dismissed = _rec(BASE, dismissed="3")
    assert dismissed["action"] is None and dismissed["dismissed"] is True


def test_usage_constraints() -> None:
    """History readers protect, energy and dashboards soften, automations are noted."""
    noisy = replace(BASE, entity_id="sensor.kitchen_rssi")
    reader = usage.EntityUsage(helpers=[{"domain": "statistics", "title": "Mean"}])
    assert _rec(noisy, reader)["protected"] == "history_reader"

    energy = _rec(noisy, usage.EntityUsage(energy=True))
    assert (energy["action"], energy["reason"]) == ("3", "energy")

    dash = usage.EntityUsage(dashboards=[{"dashboard": "D", "card": "history-graph", "days": 7}])
    assert _rec(noisy, dash)["action"] == "7"
    long_dash = usage.EntityUsage(
        dashboards=[{"dashboard": "D", "card": "history-graph", "days": 30}]
    )
    assert _rec(noisy, long_dash)["protected"] == "dashboard"

    auto = _rec(BASE, usage.EntityUsage(automations=["automation.a"]))
    assert "automation" in auto["notes"]


def test_conflicts() -> None:
    """Settings that break a dashboard, energy or a helper are flagged first."""
    dash = usage.EntityUsage(dashboards=[{"dashboard": "D", "card": "sensor", "days": 3}])
    result = _rec(replace(BASE, current="drop"), dash)
    assert (result["action"], result["reason"], result["conflict"]) == (
        "3",
        "conflict_dashboard",
        True,
    )
    too_long = usage.EntityUsage(dashboards=[{"dashboard": "D", "card": "sensor", "days": 30}])
    assert _rec(replace(BASE, current="1"), too_long)["action"] == "default"
    assert (
        _rec(replace(BASE, current="excluded"), usage.EntityUsage(energy=True))["reason"]
        == "conflict_energy"
    )
    reader = usage.EntityUsage(helpers=[{"domain": "history_stats", "title": "H"}])
    assert _rec(replace(BASE, current="3"), reader)["reason"] == "conflict_history_reader"
    assert _rec(replace(BASE, current="3"), reader, dismissed="default")["dismissed"] is True
    assert _rec(replace(BASE, current="3"), usage.EntityUsage())["action"] is None


def test_programs_outside_home_assistant() -> None:
    """History read outside is protected and a shorter one flagged; a mention in settings only protects."""

    def by(reads: str) -> usage.EntityUsage:
        return usage.EntityUsage(outside=[{"app": "A", "where": "", "reads": reads}])

    assert _rec(BASE, by("value"))["action"] is not None
    for reads in ("history", "settings"):
        result = _rec(BASE, by(reads))
        assert (result["action"], result["protected"]) == (None, "outside")
    short = replace(BASE, current="3")
    assert _rec(short, by("history"))["reason"] == "conflict_outside"
    assert _rec(short, by("settings"))["action"] is None


@pytest.mark.usefixtures("prepared_hass")
async def test_the_panel_hears_who_reads_the_history(hass: HomeAssistant) -> None:
    """A history helper or a program that reads history locks a shorter tier; a mention does not."""
    coordinator = (await setup_entry(hass)).runtime_data
    names = ("helper", "program", "mention", "nobody")
    for name in names:
        hass.states.async_set(f"sensor.{name}", "1")
    coordinator.store.data.analysis = {
        "entities": {f"sensor.{n}": {"rows": 10, "est_bytes": 10} for n in names}
    }

    def outside(reads: str) -> usage.EntityUsage:
        return usage.EntityUsage(outside=[{"app": "A", "where": "", "reads": reads}])

    used = {
        "sensor.helper": usage.EntityUsage(helpers=[{"domain": "history_stats", "title": "H"}]),
        "sensor.program": outside("history"),
        "sensor.mention": outside("settings"),
    }
    with patch.object(coordinator.usage, "async_get", AsyncMock(return_value=used)):
        advice = await coordinator.advice.async_advice()
    history = {n: (advice[f"sensor.{n}"]["used"] or {}).get("history") for n in names}
    assert history == {"helper": True, "program": True, "mention": False, "nobody": None}


def test_saving_and_top() -> None:
    """Savings scale with kept days; top marks the 80 % head."""
    assert advisor.saving(BASE, "excluded") == 5 * MB
    assert advisor.saving(BASE, "3") == int(5 * MB * 0.7)
    assert advisor.saving(BASE, "default") == 0
    assert advisor.saving(replace(BASE, rows=0), "1") == 0
    assert advisor.attribute_share(replace(BASE, est_state_bytes=0)) == 0
    assert advisor.mark_top({"a": 70, "b": 20, "c": 10}) == {"a", "b"}
    assert advisor.mark_top({}) == set()
    assert advisor.mark_top({"a": 0}) == set()


@pytest.mark.usefixtures("prepared_hass")
async def test_recommendations_all_kinds(hass: HomeAssistant) -> None:
    """Every recommendation kind appears when its condition holds."""
    entry = await setup_entry(hass, {"backup_rotation": True})
    coordinator = entry.runtime_data
    big = {f"sensor.big{i}": _info(1000, 10 * MB) for i in range(10)}
    big["sensor.gone"] = _info(10, MB)
    coordinator.store.data.analysis = _analysis(
        big,
        statistics={"sensor.removed": {"source": "recorder", "rows": 5, "est_bytes": 700}},
        freelist=60 * MB,
    )
    for i in range(10):
        hass.states.async_set(f"sensor.big{i}", "1")
    plan = [_plan_item(1, "delete_local", "rotated"), _plan_item(2, "keep", "newest")]
    listing = {
        "backups": plan,
        "local_total": 2 * GB,
        "agent_errors": [],
        "small": {},
        "damaged": [],
    }
    with (
        patch.object(backup_mod, "async_list", AsyncMock(return_value=listing)),
        patch.object(backup_mod, "plan_rotation", return_value=plan),
    ):
        coordinator.invalidate("backups")
        await coordinator.async_refresh()
        ids = [r["id"] for r in coordinator.advice.recommendations()]
        assert {"backups", "orphans", "statistics", "repack", "top_entities"} <= set(ids)
        # statistics of deleted entities show what they take
        stats_rec = next(r for r in coordinator.advice.recommendations() if r["id"] == "statistics")
        assert stats_rec["bytes"] == 700
        assert ids == sorted(
            ids,
            key=lambda i: (
                -next(r["bytes"] for r in coordinator.advice.recommendations() if r["id"] == i)
            ),
        )

        # rotation off -> navigate instead of clean
        coordinator.options["backup_rotation"] = False
        await coordinator.async_refresh()
        ids = [r["id"] for r in coordinator.advice.recommendations()]
        assert "backups_rotation_off" in ids

    only_local = [_plan_item(3, "keep", "only_local", remote=False)]
    with (
        patch.object(
            backup_mod,
            "async_list",
            AsyncMock(
                return_value={
                    "backups": only_local,
                    "local_total": GB,
                    "agent_errors": [],
                    "small": {},
                    "damaged": [],
                }
            ),
        ),
        patch.object(backup_mod, "plan_rotation", return_value=only_local),
    ):
        coordinator.invalidate("backups")
        await coordinator.async_refresh()
        assert "backups_offsite" in [r["id"] for r in coordinator.advice.recommendations()]


def test_what_is_free_now() -> None:
    """Only steps that are offered; with a damaged database the files alone."""
    parts = {
        "backups": 100,
        "files": 20,
        "orphans": 3,
        "unused_attributes": 4000,
        "repack": 50000,
        "total": 54123,
        "unknown": [],
    }
    repack = {"id": "repack", "bytes": 50000, "action": "clean", "targets": ["repack"]}
    rules = {"id": "retention", "bytes": 7, "action": "navigate", "view": "database"}
    assert advice.free_now(parts, [repack, rules], damaged=False) == {
        "backups": 100,
        "files": 20,
        "orphans": 3,
        "unused_attributes": 0,
        "repack": 50000,
        "total": 50123,
    }
    assert advice.free_now(parts, [repack], damaged=True) == {
        "backups": 0,
        "files": 20,
        "orphans": 0,
        "unused_attributes": 0,
        "repack": 0,
        "total": 20,
    }


@pytest.mark.usefixtures("prepared_hass")
async def test_the_overview_counts_what_is_free_now(hass: HomeAssistant) -> None:
    """From the analysis to the overview: the sum, and the forecast after it."""
    coordinator = (await setup_entry(hass)).runtime_data
    coordinator.store.data.analysis = _analysis({"sensor.gone": _info(10, MB)}, freelist=60 * MB)
    hour, used = 3600.0, 50 * GB
    now = time.time()
    coordinator.store.data.samples = [
        [now - h * hour, used - h * 10 * MB, 50 * GB + 480 * MB] for h in range(48, -1, -1)
    ]
    usage = {"total": 50 * GB + 480 * MB, "used": used, "free": 480 * MB}
    with patch.object(disk_mod, "local_disk_usage", return_value=usage):
        await coordinator.async_refresh()
        found, after = coordinator.data["free_now"], coordinator.data["forecast"]["after"]
        assert (found["orphans"], found["repack"]) == (MB, 60 * MB)
        assert after["freed"] == found["total"] == found["files"] + 61 * MB
        # 240 MB a day, 541 MB free then
        assert after["days_full_min"] == pytest.approx(2.3, abs=0.1)
        coordinator.store.data.integrity = {"result": "corrupt", "at": 1, "details": []}
        await coordinator.async_refresh()
        assert coordinator.data["free_now"]["total"] == found["files"]


@pytest.mark.usefixtures("prepared_hass")
async def test_recommendations_empty(hass: HomeAssistant) -> None:
    """No data -> no recommendations; small databases -> no top entities."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.analysis = _analysis({"sensor.small": _info(1, 10)})
    hass.states.async_set("sensor.small", "1")
    assert coordinator.advice._top_entities() is None
    coordinator.store.data.analysis = None
    assert coordinator.advice._top_entities() is None
    coordinator.data = None
    assert coordinator.advice.recommendations() == []
    assert coordinator.findings.repack_possible() is False


@pytest.mark.usefixtures("prepared_hass")
async def test_entity_rows_detail_and_dismiss(hass: HomeAssistant, hass_ws_client) -> None:
    """Advice appears in rows and inbox, details load, dismissals hide advice."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _seed(hass)
    await coordinator.async_run_analysis()
    client = await hass_ws_client(hass)

    with (
        patch.object(advisor, "MIN_BYTES", 0),
        patch.object(advisor, "MIN_SHARE", 0),
    ):
        rows = (await _ws(client, {"type": f"{DOMAIN}/entities"}))["result"]
        by_id = {r["entity_id"]: r for r in rows["rows"]}
        assert by_id["sensor.kitchen_rssi"]["advice"]["action"] == "excluded"
        assert by_id["sensor.kitchen_rssi"]["top"] is True
        assert rows["inbox"][0]["entity_id"] == "sensor.kitchen_rssi"
        assert rows["size_history"], "analysis records a size sample"

        detail = (
            await _ws(
                client, {"type": f"{DOMAIN}/entity_detail", "entity_id": "sensor.kitchen_rssi"}
            )
        )["result"]
        assert sum(detail["daily"]) == 60
        assert detail["attributes"][0]["name"] == "big"
        assert detail["attribute_variants"] == 60
        assert detail["usage"]["automations"] == []

        res = await _ws(
            client, {"type": f"{DOMAIN}/dismiss", "entity_ids": ["sensor.kitchen_rssi"]}
        )
        assert res["result"]["dismissed"] == 1
        rows = (await _ws(client, {"type": f"{DOMAIN}/entities"}))["result"]
        assert not [a for a in rows["inbox"] if a["entity_id"] == "sensor.kitchen_rssi"]
        assert rows["dismissed_count"] == 1

        await _ws(client, {"type": f"{DOMAIN}/dismiss", "undo": True})
        rows = (await _ws(client, {"type": f"{DOMAIN}/entities"}))["result"]
        assert rows["dismissed_count"] == 0

    missing = (
        await _ws(client, {"type": f"{DOMAIN}/entity_detail", "entity_id": "sensor.unknown"})
    )["result"]
    assert missing["daily"] == [0] * 14
    assert database.attribute_sizes("not json") == []
    assert database.attribute_sizes("[1, 2]") == []
    assert database.attribute_sizes(None) == []


@pytest.mark.usefixtures("prepared_hass")
async def test_apply_clears_dismissal_and_reanalyses(hass: HomeAssistant) -> None:
    """Applying a change drops its dismissal and measures again afterwards."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.dismissed = {"sensor.a": "1"}
    with patch.object(coordinator, "schedule_reanalysis") as reanalyse:
        await coordinator.retention.async_apply_recorder_changes(retention={"sensor.a": "1"})
    reanalyse.assert_called_once()
    assert coordinator.store.data.dismissed == {}
    await coordinator.retention.async_apply_recorder_changes(
        retention={"sensor.b": "3"}, purge_now=False
    )
    assert coordinator.store.data.history[-1]["action"] == "recorder_changes"

    with patch.object(database_mod, "async_wait_idle", AsyncMock(return_value=True)):
        coordinator.schedule_reanalysis()
        await hass.async_block_till_done()
    assert coordinator.store.data.db_samples


@pytest.mark.usefixtures("prepared_hass")
def test_advisor_attribute_updates() -> None:
    """Mostly attribute-only rows get their own reason."""
    advice = advisor.recommend(
        _attribute_facts(attr_only=9000), None, keep_days=10, total_bytes=100 * 1024 * 1024
    )
    assert advice["reason"] == "attribute_updates"
    assert advice["action"] == "1"
    advice = advisor.recommend(
        _attribute_facts(attr_only=9000, state_class="measurement"),
        None,
        keep_days=10,
        total_bytes=100 * 1024 * 1024,
    )
    assert advice["action"] == "3"
    # rare updates do not count
    advice = advisor.recommend(
        _attribute_facts(attr_only=9000, rows_24h=10),
        None,
        keep_days=10,
        total_bytes=100 * 1024 * 1024,
    )
    assert advice["reason"] != "attribute_updates"


def test_kind_rules() -> None:
    """Each kind of sensor gets its own rule; statistics are never dropped."""
    assert _rule(_facts("sensor.time", platform="time_date")) == ("excluded", "time")
    assert _rule(_facts("sensor.date", platform="template")) == ("excluded", "time")
    assert _rule(_facts("sensor.time", platform="template", state_class="measurement")) == (
        "1",
        "time_statistics",
    )
    assert _rule(_facts("sensor.kitchen_time_left", platform="template")) != ("excluded", "time")

    power = _facts(
        "sensor.tv_power", device_class="power", state_class="measurement", platform="powercalc"
    )
    assert _rule(power) == ("3", "power_statistics")
    slow_power = _facts(
        "sensor.tv_power", device_class="power", state_class="measurement", rows_24h=20
    )
    assert _rule(slow_power) != ("3", "power_statistics")

    energy = _facts(
        "sensor.tv_energy", device_class="energy", state_class="total_increasing", rows_24h=200
    )
    assert _rule(energy) == ("7", "energy_statistics")

    gps = _facts("device_tracker.phone", source_type="gps", rows_24h=300)
    assert gps.domain == "device_tracker"
    assert _rule(gps) == ("7", "gps_tracker")
    assert _rule(_facts("device_tracker.phone", source_type="gps", rows_24h=10)) is None
    router = _facts("device_tracker.laptop", source_type="router", rows_24h=300)
    assert _rule(router) is None or _rule(router)[1] != "gps_tracker"

    presence = _facts("sensor.office_moving_target_distance", rows_24h=50_000)
    assert _rule(presence) == ("1", "fast_presence")
    distance = _facts("sensor.mmwave", device_class="distance", rows_24h=5000)
    assert _rule(distance) == ("1", "fast_presence")

    # diagnostic noise still wins over every kind rule
    rssi = _facts("sensor.plug_rssi", device_class="power", state_class="measurement")
    assert _rule(rssi) == ("1", "noise_statistics")


def test_group_makes_small_sensors_count() -> None:
    """500 small power sensors are worth it together, not one by one."""
    small = [
        _facts(
            f"sensor.light_{i}_power",
            device_class="power",
            state_class="measurement",
            platform="powercalc",
            est_state_bytes=2 * MB,
            est_bytes=2 * MB,
            rows_24h=2000,
        )
        for i in range(500)
    ]
    total = 4_000 * MB
    alone = advisor.recommend(small[0], None, keep_days=10, total_bytes=total)
    assert alone["action"] is None

    groups = advisor.group_savings(small + [_facts("sensor.x")])
    key = advisor.group_key(small[0], "power_statistics")
    assert groups[key] > total * advisor.MIN_SHARE
    advice = advisor.recommend(
        small[0], None, keep_days=10, total_bytes=total, group_saving=groups[key]
    )
    assert advice["action"] == "3"
    assert advice["group"] == "power_statistics:powercalc"
    assert advice["group_member"] is True
    assert advice["hint"] == "powercalc"

    # usage protection still applies per entity
    usage = EntityUsage(helpers=[{"domain": "statistics", "title": "Mean"}])
    protected = advisor.recommend(
        small[1], usage, keep_days=10, total_bytes=total, group_saving=groups[key]
    )
    assert protected["action"] is None


def test_hints_by_platform() -> None:
    """Fast sensors get a hint how to throttle them at the source."""
    for platform, hint in (("esphome", "esphome"), ("shelly", "shelly"), ("knx", "generic")):
        facts = _facts(
            "sensor.grid_power",
            device_class="power",
            state_class="measurement",
            platform=platform,
            rows_24h=40_000,
        )
        advice = advisor.recommend(facts, None, keep_days=10, total_bytes=100 * MB)
        assert advice["hint"] == hint
    slow = _facts(
        "sensor.grid_power", device_class="power", state_class="measurement", rows_24h=200
    )
    assert "hint" not in advisor.recommend(slow, None, keep_days=10, total_bytes=100 * MB)


def test_inbox_groups_many_of_one_kind() -> None:
    """Four or more entities with the same rule and integration become one line."""
    rows = [
        _row(f"sensor.p{i}", 10, group="power_statistics:powercalc", hint="powercalc")
        for i in range(5)
    ]
    rows += [_row("sensor.few1", 5, group="power_statistics:shelly")]
    rows += [_row("sensor.alone", 100)]
    rows += [_row("sensor.conflict", 0, group="power_statistics:powercalc", conflict=True)]
    rows += [{"entity_id": "sensor.none", "name": "x", "advice": {"action": None}}]
    inbox = advice.build_inbox(rows)
    assert inbox[0]["entity_id"] == "sensor.conflict"
    grouped = next(i for i in inbox if i.get("entity_ids"))
    assert grouped["count"] == 5
    assert grouped["saving"] == 50
    assert grouped["integration"] == "powercalc"
    assert grouped["hint"] == "powercalc"
    assert {i["entity_id"] for i in inbox if not i.get("entity_ids")} == {
        "sensor.conflict",
        "sensor.alone",
        "sensor.few1",
    }


@pytest.mark.usefixtures("prepared_hass")
def test_policy_overrides_builtin_rule() -> None:
    """The user's rule per kind replaces the built-in tier or switches it off."""
    power = _facts("sensor.p", device_class="power", state_class="measurement", rows_24h=500)
    assert advisor.base_rule(power) == ("3", "power_statistics")
    assert advisor.base_rule(power, {"power": "7"}) == ("7", "power_statistics")
    assert advisor.base_rule(power, {"power": advisor.OFF}) is None
    assert advisor.base_rule(power, {"energy": "1"}) == ("3", "power_statistics")
    # statistics are never dropped: "don't record" becomes one day
    noisy = _facts("sensor.x_rssi", state_class="measurement")
    assert advisor.base_rule(noisy, {"noise": advisor.EXCLUDED}) == ("1", "noise_statistics")
    plain = _facts("sensor.x_rssi")
    assert advisor.base_rule(plain, {"noise": "3"}) == ("3", "noise")
    # switched off means no recommendation at all, not the next rule
    rec = advisor.recommend(
        power, None, keep_days=10, total_bytes=100 * MB, policy={"power": advisor.OFF}
    )
    assert rec["action"] is None
    rec = advisor.recommend(power, None, keep_days=10, total_bytes=100 * MB, policy={"power": "1"})
    assert rec["action"] == "1"
    assert advisor.group_savings([power], {"power": advisor.OFF}) == {}


@pytest.mark.usefixtures("prepared_hass")
def test_kind_summary() -> None:
    """Every kind is listed with its entities and what its rule saves."""
    facts = [
        _facts("sensor.p1", device_class="power", state_class="measurement", rows_24h=500),
        _facts("sensor.p2", device_class="power", state_class="measurement", rows_24h=500),
        _facts("sensor.calm", rows_24h=2),
        _facts("sensor.x_rssi", current=advisor.EXCLUDED),
    ]
    summary = {k["kind"]: k for k in advisor.kind_summary(facts)}
    assert list(summary) == list(advisor.KINDS)
    assert summary["power"]["entities"] == 2
    assert summary["power"]["bytes"] == 100 * MB
    assert summary["power"]["saving"] == 2 * advisor.saving(facts[0], "3")
    assert summary["power"]["statistics_only"] is True
    # already excluded: counted, but nothing left to save
    assert summary["noise"]["entities"] == 1 and summary["noise"]["saving"] == 0
    off = {k["kind"]: k for k in advisor.kind_summary(facts, {"power": advisor.OFF})}
    assert off["power"]["saving"] == 0 and off["power"]["value"] == advisor.OFF


@pytest.mark.usefixtures("prepared_hass")
async def test_kind_rules_and_overview(hass: HomeAssistant, hass_ws_client) -> None:
    """Rules change the inbox; open recommendations show up as a saving."""
    from .conftest import setup_entry

    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _seed(hass)
    await coordinator.async_run_analysis()
    client = await hass_ws_client(hass)

    async def entities() -> dict[str, Any]:
        return (await _ws(client, {"type": f"{DOMAIN}/entities"}))["result"]

    with (
        patch.object(advisor, "MIN_BYTES", 0),
        patch.object(advisor, "MIN_SHARE", 0),
    ):
        rows = await entities()
        kinds = {k["kind"]: k for k in rows["kinds"]}
        assert kinds["noise"]["entities"] >= 1
        assert "sensor.kitchen_rssi" in [a["entity_id"] for a in rows["inbox"]]
        # each recommendation names the kind of sensor whose rule made it
        row = next(r for r in rows["rows"] if r["entity_id"] == "sensor.kitchen_rssi")
        assert row["advice"]["kind"] == "noise"

        coordinator.advice._potential_key = None  # computed before the thresholds were patched
        await coordinator.async_refresh()
        overview = (await _ws(client, {"type": f"{DOMAIN}/overview"}))["result"]
        potential = overview["data"]["retention_potential"]
        assert potential["count"] >= 1 and potential["bytes"] > 0
        # cached until something changes
        assert await coordinator.advice.async_retention_potential() is coordinator.advice._potential

        res = await _ws(client, {"type": f"{DOMAIN}/kind_rules", "rules": {"noise": "off"}})
        assert res["result"] == {"kind_rules": {"noise": "off"}, "kind_auto": {}}
        rows = await entities()
        assert "sensor.kitchen_rssi" not in [a["entity_id"] for a in rows["inbox"]]
        after = coordinator.data["retention_potential"]
        assert after["count"] < potential["count"]
        assert after["bytes"] < potential["bytes"]

        # back to the built-in rule: None or the default value
        res = await _ws(client, {"type": f"{DOMAIN}/kind_rules", "rules": {"noise": None}})
        assert res["result"]["kind_rules"] == {}
        coordinator.advice.set_kind_rules({"power": "7"})
        assert coordinator.advice.set_kind_rules({"power": "3"}) == {}

        res = await _ws(client, {"type": f"{DOMAIN}/kind_rules", "rules": {"power": "excluded"}})
        assert not res["success"]
        res = await _ws(client, {"type": f"{DOMAIN}/kind_rules", "rules": {"bogus": "1"}})
        assert not res["success"]
    with pytest.raises(HomeAssistantError, match="Unknown kind"):
        coordinator.advice.set_kind_rules({"bogus": "1"})
    with pytest.raises(HomeAssistantError, match="Unknown value"):
        coordinator.advice.set_kind_rules({"power": "9"})


@pytest.mark.usefixtures("prepared_hass")
async def test_retention_replaces_top_entities(hass: HomeAssistant) -> None:
    """A concrete saving takes the place of the vague 'top causes' hint."""
    from .conftest import setup_entry

    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await coordinator.async_refresh()
    top = {"count": 10, "bytes": 500 * MB, "share": 0.5}
    with patch.object(coordinator.advice, "_top_entities", return_value=top):
        coordinator.data["retention_potential"] = {"count": 3, "bytes": 200 * MB}
        ids = [r["id"] for r in coordinator.advice.recommendations()]
        assert "retention" in ids and "top_entities" not in ids
        coordinator.data["retention_potential"] = {"count": 0, "bytes": 0}
        ids = [r["id"] for r in coordinator.advice.recommendations()]
        assert "retention" not in ids and "top_entities" in ids
        coordinator.data["retention_potential"] = None
        assert "top_entities" in [r["id"] for r in coordinator.advice.recommendations()]


@pytest.mark.usefixtures("prepared_hass")
async def test_new_sensors_get_their_rule(hass: HomeAssistant, hass_ws_client) -> None:
    """Only sensors created after the switch get the rule, once, without purging."""

    from .conftest import setup_entry

    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    reg = er.async_get(hass)
    old = reg.async_get_or_create("sensor", "sm_test", "old", suggested_object_id="old_rssi")
    client = await hass_ws_client(hass)
    res = await _ws(client, {"type": f"{DOMAIN}/kind_rules", "auto": {"noise": True}})
    assert set(res["result"]["kind_auto"]) == {"noise"}
    new = reg.async_get_or_create("sensor", "sm_test", "new", suggested_object_id="new_rssi")
    mine = reg.async_get_or_create("sensor", "sm_test", "mine", suggested_object_id="mine_rssi")
    coordinator.store.data.retention[mine.entity_id] = "7"
    for i in range(5):
        for ent in (old, new, mine):
            hass.states.async_set(ent.entity_id, str(-60 - i), {"state_class": "measurement"})
    await async_wait_recording_done(hass)

    with patch.object(database_mod, "async_purge_entities") as purge:
        await coordinator.async_run_analysis()
    purge.assert_not_called()
    data = coordinator.store.data
    # statistics are kept: a diagnostic value with statistics gets 1 day
    assert data.retention.get(new.entity_id) == "1"
    assert old.entity_id not in data.retention
    assert data.retention[mine.entity_id] == "7"
    assert data.auto_applied == [new.entity_id]
    log = data.history[-1]
    assert log["action"] == "auto_rules" and log["details"]["ids"] == [new.entity_id]

    # never twice: the user may change it back afterwards
    data.retention.pop(new.entity_id)
    assert await coordinator.advice.async_apply_kind_auto() == []
    assert new.entity_id not in data.retention

    rows = (await _ws(client, {"type": f"{DOMAIN}/entities"}))["result"]
    noise = next(k for k in rows["kinds"] if k["kind"] == "noise")
    assert noise["auto"] == data.kind_auto["noise"]

    # switched off kinds and switched off automation do nothing
    data.auto_applied = []
    coordinator.advice.set_kind_rules({"noise": "off"})
    assert await coordinator.advice.async_apply_kind_auto() == []
    coordinator.advice.set_kind_rules({"noise": None})
    coordinator.advice.set_kind_auto({"noise": False})
    assert await coordinator.advice.async_apply_kind_auto() == []
    with pytest.raises(HomeAssistantError, match="Unknown kind"):
        coordinator.advice.set_kind_auto({"bogus": True})


@pytest.mark.usefixtures("prepared_hass")
async def test_auto_exclusion_needs_packages(hass: HomeAssistant) -> None:
    """'Don't record' is only set up automatically when the package file works."""

    from .conftest import setup_entry

    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.advice.set_kind_auto({"noise": True})
    ent = er.async_get(hass).async_get_or_create(
        "sensor", "sm_test", "x", suggested_object_id="plain_rssi"
    )
    hass.states.async_set(ent.entity_id, "1")
    await async_wait_recording_done(hass)
    await coordinator.async_run_analysis()
    data = coordinator.store.data
    if coordinator.packages.available:
        assert ent.entity_id in data.excluded
    else:
        assert ent.entity_id not in data.excluded and not data.auto_applied
    with patch.object(coordinator.advice, "async_apply_kind_auto", side_effect=RuntimeError("x")):
        await coordinator.async_run_analysis()  # analysis still succeeds


@pytest.mark.usefixtures("prepared_hass")
async def test_auto_respects_usage_and_registry(hass: HomeAssistant) -> None:
    """Sensors without a registry entry or read by a helper are left alone."""

    from custom_components.storage_manager.usage import EntityUsage

    from .conftest import setup_entry

    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.advice.set_kind_auto({"noise": True})
    reg = er.async_get(hass)
    read = reg.async_get_or_create("sensor", "sm_test", "r", suggested_object_id="read_rssi")
    plain = reg.async_get_or_create("sensor", "sm_test", "p", suggested_object_id="plain_rssi")
    hass.states.async_set("sensor.loose_rssi", "1")
    for ent in (read, plain):
        hass.states.async_set(ent.entity_id, "1")
    info = {"rows": 10, "rows_24h": 10, "est_bytes": 10, "est_state_bytes": 10}
    coordinator.store.data.analysis = {
        "generated_at": 1,
        "entities": {e: dict(info) for e in ("sensor.loose_rssi", read.entity_id, plain.entity_id)},
    }
    # every entity asked for has a usage; one without is unknown and waits
    usage = {
        read.entity_id: EntityUsage(helpers=[{"domain": "statistics", "title": "x"}]),
        plain.entity_id: EntityUsage(),
    }
    with (
        patch.object(coordinator.usage, "async_get", return_value=usage),
        patch.object(type(coordinator.packages), "available", True),
        patch.object(coordinator, "async_sync_package", return_value=True),
    ):
        applied = await coordinator.advice.async_apply_kind_auto()
    assert applied == [plain.entity_id]
    assert coordinator.store.data.excluded == [plain.entity_id]


@pytest.mark.usefixtures("prepared_hass")
async def test_system_log_events(hass: HomeAssistant) -> None:
    """fire_event on, or many old rows, becomes a recommendation."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    # the start's background work (database ready, first analysis) must not
    # replace the analysis set below in the middle of the test
    await hass.async_block_till_done(wait_background_tasks=True)
    # fresh: an old one would start the analysis with the next refresh,
    # which replaces this one in the middle of the test
    coordinator.store.data.analysis = {
        "generated_at": time.time(),
        "events": [{"event_type": "system_log_event", "rows": 50000, "est_bytes": 9 * MB}],
    }
    hass.data["system_log"] = SimpleNamespace(fire_event=True)
    assert coordinator.findings.system_log_events() == {
        "fire_event": True,
        "rows": 50000,
        "bytes": 9 * MB,
    }
    await coordinator.async_refresh()
    assert "system_log_events" in [r["id"] for r in coordinator.advice.recommendations()]
    hass.data["system_log"] = SimpleNamespace(fire_event=False)
    await coordinator.async_refresh()
    assert "system_log_rows" in [r["id"] for r in coordinator.advice.recommendations()]
    coordinator.store.data.analysis["events"] = []
    assert coordinator.findings.system_log_events() is None
