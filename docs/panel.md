# The panel, page by page

Storage Manager is a panel in the sidebar with five pages. A status line on every page shows the free space, whether the backups protect, and the last thing you did or that failed; selecting it opens the **activity**: the last 150 things Storage Manager did, day by day, with **Undo** wherever it still can (an entry whose Undo file is still kept stays listed however much happened since). What came back says so in its own line; a click there offers Undo once more.

![The activity: what was deleted, by day, with Undo and what was undone (example data)](images/activity.png)

## Overview: how full is it, and what can go?

- **What can be freed** stands on top, as one bar: what goes for good (backups, caches), what can be brought back for 14 days (history of deleted entities), what costs nothing (empty space in the database file), and what shorter retention would add. **See the cleanup** leads to the steps; nothing is deleted before a preview. When nothing needs a look, it says so.
- **The disk as one bar**: database, local backups, the rest of the configuration and what lies outside Home Assistant. With the Supervisor (Home Assistant OS or Supervised) also app data, media, share and system.
- **Forecast**, next to the disk: when it is full at today's growth, as a range, and the same after the cleanup.
- **Database** and **apps**: the size and its growth, the biggest consumer and the notes of the health check; and the biggest apps as the Supervisor reports them, with folders a removed app left behind.
- **Explore folders**: what takes the space in the config folder, media, share and your own folders, as a map you can open level by level, with the largest files. Read-only.
- **Latest**: the three latest actions; a click opens the activity.
- **First visit**: until the first analysis has run, a card says what is already shown and what follows.
- **Emergency path** below 1 GB free: first what frees space outside the database, then the biggest causes one step at a time, then making the database file smaller.

| On a phone | Explore folders |
|---|---|
| ![The overview on a phone (example data)](images/mobile.png) | ![The config folder as a map of its subfolders, with the largest files (example data)](images/explorer.png) |

## Cleanup: free space in one go

![Cleanup: steps grouped by whether they come back, with the free space before and after beside them (example data)](images/cleanup.png)

- The steps are grouped by **whether they come back**: from the disk (red, for good), from the database (blue, saved first, **Undo** for up to 14 days), and making the database file smaller. The arrow of a step opens its list. Leftover attributes, which no entry in the history uses any more and Home Assistant never deletes by itself, are a group of their own: no history hangs on them.
- **What you free** shows the free space today and afterwards, and what only comes free inside the database. When nothing is saved first, or the backups need a look, it says so. **One button** previews the whole selection; nothing goes before you confirm.
- While it runs, the cleanup shows its steps (files and backups, checks and backup, deleting in the database, making the file smaller) and ends with what was freed.
- **Your decision**: what no tick can do, such as shorter retention or debug logging; a click opens the right page.
- **Look at each part**, a line for each list: dead entities (unavailable for at least 7 days, or no longer provided by their integration for a week), helpers and automations switched off for 30 days, sensors the Energy dashboard no longer makes, statistics nobody needs, events by type, caches and old logs, and the largest files.
- **Bring old statistics back**: after damage Home Assistant starts an empty database and puts the old one aside. **Database > Bring old statistics back** reads the hourly values that are still in that one, in a backup (also an encrypted one, or one at another location), in the copy in InfluxDB, or in another old database file you put into the configuration folder, and puts them where today hours are missing, in front of the first one and in gaps in between, before you delete the file. The same way in is beside **Corrupt database copies** and below a gap under **Database health**. Values in another unit of the same kind, such as Wh and kWh, are converted, and a meter's total runs on without a jump.

  ![Bring old statistics back: where from, and what comes back and which days stay empty, before anything is written, light and dark (example data)](images/rescue.png)

  Values of an entity that is gone, for example after a device was replaced or renamed, need a successor. The result lists them under **Old entities without a successor**; **Choose successor** shows the entities of today with a matching unit, similar names first. Nothing is chosen for you. Before anything is written you see where the old values join up, which days stay empty, and how much was used per day then and now. [What the choice does](how-it-works.md#bringing-old-statistics-back).

  ![Old entities: the successor is chosen, and below it where the old values join up, the use per day then and now, and what could speak against it, light and dark (example data)](images/rescue-successor.png)

- **Keep a cache you want to have**: under **Files that can be cleaned**, **Keep** takes a category out of the recommendations and out of every cleanup, also of the action, for example the text-to-speech cache, so that announcements already made still play when the cloud service is down.

## Database: what fills it?

What needs a look stands on top, a line for each: a finding of **Database health**, outdated rows nothing deletes, a damaged old database, trouble with the long-term data. A click opens it. Below it are the map, the entities and the two charts over time. The lines at the end lead to everything else: the same lines while all is well, and the page **Long-term data**.

![The Database page on a phone: the notes on top, size, map, the biggest entities, size over time, the hours in which most is written, and the lines to everything else, light and dark (example data)](images/database-phone.png)

![The database as a map by integration; selecting one shows the devices (example data)](images/database.png)

- **A map of the database** in bytes per integration; selecting one shows its devices, and the device's entities sit beside the map with their retention. Size or rows per day. On a phone the list below the map names its colours.
- **Database health**: write buffer (WAL), growth, whether Home Assistant's nightly cleanup keeps up (and why not), error check, sudden heavy writers and the **long-term statistics**: what Home Assistant reports per statistic in plain words (a changed unit, a sensor that is gone), hours without any statistics, and hours a statistic has twice. Hours in which a meter probably counted its whole reading once more are listed as **possible wrong meter jumps**: **Look** shows the hours now and once corrected, and only your yes corrects them, [with Undo](how-it-works.md#wrong-meter-jumps).
- **A statistic to its successor**: after a device swap the new sensor starts a statistic of its own and the Energy dashboard loses the years before. Storage Manager moves the old statistic to the new sensor instead of deleting it, with the meter running on without a drop.
- **When is data written?**: new states per hour over the last week; a field shows who wrote in that hour.
- **Long-term data**: a page of its own for InfluxDB, the archive and Grafana. A line of the Database page leads there and says when something is wrong. Connect an InfluxDB, or see what one you use already gets. See [how it works](how-it-works.md#long-term-data-in-influxdb).
  - **On top**: whether InfluxDB and Grafana answer, how far back Home Assistant and InfluxDB reach, how much space InfluxDB takes, and what a year adds.
  - ***Your setup***: one line with your filter in short and the number of notes. It opens with a click, and by itself when something is wrong.
  - ***New values***: one list with a switch for each entity, also beside a filter of your own in YAML. *Suggestions* are entities of little use there.
  - ***Refused***: entities whose values InfluxDB does not take, each with the reason and what helps. A notice above the list leads there. *Check now* looks again. See [refused values](how-it-works.md#refused-values).
  - ***Send less***: leaves out name, icon, and kind with every value.
  - ***Copy long-term statistics***: whether all is copied, and when it was last compared.

  ![The page for long-term data: InfluxDB and Grafana connected, how far back each side reaches, the space it takes, and the lines to what is sent and to the setup, light and dark (example data)](images/influxdb.png)

  ![A switch just set, with Undo, and the same switch in an entity's sheet, light and dark (example data)](images/influxdb-switch.png)
- **Charts with Grafana**: finds your Grafana or installs it as an app, connects it to InfluxDB and creates a dashboard for all years of an entity. While InfluxDB is not connected, both are set up in one block, each as an app or at an address you enter or let it search for. See [how it works](how-it-works.md#charts-with-grafana).

  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/grafana-dark.png">
    <img src="images/grafana.png" alt="InfluxDB and Grafana: how to set up each of the two, the steps of both at work, the chart on the page once it is set up, and the dashboard opened in Home Assistant (example data)">
  </picture>

- **Archive history**: with InfluxDB connected, move the old single values of chosen entities there and keep only 1, 3 or 7 days in Home Assistant. It starts with the entities where that is worth it, copies and checks first, and asks before anything goes. See [how it works](how-it-works.md#archive-old-history).

- **Size over time**: the database size with your changes marked; drag a range, or open *Who wrote?*, to see who wrote in it.
- **The entity list**, on a phone the biggest five with all others one tap away, with filters (integration, device, usage, origin, last write, retention, status), and a **detail sheet** per entity. It starts with what to do: a recommendation with the size before and after, a planned change waiting for **Apply**, or that nothing is to do. Below: how long it stays and why, who uses it, and what it writes per day. **Look closer** opens what causes new rows, the biggest attributes, the time of day, the stored rows, and a _lean copy_ that records the value only.

| Database health | A statistic to its successor |
|---|---|
| ![Database health: how many checks need a look, the statistics with a problem, and a gap on a strip of 30 days (example data)](images/health.png) | ![Choosing the successor of a statistic, with what happens before it is moved (example data)](images/move-statistic.png) |

| When is data written? | Who wrote in that hour |
|---|---|
| ![The size over time beside the new states per hour over seven days, the busiest hour marked (example data)](images/heatmap.png) | ![The entities that wrote most in one hour, with rows and bytes (example data)](images/time-window.png) |

![Detail sheet of an entity: the recommendation with the size before and after, how long it stays, who uses it, and what it writes (example data)](images/detail.png)

## Rules: what applies for good

![Rules: how long things stay, as a ladder with one entity kept for a year, and the recommendations with their reason and saving (example data)](images/rules.png)

- **How long things stay**: the standard and everything that differs from it, as a ladder from _last hour only_ to **forever**; each row leads to where it is changed. Three bars below say how large the database will be in a year, and with the recommendations.
- **Keep longer or shorter**: one list of rooms, devices, kinds of sensor, integrations and entities. Search or pick a group, tap a row and enter the days, from 1 to 3650. Rules also reach entities added later. Everything else keeps the standard.
  - Longer applies at once, with Undo in the message. Shorter first shows what goes. The same holds for an entity's own time in its detail sheet.
  - Rooms and kinds of sensor can only be kept longer. A device or an integration can also **stop recording** altogether; the device's sheet says when it is recorded only partly.
  - *What if two rules fit?* shows which one counts ([the order](how-it-works.md#retention)).
  - Under **Set** is everything that differs from the standard, also what your recorder configuration excludes.
  - When an entity leaves its room, a note says until when its older history stays, with **Keep** and **Let it be deleted**.
- **Recommendations** with the reason ("91 % of it is attributes, hardly any states", "a technical value, its history is hardly ever needed") and the saving. **Plan** one or all of them, or dismiss them. Nothing is deleted until **Apply**, which first shows what goes and what can be brought back.
- **All settings**, one line each that says how it is set, and opens with a click:
  - **Events**: an event type can be kept 7, 3 or 1 day instead of the standard. Setting it deletes the older events right away, after a preview and the safety steps, with Undo.
  - the **recorder settings** without YAML: retention, commit interval, nightly cleanup, exclusions, with a _what if_ for other values,
  - **how long InfluxDB keeps values**: one time for all entities, shown as a row of its own in the ladder; an entity can have its own in its sheet, and archived entities have one together. Only with InfluxDB 1 or 2 connected. See [how it works](how-it-works.md#long-term-data-in-influxdb),
  - **long-term statistics by age**: Home Assistant keeps them forever; the Energy dashboard gets its own limit,
  - **recommendations by kind of sensor** ([the rules and their sources](sensor-rules.md)),
  - the **include assistant**: what recording only the entities you use would mean,
  - **[Save and transfer settings](#save-and-transfer-settings)**: bring earlier settings back, or take them to another Home Assistant.

![Keep longer or shorter on a phone: the room Kitchen set to 400 days with what it means, and the saved rule with Undo in the dark theme (example data)](images/keep-longer.png)

### Save and transfer settings

![Save and transfer settings: save or load a file, and the earlier states with what differs from now (example data)](images/settings-copy.png)

**What belongs to it:** the retention of entities, rules per device, room, kind of sensor, integration and event type, recommendations by kind of sensor, exclusions, recorder settings, limits for long-term statistics, statistics kept forever or switched off, files that stay, the small backups, and the options of the integration.

- **Earlier states.** Storage Manager keeps the state before each change, the last 10; of many changes in a row, those in between go first. The list says until when each was in force and how it differs from now. **Bring back** replaces the present settings, which then become an earlier state themselves.
- **As a file.** **Save as a file** writes the settings in force. **Load a file** replaces the settings here, or in another Home Assistant with the same or a newer version of Storage Manager. Parts the file does not have stay as they are.
- **The preview comes first.** It shows what changes, which history is deleted right away (after the safety steps, with Undo for up to 14 days), and what Home Assistant's nightly cleanup, the thinning of backups or the small backups delete later for good; that part stands first and needs a tick. With a damaged database, nothing that deletes can be loaded. If something has changed by the time you confirm, you see the new preview instead. If a safety check stops the deletion, no setting is changed.
  <img src="images/settings-preview.png" width="420" alt="The preview before an earlier state comes back: what goes for good with its tick, what can be undone, and what changes (example data)">

- **Left out and named:** entities, devices, integrations, folders, backup locations, apps and notification targets that do not exist there, and what `configuration.yaml` sets. A device is recognized by its id, otherwise by its name, manufacturer and model, if only one matches.
- **Limits for long-term statistics** delete nothing until you apply them under *Keep long-term statistics*.
- **Not part of it:** history and statistics themselves, backups, single backups you keep, dismissed recommendations, entities you disabled as dead, lean copies, and everything about InfluxDB: the connection, the choice of entities and their switches, *Send less*, how long it keeps values, and what is archived. For an entity the archive shortened, the file holds the time it had before, so that loading it elsewhere deletes nothing without an archive. The file holds names of entities, devices and folders, but no passwords or access tokens.

## Backups: do they protect?

![Backups: a verdict with every check, and the plan with how far back it takes you (example data)](images/backups.png)

### The verdict and its checks

The verdict says whether the backups protect. It checks:

- the schedule, the newest backup, and failed attempts,
- apps and folders that could not be saved,
- a copy off this device, and its age at each place,
- encryption, size, and room for the next one,
- whether you saved the emergency kit, and whether you tested a restore in the last six months.

A check that needs a look leads to its own cause: **Set up a schedule**, **Set up a place**, **See the error**.

![Two backup checks that need a look: an app and a folder missing in the newest backup, and an outdated copy at one place (example data)](images/backup-checks.png)

- **Back up now** is at the top and makes a backup with the settings of the automatic ones. Afterwards Home Assistant deletes its oldest automatic ones beyond its number, so do not make several in a row while something is broken.
- **How old the copy is at each place.** With copies at more than one place off this device, the newest at each is listed. A place of your automatic backups that has fallen behind by more than 8 days gets a warning, even when another place has a fresh copy. Places Home Assistant's schedule does not use are only listed.
- **Only your own backups count.** When several Home Assistants store on the same share, the ones of another installation protect nothing here, and nothing here is deleted for them. A backup without an installation id (made by the Supervisor itself, for example with `hassio.backup_full`) counts for the checks, but not as the safety backup before a deletion.
- **Hide a warning** you have good reasons for, for example because your virtual machine is backed up as a whole. It comes back when its situation changes and can be shown again below the checks. This works for:
  - a missing schedule, no recent copy off this device, no encryption, an old restore test,
  - the database or apps left out of the automatic backup,
  - two tools that both delete backups, and Google Drive Backup counting the small ones.

  A missing or failed backup cannot be hidden.

### Your backup plan

The plan says how far back it takes you and has one line each for Home Assistant's daily backup, the small ones in between, and the thinning on this device. Every line opens a dialog to switch it on or change it.

- **Set up what is missing, step by step.** **Set up a place** lists where the copies can go (Nextcloud, a NAS, Google Drive, and more), says what you need, and opens Home Assistant's own setup for it. Back in Storage Manager one step uses the new place for the automatic backups. Daily backups and the database in them are switched on the same way.
- **What stays in Home Assistant**: addresses and passwords, and its first backup setup with the encryption key and the emergency kit.
- **A number per location** for the automatic backups: how many Home Assistant keeps at each, for example 3 here and 14 in the cloud. This is Home Assistant's own setting; it deletes after its next backup.
- **A timeline** of every backup on this device: what stays and why, what goes, and which ones exist only here.

### Keep a single backup

The tick **Keep** beside a backup in the list holds a state for good, for example the one from before a big change.

- Storage Manager then never deletes it: not when thinning out, not beyond the number of small backups, not with the action `create_backup`. This holds at every location.
- **Home Assistant deletes some by its own number**: automatic backups, unless it keeps them all, and those it makes before an app update. The tick is not there for them. Make a backup by hand in Home Assistant for a state you want to hold on to.
- **Taking the tick off** asks first when the backup would then be deleted.
- Other tools, such as Google Drive Backup, delete by their own rules and do not know about it.
- Versions before 2.1.0b3 do not know it either, and removing the integration forgets which ones you keep. See [Going back to 2.0](upgrading.md#going-back-to-20).

### Small backups in between

Once you switch them on, they save the configuration every 1 to 12 hours, next to Home Assistant's daily backup, at the locations you choose. Unless you change it, that is every 4 hours and the last 12.

- **What is in them**: everything in the configuration folder, also the Undo files of Storage Manager. Single apps, for example for Zigbee or MQTT, can come along. With the database they hold the history up to the last one, but get almost as large as a full backup.
- **When they wait**: when Home Assistant's own backup is about to start. They need at least 1 GB free here, or twice the size of the last small one when that is more.
- **How many stay**: they keep their own number of copies. The oldest goes only after a new one is stored at the same location, and never while the new one lacks a chosen app or the database is damaged. When a chosen app is uninstalled, the newest copy that holds it stays.
- **When they fail**: after three failures in a row the problem sensor turns on, and your phone gets a message when you chose one in the options.
- **Without an encryption key** (Home Assistant's backup setup is not finished) none is stored away from this device, because every password in the configuration would be readable there. Finish that setup first, or keep them on this device.

**With the app Google Drive Backup**: it counts the small ones by default and can delete older full backups for them. Storage Manager warns about it, and switching them on for this device or a network storage then needs an extra tick.

- If the app makes your backups, switch on its setting **Ignore Other Backups**. It then uploads only its own, **no longer those of Home Assistant**.
- If Home Assistant makes them and the app only uploads, leave that setting off, and store the small backups only in a cloud or do without them.

<img src="images/small-backups-tick.png" width="300" alt="Small backups on a phone: the warning about Google Drive Backup, the box to tick in a frame, and the button that waits for it (example data)">

### Backups of other tools

With Home Assistant's own schedule off, backups that arrive in a rhythm are recognized, whichever app, integration, or automation makes them.

- **Google Drive Backup, Samba Backup, and OneDrive Backup** upload past Home Assistant and report it themselves, so their copy off this device counts as well.
- **Auto Backup** is named: a failed backup shows with its reason, and a note appears when both it and Storage Manager delete old backups.
- **Limits**: the timeline and the thinning know only the locations of Home Assistant itself. Apps and folders that could not be saved are known only for backups Home Assistant makes itself.

### Thin out automatically

Every night this keeps 7 daily, 4 weekly, and 6 monthly local copies (adjustable), manual ones included. Full backups and partial ones (an app update) each keep their own schedule.

- **Switch it on and off** with **Thin out every night** under **Thin out local copies** in the plan, after a preview of what goes, or in the options. **Thin out now** under **Space on this disk** does it at once, after a question of its own. It needs the nightly maintenance on, which is the default.
- **Only delete if stored elsewhere** (on by default): a local copy only goes when the same backup is also kept off this device.
- Nothing goes while the database is damaged.

![Space on this disk: what the local backups take, how much the plan can delete, and the button Thin out now (example data)](images/backup-space.png)

| Backups another tool makes | Set up a place |
|---|---|
| ![The backup checks when Google Drive Backup makes the backups: who made them, and the copy off this device it reports (example data)](images/backup-tools.png) | ![The places for copies off this device: Nextcloud, a NAS or network share, Google Drive, OneDrive and more (example data)](images/backup-places.png) |

![Backups on a timeline: daily, weekly and monthly copies that stay, those that go, filled when also kept off this device (example data)](images/timeline.png)

## Languages

The panel speaks English, German, Spanish, French, Italian, Dutch, Polish, and Portuguese, and so do the options, repair issues, and actions. The panel follows the language set in your Home Assistant profile; a language it does not have falls back to English. Portuguese is European Portuguese: with Brazilian Portuguese set, the panel uses it and the integration's own texts (options, repairs) stay in English.

## Light and dark

Light and dark follow your Home Assistant theme:

![The database page in the dark theme (example data)](images/dark.png)
