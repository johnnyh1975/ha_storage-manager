# Data safety and Undo

Storage Manager deletes data. This page says what protects you before a deletion, and what can be brought back after one. Every cleanup in the panel shows a preview first.

## Safe by design

| Before deleting | Undo |
|---|---|
| ![The preview says how much goes for good and how much Undo brings back; what goes for good needs a tick, and from 25 entities the number is typed (example data)](images/safety.png) | ![Undo brings the deleted rows back (example data)](images/undo.png) |

### Preview first

Every cleanup you start in the panel shows exactly what goes, and what you confirm is what is deleted. An entity that became an orphan after the preview, or a backup that arrived since, is left alone.

- **The fix flow of a repair issue** shows the sizes it frees and then deletes only what it summed up.
- **The `cleanup` action and the Safe cleanup button** have no preview: they select when they run, with the same safety chain. The button only removes files Home Assistant makes again by itself and, with the rotation on, local backup copies.

### The safety chain before the database

Before anything is deleted from the database, Storage Manager checks the free space, checks the integrity (SQLite), and makes a backup. If a step fails, nothing is deleted.

**What is saved** depends on two options, both on by default:

| Targeted backup | Back up before deleting | What happens |
|---|---|---|
| on | on | Only the rows that go are saved, and **Undo** brings them back for up to 14 days. Where that is not possible, a full backup with the database is made and verified first, and there is no Undo. |
| on | off | Only the rows that go are saved, with **Undo**. Where that is not possible, the deletion stops and says so. |
| off | on | A full backup with the database is made and verified first. There is no Undo. |
| off | off | Nothing is saved before deleting. The preview says so. |

**When the rows cannot be saved for Undo**: more than 5 million rows, too little space, or old history beyond the retention while Home Assistant's nightly cleanup is off.

**Old history beyond the retention** never goes into an Undo file:

- With Home Assistant's nightly cleanup on, it gets no copy, because Home Assistant deletes it that night anyway. The other steps keep their Undo.
- With that cleanup off, it needs the full backup. With **Back up before deleting from the database** off, such a cleanup stops and says so; **Continue without a backup** is your choice. With **Targeted backup** off as well, nothing is saved.

**A database that no backup of Home Assistant holds** cannot be protected by a full backup: MariaDB, MySQL, or PostgreSQL outside the MariaDB app, or a SQLite file outside the configuration folder. A deletion that would rely on a full backup stops and says so.

### Usage protection

History is protected when one of these reads it:

- a [dashboard card that Storage Manager recognizes](how-it-works.md#history-cards),
- a helper that reads history (statistics, history stats, or filter),
- the Energy dashboard,
- a program outside Home Assistant, such as AppDaemon or Node-RED (see [Programs outside Home Assistant](how-it-works.md#programs-outside-home-assistant)).

What the protection does:

- **Recommendations** never go below what is read, and statistics the Energy dashboard needs are never excluded.
- **The list of tiers in the panel** offers a shorter one locked: shorter than a dashboard shows, or shorter than the standard when a helper or a program outside Home Assistant reads the history. What is saved now can always be chosen again. Setting many entities at once leaves these out and says how many.
- **A rule per device or integration** leaves out an entity that something reads for longer. The panel names those entities.

An automation or a script usually reads only the current value. The panel names it with the recommendation, but it locks nothing. The action `storage_manager.set_retention` does what you tell it, without this protection.

**When Storage Manager is not sure, it waits.** These protect every entity a rule per device or integration would reach:

- a dashboard that cannot be read,
- a sudden fall in how many entities are used at all, by more than 30 %, for example while a dashboard is not loaded yet after a start. This ends when they are back, or when the fall is still there a day later. The rules then shorten at the earliest a day after that, with the next run.

The [`set_retention` action](actions.md#set-retention) does not apply this protection.

### A damaged database

A damaged database stops every deletion in the database and holds every backup, because an older backup may hold the last healthy database. Files and caches can still go.

When Home Assistant has put the damaged file aside and started a new one, the backups from right before, a day before, and a week before stay until you delete the damaged copy under **Cleanup**. Home Assistant deletes its automatic backups by its own number all the same. A cleanup that thins out backups checks the database first.

### Your configuration, files, and data

- **Your configuration stays yours.** Storage Manager never changes `configuration.yaml`; recorder settings go into a package file of its own. It deletes no automations, helpers, or devices: for those it links to where Home Assistant deletes them.
- **Only catalogued paths** are deleted from the disk, inside the config folder, never through symbolic links. A file to review (an old log, a damaged database copy) written after the scan you confirmed stays. Unknown large files are listed, never deleted.
- **In InfluxDB** (2.2 beta) nothing is deleted until you set a time and confirm it. Only values Home Assistant itself wrote there go, and when Storage Manager cannot be sure of that, it stops. See [How long InfluxDB keeps values](how-it-works.md#long-term-data-in-influxdb).
- **Archived history** (2.2 beta) is deleted by Storage Manager only after InfluxDB has confirmed every single value, each time anew. There are two exceptions. The states *unavailable* and *unknown* never get into InfluxDB and go with the rest. And Home Assistant's own purge does not know the archive: while InfluxDB does not answer, it can delete values that are not confirmed, usually after 10 days. The page names the day. A cleanup that deletes everything past the standard runs that same purge; its preview names the archived entities InfluxDB has not confirmed. See [Archive old history](how-it-works.md#archive-old-history).
- **Through Home Assistant**: backups are deleted through its backup manager, unused Docker images through the Supervisor.
- **Nothing leaves your installation** except your backups, which go to the locations you chose, the notifications you set up, and, when you connect them, the InfluxDB and the Grafana at the address you entered. *Search the network* asks the addresses in your home network, only when you press it. No cloud, no telemetry.

### After a start

- **History and statistics of deleted entities** are offered only once Home Assistant has started, because entities of integrations still loading look deleted. A statistic the Energy dashboard or a statistics card shows is never offered as deleted.
- **Rules per device and integration** wait ten minutes, so YAML helpers that read history are set up first.
- **An entity counts as _no longer provided_** only after a week without a real value.

## What Undo covers

These can be undone from the activity:

- deleted history of orphaned entities, dead entities, statistics, and events,
- long-term statistics by age (the first run),
- retention changes applied at once, also rules per device, room, kind of sensor, integration, and event type, and **Don't record** rules,
- the first shortening of archived history in Home Assistant,
- moved statistics,
- history deleted by [bringing back or loading settings](panel.md#save-and-transfer-settings); the rules of those entities go back too, all other settings you get back from the earlier state,
- statistics brought back from a damaged database,
- values deleted in InfluxDB when you set a shorter time, up to 5 million values; the time goes back too.

Undo works as long as the file is kept: up to 14 days, and 1 GB for all files together. A file older than 14 days goes first; one inside its days is never pushed out by a new one.

**The newer change first**: when statistics were brought back from a damaged database or moved to a successor, and the same statistics were changed again afterwards, Undo asks you to undo the newer change first. Otherwise the totals would be wrong. The message names the time of the newer change. When that one can no longer be undone, for example because its file is damaged, and it raised the totals, the older one cannot be undone either; the message says so.

Undo matches rows by entity and time (events by type and time). Rows that were there before it started are skipped, and rows sharing a time all come back.

### What cannot be undone

There is no Undo for:

- old history beyond the retention (**Clean up now**, or the `purge` target of the action). It is never in an Undo file, see [the safety chain](#the-safety-chain-before-the-database),
- leftover attributes (**Cleanup**, or the `unused_attributes` target of the action): no history hangs on them, so there is nothing to bring back and no backup is made,
- a deletion too large for the targeted backup, or one whose file would push out an earlier change's file inside its 14 days (a change already undone makes room),
- any deletion with the targeted backup switched off in the options, also with a full backup,
- a statistic move cut short by a restart before it was written,
- changing the global retention or switching the nightly cleanup on, also by loading settings: Home Assistant deletes that history itself (the panel asks first),
- the nightly runs (retention, statistics limits and event retention after the first time, old values in InfluxDB, and archived history that InfluxDB has confirmed) and the hourly run for _last hour only_,
- what a switched-off statistic compiled until the restart; it is cleared once after it,
- the daily deletion by the standard while something is kept longer,
- the emergency path,
- deleted backups and files.

Every run that deletes on its own is named in the activity; the hourly one once a day. A run that breaks off is named as failed: what it deleted until then is gone.

### How long restored rows stay

Rows come back with their old times, so the nightly runs can delete them again:

- **Home Assistant's nightly cleanup**, while it is on, deletes history, events, and 5-minute statistics older than the recorder's retention (10 days by default) the next night. An Undo of history therefore keeps only what the recorder still keeps. Long-term (hourly) statistics are not touched.
- **Storage Manager's nightly run** (the hourly run for _last hour only_) deletes restored history older than the entity's retention tier or rule at that time. This also applies to a tier the Undo left in place, because putting it back would hand the entity to a shorter rule set since.
- **Events** older than any rule for their event type in force then go again with the nightly run.

To keep the restored history of an entity, first set it to **Standard, even against rules**, or undo newer changes first.

The Undo dialog says what will go again. It counts the entities this concerns, also those of a rule per device or integration the Undo removes or leaves in place, and names the event types. An Undo stays offered again while its file is kept.
