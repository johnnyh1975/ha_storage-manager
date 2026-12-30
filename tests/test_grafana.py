"""Finding Grafana, installing it, and giving it data source and dashboard."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from dataclasses import replace
import re
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.storage_manager import app_setup, diagnostics, grafana, usage
from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.coordinator import StorageCoordinator
from custom_components.storage_manager.grafana import Grafana, GrafanaError
from custom_components.storage_manager.grafana_dashboard import (
    CLOSED,
    UID,
    UNREAD,
    WORDS,
    Reads,
    by_name,
    dashboard,
    read_by,
)
from custom_components.storage_manager.influx_client import Connection, InfluxError
from custom_components.storage_manager.store import ManagerData, grafana_state

from .conftest import setup_entry
from .fake_grafana import FakeGrafana
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("socket_enabled", "prepared_hass")

SAID = {word: word.title() for word in WORDS}
INFLUX = "http://192.0.2.20:8086"
OWN = "192.0.2.10"


@pytest.fixture
async def server(socket_enabled: None) -> AsyncIterator[FakeGrafana]:
    """A Grafana that takes the app's standard sign-in."""
    fake = FakeGrafana()
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture(autouse=True)
def around(server: FakeGrafana) -> Iterator[dict[str, Any]]:
    """The network: nobody listens beside Home Assistant unless a test says so."""
    port = int(server.url.rsplit(":", 1)[1])
    about = {"port": port}
    ask = grafana._async_version

    async def version(hass: HomeAssistant, access: grafana.Access) -> str:
        if "192.0.2." in access.url or "//grafana" in access.url:
            raise GrafanaError("unreachable")
        # without a name to look up
        here = access.url.replace("localhost", "127.0.0.1")
        return await ask(hass, replace(access, url=here))

    with (
        patch.object(grafana, "_async_version", version),
        patch.object(grafana, "PORT", 9),
        # the other names would be looked up
        patch.object(grafana, "NEAR", ("localhost",)),
        patch.object(grafana, "_app_url", lambda slug: server.url),
        patch.object(app_setup, "START_LOOK", 0),
        patch(
            "custom_components.storage_manager.influx.InfluxClient.async_version",
            AsyncMock(return_value="1.13.2"),
        ),
        patch.object(grafana.network, "async_get_source_ip", AsyncMock(return_value=OWN)),
    ):
        yield about


class Apps:
    """The Supervisor: which apps are installed and what the store has."""

    def __init__(self, server: FakeGrafana) -> None:
        """No app, but one in the store."""
        self.installed: list[dict[str, Any]] = []
        self.available = True
        self.fails: str | None = None
        self.done: list[str] = []
        self.store = SimpleNamespace(addon_info=self._info, install_addon=self._install)
        self.addons = SimpleNamespace(start_addon=self._start)

    def add(self, state: str) -> None:
        """The Grafana app."""
        about = {"slug": grafana.APP, "name": "Grafana", "version": "13.1.0", "state": state}
        self.installed = [about]

    async def _info(self, slug: str) -> SimpleNamespace:
        return SimpleNamespace(available=self.available)

    async def _install(self, slug: str) -> None:
        if self.fails == "install":
            raise RuntimeError("no space")
        self.done.append(f"install {slug}")
        self.add("stopped")

    async def _start(self, slug: str) -> None:
        if self.fails == "start":
            raise RuntimeError("port in use")
        self.done.append(f"start {slug}")
        self.installed[0]["state"] = "started"


@pytest.fixture
def apps(server: FakeGrafana) -> Iterator[Apps]:
    """Home Assistant with a Supervisor."""
    fake = Apps(server)
    with (
        patch.object(grafana, "is_hassio", return_value=True),
        patch.object(app_setup, "supervisor", return_value=fake),
        patch.object(
            grafana.addons, "async_installed", AsyncMock(side_effect=lambda hass: fake.installed)
        ),
    ):
        yield fake


def _connect(hass: HomeAssistant, **data: Any) -> None:
    entry = MockConfigEntry(
        domain="influxdb",
        data={
            "api_version": "1",
            "host": "192.0.2.20",
            "port": 8086,
            "database": "ha",
            "username": "ha",
            "password": "secret-influx",
            **data,
        },
    )
    entry.add_to_hass(hass)


@pytest.fixture
async def coordinator(hass: HomeAssistant) -> StorageCoordinator:
    """Storage Manager beside a connected InfluxDB."""
    entry = await setup_entry(hass)
    _connect(hass)
    return entry.runtime_data


async def _finish(g: Grafana) -> dict[str, Any]:
    await g.setup.async_wait()
    return await g.async_status()


async def _set_up(g: Grafana, **entered: Any) -> dict[str, Any]:
    await g.async_setup(words=SAID, **entered)
    return await _finish(g)


# ---- finding ---------------------------------------------------------------


async def test_nothing_without_influxdb(hass: HomeAssistant) -> None:
    """Without InfluxDB there is nothing to draw; what is there is found all the same."""
    entry = await setup_entry(hass)
    g = entry.runtime_data.grafana
    status = await g.async_status()
    assert (status["influx"], status["ready"]) == (False, None)
    assert (status["found"]["app"], status["found"]["other"]) == (None, None)
    with pytest.raises(GrafanaError, match="grafana_no_influx"):
        await g.async_setup(words=SAID)


async def test_nobody_signs_in_before_the_button(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """The app is found by a question everybody may ask; its known sign-in waits for the click."""
    apps.add("started")
    server.boards = {"heat": {"title": "Heating"}, UID: {"title": "ours"}}
    server.sources = [
        {"uid": "i1", "name": "My Influx", "type": "influxdb", "url": INFLUX, "database": "ha"}
    ]
    found = (await coordinator.grafana.async_status())["found"]
    assert found["app"]["started"] is True
    assert found["other"] == {"url": server.url, "version": "13.3.0"}
    assert set(server.asked) == {"GET /api/health"}


async def test_the_app_with_another_user(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """The standard sign-in was replaced: the click says so, and asks to sign in."""
    apps.add("started")
    server.users = {"me": "mine"}
    with pytest.raises(GrafanaError, match="grafana_denied"):
        await coordinator.grafana.async_setup(words=SAID)
    status = await _set_up(coordinator.grafana, username="me", password="mine")
    assert status["ready"]["error"] is None
    data = coordinator.store.data.grafana
    assert (data["app"], data["token"]) == (grafana.APP, "glsa_0")
    # without an access of its own the standard sign-in is not tried in its place
    server.broken = {"/api/serviceaccounts": 403}
    status = await _set_up(coordinator.grafana, username="me", password="mine")
    assert (status["ready"]["error"], status["ready"]["access"]) == (None, None)


async def test_no_app_but_one_to_install(coordinator: StorageCoordinator, apps: Apps) -> None:
    """Nothing there: the store has the app, unless not for this computer."""
    g = coordinator.grafana
    found = (await g.async_status())["found"]
    assert (found["app"], found["other"], found["can_install"]) == (None, None, True)
    # looked up once a minute, not at every look at the page
    apps.available = False
    assert (await g.async_status())["found"]["can_install"] is True
    g._found = None
    assert (await g.async_status())["found"]["can_install"] is False
    with pytest.raises(GrafanaError, match="grafana_no_app"):
        await g.async_setup(words=SAID)


async def test_found_beside_home_assistant(
    coordinator: StorageCoordinator, server: FakeGrafana, around: dict[str, Any]
) -> None:
    """A Grafana on this computer is found without a Supervisor; it cannot be installed then."""
    with patch.object(grafana, "PORT", around["port"]):
        status = await coordinator.grafana.async_status()
    assert (status["supervised"], status["found"]["can_install"]) == (False, False)
    assert status["found"]["other"]["version"] == "13.3.0"
    assert set(server.asked) == {"GET /api/health"}


@pytest.mark.parametrize("url", ["", "ftp://h", "http://u:p@h", "http://h?x=1", "http://[x"])
async def test_an_address_that_is_none(coordinator: StorageCoordinator, url: str) -> None:
    """Said at once."""
    with pytest.raises(GrafanaError, match="grafana_address"):
        await coordinator.grafana.async_probe(url, True)


async def test_the_answer_at_an_address(
    coordinator: StorageCoordinator, server: FakeGrafana
) -> None:
    """Something else than Grafana, nobody, and one that hides its version."""
    g = coordinator.grafana
    assert (await g.async_probe(server.url.removeprefix("http://"), True))["version"] == "13.3.0"
    server.health = {"database": "ok"}
    assert (await g.async_probe(server.url, True))["version"] == ""
    server.health = {"status": "green"}
    with pytest.raises(GrafanaError, match="grafana_not_grafana"):
        await g.async_probe(server.url, True)
    with pytest.raises(GrafanaError, match="grafana_unreachable"):
        await g.async_probe("http://127.0.0.1:9", True)


# ---- setting up ------------------------------------------------------------


async def test_install_start_and_set_up(
    hass: HomeAssistant, coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """From nothing to a dashboard, and the copy of the statistics with it."""
    hass.states.async_set(
        "sensor.kitchen", "21", {"unit_of_measurement": "°C", "device_class": "temperature"}
    )
    with patch.object(coordinator.influx, "set_copy") as copy:
        status = await _set_up(coordinator.grafana, install=True, copy=True)
    copy.assert_called_once_with(True)
    assert apps.done == [f"install {grafana.APP}", f"start {grafana.APP}"]
    assert status["job"] is None
    ready = status["ready"]
    assert (ready["error"], ready["app"], ready["empty"]) == (None, grafana.APP, False)
    assert (ready["entity"], ready["source_made"], ready["dashboards"]) == ("kitchen", True, 0)
    [source] = server.sources
    assert (source["url"], source["jsonData"]["dbName"], source["user"]) == (INFLUX, "ha", "ha")
    assert source["secureJsonData"] == {"password": "secret-influx"}
    assert server.boards[UID]["title"] == "Title"
    # the app's sign-in is known: nothing of it is stored, and no access made
    data = coordinator.store.data.grafana
    assert (data["app"], data["token"], server.accounts) == (grafana.APP, None, [])
    assert coordinator.store.data.history[-1]["action"] == "grafana_set_up"
    # kept over a restart
    assert ManagerData.from_dict(coordinator.store.data.as_dict()).grafana == data


@pytest.mark.parametrize("step", ["install", "start"])
async def test_a_failed_step_says_so_and_can_be_repeated(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps, step: str
) -> None:
    """The step and its error stay on the page; the next try begins where it stopped."""
    apps.fails = step
    status = await _set_up(coordinator.grafana, install=True)
    assert (status["job"]["step"], status["job"]["error"]) == (step, f"app_{step}")
    assert status["ready"] is None
    assert coordinator.store.data.grafana["url"] is None
    apps.fails = None
    status = await _set_up(coordinator.grafana, install=True)
    assert (status["job"], status["ready"]["error"]) == (None, None)


async def test_an_app_that_never_answers(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """Waiting ends."""
    apps.add("stopped")
    server.broken = {"/api/health": 502}
    with patch.object(app_setup, "START_TIMEOUT", 0):
        status = await _set_up(coordinator.grafana)
    assert (status["job"]["step"], status["job"]["error"]) == ("start", "app_start")


async def test_a_step_that_breaks_unexpectedly(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """The page shows an error, not a setup without an end."""
    apps.add("started")
    with patch.object(grafana, "dashboard", side_effect=KeyError("x")):
        status = await _set_up(coordinator.grafana)
    assert status["running"] is False
    assert (status["job"]["step"], status["job"]["error"]) == ("dashboard", "setup_failed")


async def test_only_one_setup_at_a_time(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """A second click changes nothing; the page shows the step at work."""
    g = coordinator.grafana
    waits = asyncio.Event()

    async def slow(slug: str) -> None:
        await waits.wait()
        await apps._install(slug)

    apps.store.install_addon = slow
    status = await g.async_setup(words=SAID, install=True)
    assert (status["running"], status["job"]["step"]) == (True, "install")
    assert status["job"]["steps"] == ["install", "start", "source", "dashboard", "check"]
    with pytest.raises(GrafanaError, match="grafana_busy"):
        await g.async_setup(words=SAID)
    with pytest.raises(GrafanaError, match="grafana_busy"):
        await g.async_remove()
    waits.set()
    await _finish(g)


async def test_two_clicks_at_once(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """The second is refused although the first is still being checked."""
    apps.add("started")
    g = coordinator.grafana
    with patch.object(g, "async_plan", AsyncMock(side_effect=g.async_plan)) as plan:
        said = await asyncio.gather(
            *(g.async_setup(words=SAID) for _ in range(2)), return_exceptions=True
        )
    assert [getattr(s, "key", None) for s in said] == [None, "busy"]
    assert plan.await_count == 1
    assert (await _finish(g))["ready"]["error"] is None
    # what was refused holds up nothing
    with pytest.raises(GrafanaError, match="grafana_denied"):
        await g.async_setup(words=SAID, username="me", password="no")
    assert (await _set_up(g))["ready"]["error"] is None


async def test_a_working_data_source_is_used(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """One for the same database that works stays the only one; others do not count."""
    apps.add("started")
    fitting = {
        "uid": "i1",
        "name": "My Influx",
        "type": "influxdb",
        "url": f"{INFLUX}/",
        "jsonData": {"dbName": "ha"},
    }
    others = [
        {**fitting, "uid": "a", "url": "http://192.0.2.30:8086"},
        {**fitting, "uid": "b", "jsonData": {"dbName": "other"}},
        {**fitting, "uid": "c", "jsonData": {"dbName": "ha", "version": "Flux"}},
        {**fitting, "uid": "d", "type": "prometheus"},
    ]
    server.sources = [*others, fitting]
    status = await _set_up(coordinator.grafana)
    assert (status["ready"]["source"], status["ready"]["source_made"]) == ("My Influx", False)
    assert len(server.sources) == 5
    assert server.boards[UID]["panels"][0]["datasource"]["uid"] == "i1"


async def test_a_data_source_that_does_not_work_is_not_used(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """Ours comes beside it, with the address Grafana reaches; again, it is changed, not doubled."""
    apps.add("started")
    [connected] = coordinator.hass.config_entries.async_entries("influxdb")
    coordinator.hass.config_entries.async_update_entry(
        connected, data={**connected.data, "host": "localhost"}
    )
    there = {
        "uid": "i1",
        "name": "My Influx",
        "type": "influxdb",
        "url": "http://localhost:8086",
        "jsonData": {"dbName": "ha"},
    }
    server.sources = [there]
    server.reaches = {f"http://{OWN}:8086"}
    for _ in range(2):
        status = await _set_up(coordinator.grafana)
        assert status["ready"]["source_made"] is True
        assert [s["uid"] for s in server.sources] == ["i1", UID]
        assert server.sources[1]["url"] == f"http://{OWN}:8086"
    before = [dict(s) for s in server.sources]
    server.reaches = set()
    # another InfluxDB by now, which this Grafana does not reach
    coordinator.hass.config_entries.async_update_entry(
        connected, data={**connected.data, "host": "192.0.2.77"}
    )
    status = await _set_up(coordinator.grafana)
    assert (status["job"]["step"], status["job"]["error"]) == ("source", "grafana_source")
    # one that was there before stays as it was: dashboards may use it
    assert server.sources == before


async def test_what_an_interrupted_setup_left_is_not_taken_for_theirs(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """The data source that was only tried goes, and ours is made."""
    apps.add("started")
    await _set_up(coordinator.grafana)
    [ours] = server.sources
    server.sources = [{**ours, "uid": f"{UID}-new", "name": "left"}]
    status = await _set_up(coordinator.grafana)
    assert status["ready"]["source_made"] is True
    assert [s["uid"] for s in server.sources] == [UID]


async def test_the_sign_in_goes_to_the_connected_influxdb_only(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """Another InfluxDB on Home Assistant's own computer is not taken for the one elsewhere."""
    apps.add("started")
    server.sources = [
        {
            "uid": "i1",
            "name": "Another",
            "type": "influxdb",
            "url": f"http://{OWN}:8086",
            "jsonData": {"dbName": "ha"},
        }
    ]
    server.reaches = {f"http://{OWN}:8086"}
    made: list[str] = []
    wanted = grafana._source

    def source(influx: Connection, url: str, reads: bool) -> dict[str, Any]:
        made.append(url)
        return wanted(influx, url, reads)

    with patch.object(grafana, "_source", source):
        status = await _set_up(coordinator.grafana)
    assert (status["job"]["step"], status["job"]["error"]) == ("source", "grafana_source")
    assert made == [INFLUX]
    # and the one made for nothing, which holds the sign-in, is taken back
    assert [s["uid"] for s in server.sources] == ["i1"]


async def test_the_exact_address_wins(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """Of two that fit, the one with the address InfluxDB is connected by, whatever the order."""
    fit = {"name": "x", "type": "influxdb", "jsonData": {"dbName": "ha"}}
    server.sources = [
        {**fit, "uid": "own", "url": f"http://{OWN}:8086"},
        {**fit, "uid": "exact", "url": "http://localhost:8086"},
    ]
    found = await coordinator.grafana._async_fitting(
        grafana.Access(server.url, "admin", "hassio"),
        Connection("1", "http://localhost:8086", "ha"),
    )
    assert found is not None
    assert found.uid == "exact"


async def test_a_name_that_is_taken(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """A data source of the person's own with our name stays; ours gets another."""
    apps.add("started")
    server.sources = [
        {"uid": "x", "name": grafana.SOURCE_NAME, "type": "influxdb", "url": "http://192.0.2.9"}
    ]
    for _ in range(2):
        status = await _set_up(coordinator.grafana)
        assert status["ready"]["source"] == f"{grafana.SOURCE_NAME} (Storage Manager)"
        assert [s["uid"] for s in server.sources] == ["x", UID]


@pytest.mark.parametrize("old", [True, False])
async def test_a_dashboard_with_our_title_stays(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps, old: bool
) -> None:
    """Grafana up to 11 writes over one of the same title; ours takes another title then."""
    apps.add("started")
    server.old = old
    mine = {"title": SAID["title"], "panels": ["mine"]}
    second = {"title": f"{SAID['title']} (storage manager)"}
    server.boards = {"mine": mine, "second": second}
    for _ in range(2):
        assert (await _set_up(coordinator.grafana))["ready"]["error"] is None
        assert (server.boards["mine"], server.boards["second"]) == (mine, second)
        assert server.boards[UID]["title"] == f"{SAID['title']} (Storage Manager 2)"
    # one in a folder this user may not see is not written over either
    del server.boards[UID]
    with patch.object(coordinator.grafana, "_async_boards", AsyncMock(return_value=[])):
        assert (await _set_up(coordinator.grafana))["job"] is None or old
    assert server.boards["mine"] == mine


async def test_a_grafana_elsewhere_keeps_no_password(
    hass: HomeAssistant, coordinator: StorageCoordinator, server: FakeGrafana
) -> None:
    """Signed in to once: an access of our own is made, once, and only that is stored."""
    server.users = {"boss": "secret-boss"}
    g = coordinator.grafana
    with pytest.raises(GrafanaError, match="grafana_denied"):
        await g.async_setup(words=SAID, url=server.url)
    with pytest.raises(GrafanaError, match="grafana_denied"):
        await g.async_setup(words=SAID, url=server.url, username="boss", password="wrong")
    for _ in range(2):
        status = await _set_up(g, url=server.url, username="boss", password="secret-boss")
    assert server.accounts == ["Storage Manager"]
    data = coordinator.store.data.as_dict()["grafana"]
    assert (data["app"], data["token"]) == (None, "glsa_1")
    # the one before was taken back, which only an administrator can
    assert list(server.tokens) == ["glsa_1"]
    assert "secret-boss" not in str(coordinator.store.data.as_dict())
    # a browser is on another computer: its "localhost" is not Home Assistant's
    assert status["ready"]["link"] == server.url.replace("127.0.0.1", OWN)
    # nor in what someone sends us with a report
    [entry] = hass.config_entries.async_entries(DOMAIN)
    said = str(await diagnostics.async_get_config_entry_diagnostics(hass, entry))
    assert "glsa_1" not in said
    assert "127.0.0.1" not in said


async def test_a_token_is_enough(coordinator: StorageCoordinator, server: FakeGrafana) -> None:
    """An access of our own is made with it, and only that is kept; too weak a one is refused."""
    server.tokens = {"adm": "Admin", "view": "Viewer"}
    g = coordinator.grafana
    with pytest.raises(GrafanaError, match="grafana_not_allowed"):
        await g.async_setup(words=SAID, url=server.url, token="view")
    await _set_up(g, url=server.url, token="adm")
    assert server.tokens[coordinator.store.data.grafana["token"]] == "Editor"
    assert server.accounts == ["Storage Manager"]


async def test_the_influxdb_app_gets_a_user_who_only_reads(
    hass: HomeAssistant, server: FakeGrafana, apps: Apps
) -> None:
    """Made once for Grafana; Home Assistant's own access, which can delete, is not handed on."""
    entry = await setup_entry(hass)
    _connect(hass, host="a0d7b954-influxdb")
    apps.add("started")
    apps.installed.append({"slug": "a0d7b954_influxdb", "name": "InfluxDB", "state": "started"})
    g = entry.runtime_data.grafana
    assert (await g.async_status())["read_only"] is True

    async def reader(readers: Any) -> Any:
        return replace(readers.target, username="grafana", password="reads")

    with (
        patch.object(
            grafana.influx_setup.Readers, "async_make", autospec=True, side_effect=reader
        ) as make,
        patch.object(grafana.influx_setup.Readers, "async_forget", AsyncMock()) as forget,
    ):
        server.reaches = set()
        assert (await _set_up(g))["job"]["error"] == "grafana_source"
        forget.assert_awaited_once()
        # with it the data source, whose user is gone
        assert server.sources == []
        # Storage Manager is unloaded in the middle of it
        with patch.object(g, "_async_works", AsyncMock(side_effect=asyncio.CancelledError)):
            await g.async_setup(words=SAID)
            await asyncio.wait([g.setup._task])
        assert (forget.await_count, server.sources) == (2, [])
        g.setup.state = None
        make.reset_mock()
        server.reaches = None
        for _ in range(2):
            ready = (await _set_up(g))["ready"]
            assert (ready["source_made"], ready["read_only"]) == (True, True)
        # the second time the one that is there is kept
        assert make.call_count == 1
        [source] = server.sources
        assert (source["user"], source["secureJsonData"]) == ("grafana", {"password": "reads"})
        # one from before, with Home Assistant's access, is changed
        source["user"] = "ha"
        source["jsonData"][grafana.READS] = False
        await _set_up(g)
        assert [s["user"] for s in server.sources] == ["grafana"]
        server.sources.clear()
        make.side_effect = grafana.InfluxError("app")
        assert (await _set_up(g))["job"]["error"] == "grafana_reader"


@pytest.mark.parametrize("arrived", [True, False])
async def test_a_stop_at_the_end_leaves_grafana_its_access(
    hass: HomeAssistant, server: FakeGrafana, apps: Apps, arrived: bool
) -> None:
    """Set up again, and stopped once our data source may use the new access: that one stays."""
    entry = await setup_entry(hass)
    _connect(hass, host="a0d7b954-influxdb")
    apps.add("started")
    apps.installed.append({"slug": "a0d7b954_influxdb", "name": "InfluxDB", "state": "started"})
    g = entry.runtime_data.grafana
    users: list[str] = []

    async def make(client: Any, target: Any, there: Any, name: str, right: str) -> Any:
        users.append(f"{name}{len(users)}")
        return replace(target, username=users[-1], password="reads")

    async def forget(client: Any, user: str) -> None:
        users.remove(user)

    good = grafana._async_good

    async def stops(hass: HomeAssistant, access: Any, method: str, path: str, **more: Any) -> Any:
        found = None
        if (method, path) != ("PUT", f"/api/datasources/uid/{UID}"):
            return await good(hass, access, method, path, **more)
        if arrived:
            found = await good(hass, access, method, path, **more)
        raise asyncio.CancelledError(found)

    with (
        patch.object(grafana.influx_setup, "_async_names", AsyncMock(return_value=set())),
        patch.object(grafana.influx_setup, "_async_user_v1", make),
        patch.object(grafana.influx_setup, "_async_forget_v1", forget),
    ):
        await _set_up(g)
        [source] = server.sources
        # with Home Assistant's own access, as before there was one that only reads
        source["jsonData"][grafana.READS] = False
        with patch.object(grafana, "_async_good", stops):
            await g.async_setup(words=SAID)
            await asyncio.wait([g.setup._task])
        g.setup.state = None
        [source] = server.sources
        assert source["user"] in users
        assert source["uid"] == UID
        # and the next setup goes through
        assert (await _set_up(g))["ready"]["read_only"] is True
        assert server.sources[0]["user"] in users


async def test_no_access_of_our_own(coordinator: StorageCoordinator, server: FakeGrafana) -> None:
    """Where none can be made the dashboard is there all the same, only not looked after."""
    server.broken = {"/api/serviceaccounts": 404}
    status = await _set_up(coordinator.grafana, url=server.url, username="admin", password="hassio")
    assert (status["ready"]["error"], status["ready"]["dashboards"]) == (None, None)
    assert status["ready"]["access"] is None
    assert UID in server.boards
    # what the others read stays unknown, and is said to be
    assert await coordinator.grafana.async_readers(["sensor.a"]) == Reads(unknown=CLOSED)
    assert (await coordinator.grafana.async_reads(["sensor.a"]) or {})["unknown"] is True
    found = await coordinator.entity_list.async_usage({"sensor.a"})
    assert "Grafana" in found["sensor.a"].unseen
    assert found["sensor.a"].unknown is False
    assert (await coordinator.grafana.async_remove())["left"] is True


async def test_influxdb_with_a_token(hass: HomeAssistant, server: FakeGrafana, apps: Apps) -> None:
    """Versions 2 and 3 sign in by a header; an own certificate goes along, none checked neither."""
    entry = await setup_entry(hass)
    settings = {"api_version": "2", "url": "http://localhost:8086", "bucket": "b", "token": "tok"}
    _connect(hass, **settings, verify_ssl=False)
    apps.add("started")
    g = entry.runtime_data.grafana
    with patch.object(entry.runtime_data.influx, "async_version", AsyncMock(return_value="3.12")):
        await _set_up(g)
    [source] = server.sources
    assert source["jsonData"] == {
        "dbName": "b",
        "httpMode": "POST",
        "tlsSkipVerify": True,
        "httpHeaderName1": "Authorization",
    }
    assert source["secureJsonData"] == {"httpHeaderValue1": "Token tok"}
    # InfluxDB 3 Core reads three days at once
    assert server.boards[UID]["time"]["from"] == "now-3d"


async def test_an_own_certificate_goes_along(
    hass: HomeAssistant, server: FakeGrafana, apps: Apps, tmp_path: Any
) -> None:
    """Grafana checks InfluxDB with the same one; a file that is gone is an error."""
    pem = tmp_path / "ca.pem"
    pem.write_text("CERT")
    entry = await setup_entry(hass)
    _connect(hass, ssl=True, ssl_ca_cert=str(pem))
    apps.add("started")
    g = entry.runtime_data.grafana
    with patch.object(entry.runtime_data.influx, "async_version", AsyncMock(return_value="1.8")):
        await _set_up(g)
        assert server.sources[0]["secureJsonData"]["tlsCACert"] == "CERT"
        pem.unlink()
        server.reaches = set()
        assert (await _set_up(g))["job"]["error"] == "grafana_source"


@pytest.mark.parametrize(
    ("influx", "where", "first"),
    [
        # "localhost" and an app's name mean nothing on another computer
        ("http://localhost:8086", "http://192.0.2.20:3000", f"http://{OWN}:8086"),
        ("http://a0d7b954-influxdb:8086", "http://192.0.2.20:3000", f"http://{OWN}:8086"),
        ("http://localhost:8086", "http://localhost:3000", "http://localhost:8086"),
        ("http://localhost:8086", "http://a0d7b954-grafana:3000", f"http://{OWN}:8086"),
        # looks like an app and is none: a computer in the network
        ("http://my-server:8086", "http://192.0.2.20:3000", "http://my-server:8086"),
        (
            "http://a0d7b954-influxdb:8086",
            "http://a0d7b954-grafana:3000",
            "http://a0d7b954-influxdb:8086",
        ),
    ],
)
async def test_the_address_grafana_knows_influxdb_by(
    coordinator: StorageCoordinator, apps: Apps, influx: str, where: str, first: str
) -> None:
    """The best one first."""
    apps.installed = [{"slug": "a0d7b954_influxdb"}, {"slug": "a0d7b954_grafana"}]
    connection = Connection("1", influx, "ha")
    assert (await coordinator.grafana._async_urls(connection, where))[0] == first


async def test_nothing_in_influxdb_yet(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """Set up, but the charts will be empty: said."""
    apps.add("started")
    server.empty = True
    assert (await _set_up(coordinator.grafana))["ready"]["empty"] is True


# ---- afterwards ------------------------------------------------------------


async def test_a_dashboard_that_was_deleted(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """Said, and offered again; another InfluxDB than before is said too."""
    apps.add("started")
    await _set_up(coordinator.grafana)
    server.boards.clear()
    status = await coordinator.grafana.async_status()
    assert status["ready"]["error"] == "gone"
    assert status["found"]["app"]["started"] is True
    coordinator.store.data.grafana["target"] = "else"
    assert (await coordinator.grafana.async_status())["ready"]["moved"] is True
    server.broken = {"/api/health": 502}
    assert (await coordinator.grafana.async_status())["ready"]["error"] == "not_grafana"


async def test_the_app_was_stopped_or_removed(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """Started or installed again from the page, instead of only looking again."""
    apps.add("started")
    g = coordinator.grafana
    await _set_up(g)
    away = AsyncMock(side_effect=grafana.GrafanaError("unreachable"))
    with patch.object(grafana, "_async_version", away):
        # it runs and does not answer: that may pass
        assert (await g.async_status())["ready"]["error"] == "unreachable"
        apps.add("stopped")
        status = await g.async_status()
        assert (status["ready"]["error"], status["found"]["app"]["started"]) == ("off", False)
        apps.installed = []
        status = await g.async_status()
        assert (status["ready"]["error"], status["found"]["can_install"]) == ("off", True)


async def test_removing_takes_only_our_dashboard(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """The others and the data source stay; one that is gone does not hold it up."""
    apps.add("started")
    server.boards = {"heat": {"title": "Heating"}}
    g = coordinator.grafana
    await _set_up(g)
    status = await g.async_remove()
    assert (status["left"], status["ready"]) == (False, None)
    assert list(server.boards) == ["heat"]
    assert len(server.sources) == 1
    assert coordinator.store.data.grafana == grafana_state()
    assert "read" in coordinator.store.data.grafana
    for broken in ({"/api/dashboards/uid": 500}, {"/api/dashboards/uid": 401}):
        server.broken = {}
        await _set_up(g)
        server.broken = broken
        assert (await g.async_remove())["left"] is True


BOARDS = {
    "heat": {
        "title": "Heating",
        "panels": [
            {
                "datasource": {"uid": "i1", "type": "influxdb"},
                "targets": [{"query": "SELECT * FROM x WHERE \"entity_id\" = 'hall_temp'"}],
            },
            {"panels": [{"datasource": "DB", "targets": [{"rawSql": "'sensor.power'"}]}]},
            {"datasource": {"uid": "p"}, "targets": [{"expr": '{entity="sensor.outside"}'}]},
        ],
    }
}
SOURCES = [
    {"uid": "i1", "name": "Influx", "type": "influxdb"},
    {"uid": "d1", "name": "DB", "type": "mysql"},
    {"uid": "p", "name": "Prom", "type": "prometheus"},
]


async def test_what_other_dashboards_read(
    hass: HomeAssistant, coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """From InfluxDB it is said before a deletion there; from the database it protects the history."""
    apps.add("started")
    server.boards, server.sources = dict(BOARDS), list(SOURCES)
    g = coordinator.grafana
    await _set_up(g)
    wanted = ["sensor.hall_temp", "sensor.power", "sensor.outside", "sensor.none"]
    readers = await g.async_readers(wanted)
    assert readers == Reads({"sensor.hall_temp": ["Heating"]}, {"sensor.power": ["Heating"]})
    # cached; and as last known when Grafana does not answer
    before = len(server.asked)
    await g.async_readers(wanted)
    assert len(server.asked) == before
    server.broken = {"/api": 500}
    assert await g.async_readers([*wanted, "sensor.new"]) == readers
    said = {"entities": 1, "dashboards": ["Heating"], "count": 1, "unknown": False}
    assert await g.async_reads(wanted) == said
    assert await g.async_reads(["sensor.power"]) is None

    found = await usage.async_collect(hass, wanted, grafana=readers)
    assert found["sensor.power"].outside == [
        {"app": "Grafana", "where": "Heating", "reads": "history"}
    ]
    assert found["sensor.hall_temp"].outside == []
    # and through the entity list
    found = await coordinator.entity_list.async_usage(set(wanted))
    assert found["sensor.power"].outside[0]["app"] == "Grafana"


async def test_dashboards_never_read_are_not_none(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """Until Grafana was read once nothing counts as unused, and a deletion says so."""
    apps.add("started")
    server.boards, server.sources = dict(BOARDS), list(SOURCES)
    g = coordinator.grafana
    await _set_up(g)
    server.broken = {"/api/search": 500}
    assert await g.async_readers(["sensor.power"]) == Reads(unknown=UNREAD)
    assert await g.async_reads(["sensor.x"]) == {
        "entities": 0,
        "dashboards": [],
        "count": 0,
        "unknown": True,
    }
    assert (await coordinator.entity_list.async_usage({"sensor.power"}))["sensor.power"].unknown
    server.broken = {}
    with patch.object(grafana, "FOUND_AGE", -1):
        assert (await g.async_readers(["sensor.power"])).unknown is None
    assert await g.async_reads(["sensor.x"]) is None


async def test_one_dashboard_that_fails_does_not_hold_up_the_others(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """It is said that there may be more; what the failing one read last time still counts."""
    apps.add("started")
    server.sources = list(SOURCES)
    server.boards = {**BOARDS, "odd": {"title": "Odd"}}
    g = coordinator.grafana
    await _set_up(g)
    server.broken = {"/api/dashboards/uid/odd": 500}
    wanted = ["sensor.power", "sensor.hall_temp"]
    known = {"sensor.hall_temp": ["Heating"]}, {"sensor.power": ["Heating"]}
    assert await g.async_readers(wanted) == Reads(*known, CLOSED)
    used = await coordinator.entity_list.async_usage({*wanted, "sensor.x"})
    assert used["sensor.power"].outside and not used["sensor.x"].unknown
    server.broken = {"/api/dashboards/uid/heat": 500}
    g._read = None
    assert await g.async_readers(wanted) == Reads(*known, CLOSED)
    # and it is still said when Grafana does not answer at all
    server.broken = {"/api": 500}
    g._read = None
    assert await g.async_readers(wanted) == Reads(*known, CLOSED)


async def test_a_removed_app_never_read_is_not_waited_for(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """Else nothing would count as unused ever again; one that is only stopped comes back."""
    apps.add("started")
    g = coordinator.grafana
    await _set_up(g)
    server.broken = {"/api": 500}
    apps.add("stopped")
    assert (await g.async_readers(["sensor.x"])).unknown == UNREAD
    apps.installed = []
    g._read = None
    assert (await g.async_readers(["sensor.x"])).unknown == CLOSED


async def test_another_grafana_starts_without_the_readers_of_the_first(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """What the dashboards of the one before read says nothing about this one."""
    apps.add("started")
    server.boards, server.sources = dict(BOARDS), list(SOURCES)
    g = coordinator.grafana
    await _set_up(g)
    assert (await g.async_readers(["sensor.power"])).database
    server.boards = {}
    await _set_up(g)
    server.broken = {"/api": 500}
    assert await g.async_readers(["sensor.power"]) == Reads(unknown=UNREAD)


async def test_our_token_in_another_grafana_is_not_taken_back_here(
    coordinator: StorageCoordinator, server: FakeGrafana
) -> None:
    """The same number may be somebody else's there."""
    server.users = {"boss": "secret-boss"}
    g = coordinator.grafana
    signed = {"url": server.url, "username": "boss", "password": "secret-boss"}
    await _set_up(g, **signed)
    coordinator.store.data.grafana["token_at"] = "http://192.0.2.40:3000 0/tokens/0"
    await _set_up(g, **signed)
    assert list(server.tokens) == ["glsa_0", "glsa_1"]


async def test_more_dashboards_than_one_answer_holds(
    coordinator: StorageCoordinator, server: FakeGrafana, apps: Apps
) -> None:
    """Page by page; where even that ends too early, it is said."""
    apps.add("started")
    g = coordinator.grafana
    await _set_up(g)
    server.boards |= {f"b{i}": {"title": f"b{i}"} for i in range(6)} | BOARDS
    with patch.object(grafana, "PAGE", 3), patch.object(grafana, "MAX_DASHBOARDS", 12):
        assert (await g.async_status())["ready"]["dashboards"] == 7
        assert await g.async_readers(["sensor.power"]) == Reads({}, {"sensor.power": ["Heating"]})
        server.boards |= {f"c{i}": {"title": f"c{i}"} for i in range(20)}
        g._read = None
        assert (await g.async_readers(["sensor.power"])).unknown == CLOSED


async def test_a_deletion_in_influxdb_names_them(coordinator: StorageCoordinator) -> None:
    """All entities it takes from are asked about, not only the ones it lists."""
    names = [f"sensor.s{i}" for i in range(100)]
    with (
        patch.object(
            coordinator.influx.keep, "async_preview", AsyncMock(return_value=({"points": 5}, names))
        ),
        patch.object(coordinator.grafana, "async_reads", AsyncMock(return_value={"count": 1})) as r,
    ):
        found = await coordinator.async_influx_keep({"default": 30}, dry_run=True, final=False)
    r.assert_awaited_once_with(names)
    assert found == {"points": 5, "grafana": {"count": 1}}


async def test_the_version_of_influxdb(coordinator: StorageCoordinator) -> None:
    """Without the "v" of version 2; "" when it does not answer."""
    client = "custom_components.storage_manager.influx.InfluxClient.async_version"
    connection = Connection("1", INFLUX, "ha")
    with patch(client, AsyncMock(return_value="v2.10")):
        assert await coordinator.influx.async_version(connection) == "2.10"
    with patch(client, AsyncMock(side_effect=InfluxError("unreachable"))):
        assert await coordinator.influx.async_version(connection) == ""


async def test_the_store_without_an_answer(coordinator: StorageCoordinator, apps: Apps) -> None:
    """A Supervisor that is busy: not offered, no error."""
    apps.store.addon_info = AsyncMock(side_effect=RuntimeError)
    assert (await coordinator.grafana.async_status())["found"]["can_install"] is False


# ---- dashboards ------------------------------------------------------------


def test_the_dashboard_follows_the_time_chosen() -> None:
    """No chart has a time of its own, and each entity can be chosen, whatever its domain."""
    board = dashboard("src", SAID, "hall", "now-1y")
    assert [p["id"] for p in board["panels"]] == [1, 2, 3, 4]
    for panel in board["panels"]:
        assert "timeFrom" not in panel
        assert all("$timeFilter" in t["query"] for t in panel["targets"])
    # sensor.hall and switch.hall share a name in InfluxDB; a text has a state only
    for number in (0, 1, 3):
        assert "GROUP BY" in board["panels"][number]["targets"][0]["query"]
        assert '"domain"' in board["panels"][number]["targets"][0]["query"]
    assert '"state"::string' in board["panels"][3]["targets"][0]["query"]
    [variable] = board["templating"]["list"]
    assert "statistic_id" in variable["query"]
    assert variable["current"]["value"] == "hall"
    # texts have a colour each: the usual states by meaning, the others by their first letter
    known, *letters = board["panels"][3]["fieldConfig"]["defaults"]["mappings"]
    assert known["options"]["heat"] != known["options"]["off"] != known["options"]["cool"]
    for number in range(26):
        word = chr(ord("a") + number)
        patterns = [m["options"]["pattern"].strip("/i") for m in letters]
        assert sum(bool(re.match(p, word)) for p in patterns) == 1, word


@pytest.mark.parametrize(
    ("board", "influx", "other"),
    [
        ({}, set(), set()),
        ({"panels": [None, {"targets": ["x"]}], "rows": [1], "templating": 3}, set(), set()),
        # from before Grafana 5: rows, sources by name, the entity as a tag's value
        (
            {
                "rows": [
                    {
                        "panels": [
                            {
                                "datasource": "Influx",
                                "targets": [{"tags": [{"key": "entity_id", "value": "power"}]}],
                            }
                        ]
                    }
                ]
            },
            {"sensor.power"},
            set(),
        ),
        # the default source, and the value a variable was left at
        (
            {
                "templating": {
                    "list": [{"query": "SHOW TAG VALUES", "current": {"value": "power"}}, 1]
                }
            },
            {"sensor.power"},
            set(),
        ),
        # a word that only looks like it
        ({"panels": [{"targets": [{"query": "sensor.power_max"}]}]}, set(), set()),
        # a kind that is not known may read the database
        (
            {"panels": [{"datasource": {"uid": "gone"}, "targets": [{"q": "sensor.power"}]}]},
            {"sensor.power"},
            set(),
        ),
    ],
)
def test_reading_dashboards(board: dict[str, Any], influx: set[str], other: set[str]) -> None:
    """Old and odd ones too."""
    types = {"": "influxdb", "Influx": "influxdb"}
    known = {"sensor.power"}
    assert read_by(board, known, types, by_name(known)) == (influx, other)


def test_an_address_of_the_dashboard_cannot_delete() -> None:
    """The entity comes from the address: only the form Grafana escapes for a pattern is used."""
    board = dashboard("src", SAID, "hall", "now-1y")
    queries = [t["query"] for p in board["panels"] for t in p["targets"]]
    assert len(queries) >= 4
    for query in queries:
        used = re.findall(r"\$\{?entity\b[^}]*\}?", query)
        assert set(used) == {"${entity:regex}"}
        # as the end of a pattern, never as a text between quotes
        assert query.count("${entity:regex}$/") == len(used)


# ---- the commands ----------------------------------------------------------


async def test_the_commands(
    hass: HomeAssistant,
    hass_ws_client: Any,
    coordinator: StorageCoordinator,
    server: FakeGrafana,
    apps: Apps,
) -> None:
    """As the panel calls them."""
    apps.add("started")
    client = await hass_ws_client(hass)
    msg = await _ws(client, {"type": f"{DOMAIN}/grafana_status"})
    assert msg["result"]["found"]["app"]["name"] == "Grafana"
    msg = await _ws(client, {"type": f"{DOMAIN}/grafana_probe", "url": server.url})
    assert msg["result"]["version"] == "13.3.0"
    msg = await _ws(client, {"type": f"{DOMAIN}/grafana_setup", "words": {"title": "x"}})
    assert msg["success"] is False
    wrong = {"url": server.url, "username": "admin", "password": "no"}
    msg = await _ws(client, {"type": f"{DOMAIN}/grafana_setup", "words": SAID, **wrong})
    assert msg["error"]["message"] == "grafana_denied"
    msg = await _ws(client, {"type": f"{DOMAIN}/grafana_setup", "words": SAID})
    assert msg["success"]
    assert (await _finish(coordinator.grafana))["ready"]["error"] is None
    msg = await _ws(client, {"type": f"{DOMAIN}/grafana_remove"})
    assert msg["result"]["left"] is False
