# Load tests

`tests/load/test_load.py` generates a recorder database straight into the recorder's own tables and runs the paths that touch many rows: the analysis, the heatmap, the dead-entity look-up, the targeted backup for undo, the purge of a deleted entity, the nightly runs and the deletion of events and leftover attributes. Each phase has a time limit per million rows and a limit for how much the process's peak memory may grow, so a change that reads a whole table into memory, or a quadratic loop, fails there.

```bash
python -m pytest tests/load -q -s --load-rows=10000000
```

The generated data: 500 entities, one entity that no longer exists with 5 % of the rows, 50 attribute variants, and one event type with 10 % of the rows as events. Each state points to the one before it (`old_state_id`), as the recorder writes them: if that is empty in nearly every row, MariaDB reads the whole `states` table for every 4,000 rows Home Assistant's purge deletes. Without `--load-rows` the load tests are skipped. CI runs them nightly with two million rows.

## Results (1.5.0, 10 million state rows)

Measured on a small cloud machine (2 cores, 8 GB RAM, SSD), SQLite, database file 2.5 GB.

| Phase | Rows | Time | Peak memory growth | Limit |
|---|---|---|---|---|
| Analysis (all entities, attributes, events) | 10,000,000 | 15.5 s | 35 MB | 60 s per million rows, 256 MB |
| Targeted backup for undo (export and verify) | 500,000 | 13.0 s | 5 MB | 60 s per million rows, 128 MB |
| History of the deleted entity (Home Assistant's purge) | 500,000 | 55.2 s | 38 MB | 240 s per million rows, 256 MB |
| Events of one type (in chunks) | 1,000,000 | 5.7 s | 63 MB | 60 s per million rows, 256 MB |

The load test found one slow path before 1.5.0: the targeted backup wrote every column of every row, NULL included; in a profile of 500,000 rows that took 1.6 times as long. Since 1.5.0 the file leaves NULL values out (format 2; files of format 1 still restore).

Since 1.7.1 a phase checks the dead-entity look-up for all 501 entities at once, as at a start when many entities are still unavailable (limit 2 s per million rows). Its query read every row of each entity before; now it is one index look-up per entity: 0.4 s before, under 0.05 s after, with two million rows.

Since 2.0 a phase checks the heatmap *When is data written?*: one grouped count over the last week of states (limit 20 s per million rows, 64 MB). With two million rows it took 0.3 s and 0.3 MB on a 2-core cloud machine; the analysis took 4.1 s there.

| Phase (2.0, 2 million state rows) | Rows | Time | Peak memory growth |
|---|---|---|---|
| Analysis | 2,000,000 | 4.1 s | 41 MB |
| When is data written? | 2,000,000 | 0.3 s | 0.3 MB |
| Dead-entity look-up | 2,000,000 | under 0.05 s | 0 MB |
| Targeted backup for undo | 100,000 | 2.0 s | 5 MB |
| History of the deleted entity | 100,000 | 4.2 s | 7 MB |
| Events of one type | 200,000 | 1.1 s | 18 MB |

A phase deletes leftover attribute rows (a fifth as many as states, without a state) in steps of 4,000 rows, so the recorder keeps writing in between (limit 120 s per million rows, 128 MB). For 200,000 rows beside one million states it took 1.2 s on SQLite, 5.3 s on PostgreSQL and 12.5 s on MariaDB, with at most 28 MB.

The load test also runs on MariaDB and PostgreSQL, in CI and with `--dburl`.

## Long run: simulated weeks

`tests/load/test_long_run.py` lets several weeks of Home Assistant pass in a few minutes. It moves the clock from one appointment to the next, so the hourly and nightly runs start by Storage Manager's own timers, next to Home Assistant's own statistics and its purge. Every entity writes one state an hour.

```bash
python -m pytest tests/load/test_long_run.py -q -s --simulated-days=42
```

After each night the test compares the database with what it wrote itself:

- History and events: exactly the rows each retention promises, no more and no less (last hour only, 1, 3 and 7 days, a rule for a device, the standard of 10 days, and 20 days with Home Assistant's own number raised).
- Statistics: the sum of a meter rises hour by hour without a gap, the limit by age takes only what is older, and a statistic kept forever stays whole.
- No warning in the log, no step left open, no lock held.
- From day to day: the activity, the store, the undo files, timers and listeners do not pile up.

Once a week Storage Manager is reloaded, and a deleted entity is cleaned up and brought back with Undo. The weeks take in the change to daylight saving time.

CI runs it nightly: six weeks on SQLite, two weeks on MariaDB and PostgreSQL. Not part of it: InfluxDB, backups and their thinning, and a real restart of Home Assistant.
