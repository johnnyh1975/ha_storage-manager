# Troubleshooting

Find your symptom or message below.

## No breakdown by area

**Description**: It comes from the Supervisor and is not available on Container or Core installations; Storage Manager then measures the database, the local backups and the config folder itself.

## "Don't record" has no effect

**Resolution**: Check for the restart repair issue, and that `packages/storage_manager.yaml` exists in a folder included as packages (the `packages:` line stands indented under `homeassistant:`, see [configuration](configuration.md)). With an `include:` list in your recorder, an exclude only matters for entities the include matches.

## The analysis takes long

**Description**: On large databases it reads every table once, in steps. The panel shows the progress and can stop it; the previous result stays. Home Assistant keeps running meanwhile.

## Message: "Home Assistant does not use the recorder settings of Storage Manager"

**Description**: In the panel the same message reads *Home Assistant does not use these recorder settings*. Since the last start the recorder runs without the number of days or the exclusions Storage Manager wrote.

**Resolution**:

1. Restart once more. Storage Manager has already solved what it can: when your own YAML sets the same key, it takes its own out of the package file; when the file is gone, it writes it again.
2. If the message stays, check the packages line and search the log for `storage_manager`.
3. For entities kept longer, write the number the panel names into your own YAML.

Do **not** delete a `purge_keep_days` line for this: without any number Home Assistant keeps 10 days. A Home Assistant version that keeps recorder settings somewhere else has the same effect; set the days there until Storage Manager supports it.

## Message: "The recorder package file was edited"

**Description**: `packages/storage_manager.yaml` is not as Storage Manager wrote it: it was edited by hand, or Home Assistant crashed right after a change. The recorder follows the file, not the panel. Nothing is written until you decide.

One exception protects your history. Without any number of days, Home Assistant falls back to 10. When your own `purge_keep_days` line is gone and the file has none either, Storage Manager adds the number set in the panel, if it is above 10. This happens within minutes. The rest of the file stays, and with `auto_purge: false` nothing is added. When the line cannot be placed safely, for example in a block written in one line (`recorder: {db_url: x}`), the whole file is written, and the old one stays beside it as a copy.

**Resolution**: Open the repair. It names the days of history kept now and after writing, and what comes in (+) and goes out (-). Then one of these:

- **Use the panel's settings**: confirm, then restart. With fewer days than now, older history is deleted for good in the night after the restart.
- **Keep the days of the file**: the panel shows a higher number under **Rules > Recorder settings**; save there. Enter a lower one yourself. That already writes the file with everything else set in the panel; then only the restart is left.
- **Leave the file alone**: ignore the repair. Until the file is written again, changes such as a renamed entity do not reach the recorder.

**The next change of recorder settings or exclusions in the panel** writes the file all the same. A higher number of days in it, or `auto_purge: false`, stays even then, until you confirm the repair or change that setting in the panel. Everything else you added goes, so move lines of your own to a package file of their own.

The old file stays beside the new one as `storage_manager.yaml.bak` (`.bak1` and so on for later ones). Home Assistant does not read it. Delete it when you no longer need it; it can hold a password you wrote into the file.

## Message: "Restart to apply recorder changes" stays after every restart

**Description**: A fault in 2.0.1 and earlier, solved in 2.1.0. It appears when the package file is not as Storage Manager wrote it, or the packages line is gone.

**Resolution**: Update to 2.1.0. In 2.0.1:

1. Check that the packages line is in your `configuration.yaml`, indented under `homeassistant:` (see [configuration](configuration.md)).
2. If you wrote a number of days into the file, set the same number in the panel. Otherwise older history is deleted in the night after the restart.
3. Change a recorder setting or an exclusion in the panel, which writes the whole file, and restart once.

## Message: "Nothing deleted from the database"

**Description**: One of the safety steps failed; the dialog says which.

**Resolution**: Free space first, or continue without a backup if you accept that deleted history can't be restored. With a database server, back it up yourself before switching off **Back up before deleting from the database**.

## Message: "Storage Manager could not save its own notes"

**Description**: Home Assistant could not write a file: the disk is full, holds too many files, or has become read-only. Without these notes there would be no reliable Undo, so the change stopped. You see this message from Home Assistant 2027.1 on; older versions only write it to their log.

**Resolution**:

1. Free up space under **Cleanup**, files first. The emergency path works without these notes.
2. When there is space left, look at the log of Home Assistant. It names the file and the reason, for example *Read-only file system*, which often means that an SD card is failing.
3. Try the change again.

## The database is damaged, or the graphs suddenly start anew

**Resolution**:

1. Look at **Database > Database health**. While the database is damaged, Storage Manager deletes nothing in it and holds your backups.
2. If Home Assistant still runs with the damaged file, restore a backup from before the damage, then press **Check now** at the error check.
3. If Home Assistant has already put the file aside and started an empty one, **Bring statistics back** on the same page fetches the hourly values from the damaged copy. Do this before you delete that copy under **Cleanup**. Sensors need a first full hour of new statistics before their old ones can come back.
4. Look at the Energy dashboard and a long graph. When everything is right, delete the damaged copy; until then the backups from before the damage stay.

## Message: "There is no key" for small backups or `create_backup`

**Description**: Home Assistant's own backup setup has not been finished.

**Resolution**: Go through it once under **Settings > System > Backups** and save the emergency kit; after that, copies away from this device are possible, encrypted unless you switch that off in Home Assistant.

## Get help

1. Turn on debug logging:

   ```yaml
   logger:
     logs:
       custom_components.storage_manager: debug
   ```

2. Download the diagnostics: **Settings > Devices & services > Storage Manager > ⋮ > Download diagnostics**.
3. Attach them to [an issue](https://github.com/johnnyh1975/ha_storage-manager/issues).
