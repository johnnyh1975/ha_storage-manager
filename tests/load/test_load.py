"""Load tests: analysis, the nightly runs, undo export and deletions on a large database.

Run with ``pytest tests/load --load-rows=10000000 -s`` (add ``--dburl=...``
for MariaDB, MySQL or PostgreSQL). The database is generated on the recorder
thread straight into the recorder's own tables: 500 entities over nine days,
one entity that no longer exists (5 % of the rows), 50 attribute variants,
one noisy event type (10 % of the rows) and 200 long-term statistics with
hourly rows over several weeks (10 % of the rows).

Each phase has a time limit per million rows and a limit for how much the
process's peak memory may grow, so a change that reads a whole table into
memory, or a quadratic loop, fails here. The nightly job also runs the test
with the CPU throttled to a quarter of one core, about the speed of a
Raspberry Pi 4; the limits must hold there too.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Iterator
from itertools import islice
import json
import random
import resource
import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.recorder import get_instance, session_scope
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.storage_manager import (
    database,
    undo,
    unused_attributes,
    write_heatmap,
)
from custom_components.storage_manager.recorder_tasks import async_run_on_recorder

from ..conftest import setup_entry

pytestmark = pytest.mark.usefixtures("prepared_hass")

ENTITIES = 500
# the nightly retention keeps three days for half of them
RULED = ENTITIES // 2
KEEP_DAYS = 3
SPAN_DAYS = 9
STATISTICS = 200
ORPHAN = "sensor.load_orphan"
EVENT = "load_noise"
MB = 1024 * 1024
# the hash columns are 32-bit unsigned on MariaDB and MySQL: the generated rows
# take the top of that range and are found again by hash and content
HASH_BASE = 2**32 - 1000

# limits: seconds per million rows, and MB of Python memory at the peak
LIMITS = {
    "analysis": (60.0, 256),
    # one grouped count over the last week of states (the heatmap)
    "write_heatmap": (20.0, 64),
    # at startup every entity of a slow integration can be unavailable: the
    # dead-entity check asks for all of them (one index seek each, not a scan)
    "last_values": (2.0, 64),
    "undo_export": (60.0, 128),
    "purge_orphan": (240.0, 256),
    # the nightly run: two thirds of the rows of half the entities go, through
    # Home Assistant's own purge_entities (its peak grew by 226 MB at ten
    # million rows on SQLite, by 280 MB at two million on PostgreSQL)
    "retention_run": (240.0, 384),
    # the statistics check and limits: a grouped scan of the statistics table
    "statistics_plan": (30.0, 64),
    "statistics_delete": (240.0, 128),
    "unused_statistics": (30.0, 64),
    "delete_events": (60.0, 256),
    # attribute rows without a state, among those still used
    "unused_attributes": (120.0, 128),
}
# Home Assistant's purge on MariaDB and PostgreSQL; 33 s and 61 s for 630,000
# rows on a 4-core machine, GitHub's machines are slower and differ
SERVER_LIMITS = {"retention_run": (360.0, 384)}


def _batched(rows: Iterable[tuple[Any, ...]], size: int) -> Iterator[list[tuple[Any, ...]]]:
    it = iter(rows)
    while chunk := list(islice(it, size)):
        yield chunk


class _Writer:
    """Bulk inserts with the driver of whichever engine the recorder uses.

    The ids are left to the database (no explicit ids: PostgreSQL's
    sequences would not move on and Home Assistant's next row would clash).
    """

    def __init__(self, session: Any) -> None:
        self.dialect = session.get_bind().dialect.name
        self.conn = session.connection().connection.driver_connection
        self.cur = self.conn.cursor()
        self.mark = "?" if self.dialect == "sqlite" else "%s"

    def insert(self, table: str, cols: tuple[str, ...], rows: Iterable[tuple[Any, ...]]) -> None:
        head = f"INSERT INTO {table} ({', '.join(cols)}) VALUES "
        for chunk in _batched(rows, 20000):
            if self.dialect == "postgresql":
                from psycopg2.extras import execute_values  # noqa: PLC0415

                execute_values(self.cur, head + "%s", chunk, page_size=5000)
            else:
                # mysqlclient turns this into multi-row statements itself
                self.cur.executemany(head + f"({', '.join([self.mark] * len(cols))})", chunk)

    def rows(self, sql: str, *args: Any) -> list[tuple[Any, ...]]:
        if self.mark == "%s":
            # pyformat drivers read every "%": a LIKE pattern's one is doubled
            sql = sql.replace("%", "%%")
        self.cur.execute(sql.replace("?", self.mark), args)
        return list(self.cur.fetchall())


def _generate(instance: Any, rows: int) -> dict[str, Any]:
    """Fill the recorder tables (recorder thread)."""
    rng = random.Random(4)
    now = time.time()
    span = SPAN_DAYS * 86400
    orphan_rows = rows // 20
    event_rows = rows // 10
    per_entity = (rows - orphan_rows) // ENTITIES
    hours = max(rows // 10 // STATISTICS, 24)
    with session_scope(session=instance.get_session()) as session:
        w = _Writer(session)
        w.insert(
            "state_attributes",
            ("hash", "shared_attrs"),
            [
                (
                    HASH_BASE + i,
                    json.dumps(
                        {
                            "unit_of_measurement": "W",
                            "friendly_name": f"Load {i}",
                            "v": "x" * (i * 4),
                        }
                    ),
                )
                for i in range(1, 51)
            ],
        )
        attrs = [
            a
            for (a,) in w.rows(
                "SELECT attributes_id FROM state_attributes WHERE hash > ? "
                'AND shared_attrs LIKE \'{"unit_of_measurement": "W", "friendly_name": "Load %\'',
                HASH_BASE,
            )
        ]
        names = [f"sensor.load_{i}" for i in range(ENTITIES)] + [ORPHAN]
        w.insert("states_meta", ("entity_id",), [(n,) for n in names])
        meta = dict(
            w.rows(
                "SELECT entity_id, metadata_id FROM states_meta WHERE entity_id LIKE 'sensor.load_%'"
            )
        )

        def states() -> Iterator[tuple[Any, ...]]:
            for name in names[:-1]:
                for n in range(per_entity):
                    ts = now - span + n * span / per_entity
                    yield (str(n % 100), rng.choice(attrs), meta[name], ts, ts, 0)
            for n in range(orphan_rows):
                ts = now - span + n * span / orphan_rows
                yield ("1", rng.choice(attrs), meta[ORPHAN], ts, ts, 0)

        w.insert(
            "states",
            (
                "state",
                "attributes_id",
                "metadata_id",
                "last_updated_ts",
                "last_changed_ts",
                "origin_idx",
            ),
            states(),
        )
        # every state points to the one before it, as the recorder writes them:
        # with nothing but NULLs in that index MariaDB reads the whole table
        # for every batch a purge deletes. One writer, so the ids have no gaps
        w.cur.execute(
            "UPDATE states SET old_state_id = state_id - 1 WHERE state_id NOT IN "
            "(SELECT first_id FROM (SELECT MIN(state_id) AS first_id FROM states "
            "GROUP BY metadata_id) AS f)"
        )
        w.insert("event_types", ("event_type",), [(EVENT,)])
        ((type_id,),) = w.rows("SELECT event_type_id FROM event_types WHERE event_type = ?", EVENT)
        w.insert(
            "event_data",
            ("hash", "shared_data"),
            [(HASH_BASE + i, json.dumps({"n": i})) for i in range(1, 101)],
        )
        data = [
            d
            for (d,) in w.rows(
                "SELECT data_id FROM event_data WHERE hash > ? AND shared_data LIKE '{\"n\": %'",
                HASH_BASE,
            )
        ]
        w.insert(
            "events",
            ("event_type_id", "data_id", "time_fired_ts", "origin_idx"),
            (
                (type_id, rng.choice(data), now - span + n * span / event_rows, 0)
                for n in range(event_rows)
            ),
        )
        w.insert(
            "statistics_meta",
            (
                "statistic_id",
                "source",
                "unit_of_measurement",
                "has_mean",
                "has_sum",
                "name",
                "mean_type",
            ),
            [
                (f"sensor.load_{i}", "recorder", "W", True, False, None, 1)
                for i in range(STATISTICS)
            ],
        )
        stat_ids = [
            m
            for (m,) in w.rows(
                "SELECT id FROM statistics_meta WHERE statistic_id LIKE 'sensor.load_%' "
                "AND source = 'recorder'"
            )
        ]
        first_hour = (int(now) // 3600 - hours) * 3600

        def statistics() -> Iterator[tuple[Any, ...]]:
            for metadata_id in stat_ids:
                for h in range(hours):
                    value = float(h % 50)
                    start = first_hour + h * 3600
                    # written when the hour was over, not all at once like an import
                    yield (start + 3610, metadata_id, start, value, value, value + 1)

        w.insert(
            "statistics",
            ("created_ts", "metadata_id", "start_ts", "mean", "min", "max"),
            statistics(),
        )
        if w.dialect == "mysql":
            # InnoDB counts again in the background, some seconds after a large
            # change; on a grown database that is long done before a purge
            w.cur.execute("ANALYZE TABLE states")
            w.cur.fetchall()
    return {
        "states": per_entity * ENTITIES + orphan_rows,
        "per_entity": per_entity,
        "orphan_rows": orphan_rows,
        "events": event_rows,
        "statistics": hours * len(stat_ids),
        "statistic_hours": hours,
        "statistic_ids": len(stat_ids),
    }


async def _measure(
    name: str, rows: int, job: Callable[[], Awaitable[Any]], *, server: bool = False
) -> tuple[Any, dict]:
    """Time and growth of the process's peak memory for one phase.

    The peak (ru_maxrss) covers Python and SQLite alike; it only grows, so a
    phase shows what it needed beyond everything before it.
    """
    rss_before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    started = time.monotonic()
    result = await job()
    seconds = time.monotonic() - started
    growth_mb = (resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - rss_before) / 1024
    per_million, max_mb = (SERVER_LIMITS if server else {}).get(name, LIMITS[name])
    stats = {
        "phase": name,
        "rows": rows,
        "seconds": round(seconds, 1),
        "peak_memory_growth_mb": round(growth_mb, 1),
    }
    print(json.dumps(stats))
    assert seconds <= per_million * max(rows / 1e6, 1), stats
    assert growth_mb <= max_mb, stats
    return result, stats


async def _count(hass: HomeAssistant, sql: str, **params: Any) -> int:
    return int(
        await database.async_read(hass, lambda s: s.execute(database.text(sql), params).scalar())
        or 0
    )


async def _settled(hass: HomeAssistant) -> None:
    await database.async_wait_idle(hass)
    await async_wait_recording_done(hass)


# ten million rows take longer than the suite's five minutes per test
@pytest.mark.timeout(3600)
async def test_large_database(hass: HomeAssistant, load_rows: int, tmp_path) -> None:
    """Analysis, the nightly runs, undo export and deletions stay within their limits."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    await async_wait_recording_done(hass)
    made: dict[str, Any] = {}

    def generate(instance: Any) -> None:
        made.update(_generate(instance, load_rows))

    started = time.monotonic()
    assert await async_run_on_recorder(hass, generate)
    await async_wait_recording_done(hass)
    print(json.dumps({"generated": made, "seconds": round(time.monotonic() - started, 1)}))

    analysis, _ = await _measure(
        "analysis",
        load_rows,
        lambda: database.async_analyze(hass, database.AnalysisControl(pause=0)),
    )
    entities = analysis["entities"]
    assert len(entities) >= ENTITIES + 1
    coordinator.store.data.analysis = analysis
    size = await database.async_database_size(hass, analysis)
    print(json.dumps({"database_mb": round((size or 0) / MB, 1)}))

    heat, _ = await _measure("write_heatmap", load_rows, lambda: write_heatmap.async_heatmap(hass))
    # the generated rows span nine days: the last seven local days hold most of them
    assert 0 < heat["total"] <= made["states"]

    names = [f"sensor.load_{i}" for i in range(ENTITIES)] + [ORPHAN]
    values, _ = await _measure(
        "last_values", load_rows, lambda: database.async_last_values(hass, names)
    )
    assert set(values) == set(names)
    assert all(v["last"] is not None and v["oldest"] <= v["last"] for v in values.values())
    assert entities[ORPHAN]["rows"] == made["orphan_rows"]
    assert {e["event_type"]: e["rows"] for e in analysis["events"]}[EVENT] == made["events"]

    spec = undo.Spec(states={ORPHAN: None})
    path = tmp_path / "load.undo.ndjson.gz"
    info, _ = await _measure(
        "undo_export",
        made["orphan_rows"],
        lambda: database.async_read_short(hass, lambda s: undo.export(s, path, spec)),
    )
    assert info["rows"]["states"] == made["orphan_rows"]

    async def purge() -> None:
        await database.async_purge_entities(hass, [ORPHAN], 0)
        await _settled(hass)

    await _measure("purge_orphan", made["orphan_rows"], purge)
    of_entity = (
        "SELECT COUNT(*) FROM states s JOIN states_meta m ON m.metadata_id = s.metadata_id "
        "WHERE m.entity_id = :e"
    )
    assert await _count(hass, of_entity, e=ORPHAN) == 0

    # the nightly retention: three days for half of the entities
    ruled = [f"sensor.load_{i}" for i in range(RULED)]
    coordinator.store.data.retention = dict.fromkeys(ruled, str(KEEP_DAYS))
    going = made["per_entity"] * RULED * (SPAN_DAYS - KEEP_DAYS) // SPAN_DAYS

    async def nightly() -> int:
        purged = await coordinator.retention.async_run_retention(
            include_drop=False, include_daily=True
        )
        await _settled(hass)
        return purged

    server = get_instance(hass).dialect_name != "sqlite"
    purged, _ = await _measure("retention_run", going, nightly, server=server)
    assert purged == RULED
    cutoff = time.time() - KEEP_DAYS * 86400 - 3600
    older = of_entity + " AND s.last_updated_ts < :c"
    assert await _count(hass, older, e=ruled[0], c=cutoff) == 0
    assert await _count(hass, older, e=ruled[-1], c=cutoff) == 0
    # the entities without a rule keep everything
    assert await _count(hass, of_entity, e=f"sensor.load_{ENTITIES - 1}") == made["per_entity"]

    # the statistics check and a limit that reaches half of the hourly rows
    months = made["statistic_hours"] / 2 / 24 / 30.4375
    plan, _ = await _measure(
        "statistics_plan",
        made["statistics"],
        lambda: coordinator.statistics_age.async_plan(months, None),  # type: ignore[arg-type]
    )
    assert plan["groups"]["other"]["statistics"] == made["statistic_ids"]
    old_rows = plan["rows"]
    assert made["statistics"] * 0.4 < old_rows < made["statistics"] * 0.6
    deleted, _ = await _measure(
        "statistics_delete", old_rows, lambda: coordinator.statistics_age.async_delete(plan)
    )
    assert deleted == old_rows
    left = await _count(
        hass,
        "SELECT COUNT(*) FROM statistics s JOIN statistics_meta m ON m.id = s.metadata_id "
        "WHERE m.statistic_id LIKE 'sensor.load_%'",
    )
    assert left == made["statistics"] - old_rows

    unused, _ = await _measure(
        "unused_statistics", made["statistics"], coordinator.unused.async_unused_statistics
    )
    assert isinstance(unused, dict)

    deleted, _ = await _measure(
        "delete_events", made["events"], lambda: database.async_delete_events(hass, [EVENT])
    )
    assert deleted >= made["events"]

    # attribute rows an external tool left behind, a fifth as many as states
    loose = load_rows // 5

    def leave(instance: Any) -> None:
        with session_scope(session=instance.get_session()) as session:
            _Writer(session).insert(
                "state_attributes",
                ("hash", "shared_attrs"),
                ((1000 + i, json.dumps({"left": i, "v": "x" * 400})) for i in range(loose)),
            )

    assert await async_run_on_recorder(hass, leave)
    done, _ = await _measure(
        "unused_attributes", loose, lambda: unused_attributes.async_delete_unused(hass)
    )
    assert done["rows"] >= loose
    assert (
        await _count(
            hass,
            "SELECT COUNT(*) FROM states s WHERE s.attributes_id IS NOT NULL AND NOT EXISTS "
            "(SELECT 1 FROM state_attributes a WHERE a.attributes_id = s.attributes_id)",
        )
        == 0
    )
