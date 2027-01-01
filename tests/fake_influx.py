"""A small InfluxDB for the tests: versions 1, 2 and 3 as Storage Manager uses them.

Behaves as the real servers did when the calls were tried on them (1.13.2,
2.10.3 and 3 Core 3.12.4). It keeps the points of our own measurement by hour, and the lines of the others as
they came.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
import re
from typing import Any

from aiohttp import web
from aiohttp.test_utils import TestServer

from custom_components.storage_manager.influx_client import EXTRA, MEASUREMENT, VALUES
from custom_components.storage_manager.influx_points import _HELD, _TEXT

VERSIONS = {1: "1.13.2", 2: "v2.10.3", 3: "3.12.4"}
LINE = re.compile(rf"^{MEASUREMENT},statistic_id=(\S+) (.*) (\d+)$")
RANGE = re.compile(r"time >= (-?\d+)s AND time < (-?\d+)s")
KINDS = {float: "float", int: "integer", str: "string", bool: "boolean"}


def _typed(rows: list[Any], key: str, kind: str | None, fields: dict[str, Any]) -> Any:
    """A field as one type; without a type InfluxQL takes the first there is."""
    if kind is None:
        types = [KINDS[type(f[key])] for _t, f, _w in rows if key in f]
        kind = next((k for k in ("float", "integer", "string", "boolean") if k in types), None)
    value = fields.get(key)
    if value is None:
        return None
    here = KINDS[type(value)]
    return value if here == kind or {here, kind} == {"integer", "float"} else None


# as 2.10.3 names them; 1.13.2 has two write limits more, 3 Core only the three it needs
RETENTION = ["name", "duration", "shardGroupDuration", "replicaN", "default"]


@dataclass
class FakeInflux:
    """One server; what it holds and how it is to behave are plain attributes."""

    major: int
    # user -> password (version 1), or the tokens (2 and 3); empty: asks nobody
    users: dict[str, str] = field(default_factory=dict)
    tokens: set[str] = field(default_factory=set)
    admins: set[str] = field(default_factory=set)
    # database -> statistic -> hour -> fields
    data: dict[str, dict[str, dict[int, dict[str, Any]]]] = field(default_factory=dict)
    retention: str = "0s"
    # another organization has a bucket of the same name
    twin: bool = False
    # version 2: no first user yet
    fresh: bool = False
    # a query over more seconds than this fails, as with version 3 Core
    longest: float | None = None
    # takes the points of these statistics without keeping them
    loses: set[str] = field(default_factory=set)
    # does not take a line with one of these; the others of the same write are kept
    refuses: set[str] = field(default_factory=set)
    # the first value of a field decides what it holds, as with the real ones
    typed: bool = False
    # shard -> (start, end, bytes), for every database; None: it does not say
    shards: dict[str, tuple[str, str, int]] | None = None
    # says it deleted, and did not
    keeps_all: bool = False
    # other retention policies -> their lines; up to 1.11 a DELETE cannot name one
    policies: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    takes_policy: bool = True
    # version 2: the bucket its InfluxQL reads under a name, when it is another one
    mapped: dict[str, str] = field(default_factory=dict)
    # version 1: max-row-limit cuts longer answers off
    rows: int | None = None
    # what others wrote: (precision, line)
    lines: list[tuple[str, str]] = field(default_factory=list)
    # part of a path or query -> (status, body) answered instead
    broken: dict[str, tuple[int, str]] = field(default_factory=dict)
    # lines received per write, the queries, and everything as "METHOD path"
    writes: list[int] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    server: TestServer | None = None
    # version 2: token made -> what it may
    rights: dict[str, set[str]] = field(default_factory=dict)

    async def start(self) -> str:
        """Listen on a free port of this machine; returns the address."""
        app = web.Application()
        app.router.add_route("*", "/{path:.*}", self._answer)
        self.server = TestServer(app, host="127.0.0.1")
        await self.server.start_server()
        return self.url

    @property
    def url(self) -> str:
        """The address."""
        assert self.server is not None
        return str(self.server.make_url("")).rstrip("/")

    async def stop(self) -> None:
        """No longer reachable."""
        assert self.server is not None
        await self.server.close()

    # ---- answers --------------------------------------------------------

    def _who(self, request: web.Request) -> str | None:
        """User or token of the request; None: not signed in as anyone known."""
        kind, _, value = request.headers.get("Authorization", "").partition(" ")
        if kind == "Basic":
            user, _, password = base64.b64decode(value).decode().partition(":")
            return user if self.users.get(user) == password else None
        return value if value in self.tokens else None

    async def _answer(self, request: web.Request) -> web.Response:
        path = request.path
        form = await request.post() if path == "/query" and request.method == "POST" else {}
        query = str(form.get("q") or request.query.get("q") or "")
        self.calls.append(f"{request.method} {path}")
        for part, (status, body) in self.broken.items():
            if part in path or part in query:
                return web.Response(status=status, text=body)
        who = self._who(request)
        asks = bool(self.users if self.major == 1 else self.tokens)
        version = {"X-Influxdb-Version": VERSIONS[self.major]}
        if path == "/ping":
            if self.major == 3:
                if asks and who is None:
                    return web.Response(status=401, headers={"cluster-uuid": "x"})
                return web.json_response({"version": VERSIONS[3]}, headers=version)
            return web.Response(status=204, headers=version)
        if path == "/api/v2/setup" and self.major == 2:
            return await self._setup(request)
        if asks and who is None:
            return web.json_response({"error": "authorization failed"}, status=401)
        if path == "/query":
            self.queries.append(query)
            return self._query(query, str(request.query.get("db") or ""), who)
        if path in ("/write", "/api/v2/write"):
            database = request.query.get("db") or request.query.get("bucket") or ""
            return self._write(database, await request.text(), request.query.get("precision", "ns"))
        if path == "/metrics" and self.major == 2:
            return web.Response(text=self._metrics())
        if path == "/debug/vars" and self.major == 1:
            return web.json_response(self._vars())
        if path == "/api/v2/query":  # only Home Assistant's own dialog asks this way
            return web.Response(text="", content_type="text/csv")
        if self.major == 2:
            return await self._v2(request, who)
        if path == "/api/v3/configure/database" and self.major == 3:
            if request.method == "GET":
                return web.json_response([{"iox::database": name} for name in self.data])
            name = (await request.json())["db"]
            status = 409 if name in self.data else 200
            self.data.setdefault(name, {})
            return web.Response(status=status)
        return web.Response(status=404, text="page not found")

    def _metrics(self) -> str:
        sizes = [
            f'storage_shard_disk_size{{bucket="b-{name}",engine="tsm1",id="{shard}",path="x"}} {size}'
            for name in (*self.data, "another")
            for shard, (_start, _end, size) in (self.shards or {}).items()
        ]
        return "\n".join(["# TYPE storage_shard_disk_size gauge", *sizes, "go_threads 8"])

    def _vars(self) -> dict[str, Any]:
        found: dict[str, Any] = {"system": {"uptime": 6}, "cmdline": ["influxd"]}
        for name in (*self.data, "_internal"):
            for shard, (_start, _end, size) in (self.shards or {}).items():
                found[f"shard:/{name}/{shard}"] = {
                    "name": "shard",
                    "tags": {"database": name, "id": shard},
                    "values": {"diskBytes": size, "writeReq": 0},
                }
        return found

    async def _setup(self, request: web.Request) -> web.Response:
        if request.method == "GET":
            return web.json_response({"allowed": self.fresh})
        entered = await request.json()
        self.fresh = False
        self.tokens.add("first")
        self.admins.add("first")
        self.data[entered["bucket"]] = {}
        return web.json_response({"auth": {"token": "first"}}, status=201)

    async def _v2(self, request: web.Request, who: str | None) -> web.Response:
        path = request.path
        if path == "/api/v2/buckets" and request.method == "GET":
            name = request.query["name"]
            found = (
                [
                    {
                        "id": f"b-{name}",
                        "name": name,
                        "orgID": "org1",
                        "retentionRules": [
                            {
                                "type": "expire",
                                "everySeconds": 3600 * int(self.retention.partition("h")[0])
                                if "h" in self.retention
                                else 0,
                                "shardGroupDurationSeconds": 604800,
                            }
                        ],
                    }
                ]
                if name in self.data
                else []
            )
            if self.twin and not {"org", "orgID"} & request.query.keys():
                # of another organization, and first in the list
                found.insert(0, {"id": "x", "name": name, "orgID": "x", "retentionRules": []})
            return web.json_response({"buckets": found})
        if path == "/api/v2/dbrps":
            name = request.query["db"]
            way = {"bucketID": f"b-{self.mapped.get(name, name)}", "default": True}
            return web.json_response({"content": [way] if request.query["orgID"] == "org1" else []})
        if path == "/api/v2/orgs":
            orgs = [{"id": "org1", "name": "home"}] if who in self.admins else []
            return web.json_response({"orgs": orgs})
        if path.startswith("/api/v2/authorizations"):
            if who not in self.admins:
                return web.json_response({"code": "unauthorized"}, status=401)
            if request.method == "DELETE":
                self.tokens.discard(path.rpartition("/")[2])
                return web.Response(status=204)
            new = f"made{len(self.tokens)}"
            asked = (await request.json())["permissions"]
            self.rights[new] = {p["action"] for p in asked}
            self.tokens.add(new)
            return web.json_response({"id": new, "token": new}, status=201)
        name = (await request.json())["name"]
        self.data[name] = {}
        return web.json_response({"id": f"b-{name}", "name": name, "orgID": "org1"}, status=201)

    def _write(self, database: str, body: str, precision: str) -> web.Response:
        if database not in self.data:
            return web.json_response({"error": f'database not found: "{database}"'}, status=404)
        lines = [found for text in body.splitlines() if (found := LINE.match(text))]
        self.writes.append(len(lines))
        others = [text for text in body.splitlines() if text and not LINE.match(text)]
        if refused := [text for text in others if any(part in text for part in self.refuses)]:
            self.lines += [(precision, text) for text in others if text not in refused]
            return web.Response(status=400, text='{"error":"partial write: field type conflict"}')
        if self.typed and (said := self._conflict(precision, others)):
            return said
        self.lines += [(precision, text) for text in others]
        for statistic_id, fields, at in (found.groups() for found in lines):
            if statistic_id in self.loses:
                continue
            values: dict[str, Any] = {}
            for pair in fields.split(","):
                key, _, value = pair.partition("=")
                values[key] = value.strip('"') if key == "unit" else float(value)
            hours = self.data[database].setdefault(statistic_id, {})
            hours.setdefault(int(at), {}).update(values)
        return web.Response(status=204)

    def _conflict(self, precision: str, texts: list[str]) -> web.Response | None:
        """The answer to values of another type; version 3 keeps none of the write."""
        held = {(p[0], k): KINDS[type(v)] for p in self.points() for k, v in p[2].items()}
        good, bad = [], []
        for text in texts:
            ((name, _tags, fields, _when),) = self.points([(precision, text)])
            for key, value in fields.items():
                here = KINDS[type(value)]
                if here != held.setdefault((name, key), here):
                    bad.append((name, key, here, held[(name, key)]))
                    break
            else:
                good.append((precision, text))
        if not bad:
            return None
        name, key, sent, was = bad[0]
        if self.major == 3:
            kind = "iox::column_type::field::"
            message = (
                "write buffer error: line protocol parse failed: invalid column type for column "
                f"'{key}', expected {kind}{was}, got {kind}{sent}"
            )
            return web.json_response({"code": "invalid", "message": message}, status=400)
        self.lines += good
        message = (
            f'partial write: field type conflict: input field "{key}" on measurement "{name}" '
            f"is type {sent}, already exists as type {was} dropped={len(bad)}"
        )
        if self.major == 1:
            return web.json_response({"error": message}, status=400)
        message = f"failure writing points to database: {message}"
        said = {"code": "unprocessable entity", "message": message}
        return web.json_response(said, status=422)

    def points(
        self, lines: list[tuple[str, str]] | None = None
    ) -> list[tuple[str, dict[str, str], dict[str, Any], int]]:
        """What others wrote: measurement, tags, fields and nanoseconds, one per point."""
        found: dict[tuple[str, int], tuple[str, dict[str, str], dict[str, Any], int]] = {}
        for precision, text in self.lines if lines is None else lines:
            head, _, at = text.rpartition(" ")
            series, fields = re.split(r"(?<!\\) ", head, maxsplit=1)
            name, *tags = [re.sub(r"\\([ ,=])", r"\1", p) for p in re.split(r"(?<!\\),", series)]
            values: dict[str, Any] = {}
            for key, said in re.findall(r"([^,=]+)=(\"(?:[^\"\\]|\\.)*\"|[^,]+)", fields):
                if said.startswith('"'):
                    values[key] = re.sub(r"\\(.)", r"\1", said[1:-1])
                elif said in ("true", "false"):
                    values[key] = said == "true"
                else:
                    values[key] = int(said[:-1]) if said.endswith("i") else float(said)
            when = int(at) * {"s": 10**9, "ms": 10**6, "us": 1000, "u": 1000, "ns": 1}[precision]
            before = found.get((series, when))
            both = {**(before[2] if before else {}), **values}
            found[(series, when)] = (name, dict(t.split("=", 1) for t in tags), both, when)
        return sorted(found.values(), key=lambda p: (p[3], p[0], sorted(p[1].items())))

    @staticmethod
    def _holds(
        query: str, tags: dict[str, str], when: int, fields: dict[str, Any] | None = None
    ) -> bool:
        """Whether a point is meant by the WHERE of a query."""
        where = re.split(" GROUP BY| LIMIT ", query.partition(" WHERE ")[2])[0]
        if _HELD in where:
            assert fields is not None, "fields not supported in WHERE clause during deletion"
            if "value" not in fields and not isinstance(fields.get("state"), str):
                return False
            where = where.replace(f" AND {_HELD}", "")
        if _TEXT in where:
            if not isinstance((fields or {}).get("state"), str):
                return False
            where = where.replace(f" AND {_TEXT}", "")
        for part in where.split(" AND "):
            if at := re.fullmatch(r"time (>=|<|>) (-?\d+)(s?)", part):
                limit = int(at[2]) * (10**9 if at[3] else 1)
                good = {">=": when >= limit, "<": when < limit, ">": when > limit}[at[1]]
            else:
                good = False
                for one in part.strip("()" if " OR " in part else "").split(" OR "):
                    key, how, value = re.fullmatch(r'"(.+?)"::tag (=~|!~|!=|=) (.*)', one).groups()
                    has = tags.get(key, "")
                    if "~" in how:
                        good |= bool(re.search(value.strip("/"), has)) is (how == "=~")
                    else:
                        good |= (has == value.strip("'")) is (how == "=")
            if not good:
                return False
        return True

    def _raw(self, query: str) -> list[dict[str, Any]] | None:
        """The questions about values of others; None: it is not one."""
        if named := re.search(r' FROM "([^"]+)"\."', query):
            # with the retention policy
            plain = query.replace(f'"{named[1]}".', "", 1)
            if query.startswith("DELETE") and not self.takes_policy:
                raise LookupError("retention policy not supported")
            if named[1] == "autogen":
                return self._raw(plain) if plain[0] != "D" else self._delete(plain, [self.lines])
            of = self.policies[named[1]]
            if plain.startswith("DELETE"):
                return self._delete(plain, [of])
            name = re.search(r'FROM "(.*?)" WHERE', plain)[1]
            held = [p for p in self.points(of) if p[0] == name and self._holds(plain, p[1], p[3])]
            return [{"name": name, "columns": ["time"], "values": [[held[0][3]]]}] if held else []
        if query.startswith("DELETE"):
            return self._delete(query, [self.lines, *self.policies.values()])
        points = self.points()
        names = sorted({p[0] for p in points})
        if query == 'SHOW TAG VALUES WITH KEY = "domain"':
            pairs = {
                n: {p[1]["domain"] for p in points if p[0] == n and "domain" in p[1]} for n in names
            }
            return [
                {
                    "name": n,
                    "columns": ["key", "value"],
                    "values": [["domain", d] for d in sorted(ds)],
                }
                for n, ds in pairs.items()
                if ds
            ]
        if found := re.fullmatch(r"SHOW (FIELD|TAG) KEYS(?: FROM (.*))?", query):
            out = []
            for name in re.findall(r'"([^"]+)"', found[2] or "") or sorted({p[0] for p in points}):
                here = [p for p in points if p[0] == name]
                keys = (
                    {(k,) for p in here for k in p[1]}
                    if found[1] == "TAG"
                    else {(k, KINDS[type(v)]) for p in here for k, v in p[2].items()}
                )
                if keys:
                    out.append({"name": name, "columns": ["key"], "values": sorted(keys)})
            return out
        if query.startswith('SELECT "value"::float, "state"::string FROM') and "LIMIT" not in query:
            asked = re.findall(r'"([^"]+)"', query.partition(" FROM ")[2].partition(" WHERE ")[0])
            kept: dict[tuple[str, str], dict[str, Any]] = {}
            for name, tags, fields, when in points:
                here = (fields.get("value"), fields.get("state"))
                if name in asked and self._holds(query, tags, when) and here != (None, None):
                    one = kept.setdefault(
                        (name, str(tags)),
                        {"name": name, "tags": {"other": "", **tags}, "values": []},
                    )
                    one["values"].append([when, *here])
            return [{**one, "columns": ["time", "value", "state"]} for one in kept.values()]
        if one := re.match(r'SELECT last\("(\w+)"\) FROM (.+) WHERE time >= (\d+)s ', query):
            asked = names if one[2] == "/.*/" else re.findall(r'"([^"]+)"', one[2])
            texts = {
                isinstance(p[2][one[1]], str) for p in points if p[0] in asked and one[1] in p[2]
            }
            if self.major == 3 and len(texts) > 1:
                raise LookupError("internal: expected 1 selector expression, got 0")
            newest: dict[tuple[str, str, str], list[Any]] = {}
            for name, tags, fields, when in points:
                if name in asked and one[1] in fields and when >= int(one[3]) * 10**9:
                    key = (name, tags.get("domain", ""), tags.get("entity_id", ""))
                    newest[key] = [when // 10**9, fields[one[1]]]
            return [
                {
                    "name": n,
                    "tags": {"domain": d, "entity_id": e},
                    "columns": ["time", "last"],
                    "values": [last],
                }
                for (n, d, e), last in newest.items()
            ]
        if query.startswith('SELECT "value"::float') and "ORDER BY time DESC" in query:
            asked = re.search(r' FROM "(.*)" WHERE ', query)[1]
            plain = query.replace(" ORDER BY time DESC", "")
            held = [p for p in points if p[0] == asked and self._holds(plain, p[1], p[3])]
            rows = [
                [p[3] // 10**9, p[2].get("value"), p[2].get("state")]
                for p in held
                if "value" in p[2] or "state" in p[2]
            ]
            made = {"name": asked, "columns": ["time", "value", "state"], "values": rows[-1:]}
            return [made] if rows else []
        if query.startswith('SELECT "value"::float, "state"::string FROM'):
            asked = re.findall(r'"([^"]+)"', query.partition(" FROM ")[2].partition(" WHERE ")[0])
            first: dict[tuple[str, str], int] = {}
            for name, tags, _fields, when in points:
                if name in asked and self._holds(query, tags, when):
                    first.setdefault((name, tags["entity_id"]), when)
            return [
                {
                    "name": n,
                    "tags": {"entity_id": e},
                    "columns": ["time", "value", "state"],
                    "values": [[when // 10**9, 1, None]],
                }
                for (n, e), when in first.items()
            ]
        found = re.match(r"SELECT (\*.*?|count\(.*?\)) FROM (.*?)(?: WHERE| GROUP|$)", query)
        if not found or MEASUREMENT in found[2]:
            return None
        # field, type (None: the first of numbers and texts, as InfluxQL does)
        asked_fields = re.findall(r'"([^"]+)"(?:::(\w+))?(?: AS "([^"]+)")?', found[1])
        asked = names if found[2] == "/.*/" else re.findall(r'"([^"]+)"', found[2])
        groups: dict[tuple[str, str], list[Any]] = {}
        for name, tags, fields, when in points:
            if name in asked and (" WHERE " not in query or self._holds(query, tags, when, fields)):
                key = str(tags) if "GROUP BY *" in query else tags.get("entity_id", "") + "x"
                if " GROUP BY " not in query:
                    key = ""
                groups.setdefault((name, key), []).append((tags, fields, when))
        out = []
        for (name, key), rows in sorted(groups.items()):
            if found[1][0] == "*":
                every = sorted({k for _t, f, _w in rows for k in f})
                columns = [*every, *(alias for _k, _kind, alias in asked_fields)]
                limit = int(query.rpartition(" LIMIT ")[2])
                values = [
                    [
                        w,
                        *(_typed(rows, c, None, f) for c in every),
                        *(_typed(rows, k, kind, f) for k, kind, _alias in asked_fields),
                    ]
                    for _t, f, w in rows[:limit]
                ]
                made = {"name": name, "columns": ["time", *columns], "values": values}
            else:
                counts = [
                    sum(_typed(rows, k, kind or None, f) is not None for _t, f, _w in rows) or None
                    for k, kind, _alias in asked_fields
                ]
                if not any(counts):
                    continue
                made = {
                    "name": name,
                    "columns": ["time", *(f"count_{n}" for n in range(len(counts)))],
                    "values": [[0, *counts]],
                }
            # a tag only other series have is there as well, and empty
            tags = rows[0][0]
            if "GROUP BY *" not in query:
                tags = {"entity_id": tags.get("entity_id", "")}
            out.append({**made, "tags": {"other": "", **tags}} if key else made)
        return out

    def _delete(self, query: str, places: list[list[tuple[str, str]]]) -> list[dict[str, Any]]:
        name = re.match(r'DELETE FROM "(.*?)" WHERE ', query)[1]
        for lines in places if not self.keeps_all else []:
            kept = []
            for one in lines:
                ((held, tags, _fields, when),) = self.points([one])
                if held != name or not self._holds(query, tags, when):
                    kept.append(one)
            lines[:] = kept
        return []

    def _query(self, query: str, database: str, who: str | None) -> web.Response:
        def said(columns: list[str], rows: list[list[Any]], **more: Any) -> dict[str, Any]:
            return {"name": MEASUREMENT, "columns": columns, "values": rows, **more}

        def series(found: list[dict[str, Any]]) -> web.Response:
            return web.json_response({"results": [{"statement_id": 0, "series": found}]})

        def error(text: str, status: int = 200) -> web.Response:
            return web.json_response({"results": [{"error": text}]}, status=status)

        first = query.split(" ", 1)[0]
        manages = first in ("CREATE", "GRANT", "DROP") or query == "SHOW USERS"
        if manages and self.users and who not in self.admins:
            return error("requires admin privilege", 403)
        if query in ("SHOW STATS FOR 'shard'", "SHOW SHARDS"):
            if self.users and who not in self.admins:
                return error("requires admin privilege", 403)
            names, shards = (*self.data, "_internal"), (self.shards or {}).items()
            if query == "SHOW SHARDS":
                columns = ["id", "database", "start_time", "end_time"]
                return series(
                    [
                        {**said(columns, [[int(i), n, a, b] for i, (a, b, _) in shards]), "name": n}
                        for n in names
                    ]
                )
            return series(
                [
                    {
                        **said(["diskBytes", "writeReq"], [[size, 0]]),
                        "name": "shard",
                        "tags": {"database": n, "id": i},
                    }
                    for n in names
                    for i, (_start, _end, size) in shards
                ]
            )
        if query == "SHOW DATABASES":
            return series([said(["name"], [[name] for name in self.data])])
        if query == "SHOW USERS":
            return series([said(["user", "admin"], [[u, u in self.admins] for u in self.users])])
        if found := re.match(r'CREATE DATABASE "(.*)"', query):
            self.data[found[1]] = {}
            return series([])
        if found := re.match(r"CREATE USER \"(.*)\" WITH PASSWORD '(.*)'", query):
            self.users[found[1]] = found[2]
            return series([])
        if found := re.match(r'DROP USER "(.*)"', query):
            self.users.pop(found[1])
            return series([])
        if first == "GRANT":
            return series([])
        if query.startswith("SHOW RETENTION") and database not in self.data and self.major == 2:
            # version 2.10.3 knows no such database, and does not say so
            return series([{"name": "", "columns": RETENTION}])
        if database not in self.data:
            return error(f"database not found: {database}")
        try:
            raw = self._raw(query)
        except LookupError as err:
            return web.json_response({"error": f"error parsing query: {err.args[0]}"}, status=400)
        if raw is not None:
            if raw == [] and first == "DELETE" and self.major == 2:
                return web.json_response({})
            if self.rows is not None and len(raw) > self.rows:
                return web.json_response(
                    {"results": [{"statement_id": 0, "series": raw[: self.rows], "partial": True}]}
                )
            return series(raw)
        if query.startswith("SHOW RETENTION POLICIES"):
            return series(
                [
                    said(
                        RETENTION,
                        [
                            # version 2 says "for ever" here, whatever its bucket is set to
                            [
                                "autogen",
                                "0s" if self.major == 2 else self.retention,
                                "168h0m0s",
                                1,
                                True,
                            ],
                            *([p, "0s", "168h0m0s", 1, False] for p in self.policies),
                        ],
                    )
                ]
            )
        if not (within := RANGE.search(query)):
            return series([])  # a question of Home Assistant's own integration
        start, end = int(within[1]), int(within[2])
        if self.longest is not None and end - start > self.longest:
            return error("Query would scan 500 Parquet files, exceeding the file limit.")
        if "ORDER BY time DESC LIMIT 1" in query:
            times = [
                at
                for statistic_id, hours in self.data[database].items()
                for at, row in hours.items()
                if start <= at < end and ":" not in statistic_id and {"mean", "sum"} & set(row)
            ]
            return series([said(["time", "mean"], [[max(times), None]])] if times else [])
        named = set(re.findall(r"\"statistic_id\" = '([^']+)'", query))
        out = []
        for statistic_id, hours in sorted(self.data[database].items()):
            rows = {at: row for at, row in sorted(hours.items()) if start <= at < end}
            if not rows or (named and statistic_id not in named):
                continue
            if "count(" in query:
                columns, row = ["time"], [start]
                for value in VALUES:
                    held = [r[value] for r in rows.values() if value in r]
                    columns += [f"c_{value}", f"s_{value}"]
                    row += [len(held), sum(held) if held else None]
                values = [row]
            else:
                columns = ["time", *VALUES, *EXTRA, "unit"]
                values = [[at, *(row.get(c) for c in columns[1:])] for at, row in rows.items()]
            out.append(said(columns, values, tags={"statistic_id": statistic_id}))
        return series(out)
