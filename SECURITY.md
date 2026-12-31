# Security policy

Storage Manager deletes data: history, statistics, backups and files. A flaw that makes it delete the wrong thing, or lets someone other than an administrator start a deletion, is a security problem, as is anything that exposes data or runs code it should not.

## Reporting a vulnerability

Please report it privately, not as an issue:

- **[Report a vulnerability](https://github.com/johnnyh1975/ha_storage-manager/security/advisories/new)** (GitHub private vulnerability reporting).

Say what you found, the version, and how to reproduce it if you can. You will get an answer within 7 days. Once a fix is released, the advisory is published with credit to you, unless you prefer otherwise.

## Supported versions

Only the newest release gets fixes. Update before reporting, if you can.

## What Storage Manager talks to

Your Home Assistant installation, and the InfluxDB and the Grafana you set up, if any:

- **Home Assistant** itself, through its own interfaces (registries, recorder, backup and repair functions).
- **The Supervisor**, on Home Assistant OS and Supervised installations, for disk usage, the sizes and settings of installed apps (add-ons) and the Docker clean-up, and to install and start the InfluxDB or the Grafana app when you ask for it in the panel. The settings are read to see which entities an app names. They can hold passwords: only the ids of known entities are kept, in memory; nothing else is stored, shown or logged.
- **The recorder's database**, through the recorder's own connection: the SQLite file, or your MariaDB, MySQL or PostgreSQL server.
- **Your InfluxDB**, only when it is set up in Home Assistant or you set it up from the panel. It can run in your home or on the internet; the address is the one set in Home Assistant. No address on the internet is built in.
  - *What goes there*: the copied long-term statistics and the history you archive or that InfluxDB missed. Every night, and with *Check now*, the present state of an entity whose values did not arrive is sent once more, to learn why InfluxDB refuses it. Storage Manager also deletes values there past the times you set.
  - *Sign-in*: the one of Home Assistant's InfluxDB integration, sent only to the address set there. Redirects are not followed, and the certificate is checked unless that integration is told not to. With `http://` the sign-in travels unencrypted, as it does for Home Assistant itself.
  - *Not kept*: the administrator's password or token you enter for the setup is used once and not stored by Storage Manager. With InfluxDB 3, Home Assistant's integration stores the token you entered. None of this appears in the log, the diagnostics or a settings file. When Grafana is set up in the same go, the administrator's sign-in stays in memory until that is done, for an hour at most. Before Home Assistant 2026.3 the page shows administrators the lines for `configuration.yaml`, with the password or token made for Home Assistant; they stay in memory until Home Assistant restarts.
- **Your Grafana**, only after you set it up from the panel: the Grafana app or the address you enter.
  - *What it does there*: it creates a data source for your InfluxDB, one dashboard and a service account, and reads your other dashboards to see which entities they show. It changes none of them, also where one has the same title.
  - *What Grafana gets*: an access to your InfluxDB that can only read, where one can be created. Otherwise it gets the one of Home Assistant, with which it could also write and delete; the panel says so.
  - *Sign-in*: the one you enter is used once. What is kept, in Home Assistant's `.storage` folder, is the token of that service account, with the role Editor. The Grafana app is signed in to with its documented standard sign-in, from inside Home Assistant, only once you press the button that sets it up. The token stays valid when you remove the dashboard, until you delete it in Grafana under service accounts.
- **Your home network**, to find an InfluxDB or a Grafana. When the Database page or an entity's sheet is opened and none is set up, only the Grafana app, this computer, the names `influxdb`, `influxdb.local`, `grafana` and `grafana.local`, and for Grafana the machine of your InfluxDB are asked whether one answers there. A name or machine with an address outside a private network is not asked. *Search the network* tries the 254 addresses around Home Assistant, only in private networks, and only when an administrator presses it. No sign-in is sent, and nothing found is stored.

It sends no telemetry and loads nothing from the internet; the panel and its language files come from your Home Assistant. When Storage Manager creates a safety backup before deleting, it asks Home Assistant's backup function to do so, and that backup goes to the backup locations you configured, which may be a cloud service.

## Verifying a release

Each release ZIP carries a build provenance attestation. With the GitHub CLI:

```bash
gh attestation verify storage_manager.zip -R johnnyh1975/ha_storage-manager
```

It confirms that the file was built by this repository's release workflow, from the tagged commit.
