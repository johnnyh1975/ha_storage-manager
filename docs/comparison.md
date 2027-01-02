# Storage Manager compared with other tools

Several tools help with a full disk or a large recorder database in Home Assistant, and Home Assistant itself shows more since 2026.12. They answer different questions. This page sets them side by side, with what each one does and does not do, so you can pick the one that fits, which is not always Storage Manager.

**Who wrote this, and how.** This page is written by the maintainer of Storage Manager, so read it with that in mind. Every other tool was read from its source code, README, documentation, changelog and screenshots at the version below, on 15 and 16 December 2026; Database Doctor, Recorder Studio, History Cleaner and the newer versions of RS DB Hygiene Manager, GUI Recorder and Storage Monitor followed by 27 December, HA Housekeeper 2.7.0 on 29 December, RS DB Hygiene Manager 0.7.6 on 2 January 2027; the forum threads were read for reported behaviour. None of them was run here, except Home Assistant itself. "–" means the function was not found in the code or the documentation; it does not mean it is impossible. Tools change quickly: if something here is wrong or out of date, please [open an issue](https://github.com/johnnyh1975/ha_storage-manager/issues) and it will be corrected.

<details>
<summary>Versions read, with links to every tool</summary>

| Tool | Version read | Source |
|---|---|---|
| Storage Manager | 2.2.0 (31 Dec 2026); 2.3.0b1 (1 Jan 2027) is a public beta | [johnnyh1975/ha_storage-manager](https://github.com/johnnyh1975/ha_storage-manager) |
| Home Assistant | 2026.12 (Database card on the Storage page) | [release notes](https://www.home-assistant.io/blog/2026/12/02/release-202612/) |
| DB Storage Manager | 1.1.0 (11 Dec 2026) | [giuliodali/ha-db-storage-manager](https://github.com/giuliodali/ha-db-storage-manager) |
| RS DB Hygiene Manager | 0.7.6 (1 Jan 2027) | [Raketenschnecke/rs-db-hygiene-manager](https://github.com/Raketenschnecke/rs-db-hygiene-manager) |
| GUI Recorder | 0.8.44 (21 Dec 2026) | [martinandersen84/gui-recorder](https://github.com/martinandersen84/gui-recorder) (moved from ideaalab/gui-recorder) |
| HA Housekeeper | 2.7.0 (28 Dec 2026) | [bertel2020/HA-Housekeeper](https://github.com/bertel2020/HA-Housekeeper) |
| Database Doctor | 0.18.0 (22 Dec 2026) | [Clahen86/ha-database-doctor](https://github.com/Clahen86/ha-database-doctor) (called Energy Doctor before 0.8) |
| Recorder Expert | 1.1.0 (20 Mar 2026, no change since) | [doniuuu/ha_recorder_expert](https://github.com/doniuuu/ha_recorder_expert) |
| Storage Monitor | 5.4.7 (24 Dec 2026) | [MacSiem/ha-storage-monitor](https://github.com/MacSiem/ha-storage-monitor) |
| History Cleaner | 1.0.0-beta.1 (16 Dec 2026) | [lompi/ha-history-cleaner](https://github.com/lompi/ha-history-cleaner) |
| Recorder Studio | 0.6.0 (26 Nov 2026) | [r3mcos3/recorder-studio](https://github.com/r3mcos3/recorder-studio) |
| Disk Usage Explorer | 0.3.4 (5 Nov 2026) | [jeromelefeuvre/ha-disk-usage-explorer](https://github.com/jeromelefeuvre/ha-disk-usage-explorer) |

</details>

## Which one for what

| | You want to … | Take a look at |
|:-:|---|---|
| 👀 | only see what fills the database | Home Assistant itself, nothing to install |
| 🎚️ | switch recording on and off per entity and device | GUI Recorder, or Recorder Studio (SQLite) |
| 📝 | manage includes and excludes, also for the logbook | Recorder Expert |
| 🧮 | write detailed retention rules and work with tables | RS DB Hygiene Manager |
| 🏠 | look after the whole installation | HA Housekeeper |
| ⚡ | correct the Energy dashboard, or let Zigbee devices save less often | Database Doctor |
| 🗓️ | run several backup schedules from automations | Auto Backup |
| ☁️ | keep backups in Google Drive | Google Drive Backup |
| 📈 | clean up InfluxDB 1.x as well | History Cleaner (beta), or Storage Manager for values older than a time you set (InfluxDB 1 and 2) |
| 🗄️ | keep old history in InfluxDB | Storage Manager |
| 📊 | have a card with disk, apps and backups | Storage Monitor |
| 📁 | find the folders that take the space | Disk Usage Explorer |
| 🧹 | free space and keep it small, with preview, backup and undo | Storage Manager, or DB Storage Manager for the database alone |

**Goes well with Storage Manager:** [HA System Hub](https://github.com/juju35/ha-system-hub) looks after the rest of your system: updates, security, batteries, silent devices and broken references.

<details>
<summary>More about each choice, with its limits</summary>

- **You only want to see what fills the database:** Home Assistant 2026.12 does this itself (*Settings → System → Storage → Database*): size, tables, unused space and the entities by size. Nothing to install. The card does not change or delete anything; a click opens the entity's settings. Home Assistant itself purges history older than its retention every night and repacks the file once a month.
- **You want to switch recording on and off, also for a whole device, on one page:** GUI Recorder. It writes the recorder configuration for you; it has no retention per entity and deletes without a preview or a backup.
- **You only want to manage includes and excludes (also for the logbook) in a UI:** Recorder Expert, an app (add-on) that writes YAML files; it has not changed since March 2026.
- **You want a rule engine for the database and like to work with tables:** RS DB Hygiene Manager. The most detailed retention rules and a forecast of the database size over years; SQLite and Home Assistant OS or Supervised only, and it asks you to switch off Home Assistant's nightly purge.
- **You want to look after the whole installation (unavailable devices, automations, batteries, updates, security) and the database is one part of it:** HA Housekeeper. It measures and checks the database well and repairs meters; it does not set retention or exclusions and does not clean up files.
- **You want advice in plain words, wrong numbers in the Energy dashboard corrected, or Zigbee2MQTT devices that save less often:** Database Doctor. It suggests one cleanup of history nothing uses, corrects spikes and gaps with undo, and can keep fewer days per group or entity every night. A cleanup of history has no undo; it offers a full backup first. Error reports without names and, once a day, how it is set up go to its developer unless you switch that off; its README says so.
- **You want several backup schedules, exclusions by name and an expiry date per backup, and like to write automations:** [Auto Backup](https://github.com/jcwillox/hass-auto-backup) (source read as of 21 December 2026), not part of the tables below. Storage Manager has one more schedule for small backups, set in the panel, and an action with exclusions that keeps a number of its own backups; it has no expiry date per backup and no password per backup.
- **You want your backups in Google Drive, kept by day, week, month and year:** [Home Assistant Google Drive Backup](https://github.com/sabeechen/hassio-google-drive-backup) (0.112.1, source read on 26 December 2026), an app (add-on) not part of the tables below. By default it also counts backups other tools make, the small backups of Storage Manager included, and may delete older full ones to make room for them; its option `ignore_other_backups` leaves them out, but then the app uploads only its own backups, no longer the automatic ones of Home Assistant either. Storage Manager warns about this when both are in use, and says what helps.
- **You also write to InfluxDB 1.x and want to clean up there, or join a history there after a rename:** History Cleaner, a beta with a preview but without undo so far, for SQLite and MariaDB. It is not part of the tables below. Storage Manager deletes in InfluxDB 1 and 2 what is older than a time you set, with Undo when you set it. It also copies the long-term statistics there, archives old history, names values InfluxDB refuses, and sets up Grafana for charts ([how it works](how-it-works.md#long-term-data-in-influxdb)). It does not join histories there.
- **You use SQLite and want recording switches per device and entity with a guided move from existing settings:** Recorder Studio, also not part of the tables below. After the setup it applies changes without a restart, suggests noisy entities, estimates the size per entity and warns before the disk is full; it does not check whether a dashboard or an automation uses an entity, and deleting has no undo.
- **You want a dashboard card with disk, apps and backups, also for people who are not administrators:** Storage Monitor (read-only).
- **You want to see which folders take the space:** Disk Usage Explorer (read-only), or the folder explorer of Storage Manager or HA Housekeeper.
- **You want to free space and keep it small, with a preview, a backup and undo, from one place for the database, backups and files:** Storage Manager or, for the database alone, DB Storage Manager.

</details>

## At a glance

<details>
<summary>Kind, scope, databases, versions and languages of each tool</summary>

| | Storage Manager | Home Assistant | DB Storage Manager | RS DB Hygiene Manager | GUI Recorder | HA Housekeeper | Database Doctor | Recorder Expert | Storage Monitor | Disk Usage Explorer |
|---|---|---|---|---|---|---|---|---|---|---|
| Kind | integration with a panel | built in | integration with a panel | app (add-on) plus integration | integration with a panel | integration with a panel | integration with a panel | app (add-on) | dashboard card, optional integration | integration with a card |
| Scope | database, backups, files, folders, apps | database size, disk | recorder database | recorder database | recorder settings and exclusions | maintenance of the whole installation | recorder database, energy statistics, Zigbee2MQTT save rates, disk | recorder and logbook includes/excludes | disk, apps, backups | folder sizes |
| Changes data | yes | yes: its nightly purge, a monthly repack, the actions `recorder.purge` and `recorder.purge_entities` (settings in YAML) | yes | yes | yes | yes | yes | writes YAML | no | no |
| Installation types | all (disk breakdown, apps and Docker need the Supervisor) | all | no restriction found | Home Assistant OS and Supervised, 64-bit | no restriction found | no restriction found | no restriction found (disk breakdown needs the Supervisor) | Home Assistant OS and Supervised | card: Supervisor | no restriction found |
| Databases | SQLite, MariaDB, MySQL, PostgreSQL, each tested in CI | all the recorder supports | SQLite, MariaDB/MySQL, PostgreSQL (since 1.1.0; its README names no CI database matrix) | SQLite | SQLite, MariaDB, MySQL, PostgreSQL (CI: SQLite) | size on all three (no database CI matrix) | SQLite, MariaDB/MySQL, PostgreSQL (no database CI matrix) | – | – | – |
| Home Assistant from | 2025.12 | – | 2026.11 | 2026.10 | 2024.1 | 2026.8 | 2026.10 | not stated | 2025.2 | 2025.1 |
| Languages | 8 | all of Home Assistant's | English | German, English | English | 10 | 6 | English, Dutch, Polish | Polish, English | English, French |

</details>

## The database

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/comparison-database-dark.svg">
  <img src="images/comparison-database-light.svg" alt="Chart of the four tables below: which tool has which database function, fully, partly or not found" width="600">
</picture>

The chart shows the marks of the tables below. Do not count the marks to find a winner: the maintainer of Storage Manager chose the rows and judged what is a yes and what is partly, and some tools do other things on purpose. Rows where others are ahead are included on purpose; tell us if one is missing. The limits are in the tables.

✓ yes · ◐ partly · – not found

### Seeing what fills it

<details>
<summary>Ten functions in detail</summary>

| | Storage Manager | Home Assistant | DB Storage Manager | RS DB Hygiene Manager | GUI Recorder | HA Housekeeper | Database Doctor |
|---|---|---|---|---|---|---|---|
| Size per entity in bytes | ✓ | ✓ | ✓ | ◐ rows per entity and day, table sizes | ◐ rows | ✓ | ◐ estimated: its rows × the average size of a row |
| By integration and device | ✓ map, integration → device | – | ✓ treemap | ✓ sunburst, integration → device → entity | ◐ devices with their rows | ◐ share per integration | ◐ by group (energy, lights, signals, sensors, other) and device |
| Over time | ✓ write heatmap (7 days × 24 h), size chart with your changes, who wrote in a period | – | ✓ stacked size history, who wrote in a period | ✓ rows per day over 24 months with zoom | – | ✓ rows per day, busiest hour | ◐ size chart |
| Attributes that cost space | ✓ per attribute, how often it changes | – | ◐ attribute JSON in the inspector | ◐ attribute analysis | – | ✓ per attribute key | – |
| Forecast | ◐ disk full (range); per rule, the history its entities hold in the long run, before and after; the size in a year, with and without the recommendations | – | ◐ what-if for the global retention | ✓ database size per table and rule over years, with and without rules | – | ◐ growth per week | ✓ size with and without the cleanup, disk full |
| Statistics check (unit, state class, missing and duplicate hours) | ✓ | ◐ *Settings → Tools → Statistics*, in older versions *Developer tools → Statistics* (unit, state class, a sensor that is gone or no longer recorded; no missing or duplicate hours) | – | – | – | ✓ also gaps in the states | ◐ Home Assistant's own warnings, corrected in place; spikes and gaps in the Energy dashboard's statistics |
| Sudden heavy writers | ✓ health check and repair issue | – | – | ◐ rule type "heavy writers" | – | ✓ "storms" | – |
| A nightly purge that does not get through | ✓ health check and repair issue, with the reason where it can be told | – only an error in the log | – | – | – | ✓ a finding with the likely reason | ✓ health check, with a button that starts the purge again |
| Regular report | – | – | – | ✓ weekly status with a traffic light, as a ready mail for your automation | – | ◐ weekly comparison saved as a file by hand | ✓ short note every Monday, once switched on |
| Lists as a CSV file | – | – | – | ✓ dry run and selection | – | ✓ findings and inventory | – |

</details>

### Deciding

<details>
<summary>Six functions in detail</summary>

| | Storage Manager | DB Storage Manager | RS DB Hygiene Manager | GUI Recorder | HA Housekeeper | Database Doctor |
|---|---|---|---|---|---|---|
| Recommendations with a reason and the saving | ✓ | ✓ remove, disable, review, keep | ✓ by kind, integration and pattern | – | ◐ exclusion suggestions as YAML | ✓ one cleanup, and days to keep from the longest graph |
| Usage protection (dashboards, automations, helpers, Energy dashboard) | ✓ history cards, history helpers and the Energy dashboard protect; automations are only named, because they usually read the current value | ✓ | ◐ for its recommendations and the rule type "unused", also areas, floors, labels, blueprints; the rule check warns when a card, helper or automation needs more history than a rule keeps | – | ✓ | ✓ tells apart whether the history or only the current value is used; a *Never touch* mark per entity |
| Programs outside Home Assistant that use an entity | ✓ AppDaemon, Node-RED, NetDaemon, pyscript and the settings of apps, where their files can be read; names the others; the dashboards of a Grafana that is connected | – (says so in the panel) | ◐ pyscript and `python_scripts` | – | – (says so in the panel) | ✓ AppDaemon, Node-RED, NetDaemon, pyscript and the settings of apps, where they can be read; also names Grafana and access tokens in use |
| Explain why a retention applies to one entity | ✓ with the rules it overrides | – | ✓ with the rules it overrides | – | – | – |
| Days to keep taken from the longest graph | ◐ blocks a retention shorter than a history card shows, but does not suggest the days | – | ◐ warns when a rule keeps less than a card, helper or automation needs, and offers a rule for the entities without one | – | – | ✓ the longest graph plus two days, with the saving |
| Check all rules for ones without effect or in each other's way | – (only per entity) | – | ✓ also duplicate and dead patterns; offers solutions to accept, with the entities each one changes | – | – | – |

</details>

### Acting

<details>
<summary>Seventeen functions in detail</summary>

| | Storage Manager | Home Assistant | DB Storage Manager | RS DB Hygiene Manager | GUI Recorder | HA Housekeeper | Database Doctor |
|---|---|---|---|---|---|---|---|
| Retention per entity | ✓ any number of days from 1 to 3650, or the last hour only | ◐ `recorder.purge_entities` from your own automation | ✓ 1, 3, 5, 7 days | ✓ any period | – (by design) | ◐ shorten once, as a plan | ✓ after a cleanup or a recommendation, every night |
| Retention per device or integration | ✓ also for entities added later; rooms and kinds of sensor too, longer than the standard only | ◐ `recorder.purge_entities` by domain or pattern, from your own automation | – | ✓ also by pattern, kind of sensor, heavy writers, orphaned | – | – | – |
| Retention by kind of sensor, new sensors automatically | ✓ | – | – | ✓ | – | – | ◐ per group (energy, lights, signals, sensors, other), entities in use left out |
| Retention rules by name pattern | – | ◐ `recorder.purge_entities` with patterns, from your own automation | – | ✓ | – | – | – |
| Attributes kept shorter than the states | ◐ a lean copy without the costly attributes | – | – | ✓ | – | – | – |
| Events: delete by type, retention per type | ✓ both | ◐ exclude types in YAML | – | ✓ retention per type, with wildcards | ◐ exclude types | – | – |
| Long-term statistics by age | ✓ one age, the Energy dashboard separate, single ones kept forever | ◐ delete a time range of one statistic by hand, with a preview (2026.11) | ✓ the same, in 6-month steps, applied once a month | ✓ per rule | – | ◐ trim one statistic as a plan | – |
| Don't record, without editing YAML | ✓ per entity, and per device or integration as a rule, with *partly* shown per device; own package file (you add the packages line to `configuration.yaml` once, if it is missing) | – (YAML) | ◐ disables the entity | – | ✓ switch per entity and per device | ◐ YAML to copy | ◐ stops Zigbee2MQTT values at their source; YAML to copy for the rest |
| Dead entities (disable, delete history, check afterwards) | ✓ | – | ✓ | – | – | ✓ with a 14-day quarantine | ◐ deletes the history of entities that are gone and used nowhere |
| Statistic to its successor after a device swap | ✓ | – | – | ◐ copies the hours the new sensor lacks; not for meters or angles | – | ✓ (merging meters marked experimental) | – |
| Repair meter outliers | ◐ one kind (2.3 beta): a meter that showed 0 for a moment and was counted once more; corrects the hour, all later totals and the cost, with a preview and undo | ◐ adjust a sum, or delete the bad time range, in *Settings → Tools → Statistics* | – | – | – | ✓ | ✓ also gaps, with undo |
| Statistics back from a damaged database, a backup or another database | ✓ hourly statistics, also of meters, from a damaged database; from 2.3 (beta) also from a backup, encrypted or not, another database file or the copy in InfluxDB, into gaps too, and from a replaced or renamed entity to its successor; with a preview and undo | – | – | ✓ hourly statistics, also of meters, angles and deleted entities, from a backup, encrypted or not, a damaged or another database file, or your own CSV file, with a preview; undo only for hours it replaced, not for added ones | – | – | ✓ hourly statistics, from an unencrypted backup, a damaged or another database; shows first what it found and makes a backup, no undo |
| Rename an entity with its references | ◐ its own rules follow the new name | ◐ history and statistics move along | – | ◐ finds its rules that still use the old name and replaces it there | – | ✓ in automations, scripts, scenes and dashboards, with undo | – |
| Make devices send less often | – | – | – | – | – | – | ✓ Zigbee2MQTT devices with nothing but sensors, by profile, with undo |
| Attributes no history uses any more (a purge leaves them) | ✓ | – | – | ◐ those its own attribute rules set free | – | – | – |
| Make the database file smaller (repack) | ✓ on demand, also in small steps with little space | ✓ monthly, and with `recorder.purge` | ✓ after every nightly run | ◐ a sensor for the potential, repack by your own automation | ✓ optional after a purge | – | ✓ after a cleanup on SQLite, on demand on the others |
| Keeps Home Assistant's nightly purge on | ✓ | ✓ | ✓ | – asks to switch it off and to keep everything 10 years | ✓ | ✓ | ✓ |

</details>

### Safety

<details>
<summary>Five functions in detail</summary>

| | Storage Manager | Home Assistant | DB Storage Manager | RS DB Hygiene Manager | GUI Recorder | HA Housekeeper | Database Doctor |
|---|---|---|---|---|---|---|---|
| Preview before deleting | ◐ in the panel, and the run deletes only what the preview showed; a rule that reaches older history without a preview waits at least a day with a repair issue; the `cleanup` action and the *Safe cleanup* button select when they run | – | ✓ | ✓ plan and dry run, early warning before a rule first reaches data | – browser confirmation | ✓ plan with the end state | ✓ list with the reason per entity, checked again right before deleting; none for the nightly days per group |
| Backup before deleting | ✓ only the rows that go, full backup as fallback (none for outdated rows the nightly purge deletes anyway, none for the nightly runs or the emergency path) | – | ✓ only the rows that go | ◐ waits while a backup runs, recommends one | – | ✓ full backup, checked in the backup list | ◐ full backup, offered in the cleanup; stops if it does not hold the database |
| Undo of deleted rows | ◐ up to 14 days, not for the nightly runs or the emergency path | – | ◐ not for the nightly runs or the statistics limit | – (undo for replaced statistics) | – | – (undo for registry changes) | – (undo for corrected statistics and save rates) |
| Integrity check before writing (SQLite) | ✓ | ◐ at start after an unclean shutdown; a damaged file is moved aside | – | ✓ quick check before a deletion run started by hand, full check before one from Home Assistant and at night; damage blocks deleting | – | ✓ | – |
| Typed confirmation for large deletions | ✓ from 25 entities | – | ✓ above 25 entities | ◐ limits per run, master switch | – | ✓ a typed word, protection levels | – |

</details>

## Beyond the database

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/comparison-beyond-dark.svg">
  <img src="images/comparison-beyond-light.svg" alt="Chart of the table below: which tool has which function for disk, backups, files and notifications" width="600">
</picture>

<details>
<summary>Ten functions in detail</summary>

| | Storage Manager | Home Assistant | HA Housekeeper | Database Doctor | Storage Monitor | Disk Usage Explorer |
|---|---|---|---|---|---|---|
| Disk breakdown and "full in" | ✓ with a range | ◐ breakdown and a repair issue when space runs low (Supervisor) | ◐ with 7 days of history | ✓ breakdown (Supervisor), a message when something grows by gigabytes, forecast from the growth of the database | ✓ per file system | – |
| App sizes | ✓ with stopped apps and leftover folders | ◐ by area | ✓ | ✓ the biggest, with their growth | ✓ size of their data, measured when an administrator opens the list | – |
| Backup checks | ✓ with a button per finding; sees backups other tools make, names apps and folders that could not be saved, shows the age of the copy at each place, and helps to set up a missing location or schedule | ◐ a repair issue when an automatic backup fails | ✓ the most detailed | ◐ copies kept only on this device, automatic backups kept without limit, large contents | ◐ list | – |
| Thinning out local backups | ✓ once switched on (off by default): nightly by a daily, weekly and monthly schedule, also manual backups; never the only copy while *Only delete if stored elsewhere* is on (the default) | ◐ automatic backups only: keeps a number of them, or days (since 2025.1; per location in later versions) | ◐ its own backups only | ◐ can limit Home Assistant's automatic backups to 3; deletes old manual ones one by one, on a click | – | – |
| Cleaning up caches, logs, Docker images | ✓ catalogued paths only | – | – | ◐ text-to-speech cache and old logs, on a click | – | – |
| Folder sizes | ✓ map, largest files | – | ◐ largest under `/config` | ◐ largest under `/config` | – | ✓ |
| Emergency path for a full disk | ✓ | – | – | – | – | – |
| Dashboard card | ◐ none of its own: its sensors, with a [ready example](examples.md) of Home Assistant's own cards | – | ✓ ten cards | – | ✓ | ✓ |
| Notifications to phones | ✓ disk almost full or full soon, backups red, database damaged; once per problem, with a test | ◐ repair issues only | ✓ for new rule violations, and when a smoke detector, leak sensor or lock goes down (both off at first) | ◐ in Home Assistant only: something grew, wrong energy numbers, weekly report | ✓ disk almost full or full soon, each disk on its own, failed backup, with a test | – |
| View for users who are not administrators | ◐ its sensors on your own dashboards | – | ◐ the numbers on its cards | – | ◐ a sensor pair an administrator picks | – |

</details>

## Where others are ahead of Storage Manager

- **RS DB Hygiene Manager** has the richer rule model: patterns, heavy writers and orphaned entities as rule types, attributes kept shorter than the states, any number of days for states and statistics, a rule check that finds rules in each other's way, a forecast of the database size over years, and a weekly report as a ready mail. It also brings long-term statistics back from a backup, encrypted ones included, or from a damaged or another database file, and imports your own long-term data from a CSV file, even from before Home Assistant.
- **HA Housekeeper** covers far more than storage, shows its numbers on ten dashboard cards also to users who are not administrators, looks for wrong meter and temperature readings once a week and repairs them with a preview and undo, renames entities with all their references, finds gaps in the states, starts every new installation read-only, and offers saved table views with CSV export.
- **Database Doctor** corrects spikes, negative hours and gaps in the Energy dashboard with undo, lets Zigbee2MQTT devices send less often, recommends the days to keep from the longest graph, names Grafana and access tokens as possible readers, brings hourly statistics back from an unencrypted backup or another database, guides a move from SQLite to MariaDB, and can explain your database in plain words with an AI entity you choose.
- **GUI Recorder** keeps the recording switches of every entity and device on one page.
- **DB Storage Manager** shows the size history stacked, including the space its undo files take, and watches the whole integration after dead entities are disabled.
- **Storage Monitor** has dashboard cards in several sizes and measures several disks, each with its own forecast and notification.
- **Recorder Expert** manages the logbook filters as well.
- **Home Assistant** shows the database size built in, without installing anything, and since 2026.11 deletes a bad time range of one statistic with a preview. Since 2025.1 it also keeps a set number of automatic backups (or days of them) and raises a repair issue when one fails, its action `recorder.purge_entities` lets your own automation keep single entities shorter, and it repacks the database file by itself once a month.

## What only Storage Manager does, of the tools above

- One cleanup with one preview across the database, backups, files and Docker images. Database Doctor shows the database, backups, files and apps in one panel as well, with a button for each.
- Undo together with an integrity check before deleting: DB Storage Manager has undo but no integrity check, HA Housekeeper and RS DB Hygiene Manager an integrity check but no undo of deleted rows.
- Thinning out all local backups, once switched on (off by default), by a daily, weekly and monthly schedule, manual ones included (HA Housekeeper thins only its own), without deleting the only copy (with *Only delete if stored elsewhere*, on by default), holding every backup while the database is damaged, and keeping the backup made before a change of the last 14 days.
- An emergency path for a nearly full disk.
- Retention per entity, device, room, integration, kind of sensor and event type while Home Assistant's own nightly purge stays on.
- An accessibility check of every page in the light and dark theme on every change (HA Housekeeper has an optional one; none was found in the tests of the others).
