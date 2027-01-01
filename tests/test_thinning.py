"""Tests for the nightly thinning of local backup copies."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.components.repairs import DOMAIN as REPAIRS_DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
import voluptuous as vol

from custom_components.storage_manager import backups as backup_mod
from custom_components.storage_manager import repairs
from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.store import ManagerData

from .conftest import setup_entry
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("prepared_hass")


def _backup(days_ago: int) -> dict:
    when = datetime(2026, 11, 13, 3, 0, tzinfo=UTC) - timedelta(days=days_ago)
    return {
        "backup_id": f"b{days_ago}",
        "name": f"Backup {days_ago}",
        "date": when.isoformat(),
        "local_agents": ["hassio.local"],
        "remote_agents": ["hassio.nas"],
        "local_size": 100,
    }


LISTING = {
    "backups": [_backup(d) for d in range(0, 30)],
    "local_total": 3000,
    "agent_errors": [],
    "small": {},
    "damaged": [],
}


async def test_rotation_off_thins_nothing(hass: HomeAssistant) -> None:
    """Without the rotation in the options the nightly run leaves every copy."""
    coordinator = (await setup_entry(hass)).runtime_data
    coordinator._cache["backups"] = LISTING
    clean = AsyncMock()
    with patch.object(coordinator.cleanup, "async_clean", clean):
        assert coordinator.thinning.due() == 0
        assert await coordinator.thinning.async_run() == 0
    clean.assert_not_awaited()


async def test_rotation_on_thins_and_logs_it_as_automatic(hass: HomeAssistant) -> None:
    """With the rotation on, the copies the plan drops go, and the activity says it ran on its own."""
    coordinator = (await setup_entry(hass, {"backup_rotation": True})).runtime_data
    coordinator._cache["backups"] = LISTING
    dropped = [
        p["backup_id"] for p in coordinator.findings.backup_plan() if p["action"] == "delete_local"
    ]
    assert coordinator.thinning.due() == len(dropped) > 0
    with (
        patch.object(backup_mod, "async_list", AsyncMock(return_value=LISTING)),
        patch.object(
            backup_mod, "async_apply_rotation", AsyncMock(return_value=(100 * len(dropped), []))
        ) as apply,
    ):
        freed = await coordinator.thinning.async_run()
    assert freed == 100 * len(dropped)
    gone = [p["backup_id"] for p in apply.call_args.args[1] if p["action"] == "delete_local"]
    assert gone == dropped
    last = coordinator.store.data.history[-1]
    assert last["details"]["targets"] == ["backups"]
    assert last["details"]["automatic"] is True


async def test_damaged_database_holds_the_thinning(hass: HomeAssistant) -> None:
    """A failed integrity check holds every backup: the nightly thinning does not even start."""
    coordinator = (await setup_entry(hass, {"backup_rotation": True})).runtime_data
    coordinator._cache["backups"] = LISTING
    coordinator.store.data.integrity = {"at": 0.0, "result": "corrupt", "details": []}
    clean = AsyncMock()
    with patch.object(coordinator.cleanup, "async_clean", clean):
        assert coordinator.thinning.due() == 0
        assert await coordinator.thinning.async_run() == 0
    clean.assert_not_awaited()


async def test_nightly_run_reports_the_thinning(hass: HomeAssistant) -> None:
    """The nightly event carries the bytes thinned; a failure is reported, the rest still runs."""
    coordinator = (await setup_entry(hass, {"backup_rotation": True})).runtime_data
    with (
        patch.object(coordinator.retention, "async_run_retention", AsyncMock(return_value=0)),
        patch.object(coordinator.statistics_age, "async_run", AsyncMock(return_value=0)),
        patch.object(coordinator.thinning, "async_run", AsyncMock(return_value=500)),
    ):
        summary = await coordinator.async_nightly("schedule")
    assert summary["backups_bytes"] == 500
    with (
        patch.object(coordinator.retention, "async_run_retention", AsyncMock(return_value=0)),
        patch.object(coordinator.statistics_age, "async_run", AsyncMock(return_value=0)),
        patch.object(coordinator.thinning, "async_run", AsyncMock(side_effect=RuntimeError("z"))),
    ):
        summary = await coordinator.async_nightly("schedule")
    assert summary["errors"] == ["backups: z"]
    assert summary["backups_bytes"] == 0


async def test_failed_copies_reach_the_nightly_errors(hass: HomeAssistant) -> None:
    """A copy that could not be deleted, or a stopped chain, is reported in the nightly event."""
    coordinator = (await setup_entry(hass, {"backup_rotation": True})).runtime_data
    coordinator._cache["backups"] = LISTING
    clean = AsyncMock(
        return_value={"results": {"backups": 0}, "errors": ["b3: busy"], "blocked": {"reason": "x"}}
    )
    errors: list[str] = []
    with patch.object(coordinator.cleanup, "async_clean", clean):
        assert await coordinator.thinning.async_run(errors) == 0
    assert errors == ["backups: b3: busy", "backups: blocked (x)"]


async def test_an_update_from_1x_with_the_rotation_on_waits_for_a_yes(hass: HomeAssistant) -> None:
    """1.x thinned only in a cleanup: after the update nothing goes at night until agreed.

    Before, the first night after the update deleted local copies, manual
    ones included, without anyone having agreed to a nightly deletion.
    """
    assert await async_setup_component(hass, REPAIRS_DOMAIN, {})
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Storage Manager",
        data={},
        options={"backup_before_delete": False, "backup_rotation": True},
        minor_version=1,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.minor_version == 2
    assert entry.options["nightly_thinning"] is False
    coordinator = entry.runtime_data
    coordinator._cache["backups"] = LISTING
    clean = AsyncMock()
    with patch.object(coordinator.cleanup, "async_clean", clean):
        assert coordinator.thinning.due() == 0
        assert await coordinator.thinning.async_run() == 0
    clean.assert_not_awaited()
    repairs.async_update_issues(hass, coordinator)
    assert ir.async_get(hass).async_get_issue(DOMAIN, "nightly_thinning") is not None
    assert coordinator.data["backups"]["thinning_paused"] is True

    flow = await repairs.async_create_fix_flow(hass, "nightly_thinning", None)
    flow.hass = hass
    form = await flow.async_step_init()
    assert form["type"] == "form"
    assert int(form["description_placeholders"]["count"]) > 0
    assert (await flow.async_step_init({}))["type"] == "create_entry"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.options["nightly_thinning"] is True
    coordinator = entry.runtime_data
    repairs.async_update_issues(hass, coordinator)
    assert ir.async_get(hass).async_get_issue(DOMAIN, "nightly_thinning") is None


async def test_saving_the_options_for_something_else_is_no_yes_to_thinning(
    hass: HomeAssistant,
) -> None:
    """After an update from 1.x only the repair issue (or switching it on) agrees.

    Before, any save of the options switched the nightly thinning on.
    """
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Storage Manager",
        data={},
        options={"backup_rotation": True},
        minor_version=1,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.options["nightly_thinning"] is False

    async def save(**changes) -> None:
        result = await hass.config_entries.options.async_init(entry.entry_id)
        values = {
            key.schema: entry.options.get(key.schema, key.default())
            for key in result["data_schema"].schema
            if key.default is not vol.UNDEFINED
        }
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {**values, **changes}
        )
        if result["type"] == "form":  # asked before it starts
            await hass.config_entries.options.async_configure(result["flow_id"], {})
        await hass.async_block_till_done(wait_background_tasks=True)

    await save(update_interval=30)
    assert entry.options["nightly_thinning"] is False  # still waiting for the yes
    await save(backup_rotation=False)
    await save(backup_rotation=True)  # switched on with the 2.0 text: the yes
    assert entry.options["nightly_thinning"] is True


async def test_an_update_from_1x_with_the_rotation_off_changes_nothing(hass: HomeAssistant) -> None:
    """Off stays off; switching it on in the 2.0 options is the yes."""
    entry = MockConfigEntry(
        domain=DOMAIN, title="Storage Manager", data={}, options={}, minor_version=1
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert "nightly_thinning" not in entry.options
    assert not entry.runtime_data.thinning.paused()


async def test_options_saved_by_1x_after_a_round_trip_wait_for_the_yes(
    hass: HomeAssistant,
) -> None:
    """Back to 1.9.1, options saved there, forward again: no thinning without a yes.

    The entry stays at minor version 2, so no migration runs; 1.x wrote its
    options without the key.
    """
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Storage Manager",
        data={},
        options={"backup_before_delete": False, "backup_rotation": True},
        minor_version=2,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data
    assert coordinator.thinning.paused() is True
    assert coordinator.thinning.due() == 0
    assert ir.async_get(hass).async_get_issue(DOMAIN, "nightly_thinning") is not None
    # saving the options for something else is no yes either
    result = await hass.config_entries.options.async_init(entry.entry_id)
    values = {
        key.schema: entry.options.get(key.schema, key.default())
        for key in result["data_schema"].schema
        if key.default is not vol.UNDEFINED
    }
    await hass.config_entries.options.async_configure(
        result["flow_id"], {**values, "update_interval": 30}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.options["nightly_thinning"] is False
    assert entry.runtime_data.thinning.paused() is True


async def test_switched_on_from_the_panel_after_a_preview(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """The preview counts without changing anything; the yes switches it on for every night."""
    entry = await setup_entry(hass, {"low_space_percent": 9})
    coordinator = entry.runtime_data
    here = {**_backup(29), "remote_agents": []}
    listing = {**LISTING, "backups": [*LISTING["backups"][:-1], here]}
    client = await hass_ws_client(hass)
    rule = {"keep_daily": 3, "keep_weekly": 0, "keep_monthly": 0}

    async def ask(command: str, **data) -> dict:
        return await _ws(client, {"type": f"{DOMAIN}/{command}", **data})

    with patch.object(backup_mod, "async_list", AsyncMock(return_value=listing)):
        coordinator._cache["backups"] = listing
        shown = (await ask("thinning_preview", **rule))["result"]
        # 30 minus the newest three and the one that is stored only here
        assert (shown["count"], shown["bytes"], shown["only_here"]) == (26, 2600, 0)
        assert shown["backups"][0]["name"] == "Backup 3"
        every = (await ask("thinning_preview", **rule, require_offsite=False))["result"]
        assert (every["count"], every["only_here"]) == (27, 1)
        assert coordinator.options["backup_rotation"] is False
        assert "keep_daily" not in entry.options
        for wrong in ({"keep_daily": 0}, {"keep_weekly": 53}, {"keep_monthly": "x"}):
            assert not (await ask("thinning_preview", **wrong))["success"], wrong

        set_to = (await ask("thinning_set", on=True, **rule))["result"]
        assert set_to["count"] == 26
        await hass.async_block_till_done()
        assert coordinator.options["backup_rotation"] is True
        assert coordinator.options["keep_daily"] == 3
        assert coordinator.options["low_space_percent"] == 9, "the other options stay"
        assert not coordinator.thinning.paused()
        assert coordinator.thinning.due() == 26

        await ask("thinning_set", on=False)
        await hass.async_block_till_done()
        assert coordinator.thinning.due() == 0
        assert coordinator.options["keep_daily"] == 3

        coordinator.store.data.integrity = {"result": "corrupt", "at": 0}
        held = (await ask("thinning_preview", **rule))["result"]
        assert (held["count"], held["held"]) == (0, True)


async def test_a_kept_backup_stays(hass: HomeAssistant, hass_ws_client) -> None:
    """Whatever the plan says, across a restart, until the person lets it go again."""
    coordinator = (await setup_entry(hass, {"backup_rotation": True})).runtime_data
    client = await hass_ws_client(hass)

    async def keep(backup_id: str, on: bool) -> dict[str, Any]:
        return await _ws(
            client, {"type": f"{DOMAIN}/keep_backup", "backup_id": backup_id, "keep": on}
        )

    deleted: list[str] = []

    async def delete(backup_id: str, *, agent_ids: list[str]) -> dict[str, Any]:
        deleted.append(backup_id)
        return {}

    manager = SimpleNamespace(async_delete_backup=delete)
    with (
        patch.object(backup_mod, "async_list", AsyncMock(return_value=LISTING)),
        patch.object(backup_mod, "backup_manager", return_value=manager),
    ):
        coordinator.invalidate("backups")
        await coordinator.async_refresh()
        before = {p["backup_id"]: p for p in coordinator.findings.backup_plan()}
        going = [i for i, p in before.items() if p["action"] == "delete_local"]
        first, second = going[0], going[-1]
        due = coordinator.data["backups"]["deletable_count"]
        answer = (await keep(first, True))["result"]
        assert answer["summary"]["deletable_count"] == due - 1
        plan = {p["backup_id"]: p for p in answer["plan"]}
        assert (plan[first]["action"], plan[first]["reason"]) == ("keep", "kept")
        assert plan[first]["goes_unkept"] is True
        # it changes nothing for the others
        assert {i: p for i, p in plan.items() if i != first} == {
            i: p for i, p in before.items() if i != first
        }
        stays = next(i for i, p in before.items() if p["reason"] == "newest")
        plan = {p["backup_id"]: p for p in (await keep(stays, True))["result"]["plan"]}
        assert plan[stays]["goes_unkept"] is False
        saved = ManagerData.from_dict(coordinator.store.data.as_dict())
        assert saved.kept_backups == sorted([first, stays])

        # one that is gone cannot be kept
        assert not (await keep("nowhere", True))["success"]
        with pytest.raises(HomeAssistantError, match="backup_gone"):
            await coordinator.thinning.async_keep("nowhere", True)
        assert not coordinator.store.data.is_backup_kept("nowhere")

        # kept while the deletion runs already: asked again before each one
        real = coordinator.findings.backup_plan

        def planned(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
            made = real(*args, **kwargs)
            coordinator.store.data.kept_backups = sorted([first, second])
            return made

        with patch.object(coordinator.findings, "backup_plan", planned):
            await coordinator.cleanup.async_clean(["backups"])
        assert set(deleted) == set(going) - {first, second}

        deleted.clear()
        await keep(first, False)
        await coordinator.cleanup.async_clean(["backups"])
        assert first in deleted
        assert second not in deleted


async def test_a_backup_kept_while_the_deletion_runs_stays(hass: HomeAssistant) -> None:
    """Asked right before each one, not only when the plan is made."""
    coordinator = (await setup_entry(hass, {"backup_rotation": True})).runtime_data
    deleted: list[str] = []

    async def delete(backup_id: str, *, agent_ids: list[str]) -> dict[str, Any]:
        deleted.append(backup_id)
        coordinator.store.data.kept_backups = sorted(p["backup_id"] for p in going)
        return {}

    with (
        patch.object(backup_mod, "async_list", AsyncMock(return_value=LISTING)),
        patch.object(
            backup_mod,
            "backup_manager",
            return_value=SimpleNamespace(async_delete_backup=delete),
        ),
    ):
        coordinator.invalidate("backups")
        await coordinator.async_refresh()
        going = [p for p in coordinator.findings.backup_plan() if p["action"] == "delete_local"]
        assert len(going) > 2
        await coordinator.cleanup.async_clean(["backups"])
    assert len(deleted) == 1


async def test_a_kept_backup_is_saved_at_once(hass: HomeAssistant, hass_storage: Any) -> None:
    """A power cut right after the click must not cost it."""
    coordinator = (await setup_entry(hass)).runtime_data
    with patch.object(backup_mod, "async_list", AsyncMock(return_value=LISTING)):
        backup_id = LISTING["backups"][3]["backup_id"]
        await coordinator.thinning.async_keep(backup_id, True)
    stored = [v["data"].get("kept_backups") for k, v in hass_storage.items() if DOMAIN in k]
    assert [backup_id] in stored


async def test_the_options_say_what_goes_before_it_starts(hass: HomeAssistant) -> None:
    """Switching the thinning on or taking more copies is asked with the count; else not."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    counts = {7: 3, 5: 4}

    def preview(options: dict[str, Any]) -> dict[str, Any]:
        count = counts[int(options.get("keep_daily", coordinator.options["keep_daily"]))]
        gone = [{"name": f"b{n}", "date": f"2026-01-0{n + 1}"} for n in range(count)]
        return {"count": count, "bytes": count * 1024**3, "only_here": 1, "backups": gone}

    async def save(**changes: Any) -> dict[str, Any]:
        opened = await hass.config_entries.options.async_init(entry.entry_id)
        values = {
            key.schema: entry.options.get(key.schema, key.default())
            for key in opened["data_schema"].schema
            if key.default is not vol.UNDEFINED
        }
        with (
            patch.object(entry.runtime_data.thinning, "preview", preview),
            patch.object(entry.runtime_data, "cached_value", return_value=known),
        ):
            return await hass.config_entries.options.async_configure(
                opened["flow_id"], {**values, "keep_daily": 7, **changes}
            )

    known: Any = {"backups": []}
    asked = await save(backup_rotation=True)
    assert asked["step_id"] == "thinning"
    shown = asked["description_placeholders"]
    assert (shown["count"], shown["size"], shown["only_here"]) == ("3", "3.0 GB", "1")
    assert entry.runtime_data is coordinator and not entry.options.get("backup_rotation")
    # not read yet: said, not taken for nothing
    known = None
    asked = await save(backup_rotation=True)
    assert asked["description_placeholders"]["count"] == "?"
    await hass.config_entries.options.async_configure(asked["flow_id"], {})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.options["nightly_thinning"] is True

    known = {"backups": []}
    assert (await save(update_interval=30))["type"] == "create_entry"
    await hass.async_block_till_done(wait_background_tasks=True)
    asked = await save(keep_daily=5)
    assert asked["description_placeholders"]["count"] == "4"
    assert entry.options["keep_daily"] == 7
    # not read yet: asked whenever fewer copies may stay, not for more
    known = None
    assert (await save(keep_daily=5))["step_id"] == "thinning"
    assert (await save(require_offsite=False))["step_id"] == "thinning"
    assert (await save(update_interval=20))["type"] == "create_entry"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert (await save(backup_rotation=False))["type"] == "create_entry"


async def test_an_old_question_about_the_thinning_saves_nothing(hass: HomeAssistant) -> None:
    """Options changed in the panel meanwhile stay; other backups by now are asked again."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    count = 3

    def preview(options: dict[str, Any]) -> dict[str, Any]:
        return {"count": count, "bytes": 0, "only_here": 0, "backups": []}

    async def ask() -> dict[str, Any]:
        opened = await hass.config_entries.options.async_init(entry.entry_id)
        values = {
            key.schema: entry.options.get(key.schema, key.default())
            for key in opened["data_schema"].schema
            if key.default is not vol.UNDEFINED
        }
        return await hass.config_entries.options.async_configure(
            opened["flow_id"], {**values, "backup_rotation": True}
        )

    async def confirm(asked: dict[str, Any]) -> dict[str, Any]:
        return await hass.config_entries.options.async_configure(asked["flow_id"], {})

    with (
        patch.object(coordinator.thinning, "preview", preview),
        patch.object(coordinator, "cached_value", return_value={"backups": []}),
    ):
        asked = await ask()
        count = 4
        again = await confirm(asked)
        assert (again["step_id"], again["description_placeholders"]["count"]) == ("thinning", "4")
        assert not entry.options.get("backup_rotation")
        await coordinator.thinning.async_configure(False, {"keep_daily": 20})
        stale = await confirm(again)
        assert (stale["step_id"], stale["errors"]) == ("init", {"base": "options_changed"})
    assert entry.options["backup_rotation"] is False
    assert entry.options["keep_daily"] == 20
