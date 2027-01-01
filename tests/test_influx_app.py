"""InfluxDB as an app: installed, started and connected without a sign-in."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from aiohttp import web
from aiohttp.test_utils import TestServer
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.loader import async_get_integration
import pytest

from custom_components.storage_manager import addons, app_setup, influx_app, influx_setup
from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.influx_client import Connection, InfluxClient, InfluxError

from .conftest import setup_entry
from .fake_influx import FakeInflux
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("socket_enabled", "prepared_hass")

ADMIN = "chronograf"


class Supervisor:
    """The Supervisor: apps, and the way to the page of the InfluxDB app."""

    def __init__(self, influx: FakeInflux) -> None:
        """No app yet; the app's page signs in to InfluxDB as an administrator."""
        self.influx = influx
        self.installed: list[dict[str, Any]] = []
        self.done: list[str] = []
        self.page: int | None = None  # answers with this status instead
        self.says: str | None = None  # or with this text
        self.sessions = 0  # the last one is good
        self.may_start = asyncio.Event()  # cleared: the app's start takes until it is set
        self.may_start.set()
        self.store = SimpleNamespace(
            addon_info=AsyncMock(return_value=SimpleNamespace(available=True)),
            install_addon=self._install,
        )
        self.addons = SimpleNamespace(
            start_addon=self._start,
            addon_info=AsyncMock(
                return_value=SimpleNamespace(ingress_url="/api/hassio_ingress/page/")
            ),
        )

    def add(self, state: str, slug: str = influx_app.APP) -> None:
        """An InfluxDB app."""
        self.installed = [{"slug": slug, "name": "InfluxDB", "state": state, "version": "6"}]

    async def _install(self, slug: str) -> None:
        self.done.append("install")
        self.add("stopped")

    async def _start(self, slug: str) -> None:
        await self.may_start.wait()
        self.done.append("start")
        self.installed[0]["state"] = "started"

    async def session(self, request: web.Request) -> web.Response:
        """A session, for Home Assistant only."""
        assert request.headers["Authorization"] == "Bearer super"
        self.user = (await request.json())["user_id"]
        self.sessions += 1
        return web.json_response({"result": "ok", "data": {"session": f"s{self.sessions}"}})

    async def proxy(self, request: web.Request) -> web.Response:
        """The app's page: InfluxQL in, InfluxDB's answer out."""
        if self.says is not None:
            return web.Response(text=self.says)
        if self.page:
            return web.json_response({"code": self.page}, status=self.page)
        if request.cookies["ingress_session"] != f"s{self.sessions}":
            return web.json_response({}, status=401)
        assert request.headers["X-Requested-With"]
        query = (await request.json())["query"]
        if query == "BROKEN":
            return web.json_response({"results": [{"error": "no"}]})
        signed_in = Connection("1", self.influx.url, "x", ADMIN, "page")
        series = await InfluxClient(self.hass, signed_in).async_query(query)
        return web.json_response({"results": [{"series": series}]})


@pytest.fixture
async def influx(socket_enabled: None) -> AsyncIterator[FakeInflux]:
    """The InfluxDB inside the app: it asks for a sign-in nobody was told."""
    fake = FakeInflux(1, users={ADMIN: "page"}, admins={ADMIN})
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture
async def apps(hass: HomeAssistant, influx: FakeInflux) -> AsyncIterator[Any]:
    """Home Assistant with a Supervisor."""
    fake = Supervisor(influx)
    fake.hass = hass
    app = web.Application()
    app.router.add_post("/ingress/session", fake.session)
    app.router.add_post(f"/ingress/page/{influx_app.QUERY}", fake.proxy)
    server = TestServer(app)
    await server.start_server()
    fake.at = f"http://127.0.0.1:{server.port}"
    with (
        patch.object(app_setup, "supervisor", return_value=fake),
        patch.object(influx_app, "supervisor", return_value=fake),
        # each version of Home Assistant has its own way there, and remembers it
        patch.object(
            influx_app,
            "connection",
            lambda h: (async_get_clientsession(h), fake.at, {"Authorization": "Bearer super"}),
        ),
        patch.object(app_setup, "app_url", lambda slug, port: influx.url),
        patch.object(app_setup, "START_LOOK", 0),
        patch.object(
            app_setup.addons, "async_installed", AsyncMock(side_effect=lambda h: fake.installed)
        ),
    ):
        yield fake
    await server.close()


@pytest.fixture
def no_copy(hass: HomeAssistant) -> Iterator[None]:
    """Home Assistant's own integration is not started here."""
    # there is none before 2026.3
    with patch(
        "homeassistant.components.influxdb.async_setup_entry", return_value=True, create=True
    ):
        yield


async def test_from_nothing_to_a_connection(
    hass: HomeAssistant, hass_ws_client: Any, influx: FakeInflux, apps: Supervisor, no_copy: None
) -> None:
    """Installed, started, database and user created: Home Assistant is connected."""
    entry = await setup_entry(hass)
    i = entry.runtime_data.influx
    status = await i.async_status()
    assert (status["apps"], status["can_install"]) == ([], True)
    client = await hass_ws_client(hass)
    with patch.object(i, "set_copy") as copy:
        msg = await _ws(client, {"type": f"{DOMAIN}/influx_setup", "install": True})
        assert msg["success"], msg
        await i.setup.async_wait()
    assert i.setup.state is None
    copy.assert_called_once_with(True)
    assert apps.done == ["install", "start"]
    assert "home_assistant" in influx.data
    # the app's page opened for the person who asked for it
    assert apps.user in [u.id for u in await hass.auth.async_get_users() if u.is_admin]
    assert set(influx.users) == {ADMIN, "homeassistant"}
    status = await i.async_status()
    if (await async_get_integration(hass, "influxdb")).config_flow:
        [connected] = hass.config_entries.async_entries("influxdb")
        assert connected.data["username"] == "homeassistant"
        assert (status["connected"], status["lines"]) == (True, None)
        with pytest.raises(InfluxError, match="influx_connected"):
            await i.async_setup(install=False, copy=False)
    else:
        assert "homeassistant" in status["lines"]


async def test_an_app_that_is_there(
    hass: HomeAssistant, influx: FakeInflux, apps: Supervisor, no_copy: None
) -> None:
    """Running, and without a sign-in switched on: nothing is installed, no user created."""
    entry = await setup_entry(hass)
    i = entry.runtime_data.influx
    with pytest.raises(InfluxError, match="influx_no_app"):
        await i.async_setup(install=False, copy=False)
    # newly installed: seen at once, and told from versions that need a token
    apps.add("started", "x_influxdbv2")
    assert [a["alone"] for a in (await i.async_status())["apps"]] == [False]
    apps.add("started")
    assert [(a["alone"], a["auth"]) for a in (await i.async_status())["apps"]] == [(True, True)]
    # its sign-in switched off: no access that only reads can be made for Grafana
    with patch.object(addons, "async_options", AsyncMock(return_value={"auth": False})):
        assert [a["auth"] for a in (await i.async_status())["apps"]] == [False]
    influx.users = {}
    await i.async_setup(install=False, copy=False)
    await i.setup.async_wait()
    assert (i.setup.state, apps.done, influx.users) == (None, [], {})


async def test_a_page_that_does_not_answer(
    hass: HomeAssistant, influx: FakeInflux, apps: Supervisor
) -> None:
    """The setup stops with a reason, and only one is at work at a time."""
    entry = await setup_entry(hass)
    i = entry.runtime_data.influx
    apps.add("stopped")
    apps.page = 502
    apps.may_start.clear()
    with patch.object(app_setup, "START_TIMEOUT", 0):
        status = await i.async_setup(install=False, copy=True)
        assert (status["setup_running"], status["setup"]["steps"]) == (True, ["start", "connect"])
        with pytest.raises(InfluxError, match="influx_busy"):
            await i.async_setup(install=False, copy=True)
        apps.may_start.set()
        await i.setup.async_wait()
    status = await i.async_status()
    assert (status["setup"]["step"], status["setup"]["error"]) == ("start", "app_start")
    assert status["connected"] is False


async def test_asking_through_the_page(hass: HomeAssistant, apps: Supervisor) -> None:
    """What goes wrong there says nothing of the question, which can hold a password."""
    client = influx_app.AppClient(hass, Connection("1", "http://x", "d"), influx_app.APP)
    with pytest.raises(InfluxError, match="influx_app"):
        await client.async_query("BROKEN")
    apps.at = "http://127.0.0.1:9"
    client = influx_app.AppClient(hass, Connection("1", "http://x", "d"), influx_app.APP)
    with pytest.raises(InfluxError, match="influx_app"):
        await client.async_query("SHOW USERS")


async def test_the_supervisor_is_reached_as_home_assistant_does(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """By its socket where there is one, else at its address with the token."""
    from homeassistant.components.hassio import handler  # noqa: PLC0415

    monkeypatch.setenv("SUPERVISOR", "192.0.2.1")
    monkeypatch.setenv("SUPERVISOR_TOKEN", "example")
    monkeypatch.delattr(handler, "get_supervisor_connection", raising=False)
    assert app_setup.connection(hass)[1:] == (
        "http://192.0.2.1",
        {"Authorization": "Bearer example"},
    )
    way = SimpleNamespace(session=object(), base_url="http://localhost/", auth_headers={})
    monkeypatch.setattr(handler, "get_supervisor_connection", lambda _: way, raising=False)
    assert app_setup.connection(hass) == (way.session, "http://localhost", {})


async def test_an_app_name_as_an_address(hass: HomeAssistant) -> None:
    """The name of an app's network has dashes; the client is Home Assistant's own."""
    assert app_setup.app_url("a0d7b954_influxdb", 8086) == "http://a0d7b954-influxdb:8086"
    with patch("homeassistant.components.hassio.get_supervisor_client", return_value="client"):
        assert app_setup.supervisor(hass) == "client"


async def test_a_user_for_grafana_can_only_read(
    hass: HomeAssistant, influx: FakeInflux, apps: Supervisor
) -> None:
    """Beside a user of that name who is there; taken back when nothing uses it."""
    apps.add("started")
    influx.users["grafana"] = "theirs"
    target = Connection("1", influx.url, "home_assistant", "homeassistant", "x")
    readers = influx_setup.Readers(influx_app.AppClient(hass, target, influx_app.APP), target)
    with patch.object(
        influx_app.AppClient,
        "async_query",
        autospec=True,
        side_effect=influx_app.AppClient.async_query,
    ) as asked:
        made = await readers.async_make()
    assert (made.username, made.database, made.url) == ("grafana_2", target.database, target.url)
    assert influx.users["grafana_2"] == made.password
    assert asked.call_args.args[1] == 'GRANT READ ON "home_assistant" TO "grafana_2"'
    for _ in range(2):
        await readers.async_forget()
    assert influx.users["grafana"] == "theirs"
    assert "grafana_2" not in influx.users


async def test_a_session_that_ended_is_renewed(hass: HomeAssistant, apps: Supervisor) -> None:
    """The Supervisor forgets one after a while: a new one is taken, once."""
    await setup_entry(hass)
    apps.add("started")
    client = influx_app.AppClient(hass, Connection("1", "http://x", "x"), influx_app.APP)
    await client.async_query("SHOW DATABASES")
    apps.sessions = 5
    await client.async_query("SHOW DATABASES")
    assert apps.sessions == 6
    # refused all the same: no third try
    apps.page = 401
    with pytest.raises(InfluxError, match="influx_app"):
        await client.async_query("SHOW DATABASES")
    assert apps.sessions == 7


@pytest.mark.parametrize("answer", ["[1]", '{"results": 5}', "no json"])
async def test_an_answer_of_another_shape(
    hass: HomeAssistant, influx: FakeInflux, apps: Supervisor, answer: str
) -> None:
    """The app's page answers with something else: an error of ours, without the query."""
    await setup_entry(hass)
    apps.add("started")
    apps.says = answer
    client = influx_app.AppClient(hass, Connection("1", "http://x", "x"), influx_app.APP)
    with pytest.raises(InfluxError, match="influx_app") as err:
        await client.async_query("CREATE USER x WITH PASSWORD 'secret'")
    assert "secret" not in err.value.detail


async def test_two_clicks_at_once(
    hass: HomeAssistant, influx: FakeInflux, apps: Supervisor, no_copy: None
) -> None:
    """The second is refused although the first is still being checked."""
    i = (await setup_entry(hass)).runtime_data.influx

    async def installed(_hass: HomeAssistant) -> list[dict[str, Any]]:
        await asyncio.sleep(0)
        return apps.installed

    app_setup.addons.async_installed.side_effect = installed
    said = await asyncio.gather(
        *(i.async_setup(copy=False, install=True) for _ in range(2)), return_exceptions=True
    )
    await i.setup.async_wait()
    assert [getattr(s, "key", None) for s in said] == [None, "busy"]
    assert apps.done == ["install", "start"]
