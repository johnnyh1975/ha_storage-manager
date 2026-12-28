# Actions

Ready automations that use them are under [Examples](examples.md).

Actions are for administrators; automations may call them. A sensor never starts a deletion; an action does, also when an automation calls it.

## Clean up

The `storage_manager.cleanup` action cleans up and returns what was or would be freed.

- `targets` (optional): what to clean: `backups`, `files`, `orphans`, `statistics`, `purge`, `unused_statistics`, `events`, `unused_attributes`, `repack`, `docker`. Dead entities, moved statistics, and long-term statistics by age are only in the panel, with a selection and a preview.
- `dry_run` (optional, default `false`): only report what would be freed.

There is no preview: the action selects when it runs, with the safety chain.

- **Without `targets`** it runs the safe ones: files Home Assistant makes again by itself, except those you keep, and the backups when the rotation is on. These files are the ESPHome build cache, the TTS cache, Zigbee2MQTT logs, and core dumps; Home Assistant's own old logs are only listed for review.
- **`orphans`, `statistics`, `unused_statistics`, and `events`** take everything that qualifies, also statistics the panel leaves unticked because they could move to a successor. `events` means events of types the recorder excludes. Imported statistics without new hours are only in the panel, where you see them first.
- **`unused_statistics`** switches the statistics off in the package file (it removes their `state_class` via `customize`). That takes effect after a restart, which a repair asks for.
- **`backups`** deletes nothing while the rotation is off in the options.
- **Order**: files and backups go first. When a safety step then stops the database part, the action fails with the reason, and nothing is deleted from the database.

## Analyze database

The `storage_manager.analyze_database` action runs the analysis and returns the 20 largest entities; while one runs, it waits for it and returns its result. It has no fields.

## Set retention

The `storage_manager.set_retention` action sets how long the history of entities is kept.

- `entity_id` (required): the entities to change.
- `tier` (required): `default`, `7`, `3`, `1` (days), or `drop` (_last hour only_). The longer times (30 days to 2 years) are set only in the panel.
- `purge_now` (optional, default `true`): delete older history right away instead of at the next scheduled run.

Deleting older history goes through the safety chain and has Undo. When a safety step stops it, the action fails and nothing is changed.

- **No usage protection**: unlike the panel, the action also shortens a history a dashboard reads.
- **`tier: default`** removes the entity's own tier, so a rule for its device or integration applies again.

## Run the nightly maintenance

The `storage_manager.run_nightly` action runs the nightly maintenance now and returns what it did. It has no fields.

## Create a backup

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

### Names and locations

- Apps (add-ons) go by name or slug, also with `*`; backup locations by name or id.
- A name that matches nothing does not stop the backup: it is listed under `not_found` in the answer.
- Apps and folders need Home Assistant OS or Supervised. While the Supervisor does not answer, the action fails instead of making a backup without your apps.
- With the MariaDB app, `include_database` takes that app along. A database on another server is in no backup of Home Assistant, and the answer says `database: false`.
- Without an encryption key (Home Assistant's backup setup is not finished), the action fails when one of the locations is off this device, and stores nothing: the backup would be readable there.

### What it deletes

The action deletes nothing unless you give `keep`. Then at most that many backups of the same `series` stay at each location, and older ones of that series go for good, after the new one is stored there complete.

- `keep` without `series` is refused, so two automations never delete each other's backups.
- A backup you keep (the tick **Keep** on the Backups page) stays, and so do the last one from before the database was damaged and the newest one with an app you removed since. More than `keep` can remain for that reason.
- None goes while the new one lacks an app or folder it should hold, or while the database is damaged.
- On this device **Thin out local copies** may leave fewer. It keeps its daily, weekly, and monthly copies of the action's backups apart from the full ones, because the action may leave apps out; every `series`, and every combination of what to include or exclude, counts for itself.

## Send a test notification

The `storage_manager.send_test_notification` action sends one test message to the notify services chosen in the options and returns which took it. It has no fields.
