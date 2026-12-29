# Options

Everything has a sensible default; you can use Storage Manager without changing any of these.

To change the options, go to **Settings > Devices & services > Storage Manager > Configure**, or select the cog in the panel. Changes apply at once without reloading the integration; only a new hour for the database analysis reloads it.

- **Warn below free space** (default: 15 %): A repair issue below this value.
- **Warn when full within** (default: 14 days): A repair issue from the growth trend.
- **Thin out local copies** (default: off): Thins out local backup copies every night and includes them in the safe cleanup.
  - It needs the nightly maintenance on, and is listed in the activity.
  - It waits while the database is damaged, and a backup made before a change of the last 14 days stays.
- **Keep daily / weekly / monthly** (default: 7 / 4 / 6): Rotation schedule for local copies.
- **Only delete if stored elsewhere** (default: on): Never deletes the only copy of a backup.
- **Back up before deleting from the database** (default: on): Creates and verifies a backup with the database first when the targeted backup is off or not possible. One made in the last 10 minutes is reused.
  - Off: such a deletion stops; a cleanup asks whether to go on without a copy.
  - Off, and the targeted backup off as well: nothing is saved before deleting.
- **Nightly maintenance at 04:37** (default: on): Every night applies the retention (per entity, device, integration, and event type), the limits for long-term statistics, and the backup thinning, and fires `storage_manager_nightly_run`.
  - Switch it off to start `storage_manager.run_nightly` from your own automation instead.
  - With neither, retention tiers, rules, and statistics limits act only once, when you set them, and the backups are thinned out only by a cleanup. _Last hour only_ still runs hourly.
- **Targeted backup with undo instead of a full backup** (default: on): Saves only the rows that go, so they can be brought back. Falls back to the full backup when that is not possible. [What Undo covers](data-safety.md#what-undo-covers) lists the deletions this applies to.
- **Update interval** (default: 15 min): How often the disk is read; backups are read hourly and when one finishes.
- **Daily database analysis at** (default: 3): The hour of the analysis (always at :05); it also runs on demand.
- **More folders for the folder explorer** (default: none): Absolute paths the folder explorer may also scan, for example a mounted drive. Read-only. `/`, `/proc`, `/sys`, `/dev`, `/run` and symbolic links are refused.
- **Send notifications to** (default: none): Phones (the Home Assistant app) or other notify services that get a message when the disk is almost full or full soon, the backup protection is red, small backups fail several times in a row, or the database is damaged.
  - Each problem is announced once when it starts, again only after it was gone for a day, and not again after a restart.
  - A phone opens Storage Manager from the message (the panel is for administrators only).
  - Three switches choose which kinds (all on), and **Send a test notification when saving** checks the choice.

## Recorder exclusions and packages

Home Assistant reads recorder filters only from YAML and only at startup. Storage Manager therefore writes them to a file of its own, `packages/storage_manager.yaml`, and never changes your `configuration.yaml`. Packages merge lists, so your own `recorder:` block stays untouched.

Lean copies you set up from the detail sheet also go into that file, under `template:`. They need a reload of the templates, not a restart.

This needs a packages folder, see [Set up packages](#set-up-packages).

A **Don't record** rule for a device or an integration writes its entities into the same file:

- **Entities added later** are included too. The nightly maintenance takes them in, and each change needs a restart.
- **The history so far** is deleted when you set the rule, after a preview and with Undo. An entity added later is only no longer recorded; its older history goes with the standard retention.
- **Long-term statistics** get no new values either for an entity that is not recorded.
- **Entities that stay recorded**: those whose history a [recognized dashboard card](how-it-works.md#history-cards) shows or a history helper reads, whose long-term statistics the Energy dashboard or a statistics card needs, that a custom card of another kind names, or whose history a [program outside Home Assistant](how-it-works.md#programs-outside-home-assistant) reads.

A recorder key you set yourself (in `configuration.yaml` or another package) is never written again and shows as locked in the panel.

### Set up packages

Without packages, a repair issue shows the lines to add yourself:

```yaml
homeassistant:
  packages: !include_dir_named packages
```

> [!WARNING]
> The `packages:` line must stand under `homeassistant:`, indented by two spaces. At the left edge, Home Assistant takes it for an integration, reports `Integration 'packages' not found` and reads no package.

1. **Add the line.** Where it goes depends on your `configuration.yaml`:
   - There is no `homeassistant:` section: add both lines.
   - There is one: add only the `packages:` line under it.
   - It is split and reads `homeassistant: !include some_file.yaml`: add `packages: !include_dir_named packages` to that file, there without indentation. Home Assistant then looks for the folder next to that file.
2. **Run *Check configuration*.** If it shows an error, don't restart; correct the line first.
3. **Confirm the repair and restart.**

A `recorder: !include ...` can stay as it is.
