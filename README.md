# Storage Manager for Home Assistant

[![Marketplace](https://img.shields.io/badge/Marketplace-custom%20repository-orange.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=johnnyh1975&repository=ha_storage-manager&category=integration)
[![Version](https://img.shields.io/badge/version-2.1.0b2-blue.svg)](https://github.com/johnnyh1975/ha_storage-manager/releases)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2025.12%2B-blue.svg)](https://www.home-assistant.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://github.com/johnnyh1975/ha_storage-manager/blob/main/LICENSE)
[![Downloads](https://img.shields.io/github/downloads/johnnyh1975/ha_storage-manager/total?label=downloads)](https://github.com/johnnyh1975/ha_storage-manager/releases)

[![Validate](https://github.com/johnnyh1975/ha_storage-manager/actions/workflows/validate.yml/badge.svg)](https://github.com/johnnyh1975/ha_storage-manager/actions/workflows/validate.yml)
[![Hassfest](https://github.com/johnnyh1975/ha_storage-manager/actions/workflows/hassfest.yml/badge.svg)](https://github.com/johnnyh1975/ha_storage-manager/actions/workflows/hassfest.yml)
[![HACS validation](https://github.com/johnnyh1975/ha_storage-manager/actions/workflows/hacs.yml/badge.svg)](https://github.com/johnnyh1975/ha_storage-manager/actions/workflows/hacs.yml)

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=johnnyh1975&repository=ha_storage-manager&category=integration)

**See what fills the disk of your Home Assistant, and free space without guesswork.** Storage Manager is a custom integration for [Home Assistant](https://www.home-assistant.io/) with a panel in the sidebar. It shows where the space goes, what can be freed, and what it costs, and does it for you: old history, backups, caches, and leftovers. Every cleanup in the panel has a preview, and most of what goes from the database can be brought back for up to 14 days ([what Undo covers](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/data-safety.md#what-undo-covers)).

![Storage Manager overview: free space, a forecast of when the disk is full, what can be freed and the next steps (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/overview.png)

## Why Storage Manager?

- **The disk is filling up.** See database, backups, apps, caches, logs, and folders in one place, with a forecast and a warning before the disk runs full, and free space after a preview.
- **The database keeps growing.** See in bytes, not row counts, which integration, device, and entity takes the space, when the database is written to, and what a shorter retention would save.
- **Some history matters more than the rest.** Set the retention per entity, device, or integration without YAML, on top of Home Assistant's own retention. Keep single entities for up to 2 years.
- **You want to know whether your backups protect you.** Get a verdict with the next step for every finding, small backups in between, and a number of copies per location.
- **A device was replaced, or the database was damaged.** Move a statistic to its successor, or bring the hourly values back from the damaged copy.

It is made for people who are not database experts: plain words, one page per question, and a suggestion with every finding. It is also [safe by design](#safe-by-design): it checks where an entity is used, shows a preview in the panel, and by default saves what a cleanup deletes from the database.

How it compares with Home Assistant's own database view and the other tools, including where they are ahead: [Storage Manager compared](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/comparison.md).

## Contents

- [Five pages](#five-pages)
- [Safe by design](#safe-by-design)
- [Supported installations and databases](#supported-installations-and-databases)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [Configuration](#configuration)
- [Configuration options](#configuration-options)
- [Supported functionality](#supported-functionality)
- [Actions](#actions)
- [Examples](#examples)
- [Data updates](#data-updates)
- [Known limitations](#known-limitations)
- [Troubleshooting](#troubleshooting)
- [Upgrading](#upgrading)
- [Removing the integration](#removing-the-integration)
- [Community and contributing](#community-and-contributing)

More pages:

- [The panel, page by page](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/panel.md)
- [Data safety and Undo](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/data-safety.md)
- [How it works](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/how-it-works.md)
- [Rules by kind of sensor](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/sensor-rules.md)
- [Upgrading and going back](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/upgrading.md)
- [Coming from another tool](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/coming-from-other-tools.md)
- [Storage Manager compared with other tools](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/comparison.md)
- [Feature status](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/feature-status.md)
- [Load tests](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/load-tests.md)

## Five pages

The panel in the sidebar has five pages, one per question. A status line on every page shows the free space, whether the backups protect, and the last action. More detail and pictures: [The panel, page by page](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/panel.md).

### Overview: how full is it, and what can go?

The picture at the top of this page shows it.

- **The disk as one bar**, with a forecast of when it is full.
- **What can be freed**, and the next steps with their size.
- **Explore folders**: what takes the space in your folders, as a map.
- **Emergency path** below 1 GB free, one step at a time.

### Cleanup: free space in one go

![Cleanup: steps grouped by whether they come back, with a summary, the disk before and after, and what is saved first (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/cleanup.png)

- **Grouped by whether it comes back**: most of the database with **Undo**, files and backups for good.
- **One preview** for the whole selection; nothing goes before you confirm.
- **Keep** a cache you want to have, such as announcements already made.
- **Bring statistics back** from a damaged database.

### Database: what fills it?

![The database as a map by integration; selecting one shows the devices (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/database.png)

- **A map in bytes** per integration, device, and entity.
- **Database health**, including the long-term statistics.
- **When is data written?**: new states per hour over the last week.
- **A detail sheet** per entity, with what costs the space and a suggestion.

### Rules: what applies for good

![Rules: how long things stay, as a ladder with one entity kept for a year, and the recommendations with their reason and saving (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/rules.png)

- **How long things stay**, per entity, device, integration, and event type.
- **Keep longer**: up to 2 years for single entities.
- **Recommendations** with their reason and saving.
- **Exclusions** and the recorder settings.

### Backups: do they protect?

![Backups: a verdict with every check, and the plan with how far back it takes you (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/backups.png)

- **A verdict** with the next step for every finding, also when another tool makes the backups.
- **Your backup plan**, with how far back it takes you.
- **Small backups in between**, every 1 to 12 hours, once you switch them on.
- **Thinning of local copies**, with a timeline of what stays and what goes.

### On a phone, and in your language

![The overview on a phone (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/mobile.png)

The panel speaks English, German, Spanish, French, Italian, Dutch, Polish, and Portuguese, and so do the options, repair issues, and actions. The panel follows the language set in your Home Assistant profile; a language it does not have falls back to English. Portuguese is European Portuguese: with Brazilian Portuguese set, the panel uses it and the integration's own texts (options, repairs) stay in English.

## Safe by design

| Before deleting | Undo |
|---|---|
| ![The preview names what goes (the first ten, then how many more) and the checks before anything is deleted; from 25 entities the number is typed to confirm (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/safety.png) | ![Undo brings the deleted rows back (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/undo.png) |

- **Preview first.** Every cleanup you start in the panel shows exactly what goes, and only what you confirm is deleted. The `cleanup` action and the **Safe cleanup** button have no preview.
- **A safety chain before the database.** It checks the free space and the integrity (SQLite) and, by default, saves exactly the rows that go. **Undo** brings them back for up to 14 days. Deleted backups and files do not come back, and neither does what the nightly runs delete.
- **Usage protection.** History that a dashboard, an automation, a helper, the Energy dashboard, or a program outside Home Assistant reads is protected. The `set_retention` action does not apply this protection.
- **A damaged database stops every deletion** in the database and holds every backup.
- **Your configuration stays yours.** Storage Manager never changes `configuration.yaml`; recorder settings go into a package file of its own.
- **Nothing leaves your installation** except your backups, which go to the locations you chose, and the notifications you set up. No cloud, no telemetry.

The full rules, their exceptions, and everything Undo does and does not cover are in [Data safety and Undo](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/data-safety.md).

## Supported installations and databases

- **Home Assistant OS and Supervised**: everything.
- **Container and Core**: everything except the disk breakdown by area, app sizes, and the Docker cleanup, which need the Supervisor. Apps and folders in backups need it as well.

### Databases

The whole test suite runs in CI on SQLite, MariaDB 10.11 and 11.4, MySQL 8.4 and PostgreSQL 14, 16 and 17.

| Function | SQLite | MariaDB, MySQL, PostgreSQL |
| --- | --- | --- |
| Analysis per entity, map, heatmap | tested | tested; MariaDB and MySQL report table sizes as estimates |
| Retention (entity, device, integration, event type) | tested | tested |
| Deleting statistics, events, dead entities; moving statistics; undo | tested | tested |
| Statistics check | tested | tested |
| Integrity check | tested | not available |
| Making the file smaller with little space | tested | not available; Home Assistant's own repack |
| Free-space check before deleting | this disk | on another machine: only what is written here (backup, undo file); the MariaDB app or a database on localhost counts as this disk, and the safety backup includes the app |

A large database is covered by [load tests](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/load-tests.md) with ten million state rows (SQLite).

## Prerequisites

- Home Assistant **2025.12** or newer (Storage Manager 2.0 needs 2026.10).
- The [recorder](https://www.home-assistant.io/integrations/recorder/) with SQLite (the default), MariaDB, MySQL, or PostgreSQL.
- An administrator account. The panel is for administrators only, see [Permissions](#permissions).

From Home Assistant 2026.12, Storage Manager also reads Home Assistant's own database report (the **Database** card under **Settings > System > Storage**), so its sizes match the ones Home Assistant shows. Older versions work without it.

## Installation

### Marketplace (Home Assistant 2026.11 and newer)

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=johnnyh1975&repository=ha_storage-manager&category=integration)

1. Select the button above. Or open **Settings > Marketplace > Add from link**, paste `https://github.com/johnnyh1975/ha_storage-manager` and choose **Integration**. The first time, the Marketplace asks you to connect GitHub.
2. Select **Install**, then **Restart Home Assistant**.
3. Add the integration (see [Configuration](#configuration)).

### HACS (Home Assistant 2025.12 to 2026.10)

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=johnnyh1975&repository=ha_storage-manager&category=integration)

1. Select the button, or search for **Storage Manager** in HACS.
2. Download **Storage Manager** and restart Home Assistant.
3. Add the integration (see [Configuration](#configuration)).

### Manual

Copy `custom_components/storage_manager` from the [latest release](https://github.com/johnnyh1975/ha_storage-manager/releases/latest) into `config/custom_components/` and restart Home Assistant. Then add the integration (see [Configuration](#configuration)).

## Configuration

[![Open your Home Assistant instance and start setting up Storage Manager.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=storage_manager)

To add the integration, select the button, or go to **Settings > Devices & services > Add integration > Storage Manager**. There is nothing to fill in.

### First steps

1. **Open Storage Manager** in the sidebar. The overview shows the disk and the backups at once; the first database analysis starts by itself and takes a few minutes on a large database. It only reads.
2. **Free space**: on **Cleanup**, leave the steps selected that you agree with and choose **Preview and free up**. Read the preview, then confirm.
3. **Keep it small**: on **Rules**, accept the recommendations you agree with and choose **Apply**. It shows what goes, then deletes it right away (with Undo); after that the retention is kept every night.
4. **Check your backups** on **Backups**: a red or yellow verdict says what to set up.

Storage Manager then runs by itself: the analysis every night, the retention and the backup thinning (when you switch it on) in the nightly maintenance, and a repair issue before the disk runs full.

If you choose **Don't record** for an entity and your configuration does not use packages yet, a repair issue shows the two lines to add (see [Recorder exclusions and packages](#recorder-exclusions-and-packages)).

## Configuration options

To change the options, go to **Settings > Devices & services > Storage Manager > Configure**, or select the cog in the panel. Changes apply at once without reloading the integration; only a new hour for the database analysis reloads it.

- **Warn below free space** (default: 15 %): A repair issue below this value.
- **Warn when full within** (default: 14 days): A repair issue from the growth trend.
- **Thin out local copies** (default: off): Thins out local backup copies every night with the nightly maintenance (needs that option on; listed in the activity; held while the database is damaged, and a backup made before a change of the last 14 days stays) and includes the rotation in the safe cleanup.
- **Keep daily / weekly / monthly** (default: 7 / 4 / 6): Rotation schedule for local copies.
- **Only delete if stored elsewhere** (default: on): Never deletes the only copy of a backup.
- **Back up before deleting from the database** (default: on): Creates and verifies a backup with the database first when the targeted backup is off or not possible; one made in the last 10 minutes is reused. Off: such a deletion stops (a cleanup asks whether to go on without a copy); with the targeted backup off as well, nothing is saved before deleting.
- **Nightly maintenance at 04:37** (default: on): Applies the retention (per entity, device, integration and event type), the limits for long-term statistics and the backup thinning every night and fires `storage_manager_nightly_run`. Switch it off to start `storage_manager.run_nightly` from your own automation instead. With neither, retention tiers, rules and statistics limits act only once, when you set them, and the backups are thinned out only by a cleanup; _last hour only_ still runs hourly.
- **Targeted backup with undo instead of a full backup** (default: on): For deleted history, statistics, dead entities, events, long-term statistics by age (the first run), retention changes applied at once, rules per device, integration and event type, and moved statistics, only the rows concerned are saved and can be brought back. Falls back to the full backup when that is not possible.
- **Update interval** (default: 15 min): How often the disk is read; backups are read hourly and when one finishes.
- **Daily database analysis at** (default: 3): The hour of the analysis (always at :05); it also runs on demand.
- **More folders for the folder explorer** (default: none): Absolute paths the folder explorer may also scan, for example a mounted drive. Read-only. `/`, `/proc`, `/sys`, `/dev`, `/run` and symbolic links are refused.
- **Send notifications to** (default: none): Phones (the Home Assistant app) or other notify services that get a message when the disk is almost full or full soon, the backup protection is red or the database is damaged. Each problem is announced once when it starts, again only after it was gone for a day, and not again after a restart; a phone opens Storage Manager from it (the panel is for administrators only). Three switches choose which kinds (all on), and **Send a test notification when saving** checks the choice.

### Recorder exclusions and packages

Home Assistant reads recorder filters only from YAML and only at startup. Storage Manager writes `packages/storage_manager.yaml`; packages merge lists, so your own `recorder:` block stays untouched. Lean copies you set up from the detail sheet also go into that file, under `template:`; they need a reload of the templates, not a restart. Storage Manager never changes your `configuration.yaml`. Without packages, a repair issue shows the lines to add yourself; once they are there, confirm the repair and restart:

```yaml
homeassistant:
  packages: !include_dir_named packages
```

A **Don't record** rule for a device or an integration writes its entities into the same file, also the ones added later (the nightly maintenance takes them in; each change needs a restart). Setting the rule deletes the history its entities have so far, after a preview and with Undo; an entity added later is only no longer recorded, and its older history goes with the standard retention. An entity that is not recorded gets no new long-term statistics either. An entity whose history a recognized dashboard card shows (see [Known limitations](#known-limitations)), that a history helper reads, whose long-term statistics the Energy dashboard or a statistics card needs, or that a custom card of another kind names stays recorded.

If your `configuration.yaml` already has a `homeassistant:` section, add only the `packages:` line under it. A recorder key you set yourself (in `configuration.yaml` or another package) is never written again and shows as locked in the panel.

## Supported functionality

### Sensors

- **Free disk space**: the free space on the disk.
- **Disk used**: the used share in percent.
- **Days until full**: when the disk is full at today's growth.
- **Growth per day**: how much the used space grows in a day.
- **Database size**: the size of the recorder's database.
- **Local backups**: the size of the backups on this device.
- **Reclaimable**: what can be freed.
- **Open recommendations**: their number, with their ids as an attribute.
- **Freed in total**: what Storage Manager has freed so far.
- **Last small backup**: the time of the last one, with its size and the last failure as the attributes `size_bytes` and `failed_at`. It appears once small backups are switched on.

### Binary sensors

- **Problem** (`binary_sensor.storage_manager_problem`): on while the disk is below the warning threshold, the backup protection is red, the database is damaged, or the small backups failed three times in a row. The attribute `problems` says which: `low_space`, `backups`, `database_damaged`, `small_backups`.

A sensor changing never starts a deletion: the sensors are there to notify you. For a message on your phone without an automation of your own, choose it under **Send notifications to** in the options.

### Buttons

- **Safe cleanup**: the same files as the `cleanup` action without targets and, with the rotation on, local backup copies, without a preview.
- **Analyze database**: runs the database analysis.
- **Make database file smaller**: gives free space inside the file back to the disk (deletes nothing).

### Repair issues

Storage Manager creates a repair issue for:

- low space and a disk that will be full soon (each with a fix flow that runs the safe cleanup),
- a damaged database,
- a nightly purge of Home Assistant that does not get through,
- sudden heavy writers,
- far fewer entities in use than before (rules wait),
- a rule about to shorten older history it has not reached before,
- a needed restart,
- missing packages,
- recorder settings of Storage Manager that Home Assistant does not use,
- old long-term statistics that wait for your yes,
- a recorder schema Storage Manager does not know,
- entities that went down after dead entities were disabled,
- after an update from 1.x with the rotation on, the nightly thinning waiting for your yes.

### Events

When the nightly maintenance is done (scheduled or by the action), Storage Manager fires the event `storage_manager_nightly_run` with `trigger` (`schedule` or `action`), `entities` (entities purged to their retention), `statistics_rows` (long-term statistics rows deleted by age), `event_rows` (events deleted by the retention per event type), `backups_bytes` (local backup copies thinned out, when the rotation is on), `seconds` and `errors` (empty when every step worked), and `interrupted: true` when a reload cut the run short.

### Permissions

Storage Manager is for administrators only, on purpose. It deletes history and backups, disables entities, changes the recorder settings, writes a package file and restarts Home Assistant, which only administrators may do elsewhere in Home Assistant too. Even looking would show too much: file names in `/media` and `/share`, backups and where they are kept, and which automations and YAML files use which entity.

| | Administrators | Other users |
|---|---|---|
| Panel | yes | not in the sidebar, and not loaded through its address |
| Its commands, reading and writing | yes | refused |
| Actions (`cleanup`, `set_retention`, `run_nightly`, `analyze_database`, `create_backup`) and buttons | yes | refused |
| Repair issues | yes | not shown (Home Assistant shows them to administrators only) |
| Sensors | yes | yes, like every entity |

Home Assistant has no permissions per entity, so every user can see the sensors. They hold numbers and the ids of the open recommendations, no names, paths or file contents. A test checks that the panel and every command refuse a user without admin rights. Automations may still call the actions: they run without a user, as Home Assistant's own administrator-only actions do.

An example card for everyone else in the household is under [Examples](#examples).

## Actions

Actions are for administrators; automations may call them. A sensor never starts a deletion; an action does, also when an automation calls it.

### Action: Clean up

The `storage_manager.cleanup` action cleans up and returns what was or would be freed.

- `targets` (optional): what to clean: `backups`, `files`, `orphans`, `statistics`, `purge`, `unused_statistics`, `events`, `unused_attributes`, `repack`, `docker`. Dead entities, moved statistics, and long-term statistics by age are only in the panel, with a selection and a preview.
- `dry_run` (optional, default `false`): only report what would be freed.

Without `targets`, the action runs the safe targets: files Home Assistant makes again by itself (the ESPHome build cache, the TTS cache, Zigbee2MQTT logs, core dumps; Home Assistant's own old logs are only listed for review) except those you keep, and the backups when the rotation is on. `orphans`, `statistics`, `unused_statistics` and `events` (events of types the recorder excludes) take everything that qualifies (imported statistics without new hours only in the panel, where you see them first), also statistics the panel leaves unticked because they could move to a successor. There is no preview: it selects when it runs, with the safety chain. Files and backups go first; when a safety step then stops the database part, the action fails with the reason and nothing is deleted from the database. `unused_statistics` switches the statistics off in the package file (it removes their `state_class` via `customize`); that takes effect after a restart, which a repair asks for. `backups` deletes nothing while the rotation is off in the options.

### Action: Analyze database

The `storage_manager.analyze_database` action runs the analysis and returns the 20 largest entities; while one runs, it waits for it and returns its result. It has no fields.

### Action: Set retention

The `storage_manager.set_retention` action sets how long the history of entities is kept.

- `entity_id` (required): the entities to change.
- `tier` (required): `default`, `7`, `3`, `1` (days), or `drop` (_last hour only_). The longer times (30 days to 2 years) are set only in the panel.
- `purge_now` (optional, default `true`): delete older history right away instead of at the next scheduled run.

Deleting older history goes through the safety chain and has Undo. It does not apply the usage protection the panel shows: a history a dashboard reads is shortened too. `tier: default` removes the entity's own tier, so a rule for its device or integration applies again. When a safety step stops it, the action fails and nothing is changed.

### Action: Run the nightly maintenance

The `storage_manager.run_nightly` action runs the nightly maintenance now and returns what it did. It has no fields.

### Action: Create a backup

The `storage_manager.create_backup` action makes a backup of everything minus what you exclude and returns where it is stored.

- `name` (optional): the name of the backup. Without one it gets the date and time.
- `exclude_addons` (optional): apps (add-ons) to leave out.
- `exclude_folders` (optional): folders to leave out: `share`, `media`, `local_addons`.
- `include_addons` (optional): take only these apps instead of all. Folders then only when listed too.
- `include_folders` (optional): take only these folders instead of all. Apps then only when listed too.
- `include_database` (optional, default `true`): with the database. Without it the backup is much smaller, but holds no history.
- `locations` (optional): where to store it. Without it, where the automatic backups go.
- `series` (optional): a name for the backups that belong together, such as `daily`. Needed for `keep`.
- `keep` (optional): how many backups of this series stay at each location.

**Names and locations.** The action takes names or slugs of apps (add-ons), also with `*`, and names or ids of backup locations (without them, those of the automatic backups). A name that matches nothing does not stop the backup: it is listed under `not_found` in the answer. Apps and folders need Home Assistant OS or Supervised. With the MariaDB app, `include_database` takes that app along; a database on another server is in no backup of Home Assistant, and the answer says `database: false`. Without an encryption key (Home Assistant's backup setup is not finished) the action fails when one of the locations is off this device, and stores nothing: the backup would be readable there.

**What it deletes.** The action deletes nothing unless you give `keep`: then at most that many backups of the same `series` stay at each location (on this device **Thin out local copies** may leave fewer), and older ones of that series go for good, after the new one is stored there complete. `keep` without `series` is refused, so two automations never delete each other's backups. None goes while the new one lacks an app or folder it should hold, or while the database is damaged. While the Supervisor does not answer, the action fails instead of making a backup without your apps. **Thin out local copies** keeps its daily, weekly and monthly copies of the action's backups apart from the full ones, because the action may leave apps out; every `series`, and every combination of what to include or exclude, counts for itself.

### Action: Send a test notification

The `storage_manager.send_test_notification` action sends one test message to the notify services chosen in the options and returns which took it. It has no fields.

## Examples

The entity ids are those of an English installation.

### Automation: Tell me when something needs a look

```yaml
automation:
  - alias: Storage Manager needs a look
    triggers:
      - trigger: state
        entity_id: binary_sensor.storage_manager_problem
        to: "on"
        for: "00:30:00"
    actions:
      - action: notify.notify
        data:
          message: >-
            Storage Manager: {{ state_attr('binary_sensor.storage_manager_problem', 'problems') | join(', ') }}
```

### Automation: Run the nightly maintenance later

To run it later than 04:37, switch the option **Nightly maintenance at 04:37** off and use:

```yaml
automation:
  - alias: Storage Manager at night
    triggers:
      - trigger: time
        at: "05:30:00"
    actions:
      - action: storage_manager.run_nightly
```

### Dashboard: A storage card

Made of Home Assistant's own cards, nothing to install. Paste it as a manual card (**Edit dashboard > Add card > Manual**):

```yaml
type: vertical-stack
cards:
  - type: grid
    columns: 2
    square: false
    cards:
      - type: gauge
        entity: sensor.storage_manager_disk_used
        name: Disk used
        needle: true
        severity:
          green: 0
          yellow: 75
          red: 90
      - type: tile
        entity: binary_sensor.storage_manager_problem
        name: Needs a look
      - type: tile
        entity: sensor.storage_manager_free_disk_space
      - type: tile
        entity: sensor.storage_manager_days_until_full
      - type: tile
        entity: sensor.storage_manager_database_size
      - type: tile
        entity: sensor.storage_manager_local_backups
      - type: tile
        entity: sensor.storage_manager_reclaimable
      - type: tile
        entity: sensor.storage_manager_open_recommendations
  - type: statistics-graph
    title: Database
    entities:
      - sensor.storage_manager_database_size
    days_to_show: 30
    period: day
    stat_types:
      - mean
    chart_type: line
  - type: statistics-graph
    title: Local backups
    entities:
      - sensor.storage_manager_local_backups
    days_to_show: 30
    period: day
    stat_types:
      - mean
    chart_type: line
```

Every user sees it (see [Permissions](#permissions)). The buttons are left out on purpose: they work for administrators only. The two statistics graphs (one each, so each keeps its own unit) also tell Storage Manager that these sensors' long-term statistics are in use.

### Dashboard: A card for everyone in the household

Everyone else in the household gets what they need from the sensors on an ordinary dashboard:

```yaml
type: entities
title: Storage
entities:
  - entity: binary_sensor.storage_manager_problem
    name: Needs a look
  - entity: sensor.storage_manager_free_disk_space
  - entity: sensor.storage_manager_days_until_full
  - entity: sensor.storage_manager_open_recommendations
```

## Data updates

- **Disk usage**: every 15 minutes (configurable).
- **Backups**: hourly, and at once when a backup finishes.
- **App sizes**: every 10 minutes.
- **File scan**: every 6 hours.
- **Database analysis**: nightly and on demand, in steps with progress and **Stop**, so it does not block Home Assistant.
- **Nightly maintenance**: at 04:37, right after Home Assistant's own nightly purge.

[How it works](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/how-it-works.md) explains where the sizes come from, how retention, backups, Undo, and usage detection work, and what happens in an emergency.

## Known limitations

### Retention and history

- **Last hour only** still writes the data and removes it hourly. Use **Don't record** to avoid the writes.
- **When is data written?** and _who wrote when_ count the rows still in the database: hours older than the recorder's retention are shown as gone, and entities with a shorter retention have fewer rows there.
- Dead entities only count `unavailable`; entities that stay `unknown` are not listed, because many are `unknown` on purpose. Home Assistant shows entities disabled as dead as _disabled by the user_: it has no separate marker for an integration doing it.
- Undo matches rows by entity and timestamp (events by type and time); rows that were there before it started are skipped, so rows sharing a time all come back. Rows come back with new ids, so the link from a state to the state before it (`old_state_id`) is not restored; Home Assistant does not need it for history or statistics.
- Home Assistant has started on native per-entity recorder options (`recorder/entity_options`, read-only so far). Storage Manager will switch to it once it can be written.

### Databases and sizes

- Some SQLite builds (for example on Home Assistant OS) have no `dbstat`. Sizes are then scaled to the bytes in use in the file; the split between tables stays an estimate. Home Assistant's own report has no sizes then either.
- The integrity check and the repack options exist for SQLite. MariaDB, MySQL and PostgreSQL use Home Assistant's own repack, and MariaDB and MySQL report table sizes only as estimates. With a database server, Storage Manager cannot see its free space, and Home Assistant's backups do not contain it: back it up yourself.
- The folder explorer reads up to 200,000 entries per scan and shows sizes as the file system reports them (logical size, not the space on disk).

### Long-term statistics

- A statistic can only go to a successor with the same unit and kind, only when no hour is in both, and only a day after it was last written; for anything else use **Settings > Tools > Statistics**.
- A damaged database gives back only the hourly long-term statistics of sensors that have a statistic today, with the same unit and kind (renamed ones are followed). The history of single changes, 5-minute values, events and statistics an integration writes itself stay in the copy. The last minutes before the damage can be missing, because the write-ahead file Home Assistant puts aside with it is not read. Only the copies Home Assistant puts aside itself (SQLite) can be read, not backups or other old database files.
- The nightly run deletes only statistics that passed the age limit in the last weeks. One with much older rows (imported, taken over from a predecessor, or no longer in the Energy dashboard) waits for your yes, with a repair issue.
- Deleting long-term statistics by age removes the older periods from statistics cards and the Energy dashboard for good. Undo covers only the first run; what the nightly run deletes afterwards does not come back.
- Imported long-term statistics (such as the old years of a meter) are told from the remains of a deleted sensor by their name, which Home Assistant never writes for a sensor, or by when their hours were written: an import writes many hours at once, a sensor one after the other, also when Home Assistant catches up after days off. This works for the integration **Import Statistics** too, which writes no name. A statistic with such hours stays out of the cleanup as a whole, with the hours the sensor recorded itself; delete it under **Settings > Tools > Statistics** (**Developer tools > Statistics** before 2026.8) if you want it gone. Without a name, these are not recognized: a single hour, or hours imported with a Home Assistant older than 2025.1, when they were less than about a month old at the import (or less than your retention, if that is longer); and imported values that replaced hours already there. A _dead entity_ you tick yourself goes with its whole statistic, imported hours included.

### Backup limits

- The emergency kit and the restore test can't be detected; you confirm them yourself in the panel.
- The backup made before a deletion goes to the locations of your automatic backups. Storage Manager thins out only the copies on this device; those at other locations stay until you delete them.

### Usage detection

- Usage detection does not see templates or programs that build entity ids, nor anything that reads from another machine or straight from the database (Grafana, scripts elsewhere); check those before shortening a history they read.
- On Home Assistant OS, an app keeps its files in a folder of its own (`/addon_configs`) that Home Assistant itself cannot open. The flows of the Node-RED app and the AppDaemon app's own folder are therefore usually not readable; the panel names these apps instead, under **Recommendations** and **Cleanup**. You can hide that notice; it comes back when another such app is there, and the detail sheet always names them. AppDaemon's apps are read when they are in the configuration folder (`appdaemon`, set with `app_dir`), and flows you export to `/share/node-red/flows.json` are read as well; export them again after a change. Files over 2 MB (flows: 30 MB) are not read, and their program is named as well. NetDaemon is always named, because most of its apps use generated classes instead of entity ids.
- History cards Storage Manager recognizes: history graph, sensor, logbook, map, the trend graph on a tile card, statistics graph and statistic, and the custom mini-graph, ApexCharts and history-explorer cards, with their time span including months, years and a shift back in time (ApexCharts offsets and span start, history-explorer's default time offset); a span Storage Manager cannot read protects the entity from every rule. Another custom card, or a custom feature on a tile, keeps its entities out of a **Don't record** rule (it may draw history), but not out of a shorter retention: check it first. Dashboards that Home Assistant generates by itself (strategies) are not read, nor ApexCharts templates (`config_templates`), wildcard entities or entities added in the history-explorer card's own interface, nor cards inside auto-entities or decluttering cards. For an entity that is not recorded, the history in its more-info dialog, on the History page and in the Logbook stays empty too.

## Troubleshooting

### No breakdown by area

**Description**: It comes from the Supervisor and is not available on Container or Core installations; Storage Manager then measures the database, the local backups and the config folder itself.

### "Don't record" has no effect

**Resolution**: Check for the restart repair issue, and that `packages/storage_manager.yaml` exists in a folder included as packages. With an `include:` list in your recorder, an exclude only matters for entities the include matches.

### The analysis takes long

**Description**: On large databases it reads every table once, in steps. The panel shows the progress and can stop it; the previous result stays. Home Assistant keeps running meanwhile.

### Message: "Home Assistant does not use these recorder settings"

**Description**: Since the last start the recorder runs without the number of days or the exclusions Storage Manager wrote.

**Resolution**: Restart once more first: Storage Manager has already solved what it can. When your own YAML sets the same key, it takes its own out of the package file; when the file is gone, it writes it again. Do **not** delete a `purge_keep_days` line for this: without any number Home Assistant keeps 10 days. For entities kept longer the panel names the number to write there. If the message stays, check the packages line and search the log for `storage_manager`. A Home Assistant version that keeps recorder settings somewhere else has the same effect; set the days there until Storage Manager supports it.

### Message: "Nothing deleted from the database"

**Description**: One of the safety steps failed; the dialog says which.

**Resolution**: Free space first, or continue without a backup if you accept that deleted history can't be restored. With a database server, back it up yourself before switching off **Back up before deleting from the database**.

### The database is damaged, or the graphs suddenly start anew

**Resolution**:

1. Look at **Database > Database health**. While the database is damaged, Storage Manager deletes nothing in it and holds your backups.
2. If Home Assistant still runs with the damaged file, restore a backup from before the damage, then press **Check now** at the error check.
3. If Home Assistant has already put the file aside and started an empty one, **Bring statistics back** on the same page fetches the hourly values from the damaged copy. Do this before you delete that copy under **Cleanup**. Sensors need a first full hour of new statistics before their old ones can come back.
4. Look at the Energy dashboard and a long graph. When everything is right, delete the damaged copy; until then the backups from before the damage stay.

### Message: "There is no key" for small backups or `create_backup`

**Description**: Home Assistant's own backup setup has not been finished.

**Resolution**: Go through it once under **Settings > System > Backups** and save the emergency kit; after that, copies away from this device are possible, encrypted unless you switch that off in Home Assistant.

### Get help

1. Turn on debug logging:

   ```yaml
   logger:
     logs:
       custom_components.storage_manager: debug
   ```

2. Download the diagnostics: **Settings > Devices & services > Storage Manager > ⋮ > Download diagnostics**.
3. Attach them to [an issue](https://github.com/johnnyh1975/ha_storage-manager/issues).

## Upgrading

[Upgrading and going back](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/upgrading.md) has the details. If you come from GUI Recorder, DB Storage Manager, Auto Backup, or RS DB Hygiene Manager, read [Coming from another tool](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/coming-from-other-tools.md) before you uninstall it.

### Upgrading from 2.0

There is nothing to set up again. **Before you go back to 2.0**, when you keep entities longer, first set the retention under **Rules > Recorder settings** to your longest time and restart. Otherwise Home Assistant deletes their older history.

### Upgrading from 1.x

Nothing is lost; your rules, dismissed recommendations, undo files, and history stay. If the backup rotation was on, the nightly thinning waits for your yes. Automations that call the actions or buttons can now fail when a safety step stops them.

## Removing the integration

1. If dashboards, helpers, or the Energy dashboard use a lean copy set up from the panel, switch them back to the original first.
2. Go to **Settings > Devices & services > Storage Manager**, select **⋮**, then **Delete**.
3. Remove Storage Manager in the Marketplace or HACS.
4. Restart Home Assistant, so the recorder records the excluded entities again.

### What stays after removing

Removing the integration deletes the stored settings and empties the package file. Recorder settings you made under **Rules > Recorder settings** (how many days, the commit interval, the nightly cleanup and repack) stay in that file, and a notification says so (with none, the file is deleted; a file edited by hand that cannot be read is left as it is): without them the recorder would fall back to 10 days and delete older history the next night. Delete the file yourself when you want Home Assistant's defaults. Entities disabled as dead stay disabled; enable them under **Settings > Entities**. The `packages:` line in `configuration.yaml` is yours and stays. Lean copies set up from the panel are in that file too: they go with it, so first switch dashboards, helpers or the Energy dashboard that use a copy back to the original, and remove the copies' leftover entries under **Settings > Entities**. Statistics switched off as **Statistics nobody needs** (their `state_class` removed in that file) are compiled again after the restart. Undo files stay under `.storage/storage_manager/undo/`; delete that folder by hand.

### Undo exclusions without removing

To undo exclusions, set the entities back to **Standard** in the panel and restart, and do not delete `packages/storage_manager.yaml` for it: the file also holds the number of days history is kept (raised for entities kept longer), and without it Home Assistant would delete everything older than 10 days the next night.

## Community and contributing

- **Questions and ideas**: the [community forum topic](https://community.home-assistant.io/t/ha-storage-manager-keep-your-storage-under-control/1036177).
- **Bugs and requests**: [GitHub issues](https://github.com/johnnyh1975/ha_storage-manager/issues).
- **Vulnerabilities**: please report them [privately](https://github.com/johnnyh1975/ha_storage-manager/security/advisories/new), not as an issue. [SECURITY.md](https://github.com/johnnyh1975/ha_storage-manager/blob/main/SECURITY.md) says what Storage Manager talks to (nothing outside your Home Assistant installation) and how to check that a release ZIP was built by this repository.
- **Code and translations**: [CONTRIBUTING.md](https://github.com/johnnyh1975/ha_storage-manager/blob/main/CONTRIBUTING.md). Corrections from native speakers are welcome.
- **Releases**: [GitHub Releases](https://github.com/johnnyh1975/ha_storage-manager/releases) and the [changelog](https://github.com/johnnyh1975/ha_storage-manager/blob/main/CHANGELOG.md).

## Credits

- [HA Housekeeper](https://github.com/bertel2020/HA-Housekeeper) (MIT) inspired the safety chain, the attribute insights, the analysis in steps, several backup checks and the statistics check. The code is written for Storage Manager.
- [GUI Recorder](https://github.com/martinandersen84/gui-recorder) (first published as ideaalab/gui-recorder) showed that recorder exclusions belong in a UI, also for a whole device; Storage Manager can import its settings.
- [Storage Monitor](https://github.com/MacSiem/ha-storage-monitor) gave the idea for the notifications to phones.
- [RS DB Hygiene Manager](https://github.com/Raketenschnecke/rs-db-hygiene-manager) (MIT) gave the ideas for the plausibility check of the usage, the notice before a rule first cuts older history, the overridden rules in **Why does this retention apply?** and the forecast in a rule's dialog. The code is written for Storage Manager.
- [Database Doctor](https://github.com/clahen86/ha-database-doctor) (MIT) gave the idea to bring statistics back from a damaged database. The code is written for Storage Manager.
- Built with the [Home Assistant developer documentation](https://developers.home-assistant.io/).

## License

[MIT](https://github.com/johnnyh1975/ha_storage-manager/blob/main/LICENSE)
