# Entities, repairs, events, and permissions

What Storage Manager adds to Home Assistant besides its [panel](panel.md). For automations see also [Actions](actions.md) and [Examples](examples.md).

## Sensors

- **Free disk space**: the free space on the disk.
- **Disk used**: the used share in percent.
- **Days until full**: when the disk is full at today's growth.
- **Growth per day**: how much the used space grows in a day.
- **Database size**: the size of the recorder's database.
- **Local backups**: the size of the backups on this device.
- **Reclaimable**: what can be freed.
- **Open recommendations**: their number, with their ids as an attribute.
- **Freed in total**: what Storage Manager has freed so far. It goes down again after an Undo.
- **Last small backup**: the time of the last one, with its size and the last failure as the attributes `size_bytes` and `failed_at`. It appears once small backups are switched on.

## Binary sensors

- **Problem** (`binary_sensor.storage_manager_problem`): on while the disk is below the warning threshold, the backup protection is red, the database is damaged, the small backups failed three times in a row, or InfluxDB has trouble. The attribute `problems` says which:

  | Value | Meaning |
  |---|---|
  | `low_space` | The disk is below the warning threshold. |
  | `backups` | The backup protection is red. |
  | `database_damaged` | The last check found damage in the database. |
  | `small_backups` | The small backups failed three times in a row. |
  | `influxdb` | InfluxDB has not answered for an hour, or the copy of the long-term statistics has not worked for a day. |
  | `influxdb_archive` | Archived history could not be confirmed in InfluxDB for a day, or Home Assistant deletes a value soon that InfluxDB does not have. |
  | `influxdb_refused` | InfluxDB does not take the values of at least one entity. **Database > Long-term data** names it. |

A sensor changing never starts a deletion: the sensors are there to notify you. For a message on your phone without an automation of your own, choose it under **Send notifications to** in the options.

## Buttons

- **Safe cleanup**: the same files as the `cleanup` action without targets and, with the rotation on, local backup copies, without a preview.
- **Analyze database**: runs the database analysis.
- **Make database file smaller**: gives free space inside the file back to the disk (deletes nothing).

## Repair issues

Storage Manager creates a repair issue for:

- low space and a disk that will be full soon (each with a fix flow that runs the safe cleanup),
- a damaged database,
- a nightly purge of Home Assistant that does not get through,
- sudden heavy writers,
- far fewer entities in use than before (rules wait),
- a rule about to shorten older history it has not reached before,
- a longer time that no longer applies to an entity, for example because its device left the room: its older history goes after a day at the earliest,
- a needed restart,
- a recorder package file that was edited by hand (see [Troubleshooting](troubleshooting.md#message-the-recorder-package-file-was-edited)),
- missing packages,
- recorder settings of Storage Manager that Home Assistant does not use,
- old long-term statistics that wait for your yes,
- a copy to InfluxDB that has not worked for a day,
- archived history InfluxDB has not confirmed for a day,
- a recorder schema Storage Manager does not know,
- entities that went down after dead entities were disabled,
- after an update from 1.x with the rotation on, the nightly thinning waiting for your yes.

## Events

When the nightly maintenance is done, Storage Manager fires the event `storage_manager_nightly_run` with this data:

- `trigger`: `schedule` or `action`.
- `entities`: entities purged to their retention.
- `archived`: archived entities shortened in Home Assistant after InfluxDB had confirmed their values.
- `statistics_rows`: long-term statistics rows deleted by age.
- `event_rows`: events deleted by the retention per event type.
- `backups_bytes`: local backup copies thinned out, when the rotation is on.
- `seconds`: how long it took.
- `errors`: empty when every step worked.
- `interrupted`: `true` when a reload cut the run short.

## Permissions

Storage Manager is for administrators only, on purpose:

- It deletes history and backups, disables entities, changes the recorder settings, writes a package file, and restarts Home Assistant. Only administrators may do that elsewhere in Home Assistant too.
- Even looking would show too much: file names in `/media` and `/share`, backups and where they are kept, and which automations and YAML files use which entity.

| | Administrators | Other users |
|---|---|---|
| Panel | yes | not in the sidebar, and not loaded through its address |
| Its commands, reading and writing | yes | refused |
| Actions (`cleanup`, `set_retention`, `run_nightly`, `analyze_database`, `create_backup`, `send_test_notification`) and buttons | yes | refused |
| Repair issues | yes | not shown (Home Assistant shows them to administrators only) |
| Sensors | yes | yes, like every entity |

Home Assistant has no permissions per entity, so every user can see the sensors. They hold numbers and the ids of the open recommendations, no names, paths, or file contents. A test checks that the panel and every command refuse a user without admin rights.

Automations may still call the actions: they run without a user, as Home Assistant's own administrator-only actions do.

An example card for everyone else in the household is under [Examples](examples.md).
