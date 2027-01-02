# Contributing

[![Validate](https://github.com/johnnyh1975/ha_storage-manager/actions/workflows/validate.yml/badge.svg)](https://github.com/johnnyh1975/ha_storage-manager/actions/workflows/validate.yml)
[![Hassfest](https://github.com/johnnyh1975/ha_storage-manager/actions/workflows/hassfest.yml/badge.svg)](https://github.com/johnnyh1975/ha_storage-manager/actions/workflows/hassfest.yml)
[![HACS validation](https://github.com/johnnyh1975/ha_storage-manager/actions/workflows/hacs.yml/badge.svg)](https://github.com/johnnyh1975/ha_storage-manager/actions/workflows/hacs.yml)

The [standards](#standards) for architecture, code and tests, and the panel are below; the working rules are in [AGENTS.md](AGENTS.md). Please report a vulnerability privately, see [SECURITY.md](SECURITY.md).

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
# several simulated weeks, hour by hour (same page)
python -m pytest tests/load/test_long_run.py -s --simulated-days=42
```

## Standards

Three standards of equal weight. Architecture rules 1 and 3 to 6 and rule 6 for code and tests hold for all code, without exception. The others hold for everything new; existing code follows step by step, when it is changed anyway. The working rules on top of them (private data, translations, workflows, supported versions) are in [AGENTS.md](AGENTS.md).

### Architecture

1. **Services stay services.** The coordinator gathers data and hands out work; everything else is a service module of its own (`cleanup.py`, `retention.py`, `influx.py` and so on) that uses only the coordinator's public methods; `scripts/check_consistency.py` refuses `self._c._private` in every module. New functions go into a module of their own, not into the coordinator. WebSocket commands, actions and other services call the service itself (`coordinator.findings.orphans()`), and the services need each other in one direction only: `scripts/check_direction.py` refuses a circle between them and a method of the coordinator that only passes a call on. `tests/test_interface.py` checks the outside interface against `tests/interface.json`.
2. **Figures live in the backend.** Every calculation is made there; the panel shows the result and does not repeat the formula. It may format, sort, and add up what is selected.
3. **Preview first.** Every destructive action has a dry run (`async_preview` / `dry_run`) and a confirmation in the panel or repair flow. Backups: the only copy of a backup is never deleted while `require_offsite` is on; the small backups in between, switched on separately, keep a number of their own per location and go only after a new one is stored there complete. The action `create_backup` deletes only with `keep`, by the same rule, and only backups of its own `series`.
4. **Only catalogued paths.** Files are deleted only through `files.HOG_DEFINITIONS`, inside the config directory, never through symlinks. New categories need a test that proves paths outside are untouched.
5. **Every engine.** Own SQL must run on SQLite, MariaDB and PostgreSQL (CI runs the suite on all three; locally with `--dburl`). Behaviour that exists only on SQLite is tested with `@pytest.mark.sqlite_only`. A new table or column in own SQL goes into `database.SCHEMA_NEEDS`.
6. **No private Home Assistant APIs without a fallback.** If an internal (e.g. `recorder.tasks.SynchronizeTask`) is unavoidable, guard the import and keep working without it.

### Code and tests

1. **One calculation, one place.** A figure is worked out by one function, and everything that needs it calls that function.
2. **Zero, missing and unknown stay apart.** Unknown is `None`, and the panel and the sensors say so; it never turns into 0 on the way. Check every `x or 0` and `if value:` for this.
3. **New data has a type.** What comes in from outside or passes between modules becomes a dataclass or `TypedDict` where it enters, not a `dict[str, Any]`: there `mypy` cannot find a misspelled key. What stays open on purpose: the raw answers of InfluxDB and Grafana, the YAML of the user, rows of the database, values of the recorder settings, and the details of an activity entry, which differ by action.
4. **Tested to the end.** Every value people see has a test from its source to where it is shown: the state of the entity or the text in the panel. For the panel that is a chain of two: a backend test up to the WebSocket answer, and a panel test that starts from a recorded answer.
5. **Real data, own expectations.** Test data is recorded from a real system and cleaned of anything private, or built after its documentation. The expected value comes from there or is worked out by hand, never copied from a run of the code. The exception is `tests/interface.json`: it lists names, not figures.
6. **Every fix comes with a test that fails without it.** Run it once without the fix to see that. Tests live in the file of the module they test (`tests/test_<module>.py`); helpers several files use are in `tests/helpers.py`. Run `bash scripts/check_all.sh`; every module needs 95 % line coverage.
7. **Keep fixes and refactoring separate.** A pull request either corrects behaviour or reorganises code. When a fix needs refactoring first, that is a pull request of its own. Adding types to the lines a fix changes, or replacing copies of a wrong formula with one function, is part of the fix.
8. **Small pull requests.** Aim for at most about 500 new lines in the backend, without tests. One that has to be larger gets a second, independent review.
9. **Short functions.** At most 15 ways through a function; `scripts/check_complexity.py` refuses more. The older ones above that are listed there with their number, and the list only gets shorter: split one before you add to it.

### Panel (UX)

**Pages**

1. **One main action per page**, at the top.
2. **Every number leads somewhere**: selecting it opens what can be done about it. Each check has the action that fits it; a failed backup leads to its error, not to a general page.
3. **Pictures before tables**: a bar for before and after, a timeline for points in time, large numbers for what matters most.
4. **A device is a level of its own**, between the integration and its entities.
5. **One name per thing**, the same on every page, in dialogs, repairs and the documentation.

**Short and visual**

6. **Say what it is for.** One short text at the top of an area says what it is for and what a click does, so that it needs no prior knowledge.
7. **Then short lines** of icon, term and number. No long explanations.
8. **Details are folded**, and open by themselves only when something is wrong.

**Deleting**

9. **One dialog for everything that deletes.** It says in large numbers at the top what goes *for good* and what can be *undone for 14 days*, the first in red, the second in blue. What goes for good stands first, needs a tick, and is visible on a phone without scrolling.
10. **Safety is visible**: the preview, the state of the backups, and Undo. The message at the end leads to Undo in the activity. Automatic deletions appear in the activity too.
11. **Locked means locked on every page.** A damaged database locks deleting from the database and deleting backups; the way to repair it is under *Database → Health*. In an emergency (the disk is nearly full) the database steps wait. Files and caches can go in both cases.
12. **Nothing is preselected** while the state of the backups is yellow or red. No backup is called safe to delete without another copy that can be reached.
13. **Long runs** say that the page can be left, and show their state again on return.
14. **No list to choose from when there is only one choice.** The confirmation before deleting stays.

**Look**

15. **Home Assistant's style**, light and dark, from 390 to 1440 px wide. Buttons and borders have colours of their own, checked for contrast in both themes.
16. **Easy to hit on a phone**: targets of 44 px, checkboxes and radio buttons of 24 px.
17. **Colour never alone**: always with an icon and a word. axe checks every page in both themes in CI, but it cannot see this: check it yourself.
18. **Show it before it is merged.** A pull request with a new area has pictures of it on a phone, in light and dark, with example data only.

## Where things are

[ARCHITECTURE.md](ARCHITECTURE.md) shows the way of the data from the recorder to the panel, and every place that deletes; a change to either updates that page. The rules for the backend are under [Architecture](#architecture), the place of a test under [Code and tests](#code-and-tests). `tests/test_interface.py` pins the WebSocket commands, actions and overview keys (after a deliberate change: `UPDATE_INTERFACE=1 pytest tests/test_interface.py`).

The panel lives in `frontend/src` (Lit, bundled with esbuild): `storage-manager-panel.js` holds the frame and the status line; each page is a section of its own (`overview-section.js`, `cleanup-section.js`, `database-page.js` with what its parts share in `database-section.js`, its page for InfluxDB and Grafana in `longterm-page.js`, `rules-section.js`, `backups-section.js`, `activity-section.js`, with the health checks in `health-section.js` and the database health in `db-health.js`); the parts every dialog that deletes shares are in `delete-preview.js`; the dialog, detail sheet, filters, folder explorer and time window are in `components/`. The browser tests run the panel against recorded answers (`frontend/test/harness.mjs`; `tests/test_panel_fixtures.py` checks that these have the fields the backend sends), with axe on every page in the light and dark theme. The JavaScript is type-checked without being TypeScript (`npm run check`): what the backend answers is described in `frontend/src/api.d.ts`, which `scripts/generate_panel_types.py` writes from the types in Python (run it after changing one), what the sections share in `panel.d.ts`; the same command refuses a field or method nobody sets. The overview, the entities, the health checks, what runs now and the open dialog are shared by all pages: `state.js` holds them, and only its methods change them (`this._state.ask({…})`). The built file is committed so installs need no build step.

## Documentation

The README is a start page and stays short, about 700 words: the five pages of the panel with one question and one picture each, what keeps the data safe, installation, first steps, and a table that leads to the pages under `docs/`. A new function gets a line there only when it changes one of these; its details go into the page for its topic.

The pages under `docs/` follow the [structure of a Home Assistant integration page](https://developers.home-assistant.io/docs/documenting/integration-docs-examples) and the [style guide](https://developers.home-assistant.io/docs/documenting/general-style-guide), one topic per page: options, entities, actions, examples, known limitations, troubleshooting, and removing. Write short lists, steps, or tables instead of long paragraphs.

The README uses absolute links only, because the Marketplace and HACS show it outside GitHub.

## Releases

Releases are made by the maintainer through **Actions > Release**.

A version has to run in real homes before everyone gets it:

1. **A beta runs for at least 14 days, the release candidate after it for at least 7.** From the first beta on, only fixes go in. A fix to code that deletes starts the 7 days again.
2. **Stable needs three reports** from different installations ([the form](https://github.com/johnnyh1975/ha_storage-manager/issues/new?template=tested.yml), or the forum), at least one on Home Assistant OS and one on MariaDB or PostgreSQL. Without them, the maintainer decides on the exception and the release notes say so.
3. **A new function that deletes starts switched off and marked as beta**, in the panel and in the documentation. The mark goes with the next minor version at the earliest.
4. **A fix for the stable version is a patch release** (2.2.1). It does not wait for the next minor version and brings nothing new.

These rules hold for releases after 2.2.0. A patch release needs the tests and one run on a real installation, not the 14 days.

## Translations

The panel carries English and German itself and loads the other languages as small files of their own, only the one your profile uses. Corrections from native speakers are welcome: the panel texts are in `frontend/src/i18n.js` (English and German) and `frontend/src/lang/`, the integration's in `strings.json` and `translations/`. `scripts/check_translations.py` checks that every language has every key and placeholder.
