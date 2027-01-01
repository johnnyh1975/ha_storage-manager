#!/usr/bin/env bash
# Run every CI check locally.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== ruff";          ruff check . && ruff format --check .
echo "== complexity";    python3 scripts/check_complexity.py
echo "== direction";     python3 scripts/check_direction.py
echo "== panel types";   python3 scripts/generate_panel_types.py --check
echo "== mypy";          mypy
echo "== translations";  python3 scripts/check_translations.py
echo "== consistency";   python3 scripts/check_consistency.py
echo "== silent excepts"; python3 scripts/check_silent_excepts.py
echo "== workflows";     zizmor --offline --min-severity low .github/workflows && actionlint
echo "== private data";  python3 scripts/check_private_data.py --base "${BASE:-HEAD}"
echo "== tests";         python3 -m pytest -q -n auto --cov=custom_components/storage_manager --cov-branch --cov-report=xml
echo "== coverage";      python3 scripts/check_coverage_per_module.py coverage.xml
if command -v npm >/dev/null; then
  echo "== panel build"
  (cd frontend && npm ci --silent && npm run build --silent && npm run check --silent)
  git diff --exit-code -- custom_components/storage_manager/frontend/
  # the language chunks are files of their own: new or missing ones count too
  git status --short -- custom_components/storage_manager/frontend/
  test -z "$(git status --porcelain -- custom_components/storage_manager/frontend/)"
  echo "== panel tests"
  (cd frontend && npm test --silent)
fi
echo "All checks passed."
