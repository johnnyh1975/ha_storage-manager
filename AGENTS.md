# Rules for contributors and coding assistants

Storage Manager deletes data. These rules exist so that it never deletes the wrong thing.

**Read the [standards in CONTRIBUTING.md](CONTRIBUTING.md#standards) before you change anything: architecture, code and tests, and the panel (UX).** They are as binding as the rules here. Each rule is written down in one place only; where a rule below just links, the text is there.

1. **Every fix comes with a test that fails without it.** [Code and tests, rule 6](CONTRIBUTING.md#code-and-tests).
2. **Only catalogued paths.** [Architecture, rule 4](CONTRIBUTING.md#architecture).
3. **Preview first.** [Architecture, rule 3](CONTRIBUTING.md#architecture).
4. **No private Home Assistant APIs without a fallback.** [Architecture, rule 6](CONTRIBUTING.md#architecture).
5. **No private data** in code, tests, docs or screenshots: no real e-mail addresses, IPs, tokens, home paths or entity names from a real home. `scripts/check_private_data.py` enforces the obvious cases.
6. **Texts in all languages.** Change `strings.json`, every `translations/*.json`, both dictionaries in `frontend/src/i18n.js` and every file in `frontend/src/lang/` together. A new panel language is a file in `frontend/src/lang/` plus an entry in `LAZY` in `i18n.js`, and needs the same `translations/*.json`. `scripts/check_translations.py` checks keys, placeholders and that the panel and the integration know the same languages. Polish has more plural forms than the panel's `_one` variant: write counts so they read right for every number.
7. **Panel changes are rebuilt.** Edit `frontend/src`, run `npm run build` in `frontend/`, commit the bundle.
8. **Releases are the maintainer's job.** Pull requests do not bump versions or add `release-notes/` files.
9. **Typing.** `mypy --strict` must pass without ignores in the integration code.
10. **Services stay services.** [Architecture, rule 1](CONTRIBUTING.md#architecture).
11. **Every engine.** [Architecture, rule 5](CONTRIBUTING.md#architecture).
12. **Panel tests.** A change in the panel keeps `npm test` in `frontend/` green, including axe on every tab in the light and dark theme.
13. **Workflows stay locked down.** Every action is pinned to a commit SHA with its version as a comment; every workflow starts with `permissions: contents: read`, and only a job that needs more asks for it; every checkout has `persist-credentials: false`; an expression never goes into a `run:` script, it reaches it through `env:`. `zizmor` and `actionlint` check this in CI and in `scripts/check_all.sh`. Security reports go through private vulnerability reporting (`SECURITY.md`), not issues.
14. **No silent broad except.** A handler for `Exception` logs (debug is enough) or raises; `scripts/check_silent_excepts.py` refuses one that only passes, continues or returns. Tests fail on a coroutine nobody awaited and on an error raised where nobody catches it (`filterwarnings` in `pyproject.toml`). Each check script has a test that it goes red on the defect it is for (`tests/test_guards_can_fail.py`).
15. **No test depends on timing.** Background work (the analysis after the start, after a cleanup or an Undo) may run at any moment. A test that sets data the background could replace waits for it (`hass.async_block_till_done(wait_background_tasks=True)`) or stubs it (`schedule_reanalysis`). An analysis asked for while one runs joins it (`async_run_analysis`). To check a test you suspect, run it locally with `--analysis-pause` (analyses that run long) or `--background-delay` (background analyses that start late).
16. **The oldest Home Assistant counts too.** `hacs.json` names the oldest supported version, `requirements_oldest.txt` pins it for CI (Python 3.13). Versions in between and the current release run every night (jobs `versions` and `current` in `validate.yml`). An action or function of Home Assistant that deletes, moves or restores is compared in the source of the oldest version, not only by its signature: the same call can delete something else there. What newer versions moved or renamed goes through `compat.py`; what only they have needs a fallback (rule 4). Raising the minimum changes `hacs.json`, `requirements_oldest.txt`, the README and `target-version` in `pyproject.toml` together.
