"""Entities that need not go to InfluxDB."""

from __future__ import annotations

from typing import Any

from custom_components.storage_manager import influx_advice
from custom_components.storage_manager.advisor import EntityFacts

DAY = 86400


def _facts(entity_id: str, rows_24h: int, **more: Any) -> EntityFacts:
    values: dict[str, Any] = {
        **dict.fromkeys(("attr_len", "state_len", "est_state_bytes", "est_bytes"), 0),
        **dict.fromkeys(("stat_rows", "est_attr_bytes"), 0),
        **dict.fromkeys(("state_class", "device_class", "entity_category"), None),
        "rows": rows_24h * 10,
        "current": "default",
        "oldest": 0.0,
        "newest": 10.0 * DAY,
        **more,
    }
    return EntityFacts(entity_id=entity_id, rows_24h=rows_24h, **values)


def _found(facts: list[EntityFacts], present: set[str], **more: Any) -> dict[str, Any]:
    found = influx_advice.candidates(
        facts,
        present,
        more.get("sent", lambda _e: True),
        more.get("can_leave", lambda _n, _e: True),
    )
    return {c["id"]: c for c in found}


def test_reasons_and_shares() -> None:
    """The share is one of what is sent; what has statistics or writes little is no candidate."""
    facts = [
        _facts("sensor.router_uptime", 200),
        _facts("sensor.ssid", 300, attr_only=2900),
        _facts("sensor.power", 400, state_class="measurement", attr_only=100),
        _facts("sensor.other_rssi", 90, state_class="measurement"),
        _facts("sensor.old_uptime", 5),
        _facts("sensor.gone_uptime", 5),
        _facts("sensor.not_sent_uptime", 5000),
    ]
    present = {f.entity_id for f in facts} - {"sensor.gone_uptime"}
    found = _found(facts, present, sent=lambda e: e != "sensor.not_sent_uptime")
    assert list(found) == ["sensor.ssid", "sensor.router_uptime"]
    assert [c["reason"] for c in found.values()] == ["repeats", "noise"]
    assert found["sensor.router_uptime"]["share"] == 0.2
    assert not found["sensor.ssid"]["by_hand"]


def test_named_by_the_user() -> None:
    """What their own lines name is shown last, and only they can take it out."""
    facts = [_facts("sensor.a_uptime", 500), _facts("sensor.b_uptime", 100)]
    found = _found(
        facts, {f.entity_id for f in facts}, can_leave=lambda name, _e: name != "sensor.a_uptime"
    )
    assert [(c["id"], c["by_hand"]) for c in found.values()] == [
        ("sensor.b_uptime", False),
        ("sensor.a_uptime", True),
    ]


def test_entities_that_come_and_go() -> None:
    """Ever new numbers are one line, unless one of them stays or another fits the pattern."""
    strikes = [
        _facts(f"geo_location.strike_{n}", 2, oldest=n * 100.0, newest=n * 100.0 + 3600)
        for n in range(8)
    ]
    power = _facts("sensor.power", 984, state_class="measurement")
    present = {"sensor.power", "geo_location.strike_7"}
    glob = "geo_location.strike_[0-9]*"
    found = _found([*strikes, power], present)
    assert found == {
        glob: {
            "id": glob,
            "example": "geo_location.strike_7",
            "count": 8,
            "reason": "short_lived",
            "share": 16 / 1000,
            "by_hand": False,
        }
    }
    stays = _facts("geo_location.strike_99", 1)
    assert not _found([*strikes, stays, power], present)
    assert not _found([*strikes, power], {*present, "geo_location.strike_1st_floor"})
    assert not _found(strikes[:4], set())
    # nothing written lately: no share, still worth a line
    quiet = [_facts(s.entity_id, 0, oldest=s.oldest, newest=s.newest) for s in strikes]
    assert _found(quiet, set())[glob]["share"] is None


def test_what_measures_in_its_attributes_is_no_candidate() -> None:
    """A thermostat stays at "heat" while its temperature changes."""
    facts = [_facts("climate.living", 600, attr_only=5900), _facts("sensor.other", 400)]
    assert "climate.living" not in _found(facts, {"climate.living", "sensor.other"})
