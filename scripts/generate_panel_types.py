"""The panel's types of the backend's answers, made from the Python types.

Each WebSocket command answers with the type its handler in ``websocket_api.py`` is
annotated with, and mypy checks that it does. This writes those types, and every type they
hold, to ``frontend/src/api.d.ts``, so the type check of the panel finds a field the
backend does not send. Run it after changing one of them; CI fails on an old file
(``--check``).
"""

from __future__ import annotations

import ast
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
COMPONENT = ROOT / "custom_components" / "storage_manager"
TARGET = ROOT / "frontend" / "src" / "api.d.ts"

PLAIN = {
    "str": "string",
    "int": "number",
    "float": "number",
    "bool": "boolean",
    "None": "null",
    "Any": "any",
    "object": "unknown",
    "Answer": "any",
}
LISTS = {"list", "Sequence", "Collection", "Iterable", "set", "frozenset"}
MAPS = {"dict", "Mapping"}
UNCHANGED = {"Required", "NotRequired", "ReadOnly", "Annotated", "Final"}


class Unknown(Exception):
    """A type this cannot translate."""


class Generator:
    """Translates types, and notes the ones they need on the way."""

    def __init__(self, component: Path) -> None:
        self.trees = {
            path.stem: ast.parse(path.read_text(encoding="utf-8"))
            for path in sorted(component.glob("*.py"))
        }
        # module and name -> its translation
        self.done: dict[tuple[str, str], str] = {}

    def _find(self, module: str, name: str) -> tuple[str, str, ast.stmt]:
        """Where a name used in a module is defined."""
        body = self.trees[module].body
        # also what is imported for type checks only
        hidden = [inner for node in body if isinstance(node, ast.If) for inner in node.body]
        for node in [*body, *hidden]:
            if isinstance(node, ast.ClassDef | ast.FunctionDef) and node.name == name:
                return module, name, node
            if isinstance(node, ast.TypeAlias) and node.name.id == name:
                return module, name, node
            if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == name:
                return module, name, node
            if isinstance(node, ast.ImportFrom) and node.level == 1:
                for alias in node.names:
                    if (alias.asname or alias.name) == name:
                        if node.module:
                            return self._find(node.module, alias.name)
                        return alias.name, "", node
        raise Unknown(f"{module}.py: {name}")

    def _named(self, module: str, name: str) -> str:
        """The name of a type in the file, which is translated with it."""
        home, own, node = self._find(module, name)
        label = "".join(part.title() for part in home.split("_")) + own
        if (home, own) not in self.done:
            self.done[home, own] = ""  # a type may hold itself
            self.done[home, own] = self._definition(home, label, node)
        return label

    def _definition(self, module: str, label: str, node: ast.stmt) -> str:
        if isinstance(node, ast.TypeAlias):
            return f"export type {label} = {self.of(module, node.value)};\n"
        if isinstance(node, ast.Assign):  # TypedDict("…", {…}): a field is a Python keyword
            call = node.value
            if isinstance(call, ast.Call) and isinstance(call.args[-1], ast.Dict):
                fields = zip(call.args[-1].keys, call.args[-1].values, strict=True)
                inner = "".join(
                    f"  {key.value}: {self.of(module, value)};\n"
                    for key, value in fields
                    if isinstance(key, ast.Constant)
                )
                return f"export interface {label} {{\n{inner}}}\n"
        if not isinstance(node, ast.ClassDef):
            raise Unknown(f"{module}.py: {label} is no type")
        bases = [ast.unparse(base) for base in node.bases]
        if "StrEnum" in bases:
            values = [
                f'"{part.value.value}"'
                for part in node.body
                if isinstance(part, ast.Assign) and isinstance(part.value, ast.Constant)
            ]
            return f"export type {label} = {' | '.join(values)};\n"
        partial = any(k.arg == "total" and ast.unparse(k.value) == "False" for k in node.keywords)
        held = [self.of(module, base) for base in node.bases if ast.unparse(base) != "TypedDict"]
        lines = [f"export interface {label}{' extends ' + ', '.join(held) if held else ''} {{"]
        for part in node.body:
            if isinstance(part, ast.AnnAssign) and isinstance(part.target, ast.Name):
                text = ast.unparse(part.annotation)
                left_out = (partial or "NotRequired[" in text) and not text.startswith("Required[")
                maybe = "?" if left_out else ""
                lines.append(f"  {part.target.id}{maybe}: {self.of(module, part.annotation)};")
        return "\n".join([*lines, "}\n"])

    def of(self, module: str, node: ast.expr) -> str:
        """One annotation of a module as TypeScript."""
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str):  # a type named before it is defined
                return self.of(module, ast.parse(node.value, mode="eval").body)
            return "null"
        if isinstance(node, ast.Name):
            return PLAIN.get(node.id) or self._named(module, node.id)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            home, _own, _node = self._find(module, node.value.id)
            return self._named(home, node.attr)
        if isinstance(node, ast.BinOp):
            return f"{self.of(module, node.left)} | {self.of(module, node.right)}"
        if isinstance(node, ast.Subscript):
            return self._generic(module, ast.unparse(node.value), node.slice)
        raise Unknown(f"{module}.py: {ast.unparse(node)}")

    def _generic(self, module: str, name: str, inner: ast.expr) -> str:
        parts = inner.elts if isinstance(inner, ast.Tuple) else [inner]
        if name == "Literal":
            return " | ".join(
                str(part.value).lower()
                if isinstance(part.value, bool)
                else f'"{part.value}"'
                if isinstance(part.value, str)
                else str(part.value)
                for part in parts
                if isinstance(part, ast.Constant)
            )
        if name in UNCHANGED:
            return self.of(module, parts[0])
        if name in LISTS:
            return f"Array<{self.of(module, parts[0])}>"
        if name in MAPS:
            return f"Record<string, {self.of(module, parts[1])}>"
        if name == "tuple":
            if len(parts) == 2 and ast.unparse(parts[1]) == "...":
                return f"Array<{self.of(module, parts[0])}>"
            return f"[{', '.join(self.of(module, part) for part in parts)}]"
        raise Unknown(f"{module}.py: {name}[…]")

    def commands(self) -> dict[str, str]:
        """Each command and the type of its answer."""
        tree = self.trees["websocket_api"]
        answers = {
            node.name: node.returns
            for node in tree.body
            if isinstance(node, ast.AsyncFunctionDef) and node.returns
        }
        found = {}
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and ast.unparse(node.func) == "_register"):
                continue
            schema, handler = node.args[1], ast.unparse(node.args[2])
            if isinstance(schema, ast.Dict) and isinstance(schema.values[0], ast.JoinedStr):
                name = ast.unparse(schema.values[0]).split("/")[-1].rstrip("'\"")
                found[name] = self.of("websocket_api", answers[handler])
        return dict(sorted(found.items()))


def generated(component: Path) -> str:
    """The whole file."""
    made = Generator(component)
    commands = made.commands()
    lines = [
        "// Made by scripts/generate_panel_types.py from the types in Python. Do not edit.",
        "",
        "/** What each command (`storage_manager/…`) answers. */",
        "export interface Commands {",
        *(f"  {name}: {answer};" for name, answer in commands.items()),
        "}",
        "",
    ]
    types = [text for _key, text in sorted(made.done.items())]
    return "\n".join([*lines, *types])


def main(args: list[str]) -> int:
    """Write the file, or with ``--check`` say whether it is up to date."""
    try:
        text = generated(COMPONENT)
    except Unknown as err:
        print(f"ERROR: cannot translate {err}")
        return 1
    if args == ["--check"]:
        if not TARGET.exists() or TARGET.read_text(encoding="utf-8") != text:
            print("ERROR: frontend/src/api.d.ts is old; run scripts/generate_panel_types.py")
            return 1
        print("OK: the panel's types match the backend.")
        return 0
    if args:
        print(__doc__)
        return 2
    TARGET.write_text(text, encoding="utf-8")
    print(f"Wrote {TARGET.relative_to(ROOT)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
