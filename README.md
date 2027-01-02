# Storage Manager for Home Assistant

[![Version](https://img.shields.io/badge/version-2.3.0b2-blue.svg)](https://github.com/johnnyh1975/ha_storage-manager/releases)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2025.12%2B-blue.svg)](https://www.home-assistant.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://github.com/johnnyh1975/ha_storage-manager/blob/main/LICENSE)
[![Downloads](https://img.shields.io/github/downloads/johnnyh1975/ha_storage-manager/total?label=downloads)](https://github.com/johnnyh1975/ha_storage-manager/releases)

**See what fills the disk of your Home Assistant, and free space without guesswork.** Made for people who are not database experts.

![Storage Manager overview: what can be freed, the disk, a forecast of when it is full, and the latest actions (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/overview.png)

[Install](#installation) · [First steps](#first-steps) · [Documentation](#documentation) · [Compared with other tools](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/comparison.md) · [Forum](https://community.home-assistant.io/t/ha-storage-manager-keep-your-storage-under-control/1036177)

## Five pages, five questions

| Page | Your question | What you get |
|---|---|---|
| **Overview** | How full is it? | The disk as one bar, a forecast, and what can go |
| **Cleanup** | What can go? | One selection, one preview, one button |
| **Database** | What fills it? | A map in bytes, down to the single entity |
| **Rules** | What applies for good? | How long each entity, device, or room keeps its history |
| **Backups** | Do they protect me? | A verdict, and the next step for every finding |

### Cleanup

Choose what goes. You see what comes back and what is gone for good before you confirm.

![Cleanup: steps grouped by whether they come back, with the free space before and after (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/readme-cleanup.png)

### Database

Select an area on the map to see which devices and entities take the space.

![The database as a map by integration (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/database.png)

### Rules

Keep a sensor or a whole room for 2 years and another sensor for a day, without YAML.

![Rules: how long things stay, as a ladder (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/readme-rules.png)

### Backups

See whether your backups would save you, also when another tool makes them.

![Backups: the verdict and your backup plan (example data)](https://raw.githubusercontent.com/johnnyh1975/ha_storage-manager/main/docs/images/readme-backups.png)

### And also

- **A warning before the disk is full**, as a message on your phone if you like.
- **After a device swap**, the new sensor takes over the old long-term statistics, so the Energy dashboard keeps its years.
- **After database damage**, the hourly statistics can be brought back from the damaged copy, a backup, the copy in InfluxDB or another old database file. Values of a replaced or renamed entity go to the successor you choose.
- **Wrong meter jumps**, after a meter reported 0 for a moment, are found and corrected on your yes, the cost along with them.
- **Small backups in between**, every 1 to 12 hours.
- **Dead entities, caches, and old logs** found and cleaned up.
- **InfluxDB**, new or one you already have: [long-term statistics copied there](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/how-it-works.md#long-term-data-in-influxdb), old history archived, and a view of what is sent and how long it stays. Charts of all years come from [Grafana](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/how-it-works.md#charts-with-grafana).
- **Your rules and settings** [brought back or taken to another Home Assistant](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/panel.md#save-and-transfer-settings).
- **For automations**: [sensors and events](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/entities.md), [actions](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/actions.md), and a [dashboard card to copy](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/examples.md).
- **Eight languages**, light and dark, on a phone too.

More pictures and every function: [The panel, page by page](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/panel.md).

## Safe by design

- **Preview first.** Nothing you start in the panel is deleted before you confirm it.
- **Undo for up to 14 days** for most of what goes from the database. Deleted files and backups are gone for good.
- **Used history is protected**: dashboards, helpers that read history, the Energy dashboard, and programs such as AppDaemon are checked first.
- **Your `configuration.yaml` is never changed.** No cloud, no telemetry.

The exceptions are listed under [Data safety and Undo](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/data-safety.md).

## Installation

You need Home Assistant **2025.12** or newer and an administrator account. All installation types and recorder databases work, with [small differences](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/limitations.md#installations-and-databases).

1. Add the repository and install **Storage Manager**.

   - Home Assistant 2026.11 and newer, in the Marketplace:

     [![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=johnnyh1975&repository=ha_storage-manager&category=integration)

   - Older versions, in HACS:

     [![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=johnnyh1975&repository=ha_storage-manager&category=integration)

2. Restart Home Assistant.
3. Add the integration. There is nothing to fill in.

   [![Open your Home Assistant instance and start setting up Storage Manager.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=storage_manager)

If a button does not work, see [Installing without the buttons](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/installing.md).

### First steps

1. **Open Storage Manager** in the sidebar. The first analysis starts by itself and only reads.
2. **Free space** on **Cleanup**: select, preview, confirm.
3. **Keep it small** on **Rules**: accept the recommendations you agree with, then select **Apply**. This deletes the older history, after a preview.
4. **Check your backups** on **Backups**.

After that it runs by itself and tells you before the disk is full.

## Documentation

| I want to | Page |
|---|---|
| know what a page or button does | [The panel, page by page](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/panel.md) |
| know what is deleted and what comes back | [Data safety and Undo](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/data-safety.md) |
| change a setting | [Options](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/configuration.md) |
| build an automation or a dashboard card | [Examples](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/examples.md), [Actions](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/actions.md), [Entities and events](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/entities.md) |
| solve a problem | [Troubleshooting](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/troubleshooting.md), [Known limitations](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/limitations.md) |
| switch from another tool | [Coming from another tool](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/coming-from-other-tools.md) |
| understand how it works | [How it works](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/how-it-works.md), [Recommendations by kind of sensor](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/sensor-rules.md) |

## Upgrading and removing

<a id="upgrading-from-1x"></a><a id="upgrading-from-20"></a>

- **Upgrading** from any earlier version keeps your rules and settings. See [Upgrading and going back](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/upgrading.md).
- **Before you go back** to [2.1](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/upgrading.md#going-back-to-21) or [2.0](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/upgrading.md#going-back-to-20), follow the steps there. Otherwise archived history or history kept longer can be deleted the next night.
- **Before you remove it**, read [Removing Storage Manager](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/removing.md): it says what stays.

## Help and contributing

- **Questions and ideas**: [community forum](https://community.home-assistant.io/t/ha-storage-manager-keep-your-storage-under-control/1036177)
- **Bugs and requests**: [GitHub issues](https://github.com/johnnyh1975/ha_storage-manager/issues)
- **Security**: [report privately](https://github.com/johnnyh1975/ha_storage-manager/security/advisories/new), see [SECURITY.md](https://github.com/johnnyh1975/ha_storage-manager/blob/main/SECURITY.md)
- **Code and translations**: [CONTRIBUTING.md](https://github.com/johnnyh1975/ha_storage-manager/blob/main/CONTRIBUTING.md)
- **What is new and planned**: [changelog](https://github.com/johnnyh1975/ha_storage-manager/blob/main/CHANGELOG.md), [feature status](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/feature-status.md)

[MIT license](https://github.com/johnnyh1975/ha_storage-manager/blob/main/LICENSE) · [Credits](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/credits.md)
