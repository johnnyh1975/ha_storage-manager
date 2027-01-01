#!/usr/bin/env python3
"""Version numbers agree and relative Markdown links resolve.

- manifest.json version == const.VERSION == frontend/package.json version
  == the version badge in README.md
- every relative link/image in *.md points to an existing file
- README.md uses absolute links only (the Marketplace and HACS render it
  outside GitHub), and absolute links into this repository's main branch
  point to existing files
- no two panel mixins define a method with the same name (the class that
  mixes them in last would silently replace the other one)
- no module reaches into the coordinator's internals
- every module that deletes is named in ARCHITECTURE.md
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent.parent
INTEGRATION = ROOT / "custom_components" / "storage_manager"
LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)\)")
REPO = "johnnyh1975/ha_storage-manager"
OWN = re.compile(
    rf"^https://(?:raw\.githubusercontent\.com/{REPO}/main|github\.com/{REPO}/(?:blob|tree)/main)/"
    r"([^#?]+)"
)


def versions() -> list[str]:
    errors = []
    manifest = json.loads((INTEGRATION / "manifest.json").read_text())["version"]
    const = re.search(r'VERSION: Final = "([^"]+)"', (INTEGRATION / "const.py").read_text())
    package = json.loads((ROOT / "frontend" / "package.json").read_text())["version"]
    badge = re.search(r"badge/version-([0-9][^-)]*)-", (ROOT / "README.md").read_text())
    found = {
        "const.VERSION": const.group(1) if const else None,
        "frontend/package.json": package,
        "README badge": badge.group(1) if badge else None,
    }
    for name, value in found.items():
        if value != manifest:
            errors.append(f"{name} is {value!r}, manifest.json is {manifest!r}")
    return errors


def links() -> list[str]:
    errors = []
    for md in ROOT.glob("**/*.md"):
        if "node_modules" in md.parts:
            continue
        readme = md == ROOT / "README.md"
        for target in LINK.findall(md.read_text(encoding="utf-8")):
            own = OWN.match(target)
            if own:
                if not (ROOT / own.group(1)).exists():
                    errors.append(f"{md.relative_to(ROOT)}: broken link {target}")
                continue
            if re.match(r"^[a-z]+:", target) or target.startswith("#"):
                continue
            if readme:
                errors.append(f"README.md: use an absolute link instead of {target}")
                continue
            path = (md.parent / target.split("#", 1)[0]).resolve()
            if not path.exists():
                errors.append(f"{md.relative_to(ROOT)}: broken link {target}")
    return errors


METHOD = re.compile(r"^ {2,4}(?:async\s+)?(_?[A-Za-z]\w*)\s*\([^)]*\)\s*\{\s*$")
NOT_METHODS = {"if", "for", "while", "switch", "catch", "function", "constructor"}


def mixin_methods() -> list[str]:
    seen: dict[str, str] = {}
    errors = []
    for js in sorted((ROOT / "frontend" / "src").glob("*.js")):
        for number, line in enumerate(js.read_text().splitlines(), 1):
            match = METHOD.match(line)
            if not match or match.group(1) in NOT_METHODS:
                continue
            where = f"{js.name}:{number}"
            if match.group(1) in seen:
                errors.append(
                    f"{where}: {match.group(1)} is already defined in {seen[match.group(1)]}"
                )
            else:
                seen[match.group(1)] = where
    return errors


# every module but the coordinator itself
PRIVATE = re.compile(r"\b(?:self\._c|c|coordinator|self\.coordinator)\._[a-z]")


def service_boundary() -> list[str]:
    """The modules use the coordinator's public methods, not its internals."""
    errors = []
    for path in sorted(INTEGRATION.glob("*.py")):
        if path.name == "coordinator.py":
            continue
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if PRIVATE.search(line):
                errors.append(f"{path.name}:{number}: reaches into the coordinator: {line.strip()}")
    return errors


# what deletes: SQL, files, and the functions and actions of Home Assistant
DELETE_SQL = re.compile(r"\bDELETE FROM\b|\bDROP (?:TABLE|SERIES|MEASUREMENT)\b")
DELETE_CALLS = {"unlink", "rmtree", "async_clear_statistics", "async_delete_backup"}
DELETE_OTHER = {"os.remove", "os.rmdir"}
PURGE_ACTIONS = {"purge", "purge_entities"}
DELETING = "## Where deleting is allowed"


def _deletes(path: Path) -> int | None:
    """The line of the first thing in a module that deletes."""
    tree = ast.parse(path.read_text())
    texts = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}  # docstrings
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) not in texts and DELETE_SQL.search(node.value):
                found.append(node.lineno)
        elif isinstance(node, ast.Call):
            name = ast.unparse(node.func)
            values = {a.value for a in node.args if isinstance(a, ast.Constant)}
            if (
                name.rpartition(".")[2] in DELETE_CALLS
                or name in DELETE_OTHER
                or (name.endswith("async_call") and values & PURGE_ACTIONS)
            ):
                found.append(node.lineno)
    return min(found, default=None)


def deleting_modules() -> list[str]:
    """A module that deletes is named on the page that lists them."""
    page = (ROOT / "ARCHITECTURE.md").read_text()
    if DELETING not in page:
        return [f"ARCHITECTURE.md: the section {DELETING!r} is missing"]
    section = page.split(DELETING, 1)[1].split("\n## ", 1)[0]
    named = set(re.findall(r"`(\w+\.py)`", section))
    return [
        f"{path.name}:{line}: deletes, but ARCHITECTURE.md does not name it under {DELETING!r}"
        for path in sorted(INTEGRATION.glob("*.py"))
        if path.name not in named and (line := _deletes(path)) is not None
    ]


def main() -> int:
    errors = versions() + links() + mixin_methods() + service_boundary() + deleting_modules()
    if errors:
        print("\n".join(errors))
        return 1
    print("OK: versions agree and all relative Markdown links resolve.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
