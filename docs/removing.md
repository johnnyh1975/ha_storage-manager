# Removing Storage Manager

Four steps, and what stays afterwards.

1. If dashboards, helpers, or the Energy dashboard use a lean copy set up from the panel, switch them back to the original first.
2. Go to **Settings > Devices & services > Storage Manager**, select **⋮**, then **Delete**.
3. Remove Storage Manager in the Marketplace or HACS.
4. Restart Home Assistant, so the recorder records the excluded entities again.

## What stays after removing

Removing the integration deletes the stored settings and empties the package file.

- **Recorder settings** you made under **Rules > Recorder settings** (how many days, the commit interval, the nightly cleanup and repack) stay in that file, and a notification says so. The number of days then holds for all entities, also when you raised it only to keep single ones longer. Without them the recorder would fall back to 10 days and delete older history the next night. Delete the file yourself when you want Home Assistant's defaults.
- **Your own YAML** is yours: a `purge_keep_days` you raised there for entities kept longer stays. Set it back yourself, then restart.
- **The package file** is deleted when there are no such settings. A file edited by hand that cannot be read is left as it is. Lines of your own in the file stay beside it as `storage_manager.yaml.bak`.
- **Entities disabled as dead** stay disabled. Enable them under **Settings > Entities**.
- **The `packages:` line** in `configuration.yaml` is yours and stays.
- **Lean copies** go with the package file. Remove their leftover entries under **Settings > Entities**.
- **Statistics nobody needs** that were switched off (their `state_class` removed in that file) are compiled again after the restart.
- **Backups** stay, also those you keep. Which ones you keep is forgotten: after installing again, thinning treats them like the others.
- **InfluxDB**: the file `packages/storage_manager_influxdb.yaml` goes, so Home Assistant sends all entities and attributes again. The connection and everything in InfluxDB stay, also the user or token made there for Home Assistant. Remove the connection under **Settings > Devices & services > InfluxDB**.
- **Grafana**: the dashboard *Long-term data*, the data source, the service account *Storage Manager* and the InfluxDB user *grafana* (with InfluxDB 2 the token *Grafana (Storage Manager)*) stay. Remove the dashboard in the panel first, or delete them in Grafana. Apps that Storage Manager installed stay too; uninstall them under **Settings > Apps**.
- **Undo files** stay under `.storage/storage_manager/undo/`. Delete that folder by hand.

## Undo exclusions without removing

Set the entities back to **Standard** in the panel and restart.

Do not delete `packages/storage_manager.yaml` for it. The file also holds the number of days history is kept (raised for entities kept longer), and without it Home Assistant would delete everything older than 10 days the next night.
