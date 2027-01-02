# How it works

This page explains what Storage Manager does behind the panel. For what each page does, see [The panel, page by page](panel.md).

## Data updates

| What | When |
|---|---|
| Disk usage | every 15 minutes (configurable) |
| Backups | hourly, and at once when a backup finishes |
| App sizes | every 10 minutes |
| File scan | every 6 hours |
| Database analysis | nightly and on demand |
| Nightly maintenance | at 04:37, right after Home Assistant's own nightly purge |
| Sign of life from InfluxDB, when connected | every 15 seconds |
| Copy to InfluxDB, when switched on | at 7 minutes past each hour; everything is compared at 05:07 |
| Comparison with InfluxDB and shortening of archived history | with the nightly maintenance; every hour after a failure |
| Retention in InfluxDB, when set | every night at 05:07 |
| Look for values InfluxDB refuses, when connected | every night at 05:07 |

**The database analysis** runs in the recorder's own database executor, in steps with progress and **Stop**, so it does not block Home Assistant. It calibrates its estimates with the real table sizes (SQLite `dbstat`, MariaDB and MySQL `information_schema`, PostgreSQL `pg_total_relation_size`).

**Home Assistant's own database report** (`recorder/database_usage`, Home Assistant 2026.12 and newer) gives the bytes per entity and per statistic, where it exists, so they match what Home Assistant shows:

- They are taken from it after each analysis. Storage Manager asks Home Assistant to measure again at most once an hour, because that measurement reads the database. Opening a page never starts one.
- If Home Assistant already holds a report (after **Calculate** on its Database card), the map shows its sizes before the first own analysis.
- The analysis keeps what the report does not have: rows per day, the newest row, attributes, and recommendations.

## Retention

Retention is enforced with `recorder.purge_entities`: hourly for _last hour only_, nightly for the other tiers, right after Home Assistant's own nightly purge. These tiers shorten the global retention; for longer ones see [Keeping history longer](#keeping-history-longer).

**The most exact rule wins**, in this order:

1. the entity's own tier or exclusion, or **Standard, even against rules**,
2. the rule of its device,
3. the longest of the rules of its room, its kind of sensor and its integration,
4. the standard.

Under **Rules > Keep longer or shorter**, *What if two rules fit?* shows this order. A rule reaches entities added later too. Rooms and kinds of sensor can only be kept longer than the standard; devices, integrations and entities also shorter. Rooms are the areas of Home Assistant: an entity's own area counts, otherwise that of its device. A removed device or area takes its rule along.

**What stays at the standard**: an entity a dashboard card or a history helper (statistics, history stats, filter) reads for longer, and every entity whose use cannot be read.

**A new or shorter rule** for a device or an integration deletes what it no longer keeps right away, after a preview and the safety steps, with Undo. When a safety step stops, the rule is not set. The dialog shows how much history its entities hold in the long run, so far and after the change.

**A rule that reaches older history without such a preview** waits at least a day first, and a repair issue names those entities. This happens when an entity moves to a device with a rule, when a dashboard card no longer reads it for longer, or when an entity leaves the room or loses the device or kind of sensor that kept it longer. The day counts only while Home Assistant runs, so a notice is not missed while it is off. For the last case the Rules page also offers to keep its time as its own. New entities with young history are not held.

**Long-term statistics** (hourly mean, min, max, and sum) are kept by Home Assistant regardless; Storage Manager can limit them by age.

## Keeping history longer

Home Assistant has one number of days for everything (`purge_keep_days`). When you keep an entity, a device, a room, a kind of sensor or an integration longer than that (up to 3650 days), Storage Manager does two things:

- It raises that number in its package file to the longest choice.
- Every day at 04:37 it deletes what the standard no longer keeps: the states of everything else, and all events and 5-minute statistics. It does so also with the nightly maintenance switched off, because Home Assistant would have done it.

What is kept longer keeps its states. Logbook entries that come from events, such as a triggered automation, go with the standard.

Good to know:

- Choosing it deletes nothing. It takes effect with the next restart, or at once when Home Assistant already runs with a number that is large enough; history already deleted does not come back.
- Home Assistant's own nightly purge stays on. If Storage Manager stops running or is removed, nothing is lost: the database grows until everything has the age of the longest choice. To go back, set the number in the package file.
- Going back to the standard or to a shorter time shows what goes, with a backup of these rows and Undo.
- With Home Assistant's nightly purge switched off (`auto_purge: false`) nothing is deleted here either: everything stays.
- An Undo of _back to the standard_ needs a restart the same day, before Home Assistant's purge at 04:12; the panel says so.

### When your own configuration.yaml sets the number

With `purge_keep_days` in your own `configuration.yaml` (or without the packages line) that number is yours to change:

1. Choose the longer time and save it.
2. The panel then shows what to write: the longest time you chose, for example `purge_keep_days: 365` under `recorder:`.
3. Write it and restart. Until the restart nothing changes.

- Your number until then stays the standard for everything else, and you can change it under **Rules > Recorder settings**.
- Only make the number larger, do not delete the line: without it Home Assistant keeps 10 days.
- A number the panel did not ask for applies to everything.
- If you remove Storage Manager, set the line back to your own number.

### Before you go back to 2.0

2.0 does not know longer times. It would write the package file without the raised number, and Home Assistant would delete the older history the night after the next restart.

- **Set the retention** under **Rules > Recorder settings** to your longest time and restart. This is not needed when your own `configuration.yaml` holds the number.
- **Statistics you keep forever** are safe at first: 2.0 finds the age limits not confirmed and cuts nothing until you confirm them there. From then on it cuts these as well.
- **Small backups with the database** count as full ones in 2.0. With **Thin out local copies** on they can take the day of a complete one here, so switch the thinning or the small backups off first.
- **Backups you keep** are ordinary ones for 2.0, 2.1.0b1 and 2.1.0b2: thinning can delete them, and so can the number of small backups. Switch both off first, or store a copy elsewhere.
- **The first hour of a meter** after an age limit shows its whole total as use again there, because these versions delete the total that is carried on. 2.1.0b1 and 2.1.0b2 ask first, with a repair issue about much older statistics.

## Events by type

Excluding an event type only stops new ones. Existing rows can be deleted right away, and a retention per event type (7, 3 or 1 day) deletes what is older when you set it (preview, safety steps, Undo) and then every night.

## Before deleting from the database

Before it deletes, Storage Manager goes through these steps. If any fails, nothing is deleted.

1. **Schema**: the recorder schema is the expected one.
2. **Free space**: room for the deletion plus the targeted backup, or the size of your last backup with the database when a full one is needed. For a database on another machine only what is written here counts.
3. **Integrity** (SQLite): the full integrity check. A clean result is reused for three days. When the full check takes too long, SQLite's quicker `quick_check` runs instead. A check that cannot run or runs out of time stops the deletion too.
4. **Backup**: it saves what goes.

The activity names the backup and what was deleted. [Data safety and Undo](data-safety.md) says what is saved in which case.

## Preview and cleanup are bound

The preview stores what it found and returns a plan id. The cleanup with that id deletes only what the plan lists and is still valid when it runs.

- A plan is valid for 15 minutes and is used once. Only a run the safety chain stopped can be repeated with it.
- Event deletion stops at the newest event when the cleanup starts.
- The `cleanup` action has no preview; it selects when it runs, with the same safety chain.

## Targeted backup and undo

**The backup.** Storage Manager reads the rows it is about to delete: states with their attributes, long-term and short-term statistics with their metadata, events with their data. It writes them to a compressed file under `.storage/storage_manager/undo/`, then reads the file back to check it is complete. With more than 5 million rows, or too little space, the full backup runs instead. Files are kept 14 days and 1 GB at most; they are part of Home Assistant's own backups.

**Undo brings back the rows.** It runs on the recorder thread and matches entity ids, attributes, statistic metadata, and event types to what the database holds now. Rows that exist already are skipped, so undoing twice adds nothing, and what was recorded since stays.

**Undo brings back the settings.** It enables dead entities again, switches statistics back on, and puts back retention tiers and rules you did not change since. One that would hand entities to a shorter rule set since stays as it is, and the Undo dialog says so. An example is a tier of their own over a newer one-day rule for their integration.

**Special cases:**

- An entity renamed in the meantime gets its rows and settings back under its new id.
- After a Home Assistant update that changed the schema, the columns are matched. Only a file that lacks a column the current schema needs is refused.
- Undo first waits for a purge of the recorder still running, up to five minutes; otherwise it refuses and changes nothing.
- It checks the free space: about the room the rows take again in the file plus a margin (for a database server only the margin here).
- When a restart cuts an Undo short, the settings it puts back are applied at the next start, before any run could delete the restored rows again. **Undo** once more brings back the rest.

## A statistic to its successor

**Which statistic can move**: only one whose sensor Home Assistant no longer knows, that has not been written for a day, and only once Home Assistant has started. So a YAML sensor whose integration did not load is not taken for gone.

**Which successor fits**: a sensor with a state class of the same kind (meter or average) and the same unit.

- When it has no statistic yet, the old one is renamed to it.
- When it has one, the old hours are put in front of the new ones. No hour may be in both.

**A meter runs on without a drop.** Home Assistant continues a sum from the newest 5-minute row, so the successor's sums are raised by the old total. Without 5-minute rows of its own, one row carrying the old total and the current reading is added.

The Energy dashboard is named in the preview when it still uses the old statistic.

**Undo**: both statistics are saved first. Undo puts the old hours back under the old name, removes the added row, and takes the raise off the new sums, also those compiled since. It is refused once the successor's statistic was deleted or created anew, or a statistic of the old name exists again.

## Bringing old statistics back

**Where from.** Any database file with long-term statistics in the configuration folder counts, except the one in use: the damaged one Home Assistant put aside (`home-assistant_v2.db.corrupt.…`), or an older one you put there, for example from before a move. The one that reaches closest to today's hours comes first. Links to files elsewhere are left out. **Backups** of this installation that hold the database count too, at every location Home Assistant knows.

**Out of a backup** only the database is taken, as a temporary copy that is deleted after the reading. It needs as much free space as the database; when there is too little, it stops before writing anything. An encrypted backup is opened by Home Assistant's own code: first with the key Home Assistant has, and if that does not fit, with the one you type. That key is used for the reading only and is not stored. The backup is never changed.

**Out of InfluxDB.** With the [copy of the long-term statistics](#long-term-data-in-influxdb) switched on before the loss, the lost hours are still there. Only the time in which hours are missing today is asked for, and nothing is written to InfluxDB. Each hour is taken with the unit and the name it had then, so a renamed entity gets its own hours back. When Home Assistant began anew more than once, the sums of a meter are joined there too. The live values Home Assistant's own integration sends are not used, only the hours of this copy.

**Reading it.** Storage Manager reads the file in small pieces and skips only the pages that are broken. In tests with simulated damage a broken page cost only the rows on it. The file is only read, never changed. When a `-wal` file lies beside it, its newest hours are in there; then a temporary copy with both is read, which needs the size of the two as free space for a while. You can stop the reading at any time.

**The preview** says how many hours come back for which statistics, what stays empty, what is lost, and what does not come back.

**Writing the hours.** They go into the database one statistic at a time on the recorder thread:

- only where today's statistic is of the same kind; another unit of the same quantity, such as Wh and kWh, is converted,
- only where hours are missing, before the first one and in gaps, so no hour of today is replaced,
- without hours beyond your limits for long-term statistics.

**Meters.** Their sums started at 0 again after the damage. Today's sums are raised by the old total and what the meter counted in between, so the Energy dashboard shows no jump. When the reading does not fit (the meter was reset or replaced), nothing is made up for the time in between.

One case cannot be told apart: a device that was replaced within the missing time, under the **same entity name**, and whose new reading is a little higher than the old one. The difference then shows once as use in the first hour after the gap. Home Assistant counts such a swap the same way.

**Old entities and their successor.** Hours of an entity that no longer exists come back once you choose which entity of today goes on for it:

- They fill only the time before the successor's first own hour, never a gap later on. What the successor measured itself is not touched.
- The readings of two devices say nothing about each other, so they are never compared: the old total simply ends where the next one begins, and nothing is counted for the time in between.
- Several old ones can have the same successor. Where two of them ran at the same time, the newer one counts from its first hour. One that lies entirely within the time of another brings nothing.
- The preview points out what may speak against a choice: a use per day that is far from today's, or a different role on the Energy dashboard, such as grid consumption and return to grid.
- The costs of an old meter are a statistic of their own and need a successor of their own.

Only entities whose unit fits are offered. One that is brand new appears after its first full hour.

**Undo** takes exactly these hours out again. When it is cut off (a full disk, a restart), press it once more and it carries on where it stopped.

## The statistics check

The statistics check uses Home Assistant's own validation, the same as **Settings > Tools > Statistics** (**Developer tools > Statistics** before 2026.8). It lists the problems per statistic and links there to fix them.

- **Hours without any statistics** in the last 30 days are rare: after a restart Home Assistant compiles missed hours itself. A gap stays when it was off longer than the history reaches back, the compile failed, or the clock jumped. Home Assistant cannot fill it later, only another database that still has these hours can, such as a damaged copy (**Bring statistics back**); either way it explains a gap or a jump in an energy graph.
- **Duplicate hours** are counted only where the database lacks the unique index that prevents them.

## Wrong meter jumps

A meter that reports 0 (or anything far off) for a moment looks to Home Assistant like one that began anew: with the next right reading it counts the whole reading once more. One hour then shows years of use, and every total after it is too high.

**How one is found.** Once a day Storage Manager looks through the hourly statistics of all meters. An hour counts as a possible wrong jump only when all of this is true:

- the reading comes back to where it was within two days, while the total rose by about a whole reading,
- the use in that hour is more than five times the largest normal hour of this meter.

A large use alone is not enough, so a charging car or a washing machine is not reported. Meters that start at 0 every day by themselves, and those with fewer than 30 hours of use, are found less often or not at all.

**What you see.** **Database > Database health** lists each one with its hour. **Look** shows the hours around it now and once corrected, the use of that day and, where Home Assistant works out the cost of this meter itself, that of the cost. Nothing is corrected without your yes. If the hour is right, **This is right, do not report it again** takes it off the list; it stays under the ones you took for right.

![Possible wrong meter jumps, and one of them now and once corrected, light and dark (example data)](images/meter-jumps.png)

**The correction** takes the use that never was off all totals from that hour on. The hours before, the readings and the history stay as they are. The cost goes along when its step fits the price of the month before; where it cannot be told for sure, the dialog says that it stays. Costs from your own sensors and daily or monthly helpers made from the meter are not corrected. With the [copy in InfluxDB](#long-term-data-in-influxdb) switched on, the corrected totals get there with the next daily comparison.

**Undo** adds exactly this amount again, for 14 days, and leaves a statistic alone that was changed since.

## Is the nightly purge stuck?

Every night at 04:12 Home Assistant deletes what is older than its number of days. When that fails, the database grows although nothing records more.

**How it is noticed.** After every analysis Storage Manager looks at the oldest state or event. A repair issue and **Database health** report it when that is more than three days older than it should be, still is two days later, and the old rows do not get fewer.

![Database health with a stuck nightly cleanup: the oldest history against what is set, the reason, and what to do (example data)](images/stuck-cleanup.png)

**The reason** is named where it can be told:

- the database is damaged,
- the disk is almost full,
- Home Assistant was off at 04:12 or stopped within two hours in the last three nights.

Any other reason, usually an error of the recorder, is only in Home Assistant's log.

**Limits.** The number of days is the one the recorder runs with, so what you keep longer on purpose is not reported. While you keep something for a year, a stuck purge shows only once rows are older than that year. With `auto_purge: false` nothing is checked.

## Long-term statistics by age

Home Assistant has no purge for long-term statistics. Storage Manager deletes rows of the hourly `statistics` table older than the limit, in chunks on the recorder thread, separately for the statistics the Energy dashboard reads and for all others.

- **The first run** goes through the preview, the safety chain, and a targeted backup. After that the nightly run keeps the limit.
- **Keep long-term statistics forever** in the detail sheet leaves a statistic out of every limit. When you take that back, the nightly run waits until you apply the limits once more.
- **The use of a meter stays right.** Home Assistant works out the use of an hour from the total of the hour before, and counts from 0 when there is none: without more, the first hour kept would show the whole total as use. So Storage Manager leaves one row per meter with the last deleted total, dated 1 January 1971. It moves on with every run, and Undo takes it away again. A chart that reaches back to 1971 shows the total there.

## Long-term data in InfluxDB

What it looks like: [The panel, page by page](panel.md#database-what-fills-it).

Home Assistant's own InfluxDB integration sends the live values of your entities, never the long-term statistics. Storage Manager adds those.

**As an app, with one click.** With the Supervisor, Storage Manager looks for the app of InfluxDB 1. Is there none, *Install and set up* installs it, starts it, creates the database and a user for Home Assistant, and connects Home Assistant. Nobody has to enter a password: these two are created through the app's own administrator page, which Home Assistant opens through the Supervisor. Grafana can be set up in the same go. Each step shows on the page; one that fails says why and can be tried again. You can leave the page meanwhile. Before Home Assistant 2026.3, the panel shows the lines for `configuration.yaml` at the end.

**Setting up a server of your own.** Choose *I already have one* and enter the address, or [search the network](#finding-a-server-in-the-network). Storage Manager asks the server which version it is, signs in once with what you enter, and creates what is missing:

| | InfluxDB 1 | InfluxDB 2 | InfluxDB 3 Core |
|---|---|---|---|
| You enter | an administrator's name and password | a token for everything, or name and password of the first user of a new server | a token |
| Created | the database and a user for it alone | the bucket and a token for it alone | the database |
| Home Assistant stores | the new user | the new token | the token you entered |

An existing database or user is not changed. When Home Assistant does not accept the connection, the new user or token is taken back. The sign-in is stored by Home Assistant's integration, not by Storage Manager. Before Home Assistant 2026.3 that integration has no dialog: the panel then shows the lines for `configuration.yaml`.

For a new server, version 1 is recommended. Over the same 1.3 million points, the daily mean of one sensor over two years took 10 ms with version 1, 22 ms with version 2 and 3.5 s with version 3 Core.

**Already set up?** Then nothing needs to be done. The page reads your `influxdb:` lines from `configuration.yaml`, `!include` files and packages, and says in words what they mean. It counts the entities with Home Assistant's own filter. Since 2026.3 Home Assistant takes the address and the sign-in over from the file once; after that only the filter, the names, the tags and the number of retries in the file count. The file is only read, and the page shows no user name, password or token.

Before 2026.3, the lines need an address. Without `host:`, Home Assistant sends to a server of InfluxDB Cloud with `api_version: 2`; Storage Manager connects only to an address you entered, and the page asks for the line. For InfluxDB Cloud it is the host name of your account's address, without `https://`.

**The copy** goes through time in steps of 15 days, the newest first. For each step both databases say how many hours a statistic has and what they add up to. Where that differs, the hours are compared one by one; what is missing or different is written, then read again to check it.

- Seven minutes past each hour the new hours follow, and at 5:07 everything is compared.
- The hours go into the measurement `ha_statistics`, with the tag `statistic_id` and the fields `mean`, `min`, `max`, `sum`, `state`, `mean_weight`, `last_reset` and `unit`. The time is the start of the hour.
- **Nothing is deleted.** What goes in Home Assistant, by an age limit or by hand, stays in InfluxDB.
- **After a rename** the earlier hours are copied under the new entity id as well. The old series stays.
- While Home Assistant's database is damaged, nothing is copied, so that the damage does not overwrite good values.

**What goes to InfluxDB** is one list with a switch for each entity, by device. Home Assistant has no picture for a device, so the one shown is worked out from its name, its integration and its entities. A switch that is on is sent; off means that no new values are added, and what InfluxDB has stays. The same switch is in the entity's sheet. Below each entity stands why it is sent or not. *New* finds what came in the last 30 days, *Changed* what you switched, and *Suggestions* what writes much and is of little use there: entities that mostly repeat the same value, technical values and times without long-term statistics, and entities that are there under ever new names for less than a day.

Storage Manager keeps your switches in a file of its own beside the recorder's, `packages/storage_manager_influxdb.yaml`. It stands beside your own `influxdb:` lines and holds only what differs from them; Home Assistant adds both up. Your `configuration.yaml` is only read. Two things it cannot override: an entity your lines name one by one below `include:` stays on, and in some versions of Home Assistant one named below `exclude:` beside domains or patterns stays off. The page then shows the line to delete. Without a packages folder nothing can be switched, and the panel shows the lines to enter yourself.

Five seconds after the last switch the file is written and Home Assistant's integration reloaded; before 2026.3 it takes a restart of Home Assistant. An entity switched off and on again before that changes nothing. Within an hour, the values in between are added from Home Assistant's history. After a longer time the gap stays: off was meant.

**New devices.** Without a filter everything new is sent by itself; with one, what its domains and patterns let through. You can add rooms and labels: everything in them comes along, looked at every hour. Without a filter of your own you can also send only chosen rooms, labels and entities. This choice covers the copied long-term statistics too. Beside a filter in YAML it is about the copy alone. Statistics without an entity, such as imported ones, are always copied.

The same file holds what the page sets for sending less, below.

**Sending less.** With every value Home Assistant sends all attributes of the entity. *Send less* leaves out those that only describe it: `friendly_name`, `icon`, `device_class`, `state_class`, `entity_picture`, `attribution`, `supported_features`, `options`, `restored` and `editable`. Times are stored to the millisecond instead of the nanosecond. Every measured value and every other attribute stays. With 100 sensors that write a value a minute, four attributes less made InfluxDB 1 grow by 63 % less and InfluxDB 2 by 62 %. What it brings for you is an estimate at first, and measured after a week. A dashboard that looks for the display name no longer finds new values. What is stored already does not change, and the switch works in both directions.

**Without a connection.** Home Assistant drops values it cannot send. Storage Manager asks InfluxDB for a sign of life every 15 seconds. When it is back, the history recorded in the meantime is sent once more, with the same names, tags and times, so nothing is there twice. The attributes are those the recorder kept, so an attribute it leaves out is missing in what is added. This works as far as Home Assistant's history has the values: entities the recorder leaves out stay missing, and so can an interruption shorter than 15 seconds. `max_retries` is not set, because since 2026.12 Home Assistant waits for the retries when it stops: 100 seconds with three of them while InfluxDB was away, 3 seconds without.

<a id="refused-values"></a>
**Refused values.** In InfluxDB the first value decides whether a field of a table holds numbers or text. When another program or another entity wrote something else there, InfluxDB refuses the value. With InfluxDB 1 Home Assistant writes this to its log; with 2 and 3 it says nothing.

![Values InfluxDB refuses: the notice, the list with the reasons, and the entity's sheet before and after leaving out the attribute (example data)](images/influxdb-refused.png)

- **How it is found.** Every night, and with *Check now*, Storage Manager asks InfluxDB for the newest value of each entity. Where that is older than the entity's state, it sends the state once more, exactly as Home Assistant does. If it is refused, the answer names the reason.
- **An attribute is the cause:** *Leave attribute out* adds it to `ignore_attributes` in Storage Manager's own file. It is then missing in InfluxDB for all entities. What Home Assistant still has of the refused values is sent afterwards. *Send again* takes it back. Before Home Assistant 2026.3 it applies after a restart of Home Assistant; the missing values follow with the next look at night.
- **The value itself is the cause:** let the other program write to a database of its own. InfluxDB 1 and 2 decide anew for each shard, by default every week, so the values then arrive by themselves. InfluxDB 3 keeps the kind until the table is deleted.
- **A limit in InfluxDB is reached,** for example the number of series it allows: raise that limit in the configuration of InfluxDB, or send fewer entities. For any other reason the page shows the words of InfluxDB.
- When values arrive again, what was missed is added from Home Assistant's history.

**The size** is read once a day. InfluxDB 1 tells it to an administrator, and to others unless its debug pages are closed; InfluxDB 2 tells it under `/metrics`; InfluxDB 3 has no such figure. InfluxDB packs its files by the week, so the growth is taken from a whole week.

**How long InfluxDB keeps values.** On its own InfluxDB keeps everything for ever. Under *Rules* you can set a time for all entities, and in an entity's sheet one of its own, also *Forever*. InfluxDB 1 and 2 can do this; InfluxDB 3 cannot delete single values, so nothing is offered there.

- **A shorter time** first shows how many values of how many entities go, and which of them have no long-term statistics that would cover the time. It also asks when nothing is that old yet, because the nights delete from then on. Nothing is deleted before you confirm.
- **Undo for 14 days**: the values are saved before they are deleted. With more than 5 million values, or when the 1 GB for all Undo files together is not enough, this is not possible; the dialog then says that they go for good and asks for a tick.
- **Every night** what has become too old is deleted, without Undo. The activity names it, also when the run broke off half way. While Home Assistant's own database is damaged, the nights wait: InfluxDB may then hold the only good values. InfluxDB deletes table by table; with a thousand of them and years of data this can take some minutes.
- **Only what Home Assistant sent goes**: values with its tags `domain` and `entity_id`, with your own tags from the `influxdb:` lines, and in a table named as Home Assistant names it: by unit, by entity or by your own naming lines. What you condensed into other tables stays, also with the same tags, and so do the copied long-term statistics and values of other programs. Within a table of Home Assistant three more kinds stay: values with a tag Home Assistant does not give them, for example from a second Home Assistant that has a tag of its own; points with neither `value` nor `state`; and, in this table, all values of an entity that has such points too, because InfluxDB cannot tell the two apart when it deletes. That is looked at when you confirm a time, among what is too old by then, and the nights keep to it until you confirm one again. Such points themselves are never deleted. The question names all of this. A value without a tag you set only later counts as yours. Two Home Assistants that write to one database without tags of their own cannot be told apart.
- **Only in the retention policy Home Assistant writes to** (InfluxDB 1). Up to version 1.11 InfluxDB cannot delete in a single policy. When another one holds values of the same names, nothing is deleted there and the page says why.
- **Only when InfluxDB says clearly what is there.** With InfluxDB 2 the name of the bucket must lead to the bucket Home Assistant writes to. A mapping (DBRP) can lead elsewhere, for example after an upgrade from InfluxDB 1. And an answer InfluxDB cuts short (`max-row-limit`) counts as none. In both cases nothing is deleted and the page says why.
- **The times pause until you confirm them again** when the database or your own tags change, and when no night has deleted anything for more than 60 days. While `configuration.yaml` cannot be read, or the clocks of Home Assistant and InfluxDB are more than 6 hours apart, nothing is deleted either.
- **Undo needs the same address.** When the address or the database changes in Home Assistant, an earlier Undo no longer writes there.
- **What Undo brought back** is not deleted by the next nights. It goes only when you confirm a shorter time again.
- **Renamed entities** keep their time. A shorter time that a former entity left on the new name is removed.
- After a restart in between, or when InfluxDB does not answer, a confirmed deletion goes on the next night.

![The question before InfluxDB is shortened: what goes and can be undone, the size before and after, and what long-term statistics still cover (example data)](images/influxdb-keep.png)

## Archive old history

The database of Home Assistant grows with the single values of a few busy sensors. *Archive history* under **Database > Long-term data** moves the old ones to InfluxDB: Home Assistant keeps the last 1, 3 or 7 days, InfluxDB keeps everything.

![Archiving: choosing entities, the copy confirmed, the question before Home Assistant keeps less, and how it looks afterwards (example data)](images/influxdb-archive.png)

1. **Switch on** the entities. *Worth it* lists the few that free most. What Home Assistant recorded is compared with InfluxDB, and what is missing there is sent. Nothing is deleted by this. An entity that was not sent to InfluxDB is sent from now on.
2. **Shorten in Home Assistant.** The preview says how much gets free, what goes for good and which entities stay as they are, and why. This first deletion has an Undo for 14 days, as far as the safety steps allow it.
3. **From then on for good.** What gets older than the days you chose goes in the nightly maintenance. This has no Undo; the values are in the archive.

**How a value is confirmed.** Every value Home Assistant recorded is turned into the point Home Assistant's InfluxDB integration would send, and looked up in InfluxDB: same entity, same time, same value. What is missing is sent and looked up once more. An entity with even one missing value stays as it is in Home Assistant, and the page names it. The comparison is made anew before every deletion, not only once.

**What stays longer.** An entity whose history a helper or a program outside Home Assistant reads is not shortened. One a dashboard shows for more days keeps these days. When the use cannot be determined, nothing is shortened.

**An own time.** The shorter time counts as the entity's own time in Home Assistant, so it goes before rules for its device or integration. An entity that someone keeps longer than the standard is not proposed under *Worth it*, and the preview names it with the time it had so far. Switching archiving off gives the entity back the time it had. When InfluxDB has not confirmed every value, older history waited in Home Assistant and would then go: the question names it in red, and needs a tick. A rule that keeps the last hour only means one day for an archived entity, compared first. When you choose an even shorter time for an archived entity elsewhere, or load settings with one, that preview says how much goes the next night, once InfluxDB has it. What is in the archive stays there.

**When InfluxDB does not answer,** Storage Manager deletes nothing of the archived entities. It tries again every hour and reports a repair after a day. A single value InfluxDB does not take is reported at once when Home Assistant's own purge reaches it within three days. But Home Assistant's own purge does not know the archive: it deletes what is older than the standard, usually 10 days. The page names the day from which values could be lost that way. While single entities are kept longer than the standard, Storage Manager does the purge itself and waits there too.

![InfluxDB does not answer: what waits and until when that is safe; the InfluxDB part of an entity's sheet; and the question before the archive is kept shorter (example data)](images/influxdb-archive-more.png)

**In InfluxDB** archived entities have a time of their own under *Rules*, *Forever* at first. The time for all entities does not touch them, also after archiving was switched off, until you give the entity a time in its sheet. When the archive has a shorter time than the entity had in InfluxDB so far, switching it on asks first, because older values there go. If the InfluxDB server deletes by age itself, archiving cannot be switched on, and the page says how to lift that.

## Charts with Grafana

Home Assistant draws charts only from its own database. Grafana draws them from InfluxDB, also for years Home Assistant no longer holds.

**Finding it.** Storage Manager looks for the Grafana app, and otherwise for a Grafana on the machine of Home Assistant or of InfluxDB and at the names `grafana` and `grafana.local`. It asks only whether one answers there, without signing in and only in a private network. You can also enter an address or [search the network](#finding-a-server-in-the-network). Is there none, and Home Assistant has the Supervisor, *Install and set up* installs the app and starts it. While InfluxDB is not connected yet, both are offered together; the steps of both stand in one list, and when Grafana fails, InfluxDB stays connected and you go on with Grafana alone.

**Before you install the apps:** they come from the Home Assistant Community Apps, run all the time and use memory. Right after the start, without data and as plain containers, Grafana 13.3 took about 260 MB of it and InfluxDB 1.13 about 30 MB; with your data it is more. On the disk about 3 GB and 1 GB have to be free, otherwise the button stays off. Once InfluxDB is connected, Home Assistant sends all its live values there until you choose what to send. You can remove the apps under **Settings > Apps**.

**What it adds** to Grafana:

- **A data source** for the InfluxDB Home Assistant sends to. One that is there already is used as it is, with the rights it has. A new one gets an access of its own that can only read, where one can be created: with the InfluxDB app at any time, with InfluxDB 1 or 2 elsewhere only when both are set up in the same go, because only then an administrator is signed in. Otherwise it gets the same access as Home Assistant, with which Grafana could also write and delete. The page says which before you begin, and under *Access and details* what it came to.
- **A dashboard**, *Long-term data*: the latest value, the single values, the copied long-term statistics and the states as text of one entity, which you choose on top. InfluxDB knows `sensor.plug` and `switch.plug` by the same name; both are then shown, each named by its domain. Your own dashboards stay as they are; if one has this title already, the new one is named *Long-term data (Storage Manager)*.

At the end Grafana is asked for values, so that you know they arrive.

**Signing in.** The app takes its documented standard sign-in from inside Home Assistant, once you press the button; no port has to be open. If you replaced that user, or Grafana runs elsewhere, you sign in once. Storage Manager creates a service account named *Storage Manager* with the role Editor and keeps only its token. When you set it up again, the token before is deleted. A token you enter is used for the same and not kept. The one that is kept is stored in Home Assistant's `.storage` folder like other sign-ins, and is left out of the diagnostics and of the saved settings.

**Looking at it.** With the app, the chart is on the page **Database > Long-term data**, *Open in Grafana* shows the whole dashboard inside Home Assistant, an entity's sheet leads to it with that entity chosen, and *Archive history* links to it as well. A Grafana elsewhere opens in a new tab.

**What your dashboards show.** Storage Manager reads the queries of your other dashboards every ten minutes at most. An entity they show from Home Assistant's own database counts as in use, like one in a history card. When you shorten the time in InfluxDB, the preview says how many of the entities your dashboards show from there. While Grafana was never read completely, that is unknown and said so: no entity counts as unused then, and the preview says that more may be affected. Without an access of its own Storage Manager cannot read them at all, and Grafana is named among the programs it cannot look into.

**Removing the dashboard** deletes only the one Storage Manager created. The app, the data source, the service account and everything in InfluxDB stay. The access of the service account stays valid: only an administrator can delete it, in Grafana under service accounts.

### Finding a server in the network

Without a click, only a few known names are asked: the machine of Home Assistant, `influxdb`, `influxdb.local`, `grafana` and `grafana.local`, and for Grafana the machine of InfluxDB. They are asked when the Database page, its page *Long-term data* or an entity's sheet is opened and the one looked for is not set up, and only when their address belongs to a private network.

*Search the network* tries the 254 addresses around Home Assistant (those that share the first three numbers with its own) at the usual ports: 8086 and 8181 for InfluxDB, 3000 for Grafana. Where something listens, it is asked without a sign-in whether it is InfluxDB or Grafana, which version, and for InfluxDB also whether it needs a sign-in (version 1 by asking for the list of databases, version 2 whether it has a first user). This takes about 5 to 10 seconds. It runs only when you press the button, nothing found is stored, and only addresses of a private network are searched.

The sign-ins you enter go only to the servers you chose. The administrator's sign-in to InfluxDB is kept in memory until Grafana is set up, for an hour at most, and never stored.

## Imported statistics

Statistics imported from elsewhere, such as the old years of a meter, look like the remains of a deleted sensor. Storage Manager tells them apart by:

- **their name**, which Home Assistant never writes for a sensor, or
- **when their hours were written**: an import writes many hours at once, a sensor one after the other, also when Home Assistant catches up after days off. This works for the integration **Import Statistics** too, which writes no name.

A statistic with such hours stays out of the cleanup as a whole, with the hours the sensor recorded itself. If you want it gone, delete it under **Settings > Tools > Statistics** (**Developer tools > Statistics** before 2026.8).

**Not recognized without a name:**

- a single hour,
- hours imported with a Home Assistant older than 2025.1, when they were less than about a month old at the import (or less than your retention, if that is longer),
- imported values that replaced hours already there.

A _dead entity_ you tick yourself goes with its whole statistic, imported hours included.

## Making the database file smaller

Purging frees space inside the database file; the file shrinks only after a repack. A repack deletes no history: it only gives the free space inside the file back to the disk.

Storage Manager reads the file's free pages and picks what fits:

- **Small steps**: almost no extra space. They need a one-time ordinary repack first, which converts the file.
- **An ordinary repack**: needs about twice the data that remains as free space, not twice the file.
- **A repack with the temporary copy in RAM.**

## Emergency path

Below 1 GB free the normal chain usually cannot run: it needs room for a backup. The emergency path then deletes the history of deleted entities and excluded event types in small steps, an entity or a chunk of events at a time.

- **It has no backup and no Undo.** It runs only after you type the number to confirm (from two items on).
- **It needs only 64 MB per step.** It reads the free space before every entity and before the events, and stops when the next step would go below that. The events then go in chunks without a new reading.
- **It is not offered** for a database on another machine or disk: deleting there frees nothing here.

## Usage detection

Usage detection covers:

- automations and scripts (switched-off ones listed separately),
- UI and YAML helpers,
- every card on every dashboard (UI and YAML mode) with its time span; a dashboard that cannot be read protects what a rule reaches,
- the Energy dashboard,
- literal mentions in YAML files.

### History cards

**Recognized**, with their time span including months, years, and a shift back in time:

- history graph, sensor, logbook, map, the trend graph on a tile card, statistics graph, and statistic,
- the custom cards mini-graph, ApexCharts (also offsets and span start), and history-explorer (also its default time offset).

A span Storage Manager cannot read protects the entity from every rule.

**Partly protected**: another custom card, or a custom feature on a tile, keeps its entities out of a **Don't record** rule, because it may draw history, but not out of a shorter retention. Check it first.

**Not read:**

- dashboards that Home Assistant generates by itself (strategies),
- ApexCharts templates (`config_templates`),
- wildcard entities, or entities added in the history-explorer card's own interface,
- cards inside auto-entities or decluttering cards.

For an entity that is not recorded, the history in its more-info dialog, on the History page, and in the Logbook stays empty too.

## Programs outside Home Assistant

**What is read:**

- AppDaemon, Node-RED, NetDaemon, pyscript, and `python_scripts`, when their folder is in the configuration folder or in `/share`.
- Predbat and EMHASS, by their settings files there.
- The settings of installed apps, asked from the Supervisor. They can hold passwords: only the ids of known entities are kept, in memory, and nothing of them is logged.

**What counts as reading history:**

- A file with a call that reads history marks the entities it names; in AppDaemon's `apps.yaml` those of the app that makes the call.
- In Node-RED it is the node, or its whole tab when the node gets the entity from a message.
- An AppDaemon app that calls another one (`get_app`, `dependencies`) counts like the one it calls. Node-RED tabs joined by link nodes or subflows count together.
- An entity named in an app's settings, because the app may read its history.

Such an entity is protected from every rule and recommendation. One that is only read for its current value counts as used.

**When rules wait.** The use counts as unknown while the Supervisor does not answer after a start, while a file or folder of such a program refuses to be read, and for a day after its folder vanished (a share that is not mounted).

**On Home Assistant OS** an app keeps its files in a folder of its own (`/addon_configs`) that Home Assistant itself cannot open. The flows of the Node-RED app and the AppDaemon app's own folder are therefore usually not readable:

- The panel names these apps instead, under **Recommendations** and **Cleanup**. You can hide that notice; it comes back when another such app is there, and the detail sheet always names them.
- **AppDaemon** is read when its apps are in the configuration folder (`appdaemon`, set with `app_dir`).
- **Node-RED** is read when you export the flows to `/share/node-red/flows.json`. Export them again after a change.
- Files over 2 MB (flows: 30 MB) are not read, and their program is named as well.
- **NetDaemon** is always named, because most of its apps use generated classes instead of entity ids.

## Renamed entities

Renamed entities keep their rules: retention, exclusion, switched-off statistics, dismissed recommendations and lean copies move to the new id. A shorter retention the new id still had from a deleted entity goes, so that it does not delete the history of the renamed one; an exclusion there stays. The activity names both.

## Schema guard

Storage Manager's own queries need certain tables and columns of the recorder. At every start, and before the functions that use them, it checks that they are there.

If a Home Assistant update renamed or removed one, these switch off with a repair issue and a note in the panel: the analysis, the cleanups in the database, the retention per event type, and the limit for long-term statistics. Backups, files, retention, the recorder settings, and undo keep working.

CI also runs the tests against the next Home Assistant with every change and every night.
