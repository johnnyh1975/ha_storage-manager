# Architecture

How data gets from Home Assistant's recorder to the panel, and the only places where Storage Manager deletes. This page is for contributors; what each function does for its user is in [How it works](docs/how-it-works.md) and [Data safety and Undo](docs/data-safety.md).

The rules stand in one place, the [architecture standard in CONTRIBUTING.md](CONTRIBUTING.md#architecture). This page shows where the code follows them and does not repeat them.

## From the recorder to the panel

```mermaid
flowchart TB
    subgraph HA["Home Assistant"]
        DB[("Recorder database")]
        DISK["Disk and config folder"]
        BM["Backup manager"]
        SV["Supervisor"]
    end
    subgraph SM["Storage Manager, backend"]
        AN["Analysis<br/>database.py"]
        ST[("Store<br/>store.py")]
        SVC["Service modules<br/>advice, health, retention, ..."]
        CO["Coordinator<br/>coordinator.py"]
        WS["WebSocket commands<br/>websocket_api.py"]
        EN["Sensors, repairs,<br/>notifications"]
    end
    PA["Panel<br/>frontend/src"]
    IDB[("InfluxDB")]
    GR["Grafana"]

    DB -- "read only" --> AN --> ST --> CO
    DISK --> CO
    BM --> CO
    SV --> CO
    SVC <--> CO
    CO --> EN
    CO --> WS --> PA
    DB -- "hourly statistics<br/>influx.py" --> IDB
    CO -- "data source, dashboard<br/>grafana.py" --> GR --> IDB
```

1. **The analysis reads the database**: `database.async_analyze`, read only, in the recorder's own executor. It runs every night, on demand, and after a change. The result goes into the store.
2. **The coordinator collects the rest** every 15 minutes (`_async_update_data`): disk, files, backups, apps. Each slow part has its own maximum age (`cached`). One that fails is logged and leaves the others working.
3. **Service modules work out the figures** from that: recommendations, health checks, forecasts, estimates.
4. **The result is one dictionary**, `coordinator.data`. Sensors, repair issues and notifications read it, and the panel gets it with the command `overview`. Larger lists, such as the entities, have commands of their own.
5. **The panel is told, not fed.** `storage_manager/subscribe` only says that something changed; the panel then asks for `overview` again.

InfluxDB and Grafana are set up by `influx_setup.py` and `grafana.py`. Installing and starting an app, and the steps of a setup in the background, are shared in `app_setup.py`. `influx_app.py` creates the database and the user through the page of the InfluxDB app, only while a setup a person started is at work. Both can be set up in one go: `Influx.async_setup` checks everything that was entered, runs its steps and hands over to `Grafana.async_begin`, with a way to create an access that only reads. `network_search.py` looks for servers around Home Assistant, only when asked; a few known names are asked without that, but only in a private network. Before the person presses the button nobody signs in anywhere. What is stored has its types in `store.py`, what the page shows of InfluxDB in `influx_types.py`, the analysis of the database in `analysis_types.py`, the overview (`coordinator.data`) in `overview_types.py`, everything else in the module it comes from. What `grafana.py` could not read of the dashboards is unknown, never "not used".

How long an entity's history is kept is answered in one place, `retention_rules.py` (`coordinator.rules`): the standard, the entity's own setting, the rules that reach it. That module only reads, so every part may ask it. So do `findings.py` (`coordinator.findings`: what is left over, what a backup plan would delete, what a repack needs) and `usage_lookup.py` (`coordinator.usage`: what uses an entity). What changes these settings is in `retention.py`, `group_rules.py` and `tiers.py`; what then deletes is in `purge.py` (at once, after a confirmation), `retention.py` and `standard_run.py` (every night).

Two things to know when you change this path:

- **Nothing reads the database before Home Assistant has started** (`database_ready`), so a slow recorder does not hold up the start.
- **A recorder schema that is not the expected one** (`database.SCHEMA_NEEDS`) switches the analysis and Storage Manager's own SQL off.

## From a click to a deletion

```mermaid
flowchart TB
    P["Panel, repair issue"] --> PV["Preview and confirmation"]
    A["Action, button"]
    C["Clock<br/>only what a person set up"]

    PV --> L
    A --> L
    L["Lock<br/>one change at a time"] --> S["Safety chain<br/>space, integrity"]
    S -- "a step fails" --> X["No row is deleted"]
    S --> U["Undo file<br/>or full backup"] --> DB[("Recorder<br/>database")]
    L --> F["Files from<br/>the catalogue"]
    L --> B["Local backups"]
    PV --> K["Own lock and Undo file<br/>influx_keep.py"] --> I[("InfluxDB 1, 2")]
    C --> W["Lock, damage check"] --> DB
    C --> B
    C --> I
```

The parts of the way to the recorder database:

| Step | Where | What it does |
|---|---|---|
| Preview | `async_preview`, `dry_run` | What was shown is what goes: a cleanup takes the `plan_id` of its preview, a retention change the entities it named (`expect`) |
| Lock | `coordinator.lock` | One change to the database at a time, from the safety chain to the last row |
| Safety chain | `safety.py` | Checks the space and the integrity, and makes the full backup when there is no Undo file; raises `SafetyError` when a step fails |
| Undo file | `undo_files.async_protect` | Saves the rows; falls back to the full backup, or stops when neither is possible. The options decide which of the two is wanted |
| Running note | `store.async_mark_running` | After a restart in the middle, the activity still has the entry with its Undo |
| Activity | `store.log` | Says what went, and offers Undo |

**The emergency path**, when the disk is nearly full, has no room for a backup or an Undo file. It keeps the space and integrity steps, deletes in small steps, and needs a confirmation of its own. It and the runs by the clock go on when the running note cannot be saved; a change with an Undo file stops then, before the first row.

**The deletion itself** goes one of two ways:

- **Through Home Assistant**, where it offers one: the actions `recorder.purge` and `recorder.purge_entities`, and the recorder's `async_clear_statistics`.
- **With own SQL**, where it does not: in chunks on the recorder thread (`recorder_tasks.py`), so recording goes on in between.

## Where deleting is allowed

Only the modules in these tables delete. **A new place that deletes is a change to this page**, and goes through the steps above. `scripts/check_consistency.py` refuses a module that deletes and is not named here.

### In the recorder database

| What goes | Module | Started by | Undo, with the targeted backup on |
|---|---|---|---|
| History, statistics and events chosen in a cleanup | `cleanup.py` | Panel, action | yes |
| History beyond the retention, and attributes nothing uses | `cleanup.py`, `unused_attributes.py` | Panel, action | no |
| History past a shorter tier or rule | `purge.py` (for `retention.py`, `group_rules.py` and `settings_copy.py`), then `retention.py` | Panel, action `set_retention`; then every hour or night | when applied |
| Events past the rule for their type | `event_retention.py` | Panel; then every night | when applied |
| Long-term statistics past their age | `statistics_age.py` | Panel (through `cleanup.py`); then every night | when applied |
| Everything past the standard or its own longer time, while something is kept longer (single entities, or a rule for a device, room, kind of sensor or integration) | `standard_run.py` | Every day, in place of Home Assistant's own purge | no |
| History of archived entities past their time | `influx_archive.py`, with `influx_check.py` | Panel (through `purge.py`); then every night, only what InfluxDB has confirmed value by value | when applied |
| Hours compiled after a statistic was switched off | `unused_statistics.py` | Start and every day | no |
| The old name of a statistic moved to its successor | `statistic_move.py` | Panel | yes |
| Hours a rescue or a move had added, also those of an old entity | `rescue.py` (joined by `rescue_successors.py`), `statistic_move.py` | Undo | |

`meter_jumps.py` deletes nothing, but it changes totals: after a look and a yes in the panel, with Undo.

The SQL for this is in `database.py`, `undo.py` and the modules named. A repack (`repack.py`) deletes no rows.

### Outside the database

| What goes | Module | Limits |
|---|---|---|
| Files and caches | `files.py` | Only `HOG_DEFINITIONS`, inside the config folder; no Undo |
| Local copies of backups | `backups.py`, called by `cleanup.py` and `thinning.py` | Through Home Assistant's backup manager; no Undo |
| Older small backups, and those of a `create_backup` series | `small_backups.py` | Per location, only after a new one is stored there, only its own; no Undo |
| Docker images nothing uses | `disk.py` | Through the Supervisor's repair |
| Values in InfluxDB 1 and 2 past their time | `influx_keep.py`, `influx_points.py` | Only what Home Assistant sent; never the copied statistics. Undo when applied, up to a limit; none for the nightly run |
| The dashboard Storage Manager made in Grafana | `grafana.py` | Only that one, by its own id; no Undo, it can be created again |

`retention.py`, `standard_run.py` and `shortening.py` leave archived entities out of their own runs (`InfluxArchive.hold_back` and `split`), so none of these runs deletes their history without the comparison. The exception is Home Assistant's own purge, nightly or started by a cleanup (`cleanup.py`, target `purge`): it cannot leave out entities. The preview of that cleanup names the archived entities InfluxDB has not confirmed (`InfluxArchive.unproven`).

InfluxDB has steps of its own in `influx_keep.py`: a preview, an Undo file and a lock, but not the safety chain, which is about the recorder database.

**Its own files** Storage Manager also removes: Undo files past 14 days or beyond 1 GB, and one that could not be finished (`undo.py`, `undo_files.py`), working copies of a rescue (`rescue.py`, `rescue_backups.py`, `rescue_influx.py`, `rescue_sources.py`, `salvage.py`), its package files (`recorder_config.py`, `influx_filter.py`), and its stored data when the integration is removed (`__init__.py`).

### Without a person

These runs start by the clock (`timed_runs.py`). Each deletes only what a person set up before, and names it in the activity. One that deletes in the recorder database waits while that is damaged.

| When | Run | When the database is damaged | In the activity |
|---|---|---|---|
| hourly, :17 | Retention _last hour only_ | waits | one entry a day |
| hourly, :52 | Small backup, when one is due | keeps older ones that hold the database | yes |
| start and 04:37 | Statistics switched off | waits | yes |
| 04:37 | The standard, while entities are kept longer | waits | yes |
| 04:37 | Nightly: retention | waits | yes |
| 04:37 | Nightly: statistics by age | waits | yes |
| 04:37 | Nightly: events by type | waits | yes |
| 04:37 | Nightly: local backups | keeps all | yes |
| 04:37, and hourly after a failure | History of archived entities | waits | yes |
| 05:07 | Values in InfluxDB | waits, they may be the only good copy | yes |

## What is stored where

| File in the config folder | Holds |
|---|---|
| `.storage/storage_manager.data` | Rules, settings, the activity, the running note |
| `.storage/storage_manager.data.analysis` | The last analysis; can be rebuilt at any time |
| `.storage/storage_manager.data.settings` | Earlier states of the rules and settings |
| `.storage/storage_manager.folders` | The last results of the folder explorer |
| `.storage/storage_manager/undo/` | Undo files |
| Package files in the packages folder | Recorder settings, and what goes to InfluxDB; `configuration.yaml` is never written |
