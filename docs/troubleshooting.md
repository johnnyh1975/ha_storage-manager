# Troubleshooting

Find your symptom or message below.

## No breakdown by area

**Description**: It comes from the Supervisor and is not available on Container or Core installations; Storage Manager then measures the database, the local backups and the config folder itself.

## "Don't record" has no effect

**Resolution**: Check for the restart repair issue, and that `packages/storage_manager.yaml` exists in a folder included as packages. With an `include:` list in your recorder, an exclude only matters for entities the include matches.

## The analysis takes long

**Description**: On large databases it reads every table once, in steps. The panel shows the progress and can stop it; the previous result stays. Home Assistant keeps running meanwhile.

## Message: "Home Assistant does not use these recorder settings"

**Description**: Since the last start the recorder runs without the number of days or the exclusions Storage Manager wrote.

**Resolution**:

1. Restart once more. Storage Manager has already solved what it can: when your own YAML sets the same key, it takes its own out of the package file; when the file is gone, it writes it again.
2. If the message stays, check the packages line and search the log for `storage_manager`.
3. For entities kept longer, write the number the panel names into your own YAML.

Do **not** delete a `purge_keep_days` line for this: without any number Home Assistant keeps 10 days. A Home Assistant version that keeps recorder settings somewhere else has the same effect; set the days there until Storage Manager supports it.

## Message: "Restart to apply recorder changes" comes back

**Description**: Up to 2.0.1 it stayed for good when `packages/storage_manager.yaml` was not as Storage Manager had written it, for example after an edit by hand. Since 2.1.0 the start writes the file again.

**Resolution**: Restart once more. In 2.0.1, change a recorder setting or an exclusion in the panel first; that writes the whole file.

A file with something of your own in it, or one that cannot be read, is left alone, with a line in the log. The next change in the panel writes it again without your part: keep your own settings in a file of their own.

## Message: "Nothing deleted from the database"

**Description**: One of the safety steps failed; the dialog says which.

**Resolution**: Free space first, or continue without a backup if you accept that deleted history can't be restored. With a database server, back it up yourself before switching off **Back up before deleting from the database**.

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
