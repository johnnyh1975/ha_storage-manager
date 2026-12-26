# Examples

To copy into your own automations and dashboards.

The entity ids are those of an English installation.

## Automation: Tell me when something needs a look

```yaml
automation:
  - alias: Storage Manager needs a look
    triggers:
      - trigger: state
        entity_id: binary_sensor.storage_manager_problem
        to: "on"
        for: "00:30:00"
    actions:
      - action: notify.notify
        data:
          message: >-
            Storage Manager: {{ state_attr('binary_sensor.storage_manager_problem', 'problems') | join(', ') }}
```

## Automation: Run the nightly maintenance later

To run it later than 04:37, switch the option **Nightly maintenance at 04:37** off and use:

```yaml
automation:
  - alias: Storage Manager at night
    triggers:
      - trigger: time
        at: "05:30:00"
    actions:
      - action: storage_manager.run_nightly
```

## Dashboard: A storage card

Made of Home Assistant's own cards, nothing to install. Paste it as a manual card (**Edit dashboard > Add card > Manual**):

```yaml
type: vertical-stack
cards:
  - type: grid
    columns: 2
    square: false
    cards:
      - type: gauge
        entity: sensor.storage_manager_disk_used
        name: Disk used
        needle: true
        severity:
          green: 0
          yellow: 75
          red: 90
      - type: tile
        entity: binary_sensor.storage_manager_problem
        name: Needs a look
      - type: tile
        entity: sensor.storage_manager_free_disk_space
      - type: tile
        entity: sensor.storage_manager_days_until_full
      - type: tile
        entity: sensor.storage_manager_database_size
      - type: tile
        entity: sensor.storage_manager_local_backups
      - type: tile
        entity: sensor.storage_manager_reclaimable
      - type: tile
        entity: sensor.storage_manager_open_recommendations
  - type: statistics-graph
    title: Database
    entities:
      - sensor.storage_manager_database_size
    days_to_show: 30
    period: day
    stat_types:
      - mean
    chart_type: line
  - type: statistics-graph
    title: Local backups
    entities:
      - sensor.storage_manager_local_backups
    days_to_show: 30
    period: day
    stat_types:
      - mean
    chart_type: line
```

Every user sees it (see [Permissions](entities.md#permissions)). The buttons are left out on purpose: they work for administrators only. The two statistics graphs (one each, so each keeps its own unit) also tell Storage Manager that these sensors' long-term statistics are in use.

## Dashboard: A card for everyone in the household

Everyone else in the household gets what they need from the sensors on an ordinary dashboard:

```yaml
type: entities
title: Storage
entities:
  - entity: binary_sensor.storage_manager_problem
    name: Needs a look
  - entity: sensor.storage_manager_free_disk_space
  - entity: sensor.storage_manager_days_until_full
  - entity: sensor.storage_manager_open_recommendations
```
