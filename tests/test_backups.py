"""Backups: listing and rotation."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.storage_manager import (
    backups,
)
from custom_components.storage_manager import (
    backups as backup_mod,
)
from custom_components.storage_manager import database as database_mod
from custom_components.storage_manager import safety as safety_mod
from custom_components.storage_manager.const import DOMAIN

from .conftest import setup_entry


@dataclass
class _Status:
    size: int


@dataclass
class _Backup:
    backup_id: str
    name: str
    date: str
    agents: dict
    with_automatic_settings: bool | None = True


@dataclass
class FakeManager:
    """Minimal stand-in for homeassistant.components.backup.BackupManager."""

    items: dict = field(default_factory=dict)
    errors: dict = field(default_factory=dict)
    delete_errors: dict = field(default_factory=dict)
    local_backup_agents: dict = field(default_factory=dict)
    deleted: list = field(default_factory=list)

    async def async_get_backups(self):
        return self.items, self.errors

    async def async_delete_backup(self, backup_id, *, agent_ids=None):
        self.deleted.append((backup_id, agent_ids))
        return self.delete_errors.get(backup_id, {})


def _make(n: int, remote: bool = True) -> FakeManager:
    now = datetime(2026, 11, 13, 3, 0, tzinfo=UTC)
    items = {}
    for i in range(n):
        agents = {"hassio.local": _Status(100)}
        if remote:
            agents["hassio.nas"] = _Status(100)
        items[f"b{i}"] = _Backup(
            f"b{i}", f"Backup {i}", (now - timedelta(days=i)).isoformat(), agents
        )
    return FakeManager(items=items)


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, title="Storage Manager", data={}, options={"backup_before_delete": False}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    # the first analysis starts in the background; let it finish
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


def _backup(days_ago: int, remote: bool = True) -> dict:
    when = datetime(2026, 11, 13, 3, 0, tzinfo=UTC) - timedelta(days=days_ago)
    return {
        "backup_id": f"b{days_ago}",
        "name": f"Backup {days_ago}",
        "date": when.isoformat(),
        "local_agents": ["hassio.local"],
        "remote_agents": ["hassio.nas"] if remote else [],
        "local_size": 100,
    }


async def test_list_without_backup_integration(hass: HomeAssistant) -> None:
    """No backup integration -> None."""
    assert await backups.async_list(hass) is None


async def test_list_and_rotate(hass: HomeAssistant) -> None:
    """Local/remote split, totals, rotation deletes only local copies."""
    manager = _make(40)
    manager.errors = {"cloud.cloud": RuntimeError("offline")}
    with (
        patch.object(backups, "backup_manager", return_value=manager),
        patch.object(backups.database, "sqlite_path", return_value=None),  # no recorder here
    ):
        # as Home Assistant marks the one before an app update
        manager.items["b1"].extra_metadata = {"supervisor.addon_update": "core_ssh"}
        listed = await backups.async_list(hass)
        assert [b["backup_id"] for b in listed["backups"] if b["app_update"]] == ["b1"]
        assert listed["local_total"] == 4000
        assert listed["agent_errors"] == ["cloud.cloud"]
        assert listed["backups"][0]["backup_id"] == "b0"
        plan = backups.plan_rotation(
            listed["backups"], keep_daily=3, keep_weekly=1, keep_monthly=1, require_offsite=True
        )
        manager.delete_errors = {"b39": {"hassio.local": RuntimeError("busy")}}
        freed, errors = await backups.async_apply_rotation(hass, plan)
    to_delete = [p for p in plan if p["action"] == "delete_local"]
    assert freed == (len(to_delete) - 1) * 100
    assert len(errors) == 1 and "busy" in errors[0]
    assert all(agent_ids == ["hassio.local"] for _, agent_ids in manager.deleted)


async def test_apply_without_manager(hass: HomeAssistant) -> None:
    """Without the backup integration nothing happens."""
    freed, errors = await backups.async_apply_rotation(hass, [{"action": "delete_local"}])
    assert freed == 0
    assert errors


def test_plan_handles_bad_dates_and_empty() -> None:
    """Unparseable dates are kept, empty lists give an empty plan."""
    assert (
        backups.plan_rotation(
            [], keep_daily=1, keep_weekly=1, keep_monthly=1, require_offsite=False
        )
        == []
    )
    items = [
        {
            "backup_id": "x",
            "name": "x",
            "date": "2026-11-13T03:00:00+00:00",
            "local_agents": ["backup.local"],
            "remote_agents": [],
            "local_size": 1,
        },
        {
            "backup_id": "y",
            "name": "y",
            "date": "0000-garbage",
            "local_agents": ["backup.local"],
            "remote_agents": [],
            "local_size": 1,
        },
    ]
    plan = backups.plan_rotation(
        items, keep_daily=1, keep_weekly=0, keep_monthly=0, require_offsite=False
    )
    reasons = {p["backup_id"]: p["reason"] for p in plan}
    assert reasons["y"] == "unknown_date"


def test_local_agent_ids_include_manager_agents() -> None:
    """Agents registered as local by the manager count as local."""
    manager = FakeManager(local_backup_agents={"custom.local": object()})
    assert "custom.local" in backups.local_agent_ids(manager)


@pytest.mark.usefixtures("prepared_hass")
async def test_backup_integration(hass: HomeAssistant, hass_ws_client) -> None:
    """With the backup integration loaded the local agent is listed."""
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "backup", {})
    await hass.async_block_till_done()
    entry = await _setup(hass)
    data = entry.runtime_data.data
    assert data["backups"]["available"] is True
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/backups"})
    msg = await client.receive_json()
    assert msg["success"], msg
    assert msg["result"]["plan"] == []


@pytest.mark.usefixtures("prepared_hass")
async def test_safe_targets_respect_rotation_option(hass: HomeAssistant) -> None:
    """Backups are only part of the safe cleanup when rotation is enabled."""
    entry = await _setup(hass)
    assert entry.runtime_data.safety.safe_targets() == ["files"]
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "backup_rotation": True}
    )
    await hass.async_block_till_done()
    assert entry.runtime_data.safety.safe_targets() == ["backups", "files"]


def test_rotation_keeps_schedule() -> None:
    """GFS keeps daily/weekly/monthly and deletes the rest."""
    items = [_backup(d) for d in range(0, 120)]
    plan = backups.plan_rotation(
        items, keep_daily=7, keep_weekly=4, keep_monthly=3, require_offsite=True
    )
    kept = [p for p in plan if p["action"] == "keep"]
    deleted = [p for p in plan if p["action"] == "delete_local"]
    assert plan[0]["reason"] == "newest"
    assert 7 <= len(kept) <= 7 + 4 + 3
    assert len(deleted) == 120 - len(kept)
    assert all(p["remote_agents"] for p in deleted)


def test_partial_backups_never_take_the_day_of_a_full_one() -> None:
    """A full backup at night and an add-on update backup later each day: the full ones stay.

    Before, the newest backup of the day (the partial one) took the daily
    slot, and every full local backup was rotated out.
    """
    items = []
    for day in range(9):
        night = datetime(2026, 11, 13, 4, 45, tzinfo=UTC) - timedelta(days=day)
        for name, when, full in (
            ("full", night, True),
            ("part", night + timedelta(hours=5), False),
        ):
            items.append(
                {
                    "backup_id": f"{name}{day}",
                    "name": f"{name} {day}",
                    "date": when.isoformat(),
                    "local_agents": ["hassio.local"],
                    "remote_agents": ["hassio.nas"],
                    "local_size": 100,
                    "full": full,
                }
            )
    plan = backups.plan_rotation(
        items, keep_daily=7, keep_weekly=0, keep_monthly=0, require_offsite=False
    )
    action = {p["backup_id"]: p["action"] for p in plan}
    assert [action[f"full{d}"] for d in range(7)] == ["keep"] * 7
    assert [action[f"part{d}"] for d in range(7)] == ["keep"] * 7
    assert action["full8"] == action["part8"] == "delete_local"


def test_backups_sort_by_the_moment_not_the_text() -> None:
    """Across a daylight saving change the offsets differ: 02:20+01:00 is newer than 02:45+02:00."""
    older = {**_backup(0), "backup_id": "older", "date": "2026-10-25T02:45:00+02:00"}
    newer = {**_backup(0), "backup_id": "newer", "date": "2026-10-25T02:20:00+01:00"}
    plan = backups.plan_rotation(
        [older, newer], keep_daily=0, keep_weekly=0, keep_monthly=0, require_offsite=False
    )
    reasons = {p["backup_id"]: p["reason"] for p in plan}
    assert reasons == {"newer": "newest", "older": "rotated"}


def test_rotation_requires_offsite() -> None:
    """Without a remote copy nothing is deleted."""
    items = [_backup(d, remote=False) for d in range(0, 30)]
    plan = backups.plan_rotation(
        items, keep_daily=3, keep_weekly=0, keep_monthly=0, require_offsite=True
    )
    assert not [p for p in plan if p["action"] == "delete_local"]
    assert any(p["reason"] == "only_local" for p in plan)


@pytest.mark.usefixtures("prepared_hass")
async def test_rotation_uses_a_fresh_list(hass: HomeAssistant) -> None:
    """The rotation reads the backups again and stops when a location fails."""
    entry = await setup_entry(hass, {"backup_rotation": True})
    coordinator = entry.runtime_data
    item = {
        "backup_id": "b1",
        "name": "Old",
        "date": "2026-01-01T00:00:00+00:00",
        "automatic": True,
        "local_agents": ["backup.local"],
        "remote_agents": [],
        "local_size": 100,
        "size": 100,
    }
    failing = {
        "backups": [item],
        "local_total": 100,
        "agent_errors": ["cloud"],
        "small": {},
        "damaged": [],
    }
    with (
        patch.object(backup_mod, "async_list", AsyncMock(return_value=failing)) as listing,
        patch.object(backup_mod, "async_apply_rotation", AsyncMock()) as apply,
    ):
        result = await coordinator.cleanup.async_clean(["backups"])
    listing.assert_awaited()
    apply.assert_not_awaited()
    assert any("not every backup location" in e for e in result["errors"])

    fine = {**failing, "agent_errors": []}
    with (
        patch.object(backup_mod, "async_list", AsyncMock(return_value=fine)),
        patch.object(backup_mod, "plan_rotation", return_value=[]) as plan,
        patch.object(backup_mod, "async_apply_rotation", AsyncMock(return_value=(0, []))),
    ):
        await coordinator.cleanup.async_clean(["backups"])
    assert plan.call_args.args[0] == [item]


def test_rotation_holds_everything_while_the_database_is_damaged() -> None:
    """An older backup may hold the last healthy database: nothing is rotated."""
    items = [_backup(d) for d in range(0, 30)]
    plan = backups.plan_rotation(
        items, keep_daily=3, keep_weekly=0, keep_monthly=0, require_offsite=True, hold="db_damaged"
    )
    assert not [p for p in plan if p["action"] == "delete_local"]
    assert {p["reason"] for p in plan[1:]} <= {"daily", "db_damaged"}
    assert any(p["reason"] == "db_damaged" for p in plan)


@pytest.mark.usefixtures("prepared_hass")
async def test_damaged_database_keeps_every_backup(hass: HomeAssistant) -> None:
    """With a failed integrity check the plan, the preview and the cleanup keep all copies."""
    entry = await setup_entry(hass, {"backup_rotation": True})
    coordinator = entry.runtime_data
    listing = {
        "backups": [_backup(d) for d in range(0, 30)],
        "local_total": 0,
        "agent_errors": [],
        "small": {},
        "damaged": [],
    }
    assert any(p["action"] == "delete_local" for p in coordinator.findings.backup_plan(listing))
    coordinator.store.data.integrity = {"at": 0.0, "result": "corrupt", "details": ["page 3"]}
    assert not any(p["action"] == "delete_local" for p in coordinator.findings.backup_plan(listing))
    with (
        patch.object(backup_mod, "async_list", AsyncMock(return_value=listing)),
        patch.object(backup_mod, "async_apply_rotation", AsyncMock(return_value=(0, []))) as apply,
    ):
        await coordinator.cleanup.async_clean(["backups"])
    assert all(p["action"] == "keep" for p in apply.call_args.args[1])


@pytest.mark.usefixtures("prepared_hass")
async def test_damage_found_in_the_same_cleanup_keeps_every_backup(
    hass: HomeAssistant,
) -> None:
    """The integrity check runs before the backups are thinned, not after.

    Before, a cleanup of backups and history thinned first and found the
    damage only in the safety chain: the older copies were already gone.
    """
    entry = await setup_entry(hass, {"backup_rotation": True})
    coordinator = entry.runtime_data
    listing = {
        "backups": [_backup(d) for d in range(0, 30)],
        "local_total": 0,
        "agent_errors": [],
        "small": {},
        "damaged": [],
    }
    coordinator.store.data.integrity = None  # never checked
    damaged = {"result": "corrupt", "details": ["page 3"]}
    with (
        patch.object(database_mod, "sqlite_path", return_value=Path(hass.config.path("db"))),
        patch.object(safety_mod, "integrity_check", return_value=damaged),
        patch.object(backup_mod, "async_list", AsyncMock(return_value=listing)),
        patch.object(backup_mod, "async_apply_rotation", AsyncMock(return_value=(0, []))) as apply,
    ):
        await coordinator.cleanup.async_clean(["backups"])
    assert all(p["action"] == "keep" for p in apply.call_args.args[1])


def test_rotation_keeps_a_backup_made_before_a_recent_change() -> None:
    """A full backup made before a change may be the only way back: it stays."""
    items = [_backup(d) for d in range(0, 30)]
    plan = backups.plan_rotation(
        items,
        keep_daily=3,
        keep_weekly=0,
        keep_monthly=0,
        require_offsite=False,
        recent=frozenset({items[20]["name"]}),
    )
    held = next(p for p in plan if p["backup_id"] == items[20]["backup_id"])
    assert held["action"] == "keep"
    assert held["reason"] == "before_change"
    assert any(p["action"] == "delete_local" for p in plan)


@pytest.mark.usefixtures("prepared_hass")
async def test_plan_holds_backups_the_recent_activity_names(hass: HomeAssistant) -> None:
    """Backups named by a change within the Undo window stay; older entries do not hold."""
    entry = await setup_entry(hass, {"backup_rotation": True})
    coordinator = entry.runtime_data
    items = [_backup(d) for d in range(0, 30)]
    listing = {"backups": items, "local_total": 0, "agent_errors": [], "small": {}, "damaged": []}
    coordinator.store.log("cleanup", 1, {"backup": items[25]["name"]})
    coordinator.store.data.change_backups[items[26]["name"]] = 1_000_000.0  # long ago
    # the history rolls over (nightly runs log several entries a night): the hold stays
    for _ in range(60):
        coordinator.store.log("retention_run", 0, {"entities": 1})
    plan = {p["backup_id"]: p for p in coordinator.findings.backup_plan(listing)}
    assert plan[items[25]["backup_id"]]["reason"] == "before_change"
    assert plan[items[26]["backup_id"]]["action"] == "delete_local"


@pytest.mark.usefixtures("prepared_hass")
async def test_only_local_counts_every_copy_without_another_location(hass: HomeAssistant) -> None:
    """Also copies kept for another reason (the newest, a daily one): the backup page
    warns about them when "Only delete if stored elsewhere" is off."""
    entry = await _setup(hass)
    coordinator = entry.runtime_data
    plan = [
        {
            "backup_id": "a",
            "local_size": 1,
            "action": "keep",
            "reason": "newest",
            "remote_agents": [],
        },
        {
            "backup_id": "b",
            "local_size": 1,
            "action": "delete_local",
            "reason": "rotated",
            "remote_agents": [],
        },
        {
            "backup_id": "c",
            "local_size": 1,
            "action": "keep",
            "reason": "daily",
            "remote_agents": ["x"],
        },
    ]
    with patch.object(coordinator.findings, "backup_plan", return_value=plan):
        await coordinator.async_refresh()
    assert coordinator.data["backups"]["only_local_count"] == 2
