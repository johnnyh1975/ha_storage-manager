## What and why

<!-- The problem, what you saw, and how this fixes it. Link the issue if there is one. -->

## Tested on

- Installation type (HA OS / Supervised / Container / Core):
- Home Assistant version:
- Recorder database (SQLite / MariaDB / PostgreSQL):
- Live on an instance, or tests only:

Coding assistant used (fine either way): yes / no

## Checklist

- [ ] `bash scripts/check_all.sh` passes. If a check also fails on an unchanged `main`, name it here instead of ticking:
- [ ] The new test fails without the change (`CONTRIBUTING.md`, code and tests, rule 6)
- [ ] Nothing is deleted without a preview and a confirmation (`CONTRIBUTING.md`, architecture, rule 3)
- [ ] No private data (`AGENTS.md`, rule 5)
- [ ] If texts changed: in `strings.json`, all translations and both panel dictionaries (`AGENTS.md`, rule 6)
- [ ] If the panel changed: it follows the panel standard in `CONTRIBUTING.md`, with pictures of new areas
- [ ] No version bump and no new file in `release-notes/` (`AGENTS.md`, rule 8)
