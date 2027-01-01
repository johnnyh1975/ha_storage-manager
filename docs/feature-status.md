# Feature status

| Feature | Status |
|---|---|
| Disk breakdown, forecast, sensors, repair issues, byte-based database analysis, file cleanup, backup rotation | ✅ Shipped (0.1–0.3) |
| Recommendations with usage protection, safety chain, repack with little space, health checks | ✅ Shipped (0.2–0.3) |
| Rules by kind of sensor, what-if, heavy writers, statistics nobody needs, events by type, dead entities, lean copies | ✅ Shipped (0.4–0.9) |
| Undo with a targeted backup, long-term statistics by age, folder explorer, who wrote when | ✅ Shipped (1.0–1.2) |
| MariaDB, MySQL and PostgreSQL tested, emergency path, schema guard, load tests | ✅ Shipped (1.5–1.8) |
| Apps one by one, include assistant, six more languages, problem sensor | ✅ Shipped (1.6–1.9) |
| Five pages by question; database map; retention per device, integration and event type; automatic backup thinning; backup timeline; statistics check per statistic; statistics to a successor; write heatmap; Home Assistant's own database report | ✅ Shipped (2.0) |
| Single entities kept longer than the standard, a statistic kept forever; the backup plan with small backups in between, a number per location and backups of other tools; the database size in a year; statistics back from a damaged database; use by programs outside Home Assistant; caches and single backups you want to keep | ✅ Shipped (2.1) |
| Long-term statistics copied to InfluxDB 1, 2 or 3, with setup and a choice of entities | ✅ Shipped (2.2) |
| InfluxDB and Grafana installed as apps and set up, or an existing Grafana connected | ✅ Shipped (2.2) |
| How long InfluxDB 1 or 2 keeps values, for all and per entity | ✅ Shipped (2.2) |
| An InfluxDB in use explained and made leaner: your `influxdb:` lines in words, *Send less*, and what it missed added afterwards | ✅ Shipped (2.2) |
| Values InfluxDB refuses named with their reason, and InfluxDB trouble in the problem sensor | ✅ Shipped (2.2) |
| Old history archived in InfluxDB, checked value by value, and only a few days kept in Home Assistant | ✅ Shipped (2.2) |
| Rooms, devices, kinds of sensor and integrations kept longer, with any number of days | ✅ Shipped (2.2) |
| Rules and settings: bring back the last states, save as a file and load in another Home Assistant | ✅ Shipped (2.2) |
| Shorter pages with more pictures: overview, cleanup, database health, rules, detail sheet and activity, and the dialogs that delete | ✅ Shipped (2.2) |
| Hourly statistics back from a backup, another database file or the copy in InfluxDB, also into gaps and in another unit | 🧪 In beta (2.3) |
| Old hours of a replaced or renamed entity given to its successor | 🧪 In beta (2.3) |
| Wrong meter jumps found and corrected, with their cost | 🧪 In beta (2.3) |
| Home Assistant's native per-entity recording option instead of the package file | ⏳ Once Home Assistant can write it ([architecture#1276](https://github.com/home-assistant/architecture/discussions/1276)) |
| Moving the database from SQLite to MariaDB or PostgreSQL | ⏳ Later, when users ask for it |

Release history: [GitHub Releases](https://github.com/johnnyh1975/ha_storage-manager/releases) · [Changelog](../CHANGELOG.md)
