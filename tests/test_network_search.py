"""Looking for a server around Home Assistant, and InfluxDB and Grafana set up in one go."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from datetime import timedelta
from ipaddress import IPv4Address
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.storage_manager import grafana, influx, network_search
from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.grafana_dashboard import WORDS
from custom_components.storage_manager.influx_client import InfluxError

from .conftest import setup_entry
from .fake_grafana import FakeGrafana
from .fake_influx import FakeInflux
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("socket_enabled", "prepared_hass")

SAID = {word: word.title() for word in WORDS}
OWN = "192.0.2.77"
# not one for documents: those count as private
PUBLIC = str(IPv4Address((1 << 24) + 1))


@pytest.fixture
async def charts(socket_enabled: None) -> AsyncIterator[FakeGrafana]:
    """A Grafana elsewhere."""
    fake = FakeGrafana(users={"admin": "theirs"})
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture
async def servers(socket_enabled: None) -> AsyncIterator[Any]:
    """Make InfluxDB servers that are stopped after the test."""
    made: list[FakeInflux] = []

    async def make(*args: Any, **kwargs: Any) -> FakeInflux:
        fake = FakeInflux(*args, **kwargs)
        await fake.start()
        made.append(fake)
        return fake

    yield make
    for fake in made:
        await fake.stop()


@pytest.fixture(autouse=True)
def alone() -> Iterator[AsyncMock]:
    """Nothing beside Home Assistant, whose address is one for documents."""
    with (
        patch.object(grafana, "NEAR", ()),
        patch(
            "homeassistant.components.influxdb.async_unload_entry", return_value=True, create=True
        ),
        patch.object(
            network_search.network, "async_get_source_ip", AsyncMock(return_value=OWN)
        ) as own,
        patch(
            "homeassistant.components.influxdb.async_setup_entry", return_value=True, create=True
        ),
    ):
        yield own


# ---- looking ---------------------------------------------------------------


def _network(there: dict[tuple[str, int], str]) -> Any:
    """Connections open only where something is; the others wait or refuse."""

    async def connect(host: str, port: int) -> Any:
        connect.asked.append((host, port))
        if (host, port) not in there:
            if host.endswith("9"):
                await asyncio.sleep(9)
            raise ConnectionRefusedError

        class Writer:
            def close(self) -> None:
                connect.closed += 1

        return None, Writer()

    connect.asked, connect.closed = [], 0
    return connect


async def test_the_addresses_around(hass: HomeAssistant, hass_ws_client: Any) -> None:
    """Every address of this network at the usual ports; what is something else is left out."""
    there = {(f"192.0.2.{n}", p): "" for n, p in ((20, 8086), (31, 8181), (40, 8086))}
    connect = _network(there)

    async def probe(_hass: Any, url: str, _verify: bool, _timeout: float) -> dict[str, Any]:
        if ".40:" in url:
            raise InfluxError("not_influx")
        if ".31:" in url:
            raise InfluxError("no_admin")
        return {"version": "1.13.2"}

    async def name(address: tuple[str, int], _flags: int) -> tuple[str, str]:
        if address[0].endswith(".31"):
            raise OSError
        return "nas.local", "0"

    await setup_entry(hass)
    client = await hass_ws_client(hass)
    with (
        patch.object(network_search, "CONNECT_TIMEOUT", 0.01),
        patch.object(network_search.asyncio, "open_connection", connect),
        patch.object(influx.influx_setup, "async_probe", probe),
        patch.object(asyncio.get_running_loop(), "getnameinfo", name),
    ):
        msg = await _ws(client, {"type": f"{DOMAIN}/network_search", "what": "influx"})
    said = msg["result"]
    assert (said["from"], said["to"], said["ports"]) == ("192.0.2.1", "192.0.2.254", [8086, 8181])
    assert [(f["url"], f["name"], f["version"]) for f in said["found"]] == [
        ("http://192.0.2.20:8086", "nas.local", "1.13.2"),
        ("http://192.0.2.31:8181", None, "1"),
    ]
    assert (len(set(connect.asked)), connect.closed) == (508, 3)


@pytest.mark.parametrize("own", [None, "2001:db8::1", "127.0.0.1", "fd00::1"])
async def test_no_network_of_the_home(hass: HomeAssistant, alone: AsyncMock, own: Any) -> None:
    """A public network is not searched, and one address is no network."""
    c = (await setup_entry(hass)).runtime_data
    alone.return_value = own
    with pytest.raises(network_search.SearchError, match="search_no_network"):
        await c.grafana.async_search()


async def test_an_influxdb_beside_home_assistant(hass: HomeAssistant, servers: Any) -> None:
    """At a usual name it is offered without a search, and not looked for with every look."""
    server = await servers(1)
    c = (await setup_entry(hass)).runtime_data
    port = int(server.url.rpartition(":")[2])
    with patch.object(influx, "NEAR", ("127.0.0.1",)), patch.object(influx, "PORTS", (9, port)):
        for _ in range(2):
            status = await c.influx.async_status()
            assert status["near"] == {"url": server.url, "version": "1.13.2"}
    assert server.calls.count("GET /ping") == 1


@pytest.mark.parametrize(
    ("host", "addresses", "asked"),
    [
        ("grafana", ["192.0.2.5"], True),
        ("grafana", ["fd00::5%eth0", "192.0.2.6"], True),
        # a name of the home that a provider answers for, or a server in the internet
        ("grafana", [PUBLIC], False),
        ("influx.example.com", ["192.0.2.6", PUBLIC], False),
        ("grafana", None, False),
        # by definition in this network, and looked up by Home Assistant itself
        ("grafana.local", None, True),
        ("localhost", None, True),
    ],
)
async def test_nobody_outside_is_asked(
    hass: HomeAssistant, host: str, addresses: list[str] | None, asked: bool
) -> None:
    """Without a click only a server in a private network is asked."""

    async def look_up(_host: str, *_args: Any, **_kwargs: Any) -> list[Any]:
        if addresses is None:
            raise OSError
        return [(0, 0, 0, "", (address, 0)) for address in addresses]

    look = AsyncMock(return_value={"version": "1"})
    with patch.object(asyncio.get_running_loop(), "getaddrinfo", look_up):
        found = await network_search.async_near([f"http://{host}:3000"], look)
    assert (look.await_count == 1, found is not None) == (asked, asked)


async def test_one_search_after_the_other(hass: HomeAssistant) -> None:
    """Pressed twice, the network is not asked twice at the same time."""
    at_work: list[int] = []
    most: list[int] = []

    async def connect(host: str, port: int) -> Any:
        at_work.append(port)
        most.append(len(set(at_work)))
        await asyncio.sleep(0)
        at_work.remove(port)
        raise ConnectionRefusedError

    with patch.object(network_search.asyncio, "open_connection", connect):
        await asyncio.gather(
            *(network_search.async_search(hass, [port], AsyncMock()) for port in (1, 2))
        )
    assert (len(most), max(most)) == (508, 1)


# ---- both in one go --------------------------------------------------------


async def _both(hass: HomeAssistant, client: Any, **asked: Any) -> Any:
    msg = await _ws(client, {"type": f"{DOMAIN}/influx_setup", "copy": False, **asked})
    c = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    await c.influx.setup.async_wait()
    await c.grafana.setup.async_wait()
    return msg


async def _dialog(hass: HomeAssistant) -> bool:
    return bool((await async_get_integration(hass, "influxdb")).config_flow)


@pytest.mark.parametrize("major", [1, 2, 3])
async def test_both_at_addresses_of_their_own(
    hass: HomeAssistant, hass_ws_client: Any, servers: Any, charts: FakeGrafana, major: int
) -> None:
    """Signed in to once each; Grafana gets an access that only reads, where there is one."""
    if not await _dialog(hass):
        pytest.skip("no dialog before 2026.3")
    sign_in: dict[str, Any] = {"token": "adm"}
    server = await servers(major, tokens={"adm"}, admins={"adm"})
    if major == 1:
        server.users, server.admins = {"root": "pw"}, {"root"}
        sign_in = {"username": "root", "password": "pw"}
    c = (await setup_entry(hass)).runtime_data
    client = await hass_ws_client(hass)
    wanted = {"words": SAID, "url": charts.url, "username": "admin"}
    # a wrong password to either: said at once, nothing is made
    msg = await _both(hass, client, url=server.url, token="no", username="root", password="no")
    assert msg["error"]["message"] == "influx_denied"
    asked = {"url": server.url, **sign_in}
    msg = await _both(hass, client, **asked, grafana={**wanted, "password": "no"})
    assert msg["error"]["message"] == "grafana_denied"
    assert (server.data, c.influx.setup.state) == ({}, None)

    msg = await _both(hass, client, **asked, grafana={**wanted, "password": "theirs"})
    assert msg["success"], msg
    status = await c.grafana.async_status()
    assert (status["job"], status["ready"]["error"]) == (None, None)
    assert status["ready"]["read_only"] is (major != 3)
    [source] = charts.sources
    if major == 1:
        assert (source["user"], "grafana" in server.users) == ("grafana", True)
    if major == 2:
        token = source["secureJsonData"]["httpHeaderValue1"].removeprefix("Token ")
        assert server.rights[token] == {"read"}
    # the administrator is forgotten
    assert (c.grafana._readers, c.grafana._drop) == (None, None)
    assert "theirs" not in str(c.store.data.as_dict())


async def test_grafana_fails_and_goes_on_later(
    hass: HomeAssistant, hass_ws_client: Any, servers: Any, charts: FakeGrafana
) -> None:
    """InfluxDB stays connected; for an hour the next try can still make the reading access."""
    if not await _dialog(hass):
        pytest.skip("no dialog before 2026.3")
    server = await servers(1, users={"root": "pw"}, admins={"root"})
    c = (await setup_entry(hass)).runtime_data
    g = c.grafana
    client = await hass_ws_client(hass)
    wanted = {"url": charts.url, "username": "admin", "password": "theirs", "words": SAID}
    charts.reaches = set()
    await _both(hass, client, url=server.url, username="root", password="pw", grafana=wanted)
    status = await g.async_status()
    assert (status["influx"], status["read_only"]) == (True, True)
    assert (status["job"]["before"], status["job"]["error"]) == (["connect"], "grafana_source")
    # the user made for nothing was taken back
    assert set(server.users) == {"root", "homeassistant"}
    charts.reaches = None
    await g.async_setup(**wanted)
    await g.setup.async_wait()
    assert (await g.async_status())["ready"]["read_only"] is True

    g._hold(influx.influx_setup.Readers(None, await c.influx.async_connection()))
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=grafana.HOLD + 1))
    await hass.async_block_till_done()
    assert g._readers is None


async def test_the_steps_to_come_are_shown(
    hass: HomeAssistant, hass_ws_client: Any, servers: Any, charts: FakeGrafana
) -> None:
    """While InfluxDB is at work the page knows what follows; by hand nothing follows yet."""
    server = await servers(1)
    c = (await setup_entry(hass)).runtime_data
    client = await hass_ws_client(hass)
    seen: list[Any] = []

    async def connect(**_entered: Any) -> dict[str, Any]:
        await asyncio.sleep(0)
        seen.append(dict(c.influx.setup.state))
        seen.append((await c.grafana.async_status())["found"])
        return {"yaml": "influxdb:", "readers": None}

    wanted = {"url": charts.url, "username": "admin", "password": "theirs", "words": SAID}
    with patch.object(c.influx, "async_connect", connect):
        await _both(hass, client, url=server.url, grafana=wanted)
    assert seen[0]["after"] == ["source", "dashboard", "check"]
    assert seen[1] is None
    assert (await c.influx.async_status())["lines"] == "influxdb:"
    assert (c.grafana.setup.state, charts.sources) == (None, [])


async def test_a_new_version_2(hass: HomeAssistant, servers: Any) -> None:
    """Its first user needs a password InfluxDB takes."""
    server = await servers(2, fresh=True)
    c = (await setup_entry(hass)).runtime_data
    with pytest.raises(InfluxError, match="influx_password_short"):
        await c.influx.async_setup(copy=False, url=server.url, username="me", password="short")
