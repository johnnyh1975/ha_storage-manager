"""The values Home Assistant sent to InfluxDB: count them, save them, delete them.

Home Assistant marks each of its values with the tags ``domain`` and
``entity_id``. Only values with both are ever looked at: the copy of the
long-term statistics has neither, nor has what other programs write into the
same database. Where the user's ``influxdb:`` lines give every value a tag of
its own, values with another one there are a second Home Assistant's and stay.

What is counted, saved and deleted is chosen by one condition, written once
(``condition``). Values someone condensed themselves often keep both tags. They
stay: only the series Home Assistant names its values after are touched, and
only in the retention policy it writes to.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
import gzip
import json
from pathlib import Path
import re
import time
from typing import IO, Any

from homeassistant.components.sensor.const import DEVICE_CLASS_UNITS
from homeassistant.core import HomeAssistant

from . import undo
from .influx_client import (
    MEASUREMENT,
    InfluxClient,
    InfluxError,
    escaped,
    joined,
    quoted,
    quoted_text,
)

# the format of the Undo file: one a version without InfluxDB refuses
FORMAT = 3
KIND = "influx"
# read with one question, and written with one
PAGE = 10_000
_PLAIN = re.compile(r"[a-z0-9_]+")
# as measurement_attr names them: by entity, or by domain and kind
_BY_ENTITY = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+|[a-z0-9_]+__[a-z0-9_]+")
# the names in the examples of Home Assistant's documentation
_COMMON = {"state", "units"}
_NO_POLICY = "retention policy not supported"


@dataclass(frozen=True)
class Span:
    """A time of some entities of one domain.

    ``names``: the part of the entity ids behind the dot. ``but``: all of the
    domain except these.
    """

    domain: str
    names: tuple[str, ...]
    end: float
    start: float | None = None
    but: bool = False


@dataclass(frozen=True)
class Series:
    """The values of one entity under one name, and how many are meant."""

    span: Span
    measurement: str
    tags: tuple[tuple[str, str], ...]
    entity_id: str
    points: int


@dataclass
class Places:
    """Where the values are."""

    # the retention policy Home Assistant writes to, and the others
    policy: str
    others: list[str]
    # domain -> measurements of Home Assistant
    names: dict[str, list[str]] = field(default_factory=dict)
    # with its tags, but not named as it does: they stay
    foreign: list[str] = field(default_factory=list)

    @property
    def domains(self) -> list[str]:
        """The domains there are values of."""
        return sorted(self.names)


def naming(merged: Mapping[str, Any], units: Iterable[str]) -> Callable[[str, str], bool]:
    """Whether Home Assistant would give a measurement this name, for a domain.

    ``merged``: the ``influxdb:`` lines. ``units``: those in use here. A name
    from an earlier setting that is not recognised stays, which costs space only.
    """
    known = {str(u) for units_of in DEVICE_CLASS_UNITS.values() for u in units_of if u}
    known |= {*units, *_COMMON}
    parts = [merged]
    for key in ("component_config", "component_config_domain", "component_config_glob"):
        of = merged.get(key)
        parts += [p for p in of.values() if isinstance(p, dict)] if isinstance(of, dict) else []
    for part in parts:
        for key in ("override_measurement", "default_measurement"):
            if name := part.get(key):
                known.add(str(name))

    def named(name: str, domain: str) -> bool:
        own = _BY_ENTITY.fullmatch(name) and re.split(r"\.|__", name)[0] == domain
        return bool(own) or name == domain or name in known

    return named


def condition(span: Span, own: Mapping[str, str]) -> str:
    """The values meant, in InfluxQL. ``own``: the tags the user gives each value."""
    parts = [
        f"{quoted('domain')} = {quoted_text(span.domain)}",
        f"{quoted('entity_id')} != ''",
    ]
    names = [name for name in span.names if _PLAIN.fullmatch(name)]
    if len(names) != len(span.names):
        raise InfluxError("answer", "an entity id with other characters")
    if names:
        parts.append(
            f"{quoted('entity_id')} {'!~' if span.but else '=~'} /^(?:{'|'.join(names)})$/"
        )
    elif not span.but:
        raise InfluxError("answer", "no entity named")
    for key, value in sorted(own.items()):
        parts.append(f"({quoted(key)} = {quoted_text(value)} OR {quoted(key)} = '')")
    if span.start is not None:
        parts.append(f"time >= {int(span.start)}s")
    parts.append(f"time < {int(span.end)}s")
    return " AND ".join(parts)


async def async_places(client: InfluxClient, named: Callable[[str, str], bool]) -> Places:
    """The measurements that hold values of Home Assistant. ``named``: see ``naming``."""
    policy, others = await client.async_policies()
    found = Places(policy, others)
    foreign = set()
    for series in await client.async_query(f"SHOW TAG VALUES WITH KEY = {quoted('domain')}"):
        for _key, domain in series["values"]:
            name = str(series["name"])
            if name == MEASUREMENT or not _PLAIN.fullmatch(str(domain)):
                continue
            if named(name, str(domain)):
                found.names.setdefault(str(domain), []).append(name)
            else:
                foreign.add(name)
    found.foreign = sorted(foreign)
    return found


def _most(row: list[Any]) -> int:
    # a value is a number, a text or both; the time comes first
    return max((int(n) for n in row[1:] if n), default=0)


_COUNT = f"SELECT count({quoted('value')}), count({quoted('state')}), count({quoted('mean')}) FROM"


async def async_count(
    client: InfluxClient, places: Places, spans: list[Span], own: Mapping[str, str]
) -> list[Series]:
    """What the spans hold, series by series."""
    found: list[Series] = []
    mixed = set()
    for span in spans:
        if not (names := places.names.get(span.domain)):
            continue
        for series in await client.async_query(
            f"{_COUNT} {', '.join(map(quoted, names))} WHERE {condition(span, own)} GROUP BY *"
        ):
            tags = {k: str(v) for k, v in (series.get("tags") or {}).items() if v}
            points = sum(_most(row[:3]) for row in series["values"])
            if any((row[3] or 0) > _most(row[:3]) for row in series["values"]):
                # means without the values they were made of: someone condensed here
                mixed.add(str(series["name"]))
            if tags.get("domain") == span.domain and tags.get("entity_id") and points:
                found.append(
                    Series(
                        span=span,
                        measurement=str(series["name"]),
                        tags=tuple(sorted(tags.items())),
                        entity_id=f"{span.domain}.{tags['entity_id']}",
                        points=points,
                    )
                )
    places.foreign = sorted({*places.foreign, *mixed})
    return [s for s in found if s.measurement not in mixed]


async def async_oldest(
    client: InfluxClient, places: Places, spans: list[Span], own: Mapping[str, str]
) -> dict[str, float]:
    """Entity -> the time of the oldest of its values in the spans."""
    found: dict[str, float] = {}
    for span in spans:
        if not (names := places.names.get(span.domain)):
            continue
        for series in await client.async_query(
            f"SELECT {quoted('value')}, {quoted('state')} FROM {', '.join(map(quoted, names))} "
            f"WHERE {condition(span, own)} GROUP BY {quoted('entity_id')} ORDER BY time ASC LIMIT 1"
        ):
            entity_id = f"{span.domain}.{(series.get('tags') or {}).get('entity_id')}"
            at = float(series["values"][0][0])
            found[entity_id] = min(at, found.get(entity_id, at))
    return found


async def async_total(client: InfluxClient) -> int:
    """How many values the whole database holds, the copied statistics too."""
    return sum(
        _most(row)
        for series in await client.async_query(
            f"SELECT count({quoted('value')}), count({quoted('state')}), "
            f"count({quoted('mean')}) FROM /.*/"
        )
        for row in series["values"]
    )


def _tables(series: list[Series]) -> list[tuple[Span, str]]:
    return list(dict.fromkeys((s.span, s.measurement) for s in series))


async def async_whole(
    client: InfluxClient, places: Places, series: list[Series], own: Mapping[str, str]
) -> bool:
    """Whether a DELETE has to do without the name of the retention policy.

    InfluxDB 1.8 and 1.11 take none, and delete in every policy (1.13 takes it). Where another
    one holds such values too, nothing may be deleted: InfluxError "policies".
    """
    if not places.others:
        # one policy: the name says the same, for a server that takes it
        return True
    try:
        # a measurement that is not there, and a time before all others
        await client.async_delete(
            f"DELETE FROM {quoted(places.policy)}.{quoted('storage_manager_none')} WHERE time < 1s"
        )
    except InfluxError as err:
        if _NO_POLICY not in err.detail:
            raise
    else:
        return False
    for policy in places.others:
        for span, name in _tables(series):
            if await client.async_query(
                f"SELECT * FROM {quoted(policy)}.{quoted(name)} WHERE {condition(span, own)} LIMIT 1"
            ):
                raise InfluxError("policies", f"{policy}: {name}")
    return True


async def async_delete(
    client: InfluxClient,
    places: Places,
    series: list[Series],
    own: Mapping[str, str],
    stopped: Callable[[], bool],
) -> None:
    """Delete what was counted. ``stopped``: asked before each step."""
    whole = await async_whole(client, places, series, own)
    for span, name in _tables(series):
        if stopped():
            raise InfluxError("stopped")
        table = quoted(name) if whole else f"{quoted(places.policy)}.{quoted(name)}"
        await client.async_delete(f"DELETE FROM {table} WHERE {condition(span, own)}")


# ---- the Undo file -----------------------------------------------------


def _field(key: str, value: Any, kinds: set[str]) -> str:
    if isinstance(value, bool):
        return f"{escaped(key)}={'true' if value else 'false'}"
    if isinstance(value, str):
        said = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'{escaped(key)}="{said}"'
    # a whole number looks the same in an answer whichever of the two it is
    if "float" in kinds or isinstance(value, float):
        return f"{escaped(key)}={float(value)!r}"
    return f"{escaped(key)}={value}{'u' if 'unsigned' in kinds else 'i'}"


async def _async_kinds(client: InfluxClient, measurement: str) -> dict[str, set[str]]:
    kinds: dict[str, set[str]] = {}
    for series in await client.async_query(f"SHOW FIELD KEYS FROM {quoted(measurement)}"):
        for key, kind in series["values"]:
            kinds.setdefault(str(key), set()).add(str(kind))
    return kinds


def _put(out: IO[bytes], lines: list[dict[str, Any]]) -> None:
    out.write(b"".join(json.dumps(line).encode() + b"\n" for line in lines))


def _open(path: Path) -> IO[bytes]:
    path.parent.mkdir(parents=True, exist_ok=True)
    return gzip.open(path, "wb", compresslevel=5)  # type: ignore[return-value]


async def async_save(
    hass: HomeAssistant, client: InfluxClient, path: Path, series: list[Series], limit: int
) -> dict[str, Any]:
    """Write every value of the series to an Undo file; UndoError when that fails."""
    tmp = path.with_name(path.name + ".tmp")
    run = hass.async_add_executor_job
    kinds: dict[str, dict[str, set[str]]] = {}
    saved = 0
    try:
        out = await run(_open, tmp)
        try:
            head = {
                "kind": "header",
                "format": FORMAT,
                "created": time.time(),
                KIND: client.connection.target,
                "spec": {KIND: sorted({s.entity_id for s in series})},
            }
            await run(_put, out, [head])
            for one in series:
                if one.measurement not in kinds:
                    kinds[one.measurement] = await _async_kinds(client, one.measurement)
                async for lines in _async_lines(hass, client, one, kinds[one.measurement]):
                    await run(_put, out, [{"t": KIND, "l": line} for line in lines])
                    saved += len(lines)
                    if (await run(tmp.stat)).st_size > limit:
                        raise undo.UndoError("too_large")
            await run(_put, out, [{"kind": "end", "rows": {KIND: saved}}])
        finally:
            await run(out.close)
        if (await run(tmp.stat)).st_size > limit:
            raise undo.UndoError("too_large")
        if await run(_checked, tmp) != saved or saved < sum(s.points for s in series):
            raise undo.UndoError("not_verified")
        await run(tmp.replace, path)
    except BaseException as err:
        await run(lambda: tmp.unlink(missing_ok=True))
        if isinstance(err, OSError):
            raise undo.UndoError("no_space", type(err).__name__) from err
        raise
    return {"bytes": (await run(path.stat)).st_size, "rows": {KIND: saved}}


def _lines(
    one: Series, columns: list[str], rows: list[list[Any]], kinds: dict[str, set[str]]
) -> list[str]:
    tags, lines = dict(one.tags), []
    for row in rows:
        fields = [
            _field(key, value, kinds.get(key, set()))
            for key, value in zip(columns[1:], row[1:], strict=True)
            if value is not None
        ]
        lines.append(joined(one.measurement, tags, fields, int(row[0])))
    return lines


async def _async_lines(
    hass: HomeAssistant, client: InfluxClient, one: Series, kinds: dict[str, set[str]]
) -> AsyncIterator[list[str]]:
    tags = dict(one.tags)
    same = " AND ".join(f"{quoted(k)} = {quoted_text(v)}" for k, v in one.tags)
    span = one.span
    after = "" if span.start is None else f"AND time >= {int(span.start)}s "
    while True:
        # by nanoseconds: the time decides whether a value written again is the same one
        found = await client.async_query(
            f"SELECT * FROM {quoted(one.measurement)} WHERE {same} {after}"
            f"AND time < {int(span.end)}s GROUP BY * LIMIT {PAGE}",
            epoch="ns",
        )
        rows: list[list[Any]] = []
        columns: list[str] = []
        for series in found:
            # others can share all tags of this one and have one more
            if {k: str(v) for k, v in (series.get("tags") or {}).items() if v} == tags:
                rows, columns = series["values"], series["columns"]
        if rows:
            yield await hass.async_add_executor_job(_lines, one, columns, rows, kinds)
        if len(rows) < PAGE:
            return
        after = f"AND time > {int(rows[-1][0])} "


def _values(path: Path) -> Iterator[str]:
    """The lines of a file; UndoError when it is not whole."""
    head = ended = False
    count = 0
    for line in undo.read_lines(path):
        if line.get("kind") == "header":
            if line.get("format") != FORMAT:
                raise undo.UndoError("format", str(line.get("format")))
            head = True
        elif line.get("kind") == "end":
            ended = head and line.get("rows") == {KIND: count}
        else:
            count += 1
            yield str(line["l"])
    if not ended:
        raise undo.UndoError("incomplete")


def _checked(path: Path) -> int:
    return sum(1 for _line in _values(path))


def describe(path: Path) -> dict[str, Any]:
    """What a file would bring back (blocking)."""
    if not path.is_file():
        raise undo.UndoError("missing")
    count = _checked(path)
    head = undo.head(path)
    return {
        "created": float(head["created"]),
        "target": str(head[KIND]),
        "entities": [str(e) for e in head["spec"][KIND]],
        "points": count,
        "bytes": path.stat().st_size,
    }


def _next(values: Iterator[str]) -> list[str]:
    return [line for _i, line in zip(range(PAGE), values, strict=False)]


async def async_restore(hass: HomeAssistant, client: InfluxClient, path: Path) -> int:
    """Write the values of a file again; one that is there is replaced by itself."""
    values, sent = _values(path), 0
    while lines := await hass.async_add_executor_job(_next, values):
        await client.async_write(lines, "ns")
        sent += len(lines)
    return sent
