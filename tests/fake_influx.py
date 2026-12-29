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

VERSIONS = {1: "1.13.2", 2: "v2.10.3", 3: "3.12.4"}
LINE = re.compile(rf"^{MEASUREMENT},statistic_id=(\S+) (.*) (\d+)$")
RANGE = re.compile(r"time >= (-?\d+)s AND time < (-?\d+)s")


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
    # version 2: no first user yet
    fresh: bool = False
    # a query over more seconds than this fails, as with version 3 Core
    longest: float | None = None
    # takes the points of these statistics without keeping them
    loses: set[str] = field(default_factory=set)
    # shard -> (start, end, bytes), for every database; None: it does not say
    shards: dict[str, tuple[str, str, int]] | None = None
    # says it deleted, and did not
    keeps_all: bool = False
    # other retention policies -> their lines; up to 1.11 a DELETE cannot name one
    policies: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    takes_policy: bool = True
    # what others wrote: (precision, line)
    lines: list[tuple[str, str]] = field(default_factory=list)
    # part of a path or query -> (status, body) answered instead
    broken: dict[str, tuple[int, str]] = field(default_factory=dict)
    # lines received per write, the queries, and everything as "METHOD path"
    writes: list[int] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    server: TestServer | None = None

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
                [{"id": f"b-{name}", "name": name, "orgID": "org1"}] if name in self.data else []
            )
            return web.json_response({"buckets": found})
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
    def _holds(query: str, tags: dict[str, str], when: int) -> bool:
        """Whether a point is meant by the WHERE of a query."""
        where = re.split(" GROUP BY| LIMIT ", query.partition(" WHERE ")[2])[0]
        for part in where.split(" AND "):
            if at := re.fullmatch(r"time (>=|<|>) (-?\d+)(s?)", part):
                limit = int(at[2]) * (10**9 if at[3] else 1)
                good = {">=": when >= limit, "<": when < limit, ">": when > limit}[at[1]]
            else:
                good = False
                for one in part.strip("()" if " OR " in part else "").split(" OR "):
                    key, how, value = re.fullmatch(r'"(.+?)" (=~|!~|!=|=) (.*)', one).groups()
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
        if found := re.fullmatch(r'SHOW FIELD KEYS FROM "(.*)"', query):
            kinds = {float: "float", int: "integer", str: "string", bool: "boolean"}
            keys = {
                (k, kinds[type(v)]) for p in points if p[0] == found[1] for k, v in p[2].items()
            }
            return [
                {"name": found[1], "columns": ["fieldKey", "fieldType"], "values": sorted(keys)}
            ]
        if query.startswith('SELECT "value", "state" FROM'):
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
        if not (
            found := re.match(
                r'SELECT (\*|count\("value"\), count\("state"\), count\("mean"\)) FROM (.*?)(?: WHERE| GROUP|$)',
                query,
            )
        ):
            return None
        asked = names if found[2] == "/.*/" else re.findall(r'"([^"]+)"', found[2])
        groups: dict[tuple[str, str], list[Any]] = {}
        for name, tags, fields, when in points:
            if name in asked and (" WHERE " not in query or self._holds(query, tags, when)):
                key = str(tags) if "GROUP BY *" in query else ""
                groups.setdefault((name, key), []).append((tags, fields, when))
        out = []
        for (name, key), rows in sorted(groups.items()):
            if found[1] == "*":
                columns = sorted({k for _t, f, _w in rows for k in f})
                limit = int(query.rpartition(" LIMIT ")[2])
                values = [[w, *(f.get(c) for c in columns)] for _t, f, w in rows[:limit]]
                made = {"name": name, "columns": ["time", *columns], "values": values}
            else:
                counts = [
                    sum(1 for _t, f, _w in rows if k in f) or None
                    for k in ("value", "state", "mean")
                ]
                made = {
                    "name": name,
                    "columns": ["time", "count", "count_1", "count_2"],
                    "values": [[0, *counts]],
                }
            # a tag only other series have is there as well, and empty
            out.append({**made, "tags": {"other": "", **rows[0][0]}} if key else made)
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
        if database not in self.data:
            return error(f"database not found: {database}")
        try:
            raw = self._raw(query)
        except LookupError as err:
            return web.json_response({"error": f"error parsing query: {err.args[0]}"}, status=400)
        if raw is not None:
            if raw == [] and first == "DELETE" and self.major == 2:
                return web.json_response({})
            return series(raw)
        if query.startswith("SHOW RETENTION POLICIES"):
            return series(
                [
                    said(
                        ["name", "duration", "default"],
                        [
                            ["autogen", self.retention, True],
                            *([p, "0s", False] for p in self.policies),
                        ],
                    )
                ]
            )
        if not (within := RANGE.search(query)):
            return series([])  # a question of Home Assistant's own integration
        start, end = int(within[1]), int(within[2])
        if self.longest is not None and end - start > self.longest:
            return error("Query would scan 500 Parquet files, exceeding the file limit.")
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
