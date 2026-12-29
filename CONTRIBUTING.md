# Contributing

[![Validate](https://github.com/johnnyh1975/ha_storage-manager/actions/workflows/validate.yml/badge.svg)](https://github.com/johnnyh1975/ha_storage-manager/actions/workflows/validate.yml)
[![Hassfest](https://github.com/johnnyh1975/ha_storage-manager/actions/workflows/hassfest.yml/badge.svg)](https://github.com/johnnyh1975/ha_storage-manager/actions/workflows/hassfest.yml)
[![HACS validation](https://github.com/johnnyh1975/ha_storage-manager/actions/workflows/hacs.yml/badge.svg)](https://github.com/johnnyh1975/ha_storage-manager/actions/workflows/hacs.yml)

Rules for contributions are in [AGENTS.md](AGENTS.md). Please report a vulnerability privately, see [SECURITY.md](SECURITY.md).

## Set up and test

```bash
# Python 3.14
pip install -r requirements_test.txt
bash scripts/check_all.sh   # ruff, mypy --strict, translations, versions and links,
                            # private data, tests with 95 % coverage per module,
                            # panel build, panel unit and browser tests (needs Chrome)

# the same tests on MariaDB or PostgreSQL (drivers: requirements_engines.txt)
python -m pytest tests -n auto --dburl="postgresql://user@localhost/sm_test" --drop-existing-db
# load tests on a generated database (see docs/load-tests.md)
python -m pytest tests/load -s --load-rows=2000000
```

## Where things are

The coordinator (`coordinator.py`) gathers data and hands out work; each function is a service module of its own that uses only the coordinator's public methods (the list is in AGENTS.md). Tests live in the file of the module they test, `tests/test_<module>.py`, with shared helpers in `tests/helpers.py`; `tests/test_interface.py` pins the WebSocket commands, actions and overview keys (after a deliberate change: `UPDATE_INTERFACE=1 pytest tests/test_interface.py`).

The panel lives in `frontend/src` (Lit, bundled with esbuild): `storage-manager-panel.js` holds the frame and the status line; each page is a section of its own (`overview-section.js`, `cleanup-section.js`, `database-section.js`, `rules-section.js`, `backups-section.js`, `activity-section.js`, with the health checks in `health-section.js` and the database health in `db-health.js`); the parts every dialog that deletes shares are in `delete-preview.js`; the dialog, detail sheet, filters, folder explorer and time window are in `components/`. The browser tests run the panel against recorded answers (`frontend/test/harness.mjs`), with axe on every page in the light and dark theme. The built file is committed so installs need no build step.

## Documentation

The README is a start page and stays short, about 700 words: the five pages of the panel with one question and one picture each, what keeps the data safe, installation, first steps, and a table that leads to the pages under `docs/`. A new function gets a line there only when it changes one of these; its details go into the page for its topic.

The pages under `docs/` follow the [structure of a Home Assistant integration page](https://developers.home-assistant.io/docs/documenting/integration-docs-examples) and the [style guide](https://developers.home-assistant.io/docs/documenting/general-style-guide), one topic per page: options, entities, actions, examples, known limitations, troubleshooting, and removing. Write short lists, steps, or tables instead of long paragraphs.

The README uses absolute links only, because the Marketplace and HACS show it outside GitHub.

## Releases

Releases are made by the maintainer through **Actions > Release**.

## Translations

The panel carries English and German itself and loads the other languages as small files of their own, only the one your profile uses. Corrections from native speakers are welcome: the panel texts are in `frontend/src/i18n.js` (English and German) and `frontend/src/lang/`, the integration's in `strings.json` and `translations/`. `scripts/check_translations.py` checks that every language has every key and placeholder.
