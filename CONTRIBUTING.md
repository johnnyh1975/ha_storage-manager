# Contributing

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

The panel lives in `frontend/src` (Lit, bundled with esbuild): `storage-manager-panel.js` holds the frame, the status line and the activity; each page is a section of its own (`overview-section.js`, `cleanup-section.js`, `database-section.js`, `rules-section.js`, `backups-section.js`, with the health checks in `health-section.js`); the dialog, detail sheet, filters, folder explorer and time window are in `components/`. The browser tests run the panel against recorded answers (`frontend/test/harness.mjs`), with axe on every page in the light and dark theme. The built file is committed so installs need no build step.

## Documentation

The README starts for people who see Storage Manager for the first time: why, the five pages of the panel (one question each, the picture before the text), and what keeps their data safe. New functions get a line under the page they belong to.

From there on it is a reference in the [structure of a Home Assistant integration page](https://developers.home-assistant.io/docs/documenting/integration-docs-examples) and the [style guide](https://developers.home-assistant.io/docs/documenting/general-style-guide): prerequisites, configuration, functionality, actions, examples, data updates, known limitations, troubleshooting, and removal. Details that would make it long go into a page under `docs/`. The README uses absolute links only, because the Marketplace and HACS show it outside GitHub.

## Releases

Releases are made by the maintainer through **Actions > Release**.

## Translations

The panel carries English and German itself and loads the other languages as small files of their own, only the one your profile uses. Corrections from native speakers are welcome: the panel texts are in `frontend/src/i18n.js` (English and German) and `frontend/src/lang/`, the integration's in `strings.json` and `translations/`. `scripts/check_translations.py` checks that every language has every key and placeholder.
