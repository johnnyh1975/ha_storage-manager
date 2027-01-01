"""Each check script must go RED when its subject breaks.

A check is written against a defect that existed once, and nothing stops
it drifting away from the code it watches. A check that quietly stopped
matching looks exactly like one that keeps finding nothing. Taken over
from Roomba+'s test of the same name.

METHOD. Every check finds its subject through module-level path
constants (ROOT, INTEGRATION, COMPONENT, ...). Each test points them at a
copy in a temporary directory, shows the copy passes, builds in one
defect and asserts the check fails. The real repository is never
changed. Whether the checks pass on the real tree is CI's job, not this
file's.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import shutil
import sys
from types import ModuleType

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "scripts"
COMPONENT = REPO / "custom_components" / "storage_manager"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _copy_component(root: Path) -> Path:
    target = root / "custom_components" / "storage_manager"
    shutil.copytree(COMPONENT, target, ignore=shutil.ignore_patterns("__pycache__", "frontend"))
    return target


# ── check_translations ────────────────────────────────────────────────────


@pytest.fixture
def translations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[ModuleType, Path]:
    guard = _load("check_translations")
    integration = _copy_component(tmp_path)
    src = tmp_path / "frontend" / "src"
    shutil.copytree(REPO / "frontend" / "src" / "lang", src / "lang")
    shutil.copy(REPO / "frontend" / "src" / "i18n.js", src / "i18n.js")
    monkeypatch.setattr(guard, "ROOT", tmp_path)
    monkeypatch.setattr(guard, "INTEGRATION", integration)
    monkeypatch.setattr(guard, "PANEL_I18N", src / "i18n.js")
    monkeypatch.setattr(guard, "PANEL_LANGS", src / "lang")
    assert guard.main() == 0
    return guard, tmp_path


def test_translations_a_missing_key(translations: tuple[ModuleType, Path]) -> None:
    guard, root = translations
    path = root / "custom_components/storage_manager/translations/fr.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["entity"]["sensor"]["disk_free"]
    path.write_text(json.dumps(data), encoding="utf-8")
    assert guard.main() == 1


def test_translations_a_changed_placeholder(translations: tuple[ModuleType, Path]) -> None:
    guard, root = translations
    path = root / "frontend/src/lang/pl.js"
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace('done_freed: "Zwolniono {bytes}."', 'done_freed: "Zwolniono {bajty}."'),
        encoding="utf-8",
    )
    assert path.read_text(encoding="utf-8") != text
    assert guard.main() == 1


def test_translations_a_language_not_registered(translations: tuple[ModuleType, Path]) -> None:
    guard, root = translations
    path = root / "frontend/src/i18n.js"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace('  pt: () => import("./lang/pt.js"),\n', ""), encoding="utf-8")
    assert path.read_text(encoding="utf-8") != text
    assert guard.main() == 1


def test_translations_a_language_only_in_the_panel(translations: tuple[ModuleType, Path]) -> None:
    guard, root = translations
    (root / "custom_components/storage_manager/translations/es.json").unlink()
    assert guard.main() == 1


# ── check_consistency ─────────────────────────────────────────────────────


@pytest.fixture
def consistency(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[ModuleType, Path]:
    guard = _load("check_consistency")
    integration = _copy_component(tmp_path)
    (tmp_path / "frontend" / "src").mkdir(parents=True)
    shutil.copy(REPO / "frontend" / "package.json", tmp_path / "frontend" / "package.json")
    for js in (REPO / "frontend" / "src").glob("*.js"):
        shutil.copy(js, tmp_path / "frontend" / "src" / js.name)
    badge = next(
        line for line in (REPO / "README.md").read_text().splitlines() if "badge/version-" in line
    )
    (tmp_path / "README.md").write_text(
        f"{badge}\n\nSee [the notes](https://github.com/johnnyh1975/ha_storage-manager/blob/main/docs/notes.md).\n"
    )
    shutil.copy(REPO / "ARCHITECTURE.md", tmp_path / "ARCHITECTURE.md")
    for page in ("CONTRIBUTING.md", "docs/how-it-works.md", "docs/data-safety.md"):
        (tmp_path / page).parent.mkdir(exist_ok=True)
        (tmp_path / page).write_text("Linked from ARCHITECTURE.md.\n")
    (tmp_path / "docs" / "notes.md").write_text("Back to the [README](../README.md).\n")
    monkeypatch.setattr(guard, "ROOT", tmp_path)
    monkeypatch.setattr(guard, "INTEGRATION", integration)
    assert guard.main() == 0
    return guard, tmp_path


def test_consistency_a_version_that_differs(consistency: tuple[ModuleType, Path]) -> None:
    guard, root = consistency
    const = root / "custom_components/storage_manager/const.py"
    const.write_text(const.read_text().replace('VERSION: Final = "', 'VERSION: Final = "9', 1))
    assert guard.main() == 1


def test_consistency_a_broken_link(consistency: tuple[ModuleType, Path]) -> None:
    guard, root = consistency
    (root / "docs" / "notes.md").write_text("See [gone](missing.md).\n")
    assert guard.main() == 1


def test_consistency_a_method_defined_twice(consistency: tuple[ModuleType, Path]) -> None:
    guard, root = consistency
    (root / "frontend/src/extra.js").write_text(
        "export const x = {\n  _loadTab(tab) {\n    return tab;\n  },\n};\n"
    )
    assert guard.main() == 1


@pytest.mark.parametrize("module", ["dead.py", "rescue.py", "brand_new.py"])
def test_consistency_a_service_reaching_into_the_coordinator(
    consistency: tuple[ModuleType, Path], module: str
) -> None:
    """Also in a module no list names."""
    guard, root = consistency
    with (root / "custom_components/storage_manager" / module).open("a") as file:
        file.write("\n\ndef _peek(self):\n    return self._c._internal\n")
    assert guard.main() == 1


@pytest.mark.parametrize(
    "line",
    [
        'SQL = "DELETE FROM states WHERE state_id = 1"',
        "def go(path):\n    path.unlink()",
        "def go(path):\n    shutil.rmtree(path)",
        "def go(path):\n    os.remove(path)",
        "def go(rec, ids):\n    rec.async_clear_statistics(ids)",
        "def go(hass):\n    return hass.services.async_call('recorder', 'purge', {})",
    ],
)
def test_consistency_a_new_place_that_deletes(
    consistency: tuple[ModuleType, Path], line: str
) -> None:
    guard, root = consistency
    new = root / "custom_components/storage_manager/brand_new.py"
    new.write_text('"""This one only speaks of DELETE FROM and unlink()."""\n')
    assert guard.main() == 0
    new.write_text(line + "\n")
    assert guard.main() == 1


def test_consistency_the_page_without_its_list(consistency: tuple[ModuleType, Path]) -> None:
    guard, root = consistency
    (root / "ARCHITECTURE.md").write_text("# Architecture\n")
    assert guard.main() == 1


# ── check_coverage_per_module ─────────────────────────────────────────────


def _report(path: Path, hits: list[int]) -> Path:
    lines = "".join(f'<line number="{i}" hits="{h}"/>' for i, h in enumerate(hits, 1))
    path.write_text(
        '<?xml version="1.0"?><coverage><packages><package><classes>'
        f'<class filename="custom_components/storage_manager/x.py"><lines>{lines}</lines></class>'
        "</classes></package></packages></coverage>"
    )
    return path


@pytest.mark.parametrize(
    ("hits", "result"), [([1] * 20, 0), ([1] * 19 + [0], 0), ([1] * 18 + [0, 0], 1)]
)
def test_coverage_below_the_threshold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, hits: list[int], result: int
) -> None:
    guard = _load("check_coverage_per_module")
    monkeypatch.setattr(sys, "argv", ["x", str(_report(tmp_path / "c.xml", hits))])
    assert guard.main() == result


def test_coverage_an_empty_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    guard = _load("check_coverage_per_module")
    empty = tmp_path / "c.xml"
    empty.write_text('<?xml version="1.0"?><coverage/>')
    monkeypatch.setattr(sys, "argv", ["x", str(empty)])
    assert guard.main() == 1


# ── check_complexity ──────────────────────────────────────────────────────


def _branches(name: str, ways: int) -> str:
    """A function with so many ways through it."""
    return f"def {name}(x):\n" + "    if x:\n        x += 1\n" * (ways - 1) + "    return x\n"


@pytest.mark.parametrize(
    ("ways", "known", "result", "said"),
    [
        (15, {}, 0, "OK"),
        (16, {}, 1, "a.py:f: 16 ways"),
        (16, {"a.py:f": 16}, 0, "OK"),
        (17, {"a.py:f": 16}, 1, "grew from 16 to 17"),
        (16, {"a.py:f": 20}, 1, "set it to 16"),
        (15, {"a.py:f": 16}, 1, "remove it"),
    ],
)
def test_complexity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    ways: int,
    known: dict[str, int],
    result: int,
    said: str,
) -> None:
    """A new function above the limit, one that grew, and an entry no longer needed."""
    # only requirements_test.txt has it: the jobs for other versions of Home Assistant do not
    pytest.importorskip("ruff")
    guard = _load("check_complexity")
    (tmp_path / "a.py").write_text(_branches("f", ways))
    monkeypatch.setattr(guard, "COMPONENT", tmp_path)
    monkeypatch.setattr(guard, "KNOWN", known)
    assert guard.main() == result
    assert said in capsys.readouterr().out


# ── check_direction ───────────────────────────────────────────────────────

_COORDINATOR = """
class StorageCoordinator:
    def __init__(self) -> None:
        self.a = A(self)
        self.b = b.B(self)

    async def async_orphans(self, days: int) -> int:
        \"\"\"Passed on.\"\"\"
        return await self.b.async_orphans(days)

    def busy(self) -> bool:
        return self.entry.state.busy()
"""
_A = """
class A:
    def __init__(self, coordinator) -> None:
        self._c = coordinator
        self.part = Part(coordinator)

    def go(self) -> None:
        self._c.b.orphans()
"""
_PART = """
class Part:
    def read(self) -> None:
        self._c.a.part.read()
"""


@pytest.mark.parametrize(
    ("b", "circle"),
    [
        ("self._c.a.go()", "a.py -> b.py -> a.py"),
        ("self._c.a.go(self._c.a.part.read())", "a.py -> b.py -> a.py"),
        ("self._c.a.part.read()", None),
        ("self._c.store.a.go()", None),
    ],
)
def test_services_in_a_circle_are_refused(tmp_path: Path, b: str, circle: str | None) -> None:
    """A needs B and B needs A is refused; a part of A that needs nobody is not."""
    guard = _load("check_direction")
    (tmp_path / "coordinator.py").write_text(_COORDINATOR)
    (tmp_path / "a.py").write_text(_A)
    (tmp_path / "part.py").write_text(_PART)
    (tmp_path / "b.py").write_text(f"class B:\n    def go(self) -> None:\n        {b}\n")
    found = guard.problems(tmp_path, {"async_orphans"})
    assert [circle in line for line in found] == ([True] if circle else [])


def test_a_method_that_only_passes_on_is_refused(tmp_path: Path) -> None:
    """Such a method is named, and so is an entry of the list that is no longer needed."""
    guard = _load("check_direction")
    (tmp_path / "coordinator.py").write_text(_COORDINATOR)
    (tmp_path / "a.py").write_text("class A:\n    pass\n")
    (tmp_path / "b.py").write_text("class B:\n    pass\n")
    found = guard.problems(tmp_path, {"gone"})
    assert len(found) == 2
    assert "async_orphans only passes" in found[0]
    assert "gone is not needed" in found[1]


# ── check_silent_excepts ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("handler", "result"),
    [
        ("except Exception:\n        pass", 1),
        ("except Exception:\n        return None", 1),
        ("except:\n        return 0", 1),
        ("except (ValueError, BaseException):\n        ...", 1),
        ("except Exception as err:\n        _LOGGER.debug('no: %s', err)\n        return None", 0),
        ("except Exception:\n        raise", 0),
        ("except (TypeError, ValueError):\n        return None", 0),
    ],
)
def test_silent_excepts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, handler: str, result: int
) -> None:
    guard = _load("check_silent_excepts")
    component = tmp_path / "custom_components" / "storage_manager"
    component.mkdir(parents=True)
    (component / "mod.py").write_text(f"def f():\n    try:\n        g()\n    {handler}\n")
    monkeypatch.setattr(guard, "COMPONENT", component)
    assert guard.main() == result


# ── check_private_data ────────────────────────────────────────────────────

# put together at run time, so this file does not trip the check itself
HOME = ".".join(["192", "168", "17", "4"])
LAN = ".".join(["10", "1", "2", "3"])
PIN = ".".join(["1", "7", "12", "25"])
MAIL = "@".join(["someone", "example-home.de"])


def test_private_data_an_address_and_a_mail_are_found() -> None:
    guard = _load("check_private_data")
    assert guard.check([("docs/x.md", f"the robot is at {HOME}")]) == [
        f"docs/x.md: IP address: {HOME}"
    ]
    assert guard.check([("docs/x.md", f"version {PIN} at {LAN}")]) == [
        f"docs/x.md: IP address: {PIN}",
        f"docs/x.md: IP address: {LAN}",
    ]
    assert guard.check([("docs/x.md", f"write to {MAIL}")]) != []


def test_private_data_a_pinned_version_is_no_address() -> None:
    guard = _load("check_private_data")
    assert guard.check([("requirements_ci.txt", f"actionlint-py=={PIN}")]) == []
    assert guard.check([("requirements_ci.txt", f"tool >= {PIN}")]) == []
    # documentation addresses stay allowed
    assert guard.check([("docs/x.md", "e.g. 192.0.2.10")]) == []


# ── generate_panel_types ──────────────────────────────────────────────────

_ANSWERS = """
class Kept(TypedDict, total=False):
    days: Required[int | None]
    names: list[str]

Span = TypedDict("Span", {"from": int})

class Shown(Kept):
    spans: NotRequired[dict[str, Span]]
    kind: Literal["a", "b"]
    pair: tuple[str, float]
"""
_COMMANDS = """
from . import answers

async def _shown(hass, c, msg) -> answers.Shown | None:
    return None

def async_setup(hass) -> None:
    _register(hass, {"type": f"{DOMAIN}/shown"}, _shown)
"""


def test_the_panels_types_follow_the_python_types(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each kind of type is translated, and a file that is old is refused."""
    made = _load("generate_panel_types")
    (tmp_path / "answers.py").write_text(_ANSWERS)
    (tmp_path / "websocket_api.py").write_text(_COMMANDS)
    text = made.generated(tmp_path)
    for line in (
        "  shown: AnswersShown | null;",
        "export interface AnswersShown extends AnswersKept {",
        "  spans?: Record<string, AnswersSpan>;",
        '  kind: "a" | "b";',
        "  pair: [string, number];",
        "  days: number | null;",
        "  names?: Array<string>;",
        "  from: number;",
    ):
        assert line in text.splitlines(), text
    monkeypatch.setattr(made, "COMPONENT", tmp_path)
    monkeypatch.setattr(made, "TARGET", tmp_path / "api.d.ts")
    made.TARGET.write_text(text)
    assert made.main(["--check"]) == 0
    (tmp_path / "answers.py").write_text(_ANSWERS.replace("names", "called"))
    assert made.main(["--check"]) == 1
    assert "is old" in capsys.readouterr().out
    (tmp_path / "answers.py").write_text(_ANSWERS.replace("list[str]", "Elsewhere[str]"))
    assert made.main([]) == 1
    assert "cannot translate" in capsys.readouterr().out
