"""Attribute rows no state uses: what goes, what stays, and the recorder afterwards."""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.recorder import get_instance, session_scope
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from sqlalchemy import text
from sqlalchemy.orm.exc import StaleDataError

from custom_components.storage_manager import (
    cleanup,
    database,
    recorder_tasks,
    safety,
    unused_attributes,
)
from custom_components.storage_manager.targets import needs_backup

from .conftest import setup_entry
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("prepared_hass")

Q_LOOSE = (
    "SELECT COUNT(*) FROM state_attributes sa WHERE NOT EXISTS "
    "(SELECT 1 FROM states s WHERE s.attributes_id = sa.attributes_id)"
)
Q_ROWS = "SELECT COUNT(*) FROM state_attributes"
# states whose attribute row is gone: their attributes would be lost
Q_BROKEN = (
    "SELECT COUNT(*) FROM states s WHERE s.attributes_id IS NOT NULL AND NOT EXISTS "
    "(SELECT 1 FROM state_attributes sa WHERE sa.attributes_id = s.attributes_id)"
)


async def _one(hass: HomeAssistant, sql: str, **params: Any) -> int:
    return int(await database.async_read(hass, lambda s: s.execute(text(sql), params).scalar_one()))


async def _insert_loose(hass: HomeAssistant, count: int, length: int = 100) -> None:
    """Attribute rows as an external tool leaves them: without a state."""

    def _insert() -> None:
        with session_scope(hass=hass) as session:
            session.execute(
                text("INSERT INTO state_attributes (hash, shared_attrs) VALUES (:h, :a)"),
                [
                    {"h": 900000 + i, "a": f'{{"loose":{i},"x":"' + "z" * length + '"}'}
                    for i in range(count)
                ],
            )

    await get_instance(hass).async_add_executor_job(_insert)


async def _drop_states(hass: HomeAssistant, entity_id: str) -> None:
    """Delete an entity's states with SQL, as an external tool does it."""

    def _delete() -> None:
        with session_scope(hass=hass) as session:
            where = "metadata_id IN (SELECT metadata_id FROM states_meta WHERE entity_id = :e)"
            session.execute(
                text(f"UPDATE states SET old_state_id = NULL WHERE {where}"),  # noqa: S608
                {"e": entity_id},
            )
            session.execute(text(f"DELETE FROM states WHERE {where}"), {"e": entity_id})  # noqa: S608

    await get_instance(hass).async_add_executor_job(_delete)


async def _record(hass: HomeAssistant) -> None:
    for i in range(6):
        hass.states.async_set("sensor.kept", str(i), {"step": i})
    hass.states.async_set("sensor.twin", "1", {"step": 3})
    await async_wait_recording_done(hass)


async def test_home_assistant_keeps_them(hass: HomeAssistant) -> None:
    """The reason for this module: a purge of Home Assistant leaves such rows.

    When this fails, Home Assistant cleans them up itself: revisit the texts
    that say it does not.
    """
    await setup_entry(hass)
    await _record(hass)
    await _insert_loose(hass, 3)
    await hass.services.async_call("recorder", "purge", {"keep_days": 0}, blocking=True)
    await async_wait_recording_done(hass)
    await async_wait_recording_done(hass)
    assert await _one(hass, Q_LOOSE) == 3


@pytest.mark.parametrize("chunk", [1, 4, 4000])
async def test_only_unused_rows_go(hass: HomeAssistant, chunk: int) -> None:
    """All rows without a state go, in chunks and across gaps; every used one stays."""
    await setup_entry(hass)
    await _insert_loose(hass, 5)
    await _record(hass)
    await _insert_loose(hass, 5)
    before = await _one(hass, Q_ROWS)
    # the test instance's own rows count too: whatever has no state goes
    loose = await _one(hass, Q_LOOSE)
    assert loose >= 10
    seen: list[tuple[int, float]] = []
    done = await unused_attributes.async_delete_unused(
        hass, chunk=chunk, on_chunk=lambda total, share: seen.append((total["rows"], share))
    )
    assert done["rows"] == loose
    assert done["length"] > loose * 50
    assert await _one(hass, Q_LOOSE) == 0
    assert await _one(hass, Q_BROKEN) == 0
    assert await _one(hass, Q_ROWS) == before - loose
    assert seen == sorted(seen)
    assert all(0 < share <= 1 for _, share in seen)
    assert seen[-1] == (loose, 1.0)
    assert len(seen) == -(-before // chunk)


async def test_nothing_to_delete(hass: HomeAssistant) -> None:
    """An empty table and one with only used rows."""
    await setup_entry(hass)
    await _record(hass)
    await unused_attributes.async_delete_unused(hass)
    assert await unused_attributes.async_delete_unused(hass) == {"rows": 0, "length": 0}

    def _empty() -> None:
        with session_scope(hass=hass) as session:
            session.execute(text("UPDATE states SET attributes_id = NULL"))
            session.execute(text("DELETE FROM state_attributes"))

    await get_instance(hass).async_add_executor_job(_empty)
    assert await unused_attributes.async_delete_unused(hass) == {"rows": 0, "length": 0}


async def test_the_same_attributes_are_written_again(hass: HomeAssistant, caplog) -> None:
    """The recorder has them in its cache: the next state gets a new row, not a gone one."""
    await setup_entry(hass)
    await _record(hass)
    attributes = {"unit": "W", "only": "here"}
    hass.states.async_set("sensor.gone", "1", attributes)
    await async_wait_recording_done(hass)
    await _drop_states(hass, "sensor.gone")
    assert await _one(hass, Q_LOOSE) >= 1
    await unused_attributes.async_delete_unused(hass)
    assert await _one(hass, Q_LOOSE) == 0

    caplog.set_level(logging.ERROR)
    hass.states.async_set("sensor.later", "2", attributes)
    await async_wait_recording_done(hass)
    assert await _one(hass, Q_BROKEN) == 0
    assert (
        await _one(
            hass,
            "SELECT COUNT(*) FROM states s JOIN states_meta m ON m.metadata_id = s.metadata_id "
            "JOIN state_attributes sa ON sa.attributes_id = s.attributes_id "
            "WHERE m.entity_id = :e AND sa.shared_attrs LIKE :a",
            e="sensor.later",
            a="%here%",
        )
        == 1
    )
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


async def test_a_state_not_committed_yet_keeps_its_row(hass: HomeAssistant) -> None:
    """A state the recorder holds uncommitted points at a cached row: it stays."""
    await setup_entry(hass)
    await _record(hass)
    attributes = {"unit": "W", "only": "here"}
    hass.states.async_set("sensor.gone", "1", attributes)
    await async_wait_recording_done(hass)
    await _drop_states(hass, "sensor.gone")
    instance = get_instance(hass)
    with patch.object(instance, "commit_interval", 3600):
        # written, not waited for: only the recorder knows of it
        hass.states.async_set("sensor.pending", "1", attributes)
        await unused_attributes.async_delete_unused(hass)
    await async_wait_recording_done(hass)
    assert await _one(hass, Q_BROKEN) == 0
    assert (
        await _one(hass, "SELECT COUNT(*) FROM state_attributes WHERE shared_attrs LIKE '%here%'")
        == 1
    )


def test_evict_fallbacks() -> None:
    """No manager, nothing to evict, or an old recorder without evict_purged."""
    unused_attributes.evict(SimpleNamespace(), {1})
    manager = MagicMock()
    unused_attributes.evict(SimpleNamespace(state_attributes_manager=manager), set())
    manager.evict_purged.assert_not_called()
    manager.evict_purged.side_effect = AttributeError
    unused_attributes.evict(SimpleNamespace(state_attributes_manager=manager), {1, 2})
    manager.reset.assert_called_once()


async def test_cleanup_with_preview(hass: HomeAssistant, hass_ws_client) -> None:
    """The preview deletes nothing, the run needs no backup, the numbers are right after."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    await _record(hass)
    await _insert_loose(hass, 40)
    analysis = await coordinator.async_run_analysis()
    totals = analysis["totals"]
    assert totals["loose_attribute_rows"] >= 40
    # enough to be worth a recommendation, on every database engine
    totals["loose_attribute_bytes"] = 1024**2
    await coordinator.async_refresh()
    data = coordinator.data
    assert data["reclaimable"]["unused_attributes"] == totals["loose_attribute_bytes"]
    assert data["reclaimable"]["total"] >= totals["loose_attribute_bytes"]
    assert data["database"]["unused_attribute_rows"] == totals["loose_attribute_rows"]
    rec = next(r for r in coordinator.advice.recommendations() if r["id"] == "unused_attributes")
    assert rec["targets"] == ["unused_attributes"]
    assert rec["count"] == totals["loose_attribute_rows"]

    client = await hass_ws_client(hass)
    msg = await _ws(client, {"type": "storage_manager/preview", "targets": ["unused_attributes"]})
    preview = msg["result"]
    assert preview["unused_attributes"] == {
        "bytes": totals["loose_attribute_bytes"],
        "rows": totals["loose_attribute_rows"],
    }
    assert preview["safety"]["backup"]["action"] == "not_needed"
    # their size counts for the free space the run needs
    with patch.object(
        coordinator.safety, "async_safety_plan", wraps=coordinator.safety.async_safety_plan
    ) as plan:
        await coordinator.cleanup.async_preview(["unused_attributes"])
    assert plan.await_args.kwargs["delete_bytes"] == 1024**2
    assert await _one(hass, Q_LOOSE) >= 40

    expected = totals["loose_attribute_rows"]
    msg = await _ws(
        client,
        {
            "type": "storage_manager/clean",
            "targets": ["unused_attributes"],
            "plan_id": preview["plan_id"],
        },
    )
    result = msg["result"]
    assert result["blocked"] is None
    assert result["errors"] == []
    assert result["undo"] is None
    assert result["backup"] is None
    log = coordinator.store.data.history[-1]
    assert log["details"]["deleted"] == {"unused_attribute_rows": expected}
    assert result["results"]["unused_attributes"] == pytest.approx(
        preview["unused_attributes"]["bytes"], abs=expected
    )
    assert await _one(hass, Q_LOOSE) == 0
    assert await _one(hass, Q_BROKEN) == 0
    # no second offer until the next analysis measures it
    assert coordinator.store.data.analysis["totals"]["loose_attribute_rows"] == 0
    assert coordinator.data["reclaimable"]["unused_attributes"] == 0


async def test_small_leftovers_are_not_recommended(hass: HomeAssistant) -> None:
    """Below 1 MB the count is there, without a recommendation."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _record(hass)
    await _insert_loose(hass, 2)
    await coordinator.async_run_analysis()
    await coordinator.async_refresh()
    assert coordinator.data["database"]["unused_attribute_rows"] >= 2
    assert not [r for r in coordinator.advice.recommendations() if r["id"] == "unused_attributes"]


async def test_action_without_an_analysis(hass: HomeAssistant) -> None:
    """The action works before any analysis and counts what it deleted."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.store.data.analysis = None
    await _insert_loose(hass, 3)
    result = await coordinator.cleanup.async_clean(["unused_attributes"])
    log = coordinator.store.data.history[-1]
    assert log["details"]["deleted"]["unused_attribute_rows"] >= 3
    assert result["results"]["unused_attributes"] >= 300
    assert await _one(hass, Q_LOOSE) == 0


async def test_with_other_targets_undo_still_works(hass: HomeAssistant) -> None:
    """In one run with history, the undo file is written and brings the history back."""
    entry = await setup_entry(hass, {"targeted_backup": True})
    coordinator = entry.runtime_data
    for i in range(4):
        hass.states.async_set("sensor.old", str(i), {"step": i, "own": "old"})
    hass.states.async_remove("sensor.old")
    await _record(hass)
    await _insert_loose(hass, 4)
    await coordinator.async_run_analysis()
    assert "sensor.old" in coordinator.findings.orphans()["entities"]
    plan = await coordinator.cleanup.async_preview(["orphans", "unused_attributes"])
    assert plan["safety"]["backup"]["action"] == "undo"
    q_old = (
        "SELECT COUNT(*) FROM states s JOIN states_meta m ON m.metadata_id = s.metadata_id "
        "JOIN state_attributes sa ON sa.attributes_id = s.attributes_id WHERE m.entity_id = :e"
    )
    had = await _one(hass, q_old, e="sensor.old")
    assert had >= 4
    result = await coordinator.cleanup.async_clean(["orphans", "unused_attributes"])
    await async_wait_recording_done(hass)
    assert result["undo"]
    assert await _one(hass, q_old, e="sensor.old") == 0
    assert await _one(hass, Q_LOOSE) == 0
    await coordinator.undo.async_undo(result["undo"]["id"])
    await async_wait_recording_done(hass)
    assert await _one(hass, q_old, e="sensor.old") == had
    assert await _one(hass, Q_BROKEN) == 0


async def test_a_stopped_safety_check_deletes_nothing(hass: HomeAssistant) -> None:
    """The checks of the database run for these rows too."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _insert_loose(hass, 3)
    with patch.object(
        safety, "async_run", AsyncMock(side_effect=safety.SafetyError("corrupt", "x"))
    ):
        result = await coordinator.cleanup.async_clean(["unused_attributes"])
    assert result["blocked"]["reason"] == "corrupt"
    assert await _one(hass, Q_LOOSE) >= 3


def test_no_backup_for_them() -> None:
    """Alone or with outdated rows no backup; with history there is one."""
    assert not needs_backup(["unused_attributes"], purges_nightly=False)
    assert not needs_backup(["unused_attributes", "purge"], purges_nightly=True)
    assert needs_backup(["unused_attributes", "purge"], purges_nightly=False)
    assert needs_backup(["unused_attributes", "orphans"], purges_nightly=True)


async def _pending_between(hass: HomeAssistant, wanted: int, act: Any) -> Any:
    """Patch: run ``act`` in the event loop right before the n-th recorder job."""
    real = recorder_tasks.async_run_on_recorder
    calls = 0

    async def spy(hass_: HomeAssistant, job: Any, **kwargs: Any) -> bool:
        nonlocal calls
        calls += 1
        if calls == wanted:
            act()
        return await real(hass_, job, **kwargs)

    return patch.object(unused_attributes, "async_run_on_recorder", spy)


async def test_a_state_written_right_before_a_chunk_keeps_its_row(hass: HomeAssistant) -> None:
    """Each deleting job commits first: not only the one that reads the bounds."""
    await setup_entry(hass)
    await _record(hass)
    attributes = {"unit": "W", "only": "here"}
    hass.states.async_set("sensor.gone", "1", attributes)
    await async_wait_recording_done(hass)
    await _drop_states(hass, "sensor.gone")
    with (
        patch.object(get_instance(hass), "commit_interval", 3600),
        await _pending_between(
            hass, 2, lambda: hass.states.async_set("sensor.pending", "1", attributes)
        ),
    ):
        await unused_attributes.async_delete_unused(hass)
    await async_wait_recording_done(hass)
    assert await _one(hass, Q_BROKEN) == 0
    assert (
        await _one(hass, "SELECT COUNT(*) FROM state_attributes WHERE shared_attrs LIKE '%here%'")
        == 1
    )


async def test_rows_after_the_start_are_left(hass: HomeAssistant) -> None:
    """The run ends at the last row it saw at its start."""
    await setup_entry(hass)
    await _insert_loose(hass, 3)
    real = unused_attributes.delete_chunk
    added = False

    def late(session: Any, *args: Any) -> Any:
        nonlocal added
        if not added:
            added = True
            session.execute(
                text("INSERT INTO state_attributes (hash, shared_attrs) VALUES (1, '{}')")
            )
        return real(session, *args)

    with patch.object(unused_attributes, "delete_chunk", late):
        await unused_attributes.async_delete_unused(hass, chunk=1)
    assert await _one(hass, Q_LOOSE) == 1


async def test_a_failed_chunk_forgets_and_reports(hass: HomeAssistant) -> None:
    """An error in a later chunk: what went is logged, the rest is still offered."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _insert_loose(hass, 6)
    await coordinator.async_run_analysis()
    before = coordinator.store.data.analysis["totals"]["loose_attribute_rows"]
    real = unused_attributes.delete_chunk
    gone: list[int] = []

    def failing(session: Any, after: int, last: int, limit: int, ids: set[int]) -> Any:
        found = real(session, after, last, limit, ids)
        if ids and gone:
            raise RuntimeError("connection lost")
        gone.extend(ids)
        return found

    delete = unused_attributes.async_delete_unused

    async def small(hass_: HomeAssistant, **kwargs: Any) -> Any:
        return await delete(hass_, chunk=2, **kwargs)

    evicted: list[set[int]] = []
    with (
        patch.object(unused_attributes, "delete_chunk", failing),
        patch.object(unused_attributes, "async_delete_unused", small),
        patch.object(unused_attributes, "evict", lambda _i, ids: evicted.append(set(ids))),
        patch.object(coordinator, "schedule_reanalysis") as again,
        pytest.raises(HomeAssistantError, match="connection lost"),
    ):
        await coordinator.cleanup.async_clean(["unused_attributes"])
    assert gone
    again.assert_called_once()
    # forgotten also for the chunk whose end is not known
    assert sum(1 for ids in evicted if ids) == 2
    log = coordinator.store.data.history[-1]
    assert log["details"]["deleted"] == {"unused_attribute_rows": len(gone)}
    assert log["details"]["failed"]
    totals = coordinator.store.data.analysis["totals"]
    assert totals["loose_attribute_rows"] == before - len(gone)


async def test_their_space_is_not_charged_to_the_rest(hass: HomeAssistant) -> None:
    """After the run the table sizes are measured again, not taken from the last day."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _record(hass)
    await _insert_loose(hass, 300, length=5000)
    await coordinator.async_run_analysis(force_sizes=True)
    before = coordinator.store.data.analysis["entities"]["sensor.kept"]["est_bytes"]
    forced: list[Any] = []
    real = database._table_sizes

    def sizes(*args: Any) -> Any:
        forced.append(1)
        return real(*args)

    with patch.object(database, "_table_sizes", sizes):
        await coordinator.cleanup.async_clean(["unused_attributes"])
        await hass.async_block_till_done(wait_background_tasks=True)
    assert forced
    if get_instance(hass).dialect_name == "sqlite":
        after = coordinator.store.data.analysis["entities"]["sensor.kept"]["est_bytes"]
        assert after < before * 3


async def test_a_dropped_job_is_queued_again(hass: HomeAssistant) -> None:
    """The recorder drops a job when the commit before it fails: no endless wait."""
    await setup_entry(hass)
    instance = get_instance(hass)
    real_commit = instance._commit_event_session_or_retry
    real_queue = recorder_tasks._async_queue
    tries = 0
    failing_tries = 1

    async def queue(*args: Any, **kwargs: Any) -> bool | None:
        nonlocal tries
        tries += 1
        return await real_queue(*args, **kwargs)

    def commit() -> None:
        # every commit of the failing tries: no other task can use the error up
        if 0 < tries <= failing_tries:
            raise StaleDataError("UPDATE statement on table 'states' expected to update 1 row(s)")
        real_commit()

    ran: list[int] = []
    with (
        patch.object(instance, "_commit_event_session_or_retry", commit),
        patch.object(recorder_tasks, "_async_queue", queue),
    ):
        async with asyncio.timeout(10):
            assert await recorder_tasks.async_run_on_recorder(hass, lambda _i: ran.append(1))
        assert (ran, tries) == ([1], 2)
        # and with an error when it stays that way
        tries, failing_tries = 0, 2
        with pytest.raises(HomeAssistantError, match="recorder_stuck"):
            async with asyncio.timeout(10):
                await recorder_tasks.async_run_on_recorder(hass, lambda _i: ran.append(1))
        assert (ran, tries) == ([1], 2)
        failing_tries = 0
    await async_wait_recording_done(hass)


async def _clean_or_stuck(coordinator: Any) -> str:
    """One cleanup: "done", or "stuck" with that error; never an endless wait."""
    async with asyncio.timeout(20):
        try:
            await coordinator.cleanup.async_clean(["unused_attributes"])
        except HomeAssistantError as err:
            assert str(err) == "recorder_stuck"
            return "stuck"
    return "done"


async def test_states_deleted_outside_meanwhile(hass: HomeAssistant) -> None:
    """The real case: another tool deletes a state the recorder is about to update.

    Home Assistant 2026.10 then fails at every commit until its restart: the
    cleanup says so instead of waiting for ever, and the next one can start.
    From 2026.12 it recovers, and the second try goes through.
    """
    entry = await setup_entry(hass)
    await _record(hass)
    await _insert_loose(hass, 3)
    with patch.object(get_instance(hass), "commit_interval", 3600):
        await _drop_states(hass, "sensor.kept")
        hass.states.async_set("sensor.kept", "5", {"step": 5}, force_update=False)
        hass.states.async_set("sensor.kept", "new", {"step": 6})
        first = await _clean_or_stuck(entry.runtime_data)
    # commits as usual again: the in-memory test database has one connection,
    # which an uncommitted recorder session would hold
    second = await _clean_or_stuck(entry.runtime_data)
    assert second == first
    if first == "done":
        await async_wait_recording_done(hass)
        assert await _one(hass, Q_LOOSE) == 0
        assert await _one(hass, Q_BROKEN) == 0
    else:
        assert await _one(hass, Q_LOOSE) >= 3


async def test_the_result_counts_each_byte_once(hass: HomeAssistant) -> None:
    """The run itself uses that count, in its result and in the activity."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await _insert_loose(hass, 5)

    async def repacked(_method: Any, _convert: Any, results: dict[str, Any], _errors: Any) -> None:
        results["repack"] = 10**12

    with patch.object(coordinator.cleanup, "_clean_repack", repacked):
        result = await coordinator.cleanup.async_clean(["unused_attributes", "repack"])
    assert result["results"]["unused_attributes"] > 0
    assert result["freed"] == 10**12
    assert coordinator.store.data.history[-1]["freed_bytes"] == 10**12


def test_freed_counts_each_byte_once() -> None:
    """Making the file smaller gives back what was just deleted."""
    freed = cleanup._freed
    assert freed({}) == 0
    assert freed({"files": 5, "orphans": 10, "unused_attributes": 20}) == 35
    assert freed({"files": 5, "orphans": 10, "unused_attributes": 20, "repack": 70}) == 75
    assert freed({"orphans": 10, "repack": 3}) == 10
    assert freed({"backups": None, "repack": 0}) == 0
