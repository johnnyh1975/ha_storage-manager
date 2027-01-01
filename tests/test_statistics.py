"""Long-term statistics: unused ones and the limit by age."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path
import time
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    statistics_during_period,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.recorder import get_instance, session_scope
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from sqlalchemy import text
import voluptuous as vol
import yaml

from custom_components.storage_manager import (
    database,
    recorder_config,
    safety,
    services,
    usage,
)
from custom_components.storage_manager import (
    store as store_mod,
)
from custom_components.storage_manager.const import CARRY_TS, DOMAIN
from custom_components.storage_manager.store import ManagerData
from custom_components.storage_manager.usage import EntityUsage

from .conftest import setup_entry
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("prepared_hass")


MB = 1024 * 1024


def _packages(coordinator, tmp_path: Path) -> None:
    coordinator.packages = recorder_config.PackagesInfo(
        mode="include_dir_named",
        directory=tmp_path / "packages",
        file=tmp_path / "packages" / "storage_manager.yaml",
    )


async def _add_stats(hass: HomeAssistant, statistic_id: str, days_back: list[int]) -> None:
    now = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
    metadata = {
        "has_mean": False,
        "mean_type": StatisticMeanType.NONE,
        "has_sum": True,
        "name": statistic_id,
        "source": statistic_id.split(":", 1)[0],
        "statistic_id": statistic_id,
        "unit_of_measurement": "kWh",
        "unit_class": "energy",
    }
    rows = [
        {"start": now - timedelta(days=d), "sum": float(i), "state": float(i)}
        for i, d in enumerate(sorted(days_back, reverse=True))
    ]
    async_add_external_statistics(hass, metadata, rows)
    await async_wait_recording_done(hass)


async def _rows(hass: HomeAssistant, statistic_id: str) -> int:
    """Its hours, without a total carried on."""
    return int(
        await database.async_read(
            hass,
            lambda s: s.execute(
                text(
                    "SELECT COUNT(*) FROM statistics s JOIN statistics_meta m "
                    "ON m.id = s.metadata_id WHERE m.statistic_id = :e "
                    "AND s.start_ts > :carry"
                ),
                {"e": statistic_id, "carry": CARRY_TS},
            ).scalar(),
        )
    )


async def test_unused_statistics(hass: HomeAssistant, hass_ws_client, tmp_path: Path) -> None:
    """Diagnostic statistics are switched off, others deleted, shown ones kept."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    reg = er.async_get(hass)
    off = reg.async_get_or_create("sensor", "t", "off", suggested_object_id="old_power")
    reg.async_update_entity(off.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    for entity_id in ("sensor.kitchen_rssi", "sensor.hall_rssi", "sensor.temp"):
        hass.states.async_set(entity_id, "1", {"state_class": "measurement"})
    now = time.time()
    info = {"rows": 100, "rows_24h": 50, "est_bytes": 1000, "est_state_bytes": 1000}
    coordinator.store.data.analysis = {
        "generated_at": now,
        "entities": {
            e: dict(info) for e in ("sensor.kitchen_rssi", "sensor.hall_rssi", "sensor.temp")
        },
        "statistics": {
            "sensor.kitchen_rssi": {
                "source": "recorder",
                "rows": 9000,
                "est_bytes": 4 * MB,
                "last": now,
            },
            "sensor.hall_rssi": {"source": "recorder", "rows": 10, "est_bytes": 1000, "last": now},
            "sensor.temp": {"source": "recorder", "rows": 10, "est_bytes": 1000, "last": now},
            off.entity_id: {"source": "recorder", "rows": 10, "est_bytes": 2 * MB, "last": now},
            "tibber:old": {
                "source": "tibber",
                "rows": 10,
                "est_bytes": 3000,
                "last": now - 200 * 86400,
            },
            "tibber:new": {"source": "tibber", "rows": 10, "est_bytes": 3000, "last": now},
            "sensor.gone": {"source": "recorder", "rows": 10, "est_bytes": 3000, "last": now},
        },
    }
    shown = {"sensor.hall_rssi": EntityUsage(statistics_cards=["Home"])}
    with patch.object(coordinator.usage, "async_get", AsyncMock(return_value=shown)):
        unused = await coordinator.unused.async_unused_statistics()
        kinds = {i["statistic_id"]: i["kind"] for i in unused["items"]}
        assert kinds == {
            "sensor.kitchen_rssi": "noise",
            off.entity_id: "disabled",
            "tibber:old": "stale_import",
        }
        assert unused["packages"] is False
        # without packages a diagnostic value cannot be switched off
        preview = await coordinator.cleanup.async_preview(["unused_statistics"])
        # and the action (no ids) takes no import: it may be the old years of a meter
        assert {i["statistic_id"] for i in preview["unused_statistics"]["items"]} == {off.entity_id}
        preview = await coordinator.cleanup.async_preview(
            ["unused_statistics"], statistic_ids=["tibber:old"]
        )
        assert [i["statistic_id"] for i in preview["unused_statistics"]["items"]] == ["tibber:old"]
        await coordinator.async_refresh()
        assert coordinator.data["unused_statistics"]["count"] == 2
        assert any(r["id"] == "unused_statistics" for r in coordinator.advice.recommendations())

        _packages(coordinator, tmp_path)
        preview = await coordinator.cleanup.async_preview(
            ["unused_statistics"], statistic_ids=["sensor.kitchen_rssi"]
        )
        assert preview["unused_statistics"]["switch_off"] == 1
        with patch.object(database, "async_clear_statistics", AsyncMock()) as clear:
            result = await coordinator.cleanup.async_clean(
                ["unused_statistics"], statistic_ids=["sensor.kitchen_rssi", off.entity_id]
            )
    assert result["blocked"] is None
    assert sorted(clear.call_args.args[1]) == sorted(["sensor.kitchen_rssi", off.entity_id])
    assert coordinator.store.data.stats_off == ["sensor.kitchen_rssi"]
    assert list(coordinator.store.data.stats_off_sweep) == ["sensor.kitchen_rssi"]
    package = yaml.safe_load((tmp_path / "packages" / "storage_manager.yaml").read_text())
    assert package["homeassistant"]["customize"] == {"sensor.kitchen_rssi": {"state_class": None}}
    assert "sensor.kitchen_rssi" not in coordinator.store.data.analysis["statistics"]
    assert coordinator.recorder_settings.status()["restart_required"]

    # after the restart the state has no state_class: leftovers are cleared
    hass.states.async_set("sensor.kitchen_rssi", "1", {})
    with patch.object(database, "async_clear_statistics", AsyncMock()) as clear:
        # not while a change runs: an Undo may be putting such rows back
        async with coordinator.lock:
            assert await coordinator.unused.async_sweep_statistics_off() == []
        clear.assert_not_called()
        # nor in a damaged database: it waits, and goes on once that is repaired
        coordinator.store.data.integrity = {"result": "corrupt"}
        assert await coordinator.unused.async_sweep_statistics_off() == []
        clear.assert_not_called()
        coordinator.store.data.integrity = {"result": "ok"}
        assert await coordinator.unused.async_sweep_statistics_off() == ["sensor.kitchen_rssi"]
    clear.assert_called_once()
    logged = coordinator.store.data.history[-1]
    assert logged["action"] == "statistics_off_run"
    assert logged["details"] == {"statistics": ["sensor.kitchen_rssi"]}
    hass.states.async_set("sensor.kitchen_rssi", "1", {"state_class": "measurement"})
    assert await coordinator.unused.async_sweep_statistics_off() == []

    client = await hass_ws_client(hass)
    with patch.object(coordinator.usage, "async_get", AsyncMock(return_value={})):
        res = await _ws(client, {"type": f"{DOMAIN}/unused_statistics"})
        assert res["result"]["off"] == ["sensor.kitchen_rssi"]
        res = await _ws(
            client, {"type": f"{DOMAIN}/statistics_on", "entity_ids": ["sensor.kitchen_rssi"]}
        )
    assert res["result"]["stats_off"] == []
    assert not (tmp_path / "packages" / "storage_manager.yaml").exists()


@pytest.mark.parametrize("way", ["action", "undo", "elsewhere"])
async def test_switched_on_again_while_the_database_is_damaged(
    hass: HomeAssistant, way: str
) -> None:
    """Off, on again while the sweep waits, off once more: what came between stays.

    The waiting entry kept the time of the first switching off, and the sweep
    would have cleared everything compiled since then.
    """
    coordinator = (await setup_entry(hass)).runtime_data
    data = coordinator.store.data
    data.stats_off, data.stats_off_sweep = ["sensor.a"], {"sensor.a": time.time() - 30 * 86400}
    data.integrity = {"result": "corrupt"}
    if way == "action":
        await coordinator.unused.async_statistics_on(["sensor.a"])
    elif way == "undo":
        coordinator.undo._apply_settings({"statistics_on": ["sensor.a"]})
    else:
        data.stats_off = []
        assert await coordinator.unused.async_sweep_statistics_off() == []
    assert data.stats_off_sweep == {}
    data.stats_off, data.integrity = ["sensor.a"], {"result": "ok"}
    hass.states.async_set("sensor.a", "1", {})
    with patch.object(database, "async_clear_statistics", AsyncMock()) as clear:
        assert await coordinator.unused.async_sweep_statistics_off() == []
    clear.assert_not_called()


async def test_unused_summary_survives_errors(hass: HomeAssistant) -> None:
    """No statistics, or a failing lookup, leave the overview without the item."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.analysis = None
    assert await coordinator.unused.async_summary() is None
    coordinator.store.data.analysis = {"generated_at": 1, "statistics": {"x": {}}}
    with patch.object(coordinator.unused, "async_unused_statistics", side_effect=RuntimeError):
        assert await coordinator.unused.async_summary() is None


def test_statistics_noise_is_strict() -> None:
    """Battery or temperature on a diagnostic entity keep their statistics."""
    from custom_components.storage_manager import advisor

    from .helpers import _facts

    assert advisor.statistics_noise(_facts("sensor.x_rssi", state_class="measurement")) == "noise"
    assert advisor.statistics_noise(_facts("sensor.x_rssi")) is None
    battery = _facts(
        "sensor.x_battery",
        state_class="measurement",
        device_class="battery",
        entity_category="diagnostic",
    )
    assert advisor.statistics_noise(battery) is None
    diag = _facts("sensor.x_level", state_class="measurement", entity_category="diagnostic")
    assert advisor.statistics_noise(diag) is None
    signal = _facts("sensor.x", state_class="measurement", device_class="signal_strength")
    assert advisor.statistics_noise(signal) == "noise"
    clock = _facts("sensor.time", state_class="measurement", platform="time_date")
    assert advisor.statistics_noise(clock) == "time"


async def test_statistics_the_energy_dashboard_shows_are_not_unused(hass: HomeAssistant) -> None:
    """A disabled meter or a former provider's import still on the Energy dashboard stays.

    Before, only excluded and noise statistics were checked for use: these
    two were offered as unused, also to the cleanup action.
    """
    coordinator = (await setup_entry(hass)).runtime_data
    reg = er.async_get(hass)
    old = reg.async_get_or_create("sensor", "t", "m", suggested_object_id="old_meter")
    reg.async_update_entity(old.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    gone = reg.async_get_or_create("sensor", "t", "n", suggested_object_id="old_plug")
    reg.async_update_entity(gone.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    now = time.time()
    stale = now - 400 * 86400
    coordinator.store.data.analysis = {
        "generated_at": now,
        "entities": {},
        "statistics": {
            old.entity_id: {"source": "recorder", "rows": 9, "est_bytes": 1000, "last": stale},
            gone.entity_id: {"source": "recorder", "rows": 9, "est_bytes": 1000, "last": stale},
            "tibber:consumption": {"source": "tibber", "rows": 9, "est_bytes": 1000, "last": stale},
        },
    }
    used = {
        old.entity_id: EntityUsage(energy=True),
        "tibber:consumption": EntityUsage(energy=True),
    }
    with patch.object(coordinator.usage, "async_get", AsyncMock(return_value=used)):
        unused = await coordinator.unused.async_unused_statistics()
    assert [i["statistic_id"] for i in unused["items"]] == [gone.entity_id]


async def test_unused_statistics_of_excluded(hass: HomeAssistant) -> None:
    """Entities the recorder no longer records: their statistics only stay behind."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    for entity_id in ("sensor.old_power", "sensor.energy_meter", "sensor.kept"):
        hass.states.async_set(entity_id, "1", {"state_class": "measurement"})
    now = time.time()
    coordinator.store.data.analysis = {
        "generated_at": now,
        "entities": {},
        "statistics": {
            e: {"source": "recorder", "rows": 10, "est_bytes": MB, "last": now}
            for e in ("sensor.old_power", "sensor.energy_meter", "sensor.kept")
        },
    }
    instance = get_instance(hass)
    usage = {"sensor.energy_meter": EntityUsage(energy=True)}
    with (
        patch.object(instance, "entity_filter", lambda e: e == "sensor.kept"),
        patch.object(coordinator.usage, "async_get", AsyncMock(return_value=usage)),
    ):
        unused = await coordinator.unused.async_unused_statistics()
    assert [(i["statistic_id"], i["kind"]) for i in unused["items"]] == [
        ("sensor.old_power", "excluded")
    ]
    # without a filter everything is recorded
    with (
        patch.object(instance, "entity_filter", None),
        patch.object(coordinator.usage, "async_get", AsyncMock(return_value={})),
    ):
        assert (await coordinator.unused.async_unused_statistics())["items"] == []


async def test_statistics_by_age(hass: HomeAssistant, hass_ws_client) -> None:
    """Old rows go after a confirmed run; energy keeps its own limit; undo brings them back."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _add_stats(hass, "demo:other", [800, 500, 400, 10])
    await _add_stats(hass, "demo:energy", [800, 500, 10])
    energy = AsyncMock(return_value={"demo:energy"})
    with patch.object(usage, "async_energy_statistics", energy):
        plan = await coordinator.statistics_age.async_plan(12, None)
        assert plan["groups"]["other"]["rows"] == 3
        assert plan["groups"]["other"]["statistics"] == 1
        assert plan["groups"]["energy"] == {"months": None, "statistics": 0, "rows": 0, "bytes": 0}
        plan = await coordinator.statistics_age.async_plan(12, 24)
        assert plan["groups"]["energy"]["rows"] == 1
        assert plan["bytes"] > 0

        with pytest.raises(HomeAssistantError):
            coordinator.statistics_age.set_limits(5, None)
        status = coordinator.statistics_age.set_limits(12, 24)
        assert status["active"] is False
        assert await coordinator.statistics_age.async_run() == 0

        preview = await coordinator.cleanup.async_preview(["statistics_age"])
        assert preview["statistics_age"]["rows"] == 4
        assert preview["safety"]["backup"]["action"] == "undo"

        result = await coordinator.cleanup.async_clean(["statistics_age"])
        assert result["blocked"] is None
        assert result["undo"]["rows"]["statistics"] == 4
        assert await _rows(hass, "demo:other") == 1
        assert await _rows(hass, "demo:energy") == 2
        assert coordinator.statistics_age.status()["active"] is True
        assert (
            coordinator.store.data.history[-1]["details"]["deleted"]["statistics_age"]["rows"] == 4
        )

        # undo brings the old rows back and the nightly run leaves them alone
        # until the limit is applied again with a preview
        preview = await coordinator.undo.async_preview(result["undo"]["id"])
        assert preview["statistics_limits"] is True
        restored = await coordinator.undo.async_undo(result["undo"]["id"])
        assert restored["statistics_limits"] is True
        await async_wait_recording_done(hass)
        assert await _rows(hass, "demo:other") == 4
        assert coordinator.statistics_age.status()["active"] is False
        assert await coordinator.statistics_age.async_run() == 0
        assert await _rows(hass, "demo:other") == 4
        await coordinator.cleanup.async_clean(["statistics_age"])
        assert await _rows(hass, "demo:other") == 1
        assert coordinator.statistics_age.status()["active"] is True
        assert await coordinator.statistics_age.async_run() == 0

        # a damaged database stops the nightly run
        await _add_stats(hass, "demo:other", [700])
        coordinator.store.data.integrity = {"result": "corrupt", "at": 0}
        assert await coordinator.statistics_age.async_run() == 0
        coordinator.store.data.integrity = None

        # longer limits keep the nightly run, shorter ones wait for a confirmed run
        assert coordinator.statistics_age.set_limits(24, None)["active"] is True
        assert coordinator.statistics_age.set_limits(6, None)["active"] is False

        client = await hass_ws_client(hass)
        msg = await _ws(client, {"type": f"{DOMAIN}/statistics_retention"})
        assert msg["result"]["stats_months"] == 6
        msg = await _ws(
            client,
            {"type": f"{DOMAIN}/statistics_retention", "stats_months": None, "energy_months": 12},
        )
        assert msg["result"]["stats_months"] is None
        assert msg["result"]["energy_months"] == 12
        msg = await _ws(client, {"type": f"{DOMAIN}/statistics_retention", "stats_months": 7})
        assert not msg["success"]
        msg = await _ws(client, {"type": f"{DOMAIN}/statistics_age_plan", "stats_months": 12})
        assert "items" not in msg["result"]
        assert msg["result"]["groups"]["other"]["months"] == 12


def test_limits_and_store() -> None:
    """Limit comparison, stored values and the action schema."""
    from custom_components.storage_manager.statistics_age import _limits_cover

    assert _limits_cover([12, None], [24, None])
    assert _limits_cover([12, 24], [None, 24])
    assert not _limits_cover([12, None], [6, None])
    assert not _limits_cover([None, None], [12, None])
    data = store_mod.ManagerData.from_dict(
        {
            "stats_keep_months": "12",
            "energy_stats_keep_months": 0,
            "stats_limits_applied": [12, None],
        }
    )
    assert (data.stats_keep_months, data.energy_stats_keep_months) == (12, None)
    assert data.stats_limits_applied == [12, None]
    assert (
        store_mod.ManagerData.from_dict({"stats_limits_applied": [1]}).stats_limits_applied is None
    )
    assert store_mod._months("x") is None
    assert data.as_dict()["stats_keep_months"] == 12
    assert "statistics_age" not in services.SERVICE_TARGETS
    with pytest.raises(vol.Invalid):
        services.CLEANUP_SCHEMA({"targets": ["statistics_age"]})


async def test_row_bytes(hass: HomeAssistant) -> None:
    """Bytes per row come from the analysis when it has statistics."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.analysis = {"statistics": {"a": {"rows": 10, "est_bytes": 500}}}
    assert coordinator.statistics_age.row_bytes() == 50
    coordinator.store.data.analysis = None
    assert coordinator.statistics_age.row_bytes() == 100


async def test_energy_unknown_stops_statistics_by_age(hass: HomeAssistant) -> None:
    """Unreadable energy preferences: no guess which statistics are energy ones."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    hass.config.components.add("energy")
    with (
        patch(
            "homeassistant.components.energy.data.async_get_manager",
            AsyncMock(side_effect=RuntimeError("broken")),
        ),
        pytest.raises(usage.EnergyUnknownError),
    ):
        await coordinator.statistics_age.async_plan(12, 24)
    # without the energy integration the set is just empty
    hass.config.components.remove("energy")
    assert await usage.async_energy_statistics(hass) == set()


async def test_statistics_age_follows_the_plan(hass: HomeAssistant) -> None:
    """Only the statistics and cutoffs the preview showed; changed limits refuse."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.stats_keep_months = 12
    item = {
        "statistic_id": "sensor.a",
        "metadata_id": 1,
        "rows": 10,
        "cutoff": 100.0,
        "oldest": 100.0,
    }
    shown = {"groups": {}, "rows": 10, "bytes": 1000, "items": [item]}
    later = {
        "groups": {},
        "rows": 30,
        "bytes": 3000,
        "items": [
            {**item, "rows": 20, "cutoff": 200.0, "oldest": 200.0},
            {
                "statistic_id": "sensor.b",
                "metadata_id": 2,
                "rows": 10,
                "cutoff": 200.0,
                "oldest": 200.0,
            },
        ],
    }
    current = AsyncMock(side_effect=[shown, later, shown])
    deleted = AsyncMock(return_value=10)
    with (
        patch.object(coordinator.statistics_age, "async_current", current),
        patch.object(coordinator.statistics_age, "async_delete", deleted),
        patch.object(
            coordinator.safety,
            "async_safety",
            AsyncMock(return_value={"steps": [], "backup": None}),
        ),
        patch.object(coordinator.undo_files, "async_protect", AsyncMock(return_value=None)),
    ):
        plan_id = (await coordinator.cleanup.async_preview(["statistics_age"]))["plan_id"]
        await coordinator.cleanup.async_clean(["statistics_age"], plan_id=plan_id)
        used = deleted.await_args.args[0]
        assert [i["statistic_id"] for i in used["items"]] == ["sensor.a"]
        assert used["items"][0]["cutoff"] == 100.0
        assert used["bytes"] == 2000

        plan_id = (await coordinator.cleanup.async_preview(["statistics_age"]))["plan_id"]
        coordinator.store.data.stats_keep_months = 6
        with pytest.raises(HomeAssistantError, match="plan_expired"):
            await coordinator.cleanup.async_clean(["statistics_age"], plan_id=plan_id)


async def test_statistics_age_run_holds_the_lock(hass: HomeAssistant) -> None:
    """The nightly limit runs under the lock with its marker, and waits for a cleanup."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    plan = {
        "items": [{"statistic_id": "s", "metadata_id": 1, "rows": 2, "cutoff": 1.0, "oldest": 1.0}]
    }
    seen: list = []

    async def delete(_plan):
        seen.append((coordinator._lock.locked(), coordinator.store.data.running["action"]))
        return 2

    with (
        patch.object(coordinator.statistics_age, "status", return_value={"active": True}),
        patch.object(coordinator.statistics_age, "async_current", AsyncMock(return_value=plan)),
        patch.object(coordinator.statistics_age, "async_delete", side_effect=delete),
    ):
        assert await coordinator.statistics_age.async_run() == 2
    assert seen == [(True, "statistics_age")]
    logged = coordinator.store.data.history[-1]
    assert logged["action"] == "statistics_age_run"
    assert logged["details"] == {"rows": 2, "statistics": 1}
    assert coordinator.store.data.running is None

    # cut short: what went until then is gone, so the activity says so
    with (
        patch.object(coordinator.statistics_age, "status", return_value={"active": True}),
        patch.object(coordinator.statistics_age, "async_current", AsyncMock(return_value=plan)),
        patch.object(
            coordinator.statistics_age, "async_delete", AsyncMock(side_effect=OSError("disk full"))
        ),
        pytest.raises(OSError),
    ):
        await coordinator.statistics_age.async_run()
    assert len(coordinator.store.data.history) > 1
    assert coordinator.store.data.history[-1]["details"] == {
        "statistics": 1,
        "failed": "disk full",
    }
    assert coordinator.store.data.running is None


async def test_statistics_age_plan_is_made_once_it_is_the_runs_turn(hass: HomeAssistant) -> None:
    """The limits switched off while the nightly run waits for a cleanup hold.

    Before, the plan was made before waiting: rows past the old limits went.
    """
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    plan = {
        "items": [{"statistic_id": "s", "metadata_id": 1, "rows": 2, "cutoff": 1.0, "oldest": 1.0}]
    }
    active = {"active": True}
    with (
        patch.object(coordinator.statistics_age, "status", side_effect=lambda: dict(active)),
        patch.object(coordinator.statistics_age, "async_current", AsyncMock(return_value=plan)),
        patch.object(
            coordinator.statistics_age, "async_delete", AsyncMock(return_value=2)
        ) as delete,
    ):
        async with coordinator.lock:
            run = asyncio.ensure_future(coordinator.statistics_age.async_run())
            await asyncio.sleep(0)
            active["active"] = False
        assert await run == 0
    delete.assert_not_called()


async def test_unreadable_energy_counts_totals_as_used(hass: HomeAssistant) -> None:
    """Energy set up but unreadable: totals are not offered as unused."""
    await setup_entry(hass)
    hass.states.async_set("sensor.meter", "1", {"state_class": "total_increasing"})
    hass.states.async_set("sensor.temp", "1", {"state_class": "measurement"})
    hass.config.components.add("energy")
    try:
        with patch(
            "homeassistant.components.energy.data.async_get_manager",
            AsyncMock(side_effect=RuntimeError("broken")),
        ):
            found = await usage.async_collect(hass, ["sensor.meter", "sensor.temp", "sensor.x"])
    finally:
        hass.config.components.remove("energy")
    assert found["sensor.meter"].energy is True
    assert found["sensor.temp"].energy is False
    assert found["sensor.x"].energy is False


async def test_statistics_age_checks_again_after_a_failed_check(hass: HomeAssistant) -> None:
    """A check that could not run is repeated before the nightly limit deletes anything."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    plan = {
        "items": [{"statistic_id": "s", "metadata_id": 1, "rows": 2, "cutoff": 1.0, "oldest": 1.0}]
    }
    coordinator.store.data.integrity = {"result": safety.RESULT_ERROR, "at": 0}
    deleted = AsyncMock(return_value=2)
    with (
        patch.object(coordinator.statistics_age, "status", return_value={"active": True}),
        patch.object(coordinator.statistics_age, "async_current", AsyncMock(return_value=plan)),
        patch.object(coordinator.statistics_age, "async_delete", deleted),
        patch.object(database, "sqlite_path", return_value="db"),
    ):
        still = AsyncMock(return_value={"result": safety.RESULT_ERROR})
        with patch.object(safety, "async_integrity", still):
            assert await coordinator.statistics_age.async_run() == 0
        still.assert_awaited_once()
        deleted.assert_not_awaited()
        fine = AsyncMock(return_value={"result": safety.RESULT_OK})
        with patch.object(safety, "async_integrity", fine):
            assert await coordinator.statistics_age.async_run() == 2


async def test_statistics_kept_forever(hass: HomeAssistant, hass_ws_client) -> None:
    """No limit reaches a statistic kept forever; switched off, the nightly run waits again."""
    coordinator = (await setup_entry(hass)).runtime_data
    client = await hass_ws_client(hass)
    await _add_stats(hass, "demo:keep", [800, 10])
    await _add_stats(hass, "demo:other", [800, 10])
    call = {"type": f"{DOMAIN}/statistic_forever", "statistic_id": "demo:keep"}
    res = await _ws(client, {**call, "on": True})
    assert res["result"]["forever"] == ["demo:keep"]
    entries = len(coordinator.store.data.history)
    await _ws(client, {**call, "on": True})  # again: nothing changes
    assert len(coordinator.store.data.history) == entries
    coordinator.statistics_age.set_limits(12, 12)
    plan = await coordinator.statistics_age.async_current()
    assert [i["statistic_id"] for i in plan["items"]] == ["demo:other"]
    preview = await coordinator.cleanup.async_preview(["statistics_age"])
    await coordinator.cleanup.async_clean(["statistics_age"], plan_id=preview["plan_id"])
    assert await _rows(hass, "demo:keep") == 2
    assert await _rows(hass, "demo:other") == 1
    assert coordinator.statistics_age.status()["active"] is True
    await coordinator.statistics_age.async_run()
    assert await _rows(hass, "demo:keep") == 2

    # a preview made before the protection went no longer holds
    preview = await coordinator.cleanup.async_preview(["statistics_age"])
    res = await _ws(client, {**call, "on": False})
    assert res["result"]["forever"] == []
    assert res["result"]["active"] is False
    with pytest.raises(HomeAssistantError, match="plan_expired"):
        await coordinator.cleanup.async_clean(["statistics_age"], plan_id=preview["plan_id"])
    await coordinator.statistics_age.async_run()
    assert await _rows(hass, "demo:keep") == 2
    data = ManagerData.from_dict({**coordinator.store.data.as_dict(), "stats_forever": ["b", "a"]})
    assert ManagerData.from_dict(data.as_dict()).stats_forever == ["a", "b"]


async def test_the_night_takes_no_years_it_never_saw(hass: HomeAssistant, hass_ws_client) -> None:
    """Another meter in the Energy dashboard, an import: old rows wait for a yes."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _add_stats(hass, "demo:meter", [1000, 500, 10])
    await _add_stats(hass, "demo:other", [370, 10])
    energy = AsyncMock(return_value={"demo:meter"})
    with patch.object(usage, "async_energy_statistics", energy):
        coordinator.statistics_age.set_limits(12, None)
        await coordinator.cleanup.async_clean(["statistics_age"])
        assert await _rows(hass, "demo:other") == 1
        await _add_stats(hass, "demo:other", [390])  # aged past the limit lately
        await _add_stats(hass, "demo:import", [800, 700])
        energy.return_value = {"demo:new meter"}
        assert await coordinator.statistics_age.async_run() == 1
        assert await _rows(hass, "demo:other") == 1
        assert await _rows(hass, "demo:meter") == 3
        assert await _rows(hass, "demo:import") == 2
        assert coordinator.statistics_age.status()["waiting"] == ["demo:import", "demo:meter"]
        await coordinator.async_refresh()
        issue = ir.async_get(hass).async_get_issue(DOMAIN, "statistics_wait")
        assert issue is not None
        assert issue.translation_placeholders == {
            "count": "2",
            "statistics": "demo:import, demo:meter",
        }
        # kept for good: no longer asked about
        coordinator.statistics_age.set_forever("demo:meter", True)
        assert coordinator.statistics_age.status()["waiting"] == ["demo:import"]
        # the yes: with a preview, and an Undo
        result = await coordinator.cleanup.async_clean(["statistics_age"])
        assert result["undo"]["rows"]["statistics"] == 2
        assert coordinator.statistics_age.status()["waiting"] == []
        assert await _rows(hass, "demo:meter") == 3
        await coordinator.async_refresh()
        assert ir.async_get(hass).async_get_issue(DOMAIN, "statistics_wait") is None
        # other limits: the next night looks again
        coordinator.store.data.stats_waiting = ["demo:meter"]
        coordinator.statistics_age.set_limits(24, None)
        assert coordinator.statistics_age.status()["waiting"] == []
        # without limits nobody is asked
        coordinator.store.data.stats_waiting = ["demo:meter"]
        coordinator.statistics_age.set_limits(None, None)
        assert coordinator.statistics_age.status()["waiting"] == []


async def _changes(hass: HomeAssistant, statistic_id: str, days: int) -> list[float | None]:
    """What Home Assistant shows as use per hour, as the Energy dashboard asks for it."""
    start = dt_util.utcnow() - timedelta(days=days)
    found = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, start, None, {statistic_id}, "hour", None, {"change"}
    )
    return [row["change"] for row in found.get(statistic_id, [])]


async def _add_meter(hass: HomeAssistant, statistic_id: str, readings: dict[int, float]) -> None:
    """A meter with these sums, by the days they lie back."""
    now = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
    metadata = {
        "has_mean": False,
        "mean_type": StatisticMeanType.NONE,
        "has_sum": True,
        "name": statistic_id,
        "source": statistic_id.split(":", 1)[0],
        "statistic_id": statistic_id,
        "unit_of_measurement": "kWh",
        "unit_class": "energy",
    }
    rows = [{"start": now - timedelta(days=d), "sum": s, "state": s} for d, s in readings.items()]
    async_add_external_statistics(hass, metadata, rows)
    await async_wait_recording_done(hass)


async def _carried(hass: HomeAssistant, statistic_id: str) -> list[float]:
    """The sums carried on for a statistic (one row at most)."""
    query = text(
        "SELECT s.sum FROM statistics s JOIN statistics_meta m ON m.id = s.metadata_id "
        "WHERE m.statistic_id = :e AND s.start_ts = :carry"
    )
    params = {"e": statistic_id, "carry": CARRY_TS}
    return list(await database.async_read(hass, lambda s: s.execute(query, params).scalars().all()))


async def test_statistics_by_age_keeps_the_use_right(hass: HomeAssistant) -> None:
    """The first kept hour of a meter shows its use, not the whole total; Undo too."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    meter = "demo:meter"
    await _add_meter(hass, meter, {900: 0.5, 800: 1700.0, 400: 1751.8, 300: 1752.0, 10: 1752.5})
    with patch.object(usage, "async_energy_statistics", AsyncMock(return_value=set())):
        coordinator.statistics_age.set_limits(24, None)
        first = await coordinator.cleanup.async_clean(["statistics_age"])
        assert await _changes(hass, meter, 1000) == pytest.approx([51.8, 0.2, 0.5])
        coordinator.statistics_age.set_limits(12, None)
        plan = await coordinator.statistics_age.async_current()
        assert plan["rows"] == 1  # the total carried on is no hour
        second = await coordinator.cleanup.async_clean(["statistics_age"])
        assert await _changes(hass, meter, 1000) == pytest.approx([0.2, 0.5])
        assert await _carried(hass, meter) == [1751.8]

        # taking back the second run brings the first one's total back with the hour
        await coordinator.undo.async_undo(second["undo"]["id"])
        await async_wait_recording_done(hass)
        assert await _changes(hass, meter, 1000) == pytest.approx([51.8, 0.2, 0.5])
        assert await _carried(hass, meter) == [1700.0]
        await coordinator.undo.async_undo(first["undo"]["id"])
        await async_wait_recording_done(hass)
        assert await _changes(hass, meter, 1000) == pytest.approx([0.5, 1699.5, 51.8, 0.2, 0.5])
        assert await _carried(hass, meter) == []


async def test_the_night_puts_a_wrong_first_hour_right(hass: HomeAssistant) -> None:
    """Limits applied before 2.1.0 left a jump: it goes with the next hour that ages."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _add_meter(hass, "demo:meter", {366: 1752.0, 364: 1752.2, 10: 1752.5})
    await _add_meter(hass, "demo:gone", {366: 80.0})
    coordinator.store.data.stats_keep_months = 12
    coordinator.store.data.stats_limits_applied = [12, None]
    assert await _changes(hass, "demo:meter", 500) == pytest.approx([1752.0, 0.2, 0.3])
    with patch.object(usage, "async_energy_statistics", AsyncMock(return_value=set())):
        assert await coordinator.statistics_age.async_run() == 2
    assert await _changes(hass, "demo:meter", 500) == pytest.approx([0.2, 0.3])
    # nothing left: Home Assistant starts such a meter at 0 again
    assert await _carried(hass, "demo:gone") == []


async def test_a_run_cut_off_leaves_the_use_right(hass: HomeAssistant) -> None:
    """The oldest hours go first, and each step carries the total on."""
    await setup_entry(hass)
    await _add_meter(hass, "demo:meter", {500: 1700.0, 450: 1720.0, 400: 1751.8, 10: 1752.0})
    cutoff = time.time() - 365 * 86400
    [(_sid, metadata_id, rows, _first)] = await database.async_old_statistics(hass, cutoff)
    assert rows == 3

    def one_step() -> int:
        with session_scope(hass=hass) as session:
            return database.delete_statistics_chunk(session, [metadata_id], cutoff, 2)

    assert await get_instance(hass).async_add_executor_job(one_step) == 2
    assert await _changes(hass, "demo:meter", 600) == pytest.approx([31.8, 0.2])


async def _two_runs(hass: HomeAssistant, coordinator: Any, meter: str) -> tuple[str, str]:
    """The limit shortened twice; the undo files of both runs."""
    await _add_meter(hass, meter, {900: 0.5, 800: 1700.0, 400: 1751.8, 300: 1752.0, 10: 1752.5})
    runs = []
    for months in (24, 12):
        coordinator.statistics_age.set_limits(months, None)
        runs.append((await coordinator.cleanup.async_clean(["statistics_age"]))["undo"]["id"])
    assert await _carried(hass, meter) == [1751.8]
    return runs[0], runs[1]


@pytest.mark.parametrize("order", [(0, 1), (0, 1, 0), (1, 0, 1), (1, 1, 0)])
async def test_two_runs_taken_back_in_any_order(hass: HomeAssistant, order: tuple) -> None:
    """The total an undo file holds comes back only while the hours before it are gone."""
    coordinator = (await setup_entry(hass)).runtime_data
    with patch.object(usage, "async_energy_statistics", AsyncMock(return_value=set())):
        runs = await _two_runs(hass, coordinator, "demo:meter")
        for number in order:
            await coordinator.undo.async_undo(runs[number])
    await async_wait_recording_done(hass)
    assert await _changes(hass, "demo:meter", 1000) == pytest.approx([0.5, 1699.5, 51.8, 0.2, 0.5])
    assert await _carried(hass, "demo:meter") == []


async def test_a_total_carried_on_is_no_import(hass: HomeAssistant) -> None:
    """Its row must not make a meter look imported: that would keep it out of the cleanup."""
    await setup_entry(hass)
    meter = "sensor.meter"
    now = int(time.time()) // 3600 * 3600

    def rows(session: Any) -> None:
        session.execute(
            text(
                "INSERT INTO statistics_meta (statistic_id, source, unit_of_measurement, "
                "has_sum, mean_type) VALUES (:e, 'recorder', 'kWh', :yes, 0)"
            ),
            {"e": meter, "yes": True},
        )
        metadata_id = session.execute(
            text("SELECT id FROM statistics_meta WHERE statistic_id = :e"), {"e": meter}
        ).scalar()
        for days, total in ((900, 5.0), (400, 7.0), (10, 9.0)):
            start = now - days * 86400
            session.execute(
                text(
                    "INSERT INTO statistics (created_ts, metadata_id, start_ts, sum) "
                    "VALUES (:c, :m, :s, :t)"
                ),
                {"c": start + 3610, "m": metadata_id, "s": start, "t": total},
            )
        assert database.delete_statistics_chunk(session, [metadata_id], now - 500 * 86400, 10) == 1

    def job() -> None:
        with session_scope(hass=hass) as session:
            rows(session)

    await get_instance(hass).async_add_executor_job(job)
    assert await _carried(hass, meter) == [5.0]
    assert await database.async_imported_statistics(hass, [meter]) == set()
