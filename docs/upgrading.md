# Upgrading and going back

See the [changelog](../CHANGELOG.md) for every change.

## From 2.2 to 2.3

There is nothing to set up again. Once a day, Storage Manager looks through the statistics of your meters for [wrong jumps](how-it-works.md#wrong-meter-jumps) and lists them under **Database health**; it corrects none by itself.

### Going back to 2.2

Your history and the statistics you brought back or corrected stay as they are. Only **Undo** is limited: 2.2 knows neither hours brought back into a gap nor corrected meter jumps. It refuses to undo these and changes nothing. If you want to take one back, press **Undo** before you go back.

## From 2.1 to 2.2

There is nothing to set up again. An InfluxDB you use already stays as it is: *Send less*, the switches of the entities, a time for old values, and the archive do nothing until you choose them.

Two things run by themselves with an InfluxDB that is connected, and neither deletes anything. What it missed while it was away is added afterwards. And every night, the state of an entity that did not arrive is sent once more, to find out whether InfluxDB [refuses it](how-it-works.md#refused-values).

`binary_sensor.storage_manager_problem` can also name `influxdb`, `influxdb_archive` and `influxdb_refused` in its attribute `problems`. See [what they mean](entities.md#binary-sensors).

### Going back to 2.2.0

No preparation is needed: 2.2.1 stores nothing that 2.2.0 does not know. With Home Assistant 2027.1, 2.2.0 cannot free space when the disk takes no more files.

### Going back to 2.1

**2.1 does not know the archive nor the longer times and can delete history the next night.** Go through these steps before, in this order; skip what you never used:

1. [Switch the archive off](#going-back-to-220b2-with-influxdb).
2. [Prepare the longer times](#going-back-to-220b2-or-older-with-longer-times).
3. [Take back what is sent to InfluxDB](#going-back-from-220b2).

### Going back to 2.2.0rc1 or 2.2.0b3

No preparation is needed for your history. 2.2.0b3 counts the day's notice before a rule first deletes older history also while Home Assistant is off. Both do not know *Leave attribute out* for refused values: the attribute is sent again, and InfluxDB refuses these values again. To keep it left out, add it to `ignore_attributes` under your own `influxdb:` lines first.

### Going back to 2.2.0b2 with InfluxDB

2.2.0b2 knows what you switched off, but not what you switched on beside a filter in YAML, nor the rooms and labels added there. It forgets these, and they are no longer sent. It does not know Grafana either and forgets the connection; the dashboard and everything else in Grafana stay.

It does not know the archive either. It would delete the history of archived entities after the short time **without looking into InfluxDB**, and the time for all values in InfluxDB would count for the archive too. Before you go back, in this order:

1. Under **Database > Long-term data > Archive history** (in 2.2 directly under **Database**), open *Archived* and switch the entities off one by one; there is no switch for all. Each gets back the time it had, also a longer one.
2. If a time for all entities is set under **Rules > Keep in InfluxDB**, choose *Forever*. Otherwise the older version deletes archived values that are older.
3. Then follow the steps for [longer times](#going-back-to-220b2-or-older-with-longer-times). Do them last, because step 1 can bring longer times back.

### Going back to 2.2.0b2 or older with longer times

Older versions know longer times only for single entities, and only 30, 90, 365 and 730 days. **They would delete the older history of everything else you keep longer the next night.** Before you go back:

1. Under **Rules > Keep longer or shorter > Set**, give every entity with another longer time one of these four, or the standard.
2. Remove the longer rules for rooms, devices, kinds of sensor and integrations. When their older history should stay, first set the retention under **Rules > Recorder settings** to your longest time and restart: then everything stays that long.

### Going back from 2.2.0b2

2.2.0b1 and 2.1 do not know *Send less*, the list of entities left out, or how long InfluxDB keeps values, and forget these settings. Before you go back:

1. Under **Database > Long-term data > New values** (in 2.2 under **Database > Long-term data in InfluxDB**), switch *Send less* off. In the list of entities, open *Changed* and switch everything back. Going back to 2.1, also set the choice of entities to **All**. Otherwise the file `packages/storage_manager_influxdb.yaml` keeps applying, and no page shows it any more. You can also delete this file and restart Home Assistant. 2.2.0b1 writes the file anew by itself when you have chosen entities.
2. Undo what you want back in InfluxDB. The older versions cannot bring these values back.

Older versions delete nothing in InfluxDB, so from then on it keeps everything again. 2.1 does not know the copy of the long-term statistics either: it stops, and what was copied stays. After the next upgrade, switch it on again; what is missing is added.

## From 2.0 to 2.1

There is nothing to set up again, and Home Assistant 2025.12 is enough (2.0 needed 2026.10). Keeping entities longer and the small backups do nothing until you choose them.

- **Rotate local backups** in the options is now called **Thin out local copies**. It can also be switched on and changed on the **Backups** page.
- `binary_sensor.storage_manager_problem` can also name `small_backups` in its attribute `problems`.
- Entities that a program outside Home Assistant uses (AppDaemon, Node-RED and others) are now protected. A rule for a device or an integration can therefore delete less than before, and rules wait while the files of such a program are temporarily not readable. A shorter time you already set for such an entity stays, but is flagged.
- The `cleanup` action no longer deletes imported statistics it recognizes.
- With an age limit for long-term statistics, statistics with much older rows wait for your yes, with a repair issue, instead of being deleted at night.

### Going back to 2.0

Coming from 2.2, first go through the steps for [going back to 2.1](#going-back-to-21): 2.0 does not know the archive either.

Going back needs Home Assistant 2026.10 or newer. When you keep entities longer, first set the retention under **Rules > Recorder settings** to your longest time and restart. Otherwise Home Assistant deletes their older history. The details, also for small backups, are under [Keeping history longer](how-it-works.md#keeping-history-longer).

2.0, 2.1.0b1 and 2.1.0b2 do not know [backups you keep](panel.md#keep-a-single-backup) and can delete them. Before you go back, switch off **Thin out local copies** and the small backups, or store a copy of these backups elsewhere.

## From 1.x to 2.0

2.0 orders the same functions by the question you have, in five pages instead of tabs by data type. Nothing is lost; your rules, dismissed recommendations, undo files and history stay.

| In 1.x | In 2.0 |
|---|---|
| Overview: disk, forecast, savings | **Overview**, as before, with the disk as one bar and the forecast as a chart |
| Database: recommendations | **Rules > Recommendations** |
| Database: dead entities, switched off, statistics nobody needs, events | **Cleanup > Look at each part** |
| Database: health, entity list, detail sheet, effect chart | **Database**, below the new map |
| Files: caches, logs, repack | **Cleanup** (**Caches and old logs**, **Make the database file smaller**) |
| Files: apps, folder explorer | **Overview** |
| Settings: recorder settings, kinds of sensor, include assistant, statistics by age | **Rules > All settings** |
| Backups: checks and list | **Backups**, with a verdict, the thinning and a timeline |
| Overview: history with Undo | **Activity**, from the last action in the status line on every page (and **All activity** in the overview) |

### Nightly thinning of backups

The backup rotation in the options now also thins out local copies every night (at 04:37), not only in a cleanup. It counts every local backup, also the ones you made by hand, and deletes those outside the daily, weekly, and monthly schedule. With **Only delete if stored elsewhere** on, it deletes only those also kept off this device.

- **If the rotation was already on in 1.x**, the nightly thinning waits: a repair issue says how many copies it would delete and asks for your yes. Switching the rotation off and on again counts too. Until then it thins out only in a cleanup, as in 1.x. Look at the timeline on **Backups** first.
- **New installations** have the rotation off until you switch it on.

### Automations that use actions or buttons

- `storage_manager.cleanup`, `storage_manager.set_retention` and the cleanup and repack buttons now fail with an error when a safety step stops them (full disk, damaged database, no backup), instead of finishing quietly without deleting. An automation that should carry on regardless needs `continue_on_error: true`.
- `cleanup` with `targets: [backups]` deletes no backup while the backup rotation is off in the options.
- `storage_manager.run_nightly` now also applies the retention rules per event type and, once you agreed to it, thins out backups.

### Going back to 1.9.1

Coming from 2.1 or 2.2, first go through the steps for [going back to 2.0](#going-back-to-20).

From 2.0, going back is possible in HACS, and nothing is deleted by it. But 1.9.1 does not know the rules per device, integration, and event type, the **Don't record** rules, or the renames:

- Once 1.9.1 has saved its settings, they are gone.
- Entities that only a **Don't record** rule kept out are recorded again after the next restart.
- Coming forward again after the options were saved in 1.9.1, the nightly thinning of backups waits for your yes once more.
