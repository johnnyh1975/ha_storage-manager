# Installing without the buttons

The buttons in the [README](../README.md#installation) do the same as these steps.

## Marketplace (Home Assistant 2026.11 and newer)

1. Open **Settings > Marketplace > Add from link**, paste `https://github.com/johnnyh1975/ha_storage-manager` and choose **Integration**. The first time, the Marketplace asks you to connect GitHub.
2. Select **Install**, then **Restart Home Assistant**.
3. Add the integration ([see below](#add-the-integration)).

## HACS (Home Assistant 2025.12 to 2026.10)

1. Search for **Storage Manager** in HACS.
2. Download **Storage Manager** and restart Home Assistant.
3. Add the integration ([see below](#add-the-integration)).

## Manual

Copy `custom_components/storage_manager` from the [latest release](https://github.com/johnnyh1975/ha_storage-manager/releases/latest) into `config/custom_components/` and restart Home Assistant. Then add the integration ([see below](#add-the-integration)).

## Add the integration

Go to **Settings > Devices & services > Add integration > Storage Manager**. There is nothing to fill in.

Storage Manager needs Home Assistant 2025.12 or newer (2.0 needed 2026.10).
