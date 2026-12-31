# Supported systems and known limitations

What works on which installation and database, and what Storage Manager cannot do.

## Installations and databases

- **Home Assistant OS and Supervised**: everything.
- **Container and Core**: everything except the disk breakdown by area, app sizes, and the Docker cleanup, which need the Supervisor. Apps and folders in backups need it as well.

The whole test suite runs in CI on SQLite, MariaDB 10.11 and 11.4, MySQL 8.4 and PostgreSQL 14, 16 and 17. A pull request runs on SQLite, MariaDB 10.11 and PostgreSQL 14; the others follow every night and before every release.

| Function | SQLite | MariaDB, MySQL, PostgreSQL |
| --- | --- | --- |
| Analysis per entity, map, heatmap | tested | tested; MariaDB and MySQL report table sizes as estimates |
| Retention (entity, device, integration, event type) | tested | tested |
| Deleting statistics, events, dead entities; moving statistics; undo | tested | tested |
| Statistics check | tested | tested |
| Integrity check | tested | not available |
| Making the file smaller with little space | tested | not available; Home Assistant's own repack |
| Free-space check before deleting | this disk | on another machine: only what is written here (backup, undo file); the MariaDB app or a database on localhost counts as this disk, and the safety backup includes the app |

A large database is covered by [load tests](load-tests.md) with ten million state rows (SQLite).

## Retention and history

- **Last hour only** still writes the data and removes it hourly. Use **Don't record** to avoid the writes.
- **When is data written?** and _who wrote when_ count only the rows still in the database. Hours older than the recorder's retention are shown as gone, and entities with a shorter retention have fewer rows there.
- **Dead entities** are only those that are `unavailable`. Entities that stay `unknown` are not listed, because many are `unknown` on purpose.
- **Entities disabled as dead** show as _disabled by the user_: Home Assistant has no separate marker for an integration doing it.
- **Undo** gives rows new ids, so the link from a state to the state before it (`old_state_id`) is not restored. Home Assistant does not need it for history or statistics.
- **Home Assistant's own options per entity** (`recorder/entity_options`) are read-only so far. Storage Manager will switch to them once they can be written.

## Databases and sizes

- **Sizes can be estimates.** Some SQLite builds (for example on Home Assistant OS) have no `dbstat`: sizes are then scaled to the bytes in use in the file, and the split between tables stays an estimate. Home Assistant's own report has no sizes then either. MariaDB and MySQL report table sizes only as estimates.
- **Only for SQLite**: the integrity check and the choice of repack. MariaDB, MySQL, and PostgreSQL use Home Assistant's own repack.
- **Database servers**: Storage Manager cannot see their free space, and Home Assistant's backups do not contain them. Back them up yourself.
- **The folder explorer** reads up to 200,000 entries per scan and shows the logical size of files, not the space on disk.

## Long-term statistics

- **Moving a statistic to a successor** needs the same unit and kind, no hour that is in both, and a day since it was last written. For anything else use **Settings > Tools > Statistics**.
- **A damaged database gives back only hourly statistics**, of sensors that have a statistic today with the same unit and kind (renamed ones are followed).
  - The history of single changes, 5-minute values, events, and statistics an integration writes itself stay in the copy.
  - The last minutes before the damage can be missing, because the write-ahead file put aside with the copy is not read.
  - Only the copies Home Assistant puts aside itself (SQLite) can be read, not backups or other old database files.
- **Much older statistics wait for your yes.** The nightly run deletes only statistics that passed the age limit in the last weeks. One with much older rows (imported, taken over from a predecessor, or no longer in the Energy dashboard) gets a repair issue instead.
- **Deleting long-term statistics by age** removes the older periods from statistics cards and the Energy dashboard for good. Undo covers only the first run, not what the nightly run deletes afterwards.
- **A wrong first hour from before 2.1.0.** Up to 2.1.0b2, the first hour kept of a meter shows its whole total as use. With the limits still on, the next nightly run puts that right. With the limits off, set the value of that hour to 0 under **Settings > Tools > Statistics** (**Developer tools > Statistics** before 2026.8), with _Adjust sum_.
- **Older hours imported after the limit deleted some** can show a jump where they begin: the total carried on is newer than they are.
- **Imported statistics** (such as the old years of a meter) stay out of the cleanup when Storage Manager recognizes them. It misses single imported hours, some imports made before Home Assistant 2025.1, and imported values that replaced existing hours, when they carry no name. See [Imported statistics](how-it-works.md#imported-statistics).

## InfluxDB

- **History and the Energy dashboard** read only Home Assistant's own database. Charts from InfluxDB come from Grafana, which Storage Manager can set up.
- **Only the hourly long-term statistics are copied.** The history recorded before you connected InfluxDB is copied only for entities you archive; from then on Home Assistant sends the live values itself. The 5-minute statistics are not copied.
- **After a time without InfluxDB** only values that Home Assistant recorded are added afterwards. An interruption shorter than 15 seconds can go unnoticed.
- **An entity named one by one in your YAML** cannot be switched off in the panel. Take it out there first.
- **While Home Assistant's InfluxDB integration reloads** after a switch, it can miss a value. It takes a moment, five seconds after the last switch.
- **The size of InfluxDB 3** and its growth are not shown: it does not tell them.
- **There is no way back yet** from InfluxDB into Home Assistant, and no Undo for what is deleted there by others or every night by age. Shortening the time in the panel has an Undo for 14 days, up to 5 million values and as far as the 1 GB for all Undo files goes.
- **Archived history** is not shown by Home Assistant any more: single values older than the days kept there need another program, such as Grafana. Entities without long-term statistics have no curve in Home Assistant for that time. *Unavailable* and *unknown* are not sent to InfluxDB by Home Assistant, so they are not in the archive. Attributes are there as far as they are sent. Storage Manager does not bring archived values back.
- **While InfluxDB is away for days,** Home Assistant's own purge can delete values that are not in the archive yet. The panel names the day.
- **A statistic deleted or corrected in Home Assistant**: a correction is copied over; an hour or a whole statistic deleted there stays in InfluxDB.
- **When the retention in InfluxDB is limited**, older hours are not copied. The panel says so.
- **InfluxDB 2 connected with `api_version: 1`** does not say how long it keeps values. The page then says *as set on the server* instead of a time, and nothing can be archived there. With `api_version: 2` and a token that may read the bucket, the time is shown.
- **Refused values** are found by the state an entity has during the check. If InfluxDB takes this one and refused others before, they are not found.
- **InfluxDB 3 drops a whole write when it refuses one value in it**, also values of other entities sent in the same moment. These are not added later.
- **InfluxDB 3 cannot delete single values**, so there is no retention per entity for it.
- **InfluxDB 1 up to version 1.11 with several retention policies**: when two of them hold values of the same names, no time can be set, because InfluxDB would delete in all of them.
- **InfluxDB 3 Core** reads long periods slowly, and its first copy takes longest: 1 million hourly values took about 4 minutes, and 20 seconds with versions 1 and 2.
- **Tested** with InfluxDB 1.13.2, 2.10.3 and 3 Core 3.12.4 as plain servers, deleting with several retention policies also with 1.8.10 and 1.11.8, not with the InfluxDB apps of Home Assistant OS. Setting up both in one go was tested with InfluxDB 1.11.8 and 2.7.12 and Grafana 13.4.1. Installing the apps for InfluxDB 1 (6.0.1) and Grafana (13.1.0) was tested with the Supervisor on a plain Linux with Docker, not on Home Assistant OS.

## Grafana

- **Grafana can write to InfluxDB and delete there, unless it got an access that only reads.** It gets one with the InfluxDB app, and with InfluxDB 1 or 2 elsewhere when both are set up in the same go. An InfluxDB that is connected already, InfluxDB 3 Core and one that asks for no sign-in share the access of Home Assistant, which cannot create another one. If you add a data source of your own in Grafana with a user or token that only reads, Storage Manager uses that.
- **The search in the network** covers the 254 addresses around Home Assistant at the usual ports, over `http`. A server in another network (such as a VLAN), at another port or only over `https` is not found: enter its address. Home Assistant in Docker without `network_mode: host` sees only the network of Docker.
- **The chart on the page** is shown for the Grafana app only. A Grafana elsewhere opens in a tab of its own.
- **InfluxDB 3 Core** reads only a few days at once, so the dashboard starts with three days there.
- **Which entities your own dashboards show** is read from their queries. A dashboard that builds the names itself, such as with a variable, is not recognized; neither is a Grafana that is not set up here.

## Backup limits

- **The emergency kit and the restore test** can't be detected; you confirm them yourself in the panel.
- **The backup made before a deletion** goes to the locations of your automatic backups. Storage Manager thins out only the copies on this device; those at other locations stay until you delete them.

## Usage detection

- **Not seen**: templates and programs that build entity ids, and anything that reads from another machine or straight from the database (scripts elsewhere, a Grafana you have not [connected](how-it-works.md#charts-with-grafana)). Check those before shortening a history they read.
- **Node-RED and AppDaemon on Home Assistant OS** are usually not readable, because Home Assistant cannot open their app folders. The panel names these apps instead. See [Programs outside Home Assistant](how-it-works.md#programs-outside-home-assistant) for how to make them readable.
- **Other custom cards** (and custom features on a tile) keep their entities out of a **Don't record** rule, but not out of a shorter retention. Check them first.
- **Dashboards made by a strategy**, and cards inside auto-entities or decluttering cards, are not read. [History cards](how-it-works.md#history-cards) lists what is recognized and what is not.
