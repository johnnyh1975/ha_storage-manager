# Coming from another tool

How the tools differ is on the page [Storage Manager compared](comparison.md).

## GUI Recorder

The Database page offers to import its exclusions. Nothing is deleted, and only the ticked ones are imported. It first checks each one:

- An entity the Energy dashboard, a statistics card, or a card's history needs is left unticked, with the reason. While a dashboard cannot be read, what is known to need an entity still counts; the rest stays ticked without a recommendation.
- One that no longer exists, or is already excluded in Storage Manager, is left out.

**Before you uninstall GUI Recorder**: the import takes only the excluded entities. Its file also holds `purge_keep_days`, `commit_interval`, and its other filters.

1. Move those to `configuration.yaml`, or set them under **Rules > Recorder settings**.
2. Then remove `recorder: !include gui_recorder.yaml` and uninstall GUI Recorder.

Otherwise the retention falls back to 10 days, and Home Assistant's next nightly purge deletes everything older, without a backup.

## DB Storage Manager

The Database page offers to import its rules:

- Each one is rounded up to Storage Manager's next tier (1, 3, or 7 days), so never less stays than before.
- A rule longer than 7 days, or one the standard already covers, is left out, and so is an entity that already has its own setting.
- A rule whose tier would cut history a card or a history helper still reads is left unticked, with the reason.
- The limits for long-term statistics can be imported too. They apply only once you confirm them under **Rules**.

The chosen tiers then go through the usual preview of what would be deleted, with backup and Undo. Nothing applies before you confirm it.

Uninstall DB Storage Manager afterwards, or both delete.

## Auto Backup

Home Assistant's daily backup with a number per location and **Small backups in between** replace most automations, without YAML. For the others use `storage_manager.create_backup`:

| Auto Backup | Storage Manager |
|---|---|
| `exclude_addons`, `exclude_folders`, `include_addons`, `include_folders` | the same names, also with `*` |
| `location` | `locations` (several, also in the cloud) |
| `keep_days: 7` of a daily automation | `series: daily` with `keep: 7` |

- A number instead of a date means that failed backups never use up the good ones.
- There is no password per backup (Home Assistant's encryption key is used) and no `download_path`.
- There is no event of its own: the action fails with the reason, and its answer names the locations.

Backups Auto Backup made before stay. Delete them in Home Assistant when you no longer need them.

## RS DB Hygiene Manager

RS DB Hygiene Manager recommends `purge_keep_days: 3650` and `auto_purge: false` in `configuration.yaml`.

**Do not remove these lines without a replacement when you uninstall it.** Home Assistant then falls back to 10 days, and its next nightly purge deletes all older history, without a backup. Long-term statistics are not touched by that purge.

The safest is to keep both lines: Storage Manager works with them. To set the retention in Storage Manager instead:

1. Remove both lines.
2. Reload Storage Manager under **Settings > Devices & services**.
3. Set the retention under **Rules > Recorder settings**.
4. Only then restart Home Assistant. Until the restart the recorder keeps the old values.

Storage Manager cannot read its rules (they live in its app); set them up again here. The Database page shows this as a notice while RS DB Hygiene Manager is installed.
