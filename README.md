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

**See what fills the disk of your Home Assistant, and free space without guesswork.** Storage Manager shows where the space goes, what can be freed and what it costs, and does it for you: old history, backups, caches and leftovers. Every cleanup in the panel has a preview, and most of what goes from the database can be brought back for up to 14 days ([what Undo covers](#removal-and-recovery)).

![Storage Manager overview: free space, a forecast of when the disk is full, what can be freed and the next steps (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/overview.png)

**Why Storage Manager?**
- **Made for people who are not database experts.** Plain words, one page per question (*How full is it? What can go? What fills the database? What applies? Are my backups safe?*), and a suggestion with every finding.
- **Safe by design.** Before suggesting anything it checks where an entity is used: dashboards, automations, helpers, the Energy dashboard. Before deleting from the database it checks space and integrity and saves exactly the rows that go, so *Undo* brings them back for up to 14 days ([what Undo covers](#removal-and-recovery)).
- **Answers in bytes, not row counts.** Which integration, device and entity takes the space, when the database is written to, and what a shorter retention would save.
- **Retention per entity, device or integration**, without YAML, on top of Home Assistant's own retention.
- **One place for all storage**: database, backups, apps, caches, logs and folders, with a forecast and a warning before the disk runs full.

How it compares with Home Assistant's own database view and the other tools, including where they are ahead: [Storage Manager compared](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/comparison.md).

---

## Contents

- [Five pages](#five-pages)
- [Safe by design](#safe-by-design)
- [Requirements](#requirements)
- [Installation](#installation)
- [Getting started](#getting-started)
- [Upgrading from 2.0](#upgrading-from-20)
- [Upgrading from 1.x](#upgrading-from-1x)
- [Configuration](#configuration)
- [Sensors, actions and automations](#sensors-actions-and-automations)
- [Who can use it](#who-can-use-it)
- [How it works](#how-it-works)
- [Databases](#databases)
- [Known limitations](#known-limitations)
- [Troubleshooting](#troubleshooting)
- [Removal and recovery](#removal-and-recovery)
- [Feature status](#feature-status)
- [Compared with other tools](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/comparison.md)
- [Translations](#translations)
- [Security](#security)
- [Contributing](#contributing)
- [Credits](#credits)

---

## Five pages

Storage Manager is a panel in the sidebar with five pages. A status line on every page shows the free space, whether the backups protect, and the last action; a click on the last action opens the **activity**: the last 50 things Storage Manager did, with *Undo* wherever it still can (an entry whose Undo file is still kept stays listed however much happened since).

### Overview: how full is it, and what can go?

- **The disk as one bar**: database, local backups, the rest of the configuration and what lies outside Home Assistant. With the Supervisor (Home Assistant OS or Supervised) also app data, media, share and system, and every app with its size as the Supervisor reports it.
- **Forecast**: when the disk is full at today's growth, as a range, and the same after the cleanup.
- **What can be freed**, split into what goes for good (files, backups) and what can be brought back (the database), and the next steps with their size.
- **Explore folders**: what takes the space in the config folder, media, share and your own folders, as a map you click into, with the largest files. Read-only.
- **First visit**: until the first analysis has run, a card says what is already shown and what follows.
- **Emergency path** below 1 GB free: first what frees space outside the database, then the biggest causes one step at a time, then making the database file smaller.

| On a phone | Explore folders |
|---|---|
| ![The overview on a phone (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/mobile.png) | ![The config folder as a map of its subfolders, with the largest files (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/explorer.png) |

### Cleanup: free space in one go

![Cleanup: steps grouped by whether they come back, with a summary, the disk before and after, and what is saved first (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/cleanup.png)

- The steps are grouped by **whether they come back**: from the database (saved first, *Undo* for up to 14 days), from the disk (for good), and making the database file smaller. Leftover attributes, which no entry in the history uses any more and Home Assistant never deletes by itself, are a group of their own: no history hangs on them.
- A summary beside the list adds up what is chosen, shows the free space before and after, and says what is saved first. **One button** previews the whole selection; nothing goes before you confirm.
- While it runs, the cleanup shows its steps (files and backups, checks and backup, deleting in the database, making the file smaller) and ends with what was freed.
- **Look at each part**: dead entities (unavailable for at least 7 days, or no longer provided by their integration for a week), helpers and automations switched off for 30 days, sensors the Energy dashboard no longer makes, statistics nobody needs, events by type, caches and old logs, and the largest files.
- **Bring statistics back from a damaged database**: after damage Home Assistant starts an empty database and puts the old one aside. *Bring statistics back*, beside *Corrupt database copies* and under *Database → Database health*, reads the hourly values that are still in that copy and puts them in front of today's, before you delete it.

  ![Bring statistics back: what was found in the damaged copy, what is lost and what stays in it, before anything is written (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/rescue.png)

- **Keep a cache you want to have**: under *Files that can be cleaned*, *Keep* takes a category out of the recommendations and out of every cleanup, also of the action, for example the text-to-speech cache, so that announcements already made still play when the cloud service is down.

### Database: what fills it?

![The database as a map by integration; a click shows the devices (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/database.png)

- **A map of the database** in bytes per integration; a click goes to its devices, and the device's entities sit beside the map with their retention. Size or rows per day.
- **Database health**: write buffer (WAL), growth, whether Home Assistant's nightly cleanup keeps up (and why not), error check, sudden heavy writers and the **long-term statistics**: what Home Assistant reports per statistic in plain words (a changed unit, a sensor that is gone), hours without any statistics, and hours a statistic has twice.
- **A statistic to its successor**: after a device swap the new sensor starts a statistic of its own and the Energy dashboard loses the years before. Storage Manager moves the old statistic to the new sensor instead of deleting it, with the meter running on without a drop.
- **When is data written?**: new states per hour over the last week; a field shows who wrote in that hour.
- **Effect**: the database size over time, with your changes marked; drag a range to see who wrote in it.
- **The entity list** with filters (integration, device, usage, origin, last write, retention, status), and a **detail sheet** per entity: rows per day, by time of day, the attributes that cost space, where it is used, the stored rows, and a *lean copy* without the costly attributes.

| Database health | A statistic to its successor |
|---|---|
| ![Database health with the statistics check per statistic and the hours without statistics (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/health.png) | ![Choosing the successor of a statistic, with what happens before it is moved (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/move-statistic.png) |

| When is data written? | Who wrote in that hour |
|---|---|
| ![New states per hour over seven days, the busiest hour marked (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/heatmap.png) | ![The entities that wrote most in one hour, with rows and bytes (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/time-window.png) |

![Detail sheet of an entity: rows per day and by time of day, the attributes that keep changing, usage and the suggestion (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/detail.png)

### Rules: what applies for good

![Rules: how long things stay, as a ladder with one entity kept for a year, and the recommendations with their reason and saving (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/rules.png)

- **How long things stay**: the standard and everything that differs from it, as a ladder from *last hour only* to *forever*; each row leads to where it is changed. One sentence below says how large the database will be in a year, and with the recommendations.
- **Keep longer**: 30 days, 90 days, 1 or 2 years for single entities; pick one by name under *Exceptions*, or change it in its detail sheet. Everything else keeps the standard.
- **Recommendations** with the reason ("91 % of the space is attributes", "technical diagnostic value") and the saving. Accept, dismiss, or accept all into a draft that you apply.
- **Exceptions** in one list: per entity, **per device and per integration** (also for entities added later), and what your recorder configuration excludes. A rule for a device or an integration can also **stop recording** it altogether; the device's sheet says when it is recorded only partly. *Why does this retention apply?* explains one entity line by line, with the rules its setting overrides.
- **Events**: an event type can be kept 7, 3 or 1 day instead of the standard. Setting it deletes the older events right away, after a preview and the safety steps, with Undo.
- Folded below: the **recorder settings** without YAML (retention, commit interval, nightly cleanup, exclusions, with a *what if* for other values), **long-term statistics by age** (Home Assistant keeps them forever; the Energy dashboard gets its own limit), **rules by kind of sensor** ([the rules and their sources](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/sensor-rules.md)) and the **include assistant** (what recording only the entities you use would mean).

![Keeping one entity for a year in its detail sheet, with the choice to keep its long-term statistics forever (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/keep-longer.png)

### Backups: do they protect?

![Backups: a verdict with every check, and the plan with how far back it takes you (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/backups.png)

- **A verdict** whether the backups protect: schedule, newest backup, failed attempts, apps and folders that could not be saved, a copy off this device and its age at each place, encryption, size, room for the next one, whether you saved the emergency kit, and whether you tested a restore in the last six months. *Back up now* is at the top and makes one with the settings of the automatic backups; afterwards Home Assistant deletes its oldest automatic ones beyond its number, so do not make several in a row while something is broken; a check that needs a look leads to its own cause (*Set up a schedule*, *Set up a place*, *See the error*).
- **How old the copy is at each place.** With copies at more than one place off this device, the newest at each is listed. A place of your automatic backups that has fallen behind by more than 8 days gets a warning, even when another place has a fresh copy; places Home Assistant's schedule does not use are only listed.
- **Only your own backups count.** When several Home Assistants store on the same share, the ones of another installation protect nothing here, and nothing here is deleted for them. A backup without an installation id (made by the Supervisor itself, for example with `hassio.backup_full`) still counts for the checks, but not as the safety backup before a deletion.
- **Your backup plan** in one place: how far back it takes you, and one line each for Home Assistant's daily backup, the small ones in between and the thinning on this device. Every line opens a dialog to switch it on or change it.
- **Other backup tools count too.** With Home Assistant's own schedule off, backups that arrive in a rhythm are recognized, whichever app, integration or automation makes them. Three apps upload past Home Assistant and report it themselves, so their copy off this device counts as well: Google Drive Backup, Samba Backup and OneDrive Backup. Auto Backup is named as well: a failed backup shows with its reason, and a note appears when both it and Storage Manager delete old backups. The timeline and the thinning know only the locations of Home Assistant itself. Apps and folders that could not be saved are known only for backups Home Assistant makes itself.
- **Set up what is missing, step by step.** *Set up a place* lists where the copies can go (Nextcloud, a NAS, Google Drive and more), says what you need and opens Home Assistant's own setup for it. Back in Storage Manager one click uses the new place for the automatic backups. Daily backups and the database in them are switched on the same way. Addresses and passwords are entered only in Home Assistant, and its first backup setup, with the encryption key and the emergency kit, stays on its own page.
- **Small backups in between**, once you switch them on: the configuration every 1 to 12 hours, next to Home Assistant's daily backup, at the locations you choose (every 4 hours and the last 12, unless you change it). They wait when Home Assistant's own backup is about to start, and need at least 1 GB free here, or twice the size of the last small one when that is more. They keep their own number of copies; the oldest goes only after a new one is stored at the same location, and never while the new one lacks a chosen app or the database is damaged. When a chosen app is uninstalled, the newest copy that holds it stays. With the database they hold the history up to the last one, but get almost as large as a full backup. Single apps, for example for Zigbee or MQTT, can come along. After three failures in a row the problem sensor turns on and your phone gets a message, when you chose one in the options. **Without an encryption key** (Home Assistant's backup setup is not finished) none is stored away from this device, because every password in the configuration would be readable there; finish that setup first, or keep them on this device. Everything in the configuration folder is part of them, also the Undo files of Storage Manager. The app Google Drive Backup counts the small ones by default and can delete older full backups for them; Storage Manager warns about it. If the app makes your backups, switch on its setting *Ignore Other Backups*: it then uploads only its own, **no longer those of Home Assistant**. If Home Assistant makes them and the app only uploads, leave that setting off, and store the small backups only in a cloud or do without them.
- **A number per location** for the automatic backups: how many Home Assistant keeps at each, for example 3 here and 14 in the cloud. This is Home Assistant's own setting; it deletes after its next backup.
- **Hide a warning** you have good reasons for, for example because your virtual machine is backed up as a whole. This works for a missing schedule, no recent copy off this device, no encryption, the database or apps left out of the automatic backup, an old restore test, two tools that both delete backups, and Google Drive Backup counting the small ones. It comes back when its situation changes and can be shown again below the checks; a missing or failed backup cannot be hidden.
- **Thin out automatically**, once you switch on *Thin out local copies* in the plan, after a preview of what goes, or in the options (with the nightly maintenance on, the default): every night keep 7 daily, 4 weekly and 6 monthly local copies (adjustable), manual ones included. Full backups and partial ones (an app update) each keep their own schedule. With *Only delete if stored elsewhere* (on by default) a local copy only goes when the same backup is also kept off this device, and nothing goes while the database is damaged.
- **A timeline** of every backup on this device: what stays and why, what goes, and which ones exist only here.

| Backups another tool makes | Set up a place |
|---|---|
| ![The backup checks when Google Drive Backup makes the backups: who made them, and the copy off this device it reports (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/backup-tools.png) | ![The places for copies off this device: Nextcloud, a NAS or network share, Google Drive, OneDrive and more (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/backup-places.png) |

![Backups on a timeline: daily, weekly and monthly copies that stay, those that go, filled when also kept off this device (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/timeline.png)

Light and dark follow your Home Assistant theme:

![The database page in the dark theme (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/dark.png)

---

## Safe by design

| Before deleting | Undo |
|---|---|
| ![The preview names what goes (the first ten, then how many more) and the checks before anything is deleted; from 25 entities the number is typed to confirm (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/safety.png) | ![Undo brings the deleted rows back (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/undo.png) |

- **Preview first.** Every cleanup you start in the panel shows exactly what goes. What you confirm is what is deleted: an entity that became an orphan after the preview, or a backup that arrived since, is left alone. The fix flow of a repair issue shows the sizes it frees and then deletes only what it summed up. The `cleanup` action and the *Safe cleanup* button have no preview: they select when they run, with the same safety chain (the button only removes files Home Assistant makes again by itself and, with the rotation on, local backup copies).
- **Safety chain before deleting from the database**: the free space, an integrity check (SQLite) and a backup. Outdated rows that Home Assistant's nightly purge deletes anyway get no backup; with that purge switched off they get one like everything else. By default only the rows that go are saved (the *targeted backup*), and *Undo* in the activity brings them back for up to 14 days; where that is not possible (old history beyond the retention while the nightly cleanup is off, more than 5 million rows, too little space), a full backup of Home Assistant with the database is made and verified first, and there is no Undo. With *Back up before deleting from the database* switched off there is no full backup to fall back on: when the rows cannot be saved for Undo, the deletion stops and says so. With *Targeted backup* switched off as well, nothing is saved before deleting (the preview says so). Old history beyond the retention never goes into an Undo file: while Home Assistant's nightly cleanup deletes it anyway it needs no copy and the other steps keep their Undo; with that cleanup off it needs the full backup, so with *Back up before deleting* off such a cleanup stops and says so (*Continue without a backup* is your choice); with *Targeted backup* off as well nothing is saved, as above. A database that no backup of Home Assistant holds (MariaDB, MySQL or PostgreSQL outside the MariaDB app, or a SQLite file outside the configuration folder) cannot be protected by a full backup either: a deletion that would rely on one stops and says so.
- **Usage protection.** History that a dashboard card (those listed under *Known limitations*), an automation, a helper, the Energy dashboard or a program outside Home Assistant (AppDaemon, Node-RED and others, see [Usage detection](#how-it-works)) reads is protected: a shorter retention is offered locked, and statistics the Energy dashboard needs are never excluded. A dashboard that cannot be read protects every entity a rule per device or integration would reach, and so does a sudden fall in how many entities are used at all (by more than 30 %, for example while a dashboard is not loaded yet after a start) until it comes back or is still there a day later (the rules then shorten at the earliest a day after that, with the next run). (The `set_retention` action does not apply this protection; see below.)
- **A damaged database stops every deletion** in the database and holds every backup, because an older backup may hold the last healthy database. When Home Assistant has put the damaged file aside and started a new one, the backups from right before, a day before and a week before stay until you delete the damaged copy under *Cleanup* (Home Assistant deletes its automatic backups by its own number all the same); a cleanup that thins out backups checks the database first. Files and caches can still go.
- **Your configuration stays yours.** Storage Manager never changes `configuration.yaml`; recorder settings go into a package file of its own. It deletes no automations, helpers or devices: for those it links to where Home Assistant deletes them.
- **Only catalogued paths** are deleted from the disk, inside the config folder, never through symbolic links; a file to review (an old log, a damaged database copy) written after the scan you confirmed stays. Backups are deleted through Home Assistant's backup manager, unused Docker images through the Supervisor. Unknown large files are listed, never deleted.
- **Not while Home Assistant starts.** History and statistics of deleted entities are offered only once Home Assistant has started (entities of integrations still loading look deleted), and a statistic the Energy dashboard or a statistics card shows is never offered as deleted. Rules per device and integration wait ten minutes after the start, so YAML helpers that read history are set up first. An entity counts as *no longer provided* only after a week without a real value.
- **Nothing leaves your installation.** No cloud, no telemetry.

---

## Requirements

- Home Assistant **2025.12** or newer (Storage Manager 2.0 needs 2026.10).
- The recorder with SQLite (the default), MariaDB, MySQL or PostgreSQL; see [Databases](https://github.com/johnnyh1975/ha_storage-manager#databases).
- The disk breakdown by area, app sizes and the Docker cleanup need Home Assistant OS or Supervised. Everything else works on every installation type.
- The panel is for administrators.
- From Home Assistant 2026.12, Storage Manager also reads Home Assistant's own database report (the *Database* card under Settings → System → Storage), so its sizes match the ones Home Assistant shows. Older versions work without it.

---

## Installation

### Marketplace (Home Assistant 2026.11 and newer)

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=johnnyh1975&repository=ha_storage-manager&category=integration)

1. Click the button above. Or open **Settings → Marketplace → Add from link**, paste `https://github.com/johnnyh1975/ha_storage-manager` and choose **Integration**. The first time, the Marketplace asks you to connect GitHub.
2. Select **Install**, then **Restart Home Assistant**.
3. Add the integration (next section).

### HACS (Home Assistant 2025.12 to 2026.10)

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=johnnyh1975&repository=ha_storage-manager&category=integration)

1. Click the button, or search for **Storage Manager** in HACS.
2. Download **Storage Manager** and restart Home Assistant.

### Manual

Copy `custom_components/storage_manager` from the [latest release](https://github.com/johnnyh1975/ha_storage-manager/releases/latest) into `config/custom_components/` and restart Home Assistant.

---

## Getting started

[![Open your Home Assistant instance and start setting up Storage Manager.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=storage_manager)

1. **Add the integration**: click the button, or **Settings → Devices & services → Add integration → Storage Manager**. There is nothing to fill in.
2. **Open Storage Manager** in the sidebar. The overview shows the disk and the backups at once; the first database analysis starts by itself and takes a few minutes on a large database. It only reads.
3. **Free space**: on **Cleanup**, leave the steps ticked that you agree with and choose *Preview and free up*. Read the preview, confirm.
4. **Keep it small**: on **Rules**, accept the recommendations you agree with and choose *Apply*. It shows what goes, then deletes it right away (with Undo); after that the retention is kept every night.
5. **Check your backups** on **Backups**: a red or yellow verdict says what to set up.

Storage Manager then runs by itself: the analysis every night, the retention and the backup thinning (when you switch it on) in the nightly maintenance, and a repair issue before the disk runs full.

If you choose *Don't record* for an entity and your configuration does not use packages yet, a repair issue shows the two lines to add (see [Recorder exclusions and packages](#recorder-exclusions-and-packages)).

---

## Upgrading from 2.0

There is nothing to set up again, and Home Assistant 2025.12 is enough (2.0 needed 2026.10). Keeping entities longer and the small backups do nothing until you choose them.

- *Rotate local backups* in the options is now called *Thin out local copies*. It can also be switched on and changed on the **Backups** page.
- `binary_sensor.storage_manager_problem` can also name `small_backups` in its attribute `problems`.
- Entities that a program outside Home Assistant uses (AppDaemon, Node-RED and others) are now protected. A rule for a device or an integration can therefore delete less than before, and rules wait while the files of such a program are temporarily not readable. A shorter time you already set for such an entity stays, but is flagged.
- The `cleanup` action no longer deletes imported statistics it recognizes.
- With an age limit for long-term statistics, statistics with much older rows wait for your yes, with a repair issue, instead of being deleted at night.

**Going back to 2.0** needs Home Assistant 2026.10 or newer. When you keep entities longer, first set the retention under *Rules → Recorder settings* to your longest time and restart. Otherwise Home Assistant deletes their older history. The details, also for small backups, are under *Keeping single entities longer* in [How it works](#how-it-works).

---

## Upgrading from 1.x

2.0 orders the same functions by the question you have, in five pages instead of tabs by data type. Nothing is lost; your rules, dismissed recommendations, undo files and history stay.

| In 1.x | In 2.0 |
|---|---|
| Overview: disk, forecast, savings | **Overview**, as before, with the disk as one bar and the forecast as a chart |
| Database: recommendations | **Rules → Recommendations** |
| Database: dead entities, switched off, statistics nobody needs, events | **Cleanup → Look at each part** |
| Database: health, entity list, detail sheet, effect chart | **Database**, below the new map |
| Files: caches, logs, repack | **Cleanup** (*From the disk*, *Make the database file smaller*) |
| Files: apps, folder explorer | **Overview** |
| Settings: recorder settings, kinds of sensor, include assistant, statistics by age | **Rules**, folded below the exceptions |
| Backups: checks and list | **Backups**, with a verdict, the thinning and a timeline |
| Overview: history with Undo | **Activity**, from the last action in the status line on every page (and *All activity* in the overview) |

The backup rotation in the options now also thins out local copies every night (at 04:37), not only in a cleanup. It counts every local backup, also the ones you made by hand, and deletes those outside the daily, weekly and monthly schedule (with *Only delete if stored elsewhere* on, only those also kept off this device). If the rotation was already on in 1.x, the nightly thinning waits: a repair issue says how many copies it would delete and asks for your yes (switching the rotation off and on again counts too; until then it thins out only in a cleanup, as in 1.x). Look at the timeline on **Backups** first. New installations have the rotation off until you switch it on.

**If automations use Storage Manager's actions or buttons:**
- `storage_manager.cleanup`, `storage_manager.set_retention` and the cleanup and repack buttons now fail with an error when a safety step stops them (full disk, damaged database, no backup), instead of finishing quietly without deleting. An automation that should carry on regardless needs `continue_on_error: true`.
- `cleanup` with `targets: [backups]` deletes no backup while the backup rotation is off in the options.
- `storage_manager.run_nightly` now also applies the retention rules per event type and, once you agreed to it, thins out backups.

**Going back to 1.9.1** is possible in HACS, but 1.9.1 does not know the rules per device, integration and event type, the "Don't record" rules or the renames: once 1.9.1 has saved its settings they are gone, and entities that only a "Don't record" rule kept out are recorded again after the next restart. Nothing is deleted by going back. Coming forward again after the options were saved in 1.9.1, the nightly thinning of backups waits for your yes once more.

See the [changelog](https://github.com/johnnyh1975/ha_storage-manager/blob/main/CHANGELOG.md) for every change.

---

## Configuration

**Settings → Devices & services → Storage Manager → Configure** (also the cog in the panel). Changes apply at once without reloading the integration; only a new hour for the database analysis reloads it.

| Option | Default | Meaning |
|---|---|---|
| Warn below free space | 15 % | A repair issue below this value |
| Warn when full within | 14 days | A repair issue from the growth trend |
| Thin out local copies | off | Thins out local backup copies every night with the nightly maintenance (needs that option on; listed in the activity; held while the database is damaged, and a backup made before a change of the last 14 days stays) and includes the rotation in the safe cleanup |
| Keep daily / weekly / monthly | 7 / 4 / 6 | Rotation schedule for local copies |
| Only delete if stored elsewhere | on | Never deletes the only copy of a backup |
| Back up before deleting from the database | on | Creates and verifies a backup with the database first when the targeted backup is off or not possible; one made in the last 10 minutes is reused. Off: such a deletion stops (a cleanup asks whether to go on without a copy); with the targeted backup off as well, nothing is saved before deleting |
| Nightly maintenance at 04:37 | on | Applies the retention (per entity, device, integration and event type), the limits for long-term statistics and the backup thinning every night and fires `storage_manager_nightly_run`. Switch it off to start `storage_manager.run_nightly` from your own automation instead. With neither, retention tiers, rules and statistics limits act only once, when you set them, and the backups are thinned out only by a cleanup; *last hour only* still runs hourly |
| Targeted backup with undo instead of a full backup | on | For deleted history, statistics, dead entities, events, long-term statistics by age (the first run), retention changes applied at once, rules per device, integration and event type, and moved statistics, only the rows concerned are saved and can be brought back. Falls back to the full backup when that is not possible |
| Update interval | 15 min | How often the disk is read; backups are read hourly and when one finishes |
| Daily database analysis at | 3 | The hour of the analysis (always at :05); it also runs on demand |
| More folders for the folder explorer | none | Absolute paths the folder explorer may also scan, for example a mounted drive. Read-only. `/`, `/proc`, `/sys`, `/dev`, `/run` and symbolic links are refused |
| Send notifications to | none | Phones (the Home Assistant app) or other notify services that get a message when the disk is almost full or full soon, the backup protection is red or the database is damaged. Each problem is announced once when it starts, again only after it was gone for a day, and not again after a restart; a phone opens Storage Manager from it (the panel is for administrators only). Three switches choose which kinds (all on), and *Send a test notification when saving* checks the choice |

### Recorder exclusions and packages

Home Assistant reads recorder filters only from YAML and only at startup. Storage Manager writes `packages/storage_manager.yaml`; packages merge lists, so your own `recorder:` block stays untouched. Lean copies you set up from the detail sheet also go into that file, under `template:`; they need a reload of the templates, not a restart. Storage Manager never changes your `configuration.yaml`. Without packages, a repair issue shows the lines to add yourself; once they are there, confirm the repair and restart:

```yaml
homeassistant:
  packages: !include_dir_named packages
```

A *Don't record* rule for a device or an integration writes its entities into the same file, also the ones added later (the nightly maintenance takes them in; each change needs a restart). Setting the rule deletes the history its entities have so far, after a preview and with Undo; an entity added later is only no longer recorded, and its older history goes with the standard retention. An entity that is not recorded gets no new long-term statistics either. An entity whose history a recognised dashboard card shows (see *Known limitations*), that a history helper reads, whose long-term statistics the Energy dashboard or a statistics card needs, or that a custom card of another kind names stays recorded.

If your `configuration.yaml` already has a `homeassistant:` section, add only the `packages:` line under it. A recorder key you set yourself (in `configuration.yaml` or another package) is never written again and shows as locked in the panel.

---

## Sensors, actions and automations

**Sensors**: free space, % used, days until full, growth per day, database size, local backups, reclaimable, open recommendations (with their ids as an attribute), freed in total and, once small backups are switched on, the time of the last one (with its size and the last failure as the attributes `size_bytes` and `failed_at`). **Buttons**: safe cleanup (the same files as the `cleanup` action without targets and, with the rotation on, local backup copies, without a preview), analyze the database, make the database file smaller (deletes nothing).

**Problem sensor** `binary_sensor.storage_manager_problem` is on while the disk is below the warning threshold, the backup protection is red, the database is damaged or the small backups failed three times in a row; the attribute `problems` says which (`low_space`, `backups`, `database_damaged`, `small_backups`). A sensor changing never starts a deletion: the sensors are there to notify you. For a message on your phone without an automation of your own, choose it under *Send notifications to* in the options. Only the actions below delete, also when an automation calls them.

**Repair issues** for low space and a disk that will be full soon (each with a fix flow that runs the safe cleanup), a damaged database, a nightly purge of Home Assistant that does not get through, sudden heavy writers, far fewer entities in use than before (rules wait), a rule about to shorten older history it has not reached before, a needed restart, missing packages, recorder settings of Storage Manager that Home Assistant does not use, old long-term statistics that wait for your yes, a recorder schema Storage Manager does not know, entities that went down after dead entities were disabled, and, after an update from 1.x with the rotation on, the nightly thinning waiting for your yes.

**Actions** are for administrators; automations may call them.

| Action | Fields | What it does |
|---|---|---|
| `storage_manager.cleanup` | `targets`, `dry_run` | Cleans `backups`, `files`, `orphans`, `statistics`, `purge`, `unused_statistics`, `events`, `unused_attributes`, `repack`, `docker` (dead entities, moved statistics and long-term statistics by age only in the panel, with a selection and a preview). Returns what was or would be freed |
| `storage_manager.analyze_database` | – | Runs the analysis and returns the 20 largest entities; while one runs, waits for it and returns its result |
| `storage_manager.set_retention` | `entity_id`, `tier`, `purge_now` | Sets `default`, `7`, `3`, `1` or `drop` (*last hour only*) for entities; the longer times (30 days to 2 years) are set only in the panel |
| `storage_manager.run_nightly` | – | Runs the nightly maintenance now and returns what it did |
| `storage_manager.create_backup` | `name`, `exclude_addons`, `exclude_folders`, `include_addons`, `include_folders`, `include_database`, `locations`, `series`, `keep` | Makes a backup of everything minus what you exclude and returns where it is stored |
| `storage_manager.send_test_notification` | – | Sends one test message to the notify services chosen in the options and returns which took it |

What to know before an automation calls them:

- `cleanup` without `targets` runs the safe targets: files Home Assistant makes again by itself (the ESPHome build cache, the TTS cache, Zigbee2MQTT logs, core dumps; Home Assistant's own old logs are only listed for review) except those you keep, and the backups when the rotation is on. `dry_run` is off by default. `orphans`, `statistics`, `unused_statistics` and `events` (events of types the recorder excludes) take everything that qualifies (imported statistics without new hours only in the panel, where you see them first), also statistics the panel leaves unticked because they could move to a successor. There is no preview: it selects when it runs, with the safety chain. Files and backups go first; when a safety step then stops the database part, the action fails with the reason and nothing is deleted from the database. `unused_statistics` switches the statistics off in the package file (it removes their `state_class` via `customize`); that takes effect after a restart, which a repair asks for. `backups` deletes nothing while the rotation is off in the options.
- `create_backup` takes names or slugs of apps (add-ons), also with `*`, and names or ids of backup locations (without them, those of the automatic backups). A name that matches nothing does not stop the backup: it is listed under `not_found` in the answer. Apps and folders need Home Assistant OS or Supervised. With the MariaDB app, `include_database` takes that app along; a database on another server is in no backup of Home Assistant, and the answer says `database: false`. Without an encryption key (Home Assistant's backup setup is not finished) the action fails when one of the locations is off this device, and stores nothing: the backup would be readable there.
- `create_backup` deletes nothing unless you give `keep`: then at most that many backups of the same `series` stay at each location (on this device *Thin out local copies* may leave fewer), and older ones of that series go for good, after the new one is stored there complete. `keep` without `series` is refused, so two automations never delete each other's backups. None goes while the new one lacks an app or folder it should hold, or while the database is damaged. While the Supervisor does not answer, the action fails instead of making a backup without your apps. *Thin out local copies* keeps its daily, weekly and monthly copies of the action's backups apart from the full ones, because the action may leave apps out; every `series`, and every combination of what to include or exclude, counts for itself.
- `set_retention` deletes older history at once (`purge_now` is on by default), with the safety chain and Undo. It does not apply the usage protection the panel shows: a history a dashboard reads is shortened too. `tier: default` removes the entity's own tier, so a rule for its device or integration applies again. When a safety step stops it, the action fails and nothing is changed.

When the nightly maintenance is done (scheduled or by the action), Storage Manager fires the event `storage_manager_nightly_run` with `trigger` (`schedule` or `action`), `entities` (entities purged to their retention), `statistics_rows` (long-term statistics rows deleted by age), `event_rows` (events deleted by the retention per event type), `backups_bytes` (local backup copies thinned out, when the rotation is on), `seconds` and `errors` (empty when every step worked), and `interrupted: true` when a reload cut the run short.

To be told when something needs a look (the entity ids are those of an English installation):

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

**A storage card for your dashboard**, made of Home Assistant's own cards, nothing to install. Paste it as a manual card (*Edit dashboard → Add card → Manual*); the entity ids are those of an English installation:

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

Every user sees it (see [Who can use it](#who-can-use-it)). The buttons are left out on purpose: they work for administrators only. The two statistics graphs (one each, so each keeps its own unit) also tell Storage Manager that these sensors' long-term statistics are in use.

To run the nightly maintenance later than 04:37, switch the option off and use:

```yaml
automation:
  - alias: Storage Manager at night
    triggers:
      - trigger: time
        at: "05:30:00"
    actions:
      - action: storage_manager.run_nightly
```

---

## Who can use it

Storage Manager is for administrators only, on purpose. It deletes history and backups, disables entities, changes the recorder settings, writes a package file and restarts Home Assistant, which only administrators may do elsewhere in Home Assistant too. Even looking would show too much: file names in `/media` and `/share`, backups and where they are kept, and which automations and YAML files use which entity.

| | Administrators | Other users |
|---|---|---|
| Panel | yes | not in the sidebar, and not loaded through its address |
| Its commands, reading and writing | yes | refused |
| Actions (`cleanup`, `set_retention`, `run_nightly`, `analyze_database`, `create_backup`) and buttons | yes | refused |
| Repair issues | yes | not shown (Home Assistant shows them to administrators only) |
| Sensors | yes | yes, like every entity |

Home Assistant has no permissions per entity, so every user can see the sensors. They hold numbers and the ids of the open recommendations, no names, paths or file contents. A test checks that the panel and every command refuse a user without admin rights. Automations may still call the actions: they run without a user, as Home Assistant's own administrator-only actions do.

Everyone else in the household gets what they need from the sensors on an ordinary dashboard (the entity ids are those of an English installation):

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

---

## How it works

**Data updates.** Disk usage is read every 15 minutes (configurable), backups hourly (and at once when a backup finishes), the app breakdown every 10 minutes, the file scan every 6 hours. The database analysis runs nightly and on demand in the recorder's own database executor, in steps with progress and *Stop*, so it does not block Home Assistant. It calibrates its estimates with the real table sizes (SQLite `dbstat`, MariaDB and MySQL `information_schema`, PostgreSQL `pg_total_relation_size`). Where Home Assistant offers its own database report (`recorder/database_usage`, Home Assistant 2026.12 and newer), the bytes per entity and per statistic are taken from it after each analysis, so they match what Home Assistant shows: Storage Manager asks Home Assistant to measure again at most once an hour (that measurement reads the database); opening a page never starts one. If Home Assistant already holds a report (after *Calculate* on its Database card), the map shows its sizes before the first own analysis. The analysis keeps what the report does not have: rows per day, the newest row, attributes and recommendations.

**Retention** is enforced with `recorder.purge_entities`: hourly for *last hour only*, nightly for the other tiers, right after Home Assistant's own nightly purge. These tiers shorten the global retention; for longer ones see below. The most exact rule wins: an entity's own tier or exclusion (or *Standard, even against rules*), then its device, then its integration, then the standard. An entity a dashboard card or a history helper (statistics, history stats, filter) reads for longer stays at the standard, and so does every entity whose use cannot be read. A new or shorter rule for a device or an integration deletes what it no longer keeps right away, after a preview and the safety steps, with Undo; when a safety step stops, the rule is not set. When a rule reaches older history without such a preview (an entity moved to a device with a rule, a dashboard card that no longer reads it for longer), it waits at least a day first and a repair issue names those entities; new entities with young history are not held. The dialog of a rule shows how much history its entities hold in the long run, so far and after the change. The *Why does this retention apply?* box on the Rules page also names the rules an entity's own setting or its device's rule overrides. A removed device takes its rule along. Long-term statistics (hourly mean, min, max and sum) are kept by Home Assistant regardless; Storage Manager can limit them by age.

**Keeping single entities longer.** Home Assistant has one number of days for everything (`purge_keep_days`). When you keep an entity for 30 days, 90 days, 1 or 2 years, Storage Manager raises that number in its package file to the longest choice, and every day at 04:37 deletes what the standard no longer keeps: the states of everything else, and all events and 5-minute statistics (also with the nightly maintenance switched off, because Home Assistant would have done it). An entity kept longer keeps its states; logbook entries that come from events, such as a triggered automation, go with the standard.
- Choosing it deletes nothing. It takes effect with the next restart; history already deleted does not come back.
- Home Assistant's own nightly purge stays on. If Storage Manager stops running or is removed, nothing is lost: the database grows until everything has the age of the longest choice. To go back, set the number in the package file.
- Going back to the standard or to a shorter time shows what goes, with a backup of these rows and Undo.
- With Home Assistant's nightly purge switched off (`auto_purge: false`) nothing is deleted here either: everything stays.
- **With `purge_keep_days` in your own `configuration.yaml`** (or without the packages line) that number is yours to change. Choose the longer time and tap *Apply* first; the panel then shows what to write: the longest time you chose, for example `purge_keep_days: 365` under `recorder:`, then restart. Your number until then stays the standard for everything else, and you can change it under *Rules → Recorder settings*. Until the restart nothing changes. Only make the number larger, do not delete the line: without it Home Assistant keeps 10 days. A number the panel did not ask for applies to everything. If you remove Storage Manager, set the line back to your own number.
- An Undo of *back to the standard* needs a restart the same day, before Home Assistant's purge at 04:12; the panel says so.
- **Before you go back to 2.0** (not needed when your own `configuration.yaml` holds the number), set the retention under *Rules → Recorder settings* to your longest time and restart: 2.0 does not know longer times, would write the package file without the raised number, and Home Assistant would delete the older history the night after the next restart. Statistics you keep forever are safe: 2.0 finds the age limits not confirmed and cuts nothing until you confirm them there; from then on it cuts these as well. Small backups with the database count as full ones in 2.0: with *Thin out local copies* on they can take the day of a complete one here, so switch the thinning or the small backups off first.

**Events by type.** Excluding an event type only stops new ones. Existing rows can be deleted right away, and a retention per event type (7, 3 or 1 day) deletes what is older when you set it (preview, safety steps, Undo) and then every night.

**Before deleting from the database** Storage Manager checks that the recorder schema is the expected one, checks the free space, runs SQLite's full integrity check (a clean result is reused for three days; when the full check takes too long, SQLite's quicker `quick_check` runs instead; a check that cannot run or runs out of time stops the deletion too) and saves what goes. The space it asks for is the room for the deletion plus the targeted backup, or the size of your last backup with the database when a full one is needed; for a database on another machine only what is written here counts. If any step fails, nothing is deleted. The activity names the backup and what was deleted.

**Preview and cleanup are bound.** The preview stores what it found and returns a plan id. The cleanup with that id deletes only what the plan lists and is still valid when it runs. Event deletion stops at the newest event when the cleanup starts. A plan is valid for 15 minutes and is used once; only a run the safety chain stopped can be repeated with it. The `cleanup` action has no preview; it selects when it runs, with the same safety chain.

**Targeted backup and undo.** Storage Manager reads the rows it is about to delete (states with their attributes, long-term and short-term statistics with their metadata, events with their data) and writes them to a compressed file under `.storage/storage_manager/undo/`, then reads the file back to check it is complete. *Undo* runs on the recorder thread: entity ids, attributes, statistic metadata and event types are matched to what the database holds now, rows that exist already are skipped, so undoing twice adds nothing and what was recorded since stays. It also enables dead entities again, switches statistics back on and puts back retention tiers and rules you did not change since; one that would hand entities to a shorter rule set since (a tier of their own over a newer one-day rule for their integration, say) stays as it is, and the Undo dialog says so. An entity renamed in the meantime gets its rows and settings back under its new id. After a Home Assistant update that changed the schema, the columns are matched; only a file that lacks a column the current schema needs is refused. Files are kept 14 days and 1 GB at most; they are part of Home Assistant's own backups. Undo first waits for a purge of the recorder still running (up to five minutes, or it refuses and changes nothing) and checks the free space: about the room the rows take again in the file plus a margin (for a database server only the margin here). More than 5 million rows, or too little space: the full backup runs instead. When a restart cuts an Undo short, the settings it puts back are applied at the next start, before any run could delete the restored rows again; *Undo* once more brings back the rest.

**A statistic to its successor.** Only a statistic whose sensor Home Assistant no longer knows, that has not been written for a day (a YAML sensor whose integration did not load is not taken for gone) and only once Home Assistant has started. The successor must be a sensor with a state class of the same kind (meter or average) and the same unit. When it has no statistic yet, the old one is renamed to it. When it has one, the old hours are put in front of the new ones, which needs the same unit, the same kind and no hour both have. A meter runs on without a drop: Home Assistant continues a sum from the newest 5-minute row, so the successor's sums are raised by the old total, or, without 5-minute rows of its own, one row carrying the old total and the current reading is added. The Energy dashboard is named in the preview when it still uses the old statistic. Both statistics are saved first; *Undo* puts the old hours back under the old name, removes the added row and takes the raise off the new sums, also those compiled since. Undo is refused once the successor's statistic was deleted or created anew, or a statistic of the old name exists again.

**Statistics from a damaged database.** Storage Manager reads the damaged copy (`home-assistant_v2.db.corrupt.…`) in small pieces and skips only the pages that are broken; in tests with simulated damage a broken page cost only the rows on it. The copy is only read, never changed. The preview says how many hours come back for which statistics, what is lost and what stays in the copy. Then the hours go into the database, one statistic at a time on the recorder thread, only where today's statistic has the same unit and kind, and only before its first hour: no value of today is replaced. Hours beyond your limits for long-term statistics are left out. The sums of meters started at 0 again after the damage; today's sums are raised by the old total and what the meter counted in between, so the Energy dashboard shows no jump. When the reading does not fit (the meter was reset or replaced), nothing is made up for the time in between. *Undo* takes exactly these hours out again; when it is cut off (a full disk, a restart), press it once more and it carries on where it stopped.

**The statistics check** uses Home Assistant's own validation (the same as *Settings → Tools → Statistics*; *Developer tools → Statistics* before 2026.8), lists the problems per statistic and links there to fix them. Hours without any statistics in the last 30 days are rare: after a restart Home Assistant compiles missed hours itself. A gap stays when it was off longer than the history reaches back, the compile failed or the clock jumped; nothing can fill it, but it explains a gap or a jump in an energy graph. Duplicate hours are counted only where the database lacks the unique index that prevents them.

**Is the nightly purge stuck?** Every night at 04:12 Home Assistant deletes what is older than its number of days. When that fails, the database grows although nothing records more. After every analysis Storage Manager looks at the oldest state or event. If it is more than three days older than it should be, still is two days later, and the old rows do not get fewer, a repair issue and *Database health* say so. They name the reason where it can be told: the database is damaged, the disk is almost full, or Home Assistant was off at 04:12 or stopped within two hours in the last three nights. Any other reason, usually an error of the recorder, is only in Home Assistant's log. The number of days is the one the recorder runs with, so what you keep longer on purpose is not reported; while you keep something for a year, a stuck purge shows only once rows are older than that year. With `auto_purge: false` nothing is checked.

**Long-term statistics by age.** Home Assistant has no purge for long-term statistics. Storage Manager deletes rows of the hourly `statistics` table older than the limit, in chunks on the recorder thread, separately for the statistics the Energy dashboard reads and for all others. The first run goes through the preview, the safety chain and a targeted backup; after that the nightly run keeps the limit. A statistic with *Keep long-term statistics forever* in its detail sheet is left out of every limit; when you take that back, the nightly run waits until you apply the limits once more.

**Making the database file smaller (repack).** Purging frees space inside the database file; the file shrinks only after a repack. A repack deletes no history: it only gives the free space inside the file back to the disk. An ordinary repack needs about twice the data that remains as free space, not twice the file. Storage Manager reads the file's free pages and picks what fits: small steps (almost no extra space), an ordinary repack, or one with the temporary copy in RAM. Small steps need a one-time ordinary repack first, which converts the file.

**Emergency path.** Below 1 GB free the normal chain usually cannot run: it needs room for a backup. The emergency path then deletes the history of deleted entities and excluded event types in small steps (an entity, or a chunk of events, at a time), needing only 64 MB per step, without a backup or undo and only after you type the number to confirm (from two items on). It reads the free space before every entity and before the events, and stops when the next step would go below that; the events then go in chunks without a new reading. It is not offered for a database on another machine or disk: deleting there frees nothing here.

**Usage detection** covers automations and scripts (switched-off ones listed separately), UI and YAML helpers, every card on every dashboard (UI and YAML mode) with its time span (a dashboard that cannot be read protects what a rule reaches), the Energy dashboard and literal mentions in YAML files.

**Programs outside Home Assistant.** AppDaemon, Node-RED, NetDaemon, pyscript and `python_scripts` are read when their folder is in the configuration folder or in `/share`; Predbat and EMHASS by their settings files there. A file with a call that reads history marks the entities it names (in AppDaemon's `apps.yaml` those of the app that makes the call); in Node-RED it is the node, or its whole tab when the node gets the entity from a message. Such an entity is protected from every rule and recommendation; one that is only read for its current value counts as used. The settings of installed apps are asked from the Supervisor: an entity named there is protected too, because the app may read its history. Settings can hold passwords: only the ids of known entities are kept, in memory, and nothing of them is logged. An AppDaemon app that calls another one (`get_app`, `dependencies`) counts like the one it calls, and Node-RED tabs joined by link nodes or subflows count together. While the Supervisor does not answer after a start, or a file or folder of such a program refuses to be read, and for a day after its folder vanished (a share that is not mounted), the use counts as unknown and rules wait.

**Renamed entities** keep their rules: retention, exclusion, switched-off statistics, dismissed recommendations and lean copies move to the new id. A shorter retention the new id still had from a deleted entity goes, so that it does not delete the history of the renamed one; an exclusion there stays. The activity names both.

---

## Databases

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

**Schema guard.** Storage Manager's own queries need certain tables and columns of the recorder. At every start, and before the functions that use them, it checks that they are there. If a Home Assistant update renamed or removed one, the analysis, the cleanups in the database, the retention per event type and the limit for long-term statistics switch off with a repair issue and a note in the panel; backups, files, retention, the recorder settings and undo keep working. CI also runs the tests against the next Home Assistant with every change and every night.

---

## Known limitations

- *Last hour only* still writes the data and removes it hourly. Use *Don't record* to avoid the writes.
- Some SQLite builds (for example on Home Assistant OS) have no `dbstat`. Sizes are then scaled to the bytes in use in the file; the split between tables stays an estimate. Home Assistant's own report has no sizes then either.
- The integrity check and the repack options exist for SQLite. MariaDB, MySQL and PostgreSQL use Home Assistant's own repack, and MariaDB and MySQL report table sizes only as estimates. With a database server, Storage Manager cannot see its free space, and Home Assistant's backups do not contain it: back it up yourself.
- A statistic can only go to a successor with the same unit and kind, only when no hour is in both, and only a day after it was last written; for anything else use *Settings → Tools → Statistics*.
- A damaged database gives back only the hourly long-term statistics of sensors that have a statistic today, with the same unit and kind (renamed ones are followed). The history of single changes, 5-minute values, events and statistics an integration writes itself stay in the copy. The last minutes before the damage can be missing, because the write-ahead file Home Assistant puts aside with it is not read. Only the copies Home Assistant puts aside itself (SQLite) can be read, not backups or other old database files.
- *When is data written?* and *who wrote when* count the rows still in the database: hours older than the recorder's retention are shown as gone, and entities with a shorter retention have fewer rows there.
- The emergency kit and the restore test can't be detected; you confirm them yourself in the panel.
- The backup made before a deletion goes to the locations of your automatic backups. Storage Manager thins out only the copies on this device; those at other locations stay until you delete them.
- The nightly run deletes only statistics that passed the age limit in the last weeks. One with much older rows (imported, taken over from a predecessor, or no longer in the Energy dashboard) waits for your yes, with a repair issue.
- Deleting long-term statistics by age removes the older periods from statistics cards and the Energy dashboard for good. Undo covers only the first run; what the nightly run deletes afterwards does not come back.
- The folder explorer reads up to 200,000 entries per scan and shows sizes as the file system reports them (logical size, not the space on disk).
- Imported long-term statistics (such as the old years of a meter) are told from the remains of a deleted sensor by their name, which Home Assistant never writes for a sensor, or by when their hours were written: an import writes many hours at once, a sensor one after the other, also when Home Assistant catches up after days off. This works for the integration *Import Statistics* too, which writes no name. A statistic with such hours stays out of the cleanup as a whole, with the hours the sensor recorded itself; delete it under Developer tools > Statistics if you want it gone. Without a name, these are not recognized: a single hour, or hours imported with a Home Assistant older than 2025.1, when they were less than about a month old at the import (or less than your retention, if that is longer); and imported values that replaced hours already there. A *dead entity* you tick yourself goes with its whole statistic, imported hours included.
- Usage detection does not see templates or programs that build entity ids, nor anything that reads from another machine or straight from the database (Grafana, scripts elsewhere); check those before shortening a history they read.
- On Home Assistant OS, an app keeps its files in a folder of its own (`/addon_configs`) that Home Assistant itself cannot open. The flows of the Node-RED app and the AppDaemon app's own folder are therefore usually not readable; the panel names these apps instead, under *Recommendations* and *Cleanup*. You can hide that notice; it comes back when another such app is there, and the detail sheet always names them. AppDaemon's apps are read when they are in the configuration folder (`appdaemon`, set with `app_dir`), and flows you export to `/share/node-red/flows.json` are read as well; export them again after a change. Files over 2 MB (flows: 30 MB) are not read, and their program is named as well. NetDaemon is always named, because most of its apps use generated classes instead of entity ids.
- History cards Storage Manager recognises: history graph, sensor, logbook, map, the trend graph on a tile card, statistics graph and statistic, and the custom mini-graph, ApexCharts and history-explorer cards, with their time span including months, years and a shift back in time (ApexCharts offsets and span start, history-explorer's default time offset); a span Storage Manager cannot read protects the entity from every rule. Another custom card, or a custom feature on a tile, keeps its entities out of a *Don't record* rule (it may draw history), but not out of a shorter retention: check it first. Dashboards that Home Assistant generates by itself (strategies) are not read, nor ApexCharts templates (`config_templates`), wildcard entities or entities added in the history-explorer card's own interface, nor cards inside auto-entities or decluttering cards. For an entity that is not recorded, the history in its more-info dialog, on the History page and in the Logbook stays empty too.
- Dead entities only count `unavailable`; entities that stay `unknown` are not listed, because many are `unknown` on purpose. Home Assistant shows entities disabled as dead as *disabled by the user*: it has no separate marker for an integration doing it.
- Undo matches rows by entity and timestamp (events by type and time); rows that were there before it started are skipped, so rows sharing a time all come back. Rows come back with new ids, so the link from a state to the state before it (`old_state_id`) is not restored; Home Assistant does not need it for history or statistics.
- Home Assistant has started on native per-entity recorder options (`recorder/entity_options`, read-only so far). Storage Manager will switch to it once it can be written.

---

## Troubleshooting

- **No breakdown by area:** it comes from the Supervisor and is not available on Container or Core installations; Storage Manager then measures the database, the local backups and the config folder itself.
- **"Don't record" has no effect:** check for the restart repair issue, and that `packages/storage_manager.yaml` exists in a folder included as packages. With an `include:` list in your recorder, an exclude only matters for entities the include matches.
- **The analysis takes long:** on large databases it reads every table once, in steps. The panel shows the progress and can stop it; the previous result stays. Home Assistant keeps running meanwhile.
- **"Home Assistant does not use these recorder settings":** since the last start the recorder runs without the number of days or the exclusions Storage Manager wrote. Restart once more first: Storage Manager has already solved what it can. When your own YAML sets the same key, it takes its own out of the package file; when the file is gone, it writes it again. Do **not** delete a `purge_keep_days` line for this: without any number Home Assistant keeps 10 days. For entities kept longer the panel names the number to write there. If the message stays, check the packages line and search the log for `storage_manager`. A Home Assistant version that keeps recorder settings somewhere else has the same effect; set the days there until Storage Manager supports it.
- **"Nothing deleted from the database":** one of the safety steps failed; the dialog says which. Free space first, or continue without a backup if you accept that deleted history can't be restored. With a database server, back it up yourself before switching off *Back up before deleting from the database*.
- **The database is damaged, or the graphs suddenly start anew:**
  1. Look at *Database → Database health*. While the database is damaged, Storage Manager deletes nothing in it and holds your backups.
  2. If Home Assistant still runs with the damaged file, restore a backup from before the damage, then press *Check now* at the error check.
  3. If Home Assistant has already put the file aside and started an empty one, *Bring statistics back* on the same page fetches the hourly values from the damaged copy. Do this before you delete that copy under *Cleanup*. Sensors need a first full hour of new statistics before their old ones can come back.
  4. Look at the Energy dashboard and a long graph. When everything is right, delete the damaged copy; until then the backups from before the damage stay.
- **"There is no key" for small backups or `create_backup`:** Home Assistant's own backup setup has not been finished. Go through it once under *Settings → System → Backups* and save the emergency kit; after that, copies away from this device are possible, encrypted unless you switch that off in Home Assistant.
- **Coming from GUI Recorder:** the Database page offers to import its exclusions. It first checks each one: an entity the Energy dashboard, a statistics card or a card's history needs is left unticked with the reason, one that no longer exists is left out, and while a dashboard cannot be read, what is known to need an entity still counts; the rest stays ticked without a recommendation. One that is already excluded in Storage Manager is left out. Only the ticked ones are imported; nothing is deleted. The import takes only the excluded entities: GUI Recorder's file also holds `purge_keep_days`, `commit_interval` and its other filters. Move those to `configuration.yaml` (or set them under **Rules → Recorder settings**) before you remove `recorder: !include gui_recorder.yaml` and uninstall GUI Recorder; otherwise the retention falls back to 10 days and Home Assistant's next nightly purge deletes everything older, without a backup.
- **Coming from DB Storage Manager:** the Database page offers to import its rules. Each one is rounded up to Storage Manager's next tier (1, 3 or 7 days), so never less stays than before; a rule longer than 7 days, or one the standard already covers, is left out, and so is an entity that already has its own setting. A rule whose tier would cut history a card or a history helper still reads is left unticked, with the reason. The limits for long-term statistics can be imported too; they apply only once you confirm them under **Rules**. The chosen tiers then go through the usual preview of what would be deleted, with backup and Undo; nothing applies before you confirm it. Uninstall DB Storage Manager afterwards, or both delete.
- **Coming from Auto Backup:** Home Assistant's daily backup with a number per location and *Small backups in between* replace most automations, without YAML. For the others use `storage_manager.create_backup`: `exclude_addons`, `exclude_folders`, `include_addons` and `include_folders` take the same names (also with `*`), `location` becomes `locations` (several, also in the cloud), and `keep_days: 7` of a daily automation becomes `series: daily` with `keep: 7`. A number instead of a date means that failed backups never use up the good ones. There is no password per backup (Home Assistant's encryption key is used), no `download_path` and no event of its own: the action fails with the reason, and its answer names the locations. Backups Auto Backup made before stay; delete them in Home Assistant when you no longer need them.
- **Coming from RS DB Hygiene Manager:** it recommends `purge_keep_days: 3650` and `auto_purge: false` in `configuration.yaml`. Do not remove these lines without a replacement when you uninstall it: Home Assistant then falls back to 10 days and its next nightly purge deletes all older history, without a backup. The safest is to keep both lines: Storage Manager works with them. To set the retention in Storage Manager instead, remove both lines, reload Storage Manager (Settings → Devices & services), set the retention under **Rules → Recorder settings**, and only then restart Home Assistant; until the restart the recorder keeps the old values. Long-term statistics are not touched by that purge. Storage Manager cannot read its rules (they live in its app); set them up again here. The Database page shows this as a notice while RS DB Hygiene Manager is installed.
- **Debug logging:**
  ```yaml
  logger:
    logs:
      custom_components.storage_manager: debug
  ```
- **Diagnostics:** Settings → Devices & services → Storage Manager → ⋮ → Download diagnostics. Please attach them to [an issue](https://github.com/johnnyh1975/ha_storage-manager/issues).

---

## Removal and recovery

- To undo exclusions, set the entities back to *Standard* in the panel and restart, and do not delete `packages/storage_manager.yaml` for it: the file also holds the number of days history is kept (raised for entities kept longer), and without it Home Assistant would delete everything older than 10 days the next night.
- Removing the integration (Settings → Devices & services → Storage Manager → ⋮ → Delete) deletes the stored settings and empties the package file. Recorder settings you made under **Rules → Recorder settings** (how many days, the commit interval, the nightly cleanup and repack) stay in that file, and a notification says so (with none, the file is deleted; a file edited by hand that cannot be read is left as it is): without them the recorder would fall back to 10 days and delete older history the next night. Delete the file yourself when you want Home Assistant's defaults. Restart so the recorder records the excluded entities again. Entities disabled as dead stay disabled; enable them under Settings → Entities. The `packages:` line in `configuration.yaml` is yours and stays. Lean copies set up from the panel are in that file too: they go with it, so first switch dashboards, helpers or the Energy dashboard that use a copy back to the original, and remove the copies' leftover entries under Settings → Entities. Statistics switched off as *Statistics nobody needs* (their `state_class` removed in that file) are compiled again after the restart. Undo files stay under `.storage/storage_manager/undo/`; delete that folder by hand. Then remove it in the Marketplace or HACS.
- **What Undo covers.** Deleted history of orphaned entities, dead entities, statistics, events, long-term statistics by age (the first run), retention changes applied at once (also rules per device, integration and event type, and *Don't record* rules) and moved statistics can be undone from the activity, and so can statistics brought back from a damaged database, as long as their file is kept: up to 14 days, and 1 GB for all files together (a file older than 14 days goes first; one inside its days is never pushed out by a new one). There is no Undo for:
  - old history beyond the retention (*Clean up now*, or the `purge` target of the action): it is never in an Undo file; while Home Assistant's nightly cleanup is on it gets no copy (Home Assistant would delete it that night), and while it is off the cleanup makes the full backup first, or stops when that is switched off (with both backup options off it goes without a copy),
  - leftover attributes (*Cleanup*, or the `unused_attributes` target of the action): no history hangs on them, so there is nothing to bring back and no backup is made,
  - a deletion too large for the targeted backup, or one whose file would push out an earlier change's file inside its 14 days (a change already undone makes room), or with the targeted backup switched off in the options (also the full backup),
  - a statistic move cut short by a restart before it was written,
  - changing the global retention or switching the nightly cleanup on: Home Assistant deletes that history itself (the panel asks first),
  - the nightly runs (retention, statistics limits and event retention after the first time) and the hourly run for *last hour only*,
  - the emergency path,
  - deleted backups and files.

  Rows come back with their old times. While Home Assistant's nightly cleanup is on, history, events and 5-minute statistics older than the recorder's retention (10 days by default) go again with it the next night, so an Undo of history keeps only what the recorder still keeps; the Undo dialog says so. Long-term (hourly) statistics are not touched by that cleanup. Storage Manager's own nightly run (the hourly run for *last hour only*) does the same for each entity's retention tier or rule as it is then: restored history older than that goes again, also for a tier the Undo left in place because putting it back would hand the entity to a shorter rule set since; set such an entity to *Standard, even against rules* first, or undo newer changes first, to keep its history. The Undo dialog counts the entities this concerns, also those of a rule per device or integration the Undo removes or leaves in place, and an Undo stays offered again while its file is kept. Events work the same way: restored events older than any rule for their event type in force then go again with the nightly run; the dialog names those event types.

  Every cleanup shows a preview first.

---

## Feature status

| Feature | Status |
|---|---|
| Disk breakdown, forecast, sensors, repair issues, byte-based database analysis, file cleanup, backup rotation | ✅ Shipped (0.1–0.3) |
| Recommendations with usage protection, safety chain, repack with little space, health checks | ✅ Shipped (0.2–0.3) |
| Rules by kind of sensor, what-if, heavy writers, statistics nobody needs, events by type, dead entities, lean copies | ✅ Shipped (0.4–0.9) |
| Undo with a targeted backup, long-term statistics by age, folder explorer, who wrote when | ✅ Shipped (1.0–1.2) |
| MariaDB, MySQL and PostgreSQL tested, emergency path, schema guard, load tests | ✅ Shipped (1.5–1.8) |
| Apps one by one, include assistant, six more languages, problem sensor | ✅ Shipped (1.6–1.9) |
| Five pages by question; database map; retention per device, integration and event type; automatic backup thinning; backup timeline; statistics check per statistic; statistics to a successor; write heatmap; Home Assistant's own database report | ✅ Shipped (2.0) |
| Single entities kept longer than the standard, a statistic kept forever; the backup plan with small backups in between, a number per location and backups of other tools; the database size in a year; statistics back from a damaged database; use by programs outside Home Assistant; caches you want to keep | 🧪 In beta (2.1) |
| Home Assistant's native per-entity recording option instead of the package file | ⏳ Once Home Assistant can write it ([architecture#1276](https://github.com/home-assistant/architecture/discussions/1276)) |
| Database migration SQLite → MariaDB/PostgreSQL | ❌ Not planned |

Release history: [GitHub Releases](https://github.com/johnnyh1975/ha_storage-manager/releases) · [Changelog](https://github.com/johnnyh1975/ha_storage-manager/blob/main/CHANGELOG.md)

---

## Translations

English, German, Spanish, French, Italian, Dutch, Polish and Portuguese, for the panel, the options, repair issues and actions. The panel follows the language set in your Home Assistant profile; a language it does not have falls back to English. Portuguese is European Portuguese: with Brazilian Portuguese set, the panel uses it and the integration's own texts (options, repairs) stay in English.

The panel carries English and German itself and loads the other languages as small files of their own, only the one your profile uses. Corrections from native speakers are welcome: the panel texts are in `frontend/src/i18n.js` (English and German) and `frontend/src/lang/`, the integration's in `strings.json` and `translations/`. `scripts/check_translations.py` checks that every language has every key and placeholder.

---

## Security

Please report a vulnerability [privately](https://github.com/johnnyh1975/ha_storage-manager/security/advisories/new), not as an issue. [SECURITY.md](https://github.com/johnnyh1975/ha_storage-manager/blob/main/SECURITY.md) says what Storage Manager talks to (nothing outside your Home Assistant installation) and how to check that a release ZIP was built by this repository.

## Contributing

```bash
# Python 3.14
pip install -r requirements_test.txt
bash scripts/check_all.sh   # ruff, mypy --strict, translations, versions and links,
                            # private data, tests with 95 % coverage per module,
                            # panel build, panel unit and browser tests (needs Chrome)

# the same tests on MariaDB or PostgreSQL (drivers: requirements_engines.txt)
python -m pytest tests -n auto --dburl="postgresql://user@localhost/sm_test" --drop-existing-db
# load tests on a generated database (see docs/load-tests.md)
python -m pytest tests/load -s --load-rows=2000000
```

Where things are: the coordinator (`coordinator.py`) gathers data and hands out work; each function is a service module of its own that uses only the coordinator's public methods (the list is in AGENTS.md). Tests live in the file of the module they test, `tests/test_<module>.py`, with shared helpers in `tests/helpers.py`; `tests/test_interface.py` pins the WebSocket commands, actions and overview keys (after a deliberate change: `UPDATE_INTERFACE=1 pytest tests/test_interface.py`).

The panel lives in `frontend/src` (Lit, bundled with esbuild): `storage-manager-panel.js` holds the frame, the status line and the activity; each page is a section of its own (`overview-section.js`, `cleanup-section.js`, `database-section.js`, `rules-section.js`, `backups-section.js`, with the health checks in `health-section.js`); the dialog, detail sheet, filters, folder explorer and time window are in `components/`. The browser tests run the panel against recorded answers (`frontend/test/harness.mjs`), with axe on every page in the light and dark theme. The built file is committed so installs need no build step. Rules for contributions are in [AGENTS.md](https://github.com/johnnyh1975/ha_storage-manager/blob/main/AGENTS.md). Releases are made by the maintainer through **Actions → Release**.

---

## Credits

- [HA Housekeeper](https://github.com/bertel2020/HA-Housekeeper) (MIT) inspired the safety chain, the attribute insights, the analysis in steps, several backup checks and the statistics check. The code is written for Storage Manager.
- [GUI Recorder](https://github.com/martinandersen84/gui-recorder) (first published as ideaalab/gui-recorder) showed that recorder exclusions belong in a UI, also for a whole device; Storage Manager can import its settings.
- [Storage Monitor](https://github.com/MacSiem/ha-storage-monitor) gave the idea for the notifications to phones.
- [RS DB Hygiene Manager](https://github.com/Raketenschnecke/rs-db-hygiene-manager) (MIT) gave the ideas for the plausibility check of the usage, the notice before a rule first cuts older history, the overridden rules in *Why does this retention apply?* and the forecast in a rule's dialog. The code is written for Storage Manager.
- [Database Doctor](https://github.com/clahen86/ha-database-doctor) (MIT) gave the idea to bring statistics back from a damaged database. The code is written for Storage Manager.
- Built with the [Home Assistant developer documentation](https://developers.home-assistant.io/).

## License

[MIT](https://github.com/johnnyh1975/ha_storage-manager/blob/main/LICENSE)
