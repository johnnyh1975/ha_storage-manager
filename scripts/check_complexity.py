"""No function with too many branches: at most 15 ways through it (ruff C901).

KNOWN are the functions above that from before this check, with their number. The list
may only shrink: a number that grew fails, and so does an entry that is no longer needed.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
COMPONENT = ROOT / "custom_components" / "storage_manager"
LIMIT = 15

KNOWN = {
    "advice.py:recommendations": 17,
    "advisor.py:recommend": 16,
    "backups.py:plan_rotation": 19,
    "database.py:_analyze": 37,
    "dead.py:async_list": 17,
    "explorer.py:scan": 20,
    "renames.py:async_follow": 21,
    "repairs.py:async_update_issues": 19,
    "statistic_move.py:async_move": 29,
    "undo.py:export": 25,
    "undo.py:restore": 26,
    "usage.py:scan_yaml": 16,
}


def measured(component: Path) -> dict[str, int]:
    """The functions above the limit, by file and name, and their number."""
    run = subprocess.run(
        [
            *(sys.executable, "-m", "ruff", "check"),
            *("--isolated", "--no-cache", "--ignore-noqa", "--exit-zero"),
            *("--select", "C901", "--config", f"lint.mccabe.max-complexity={LIMIT}"),
            *("--output-format", "json", str(component)),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    found: dict[str, int] = {}
    for hit in json.loads(run.stdout):
        match = re.match(r"`(\w+)` is too complex \((\d+) >", hit["message"])
        if match is None:
            raise SystemExit(f"{hit['filename']}: not understood: {hit['message']}")
        path = Path(hit["filename"]).resolve().relative_to(component.resolve())
        key = f"{path.as_posix()}:{match[1]}"
        # two of one name in a file count as the larger
        found[key] = max(found.get(key, 0), int(match[2]))
    return found


def main() -> int:
    """Compare with what is known."""
    found = measured(COMPONENT)
    errors = []
    for key, number in sorted(found.items()):
        if key not in KNOWN:
            errors.append(f"{key}: {number} ways through it, at most {LIMIT}: split it")
        elif number > KNOWN[key]:
            errors.append(f"{key}: grew from {KNOWN[key]} to {number}: split it")
    for key, number in sorted(KNOWN.items()):
        if found.get(key, 0) < number:
            now = f"set it to {found[key]}" if key in found else "remove it"
            errors.append(f"{key}: better than the {number} in KNOWN: {now}")
    for error in errors:
        print(error)
    if not errors:
        print(f"OK: no new function above {LIMIT}, {len(KNOWN)} known ones left.")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
