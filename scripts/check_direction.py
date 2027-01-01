"""The services depend on each other in one direction only, and nobody asks a detour.

Services reach each other through the coordinator (``self._c.findings.orphans()``), so
Python's imports do not show who needs whom. This reads it from those calls and refuses:

- a circle: service A needs B, and B needs A again, directly or over others;
- a method of the coordinator that only passes a call on to a service. Callers ask the
  service itself. PASSED_ON are the ones from before this check; the list may only shrink.
"""

from __future__ import annotations

import ast
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
COMPONENT = ROOT / "custom_components" / "storage_manager"
# names a coordinator goes by in the modules
COORDINATOR = {"self._c", "self._coordinator", "coordinator", "c"}

PASSED_ON = {
    "async_rescue",
    "async_rescue_preview",
    "async_rescue_sources",
    "async_rescue_stop",
    "rescue_status",
}


def _classes(trees: dict[str, ast.Module]) -> dict[str, tuple[str, ast.ClassDef]]:
    """Every class by name, with the module it is in."""
    return {
        node.name: (module, node)
        for module, tree in trees.items()
        for node in tree.body
        if isinstance(node, ast.ClassDef)
    }


def _made(node: ast.ClassDef, owner: set[str]) -> dict[str, str]:
    """Attributes set to ``Class(coordinator)`` in a class: name and class."""
    found = {}
    for part in ast.walk(node):
        if not isinstance(part, ast.Assign | ast.AnnAssign) or not isinstance(part.value, ast.Call):
            continue
        target = part.targets[0] if isinstance(part, ast.Assign) else part.target
        name = ast.unparse(target)
        if (
            name.startswith("self.")
            and part.value.args
            and ast.unparse(part.value.args[0]) in owner
        ):
            found[name.removeprefix("self.")] = ast.unparse(part.value.func).split(".")[-1]
    return found


def services(trees: dict[str, ast.Module]) -> dict[str, str]:
    """How a service is reached (``influx.pick``) and the module it is in."""
    classes = _classes(trees)
    found: dict[str, str] = {}

    def add(prefix: str, made: dict[str, str]) -> None:
        for name, cls in made.items():
            if cls in classes and prefix + name not in found:
                module, node = classes[cls]
                found[prefix + name] = module
                add(f"{prefix}{name}.", _made(node, COORDINATOR))

    add("", _made(classes["StorageCoordinator"][1], {"self"}))
    return found


def _asked(tree: ast.AST) -> set[str]:
    """What is read from the coordinator, each whole: ``influx.pick.async_list``."""
    inner = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    names = {
        ast.unparse(node)
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and id(node) not in inner
    }
    return {
        name.removeprefix(f"{root}.")
        for name in names
        for root in COORDINATOR
        if name.startswith(f"{root}.")
    }


def needs(trees: dict[str, ast.Module], known: dict[str, str]) -> dict[str, set[str]]:
    """The modules each service module needs. The longest name counts: ``influx.pick``."""
    found: dict[str, set[str]] = {}
    for module in sorted(set(known.values())):
        found[module] = set()
        for name in _asked(trees[module]):
            parts = name.split(".")
            for length in range(len(parts), 0, -1):
                if (to := known.get(".".join(parts[:length]))) is not None:
                    found[module].add(to)
                    break
        found[module].discard(module)
    return found


def circle(graph: dict[str, set[str]]) -> list[str]:
    """One circle, from a module back to itself, or nothing."""
    done: set[str] = set()

    def walk(at: str, way: list[str]) -> list[str]:
        if at in way:
            return [*way[way.index(at) :], at]
        if at in done:
            return []
        for to in sorted(graph.get(at, ())):
            if found := walk(to, [*way, at]):
                return found
        done.add(at)
        return []

    for start in sorted(graph):
        if found := walk(start, []):
            return found
    return []


def passed_on(tree: ast.Module, known: dict[str, str]) -> set[str]:
    """The coordinator's methods that do nothing but call a service."""
    found = set()
    for cls in tree.body:
        if not isinstance(cls, ast.ClassDef) or cls.name != "StorageCoordinator":
            continue
        for node in cls.body:
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            body = node.body[1:] if ast.get_docstring(node) else node.body
            if len(body) != 1 or not isinstance(body[0], ast.Return | ast.Expr):
                continue
            value = body[0].value
            value = value.value if isinstance(value, ast.Await) else value
            if not isinstance(value, ast.Call):
                continue
            path = ast.unparse(value.func).split(".")
            if path[0] == "self" and len(path) > 2 and path[1] in known:
                found.add(node.name)
    return found


def problems(component: Path, allowed: set[str]) -> list[str]:
    """What is wrong, one line each."""
    trees = {
        path.relative_to(component).as_posix(): ast.parse(path.read_text(encoding="utf-8"))
        for path in sorted(component.rglob("*.py"))
    }
    known = services(trees)
    found = []
    if way := circle(needs(trees, known)):
        found.append(
            f"Services need each other in a circle: {' -> '.join(way)}. "
            "Move what both need into a module of its own, or let the caller do the second step."
        )
    passing = passed_on(trees["coordinator.py"], known)
    found += [
        f"coordinator.py: {name} only passes a call on; call the service itself."
        for name in sorted(passing - allowed)
    ]
    found += [
        f"check_direction.py: {name} is not needed in PASSED_ON any more."
        for name in sorted(allowed - passing)
    ]
    return found


def main() -> int:
    """Check the integration; 1 when something is wrong."""
    found = problems(COMPONENT, PASSED_ON)
    for line in found:
        print(f"ERROR: {line}")
    if not found:
        print("OK: the services depend on each other in one direction only.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
