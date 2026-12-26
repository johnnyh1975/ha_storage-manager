#!/usr/bin/env python3
"""Draw the overview charts of docs/comparison.md from its own tables.

Run it after changing a mark (✓, ◐ or –) in one of the tables:

    python3 scripts/comparison_charts.py

The marks are read from the tables, so the charts cannot say something else.
"""

from __future__ import annotations

from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "docs" / "comparison.md"
IMAGES = ROOT / "docs" / "images"

DATABASE = ("Seeing what fills it", "Deciding", "Acting", "Safety")
BEYOND = ("Beyond the database",)

# Short names for rows whose name in the table is too long for a chart.
SHORT = {
    "Statistics check (unit, state class, missing and duplicate hours)": "Statistics check",
    "A nightly purge that does not get through": "Notices a stuck nightly purge",
    "Recommendations with a reason and the saving": "Recommendations with reason",
    "Usage protection (dashboards, automations, helpers, Energy dashboard)": "Protects what is in use",
    "Programs outside Home Assistant that use an entity": "Use by outside programs",
    "Explain why a retention applies to one entity": "Explains which rule applies",
    "Days to keep taken from the longest graph": "Days from the longest graph",
    "Check all rules for ones without effect or in each other's way": "Checks the rules themselves",
    "Retention rules by name pattern": "Retention by name pattern",
    "Statistics back from a damaged database, a backup or another database": "Statistics from an old file",
    "Rename an entity with its references": "Rename with references",
    "Retention per device or integration": "Retention per device",
    "Retention by kind of sensor, new sensors automatically": "Retention by kind of sensor",
    "Attributes kept shorter than the states": "Attributes kept shorter",
    "Events: delete by type, retention per type": "Events by type",
    "Don't record, without editing YAML": "Don't record, without YAML",
    "Dead entities (disable, delete history, check afterwards)": "Dead entities",
    "Statistic to its successor after a device swap": "Statistic after a device swap",
    "Attributes no history uses any more (a purge leaves them)": "Unused attributes",
    "Make the database file smaller (repack)": "Repack the database file",
    "Keeps Home Assistant's nightly purge on": "Nightly purge stays on",
    "Integrity check before writing (SQLite)": "Integrity check first",
    "Typed confirmation for large deletions": "Typed confirmation",
    "Cleaning up caches, logs, Docker images": "Caches, logs, Docker images",
    "Emergency path for a full disk": "Emergency path, full disk",
    "View for users who are not administrators": "View for non-administrators",
}

THEMES = {
    "light": {
        "bg": "#ffffff",
        "ink": "#1f2328",
        "muted": "#59636e",
        "line": "#d1d9e0",
        "mark": "#0969da",
    },
    "dark": {
        "bg": "#0d1117",
        "ink": "#f0f6fc",
        "muted": "#9198a1",
        "line": "#3d444d",
        "mark": "#4493f8",
    },
}

# A cell that starts with this version in brackets, "✓ (2.1) ...", is not in a release yet.
BETA = "2.1"

WIDTH = 600
LABEL = 230
ROW = 28
HEAD = 182
RIGHT = 52
SECTION = 38


def read_table(text: str, heading: str) -> tuple[list[str], list[tuple[str, list[str]]]]:
    """The tools and, per row, the mark each cell of the table below a heading starts with."""
    lines = iter(text.split(f"# {heading}\n", 1)[1].splitlines())
    table: list[list[str]] = []
    for line in lines:
        if line.startswith("|"):
            table.append([cell.strip() for cell in line[1:-1].split("|")])
        elif table:
            break
    rows = []
    for name, *cells in table[2:]:
        marks = [cell[:1] + (BETA if cell[1:].startswith(f" ({BETA})") else "") for cell in cells]
        if unknown := {mark[:1] for mark in marks} - set("✓◐–"):
            raise SystemExit(f"{heading}, {name}: unknown mark {unknown}")
        rows.append((name, marks))
    return table[0][1:], rows


def draw_mark(mark: str, x: float, y: float, color: dict[str, str]) -> str:
    """Yes is a full circle, partly a half one, not found a short line."""
    if mark.endswith(BETA):
        label = f'<text x="{x + 11}" y="{y + 5}" font-size="14" font-weight="600" fill="{color["ink"]}">{BETA}</text>'
        return draw_mark(mark[:1], x, y, color) + label
    if mark == "✓":
        return f'<circle cx="{x}" cy="{y}" r="8" fill="{color["mark"]}"/>'
    if mark == "◐":
        return (
            f'<circle cx="{x}" cy="{y}" r="7" fill="none" stroke="{color["mark"]}" stroke-width="2"/>'
            f'<path d="M{x} {y - 7}a7 7 0 0 0 0 14z" fill="{color["mark"]}"/>'
        )
    return f'<path d="M{x - 4} {y}h8" stroke="{color["muted"]}" stroke-width="2"/>'


def draw(text: str, headings: tuple[str, ...], title: str, color: dict[str, str]) -> str:
    """One chart: tools as columns, functions as rows, a block per table."""
    tables = {heading: read_table(text, heading) for heading in headings}
    tools = max((names for names, _ in tables.values()), key=len)
    step = (WIDTH - LABEL - RIGHT) / len(tools)
    column = {tool: round(LABEL + step * (i + 0.5), 1) for i, tool in enumerate(tools)}
    body = []
    for tool, x in column.items():
        weight = "600" if tool == "Storage Manager" else "400"
        body.append(
            f'<text transform="translate({x + 5} {HEAD - 10}) rotate(-64)" font-weight="{weight}" '
            f'fill="{color["ink"]}">{escape(tool)}</text>'
        )
    y = HEAD
    for heading, (names, rows) in tables.items():
        if len(tables) > 1:
            y += SECTION
            body.append(
                f'<text x="16" y="{y - 11}" font-weight="600" fill="{color["ink"]}">{escape(heading)}</text>'
            )
        for name, marks in rows:
            middle = y + ROW / 2
            body.append(f'<path d="M16 {y}H{WIDTH - 16}" stroke="{color["line"]}"/>')
            body.append(
                f'<text x="16" y="{middle + 5}" fill="{color["ink"]}">{escape(SHORT.get(name, name))}</text>'
            )
            body += [
                draw_mark(mark, column[tool], middle, color)
                for tool, mark in zip(names, marks, strict=True)
            ]
            y += ROW
    y += 30
    x = 16
    for mark, meaning, width in (("✓", "yes", 62), ("◐", "partly", 82), ("–", "not found", 102)):
        body.append(draw_mark(mark, x + 8, y, color))
        body.append(f'<text x="{x + 22}" y="{y + 5}" fill="{color["muted"]}">{meaning}</text>')
        x += width
    if any(len(names) < len(tools) for names, _ in tables.values()):
        body.append(
            f'<text x="{x + 8}" y="{y + 5}" fill="{color["muted"]}">empty: not compared</text>'
        )
    if any(
        mark.endswith(BETA) for _, rows in tables.values() for _, marks in rows for mark in marks
    ):
        y += 24
        body.append(
            f'<text x="16" y="{y + 5}" fill="{color["muted"]}">{BETA} beside a mark: only in the beta so far</text>'
        )
    height = y + 24
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" height="{height}" '
        f'role="img" font-family="-apple-system, BlinkMacSystemFont, Segoe UI, Noto Sans, Helvetica, Arial, '
        f'sans-serif" font-size="15">\n<title>{escape(title)}</title>\n'
        f'<rect width="{WIDTH}" height="{height}" rx="8" fill="{color["bg"]}"/>\n'
        + "\n".join(body)
        + "\n</svg>\n"
    )


def main() -> None:
    """Write both charts for the light and the dark theme."""
    text = PAGE.read_text(encoding="utf-8")
    for theme, color in THEMES.items():
        for name, headings, title in (
            ("database", DATABASE, "The database: which tool does what"),
            ("beyond", BEYOND, "Beyond the database: which tool does what"),
        ):
            path = IMAGES / f"comparison-{name}-{theme}.svg"
            path.write_text(draw(text, headings, title, color), encoding="utf-8")


if __name__ == "__main__":
    main()
