# Changelog

## 2.3.0b2 – 2027-01-02 (public beta)
The second beta of 2.3: a shorter Database page with a page of its own for InfluxDB and Grafana, and the corrections for Home Assistant 2027.1. Coming from 2.2, see [From 2.2 to 2.3](docs/upgrading.md#from-22-to-23).

### Changed
- **The Database page is shorter and in order**, on a phone about half as long as before with InfluxDB connected. What needs a look stands on top, a line for each. Then come the size with its map, the entities, and the size over time beside the hours in which most is written. Everything else is a line at the end that opens with a click. The row of links on top is gone.
- **InfluxDB, *Archive history* and Grafana are on a page of their own, *Long-term data***, which a line of the Database page opens. That line says when something is wrong there, and then stands on top. On top of the page you see whether all of it works and how far back each side reaches.
- On a phone the map is flatter and the list below it names its colours, and the five biggest entities come first; a tap opens one, and all others are behind *Search and filter all*. A warning about the database no longer unfolds by itself, an error still does.

### Fixed
- Everything corrected in 2.2.1; 2.3.0b1 does not have it.
- **Bring old statistics back** warns again before a grid meter goes in front of one for the energy you return: Home Assistant 2027.1 stores the Energy settings in a new form.

## 2.2.1 – 2027-01-02
A correction for Home Assistant 2027.1. Nothing else changes, and there is nothing to set up. It is made from 2.2.0 and holds nothing of 2.3.0b1.

### Fixed
- **Ready for Home Assistant 2027.1 when a disk takes no more files.** From that version on, saving our own file raises an error instead of only logging it. The emergency path stopped before it deleted anything, the nightly run did not start, and a reload left Storage Manager switched off until the next restart of Home Assistant. They go on now, and the file is written once there is room.
- A deletion, correction or move with Undo stops before it changes anything when Home Assistant 2027.1 says that the way back cannot be saved, and the message says why. See [the disk takes no more files](docs/troubleshooting.md#message-storage-manager-could-not-save-its-own-notes).

## 2.3.0b1 – 2027-01-01 (public beta)
Are years of statistics missing, or is one hour of a meter far too high? Long-term statistics come back from more places and into gaps too, and wrong meter jumps are found and corrected on your yes, both with a preview and Undo. Coming from 2.2, see [From 2.2 to 2.3](docs/upgrading.md#from-22-to-23).

### Added
- **Bring old statistics back from a backup, an old database file or InfluxDB**, no longer only from the damaged database. Under *Database → Bring old statistics back* you choose where from and see what comes back and which days stay empty before anything is written. Undo takes it out again for 14 days. See [how it works](docs/how-it-works.md#bringing-old-statistics-back).
  - **Backups** of this installation that hold the database, at every location Home Assistant knows, encrypted ones too. When Home Assistant's own key does not fit, the dialog asks for the key; it is not stored.
  - **Any database file** with long-term statistics that you put into the configuration folder, with the newest hours from a `-wal` file beside it.
  - **The copy of the long-term statistics in InfluxDB**, if it was switched on before the loss. Nothing is written to InfluxDB.
  - The reading shows its progress and can be stopped.
- **Gaps are filled**, not only the time before today's first hour. A meter's total runs on without a jump, and no hour of today is replaced.
- **Values in another unit are converted** when it is the same kind, such as Wh and kWh.
- **Choose a successor for a replaced or renamed entity.** The old hours go in front of the successor's first own hour. Entities with a matching unit are offered, and the preview compares the use per day then and now. Nothing is chosen for you.
- **Wrong meter jumps are found.** When a meter reports 0 for a moment, Home Assistant counts its whole reading once more, and every total after it is too high. *Database → Database health* lists such hours as possible. *Look* shows them now and once corrected, and only your yes corrects them, with the cost where it can be told, and with Undo. See [wrong meter jumps](docs/how-it-works.md#wrong-meter-jumps).
- Before you go back from this version, read [Going back to 2.2](docs/upgrading.md#going-back-to-22).
- For the WebSocket: `rescue_sources` replaces `rescue_copies`. `rescue_status`, `rescue_stop`, `rescue_successors`, `rescue_assign`, `meter_jump`, `meter_jump_correct` and `meter_jump_hide` are new, and `overview` has `free_now`.

### Changed
- *Bring old statistics back* is a section of its own on the Database page.
- **Dates with a year show all four digits of it**, on every page.
- The Undo dialog names what is undone. In the activity, a change that was undone says *undone* instead of *brought back*. After moving a statistic, the message has an Undo button.
- The code behind the pages was tidied up: long functions split, services that no longer depend on each other in a circle, and a type check for the panel. Nothing should look or work differently because of it. Warnings of the runs by the clock now come from the loggers `custom_components.storage_manager.timed_runs` and `.listeners`.

### Fixed
- Hours that are older than what you keep are named in the preview when statistics come back. Before, they were left out without a word.
- *Database health* no longer reports a gap that moving a statistic has just filled.
- In the activity, *bring back again* is offered only where deleted rows can come back.

## 2.2.0 – 2026-12-31
Where does old history go when the database gets too big? InfluxDB can be the lasting store, for the long-term statistics and for old single values, with Grafana for charts of all years. Whole rooms and devices can be kept longer, settings can be brought back or moved to another Home Assistant, and most pages are shorter with more pictures. Coming from 2.1, read [From 2.1 to 2.2](docs/upgrading.md#from-21-to-22) first.

Everything new since 2.1.0 is in the sections 2.2.0b1 to 2.2.0rc1 below; this section lists what came after the release candidate.

### Added
- The problem sensor has two new problems for your automations: `influxdb` when InfluxDB has not answered for an hour or the copy of the long-term statistics has not worked for a day, and `influxdb_archive` when archived history could not be confirmed there. See [Binary sensors](docs/entities.md#binary-sensors).
- **Values InfluxDB does not take are named.** InfluxDB refuses a value when its table already holds another kind, for example text where Home Assistant sends a number. Home Assistant hardly says so. The Database page now names these entities, the reason and since when, under *Refused* in the list and in the entity's sheet. When an attribute is the cause, one click leaves it out, and the missing values are added from Home Assistant. It is looked for every night and with *Check now*. The problem sensor names it as `influxdb_refused`, and there is a new WebSocket command, `storage_manager/influx_refused`. See [Refused values](docs/how-it-works.md#refused-values).

## 2.2.0rc1 – 2026-12-30 (release candidate)

### Changed
- **InfluxDB: your setup at a glance.** *Your setup* is now one line above the list, with your filter in short and the number of notes. A click shows the rest; it opens by itself only when something is wrong, and stays closed when you close it. When all entities your filter names one by one still exist, it says so. Prompted by feedback from nareso.
- *Archive history* stays folded until you archive something. A choice you made yourself is kept.

### Fixed
- When a device without a name leaves its room or changes its kind, the repair issue about its longer history appears again; it is named by its first entity. Before, the repair issues were no longer updated.
- The day's notice before a rule first deletes older history, for example after an entity left its room, counts only while Home Assistant runs. Before, it also ran on while Home Assistant was off, and history could go before you saw the notice.
- InfluxDB 2 connected with `api_version: 1` does not say how long it keeps values. The page now says *as set on the server* and names what is missing. Before, it said *Forever*.
- When Home Assistant stops while Grafana is set up a second time, Grafana keeps its access to InfluxDB. Before, the charts could stay empty until you set it up again.

## 2.2.0b3 – 2026-12-30 (public beta)

### Added
- **Charts of all years with Grafana.** The Database page finds your Grafana, as an app or at its address, or installs it. It connects Grafana to InfluxDB and creates one dashboard; your own dashboards stay as they are. With the app, the chart is on the page, and an entity's sheet and the archive lead to it. See [Charts with Grafana](docs/how-it-works.md#charts-with-grafana).
- **InfluxDB and Grafana are set up in one go.** For each of the two you choose: install it as an app with the Supervisor, use the app that is there, or enter the address of one you have. Grafana is optional and can follow later. Apps need no password unless you changed it; a server elsewhere is signed in to once. The page says before what the apps need and does not begin when the disk is too full.
- **Search the network.** A button looks for InfluxDB and Grafana around Home Assistant, so that you need not know the address. See [how it searches](docs/how-it-works.md#finding-a-server-in-the-network).
- Grafana gets an access to InfluxDB that can only read, where Storage Manager can create one: with the InfluxDB app, and when InfluxDB 1 or 2 is set up in the same go.
- Entities that your Grafana dashboards show from Home Assistant's database count as in use. When you shorten the time in InfluxDB, the preview says how many entities your dashboards show.
- **Keep whole rooms, devices, kinds of sensor and integrations longer, for as many days as you like.** Under *Rules → Keep longer or shorter*, tap one and enter the days, from 1 to 3650. Entities added later follow the rule. The list shows beforehand how many entities it concerns, which of them have a time of their own, and how large the database becomes.
  - When several rules fit, the entity's own time counts, then its device's rule, then the longest of room, kind of sensor and integration. Rooms and kinds of sensor can only keep longer than the standard.
  - When an entity leaves its room or changes its kind, its older history is not cut at once: Storage Manager waits at least a day, and a repair issue and the Rules page name the entity. You choose whether it keeps its time.
- Before you go back from this version, read [Going back to 2.2.0b2 or older with longer times](docs/upgrading.md#going-back-to-220b2-or-older-with-longer-times).
- For the WebSocket: `keep_lapsed`; `group_rule` also takes `area:` and `class:` keys and any number of days from 1 to 3650, as `apply` and `apply_preview` do, and answers with `longer`, `shorter` and `restart`; `entities` has `area_id` and `sensor_class` per entity and `keep_longer.lapsed`.
- **Choose what goes to InfluxDB, also with a filter in YAML.** The Database page has one list with a switch for each entity, sorted by device, with a search and filters for what is sent, not sent, changed and new. Each entity says why it is sent or not. The same switch is in the entity's sheet. Your YAML stays as it is; an entity it names one by one has to be taken out there, and the page shows the line.
- Beside a filter in YAML you can add rooms and labels, so that new devices in them come along.
- **Archive old history in InfluxDB.** Under *Database → Archive history* you choose entities; their history is copied to InfluxDB and every value compared there. Only then, and after a preview, does Home Assistant keep 1, 3 or 7 days of them, and the older values are in the archive. Before each later deletion the comparison is made again; what InfluxDB does not confirm stays in Home Assistant while the entity is archived. Long-term statistics and their curves stay. See [how it works](docs/how-it-works.md#archive-old-history).
- Archived entities have a time of their own in InfluxDB, *Forever* at first. The time for all entities no longer touches them. A shorter one says that it is the only copy.
- The archive's switches ask first, with a tick, where values go for good: switching off an entity whose older values InfluxDB has not confirmed, and switching one on that InfluxDB keeps longer than the archive's time.
- An entity's sheet has everything about InfluxDB in one place.
- Before you go back from this version, read [Going back to 2.2.0b2 with InfluxDB](docs/upgrading.md#going-back-to-220b2-with-influxdb).
- An entity switched off and on again within an hour has no gap in InfluxDB: the values in between are added from Home Assistant's history.

### Changed
- Setting up InfluxDB at an address of its own happens on the page, no longer in a window.
- For the WebSocket: `grafana_status`, `grafana_probe`, `grafana_setup`, `grafana_remove`, `influx_setup` and `network_search` are new. `influx_setup` replaces `influx_connect`. `influx_status` has `near`, `can_install`, `free`, `setup`, `setup_running` and `lines`.
- **One list instead of two boxes.** *Keep longer or shorter* takes the place of *Set one entity* and *Exceptions*. The time is changed right there.
- **An entity's own time applies at once**, in the list and in its sheet: longer without a question and with Undo, shorter after the preview of what goes. Only recommendations are still planned first.
- *Rules by kind of sensor* is now called *Recommendations by kind of sensor*, because it only steers the recommendations.
- *Need not go to InfluxDB* is now the filter *Suggestions* in this list. What you left out stays left out.
- For the WebSocket: `influx_entities`, `influx_switch` and `influx_along` replace `influx_leave_out`, and `influx_status` no longer has `leave`. New are `influx_archive`, `influx_archive_switch` and `influx_archive_shorten`, `archive` in `influx_status` and in `influx_keep`. `archived` in the previews `apply_preview`, `group_rule` and `settings_preview` says what goes the next night.

### Fixed
- **No built-in address for InfluxDB any more.** With `api_version: 2` and no `host:` in `configuration.yaml`, Storage Manager used Home Assistant's default, a server of InfluxDB Cloud. Now it connects only to an address that is entered; the Database page asks for the missing line. This concerns Home Assistant before 2026.3.
- `disclosure.yaml` and `SECURITY.md` now name the connections to InfluxDB and Grafana and the search in the network. They still said that there is none.
- With InfluxDB 2, the page says how long the bucket keeps values when that is set in InfluxDB itself. It said *Forever*.
- With InfluxDB 2, a database that has no bucket behind it no longer stops the InfluxDB part of the Database page from loading.
- The Italian, Dutch, Spanish and Portuguese texts of the repairs and dialogs use the same words as the panel for recording and for the history.
- An entity kept longer that a history helper reads is no longer recommended to go back to the standard.
- With a damaged database, the questions before a shorter time for a device, an integration, an entity or a kind of event no longer offer an active button. They name the damage and lead to the repair, as the other dialogs do.
- The InfluxDB pages say *room* like the rest of the panel, no longer *area*.
- The panel in Spanish and Portuguese addresses you formally everywhere. Spanish, Portuguese, Italian, Dutch and Polish use one word each for recording and for the history.
- On touch screens, lines that fold out are at least 44 px high.

## 2.2.0b2 – 2026-12-29 (public beta)

### Added
- **Make an InfluxDB that is connected leaner**, whether you set it up here, in the dialog of Home Assistant or in YAML. Storage Manager writes a file of its own beside your lines; your `configuration.yaml` stays as it is.
  - **Send less**: one switch. Name, icon and kind no longer go along with every value; all measured values stay. The page estimates what that saves, and shows what was measured after a week.
  - **Need not go to InfluxDB**: a list of entities that write much and are of little use there, each with the reason and its share. You choose, and can send them again at any time.
- **Set how long InfluxDB keeps values**, for all entities under *Rules* and for one in its sheet (InfluxDB 1 and 2). A shorter time shows first what goes and what long-term statistics still cover; Undo works for 14 days, up to 5 million values and as far as the 1 GB for all Undo files goes. After that, what becomes too old goes every night. The copied long-term statistics, values of other programs and what you condensed into tables of your own stay. When the database, your tags or the clocks do not fit any more, nothing is deleted until you have confirmed the times again. See [how it works](docs/how-it-works.md#long-term-data-in-influxdb).
- **What InfluxDB missed is added afterwards.** When InfluxDB was not reachable, Storage Manager sends what Home Assistant recorded in the meantime once it is back, also over a restart of Home Assistant.
- The section shows first how InfluxDB is doing: connected or not reachable since when, how much space it takes and how much is added per year (InfluxDB 1 and 2).
- Before you go back from this version, read [Going back from 2.2.0b2](docs/upgrading.md#going-back-from-220b2).
- For the WebSocket: `influx_sparse`, `influx_leave_out`, `influx_keep`, and in `influx_status` the fields `keep`, `sent`, `size`, `sparse`, `leave`, `away_since`, `filling` and `filled`.

### Changed
- **An InfluxDB that is set up already is shown and explained.** *Long-term data in InfluxDB* reads the `influxdb:` lines of your `configuration.yaml`, also with `!include`, packages and `!secret`, and says what they mean: how many of your entities are sent and which, what is included and left out, the database, how values are named and what happens when InfluxDB does not answer. It points out entities that no longer exist and lines Home Assistant no longer needs. The file is only read. Copying the long-term statistics is an offer of its own below. Suggested by @nareso.
- For the WebSocket: `influx_status` has `yaml` (what the lines mean, without user, password or token) and `sending` (whether Home Assistant's integration runs).

### Fixed
- **Every automatic deletion is in the activity.** Four runs left no entry: _last hour only_ (one entry a day), long-term statistics by age, the standard while single entities are kept longer, and what a switched-off statistic left behind until the restart. A run that breaks off is named too, because what it deleted until then is gone.
- The activity keeps 150 entries instead of 50. *Latest* on the overview shows what you did and runs that failed; the other automatic runs are in the activity.
- What a switched-off statistic left behind is no longer cleared while the database is damaged. It waits, like every other deletion in the database. Switched on again in the meantime, the statistic keeps everything.
- With a filter of your own in YAML, the page no longer says *All* entities go to InfluxDB.
- `influxdb:` lines without an address are recognised as a connection before Home Assistant 2026.3, where they mean InfluxDB on the same machine. Filters spread over several packages add up as in Home Assistant, and an empty filter no longer counts as one.

## 2.2.0b1 – 2026-12-29 (public beta)

### Added
- **InfluxDB as the lasting store for long-term statistics.** Under *Database → Long-term data in InfluxDB*, Storage Manager sets up the connection and copies Home Assistant's long-term statistics there: first everything there is, then each new hour. Every night it compares everything and makes up for corrections, imports and times without a connection. Nothing is deleted in Home Assistant, and hours deleted there later stay in InfluxDB. History and the Energy dashboard keep reading from Home Assistant's own database.
  - **Set up in two steps**: the address (an installed InfluxDB app is suggested), then one sign-in. Storage Manager creates the database and, with InfluxDB 1 and 2, an access for Home Assistant that is valid for this database only, and fills in the dialog of Home Assistant's own InfluxDB integration. InfluxDB 1, 2 and 3 work. An InfluxDB that is connected already is used as it is.
  - **Choose what goes there**: everything, or areas, labels and single entities. This holds for the live values Home Assistant sends and for the copy, takes effect without a restart, and follows renames. A filter of your own in YAML is not touched.
  - A warning when InfluxDB deletes data after a while, and a repair when the copy has not worked for a day.
  - How it works and what it does not do: [Long-term data in InfluxDB](docs/how-it-works.md#long-term-data-in-influxdb).
- For developers: the WebSocket commands `influx_status`, `influx_probe`, `influx_connect`, `influx_choose`, `influx_copy` and `influx_check`.
- **Bring earlier settings back, or take them to another Home Assistant.** Under *Rules*, *Save and transfer settings* keeps the last 10 states of your rules, exclusions, recorder settings, limits and options. *Bring back* shows first what changes, which history goes right away (with the safety steps and Undo) and what later runs then delete for good. *Save as a file* writes everything into a file, *Load a file* brings it to another Home Assistant with the same preview; what does not exist there is left out and named. The file holds names of entities, devices and folders, but no passwords. See [Save and transfer](docs/panel.md#save-and-transfer-settings). Over the WebSocket: `settings_states`, `settings_export`, `settings_preview`, `settings_load`; the activity has `settings_loaded`.

### Changed
- **The dialogs that delete are shorter and show more.** Large numbers say how much goes for good and how much can be brought back for 14 days. What goes for good stands first and needs a tick of its own; the button waits for it. Names and safety checks open with a click. This holds for the cleanup, a single file category, a shorter global retention, letting go of a kept backup, and thinning out local copies.
- *Thin out local copies* has a switch for *every night* instead of a *Switch off* button. *Thin out now* moved from this dialog to the Backups page, with a question of its own.
- **Database health is shorter and shows more.** How many checks need a look and how many are fine stands on top. A stuck nightly cleanup shows how old the history is against the setting, hours without statistics are marked on a strip of 30 days, and every problem says in one line what helps. Checks without findings are folded.
- **The Rules page is much shorter.** Recommendations say what an entity keeps now and what it would keep, three at first. All settings are one list with a line each that says how it is set. The size in a year and the *what if* of the retention are bars, exceptions are grouped by where you change them, kinds of sensor you do not have are folded, and *Save* appears once something has changed. *Why does this retention apply?* is now *Set one entity*.
- **The overview says each thing once.** What can be freed stands on top as one bar, split into what goes for good, what can be brought back and what shorter retention adds; it replaces the warning, the band and the next steps that named the same amount three times. The steps are on the Cleanup page. The forecast is next to the disk, the database next to the apps, the folders next to the latest actions, and the notes under them are one line.
- **The detail sheet of an entity starts with what to do**: the recommendation with the size before and after, a planned change with *Apply* and *Take back*, or that nothing is to do and why. Then how long it stays, who uses it and what it writes. Attributes, the time of day, the stored rows and the lean copy (*Record the value only*) open with a click.
- **Cleanup is shorter and shows more.** What goes for good stands first, in red, then what can be brought back, in blue, each with its sum. *What you free* shows the free space today and afterwards. What needs a decision and the lists to choose from are two cards side by side, a line each.
- **The activity is ordered by day** and names what was deleted instead of *Cleanup*. An entry that was undone says *brought back*; the Undo is no longer a line of its own unless it failed or left something out. It says when nothing was deleted and why, and when something cannot be brought back.
- **Recommendations are planned, not accepted**: *Plan* instead of *Accept*, and *planned* for what waits for *Apply*. The question behind *Apply* looks like the other dialogs that delete: large numbers, the names to open, and a tick when no copy can be saved first.
- The preview of *Thin out now* says how many of the backups are stored nowhere else. For the WebSocket: `preview` has `only_here` for each backup.
- The overview names only what Cleanup has a step for. A few leftover attributes or a little free space in the database file, too small to be offered there, no longer count.
- *All good* on the overview waits for the checks, and does not appear while a question about neighbours of disabled entities is open. Nearly full, only the emergency steps are shown there.
- The sheet of a deleted entity offers to delete its history, after a preview, instead of asking how long to keep it.
- The keyboard focus stays where the work goes on after *Plan* and *Take back*.

### Fixed
- When Storage Manager itself deletes by the standard, because the recorder's number was raised for longer entities, fewer days take effect the same night. The question said that it waits for a restart.
- The note that Home Assistant creates files again no longer stands beside crash reports and logs, and the hint about debug logging opens the integrations, where it is switched off.
- The question before a shorter global retention, or before switching the nightly cleanup on, said that the history goes in the next night. It goes in the first night after the restart that makes the setting count.
- **The space a shorter retention frees is estimated from the whole history, not from the last 24 hours.** An entity that writes on some days only, such as a door contact, counted as freed completely when it had been quiet for a day; one with an unusually busy day counted too little. An entity that stopped writing long ago counts as freed completely, as it is. Corrected are the previews, the recommendations, the forecasts of rules and *freed* in the activity, and the sums shown while you choose in the entity list and before you apply. What gets deleted was always right: that goes by the date of each row. For the WebSocket: each row of `entities` has `frees` (bytes per tier), and `apply_preview` has `grows`.

## 2.1.0 – 2026-12-28
How long does your history stay, and how far back do your backups take you? Single entities can be kept longer than the rest, the Backups page has one plan with small backups in between, statistics come back from a damaged database, and programs outside Home Assistant count as use. Runs from Home Assistant 2025.12. Coming from 2.0, read [From 2.0 to 2.1](docs/upgrading.md#from-20-to-21) first.

Everything new since 2.0.1 is in the sections 2.1.0b1 to 2.1.0rc3 below; this section lists what came after the last release candidate.

### Changed
- The repair *Set up packages* warns that the `packages:` line must be indented, says where it goes in a split configuration, asks for *Check configuration* before the restart, and links to the [instructions](docs/configuration.md#set-up-packages), so that they can be found again ([#84](https://github.com/johnnyh1975/ha_storage-manager/issues/84)).

### Fixed
- The `packages:` line is also found when your `homeassistant:` section is in a file of its own (`homeassistant: !include ...`). Storage Manager said the line was missing, although Home Assistant read it.

## 2.1.0rc3 – 2026-12-28 (release candidate)

### Changed
- **The options ask before nightly deletion of backups starts.** Switching on *Thin out local copies* in the integration's options, or numbers that take more copies, now shows how many go for good and how many of them are stored nowhere else. Nothing is saved before you confirm, nor when the options were changed elsewhere in the meantime. The repair about the nightly thinning says the same.
- **Usage protection locks more in the list of tiers.** A tier shorter than the standard is now also offered locked when a history helper (statistics, history stats, filter) or a program outside Home Assistant reads the history. Before, only dashboards counted there. Setting many entities at once leaves the protected ones out, and *Why does this retention apply?* names the reason. The documentation no longer promises the lock for automations, which usually read only the current value.
- Back in the browser returns to the page before within Storage Manager, instead of leaving it. An open dialog or detail sheet closes first.
- A page loaded while a cleanup runs shows its steps and how it ended. Over the WebSocket: `overview` has `cleaning`.
- After applying a shorter retention or moving a statistic, the message says that Undo is possible in the activity. *Accept all* stands above the recommendations. The buttons in the header and the backups on the timeline are easier to hit.
- Repairs say more: that confirming the restart repair restarts at once, and which recorder settings are not in force.

### Fixed
- The sensor *Freed in total* may go down after an Undo. Home Assistant wrote a warning to the log (`its state is not strictly increasing`), and took a big step down for a new start of the count, so that its long-term statistics grew too large.
- Bringing back statistics from a damaged database could leave a jump where the old hours meet the new ones: for a meter with exactly the same use every hour, or when older hours had been deleted by something else. The whole total then counted as the use of one hour.
- Undo of statistics brought back from a damaged database could say it was done and leave hours behind, when an age limit had deleted hours of the same statistics afterwards. Now all of them come back or go. When the same statistic was changed again later, by bringing hours back, moving it or an age limit, Storage Manager asks you to undo the newer change first and names its time; otherwise the totals would be wrong. It says so when that newer change can no longer be undone.
- A total nobody can explain no longer counts as the use of the first hour brought back.
- **Days of history raised by hand in `storage_manager.yaml` stay.** A later change in the panel wrote the lower number again without a word, and the next night would have deleted the older history. A higher number, or a purge switched off there, now stays until you confirm the repair *The recorder package file was edited* or change that setting in the panel. When you keep an entity as long or longer, the number raised by hand becomes the standard for everything else.
- An entity whose name Home Assistant no longer accepts (such as `sensor.a__b`, from an old database) can no longer be excluded from recording: with it in the file, the recorder would not have started again. The panel names it and applies the rest of the draft.
- The repair *Set up packages* says what went wrong when its file cannot be written, for example on a full disk.
- Diagnostics no longer contain the names of the notify services (often a person's phone) or what the database driver said about a failed connection, which could name the server and its user.
- Actions and buttons say in Home Assistant's language why a safety step stopped them, instead of a short key such as `no_space`.
- Stopping Home Assistant during an analysis no longer writes *Cannot operate on a closed database* to the log. A part that cannot be read is logged once, not with every update.
- *Look at it in Cleanup* on the Backups page led in a circle while the thinning was off. The button now opens the thinning with its preview.

## 2.1.0rc2 – 2026-12-28 (release candidate)

### Fixed
- **After an update, a page that stayed open says so.** The browser kept the old panel, and Home Assistant's log showed `the name "sm-detail-sheet" has already been used with this registry`. The error is gone, and a notice with a button to reload the page appears instead ([#26](https://github.com/johnnyh1975/ha_storage-manager/issues/26)).
- **The notice *Restart to apply recorder changes* goes after the restart** ([#84](https://github.com/johnnyh1975/ha_storage-manager/issues/84)). It stayed for good when `packages/storage_manager.yaml` was no longer as Storage Manager had written it, for example after an edit by hand or a crash. Such a file now has a repair of its own: it shows what writing the file again would add and take out, and how many days of history are kept before and after. Until you confirm it, or change recorder settings or exclusions in the panel, the file stays as it is. One exception protects history: when your own `purge_keep_days` line is gone and the file has none either, the number set in the panel is added, if it is above the 10 days Home Assistant keeps by itself; the other lines stay. Whenever Storage Manager writes over a file edited by hand, the old one stays beside it as `storage_manager.yaml.bak`.
- **A `packages:` line at the left edge no longer counts** ([#84](https://github.com/johnnyh1975/ha_storage-manager/issues/84)). Home Assistant reads it only indented under `homeassistant:`; Storage Manager took it for right, wrote its file, and nothing in it was ever in force. Now the repair *Set up packages to stop recording entities* shows how the line has to look.
- **Repairs ask before they act.** Opened under *Settings → Repairs*, *Restart to apply recorder changes* restarted Home Assistant at once, the question about thinning out local backups every night was taken as a yes, and disabled entities were enabled again, each without showing its question first. *Set up packages* and *The recorder package file was edited* showed an error before anything was tried. If you never agreed to the nightly thinning, look on the Backups page under *Thin out local copies* whether it runs every night.
- **A number of days written into the package file by hand holds for everything.** While an entity was kept longer, the daily run took such a number for its own and cut the rest to the standard.

## 2.1.0rc1 – 2026-12-27 (release candidate)

### Changed
- The extra tick for small backups that Google Drive Backup counts is easier to see ([#26](https://github.com/johnnyh1975/ha_storage-manager/issues/26)): it has a frame of its own, and beside the button that waits for it the dialog says so.

## 2.1.0b3 – 2026-12-27 (public beta)

### New
- **Keep a single backup for good.** A tick *Keep* beside each backup in the list on the Backups page: the thinning, the small backups' own number and the action `create_backup` then leave it alone, at every location. It stays in sight in the list and has its own colour on the timeline. Taking it off asks first when the backup would then be deleted. Home Assistant deletes automatic backups and those before an app update by its own number, so *Keep* is offered for automatic ones only while Home Assistant keeps them all, and never for those before an app update. Earlier versions do not know kept backups: see *Going back* in the documentation. Over the WebSocket: `storage_manager/keep_backup`; a kept one has the reason `kept` in the plan.

### Changed
- **Small backups that Google Drive Backup counts need a yes of their own** ([#26](https://github.com/johnnyh1975/ha_storage-manager/issues/26)). The app can delete older full backups for them, for good; with 2.1.0b1 that happened to a tester. While it counts them, they can be switched on for this device or a network storage only with an extra tick, not just past a warning. Those already on stay on, with the warning on the Backups page. When the Supervisor does not say which apps are installed, the tick is asked for too. Over the WebSocket: `small_backups_set` refuses with `small_counted` until `accept_counted` is given.

### Fixed
- The dialog of the small backups reads the setting of Google Drive Backup each time it opens. Before, a change in the app showed only after up to a minute. Over the WebSocket: `small_backups` with `fresh`.
- **Typing two digits in a dialog works.** In the numbers for *Thin out local copies* and for a location, the focus jumped to *Cancel* after the first digit, so 12 became 1. The boxes in the dialog of the small backups lost the focus the same way.
- **No false alarm about debug logging** ([#74](https://github.com/johnnyh1975/ha_storage-manager/issues/74)). Some libraries, such as pyasn1 and scapy, set a logger of their own to debug when they load, without writing anything. A library now counts only when its debug logging was switched on through Home Assistant.
- **Long-term statistics by age no longer make a meter's use jump.** After the old hours were deleted, Home Assistant showed the whole meter total as use in the first hour kept, for example 1,752 instead of 0.2 kWh, also in the Energy dashboard. The total of the last deleted hour is now carried on. Where it already happened (since 1.1.0), the next nightly run puts it right while the limits are on; otherwise see *Known limitations*. Undo works in any order, and bringing statistics back or moving one to a successor takes the carried total into account.

### Documentation
- The README is a short start page now: what the five pages answer, safety, installation and first steps. The details moved to [docs/](docs/).

## 2.1.0b2 – 2026-12-26 (public beta)

### New
- **Bring statistics back from a damaged database.** After damage Home Assistant starts an empty database, and the graphs and the Energy dashboard begin anew. Under *Cleanup*, beside *Corrupt database copies*, and under *Database → Database health*, *Bring statistics back* reads the hourly values from the damaged copy, also when parts of it are broken, and shows what it found before anything is written. The hours go in front of today's, no value of today is replaced, and meters run on without a jump. With *Undo* for up to 14 days. Limits: only hourly long-term statistics, only for sensors that have a statistic with the same unit and kind today, not the history of single changes. Over the WebSocket: `storage_manager/rescue_copies`, `rescue_preview` and `rescue_statistics`; the overview has `rescue`, the copy being read or already read.
- **Programs outside Home Assistant count as use.** Storage Manager now sees which entities AppDaemon, Node-RED, NetDaemon and pyscript name when their files are in the configuration folder or in `/share`, and which ones the settings of installed apps name. History such a program reads is protected from rules and recommendations, and a shorter retention already set for it is flagged. The detail sheet says which program it is. Apps whose files Home Assistant cannot open (on Home Assistant OS usually the Node-RED app) are named under *Recommendations* and *Cleanup*, so you can check there first. That notice can be hidden and comes back when another such app is there; the detail sheet always names them.
- For automations over the WebSocket: the overview has `usage_unseen`, the names of those apps whose notice is not hidden; `storage_manager/hide_unseen` hides it.
- **Notices when Home Assistant's nightly cleanup is stuck.** When history stays in the database for days after Home Assistant should have deleted it, a repair issue and *Database health* say so, and *Growth* names it as the reason instead of a heavy writer. They tell why where that can be known: the database is damaged, the disk is almost full, or Home Assistant is off or restarted at that time of the night. *Clean up now* is right beside it. History you keep longer on purpose, rows brought back by Undo and a large first cleanup that is getting there are not reported. The overview data has a new field `nightly_purge`.
- **A backup that lost an app or a folder is reported.** When saving one of them fails, Home Assistant still finishes the backup and counts it as successful. The Backups page now names what is missing, until a newer backup holds it, and *See the error* opens the Supervisor's log, which has the reason. Apps left out on purpose stay a check of their own. For backups that another tool has the Supervisor make, Home Assistant does not know what failed; there the check does not appear.
- **A warning when Google Drive Backup counts the small backups.** By default this app counts every backup on this device, keeps 4 here and 4 in Google Drive, and deletes the oldest beyond them, so small backups can push out full ones. The Backups page and the dialog of the small backups say so and what helps. If the app makes your backups: its setting *Ignore Other Backups* (`ignore_other_backups`), with which it no longer uploads the backups of Home Assistant. If Home Assistant makes them: small backups only in a cloud, or none. With the setting on there is no warning. The WebSocket command `small_backups` has a new field `counted_by`.
- **How old the copy is at each place.** With copies at more than one place off this device, *Copy off this device* lists the newest at each. It warns when a place of your automatic backups has fallen behind by more than 8 days, even when another place has a fresh copy. Places Home Assistant's schedule does not use are listed without a warning.
- **Keep a cache you want to have** ([#50](https://github.com/johnnyh1975/ha_storage-manager/issues/50)). Under *Files that can be cleaned*, *Keep* takes a category such as the text-to-speech cache out of the recommendations, the reclaimable space and every cleanup, also the action `cleanup`, until you let it go again. Over the WebSocket: `storage_manager/keep_files`.

### Changed
- **Runs from Home Assistant 2025.12**, before it was 2026.10. Every change is tested with 2025.12 too, on SQLite, MariaDB and PostgreSQL. Links to the page of an app lead to the right place in older versions. Groups are named to Home Assistant so that it deletes only their own history: versions before 2026.9 took their members for them.
- On the Backups page *Back up now* is only at the top. A failed attempt has *See the error* instead, which opens the log, and a place in use without a recent copy leads to the locations.

### Fixed
- **An Undo that was cut off can be finished.** When bringing statistics back failed halfway (a full disk, a restart), the second attempt took the statistics the first had created for ones created anew, skipped their rows and still counted the change as undone. Now it carries on where the first stopped.
- **Long-term statistics that took the name of a switched-off one stay.** After *Switch off* for the statistics of a sensor, the daily run deleted everything under its entity ID for good, without Undo: also the history of another sensor renamed to that ID later, or of an old statistic moved to it. It now clears once, after the restart, only the hours the sensor compiled since you switched it off.
- **A damaged database is said on the overview**, instead of "Well kept!", and *Database health* names the way out: open repairs, restore a backup, check again. Buttons that delete from the database wait until then.
- **A rule left over from a deleted entity no longer shortens another one.** When a new sensor is renamed to an ID that still had a shorter retention, the next run deleted its history by that rule. The rule goes now, also when the rename happened while Storage Manager was not loaded, and the activity says so; an exclusion or switched-off statistics stay in force and are named there.
- *Escape* closes a dialog or the detail sheet also after a click on its text.
- *More checks without findings* no longer counts checks that are open or have no result; what is left to do stays in sight, and problems come first in *Database health*.
- The panel names the way to Home Assistant's statistics and YAML tools as the running version calls it, points to the right page when the database cannot be made smaller, and has one main action per page. The tabs are readable on a blue header.
- Small databases get no warning about the write buffer: it counts from 100 MB.
- An app in the list *Apps* opens its page in Home Assistant again; the address had changed.
- One name for one thing: the overview calls them apps now, like the rest of the panel, instead of add-ons, in all eight languages.
- On a phone, the file categories under *Files that can be cleaned* keep their width, with the buttons below; boxes to tick, fields and *More about it* are big enough for a finger. *Cancel* in the list of backup places no longer looks like the main action.
- The nightly run with a shorter time for many hundred entities no longer logs *Event data for call_service exceed maximum size* ([#49](https://github.com/johnnyh1975/ha_storage-manager/issues/49)): the entities go to the recorder in several calls. The history was deleted correctly before, too.
- **Statistics imported without a name are recognized too**, for example those of the integration *Import Statistics*, which never writes one. Once their entity was deleted, they were offered for deletion, and the `cleanup` action with the target `statistics` deleted them. Storage Manager now also looks at when the hours were written: an import writes many at once, Home Assistant one after the other, also when it catches up after days off. This holds for `unused_statistics` as well, and is checked again right before a deletion. What still cannot be told apart is under [Known limitations](docs/limitations.md).

## 2.1.0b1 – 2026-12-26 (public beta)

### New
- **Keep what matters longer.** Single entities can be kept for 30 days, 90 days, 1 or 2 years, in the same list as the shorter choices; everything else keeps the standard. Home Assistant's nightly purge stays on: Storage Manager raises its number of days in the package file and deletes daily what the standard no longer keeps of the rest (states, events, 5-minute statistics). Choosing it deletes nothing and takes effect with the next restart. If Storage Manager stops running, the database grows at most up to the longest choice. When your own `configuration.yaml` sets `purge_keep_days` (or there is no packages line), the panel names the larger number to write there, and your number stays the standard for the rest. Before going back to 2.0, read [Going back](docs/upgrading.md).
- **A warning when Home Assistant does not use Storage Manager's recorder settings.** When the recorder runs without the number of days or the exclusions in the package file (the same key in your own YAML, a missing file or packages line, or a Home Assistant version that keeps these settings elsewhere), a repair message and the panel say so and name what is missing, before a night deletes history you wanted to keep. A missing package file is written again.
- **The database in a year.** *Rules → How long things stay* says in one sentence how large the database will be in a year, and with the recommendations.
- **Keep a statistic forever.** In the detail sheet a long-term statistic can be left out of the age limits.
- **Your backup plan.** The Backups page now says how far back your backups take you, with one line each for Home Assistant's daily backup, the small ones in between and the thinning of local copies. Thinning is switched on and changed right there, after a preview of what goes; before, that was only in the options.
- **Backups that Home Assistant's own schedule does not make are recognized** ([#26](https://github.com/johnnyh1975/ha_storage-manager/issues/26)). Backups that arrive in a rhythm count as regular, whichever app, integration or automation makes them, and warn when they stop. Google Drive Backup, Samba Backup and OneDrive Backup also report their copy off this device, which Home Assistant does not know about.
- **Small backups in between.** Home Assistant has one backup schedule. Switched on in the panel (off by default), a second one saves the configuration every 1 to 12 hours, with or without the database, at the locations you choose, and keeps its own number of copies. Single apps can come along. They wait for Home Assistant's own backup, take no place in *Thin out local copies*, and only a finished one lets the oldest go. After three failures in a row the problem sensor and the notifications tell you. Without a key (Home Assistant's backup setup not finished) nothing is stored away from this device, because it would be readable there; the same holds for `create_backup`.
- **Sensor *Last small backup*** with the time of the last one, its size and the last failure; it appears once small backups are switched on.
- **A number per location.** The plan shows how many automatic backups Home Assistant keeps at each location and changes it, for example 3 here and 14 in the cloud.
- **Action `storage_manager.create_backup`:** everything minus the apps and folders you exclude (names, slugs or `*`), with or without the database, at several locations at once, also in the cloud. It answers with the locations that got it. With `series` and `keep` it keeps a number of its own backups; without them it deletes nothing.
- **Auto Backup is recognized by name.** When one of its backups fails, the Backups page shows when and why. When Auto Backup deletes backups on their expiry date and *Thin out local copies* is on as well, a note says so: each deletes copies the other would keep.
- **Backup findings can be settled in place.** *Copy off this device* offers a place Home Assistant already knows, or lists the possible ones (Nextcloud, a NAS, Google Drive and more) and opens Home Assistant's own setup. Daily backups and the database in them are switched on after a dialog that says what changes. Passwords and encryption keys do not pass through Storage Manager.
- **Hide a backup warning** you have good reasons for: no schedule, no copy off this device, no encryption, the database left out of the schedule, an old restore test. It stays hidden across restarts, comes back when its situation changes, and can be shown again below the checks. A missing or failed backup cannot be hidden.

### Changed
- Apps left out of the automatic backup are a check of their own, which can be hidden. Backups of a tool Home Assistant does not list are called *protected as far as can be checked*.
- *Corrupt database copies* now says, in the list and before deleting, that these files can still hold history and statistics from before the damage.
- *Rotate local backups* in the options is now called *Thin out local copies*, like everywhere else.
- The problem sensor has a new problem, `small_backups`.
- `disclosure.yaml` now also names the encryption key of Home Assistant's backups: safety backups before a deletion have always been encrypted with it, which the file did not say.

### Fixed
- **Old statistics are no longer deleted at night without a yes.** With an age limit on, a statistic that changed its group (another meter in the Energy dashboard), took over a predecessor's rows or was imported could lose years in the next night, without a preview and without Undo. Such a statistic now waits, with a repair issue that says how to keep or delete it.
- **"Well protected" only with Home Assistant's configuration in a backup.** Backups of single apps no longer count for the verdict, the newest backup and the copy off this device.
- Thinning out local copies no longer lets a backup without apps (such as the one before a cleanup) take the day of a complete one.
- Backups from before a damaged database stay until you delete the damaged copy, also after Home Assistant has started a new database.
- *Back up now* says that Home Assistant then deletes older automatic backups beyond its number, and the activity names what the thinning deleted.
- **Imported statistics are no longer taken for the remains of deleted entities.** Statistics imported under a sensor's id that has no entity (such as the old years of a meter) were offered for deletion, and the `cleanup` action with the target `statistics` deleted them. They are recognized by their name, also right before a deletion; one imported without a name cannot be told apart (see [Known limitations](docs/limitations.md)). The target `unused_statistics` of the action leaves imported statistics alone as well; those without new hours for 90 days can be deleted in the panel, where you see them first.
- **Backups of another Home Assistant on the same share no longer count as your own.** Before, a recent backup of a second installation could stand in for the safety backup before a deletion, and the backup checks counted it. A backup without an installation id (for example from the action `hassio.backup_full`) is no longer taken as the safety backup; the backup checks still count it.
- With the database in the MariaDB app, the backup checks look whether that app is in the backup. Before, they looked at Home Assistant's switch for its own database file. With a database outside Home Assistant they say that no backup here holds the history.
- Dead entities whose history or statistic you keep longer on purpose are no longer offered for deletion.
- *Encryption*, *Copy off this device* and *Locations* open Home Assistant's backup settings; the page they linked to does not exist.
- With Home Assistant's own backup schedule switched off, the encryption check no longer judges the settings of that schedule. It looks at the newest copy off this device instead.
- An automatic backup that failed before the schedule was switched off no longer keeps the backup protection red once a newer backup exists.

## 2.0.1 – 2026-12-25
Two corrections to 2.0.0.

### Fixed
- An entity's name opens its detail sheet on every page. In 2.0.0 the names under *Rules* and *Cleanup* were links that did nothing; the sheet opened only on *Database*.
- The README no longer names deleting `packages/storage_manager.yaml` as a way to undo exclusions. The file also holds the number of days set in the panel; without it Home Assistant keeps 10 days and deletes everything older the next night. If you deleted it, change the number of days under *Rules → Recorder settings* by one and save; that writes the whole file again. Then restart before the night.

## 2.0.0 – 2026-12-24
The panel ordered by the question you have, in five pages (Overview, Cleanup, Database, Rules, Backups). Retention per device, integration and event type, backups that thin out on their own once you agree, statistics that move to their successor, notifications to your phone, and imports from GUI Recorder and DB Storage Manager. Coming from 1.x, read *Upgrading from 1.x* in the README first.

Everything new since 1.9.1 is in the sections 2.0.0b1 to 2.0.0rc1 below; this section lists what came after the release candidate.

### New
- **Leftover attributes can be deleted.** Home Assistant stores an entity's attributes apart from its states and deletes them only together with the last state that used them. Attributes that lost their states another way (deleted by an external tool, for example) stay for good: neither the nightly cleanup nor a repack removes them, and Home Assistant 2026.12 counts them under "Without a known entity or statistic". Storage Manager's analysis measures them, *Cleanup* offers them from 1 MB on in a group of their own, and the `cleanup` action has the target `unused_attributes`. No history hangs on them, so there is no backup and no Undo; the free space and the integrity are checked as always, and whether a row is really unused is decided right before it goes.

### Fixed
- After a deletion on SQLite, the next analysis measures the table sizes again. Before, sizes up to a day old still held what was deleted and were spread over the entities that are left: these looked much larger than they are, and the panel could recommend a shorter retention for space that was already free.
- A cleanup no longer waits until the next restart when Home Assistant's recorder cannot save its pending changes right before a step (for example because another tool deleted states meanwhile). The step is tried once more, then the cleanup ends with an error.
- A cleanup that also makes the database file smaller counts the freed space once, not twice, in its result and in *Freed in total*.

## 2.0.0rc1 – 2026-12-21 (release candidate)

### Fixed
- After going back to 1.9.1 and saving the options there, an update to 2.0 again no longer thins out backups every night without your yes: options without the yes count as 1.x options, also when no migration runs.
- A damaged settings file no longer makes the start write the recorder package without its settings: recorder retention, filters and exclusions that cannot be read, or a setting the recorder would refuse, are taken from the package file as read at setup or reload. Before, the recorder could fall back to 10 days at the next restart.
- An own tier for an entity whose rule waits for its day's notice is a cut, and the preview now names it: before, it compared with the rule that had not cut yet, saw nothing, and the nightly run then deleted without a preview or backup.
- The Undo dialog names event types whose restored events go again because a rule for their type stays in force, and no longer counts an entity as "recorded again" when a *Don't record* rule set since keeps it out.
- The confirmation of a draft says how many own settings set a rule per device or integration aside (an own setting always comes first, also before *Don't record*).
- Waiting for a large purge checks whether a row is left instead of counting all of them every two seconds (in our load test on PostgreSQL the nightly run took 32 instead of 45 seconds).

### Documentation
- *Upgrading from 1.x* says what changes for automations that use the actions and buttons, and what going back to 1.9.1 means.

### Maintenance
- The load test covers the nightly retention, the statistics check and limits, and runs on MariaDB and PostgreSQL too, with 10 million rows and with the CPU throttled to about the speed of a Raspberry Pi 4.
- `disclosure.yaml` (Barkley format) says what Storage Manager reads, writes and deletes, and what Undo covers.
- The release workflow refuses a tag that is not on `main`.
- The test tooling keeps habluetooth below 10, whose removal of a function broke the test fixtures of Home Assistant's test package.

## 2.0.0b5 – 2026-12-19 (public beta)

### New
- **DB Storage Manager's rules can be imported, each checked first.** Each rule is rounded up to the next tier (1, 3 or 7 days), so never less stays than before. A rule longer than 7 days or no shorter than the standard, an entity with a setting of its own and one that no longer exists are left out; a rule whose tier would cut history a card or a history helper still reads is left unticked, with the reason; with the use not readable, rules stay ticked without a recommendation. The limits for long-term statistics can be imported too (rounded up, applied only once confirmed under Rules). The chosen tiers go through the usual preview of what would be deleted, with backup and Undo, before they apply.
- **A warning for switching over from RS DB Hygiene Manager:** while it is installed, the Database page says that removing its recommended `purge_keep_days: 3650` and `auto_purge: false` without a replacement brings back 10 days and a nightly purge of all older history, without a backup, shows the values set now, recommends keeping the lines (or removing them, reloading Storage Manager, setting the retention under Rules → Recorder settings and only then restarting) and leads to the recorder settings.

### Fixed
- On the warm warning colour, plain buttons keep the card's background, so their text has enough contrast.
- When the safety check stops an apply, the panel no longer says the settings were saved: nothing was changed, and the changes stay in the draft for another try.
- GUI Recorder's file is read with care: only a list of entity ids counts, a single string is no longer split into letters.

## 2.0.0b4 – 2026-12-19 (public beta)

### New
- **GUI Recorder's exclusions are checked before the import.** *Import* first shows each exclusion in a group: nothing speaks against it (ticked); better recorded again, because the Energy dashboard, a statistics card, a card's history, a history helper or a card of an unknown kind needs it (unticked, with the reason; what is known to need it counts also while a dashboard cannot be read); use not readable right now (ticked, as GUI Recorder had it, no recommendation); no longer existing or already excluded (left out). Only the ticked ones are imported; nothing is deleted. With nothing left to choose, the dialog only hides the notice. The idea comes from the community forum.

### Fixed
- The busy line never shows an internal name: a step without a text of its own reads "a change".

### Maintenance
- Tests no longer depend on the free space of the machine they run on, and the notification tests wait for the start's background work.
- Dependency updates: CodeQL 4.39.6 (init and analyze together), ruff 0.17.7, playwright 1.66.0, types-pyyaml, home-assistant-frontend.

## 2.0.0b3 – 2026-12-18 (public beta)

### New
- **Notifications on your phone.** Choose phones (the Home Assistant app) or other notify services in the options: they get a message when the disk is almost full or full soon, the backup protection is red or the database is damaged, in Home Assistant's language, with a link that opens Storage Manager on the phone. Each problem is announced once when it starts, again only after it was gone for a day (a value wavering at a threshold sends no stream of messages), and not again after a restart; a problem that cannot be judged for a moment (the backup list not readable) keeps its state. A missing, failing or hanging service does not stop the others, and when no chosen service could take a message (a phone's service registering late), it is tried again at the next update. The link in the message opens Storage Manager, which only administrators can use. Three switches choose the kinds; *Send a test notification when saving* and the action `storage_manager.send_test_notification` check the choice. The idea comes from Storage Monitor.

### Fixed
- The plausibility check needs a fall by at least 3 entities as well: a tiny setup losing one card is no alarm.
- A YAML dashboard whose file is gone counts as unreadable (its entities wait), not as empty.
- While the Energy dashboard cannot be read, *Don't record* rules neither add nor lift its totals, so the package file does not flip.
- Undo of a rule change is judged the same way before and after while the use cannot be read: a 3 → 1-day change is put back.
- The Undo dialog names 5-minute statistics among what Home Assistant's nightly cleanup deletes again, and the hourly run for *Last hour only*.
- French: no line break before a colon, semicolon, question or exclamation mark (non-breaking space); French and Italian name the targeted backup's Undo as the panel does.
- `scripts/check_private_data.py` runs under Python before 3.14 too.
- Keyboard: after a cleanup is confirmed, the focus goes to the heading of its steps, and *Close* gives it back to where it was (or the open page's tab) instead of the top of the page.
- Screen readers hear each cleanup step with its state in brackets ("Deleting in the database (done)"), not with a stray colon.
- On a phone the row of pages scrolls the open page into view again (it looked for a marker the tabs no longer carry).
- Dead entities and switched-off leftovers whose use cannot be read right now (a dashboard unreadable, the plausibility check holding) are no longer offered; a dead one says why.
- A lost answer after a cleanup a safety step stopped no longer says only "it ran": it says it ran, but not all of it; an Undo that left recreated statistics is named as in the activity.
- French, Spanish, Italian and Portuguese: the state after each cleanup step agrees with the step ("étape terminée").
- Notification texts: the days until the disk is full read right for any number (also 1, and in Polish), and "can free 0.0 GB" is left out.
- A change asked for while Storage Manager reloads (after the options were saved) says it is not loaded, not that another cleanup is running.
- After a restart that cut an Undo short, the activity says how many settings the start put back.
- The Undo dialog counts only the entities Undo actually records again. Its count of entities whose history goes again also includes the entities of a rule the change set and that was changed again since (Undo leaves that rule as it is).
- When the restore fails and checking the settings again fails too (or Home Assistant stops), the settings as checked before go back, never the change's.
- The notice "far fewer entities in use" names the number seen last, not the first low one, and says the rules shorten at the earliest a day later, with the next run.
- Cleanup says when it offers less because where entities are used cannot be read right now.

### Faster
- The analysis file (it can be megabytes) is written only when the analysis changed (a new analysis, or entities and statistics a cleanup removed from it), not after every hourly or nightly run.
- The walk through the config folder waits until Home Assistant has started (also when the recorder has no database connection); the start is not slowed by it.
- While waiting for a long purge, Storage Manager looks at the recorder's queue without making it commit, and less often the longer it waits.

### Documentation
- README: what Undo covers names the rules per device, integration and event type; restored events go again under any rule for their event type; the storage card has one statistics graph per sensor, so each keeps its own unit.
- Comparison: HA Housekeeper 2.6.0, Storage Monitor's coming notifications, and a row for notifications to phones.

## 2.0.0b2 – 2026-12-17 (public beta)

### Safety
- **Rules wait when far fewer entities are used than before.** Storage Manager keeps how many entities the dashboards, the helpers and the Energy dashboard name. When that number falls by more than 30 % at once (a dashboard store not loaded yet right after a start, a broken YAML file), the use counts as unknown: the rules per device, integration and kind of sensor shorten nothing, the automatic rule for new sensors waits, and no statistics are offered as unused. A repair issue says so and goes away by itself when the number comes back; a lower number still there a day later is taken as real, and the rules then announce what they will shorten a day later (see below), so a missing dashboard needs fixing within a day. The idea comes from RS DB Hygiene Manager.
- **Rules give a day's notice before they first cut older history.** A rule for a device or an integration that reaches an entity for the first time, or keeps it shorter than its last run did (an entity moved to a device with a rule, a dashboard card that no longer reads it for longer), waits at least a day before it cuts history older than it keeps. A repair issue names those entities, so you can set one to *Standard, even against rules* first. New entities with young history are not held. A change you preview in the panel is not held either: you saw it already. The idea comes from RS DB Hygiene Manager.
- A dashboard that cannot be read now keeps the long-term statistics it might show, and the Rules page says when a rule waits because the use is unknown, instead of saying the history is read for longer.

### Rules
- **The panel names the rules that do not apply.** The *Why does this retention apply?* box offers the retention select right below it, and lists the rules of the device or integration that an entity's own setting (or its device's rule) overrides, and says when an own setting came from the automatic rule for its kind of sensor. The idea comes from RS DB Hygiene Manager.
- **A rule shows what it saves in the long run.** The dialog for a rule per device or integration shows, as two bars, how much history its entities hold in the database in the long run, so far and after the change (from their rows per day; statistics and events not counted). The idea comes from RS DB Hygiene Manager.
- **Don't record a whole device or integration.** A rule for a device or an integration can stop recording its entities, also those added later: they go into the package file (in force after a restart). Setting the rule deletes their history after a preview, with Undo; an entity added later is only no longer recorded. Not recorded also means no new long-term statistics. What a recognised dashboard card shows as history (now also a tile's trend graph, the entities ApexCharts and history-explorer cards keep nested, spans in months or years, ApexCharts offsets and span start, history-explorer's default time offset; a span that cannot be read protects from every rule), what a history helper reads, what the Energy dashboard or a statistics card needs, and what a custom card of an unknown kind names stays recorded; while the use is in doubt nothing is added or lifted. The device's sheet says *Recording: off*, *Not recorded: n of m* or that recording ends after the restart. Needs the packages folder. The idea comes from GUI Recorder.

### Documentation
- A ready storage card for your dashboard, made of Home Assistant's own cards (README, *Sensors, actions and automations*).

## 2.0.0b1 – 2026-12-17 (public beta)
2.0: the panel ordered by the question you have, in five pages (Overview, Cleanup, Database, Rules, Backups), with maps, charts and plain words for people who are not database experts. Retention per device, integration and event type, backups that thin out on their own, a statistics check per statistic, statistics that move to their successor, and Home Assistant's own database report where it exists. Nothing from 1.x is lost; see *Upgrading from 1.x* in the README.

### Five pages
- **Overview:** the disk as one bar by area, also without the Supervisor (database, local backups, other configuration, outside Home Assistant; before the first file scan the part not measured yet is called so). A forecast chart with the range of the day the disk is full (two standard errors of the growth, and how many days it is measured from) and, when it matters, the same after the cleanup. One band says what can be freed, split into what goes for good and what can be brought back. Next steps, the database at a glance (the worst health note first) and the latest actions follow. The link to who writes so much shows only when the database explains a real part of the disk growth.
- **First visit:** until the first analysis has run, the overview says what is already shown, what follows and that nothing is deleted, with a button to start the analysis. With too little space and no analysis yet, the banner offers the analysis.
- **Cleanup:** the steps are grouped by whether they come back (from the database, saved first and brought back from the activity for up to 14 days) or not (files and backups). A summary beside the list adds up what is chosen, shows the free space before and after as one disk bar and says what is saved first; one *Preview and free up* covers the whole selection. While it runs it shows its steps and ends with what was freed. The detail lists fold, their explanations are one sentence with the rest under *More about it*. *Statistics of deleted entities* is no longer ticked by default (moving a statistic to its successor may keep it) and leads to the statistics check. A damaged database locks the database steps and the backups (see *Backups*), with a banner that says why; files and caches can still go.
- **Database:** a large map of what fills the database, in bytes per integration; a click goes to its devices, and the device's entities sit beside the map with their retention. Deleted entities, events and the rest have tiles of their own, so the map adds up to the data in the database; the small rest opens as a list and works by keyboard. Size or rows per day can be measured.
- **Rules:** *How long things stay* leads the page as a ladder (standard, exceptions by tier, events, statistics), each row leading to where it is changed. Every exception that acts in one list, also domains, patterns and event types from the recorder configuration (with those that match nothing any more); *Why does this retention apply?* explains one entity line by line. The recorder settings, long-term statistics, kinds of sensor and the include assistant are folded below.
- **Backups:** a verdict whether the backups protect, with the checks below it; the space the local copies take; the automatic thinning with its rule and its last run; a timeline of every backup with what stays (daily, weekly, monthly), what is held and what goes, filled when also kept off this device. With the rotation off, the timeline and the list say what *would* go.
- **Activity:** everything Storage Manager did, opened from the last action in the status line on every page, with *Undo* wherever it still can. It keeps the last 50 actions, and an entry whose Undo file is still kept stays listed after newer ones.
- **Folder explorer** as a map to click into (subfolders, the files right there, the rest) instead of a ring.
- **"When is data written?":** new states per hour over the last seven days as a heatmap on the Database page; a field shows who wrote in that hour. Arrow keys move over the hours.
- Two more filters in the entity list: *Retention* and *Status*. A retention changed in the draft keeps its row in the filtered list until it is applied.
- **Sensors the Energy dashboard no longer makes** are listed under *Switched off and unused* at once, with their size and a link to where Home Assistant deletes them; they are no longer also listed as dead entities.
- Reclaimable files say how many and how old the oldest is, with the file names behind a click. A large write-ahead log offers *Restart* after a confirmation.
- Plain words in all eight languages: "make the database file smaller" instead of repack, "nightly cleanup" instead of purge, "deleted entities" instead of orphans, "write buffer" and "error check" for the database checks, "Standard" for the recorder's own retention; one name per action in each language; French, Spanish and Portuguese address the reader consistently.
- Times follow the profile's 12 or 24 hours and its time zone (also the fields of the time window); French sizes are written in octets (Ko, Mo, Go). A page that cannot load says so with *Try again*. Messages that need reading stay longer, and those that only explain have one OK button. Hours in the heatmap and the detail sheet follow the 12 or 24 hours too, and the heatmap names a moment in the same time zone as the result of a window. Buttons and fields that repeat (*Preview*, *Open*, a row's retention) are named by what they act on. Making the database file smaller alone says that nothing is deleted. The thinning card shows one state (on, waiting for your yes, held, only in a cleanup, off). With almost no space left, files, caches and backups can still be cleaned up in the normal list; only the database steps wait for the emergency path.
- Accessibility: one heading order on every page and in every dialog, keyboard access to the map, the heatmap and the timeline, a focus ring that shows on every tile, chart labels large enough on a phone, links in the accent colour; axe checks every page in the light and dark theme.

### Retention and rules
- **Rules per device and per integration:** one retention for every entity of a device or an integration, also for entities added later. The most exact rule wins (own tier or exclusion, then device, then integration, then the standard). An entity a dashboard, an automation or a history helper (statistics, history stats, filter) reads for longer stays at the standard, and so does every entity whose use cannot be read. A new or shorter rule, and removing a rule when the fallback keeps less, deletes what is no longer kept right away, after a preview with the amount and the safety steps, with Undo that also puts the rule back; when a safety step stops, nothing is changed. Set from the database map or the Rules page. A removed device takes its rule along.
- **Standard, even against rules:** one entity can stay at the standard although a rule for its device or integration reaches it.
- **Retention per event type:** 7, 3 or 1 day instead of the standard. Setting it deletes the older events right away after a preview and the safety steps, with Undo; then the nightly maintenance deletes what becomes older (nothing while the database is damaged or the recorder schema is not the expected one) and lists the run in the activity. The nightly event reports `event_rows`.
- Retention changes applied at once (`purge_now`) save nothing when a safety step stops, and the action `storage_manager.set_retention` then fails with the reason instead of reporting success.
- Usage protection in every retention choice: a tier shorter than a dashboard or automation reads is offered locked, unless the entity already keeps less.

### Statistics
- **Statistics check with details:** the problems Home Assistant reports, per statistic and in plain words; hours without any statistics in the last 30 days; hours a statistic has twice, where the database lacks the index against it.
- **A statistic to its successor:** the statistic of a sensor that is gone moves to its successor instead of being deleted: renamed when the successor has none, otherwise put in front of the new hours. A meter runs on without a drop (the successor's sums raised by the old total, or a 5-minute row carrying it). Only for a statistic not written for a day, once Home Assistant has started, onto a sensor of the same kind and unit; the plan is checked again inside the write. Preview, safety chain, undo file and Undo in the activity; Undo is refused when either statistic changed since.
- **Home Assistant's own database report** (`recorder/database_usage`, Home Assistant 2026.12 and newer): after each analysis the sizes per entity and per statistic are taken from it, so they match what Home Assistant shows. Before the first own analysis the database map shows these sizes at once, marked as preliminary. Storage Manager asks for it once an hour at most. Older versions work as before.

### Backups
- **Backups thin out on their own:** with the rotation on in the options (off by default), the nightly maintenance deletes the local copies the plan no longer keeps, manual ones included: never the only copy while an off-device copy is required, nothing while the database is damaged, and never a backup made before a change of the last 14 days. Full backups and partial ones (an add-on update) each keep their own schedule, and backups are ordered by their moment, also across a daylight saving change. The run is listed in the activity as automatic; the nightly event reports `backups_bytes`, and the copies it could not delete in `errors`.
- **Updating from 1.x with the rotation on:** 1.x thinned out only in a cleanup, so the nightly thinning waits for your yes. A repair issue says how many local copies it would delete; confirming it, or switching the rotation off and on again, starts it. Until then the rotation thins out only in a cleanup, as in 1.x.
- **A damaged database holds every backup**, in the safe cleanup, the preview and the emergency path alike: an older backup may hold the last healthy database. The backup list says why a copy is held.

### Safety and Undo
- Undo after a rename puts rows and settings back under the entity's new id; only renames made after the undo file are followed.
- Fix: two rows with the same timestamp, deleted together, both come back with Undo (before, the second was taken for a duplicate).
- Fix: a statistic deleted by a cleanup and created anew since is left alone by Undo and named in the result, instead of getting the old metadata back.
- Fix: an undo file larger than the 1 GB limit is not written; the full backup is made instead. Pruning old undo files never removes the one just written.
- When a deletion fails half way, its undo file stays and the activity offers Undo for what was deleted.
- A cleanup or a statistic move cut short (Home Assistant stopping, a restart) keeps its Undo: the running note and the activity name the undo file.
- A new undo file never pushes out an earlier change's file inside its 14 days; the full backup protects the new deletion instead.
- Undo of *Statistics nobody needs* (diagnostic and time sensors) brings the rows back although the sensor compiled again until the restart.
- **A database a backup does not hold** (MariaDB, MySQL or PostgreSQL outside the MariaDB add-on, also in another container, or a SQLite file outside the configuration folder): a deletion that would rely on the full backup stops and says so, instead of naming a backup that has no copy of the rows. The safety steps in the panel say so before.
- With *Back up before deleting* off, a deletion whose rows cannot be saved for Undo stops instead of running without any copy; the dialog names why and offers to go on without Undo. The same in a statistic move.
- A statistic move cut short after the recorder wrote it is undone by moving back; one cut short before that offers no Undo (it would put the old hours next to the moved ones).
- A refused selection (deleted entities while Home Assistant starts) stops before any file is deleted.
- Disabled dead entities and switched-off statistics are noted as they happen: Undo after a restart enables them again.
- History of an entity that recorded within the day before the analysis is not offered as deleted: an integration that retries its setup has no entity, but is not gone.
- The nightly statistics limits and event retention use the rules as they are once it is their turn, not as they were before waiting for a running change.
- Changing the global retention back to the standard (empty) and switching the nightly cleanup on ask first in the panel: Home Assistant deletes that history itself, without a backup or Undo.
- An Undo that could not bring back everything says what and why. An undo file of a change already undone makes room for a new one.
- A purge of deleted entities that Home Assistant has not finished within the wait is reported as still running, instead of looking done; step by step (the emergency path) the next step waits.
- The panel sends the time of the file scan it showed: a file to review written after it stays, also when a newer scan came meanwhile.
- History and statistics of deleted entities are offered only once Home Assistant has started, and a statistic the Energy dashboard or a statistics card shows is never offered as deleted (also not as unused, for a disabled meter or a former provider's import).
- A rule for a device or an integration deletes right away only the entities its preview listed; one that joined since follows with the nightly run. The fix flow of a repair issue cleans only what its form summed up.
- When SQLite's full integrity check takes too long, the quicker `quick_check` runs instead; if that too runs out of time, nothing is deleted (except on the emergency path).
- Texts no longer promise that deleted history comes back when the targeted backup is off in the options, and say which runs have no Undo.
- Rules per device and integration delete nothing in the first ten minutes after Home Assistant starts (YAML helpers that read history may not be set up yet), and a dashboard that cannot be read protects every entity such a rule reaches.
- A cleanup that thins out backups checks the database first: damage found then holds every backup before any is deleted.
- Outdated rows kept because the nightly cleanup is off get a full backup before *Clean up now* deletes them; with *Back up before deleting* off (and *Targeted backup* on) such a cleanup stops instead of deleting them, and everything chosen with them, without any copy. While the nightly cleanup is on, the other steps chosen with them keep their Undo.
- Making the database file smaller through the recorder deletes no history any more (its purge before the repack keeps 100 years).
- Saving the options no longer counts as the yes to the nightly thinning.
- An entity counts as *no longer provided* only after a week without a real value.
- A full backup is reused only when it is minutes old (was six hours).
- A change waiting for a recorder thread that has ended stops with "the recorder has stopped" instead of holding the lock for good.
- The emergency path also refuses a database on another disk; Undo on a database server checks only a margin here; a failed or partial Undo is named in the activity.
- Removing the integration leaves a package file it cannot read as it is.
- A cleanup of `backups` deletes nothing while the rotation is off in the options; an empty list of ids selects nothing; rows the recorder still has to delete after a purge are reported after applying rules and cleaning up dead entities.
- A statistic move keeps its Undo when resetting Home Assistant's statistics cache fails after the move, and merging waits for the recorder's cache to be reachable.
- **Waiting for the recorder reads its queue on the recorder's own thread:** a purge batch that re-queued itself was taken for an empty queue while it ran, so a wait (before Undo, after a cleanup step) could end while the purge went on.
- **Undo waits for a purge of the recorder that is still running** (a large change on a slow disk can outlast the 30-minute wait), or refuses and changes nothing. Before, it reported success while the purge went on to delete the rows it had just put back.
- The entry that holds a change's Undo is on disk at once, not ten seconds later, and the running note stays until that entry replaces it (a stop during the refresh after a cleanup lost both); after a reload a late write of the old instance no longer overwrites what the new one saved; a change queued before an unload stops instead of running first.
- **Undo finishes under the lock:** enabling entities, switching statistics back on, reverting settings, the undone mark and its entry. A reload meanwhile waits for it; before, it could lose them, and the next start cleared the statistics just put back. A cleanup cut short after deleting (an automation stopped) still logs its entry with the Undo.
- **An Undo cut short by a restart keeps its rows:** the settings it puts back (statistics on, tiers, exclusions, rules) are noted before the restore and applied at the next start, before any sweep or purge could delete the restored rows again. A failure after the rows came back is logged in the activity instead of leaving a stale "running" note.
- Applying rules purges at once only the entities the confirmation named; one whose protection changed meanwhile follows with the nightly run.
- The confirmations name what goes: every item of the emergency path, the entities applying rules shortens, and the backups the low-space repair deletes; the cleanup confirmation separates what goes for good from what can be brought back.

### Other changes
- **An analysis asked for while one runs waits for it** and returns its result, instead of failing with "Analysis already running". The analysis is a task of its own: a closed panel does not stop it; *Stop* still does, for everyone waiting.
- **Fix: rules follow a renamed entity.** Its retention tier, exclusion, switched-off statistics, dismissed recommendation and lean copy move to the new id; an exclusion is written to the package file again. Renaming back and forth keeps every rule. A rule the new id already has wins. The activity notes the move.
- Fix: an applied retention whose purge the analysis expected to free nothing was missing from the activity, with its backup for Undo.
- Fix: two changes to the recorder settings at the same moment could write the package file over each other.
- A reload (a new hour for the analysis, or Home Assistant reloading the integration) while a change of the database runs waits for it, instead of starting a second instance beside it (that one could start a second deletion, and the two wrote their history over each other).
- Stop on an analysis holds: the scheduled one, the one at the chosen hour and the measurement after a change wait a day (after a failure an hour) instead of starting again. Home Assistant stopping stops a running analysis. After a cleanup the sizes are measured again, also when an analysis was already running.
- Unloading waits for a running change; a change still waiting then stops instead of hanging. Repair dialogs end with the reason when the fix fails, instead of an error page. The diagnostics leave out backup names, file paths and own folders (every path field).
- Removing the integration keeps the recorder settings made in the panel (how many days, the commit interval, the nightly cleanup and repack) in the package file, with a notification: without them the recorder would fall back to 10 days. Without such settings the file is deleted.
- A nightly run cut short by a reload, also one queued before it, reports `interrupted` in its event instead of false errors. A failing background analysis is logged as a warning once. A hand-edited store with wrong list items loads.
- The progress card after a cleanup says when it stopped early, gives the reasons in the panel's language and no longer claims a backup that was not made. The emergency path names local backup copies only when the rotation deletes some, and otherwise says how much switching it on would free. Neither the cleanup, the emergency path nor the backup page says local backup copies "also exist elsewhere" when *Only delete if stored elsewhere* is off. A cleanup that stopped early marks its stopped step, and its message says so too. Confirmations open at their top on a phone. The preview of *Clean up now* says when the run will stop and ask (outdated rows with no copy possible).
- An Undo puts the settings it reverts back first, in memory, each only while it is still as the change left it: a step that fails after it (the package file) no longer leaves the settings that would delete the restored rows again, and a choice made meanwhile in a second browser stays. A tier or rule that would hand entities to a shorter rule set since stays as it is, so the nightly run deletes no more than before the Undo (restored rows older than the tier that stays still go). The check counts a rule as applying when its use cannot be read now (a dashboard or history helper that reads for longer still protects), and runs again right before the settings go back, also after a failed restore and at the start. The Undo dialog counts the entities whose restored history can go again with the nightly run (a newer change, a rule, a setting that stays) and says how to keep it; an undone change can be undone again while its file is kept. The note for the next start stays until the settings are back, also when that start fails once.
- **Undo switches every statistic back on that its cleanup switched off.** The entry kept only the first 200 names, so after an Undo of a larger cleanup the sweep deleted the restored rows of the rest again. A stop during the restore, or a restore that fails, puts the settings back at once (rows committed before stay); the answer of an Undo names what it actually put back. A damaged Undo note no longer stops every start, and a package file edited by hand into a list is read as empty instead of breaking the setup.
- The restart repair and the panel name what waits for a restart as recorder changes (exclusions, settings, switched-off statistics) and count a changed setting once, not as its old and new value. A refused cleanup is titled *Cleanup did not start*.
- Errors the panel shows when another change runs or a reload is closing Storage Manager are in the panel's language (before: "Another cleanup is running" in English everywhere), and the progress card then marks no step as run. After a lost answer, a cleanup the activity shows as stopped by a safety step is titled so, not "ran".
- A full disk at the start no longer stops Storage Manager from loading: writing a package file left unwritten is retried with the next change, and the log says why. A lost store takes over the package file as it is now, with its switched-off statistics. While an unload waits, the nightly backup thinning stops as interrupted instead of "another cleanup is running".
- A reload keeps the pending restart: the recorder runs with the package file as Home Assistant started with it. The start writes a package file that a change finishing after the last unload left unwritten; a failed setup saves and closes its data. A real failure while a reload waits is logged; only steps stopped by the reload count as interrupted.
- Saving the options applies them without reloading the integration; only a new hour for the analysis reloads it, so a running change is not interrupted.
- The database growth check works on SQLite (it never had samples it could read there).
- The actions `cleanup` and the buttons fail with the reason when a safety step stopped them, instead of looking done; known errors are translated. The panel answers in a sentence while the database cannot be reached.
- Home Assistant 2026.10 and 2026.11: no warning about a blocking import (the database report is looked up once, outside the event loop). A backup upload no longer refreshes everything every ten seconds. A recorder that could not connect keeps the database functions off. A failing daily step no longer skips the nightly run.
- Panel: the red lines of the safety preview meet the contrast minimum in light and dark; the preview names outdated rows by what they are; the stop for outdated rows without a copy reads as the designed stop; the progress card marks where a quick stop happened; a confirmation that asks for a number says beside its buttons what it waits for (on a phone the field can be above the fold). Texts no longer promise statistics are kept for good (the statistics limit can delete them) or show "(0 days)" for the last hour. The Undo dialog says that history and events older than the recorder's retention go again with Home Assistant's next nightly cleanup. After a cleanup whose answer was lost, the progress card claims no step as not run and says the cleanup ran when the activity shows it did. The options describe when *Back up before deleting from the database* makes a full backup and that with both backup options off nothing is saved; the repair for a pending restart is called *Restart to apply recorder changes*; the emergency path's errors say what it deletes and when it frees nothing here.
- The menu paths name *Settings → Tools*, Home Assistant's current place for statistics and YAML.
- Coming from GUI Recorder: the panel and the README say to move its other recorder settings first, before the include goes.
- The action `storage_manager.cleanup` offers every target it accepts in its selector (*Statistics nobody needs*, *Events of excluded types* were missing).
- The button *Repack database* is now called *Make database file smaller*. Existing installations keep its entity id; a new one gets `button.storage_manager_make_database_file_smaller`.
- The automatic setup of new sensors skips entities that are kept at the standard on purpose or that a rule for their device or integration covers.
- Undo files are no longer offered as reclaimable files. Old panel addresses (`#files`, `#settings`) open the new pages. The diagnostics include the rules for devices and integrations and the retention per event type.
- Stored settings that are damaged no longer stop the integration from loading.
- **HACS installs the release ZIP** (`zip_release`, `filename` in `hacs.json`): the file the release workflow builds, checks and attests, instead of the source of the tag. From this release on.
- Docs: README rewritten for 2.0 with new screenshots, *Safe by design*, a first-steps guide, *Upgrading from 1.x* and what Undo covers; a comparison with Home Assistant's own tools and seven other tools (`docs/comparison.md`), with where the others are ahead; the rules by kind of sensor next to the rules per device and integration.
- Interface: `storage_manager/apply_preview` returns `entity_ids` and `storage_manager/apply` takes `expect`; the nightly event may carry `interrupted`; new WebSocket commands `storage_manager/history`, `storage_manager/write_heatmap`, `storage_manager/statistic_successors`, `storage_manager/move_statistic`, `storage_manager/group_rule` (with `dry_run` and `expect`, the entities the preview listed) and `storage_manager/event_retention` (with `dry_run`); `storage_manager/move_statistic` also takes `dry_run` and `expect`; `storage_manager/clean` takes `seen_at`; the overview's backups have `thinning_paused`; the switched-off list has the kind `energy` and the field `left_over`; entity rows have `unavailable`; reclaimable files have `count`, `oldest` and `path_count`; the overview's database has `orphan_statistic_bytes`.

## 1.9.1 – 2026-12-08
A running backup no longer counts as a failed one, and the check after disabling dead entities raises fewer false alarms.

- **Fix: during every automatic backup the backup check reported the last attempt as failed,** and since 1.9.0 the problem sensor was on for the whole backup (a notification automation on it fired). An automatic backup notes its attempt when it starts and its completion when it ends; while it runs, the attempt is newer than the completion without having failed. Now the attempt counts as failed only when Home Assistant is not creating a backup at that moment, or when the backup has been running for more than six hours (an upload that never returns). Storage Manager follows the backup manager's own events (and its entities), so the checks and the problem sensor change when a backup starts, finishes or fails, also with the backup entities disabled. The same problem was fixed in Storage Monitor 5.4.3.
- **Fewer false hints after disabling dead entities:**
  - Behind a hub device (a Zigbee bridge, a gateway) only the device's own entities are watched, not every device in the network; a hub whose own entities are too many is not watched.
  - Only *unavailable* counts as down. Many working entities go to *unknown* on purpose (a washing machine's time left after a cycle, a forecast at night), and 1.9.0 could blame the disable for that.
  - An open hint nobody answers ends after 60 days, so a hint ignored in Home Assistant's repairs does not stay in Storage Manager's store for good.
- Checked: a second independent review of the fixes made after the first review of 1.9.0 and of the backup fix found the points above and test gaps (when an automation was first seen off is now tested to survive a restart, the listeners to be removed on unload); a mutation probe of every change in this version was caught by the tests. A test that failed once under load now waits for the start's background work.

## 1.9.0 – 2026-12-07
Every figure that suggests something to do now leads there, a check after disabling dead entities, switched-off left-overs, and a sensor for automations.

- **Figures lead to their action** (from a UX review of all 32 figures and hints that suggest an action; 20 had a fitting one, 8 none and 4 one that did not fit):
  - Growth and "full in X days" in the overview, and the database health check *Growth*, open the entities and events that wrote in the last 7 days. The forecast banner offers the same instead of the Database tab.
  - *Sudden heavy writers*: each entity has *Adjust*, which opens its detail sheet with retention, *Don't record* and the lean copy. *Mark as normal* stays.
  - Orphaned entities in the entity list get *Delete history* (with the usual preview) instead of a retention choice that does nothing for them. In *Top causes* they are one line with their number and size, *List* and *Delete history*, instead of a row each.
  - Backup protection: checks that need a look come first and carry their action (*Set up a schedule*, *Add a location*, *Open locations*, *Open settings*, *Back up now* after a confirmation, which starts Home Assistant's automatic backup with its settings); the checks without findings fold into one line. With rotation off, the Backups tab offers *Turn on rotation* instead of a locked red button.
  - The disk breakdown links each area to where it is looked after (Backups tab, Database tab, the folder explorer at media or share, the add-on list); add-on names open the add-on's page.
  - Settings: each kind of sensor with open recommendations links to them (the entity list filtered by the new *Kind of sensor* filter); a what-if value fills the retention field, saving stays a step of its own.
  - The low-space banner and the overview's total no longer say "0 B of it right away" when nothing can be freed at once. The history shows a size only where something was freed, and the lean copy says whether it was set up or removed and for which entity.
- **After disabling dead entities:** for 14 days Storage Manager watches the other entities of the same device and the devices connected through it (without a device: of the same config entry, if it has at most 50 entities). One that worked at the time, went down within 24 hours, has had no value since (unavailable or unknown) and has been down for at least 3 hours is reported as a hint: in the overview, at the history entry and as a repair issue, with *Enable again* and *It's fine*. A short dropout does not count, nor one that was already down, nor a failure later than a day after the action. An open hint stays until it is answered or the entity works again.
- **Switched off and unused** (Database tab, and in the overview): helpers, automations, scripts and scenes that a person switched off at least 30 days ago and that nothing switched on uses, with their size and a link to Home Assistant's editor. Storage Manager deletes no configuration; after deleting there, the history counts as orphaned. An automation counts from when Storage Manager first saw it off (kept across restarts); entities an integration disabled, YAML helpers and dead entities Storage Manager disabled are left out. New WebSocket command `switched_off`.
- **For automations:** `binary_sensor.storage_manager_problem` (device class problem) is on while free space is below the warning threshold, the backup protection is red or the database is damaged; the attribute `problems` names which. `sensor.storage_manager_open_recommendations` counts the overview's recommendations, with their ids as an attribute. Nothing is deleted from an automation; both are there to notify. When a backup finishes, Storage Manager reads the backups again at once instead of up to an hour later.
- Interface: new overview fields `problems`, `open_recommendations`, `post_disable`, `switched_off`; new WebSocket commands `switched_off`, `watch_enable`, `watch_dismiss`; each recommendation in the entity list names its `kind`.
- Checked: the suite on SQLite (CI also on MariaDB, MySQL and PostgreSQL), every module at 95 % coverage or more, the panel tests with axe in both themes (ten new flows), and the test instance on desktop and phone. An independent review found that an automation turned off today could be listed as off for weeks (its last run was taken as the date), that hub integrations would have reported any failing device, that an unknown state was not counted as down, that an open hint vanished after 14 days, that two actions in the same second shared an id, that the problem sensor kept a finished backup's warning for an hour, and three smaller ones; all fixed before the release. A mutation probe of the new backend code (25 changes) found two that no test caught; tests added.

## 1.8.1 – 2026-12-05
What is not known yet is marked as such, instead of counting as 0 without a word.

- **Reclaimable space:** right after a start, before the first analysis, before the file scan or without the backup integration, parts of the reclaimable space are not measured yet. They used to count as 0, and the overview could say "Nothing worth cleaning right now" before anything had been measured. Now the overview names the parts not known yet ("Not known yet: history of deleted entities (needs an analysis), …") and says only that nothing is to be cleaned among what is known so far. The *Reclaimable* sensor keeps the sum of what is known; its attributes show a part not known yet as empty instead of 0, and the new attribute `complete` says whether every part is in.
- **Deleted entities:** without an analysis their count and size are not known: the *Database size* sensor's `orphan_entities` attribute is empty then instead of 0.
- **"n/a" everywhere in the panel** for a value nobody knows (in each language: n/a, k. A., n/d, n.b., b.d.): the database size of a server database before an analysis, the size and rows of an entity not analysed yet, the write rate, missing values in the health checks, an unknown engine or schema version. A dash now only means "measured, nothing there". A percentage that is not known no longer shows as 0 %.
- Three places that caught every error and said nothing now write a debug line: when the backup manager is not there, when the recorder's database address cannot be read (only the kind of error, never the address), and when an integration has no name.
- Development: workflows pinned and locked down, a security policy (`SECURITY.md`, private vulnerability reporting), build provenance for the release ZIP, tests that fail on a coroutine nobody awaited, a check against silent broad `except`, and tests that every check script goes red on its defect. A test that failed now and then in CI had a different cause than 1.8.0 assumed; found and fixed.

## 1.8.0 – 2026-12-04
Six more languages, a panel that rides out a dropped connection or a restart, usage that leaves switched-off automations out, and more database versions tested.

- **Spanish, French, Italian, Dutch, Polish and Portuguese,** the same languages as Roomba+, for the panel, the options, repair issues and actions. The panel follows the language of your Home Assistant profile and falls back to English. English and German stay in the panel itself; each other language is a file of its own that only browsers using it load, so the panel did not grow (289 kB, about 83 kB compressed; a language adds about 60 kB once). If that file cannot be fetched, the panel stays in English. Portuguese is European Portuguese. Native speakers are welcome to correct the texts.
- **A dropped connection or a restart no longer breaks the panel.** Reading data (lists, previews, details) is sent again for up to about 20 seconds, also while Home Assistant is back but Storage Manager is still starting. An action is never sent twice: each carries an id of its own, which Home Assistant writes into the history entry. When the answer is lost, the panel says it is waiting, waits until Home Assistant is back and no longer busy (up to ten minutes for a slow start), and then says from its own history entry whether the action ran, was cut short by a restart, or can't be told and should be checked. After a reconnect the panel subscribes to updates again by itself, for as long as it is open, and loads what changed meanwhile. Before, after a restart the browser often reconnected before Storage Manager was loaded, the subscription failed and the panel stayed silent until it was opened again; a subscription made before Storage Manager's entry was loaded also missed its regular updates. Interface: every WebSocket command accepts an optional `request_id`; history entries carry it.
- **Usage leaves switched-off things out.** An entity named only by an automation that is off, a disabled script or a helper whose config entry or entities are all disabled counts as unused; the detail sheet lists those references separately ("only in switched-off items"). This affects the dead entities, recommendations and the include assistant. A dead entity named only by switched-off items can be selected; the list and the confirmation name those items, which miss it when switched on again.
- **Disabled but still in use.** A disabled entity that an enabled automation, script, helper, dashboard or YAML file still names is shown in the entity list with a *disabled* tag, a banner names how many there are, and the filter *Disabled but used* lists them. Before, disabled entities were not in the list at all.
- **More databases tested.** CI runs the whole suite on PostgreSQL 14, 16 and 17, MariaDB 10.11 and 11.4 and MySQL 8.4. The panel names MySQL as tested; the engine is read from the server's version, so MariaDB and MySQL are told apart.
- Checked: the suite on SQLite and every engine above, the panel tests with axe in both themes, each new language on a phone, and a play-through on a test instance: every language, the socket closed during a read, and Home Assistant stopped and started under an open panel. That play-through found the two reconnect problems above that the browser tests had missed (a real Home Assistant rejects a lost command in a different form than the test assumed). An independent review then found that a lost answer was judged by the newest history entry, whatever wrote it (an hourly retention run or a restart's "interrupted" entry read as "it ran"), hence the request id; that a lost Undo answer showed a code instead of the text; that subscribing again gave up after two minutes; and Polish texts whose counts read wrong for some numbers. All fixed and tested before the release, as is a test that sometimes failed under load.

## 1.7.1 – 2026-12-01
- **Fix: Storage Manager could fail to load on a slow start.** The setup read the recorder database (the schema check and the dead entities, statistics nobody needs and retention summaries of the overview). Right after a start the recorder can be busy for minutes: a migration after an update, statistics, a slow or remote database. Home Assistant cancels a setup that is still running after 300 seconds, so Storage Manager was not loaded ("Setup of config entry 'Storage Manager' for storage_manager integration cancelled"). Now the setup reads nothing from the database; those parts follow once Home Assistant has started and the recorder is connected, in the background, with a refresh right away (not after the cool-down of a refresh shortly before). Until then the overview shows them as not yet known.
- **Faster dead-entity check.** It looked at every recorded row of each candidate; now it looks up the newest real value and the oldest row through the index, one look-up per entity. At startup, when many entities are still unavailable, that matters most. In the load test with two million rows: from 0.4 s to under 0.05 s, and no longer growing with the rows.

## 1.7.0 – 2026-11-29
Inside work, nothing new to see: the code is ordered so that the next functions are easier to add and to check. Storage Manager behaves as in 1.6.0.

- Tests by module: each module's tests are in `tests/test_<module>.py`, helpers several files use in `tests/helpers.py`. The same 300 tests as before, plus one that pins the outside interface: `tests/test_interface.py` compares every WebSocket command with its fields, the actions, the overview keys and the coordinator's data keys with `tests/interface.json`, so a refactor that changes any of them fails.
- The coordinator only gathers data and hands out work (863 lines instead of 2,123). Recommendations (`advice.py`), statistics nobody needs (`unused_statistics.py`), the entity list, detail and raw rows (`entity_list.py`), the safety checks before deleting (`safety_service.py`), the recorder settings and purge (`retention.py`) and the overview's emergency, orphan and event parts (`emergency.py`) are services of their own. The coordinator keeps a thin method for each, so the WebSocket commands, actions, repairs and sensors call it as before. Shared caches go through public `cached()` / `cached_value()`; `scripts/check_consistency.py` refuses access to the coordinator's internals from every service.
- The panel is split into components (`frontend/src/components/`): the confirmation dialog, the folder explorer, the detail sheet and the entity filters are elements of their own, the time window a controller that serves the chips, the chart selection and the result. They render inside the panel, so styles, focus handling and the panel tests stay as they are. What stays across tabs and views stays with the panel as before (the open folder, unfolded filters).
- An independent review compared every moved method with 1.6.0 and ran the old and the new panel side by side. It found no difference in the backend and no test that lost an assertion, but four places where the panel components behaved differently, all fixed before the release: the detail sheet forgot a built template and the raw rows when the Database tab was left, choosing Files again no longer reloaded the folders (and the folder list showed only after its answer), the empty components added a 16 px gap to the layout, and a dialog drawn from the panel's state no longer followed it (for example a language change). A browser test checks all four.
- Checked: the test suite on SQLite, MariaDB and PostgreSQL, the panel tests with axe in both themes, every module at 95 % coverage or more, and a play-through on a test instance (all tabs, time window by chips and by dragging, detail sheet with inspector and template, filters, the confirmation before applying, a folder scan kept across a tab change).

## 1.6.0 – 2026-11-29
New functions again: each add-on with its size, when an entity writes, what an include list would mean, the lean template copy set up directly, and a folder explorer that shows its progress and keeps its results.

- Add-ons one by one (Files tab): each installed add-on with its data and configuration folder from the Supervisor's disk usage, add-ons the user stopped marked with what they take (an add-on in error is not counted as stopped), and folders that belong to no installed add-on any more. The overview's breakdown links to the list. Read-only. New field `addons` in the overview.
- Busiest hour of the day (detail sheet): rows by time of day over the last 14 days, in Home Assistant's time zone (a daylight saving change lands on the hour the clock showed). Rows are counted in quarter hours from a full quarter hour, so each lands on the hour the clock showed, also in time zones half an hour off UTC. The busiest hour is named when it holds at least twice an even share and there are 48 rows or more; otherwise the sheet says the entity writes throughout the day or has too few rows. New fields `hourly`, `busiest_hour`, `busiest_share` and `busiest_none` in `entity_detail`; runs on SQLite, MariaDB and PostgreSQL.
- Include assistant (Settings tab): what `recorder: include:` built from the entities you use would mean. Kept are the used entities, those with long-term statistics (optional: without recording no new statistics are compiled), those whose use can't be told and the lean copies set up from the panel. With domains or patterns excluded, Home Assistant records everything outside them anyway (an include list only lets single entities back in): the assistant says so and offers no YAML. The notes say that logbook entries (automation and script runs too) and statistics stop for entities outside the list, and that Don't record and lean copies no longer work with an include list. It shows how many would no longer be recorded, how many rows a day they write today and the ten that write most, notes what to check first, and gives the YAML to copy. Nothing is changed. New WebSocket command `include_plan`.
- Lean template copy set up directly (detail sheet): after a confirmation that lists the new entities and what happens to the original, Storage Manager writes the copy with a `unique_id` into its package file under `template:`, reloads the templates, checks that Home Assistant created the copy (if not, everything is taken back) and stops recording the original after the next restart. Only device and state classes a template entity accepts are copied (a media player's `tv` made Home Assistant drop the copy). Not offered with a recorder include list. If the stored settings are lost, the copies are taken over again from the package file instead of being dropped at the next write. Nothing is deleted; *Remove copy* takes the copy out and records the original again (unless you had excluded it before). The history logs both. New WebSocket commands `lean_template_setup` and `lean_template_remove`; the overview lists the copies set up in `lean_templates`.
- Folder explorer: a scan shows how many entries it has read and can be cancelled (the result is marked as cancelled). The last scan of each folder is kept across restarts in a compact form (its 3,000 largest folders, with the rest counted per parent, so every size stays exact). New option *More folders for the folder explorer* for paths such as a mounted drive; the path is checked as the file system resolves it (`..`, `//`, links in any part), and `/`, `/proc`, `/sys`, `/dev`, `/run` and symbolic links are refused. A cancelled scan doesn't replace a complete one that is kept; scans of folders taken out of the options are forgotten. New WebSocket command `folder_scan_cancel`.
- The red and blue filled buttons are a little darker, so white text keeps 4.5:1 also with Home Assistant's light default blue.
- From the review of the Home Assistant Marketplace submission: README note that entities disabled as dead show as disabled by the user; the daily pruning of undo files reads each file once instead of up to five times; four empty section comments removed from `coordinator.py`.
- An independent review of 1.6 found the invalid device classes in lean copies, the copies lost with a lost store, the include plan not matching Home Assistant's filter rules, the busiest hour off by one hour and the folder paths with `..` before the release; all fixed.
- Inside: each new function is a module of its own (`addons.py`, `activity.py`, `include_assistant.py`, `lean_templates.py`, `folder_explorer.py`); the folder explorer moved out of the coordinator. A test that left a reanalysis running is now SQLite-only and no longer makes the nightly PostgreSQL run fail at teardown.

## 1.5.0 – 2026-11-28
Tested on MariaDB and PostgreSQL, a way out when the disk is nearly full, and a guard against recorder schema changes.

- MariaDB and PostgreSQL: the whole test suite now also runs on MariaDB 10.11 and PostgreSQL 16 in CI. The panel names the database product and version; it notes that MySQL (same dialect as MariaDB) is not tested, and for MariaDB and PostgreSQL only which functions exist for SQLite alone. New field `engine` in the overview.
- Free space on a database server: with MariaDB or PostgreSQL on another machine the deletion needs room on that server, which Storage Manager cannot see. The check before deleting now counts only what is written here (the backup, the undo file) and the preview says that the server's space is not checked. A database on localhost or in an add-on (the MariaDB add-on) counts as this disk as before, and the safety backup now includes that add-on, which holds the database; before, it backed up Home Assistant without it.
- Emergency path: with less than 1 GB free, the overview shows three steps. First what frees space outside the database (caches, logs, local backup copies that exist elsewhere, Docker images). Then the biggest causes nobody needs (history of deleted entities, excluded event types), deleted one entity at a time with progress, without a backup or undo and only after typing the number to confirm; the free space is read before every step and the run stops with what it did when the next step would go below 64 MB. Then a repack that gives the room back. Played through on a test instance on a nearly full disk. New WebSocket command `emergency_plan`; `clean` accepts `emergency` (only below 1 GB free on fresh numbers, only for orphaned history and excluded event types, not for a database on another machine).
- Schema guard: at the start and before the functions that use them, Storage Manager checks that the recorder tables and columns its own queries need are there. If a Home Assistant update changed them, the analysis, the cleanups in the database and the limit for long-term statistics are switched off with a repair issue and a note in the panel, instead of failing halfway. A check that could not run is repeated with every update and shown in the panel only; a good result is reused for an hour. A repack alone does not depend on it. CI runs the tests against the next Home Assistant with every change and every night.
- Load tests with ten million state rows (`tests/load`, nightly in CI with two million): analysis, the targeted backup for undo, the purge of a deleted entity and the deletion of events stay within time and memory limits; see `docs/load-tests.md`.
- The targeted backup for undo leaves NULL values out of its file and lists each table's columns in its header (format 2); it is about 1.6 times as fast on large tables. Files of format 1 still restore. A restore sets a column the file's schema had back to NULL, and leaves a column that schema did not have yet to its default (for example after a Home Assistant update adds one).
- Known error codes (an expired preview, an unknown schema) show as a sentence in the panel instead of the code.
- An independent review of 1.5 found the restore of undo files after a schema change, a refresh loop while the emergency card was shown, the room one emergency step needs, the MariaDB add-on and a schema check that stayed failed, before the release.
- Inside: dead entities, long-term statistics by age and the recorder settings are services of their own (`dead.py`, `statistics_age.py`, `recorder_settings.py`); the coordinator keeps its methods and hands them on, and `scripts/check_consistency.py` keeps the services away from its internals. Tests of SQLite-only behaviour are marked and skipped on other engines.

## 1.4.0 – 2026-11-28
Easier to use and accessible: the Database tab is ordered by what you look at first, every figure leads to its list, and the panel works with the keyboard, in both themes and on phones.

- Database tab: after the size and the effect chart comes a jump bar with counts (health with its number of notes, recommendations, dead entities, statistics nobody needs, events, entities); it wraps on wide screens and fades at the edge on phones. Health and recommendations come first, then dead entities, statistics nobody needs and events as folded sections with their count in the title, and the entity list last, now with a heading. The panel remembers which sections you opened; a jump opens one for the visit only. The health card is open while a check needs a look and opens again when another check does. A jump scrolls to the part, highlights it briefly and moves the focus there. On a phone the tab is about a fifth shorter.
- Figures lead to their list: the database size and the global retention carry a › and open all entities by size and the recorder settings; the recommendations in the overview open their part of the Database tab, and orphaned history gets a *List* button next to *Preview* that opens the entity list filtered to orphans. Every drill-down, the treemap included, starts from cleared filters, so an earlier search or filter does not narrow the list unnoticed.
- Detail sheet: a line says that size, rows and rate come from the analysis and how old it is; the rows per day, the attribute drivers and the attributes are marked *live*. New field `analysis_at` in `entity_detail`.
- Keyboard: the areas of the treemap can be focused and opened with Enter or Space, and the focus then goes to the list they open; the time range can also be typed (*Custom range*, from and to).
- Contrast: buttons, links, tags and the red of dangerous buttons reach 4.5:1 with Home Assistant's default light and dark theme (the theme colours are mixed toward the text colour where they fall short); tags are 12 px; treemap labels pick dark or white text by contrast.
- Touch: on touch screens buttons, chips, selects, view switches, date fields and section toggles are at least 44 px high, checkboxes 22 px, and links in text and tables get a larger hit area.
- The tab row fades at the edge when more tabs are hidden; on phones the tabs are a little narrower.
- Screen readers: menu, sort and select-all have translated names, the limits for long-term statistics are named, and the treemap is a group of buttons instead of a picture.
- The nightly limit for long-term statistics checks the database again when the last integrity check could not run, and waits if it still cannot (those rows have no undo). Retention by tier keeps running like Home Assistant's own purge.
- An independent UX review of 1.4 found the lost focus after the treemap, filters carried into drill-downs, the hidden link affordances and the order of the folded sections before the release.
- Inside: the cleanup and undo services use a small public part of the coordinator (`lock`, `set_busy`, `async_safety` and the selections) instead of its internals; `scripts/check_consistency.py` keeps it that way. The panel tests run axe on every tab in both themes and check touch sizes on the phone, the jump bar, folding, drill-down and the keyboard paths.

## 1.3.0 – 2026-11-28
Safer and simpler inside: what you see in the preview is what gets deleted, and Storage Manager no longer touches your `configuration.yaml`.

- Packages: the repair issue no longer appends to `configuration.yaml`. It shows the lines to add yourself and, when you confirm, checks that they are there (otherwise it says so) and writes Storage Manager's own package file. Storage Manager never changes your `configuration.yaml`.
- Preview and cleanup are bound: the preview returns a `plan_id` (valid 15 minutes), and `clean` with it deletes only what the preview showed and is still valid. This covers every target: entities, statistics and event types, the local backups of the rotation, the file categories, and the statistics and cutoffs of long-term statistics by age (changed limits refuse the plan). Whatever turned up after the preview is left alone; an expired preview deletes nothing and asks to open it again. A plan is used once; only a run the safety chain stopped can be repeated with it. New optional `plan_id` for the WebSocket command `clean`; the `cleanup` action's dry run returns none, since the action selects when it runs.
- Deleting events stops at the newest event when the cleanup starts. A type that is still recorded keeps writing meanwhile; those events are neither deleted nor missing from the backup for undo.
- A cleanup that fails halfway is logged in the history with what it did and keeps its *Undo*; the error is still reported.
- One selection per cleanup: the size estimate, the targeted backup and the deletion all work from the same list, so the backup always covers what is deleted.
- The preview names up to 10 of the orphaned entities and statistics it will delete.
- Undo stays available after the history is shortened to its last entries: what undo needs is kept apart from the history.
- The undo export reads in short steps, one database session per query, instead of one long session.
- Retention by tier and long-term statistics by age run under the same lock as cleanups, so they cannot overlap with a cleanup or undo; a run a restart cut short is logged as interrupted with its name.
- The results of the database analysis are kept in their own file and saved at most every 5 minutes, so the main storage file is written less often. Unloading or reloading (for example after saving the options) writes it at once; removing the integration deletes both files.
- A repack also waits when the integrity check could not run, as deletions already did.
- When the energy preferences cannot be read, every sensor with a total (what the energy dashboard reads) counts as used, so it is not offered as dead, unused or for *Don't record*.
- Applying retention changes while a cleanup runs is refused before anything is saved. Entities that were excluded before are not purged again when they are sent along.
- Dialogs: Tab stays inside the open dialog, a dialog that follows another takes the focus, the title names the dialog, and messages are announced to screen readers.
- Settings: lowering the global retention asks first and says how much history Home Assistant's next nightly purge deletes, and that there is no undo for it.
- Events that are still recorded carry a tag in the list: deleting them removes only the rows there are.
- Integration names show for every integration, also those without a translated title in the frontend.
- Crash dumps are only offered for deletion when the file really is a core dump, so a file of your own named `core` or `core.1.yaml` is left alone.
- Health: *database in backup* is only information while no automatic backup is scheduled.
- Texts use the singular for one item ("1 change", "1 row").
- Inside: the cleanup and the undo live in their own modules; targets and retention tiers are enumerations. The panel has unit and browser tests against recorded data, and CI runs them. An independent review of 1.3 found the event, reload and plan gaps above before the release.

## 1.2.1 – 2026-11-28
Fixes from an independent review of 1.2.0. Please update.

- Undo now lasts: it also puts back the retention tier or the recording of the entities a retention change shortened (unless they were changed since), and a limit for long-term statistics waits for the next confirmed run again. Before, the next hourly or nightly run deleted the restored rows again, this time without a backup. The undo dialog lists what is set back.
- Deleting events by type no longer breaks the recorder: the deleted event data is removed from the recorder's cache. Before, the next event with the same data failed with a database error and the recorder dropped its pending writes. Only data rows of the deleted events are checked, which also keeps each step short on large tables.
- Actions (`cleanup`, `set_retention`, `run_nightly`, `analyze_database`) and the cleanup and repack buttons are for administrators only.
- Applying retention changes always shows a confirmation with the changes, what is shortened right away and the safety chain (new WebSocket command `apply_preview`); from 25 entities on the number is typed in.
- When the targeted backup has no room and the full backup takes its place, the free space is checked for it first.
- Ids passed to the cleanup of orphaned history or statistics are checked against the real orphans.
- An integrity check that could not run (locked or unreadable file) stops deletions like a damaged database does.
- The backup rotation reads the backup list fresh and does nothing when a backup location does not answer.
- Long-term statistics by age stop when the energy preferences cannot be read, instead of treating energy statistics like all others.
- Restored placeholders of entities count as dead only one hour after the start, so integrations that discover their entities have time.
- Orphaned statistics show their size in the preview and the history instead of 0 B.
- Overview: "reclaimable" now says how much *Safe cleanup* frees right away; the rest is in the database and frees disk space only after a repack.
- Dialogs: the focus moves into a dialog and back, and Escape closes it wherever the focus is; the dangerous button no longer has the focus.
- Texts no longer say that deleted history or statistics never come back, now that Undo exists.

## 1.2.0 – 2026-11-28
- Fixed: since 1.1.0 the entity list (top causes, by integration, all) was missing in the Database tab. The folder explorer of the Files tab had the same internal name and replaced it. A new check in `scripts/check_consistency.py` stops two panel parts from sharing a method name.
- Who wrote when: drag a time range in the effect chart, or pick the last 24 hours or 7 days, to see the entities and event types that wrote in it, with rows and estimated bytes (state part only). A range older than the recorder's retention is marked as incomplete. New WebSocket command `writers`.
- Stored data in the detail sheet: the raw states of an entity with their attributes, and its hourly and 5-minute statistics, newest first, 50 at a time. New WebSocket command `raw_rows` (read-only).
- Filters in the full entity list: integration, device, usage (used, not used, only dynamic), where an entity is defined (UI, YAML, YAML without `unique_id`, gone) and when it last wrote, behind *More filters*; *select all matches*. Entity rows carry `newest`, `used` and `defined_in`.
- Treemap by integration in the groups view; a click, or *As list*, opens the full list filtered to that integration.
- Typed confirmation: applying retention changes or disabling dead entities for 25 entities or more needs the number typed in.
- Interrupted changes: a cleanup, purge or undo that a restart cut short is logged as *interrupted* with what it was doing, and a warning goes to the log.
- Nightly maintenance: new option *Nightly maintenance at 04:37* (on), new action `storage_manager.run_nightly`, and the event `storage_manager_nightly_run` with `trigger`, `entities`, `statistics_rows`, `seconds` and `errors`. A failing step no longer stops the other one.
- Undo after a Home Assistant update: columns are now matched instead of refusing any file from another schema version; only a file that lacks a column the current schema needs is refused.
- Panel: the time-range result is a card of its own; long event names no longer make the Database tab wider than a phone screen; dragging on the chart no longer blocks scrolling on touch screens; the inspector shows seconds.
- `scripts/check_translations.py` also checks that every option and every action has its texts.

## 1.1.0 – 2026-11-28
- Long-term statistics by age (Settings tab): keep the hourly statistics for 6 months up to 7 years or forever, with a separate limit for the statistics the energy dashboard reads (configured, imported and its cost sensors). The plan shows rows, size and the oldest row per group. Applying runs as cleanup target `statistics_age` with preview, safety chain and targeted backup (undo); after that the nightly run keeps the limit. A shorter limit waits for the next confirmed run; a damaged database stops the nightly run. Not offered by the `cleanup` action.
- Folder explorer (Files tab): scans the config folder and, where they exist, `/media`, `/share`, `/backup`, `/addon_configs` and `/ssl`; ring chart and bars per subfolder with click-through and breadcrumbs, files directly in the folder, and the largest files below. Read-only, symbolic links skipped, hard links counted once, at most 200,000 entries, unreadable folders counted. Only folders of the last scan can be browsed.
- Any card or template on a storage-mode dashboard that names an entity now counts as usage. It protects dead entities and shows in the detail sheet as "Shown on"; it does not change retention advice, which still follows only cards that draw history.
- New WebSocket commands `statistics_retention`, `statistics_age_plan`, `folder_roots`, `folder_scan`, `folder_browse`.

## 1.0.0 – 2026-11-28

The first stable release. Everything the plan from the community thread and the comparison with DB Storage Manager asked for is in: per-entity retention with usage protection, rules per kind of sensor, statistics and events nobody needs, dead entities, the template against attribute ballast, and now undo.

- Targeted backup with undo: before orphaned history, statistics (orphaned or unused), dead entities, events or retention changes applied at once are deleted, the affected rows are saved to a gzip-compressed NDJSON file under `.storage/storage_manager/undo/` and read back to verify the row counts. With the new option *Targeted backup with undo instead of a full backup* (on by default) this replaces the full Home Assistant backup for these cleanups; if it is not possible (more than 5 million rows, too little space, an error), the full backup runs as before. The global purge always uses the full backup. The preview names the targeted backup and its space.
- *Undo* in the history: brings the rows back on the recorder thread, matching entity ids, attributes, statistic metadata, event types and event data to what the database holds now and skipping rows that exist (so undoing twice adds nothing). It also enables dead entities again and switches statistics back on that the cleanup switched off. Files that are incomplete, from another format or from another recorder schema are refused. After the undo the recorder's id caches are reset.
- Undo files are kept 14 days and at most 1 GB (oldest first, checked daily and after every export) and appear under *Files* as *Backups for Undo*.
- New WebSocket commands `storage_manager/undo_preview` and `storage_manager/undo`; `overview` lists `undo_available`; `clean` returns `undo`.
- The dead-entity cleanup keeps the full list of disabled entities in the history (needed to enable them again on undo).
- The cost and compensation sensors the energy integration creates count as used by the energy dashboard, so they are never suggested for *Don't record*.
- Undoing a cleanup takes its bytes off the *freed in total* figure.

## 0.9.0 – 2026-11-22
- Dead entities (database view): entities that have been `unavailable` for at least 7 days without a real value in the database, entities their integration no longer provides (restored placeholders), and entities from YAML without a `unique_id`. Integrations that are not loaded are left out. Entities used by automations, scripts, helpers, dashboard history or statistics cards, the energy dashboard or YAML are listed with their usage and cannot be selected; YAML entities without a registry entry get a hint to remove the definition.
- Disable selected dead entities in the registry, or disable them and delete their history and long-term statistics after the safety chain (target `dead`, needs an explicit selection and is not offered by the `cleanup` action). Entities Storage Manager disabled are listed and can be enabled again; an entity someone else disabled in the meantime is left alone. Shown as a recommendation in the overview.
- Lean copy as a template (detail sheet) for entities whose attributes fill the database: YAML for a template sensor (or binary sensor for on/off domains) with the state, unit and classes of the original, optional entities for single attributes, the entity ids they will get, and the dashboards, statistics cards, history helpers and energy dashboard that read the original's history and should switch. Names follow the panel language.
- New WebSocket commands `storage_manager/dead_entities`, `disable_dead`, `enable_dead` and `attribute_template`; `preview` accepts `entity_ids`.
- README: the known limitations about usage detection were out of date since 0.8 and are corrected.

## 0.8.2 – 2026-11-16
- README screenshots renewed for 0.8: overview, database view with the effect chart, detail sheet, phone, confirmation with the safety chain, backup protection, files, rules by kind of sensor, what-if and statistics nobody needs.
- "Statistics nobody needs": the groups now open when clicked.
- The confirmation for deleting events says "rows".
- On phones the header of "Biggest savings" wraps instead of squeezing the title.

## 0.8.1 – 2026-11-15
- Effect chart: the scale follows the values instead of starting at zero, so a few percent are visible. Two lines: the data in the database (file without free pages, measured fresh at every analysis) and the file. Shorter retention shows in the data line right away; the file only shrinks when repacked. Once data samples exist, the chart shows their period. Cleanups that touch the database (deleted history, statistics, events, purge, repack) are marked too, and each of them is followed by a new analysis.
- Statistics nobody needs: a new group for entities the recorder no longer records (own exclusions, YAML filters or include lists). Their statistics stopped growing and would stay forever. Found through the recorder's own filter; the energy dashboard and statistics cards still protect them.
- MariaDB/MySQL and PostgreSQL are now documented as not tested (README section "Databases"), with a note in the panel.

## 0.8.0 – 2026-11-15
- Statistics nobody needs (database view): long-term statistics are never deleted by Home Assistant. Storage Manager lists them for signal, uptime, IP, firmware and time sensors that no energy dashboard or statistics card shows, for disabled entities, and for imported statistics without a new row for 90 days. Switching off removes the `state_class` through `homeassistant: customize:` in the managed package (after a restart no statistics are compiled) and deletes the existing statistics; leftovers compiled until the restart are cleared on start and every night. Battery, temperature, humidity, voltage, power, energy and current keep their statistics even on diagnostic entities. Can be switched back on.
- Delete old events by type (database view): the recorder has no purge by event type, and excluding a type only stops new rows. Events of a type are deleted in chunks on the recorder thread, together with event data nobody uses any more, after the safety chain. `state_changed` is never offered; types shown in the logbook are marked.
- `system_log` with `fire_event: true` writes every log entry as an event; this and many old `system_log_event` rows now show up as a recommendation.
- Usage now covers YAML helpers (statistics, history_stats and filter sensors from YAML or packages protect their source's history), literal mentions in all YAML files of the config folder (packages, templates, scenes) with file and line, statistics cards on dashboards, and templates that loop over a whole domain.
- Purges are waited for until the rows are really gone: `recorder.purge_entities` returns as soon as the purge is queued, and large purges queue themselves again in batches. Freed space, the analysis and the history no longer run ahead of the purge.
- The analysis keeps the newest row per statistic and an estimated size per statistic and per event type.
- New WebSocket commands `storage_manager/unused_statistics` and `storage_manager/statistics_on`; `preview` and `clean` accept `statistic_ids` and `event_types`, `clean` the targets `unused_statistics` and `events`.

## 0.7.0 – 2026-11-14
- What if: the Settings tab estimates for 3, 5, 7, 14 and 30 days (and the value typed in) how much state history another global retention frees or adds. Own retention per entity is respected; events and statistics are not included. Shown even when the retention is set in your own YAML.
- Sudden heavy writers: the analysis learns each entity's usual rows per day (moving average, once a day). An entity that writes at least ten times as much and at least every 30 seconds, or a new entity that writes every 5 seconds, shows up in the database health card and as a repair issue. "Mark as normal" takes the new rate as usual. Excluded entities and entities kept for an hour only are not flagged.
- Debug logging left on: loggers set to debug (logger configuration, "Enable debug logging", `logger.set_level`) appear as a recommendation in the overview with the integrations and, once noticeable, the size of the log file.
- New WebSocket commands `storage_manager/retention_whatif` and `storage_manager/ack_writers`.

## 0.6.1 – 2026-11-14
- New **Settings** tab with the rules by kind of sensor, the recorder settings and a link to the integration options. Both cards were collapsed at the bottom of the database view before. The recommendations link to the rules.
- On phones the rules stack (selection below the text) and the active tab scrolls into view.

## 0.6.0 – 2026-11-14
- New sensors can get their kind's rule automatically: a switch per kind under *Database → Rules by kind of sensor*. It covers only entities created after the switch was turned on. The rule is applied after the first analysis that recognises the sensor, with no minimum size and no immediate purge. Your own settings, dismissals and usage protection come first, and each entity is set up only once. Logged in the history as "Rules applied to new sensors".
- `storage_manager/kind_rules` accepts `auto: {kind: true|false}`.

## 0.5.0 – 2026-11-14
- "Biggest savings" in the overview includes the open retention recommendations with what they free. It replaces the "N entities = X % of the database" hint, which only showed size, not savings. The header shows the retention savings next to the safely reclaimable bytes. They are freed by the nightly purge; the file only shrinks after a repack.
- Rules by kind of sensor are configurable in the database view: for each kind (diagnostic values, time and date, power, energy meters, GPS trackers, presence and distance, attribute-only updates, large attributes, very frequent values) choose another tier or no recommendation. Each kind shows how many entities match, their history size and what the rule saves. Power and energy meters cannot be set to "don't record"; other entities with statistics keep 1 day instead.
- New WebSocket command `storage_manager/kind_rules`.

## 0.4.1 – 2026-11-14
- Figures update after a cleanup: the storage breakdown from the Supervisor (cached for an hour) is read again after every cleanup, not only after deleting backups or files. Repacking the database now counts too.
- After a repack the database is analysed again, so the size history, the effect chart and the sizes per entity show the smaller file.
- The history shows "Recorder settings changed" instead of a raw key, and lists what each cleanup covered.

## 0.4.0 – 2026-11-14
- Rules by kind of sensor: power (3 days), energy meters (7 days), GPS trackers (7 days), time and date sensors (don't record), presence and distance sensors (1 day). Long-term statistics are always kept.
- Rules are judged per integration: many small sensors of one kind count together, so for example hundreds of Powercalc sensors get a recommendation even if none would alone. Usage protection still applies per entity.
- Four or more recommendations of the same kind from one integration show up as one line in the inbox, with the list of entities.
- Sensors that report more than once a minute carry a hint how to throttle them at the source (ESPHome, Powercalc, Shelly, generic).
- docs/sensor-rules.md explains every rule with its sources.

## 0.3.2 – 2026-11-14
- Safety check sized realistically: the room for deleting follows what is deleted (three times its size, at least 512 MB, at most half of the data) instead of half the file. Room for a new backup is taken from the newest backup with the database; only without one the file size is used. The preview shows both parts.
- Purging outdated rows needs no backup: Home Assistant deletes them every night anyway. History of deleted entities, orphaned statistics and per-entity purges still get one.

## 0.3.1 – 2026-11-14
- SQLite builds without `dbstat` (seen on Home Assistant OS): sizes are no longer raw estimates but scaled to the bytes in use in the file. The panel says so, and the reason is kept for the diagnostics.
- Repack: when no method fits, the panel shows the data in the file, what an ordinary repack and the RAM variant need, and how much space to free or how much data to remove for it to fit.
- The panel content starts at the left like the tabs instead of being centred on wide screens.

## 0.3.0 – 2026-11-14
- Safety chain before anything is deleted from the database: free-space check, full SQLite integrity check (a clean result is reused for three days), and a verified backup of Home Assistant with the database (a backup with the database from the last six hours is reused). A damaged database stops every deletion and raises a repair issue. The cleanup log names the backup and the deleted entities. Option *Back up before deleting from the database* (on by default).
- Cleanups run in a safe order: backups, files and Docker images first, then the database.
- Repack with little free space: the plan is measured from the file's free pages. Incremental repack in small steps, an ordinary repack, or one with the temporary copy in RAM; an ordinary repack can switch the file to incremental mode for the future.
- Analysis in steps with short read transactions, progress and a stop button. Attribute rows shared by several entities are split between them; loose attribute rows are counted.
- New recommendation reason: entities whose rows mostly change only attributes. The detail sheet shows which attributes keep changing.
- Health checks: database (WAL size, growth, integrity, statistics issues) and backup protection (schedule, newest backup, failed attempt, offsite copy, size, encryption, database included, free space, locations, emergency kit, restore test).
- SQLite table sizes use dbstat's aggregate rows and are cached for a day; MariaDB sizes are labelled as estimates.
- Detection of Home Assistant's native per-entity recorder option.
- 133 tests.

## 0.2.0 – 2026-11-14
- Database view rebuilt around decisions: a recommendations inbox with reasons, savings, accept or dismiss, and accept-all.
- Usage protection: automations, scripts, UI helpers that read history, the energy dashboard and dashboard history cards. Conflicting settings are flagged.
- Top causes (80 % of the size), a grouping by integration with group suggestions, and the full list.
- Detail sheet: rows per day, largest attributes, usage, and the impact of each retention level.
- Effect chart of the database size with markers for changes.
- Recorder settings in the panel (retention, commit interval, auto purge, auto repack). Keys already set in YAML are locked.
- Exclude filters for domains, patterns and event types, plus cleanup of exclusions that match nothing.
- Count of outdated rows and a purge-now action.
- 90 tests.

## 0.1.2 – 2026-11-13
- Fix: SQLite index sizes are attributed to their table via `sqlite_master` (an index such as `ix_states_metadata_id` was counted for `states_meta`).
- Type-checked with `mypy --strict`; validation uses `probatio` (Home Assistant 2026.10+).
- CI rebuilt: separate HACS/Hassfest workflows, pinned tooling, 95 % line coverage per module, translation/version/link/private-data checks, CodeQL, Dependabot, tag- or button-triggered releases gated by the test suite.
- 67 tests, 99 % coverage.

## 0.1.1 – 2026-11-13
- Repair issues pass Home Assistant's translation validation (hassfest): fixable issues show their details in the fix flow.
- The fix flows show the free space and the number of pending exclusions.
- CI installs the frontend package so the tests run on GitHub.

## 0.1.0 – 2026-11-13
First release: panel (overview, database, backups, files), byte-based database analysis, per-entity retention tiers, recorder exclusions via packages, local backup rotation, file scanner, growth forecast, sensors, buttons, repair issues, actions, diagnostics and GUI Recorder import.

Tested on Home Assistant 2026.10.4 with SQLite. Not yet field-tested: the Supervisor breakdown on Home Assistant OS, MariaDB/PostgreSQL and backup rotation with real backups. Feedback is welcome.
