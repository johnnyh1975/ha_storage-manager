"""A small Grafana for the tests, answering as 13.3 and 10.4 did when the calls were tried."""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from typing import Any

from aiohttp import web
from aiohttp.test_utils import TestServer


@dataclass
class FakeGrafana:
    """One server; what it holds and how it is to behave are plain attributes."""

    users: dict[str, str] = field(default_factory=lambda: {"admin": "hassio"})
    # token -> role
    tokens: dict[str, str] = field(default_factory=dict)
    sources: list[dict[str, Any]] = field(default_factory=list)
    # uid -> dashboard
    boards: dict[str, dict[str, Any]] = field(default_factory=dict)
    default: str = ""
    accounts: list[str] = field(default_factory=list)
    # up to version 11 a title is there once in a folder, and "overwrite" goes by it
    old: bool = False
    # the addresses of InfluxDB it reaches; None: every one
    reaches: set[str] | None = None
    # InfluxDB holds nothing yet
    empty: bool = False
    health: dict[str, Any] = field(
        default_factory=lambda: {"database": "ok", "version": "13.3.0", "commit": "x"}
    )
    # answers these paths with this status
    broken: dict[str, int] = field(default_factory=dict)
    asked: list[str] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)
    made: int = 0
    names: list[str] = field(default_factory=list)

    async def start(self) -> None:
        """Listen on a free port."""
        app = web.Application()
        app.router.add_route("*", "/{path:.*}", self._answer)
        self._server = TestServer(app)
        await self._server.start_server()

    async def stop(self) -> None:
        """Stop listening."""
        await self._server.close()

    @property
    def url(self) -> str:
        """Its address."""
        return str(self._server.make_url("")).rstrip("/")

    def _role(self, request: web.Request) -> str | None:
        kind, _, value = request.headers.get("Authorization", "").partition(" ")
        if kind == "Bearer":
            return self.tokens.get(value)
        if kind == "Basic":
            user, _, password = base64.b64decode(value).decode().partition(":")
            return "Admin" if self.users.get(user) == password else None
        return None

    async def _answer(self, request: web.Request) -> web.Response:
        path = request.path
        self.asked.append(f"{request.method} {path}")
        for start, status in self.broken.items():
            if path.startswith(start):
                return web.json_response({"message": "no"}, status=status)
        if path == "/api/health":
            return web.json_response(self.health)
        role = self._role(request)
        if role is None:
            return web.json_response({"message": "Unauthorized"}, status=401)
        admin = path.startswith(("/api/serviceaccounts", "/api/datasources"))
        if admin and not path.endswith("/health") and role != "Admin":
            return web.json_response({"message": "Forbidden"}, status=403)
        body = await request.json() if request.can_read_body else None
        return self._signed_in(request, path, body)

    def _signed_in(self, request: web.Request, path: str, body: Any) -> web.Response:
        say = web.json_response
        name = path.rsplit("/", 1)[-1]
        method = request.method
        if path == "/api/search":
            found = [{"uid": u, "title": b.get("title", u)} for u, b in self.boards.items()]
            size, page = (int(request.query.get(k, d)) for k, d in (("limit", 1000), ("page", 1)))
            return say(found[(page - 1) * size : page * size])
        if path == "/api/frontend/settings":
            found = {s["name"]: {"uid": s["uid"], "type": s["type"]} for s in self.sources}
            return say({"datasources": found, "defaultDatasource": self.default})
        if path == "/api/datasources" and method == "GET":
            return say(self.sources)
        if path == "/api/datasources":
            if any(s["name"] == body["name"] for s in self.sources):
                return say({"message": "data source with the same name already exists"}, status=409)
            self.sources.append(body)
            return say({"datasource": body})
        if path.endswith("/health"):
            source = next(s for s in self.sources if s["uid"] == path.split("/")[-2])
            if self.reaches is None or source["url"] in self.reaches:
                return say({"status": "OK", "message": "datasource is working. 3 measurements"})
            return say({"status": "ERROR", "message": "connection refused"}, status=400)
        if path.startswith("/api/datasources/uid/") and method == "DELETE":
            self.sources = [s for s in self.sources if s["uid"] != name]
            return say({"message": "Data source deleted"})
        if path.startswith("/api/datasources/uid/"):
            self.sources = [body if s["uid"] == name else s for s in self.sources]
            return say({"datasource": body})
        if path == "/api/dashboards/db":
            return self._save(body["dashboard"], body["overwrite"])
        if path.startswith("/api/dashboards/uid/"):
            if name not in self.boards:
                return say({"message": "Dashboard not found"}, status=404)
            if method == "DELETE":
                return say({"title": self.boards.pop(name).get("title")})
            return say({"dashboard": self.boards[name]})
        if path == "/api/ds/query":
            self.queries += [q["query"] for q in body["queries"]]
            values = [] if self.empty else [["°C"]]
            return say({"results": {"A": {"frames": [{"data": {"values": values}}]}}})
        if path == "/api/serviceaccounts/search":
            found = [{"id": i, "name": n} for i, n in enumerate(self.accounts)]
            return say({"serviceAccounts": found})
        if path == "/api/serviceaccounts":
            self.accounts.append(body["name"])
            return say({"id": len(self.accounts) - 1, "name": body["name"]}, status=201)
        if path.endswith("/tokens"):
            if body["name"] in self.names:
                return say({"message": "service account token already exists"}, status=400)
            self.names.append(body["name"])
            token = f"glsa_{self.made}"
            self.made += 1
            self.tokens[token] = "Editor"
            return say({"key": token, "id": int(token.removeprefix("glsa_"))})
        if "/tokens/" in path and method == "DELETE":
            del self.tokens[f"glsa_{name}"]
            return say({"message": "Service account token deleted"})
        return say({"message": "Not found"}, status=404)

    def _save(self, board: dict[str, Any], overwrite: bool) -> web.Response:
        same = [u for u, b in self.boards.items() if b.get("title") == board["title"]]
        if self.old and same and same != [board["uid"]]:
            if not overwrite:
                said = {"status": "name-exists", "message": "the same name already exists"}
                return web.json_response(said, status=412)
            # as 10.4 does it: the other one is gone, under its own uid stands the new one
            self.boards[same[0]] = {**board, "uid": same[0]}
            return web.json_response({"status": "success"})
        if board["uid"] in self.boards and not overwrite:
            return web.json_response({"message": "already exists"}, status=409)
        self.boards[board["uid"]] = board
        return web.json_response({"status": "success"})
