#!/usr/bin/env bash
# Install a Home Assistant newer than the one the test package pins.
#   bash scripts/install_home_assistant.sh homeassistant               # current release
#   bash scripts/install_home_assistant.sh "homeassistant>=2026.1.0b0" # betas too
# pytest-homeassistant-custom-component can lag months behind. The libraries
# get the versions this Home Assistant asks for, not those of the test package.
# Then run pytest with PYTHONPATH=scripts and -p newer_home_assistant.
set -euo pipefail

uv pip install --system "$1"
version=$(python -c "import homeassistant.const as c; print(c.__version__)")
constraints=$(python -c "import homeassistant, pathlib; print(pathlib.Path(homeassistant.__file__).with_name('package_constraints.txt'))")
# what its InfluxDB integration needs (tests/test_influx*.py use its dialog)
influx=$(python -c "import homeassistant, json, pathlib; print(*json.loads(pathlib.Path(homeassistant.__file__).with_name('components').joinpath('influxdb', 'manifest.json').read_text())['requirements'], sep='\n')")
mapfile -t influx <<< "$influx"
overrides=$(mktemp)
trap 'rm -f "$overrides"' EXIT
{ cat "$constraints"; echo "homeassistant==$version"; } > "$overrides"
uv pip install --system --override "$overrides" \
  home-assistant-frontend pytest-homeassistant-custom-component "${influx[@]}"
echo "Home Assistant $version"
