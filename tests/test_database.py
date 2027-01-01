"""Database helpers: paths, sizes, dialects, engines and the schema guard."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from awesomeversion import AwesomeVersion
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
import pytest
from pytest_homeassistant_custom_component.common import async_mock_service
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from sqlalchemy import text

from custom_components.storage_manager import database, repairs
from custom_components.storage_manager.const import DOMAIN, ISSUE_SCHEMA

from .conftest import setup_entry


def test_sqlite_path_variants(tmp_path: Path) -> None:
    """Absolute, relative, in-memory and non-SQLite URLs."""
    hass = SimpleNamespace(config=SimpleNamespace(path=lambda p: str(tmp_path / p)))
    cases = {
        "sqlite:////data/ha.db": Path("/data/ha.db"),
        "sqlite:///rel.db?timeout=5": tmp_path / "rel.db",
        "sqlite://": None,
        "mysql://u:p@h/db": None,
    }
    for url, expected in cases.items():
        with patch.object(database, "get_instance", return_value=SimpleNamespace(db_url=url)):
            assert database.sqlite_path(hass) == expected, url
    assert database.sqlite_file_size(None) is None
    db = tmp_path / "x.db"
    db.write_bytes(b"1" * 10)
    (tmp_path / "x.db-wal").write_bytes(b"1" * 5)
    assert database.sqlite_file_size(db) == 15


async def test_database_size_from_table_sizes(hass: HomeAssistant) -> None:
    """Non-SQLite engines report the sum of table sizes."""
    with patch.object(database, "sqlite_path", return_value=None):
        assert await database.async_database_size(hass, {"table_sizes": {"a": 1, "b": 2}}) == 3
        assert await database.async_database_size(hass, None) is None


def test_table_sizes_unknown_dialect_and_error() -> None:
    """Unknown dialects return nothing, failing queries roll back."""
    assert database._table_sizes(MagicMock(), "oracle") == {}
    session = MagicMock()
    session.execute.side_effect = RuntimeError("no dbstat")
    assert database._table_sizes(session, "sqlite") == {}
    # aggregate query first, then the query for SQLite before 3.31
    assert session.rollback.call_count == 2
    session = MagicMock()
    session.execute.side_effect = [RuntimeError("no aggregate column"), [("states", 7)]]
    assert database._table_sizes(session, "sqlite") == {"states": 7}
    session = MagicMock()
    session.execute.return_value = [("states", 10), ("ix_states_metadata_id", 5), ("other", 1)]
    assert database._table_sizes(session, "mysql") == {
        "states": 10,
        "ix_states_metadata_id": 5,
        "other": 1,
    }
    assert database._table_sizes(session, "sqlite")["states"] == 10


@pytest.mark.parametrize("dialect", [None, "postgresql"])
def test_dialect_names(dialect) -> None:
    """Dialect enum values and missing dialects are handled."""
    value = SimpleNamespace(value=dialect) if dialect else None
    with patch.object(database, "get_instance", return_value=SimpleNamespace(dialect_name=value)):
        assert database._dialect(None) == (dialect or "sqlite")


async def test_database_size_sqlite_file(hass: HomeAssistant, tmp_path: Path) -> None:
    """With a SQLite file the size includes the WAL sidecar."""
    db = tmp_path / "home-assistant_v2.db"
    db.write_bytes(b"1" * 8)
    with patch.object(database, "sqlite_path", return_value=db):
        assert await database.async_database_size(hass, None) == 8


@pytest.mark.usefixtures("prepared_hass")
async def test_engine_names_the_product(hass: HomeAssistant, recorder_db_url: str) -> None:
    """MariaDB and MySQL share a dialect; the version tells them apart."""
    await setup_entry(hass)
    server = str(database.get_instance(hass).database_engine.version or "")
    expected = (
        # MariaDB and MySQL share the URL; the server's version tells which
        ("MariaDB" if server.startswith("1") else "MySQL")
        if recorder_db_url.startswith("mysql")
        else "PostgreSQL"
        if recorder_db_url.startswith("postgresql")
        else "SQLite"
    )
    assert database.engine(hass)["name"] == expected
    # the test databases run on this machine (localhost): their space is this disk
    assert database.on_server(hass) is False

    def fake(dialect: str, version: str | None) -> SimpleNamespace:
        engine = SimpleNamespace(version=AwesomeVersion(version) if version else None)
        return SimpleNamespace(dialect_name=dialect, database_engine=engine)

    for dialect, version, name in (
        ("mysql", "10.11.14", "MariaDB"),
        ("mysql", "8.4.3", "MySQL"),
        ("mysql", None, "MariaDB/MySQL"),
        ("mysql", "x", "MariaDB/MySQL"),
        ("postgresql", "16.15", "PostgreSQL"),
    ):
        with patch.object(database, "get_instance", return_value=fake(dialect, version)):
            assert database.engine(hass)["name"] == name, (dialect, version)


@pytest.mark.usefixtures("prepared_hass")
async def test_schema_check_finds_what_is_missing(hass: HomeAssistant) -> None:
    """The real schema passes; a column it lacks switches the functions off."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    assert coordinator.schema is not None and coordinator.schema["ok"], coordinator.schema
    assert coordinator.schema["version"]

    needs = {**database.SCHEMA_NEEDS, "states": ("state_id", "no_such_column"), "gone": ("x",)}
    with patch.object(database, "SCHEMA_NEEDS", needs):
        schema = await coordinator.async_schema(force=True)
    assert not schema["ok"]
    assert schema["missing"] == ["states.no_such_column", "gone"]

    # a failed check is repeated, a good one reused
    again = await coordinator.async_schema()
    assert again["ok"]
    assert await coordinator.async_schema() is again


@pytest.mark.usefixtures("prepared_hass")
async def test_unknown_schema_switches_functions_off(hass: HomeAssistant) -> None:
    """Analysis, database cleanups and the statistics limit stop; a repair says why."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    bad = {"ok": False, "missing": ["states.state_id"], "version": 99, "checked_at": 0}
    with patch.object(coordinator, "async_schema", AsyncMock(return_value=bad)):
        coordinator.schema = bad
        with pytest.raises(HomeAssistantError, match="schema_unknown"):
            await coordinator.async_run_analysis()
        result = await coordinator.cleanup.async_clean(["orphans"])
        assert result["blocked"] == {"reason": "schema_unknown", "detail": "states.state_id"}
        with patch.object(coordinator.statistics_age, "status", return_value={"active": True}):
            deleted = AsyncMock()
            with patch.object(coordinator.statistics_age, "async_delete", deleted):
                assert await coordinator.statistics_age.async_run() == 0
            deleted.assert_not_awaited()
        # files are no business of the schema
        files = await coordinator.cleanup.async_clean(["files"])
        assert files["blocked"] is None

        repairs.async_update_issues(hass, coordinator)
        issue = ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_SCHEMA)
        assert issue is not None
        assert issue.translation_placeholders == {"missing": "states.state_id", "version": "99"}
    coordinator.schema = {**bad, "ok": True, "missing": []}
    repairs.async_update_issues(hass, coordinator)
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_SCHEMA) is None


@pytest.mark.usefixtures("prepared_hass")
async def test_a_recorder_without_connection_keeps_the_database_off(hass: HomeAssistant) -> None:
    """The recorder gave up connecting: its readiness says False, not ready."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    coordinator.database_ready = False
    future: asyncio.Future[bool] = hass.loop.create_future()
    future.set_result(False)
    instance = SimpleNamespace(async_db_ready=future)
    with (
        patch("custom_components.storage_manager.coordinator.get_instance", return_value=instance),
        patch.object(coordinator, "async_schema", AsyncMock()) as schema,
        patch.object(coordinator, "async_refresh", AsyncMock()) as refresh,
    ):
        await coordinator.async_start_database()
    assert not coordinator.database_ready
    schema.assert_not_awaited()
    # the parts outside the database (the file scan) are read right after the start
    refresh.assert_awaited_once()


@pytest.mark.usefixtures("prepared_hass")
async def test_schema_check_that_fails_does_not_break_setup(hass: HomeAssistant) -> None:
    """An error while reading the schema counts as unknown, with the reason."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    with patch.object(database, "async_check_schema", AsyncMock(side_effect=RuntimeError("gone"))):
        schema = await coordinator.async_schema(force=True)
    assert schema == {"ok": False, "missing": [], "error": "gone", "version": None}
    coordinator.schema = schema
    # retried with every update, but the warning is said once, not each time
    with (
        patch.object(database, "async_check_schema", AsyncMock(side_effect=RuntimeError("gone"))),
        patch("custom_components.storage_manager.coordinator._LOGGER.warning") as warning,
    ):
        for _ in range(3):
            await coordinator.async_schema()
    warning.assert_not_called()
    # no repair for a check that could not run; it is retried with every update
    repairs.async_update_issues(hass, coordinator)
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_SCHEMA) is None
    good = AsyncMock(return_value={"ok": True, "missing": [], "version": 53, "checked_at": 1e12})
    with patch.object(database, "async_check_schema", good):
        await coordinator.async_refresh()
    good.assert_awaited_once()
    assert coordinator.schema["ok"]
    assert coordinator.data["database"]["schema"]["ok"]


@pytest.mark.usefixtures("prepared_hass")
async def test_the_idle_probe_reads_the_queue_without_a_commit(hass: HomeAssistant) -> None:
    """Waiting for a long purge does not make the recorder commit five times a second."""
    await setup_entry(hass)
    from custom_components.storage_manager import recorder_tasks  # noqa: PLC0415

    real = recorder_tasks.async_run_on_recorder
    seen: list[bool] = []

    async def spy(hass_: HomeAssistant, job, *, commit_before: bool = True) -> bool:
        seen.append(commit_before)
        return await real(hass_, job, commit_before=commit_before)

    with patch.object(database, "async_run_on_recorder", spy):
        assert await database.async_wait_idle(hass, 30)
    assert seen and not any(seen)
    task = recorder_tasks._make_task(lambda _i: None, lambda _e: None, commit_before=False)
    assert task.commit_before is False
    assert recorder_tasks._make_task(lambda _i: None, lambda _e: None).commit_before is True


def test_the_idle_probe_looks_less_often_the_longer_it_waits() -> None:
    """Soon at first, then every 2 seconds."""
    pauses = [database.probe_pause(n) for n in range(10)]
    assert pauses[0] == 0.2
    assert pauses == sorted(pauses)
    assert pauses[-1] == 2.0


@pytest.mark.usefixtures("prepared_hass")
async def test_the_idle_probe_waits_by_the_back_off(hass: HomeAssistant) -> None:
    """The pause between two looks comes from probe_pause, growing while the queue is busy."""
    queue = SimpleNamespace(backlog=3)
    looks = 0

    async def run(_hass, job, **_kwargs):
        nonlocal looks
        looks += 1
        if looks > 3:
            queue.backlog = 0
        job(queue)
        return True

    asked: list[int] = []

    def pause(round_: int) -> float:
        asked.append(round_)
        return 0

    with (
        patch.object(database, "async_run_on_recorder", run),
        patch.object(database, "probe_pause", pause),
    ):
        assert await database.async_wait_idle(hass, 30)
    assert asked == list(range(len(asked))) and len(asked) >= 4


HOUSE = ("sensor.other", "light.a", "light.b", "group.other")


async def _history(hass: HomeAssistant, *groups: tuple[str, list[str] | None]) -> None:
    """Two rows for every entity of the house, and for groups with these members."""
    for value in ("1", "2"):
        for entity_id in HOUSE:
            hass.states.async_set(entity_id, value)
        for entity_id, members in groups:
            hass.states.async_set(entity_id, value, {"entity_id": members or []})
        await async_wait_recording_done(hass)
    for entity_id, members in groups:
        if members is None:  # an orphan: its history stays, its state is gone
            hass.states.async_remove(entity_id)
    await async_wait_recording_done(hass)


async def _rows(hass: HomeAssistant) -> dict[str, int]:
    """Rows per entity, straight from the tables."""
    found = await database.async_read(
        hass,
        lambda s: s.execute(
            text(
                "SELECT m.entity_id, COUNT(*) FROM states s JOIN states_meta m"
                " ON m.metadata_id = s.metadata_id WHERE s.state IS NOT NULL GROUP BY m.entity_id"
            )
        ).all(),
    )
    return {str(entity_id): int(rows) for entity_id, rows in found}


@pytest.mark.usefixtures("prepared_hass")
@pytest.mark.parametrize(
    ("members", "others"),
    [
        (["light.a", "light.b"], []),
        ([], []),
        (None, []),
        (["group.other", "light.a"], []),
        (["light.a"], ["sensor.gone"]),
        (None, ["sensor.gone"]),
    ],
    ids=["members", "empty", "without a state", "nested", "mixed", "mixed without a state"],
)
async def test_purging_a_group_spares_every_other_entity(
    hass: HomeAssistant, members: list[str] | None, others: list[str]
) -> None:
    """Against the real recorder: a group's own history goes, nothing else.

    Before 2026.9 Home Assistant purged the members instead, and with no
    members the history of every entity.
    """
    await _history(hass, ("group.gone", members), ("sensor.gone", None))
    before = await _rows(hass)
    assert set(before) >= {*HOUSE, "group.gone", "sensor.gone"}
    gone = {"group.gone", *others}
    with patch.object(database, "PURGE_WAIT_TIMEOUT", 10):
        assert await database.async_purge_entities(hass, sorted(gone), 0) == 0
    await async_wait_recording_done(hass)
    after = await _rows(hass)
    assert after == {e: n for e, n in before.items() if e not in gone}


async def test_a_purge_never_goes_out_without_an_entity(hass: HomeAssistant) -> None:
    """Every call names what it purges, and groups only as a pattern."""
    calls = async_mock_service(hass, "recorder", "purge_entities")
    ids = [f"group.g{i}" for i in range(3)] + [f"sensor.s{i}" for i in range(3)]
    with patch.object(database, "PURGE_CALL_BYTES", 24):
        await database.async_purge_entities(hass, ids, 5, wait=False)
    assert len(calls) > 2
    named: list[str] = []
    for call in calls:
        entities = call.data.get("entity_id", [])
        patterns = call.data.get("entity_globs", [])
        assert entities or patterns
        assert not [e for e in entities if e.startswith("group.")]
        assert call.data["keep_days"] == 5
        named += [*entities, *patterns]
    assert sorted(named) == ids
