# Recommendations by kind of sensor

Storage Manager recommends a shorter history per entity. It also recognizes common kinds of sensors and judges them **per integration**: 500 small power sensors are worth a recommendation together even if none of them is on its own. Usage protection still applies to every single entity (energy dashboard, history cards, helpers that read history).

## Principles

- **Shorten, don't exclude, when there are statistics.** Sensors with a `state_class` keep hourly long-term statistics forever; the energy dashboard and statistics cards use those. A shorter history keeps them, excluding an entity from the recorder removes them. ([History docs](https://www.home-assistant.io/integrations/history/), [community guide](https://community.home-assistant.io/t/how-to-keep-your-recorder-database-size-under-control/295795?page=9))
- **Rows times changing attributes is what costs space.** Unchanged attributes are stored once; a value and attributes that both change often grow the database fast. ([Sensor entity docs](https://developers.home-assistant.io/docs/core/entity/sensor))
- **Throttling at the source beats any retention.** ESPHome can send an average every minute (`throttle_average`) or periodic values plus large changes (`or: throttle + delta`); the recorder itself cannot filter values. ([example 1](https://community.home-assistant.io/t/esp-sensor-data-update/997508), [example 2](https://community.home-assistant.io/t/how-to-esphome-time-of-flight-sensor-reporting-every-5s-and-i-want-to-eliminate-small-variations-in-the-reported-value-yet-respond-to-a-large-change-on-next-update/598987), [recorder](https://community.home-assistant.io/t/reduce-recorded-amount-of-data-of-shelly-devices/994711))
- **Home Assistant already leaves out some attributes**: sun position, release notes of updates, the play position of media players, access tokens of cameras and images (checked in the 2026.10 source). Weather entities no longer carry the forecast in their state. No rule is needed for these.

## How the kinds relate to the other rules

These settings steer the recommendations. To keep all sensors of a kind longer, use **Rules > Keep longer or shorter**.

There are four ways to set how long history stays, and the most exact one wins for each entity:

1. the entity's own retention or *Don't record* (from a recommendation, the entity list, the database map or the detail sheet), or *Standard, even against rules*, which keeps one entity out of every device and integration rule,
2. a rule for its **device**,
3. a rule for its **room**, its **kind of sensor** or its **integration**, whichever is the longest (all under **Rules > Keep longer or shorter**, devices and integrations also on the database map; they also reach entities added later),
4. the global standard of the recorder.

The kinds of sensor below feed the first: they produce recommendations per entity and, if you switch it on, set up new sensors of a kind automatically.

Usage protection is not the same on every level:

- Recommendations and the automatic setup never go below what a dashboard, a history helper (statistics, history stats, filter), the Energy dashboard or a program outside Home Assistant (AppDaemon, Node-RED, NetDaemon, pyscript, or an installed app whose settings name the entity) needs. Which programs are read, and which are only named, is under [How it works](how-it-works.md#programs-outside-home-assistant) and [Known limitations](limitations.md#usage-detection).
- An entity's own retention: in the panel a tier is offered locked when it is shorter than what a dashboard shows, or shorter than the standard while a history helper or a program outside Home Assistant reads the history; one set before is flagged. An automation locks nothing, because it usually reads only the current value. The action `storage_manager.set_retention` does what you tell it.
- A device or integration rule leaves an entity that something reads for longer at the standard, and also every entity whose use cannot be read. The panel names them.
- Longer than the standard is possible for entities, devices, rooms, kinds of sensor and integrations, for any number of days up to 3650. Rooms and kinds of sensor can only be kept longer.
- The global standard is Home Assistant's own setting and applies to everything. **Rules > How long things stay** shows the standard and everything that differs from it on one ladder, and an entity's sheet says where its time comes from.

## Rules

Every kind can be set to another tier or switched off under **Rules > All settings > Recommendations by kind of sensor**. The rules only change the recommendations; nothing is applied until it is planned under **Rules > Recommendations** and applied. Power and energy meters cannot be set to "don't record" because that would drop their statistics; for other kinds, entities with statistics keep 1 day instead.

Each kind has a switch *Set up new sensors of this kind automatically*. It applies only to entities created in the entity registry after the switch was turned on:

- The rule is applied after the first analysis that recognizes the sensor (the analysis runs daily). Some kinds depend on how often a sensor reports, which is only known after it has reported for a while.
- No minimum size applies, and nothing is purged right away; the nightly maintenance does that (with it switched off, only your own call of `storage_manager.run_nightly`).
- The user's own settings and dismissals, rules for a device or an integration, use in history-reading helpers, dashboards and the energy dashboard come first, exactly as for recommendations.
- Each entity is set up automatically only once and can be changed freely afterwards. "Don't record" needs the package file and takes effect after a restart.
- Entities without a registry entry (YAML entities without `unique_id`) have no creation date and are never set up automatically.


| Kind | Recognized by | Recommendation | Why |
|---|---|---|---|
| Diagnostic values | entity category *diagnostic*, device class *signal strength* or *timestamp*, RSSI, SSID, IP, uptime, firmware … | don't record; 1 day with statistics | history practically never used |
| Time and date | `time_date`, `worldclock`, template sensors named `time`, `date` … | don't record; 1 day with statistics | change every minute, no value in history |
| Power | device class *power*, state class *measurement*, more often than every 15 min | 3 days | statistics stay; often hundreds of sensors (Powercalc, plugs, inverters) |
| Energy meters | device class *energy*, state class *total*/*total_increasing*, more often than every 15 min | 7 days | the energy dashboard uses only long-term statistics |
| GPS trackers | `device_tracker` with `source_type: gps`, 48 rows a day or more | 7 days | every position stores coordinates; a map card with `hours_to_show` protects more |
| Presence and distance | device class *distance* or names like `moving_target`, more than once a minute | 1 day | mmWave sensors can report many times a second |
| Attribute-only updates | ≥ 80 % of rows change only attributes, at least 48 rows a day | 1 day; 3 days with statistics | see the detail sheet for the attribute that keeps changing |
| Large attributes | ≥ 60 % of the space is attributes | 1 day; 3 days with statistics | |
| Very frequent values | more often than every 5 minutes | 3 days | |

Router-based device trackers have no rule: their attributes (IP, MAC, host name) rarely change, so they are cheap unless an integration adds a changing attribute – which the attribute-only rule catches ([example](https://community.home-assistant.io/t/huawei-lte-integration-is-filling-up-db/199110)).

## Hints at the source

For sensors that report more than once a minute the recommendation carries a hint:

- **ESPHome**: `throttle_average` or `or: throttle + delta` filters.
- **Powercalc**: power sensors write only on change; energy sensors also every 10 minutes and groups are throttled – all adjustable (`energy_update_interval`, `group_power_update_interval`, …). ([Powercalc docs](https://docs.powercalc.nl/configuration/global-configuration/))
- **Shelly**: reporting interval and power threshold in the device's web interface.
- Other integrations: a longer polling or reporting interval, where the integration offers one.
