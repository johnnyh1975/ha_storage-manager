"""Talk to InfluxDB 1, 2 and 3 over HTTP.

All three take the same line protocol and answer the same InfluxQL on
``/query`` (tried with 1.13, 2.10 and 3 Core 3.12), so there is one way to read
and only the address and the sign-in of a write differ. The address and the
credentials are those of Home Assistant's own InfluxDB integration: Storage
Manager keeps none, and none reaches a log or an error text.
"""

from __future__ import annotations

import base64
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
import hashlib
import logging
import math
import re
import ssl
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util.json import json_loads
from yarl import URL

_LOGGER = logging.getLogger(__name__)

INFLUX_DOMAIN = "influxdb"
# where Home Assistant sends to with api_version 2 and no host
CLOUD_HOST = "us-west-2-1.aws.cloud2.influxdata.com"
MEASUREMENT = "ha_statistics"
TAG = "statistic_id"
# the values of an hour that are compared; the rest only goes along
VALUES = ("mean", "min", "max", "state", "sum")
EXTRA = ("mean_weight", "last_reset")
WRITE_LINES = 5000
# a query of InfluxDB 3 Core reads at most 432 files, one per 10 minutes with data
SMALLEST_RANGE = 86400
_FILE_LIMIT = "file limit"
_DURATION = re.compile(r"(\d+)(ns|us|µs|ms|[smhdw])")
_SECONDS = {"ns": 1e-9, "us": 1e-6, "µs": 1e-6, "ms": 1e-3, "s": 1, "m": 60, "h": 3600}
_SECONDS |= {"d": 86400, "w": 604800}


class InfluxError(HomeAssistantError):
    """InfluxDB did not do what was asked; the message is the panel's key."""

    def __init__(self, key: str, detail: str = "") -> None:
        """Keep the server's own words for the log, away from the key."""
        super().__init__(f"influx_{key}")
        self.key = key
        self.detail = detail[:300]


@dataclass(frozen=True)
class Connection:
    """Where the data goes. ``api``: how Home Assistant signs in ("1" or "2")."""

    api: str
    url: str
    database: str
    username: str | None = field(default=None, repr=False)
    password: str | None = field(default=None, repr=False)
    token: str | None = field(default=None, repr=False)
    org: str = ""
    verify_ssl: bool = True
    ca_cert: str | None = None

    @property
    def target(self) -> str:
        """Tells one database from another without naming it."""
        return hashlib.sha256(f"{self.url}|{self.database}".encode()).hexdigest()[:16]

    @property
    def shown(self) -> str:
        """The address for the panel, without a user or password someone wrote into it."""
        return str(URL(self.url).with_user(None).with_query(None))


def from_settings(data: Mapping[str, Any]) -> Connection:
    """The connection out of the settings of Home Assistant's InfluxDB integration."""
    api = str(data.get("api_version") or "1")
    verify = bool(data.get("verify_ssl", True))
    if api == "2":
        url = data.get("url")
        if not url:  # from configuration.yaml: in parts, https unless said otherwise
            port = f":{data['port']}" if data.get("port") else ""
            scheme = "https" if data.get("ssl", True) else "http"
            url = f"{scheme}://{data.get('host') or CLOUD_HOST}{port}{data.get('path') or ''}"
        return Connection(
            api=api,
            url=str(url).rstrip("/"),
            database=str(data.get("bucket") or "Home Assistant"),
            token=data.get("token"),
            org=str(data.get("organization") or ""),
            verify_ssl=verify,
            ca_cert=data.get("ssl_ca_cert"),
        )
    path = (data.get("path") or "").strip("/")
    url = URL.build(
        scheme="https" if data.get("ssl") else "http",
        host=str(data.get("host") or "localhost"),
        port=int(data.get("port") or 8086),
        path=f"/{path}" if path else "",
    )
    return Connection(
        api=api,
        url=str(url).rstrip("/"),
        database=str(data.get("database") or "home_assistant"),
        username=data.get("username"),
        password=data.get("password"),
        verify_ssl=verify,
        ca_cert=data.get("ssl_ca_cert"),
    )


def quoted(name: str) -> str:
    """A name in InfluxQL."""
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def quoted_text(value: str) -> str:
    """A text in InfluxQL."""
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def line(statistic_id: str, unit: str | None, start: float, values: Mapping[str, Any]) -> str:
    """One hour in the line protocol; "" when it holds no number.

    ``repr`` of a float reads back as the very same float.
    """
    fields = [
        f"{key}={float(value)!r}"
        for key in (*VALUES, *EXTRA)
        if (value := values.get(key)) is not None and math.isfinite(value)
    ]
    if not fields:
        return ""
    if unit:
        escaped = unit.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
        fields.append(f'unit="{escaped}"')
    tag = re.sub(r"([,= ])", r"\\\1", statistic_id)
    return f"{MEASUREMENT},{TAG}={tag} {','.join(fields)} {int(start)}"


def seconds(duration: str) -> int | None:
    """A duration such as ``168h0m0s`` in seconds; None: kept for good."""
    total = sum(int(n) * _SECONDS[unit] for n, unit in _DURATION.findall(duration or ""))
    return int(total) or None


class InfluxClient:
    """Reads and writes one InfluxDB database."""

    def __init__(self, hass: HomeAssistant, connection: Connection, timeout: float = 60) -> None:
        """Nothing is sent before the first call."""
        self._hass = hass
        self.connection = connection
        self._timeout = aiohttp.ClientTimeout(total=timeout)

    async def async_request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        data: Any = None,
        json: Any = None,
        good: Iterable[int] = (200, 201, 204),
    ) -> tuple[int, Mapping[str, str], str]:
        """Status, headers and text of an answer; InfluxError when it is not a good one."""
        c = self.connection
        headers = {}
        if c.token:
            headers["Authorization"] = f"Token {c.token}"
        elif c.username:
            both = f"{c.username}:{c.password or ''}".encode()
            headers["Authorization"] = f"Basic {base64.b64encode(both).decode()}"
        kwargs: dict[str, Any] = {}
        if c.verify_ssl and c.ca_cert:
            try:
                kwargs["ssl"] = await self._hass.async_add_executor_job(
                    lambda: ssl.create_default_context(cafile=str(c.ca_cert))
                )
            except OSError as err:
                raise InfluxError("ssl", type(err).__name__) from None
        try:
            async with async_get_clientsession(self._hass, verify_ssl=c.verify_ssl).request(
                method,
                f"{c.url}{path}",
                params=params,
                data=data,
                json=json,
                headers=headers,
                timeout=self._timeout,
                # a redirect would carry the sign-in to another address
                allow_redirects=False,
                **kwargs,
            ) as response:
                status, body = response.status, await response.text(errors="replace")
                answered = dict(response.headers)
        except aiohttp.ClientSSLError as err:
            raise InfluxError("ssl", type(err).__name__) from None
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            # without the error's own text: it can hold the address with a password
            raise InfluxError("unreachable", type(err).__name__) from None
        if status in good:
            return status, {k.lower(): v for k, v in answered.items()}, body
        raise InfluxError(_reason(status, body), f"{status} {body}")

    async def async_query(self, query: str) -> list[dict[str, Any]]:
        """The series of an InfluxQL statement, each with tags, columns and values."""
        params = {"db": self.connection.database, "epoch": "s"}
        if self.connection.api == "1":
            # in the body: an address ends up in logs, and one creates a user
            _status, _headers, body = await self.async_request(
                "POST", "/query", params=params, data={"q": query}
            )
        else:
            _status, _headers, body = await self.async_request(
                "GET", "/query", params={**params, "q": query}
            )
        try:
            results = _json(body)["results"]
            error = next((r["error"] for r in results if r.get("error")), None)
        except (KeyError, TypeError, AttributeError):
            raise InfluxError("answer", body) from None
        if error:
            raise InfluxError(_reason(400, str(error)), str(error))
        return [series for result in results for series in result.get("series") or []]

    async def async_version(self) -> str | None:
        """The version of the server ("1.13.2"); None when it does not say."""
        _status, headers, body = await self.async_request("GET", "/ping")
        found = headers.get("x-influxdb-version") or (_json(body) or {}).get("version")
        return str(found).lstrip("v") if found else None

    async def async_retention(self) -> int | None:
        """After how many seconds the database deletes data; None: never."""
        database = quoted(self.connection.database)
        for series in await self.async_query(f"SHOW RETENTION POLICIES ON {database}"):
            for values in series["values"]:
                row = dict(zip(series["columns"], values, strict=False))
                if row.get("default"):
                    return seconds(str(row.get("duration") or ""))
        return None

    async def async_write(self, lines: list[str]) -> None:
        """Write points; what is there already for the same hour is replaced."""
        c = self.connection
        path = "/write" if c.api == "1" else "/api/v2/write"
        params = {"precision": "s"}
        params |= {"db": c.database} if c.api == "1" else {"bucket": c.database, "org": c.org}
        for at in range(0, len(lines), WRITE_LINES):
            body = "\n".join(lines[at : at + WRITE_LINES]).encode()
            await self.async_request("POST", path, params=params, data=body)

    async def _async_ranged(
        self, query: str, group: str, start: float, end: float
    ) -> list[dict[str, Any]]:
        """A query over a time, in halves where the server cannot read that many files."""
        try:
            return await self.async_query(
                f"{query} time >= {int(start)}s AND time < {int(end)}s {group}"
            )
        except InfluxError as err:
            if err.key != "too_long" or end - start <= SMALLEST_RANGE:
                raise
            middle = start + (end - start) // 7200 * 3600
            return [
                *await self._async_ranged(query, group, start, middle),
                *await self._async_ranged(query, group, middle, end),
            ]

    async def async_totals(self, start: float, end: float) -> dict[str, list[float]]:
        """Per statistic, for each of VALUES how many hours have it and their sum."""
        wanted = ", ".join(
            f"count({quoted(v)}) AS c_{v}, sum({quoted(v)}) AS s_{v}" for v in VALUES
        )
        found: dict[str, list[float]] = {}
        for series in await self._async_ranged(
            f"SELECT {wanted} FROM {quoted(MEASUREMENT)} WHERE",
            f"GROUP BY {quoted(TAG)}",
            start,
            end,
        ):
            totals = found.setdefault(series["tags"][TAG], [0.0] * 2 * len(VALUES))
            for values in series["values"]:
                row = dict(zip(series["columns"], values, strict=False))
                for i, value in enumerate(VALUES):
                    totals[2 * i] += row.get(f"c_{value}") or 0
                    totals[2 * i + 1] += row.get(f"s_{value}") or 0
        return found

    async def async_points(
        self, statistic_ids: Iterable[str], start: float, end: float
    ) -> dict[str, dict[int, dict[str, Any]]]:
        """Statistic -> hour -> what InfluxDB holds for it."""
        named = " OR ".join(f"{quoted(TAG)} = {quoted_text(s)}" for s in statistic_ids)
        wanted = ", ".join(quoted(v) for v in (*VALUES, *EXTRA, "unit"))
        found: dict[str, dict[int, dict[str, Any]]] = {}
        for series in await self._async_ranged(
            f"SELECT {wanted} FROM {quoted(MEASUREMENT)} WHERE ({named}) AND",
            f"GROUP BY {quoted(TAG)}",
            start,
            end,
        ):
            hours = found.setdefault(series["tags"][TAG], {})
            for values in series["values"]:
                row = dict(zip(series["columns"], values, strict=False))
                hours[int(row.pop("time"))] = row
        return found


def _json(body: str) -> Any:
    try:
        return json_loads(body) if body else {}
    except ValueError:
        return {}


def _reason(status: int, body: str) -> str:
    """The panel's key for an answer that is not a good one."""
    said = body.lower()
    if _FILE_LIMIT in said:
        return "too_long"
    if "create admin user first" in said:
        return "no_admin"
    if "not found" in said and any(w in said for w in ("database", "bucket", "namespace")):
        return "no_database"
    if status in (401, 403) or "not authorized" in said or "requires admin" in said:
        return "denied"
    return "unreachable" if status >= 500 and not said.strip() else "answer"
