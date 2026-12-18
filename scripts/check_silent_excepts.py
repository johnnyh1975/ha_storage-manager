"""No broad `except` that swallows an error without a word.

WHY. Storage Manager deletes data. A handler for `Exception` that only
passes, continues or returns keeps a failure out of every log, the debug
log included: when a cleanup did less than it said, nothing points at
where it stopped. Taken over from Roomba+'s check of the same name.

WHAT COUNTS AS SILENT. A handler for `Exception`, `BaseException` or
anything (bare `except:`) whose body is only `pass`, `continue`, `...`
or a `return` of nothing or a constant. A narrow handler such as
`except (TypeError, ValueError)` around a conversion is not counted: that
is a value that is not a number, not a failure. A broad handler that logs,
even at debug level, or raises, is not silent.

There are none today, so any is an error. Give it a debug line naming
what failed, or catch the narrow exception it means.
"""

from __future__ import annotations

import ast
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
COMPONENT = ROOT / "custom_components" / "storage_manager"
BROAD = {"Exception", "BaseException"}


def _broad(handler: ast.ExceptHandler) -> bool:
    kind = handler.type
    if kind is None:
        return True
    names = kind.elts if isinstance(kind, ast.Tuple) else [kind]
    return any(isinstance(n, ast.Name) and n.id in BROAD for n in names)


def _silent_statement(statement: ast.stmt) -> bool:
    if isinstance(statement, (ast.Pass, ast.Continue)):
        return True
    if isinstance(statement, ast.Return):
        return statement.value is None or isinstance(statement.value, ast.Constant)
    return isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant)


def findings(component: Path) -> list[str]:
    """Every silent broad handler below `component`, as path:line."""
    out = []
    for path in sorted(component.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.ExceptHandler)
                and _broad(node)
                and all(_silent_statement(s) for s in node.body)
            ):
                out.append(f"{path.relative_to(component.parent.parent)}:{node.lineno}")
    return out


def main() -> int:
    found = findings(COMPONENT)
    if found:
        print("Broad except that swallows the error without a word:")
        for item in found:
            print(f"  {item}")
        print("Log it (debug is enough), or catch the narrow exception it means.")
        return 1
    print("OK: no silent broad except.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
