"""Setting up InfluxDB: find the server, create database and access, connect Home Assistant."""

from __future__ import annotations

from collections.abc import AsyncIterator
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
import yaml

from custom_components.storage_manager import influx_setup
from custom_components.storage_manager.influx_client import InfluxError

from .fake_influx import FakeInflux

pytestmark = pytest.mark.usefixtures("socket_enabled", "prepared_hass")


@pytest.fixture
async def make() -> AsyncIterator:
    """Start servers that are stopped after the test."""
    started: list[FakeInflux] = []

    async def start(*args, **kwargs) -> FakeInflux:
        fake = FakeInflux(*args, **kwargs)
        await fake.start()
        started.append(fake)
        return fake

    yield start
    for fake in started:
        await fake.stop()


@pytest.fixture
async def dialog(hass: HomeAssistant) -> bool:
    """Whether this Home Assistant's InfluxDB integration has a dialog (2026.3)."""
    return bool((await async_get_integration(hass, "influxdb")).config_flow)


async def _connect(hass: HomeAssistant, server: FakeInflux, **entered):
    entered = {"verify_ssl": True, "database": "", **entered}
    return await influx_setup.async_connect(hass, url=server.url, **entered)


def _settings(hass: HomeAssistant, result: dict) -> dict:
    """What Home Assistant got: by its dialog, or as lines to write."""
    entries = hass.config_entries.async_entries("influxdb")
    if entries:
        assert result["yaml"] is None
        return dict(entries[0].data)
    return yaml.safe_load(result["yaml"])["influxdb"]


@pytest.mark.parametrize(
    "entered", ["", "ftp://h", "http://", "http://u:p@h", "h?x=1", "http://[x"]
)
def test_an_address_that_is_none(entered: str) -> None:
    """Refused before anything is sent."""
    with pytest.raises(InfluxError, match="influx_address"):
        influx_setup.address(entered)


def test_address_and_apps() -> None:
    """http is meant when nothing is said; installed apps are suggested."""
    assert influx_setup.address(" h:8086/ ") == "http://h:8086"
    apps = [
        {"slug": "a0d7b954_influxdb", "name": "InfluxDB", "state": "started"},
        {"slug": "x_influxdb3", "name": "InfluxDB v3 Core", "state": "stopped"},
        {"slug": "core_mosquitto", "name": "Mosquitto", "state": "started"},
    ]
    found = influx_setup.suggestions(apps)
    assert [(a["url"], a["started"]) for a in found] == [
        ("http://a0d7b954-influxdb:8086", True),
        ("http://x-influxdb3:8181", False),
    ]
    assert influx_setup.suggestions(None) == []


@pytest.mark.parametrize(
    ("major", "more", "needs"),
    [
        (1, {}, "nothing"),
        (1, {"users": {"admin": "pw"}}, "password"),
        (2, {"tokens": {"t"}}, "token"),
        (2, {"fresh": True}, "new"),
        (3, {}, "nothing"),
        (3, {"tokens": {"t"}}, "token"),
    ],
)
async def test_probe(hass: HomeAssistant, make, major: int, more: dict, needs: str) -> None:
    """Which version answers, and what it needs."""
    server = await make(major, **more)
    found = await influx_setup.async_probe(hass, server.url, True)
    assert (found["major"], found["needs"]) == (major, needs)


async def test_probe_of_something_else(hass: HomeAssistant, make) -> None:
    """Another web server, and a version 1 nobody can sign in to yet."""
    server = await make(1)
    server.broken["/ping"] = (204, "")
    with pytest.raises(InfluxError, match="influx_not_influx"):
        await influx_setup.async_probe(hass, server.url, True)
    server.broken = {"/query": (403, "create admin user first")}
    with pytest.raises(InfluxError, match="influx_no_admin"):
        await influx_setup.async_probe(hass, server.url, True)


async def test_version_1(hass: HomeAssistant, make) -> None:
    """Database and a user of its own; the administrator's sign-in is not kept."""
    server = await make(
        1, users={"admin": "pw", "homeassistant": "someone's"}, admins={"admin"}, data={"x": {}}
    )
    result = await _connect(hass, server, username="admin", password="pw")
    kept = _settings(hass, result)
    assert result["database"] == "home_assistant" and "home_assistant" in server.data
    # an existing user is never changed
    assert kept["username"] == "homeassistant_2" and server.users["homeassistant"] == "someone's"
    assert kept["password"] == server.users["homeassistant_2"]
    assert any("GRANT ALL" in q for q in server.queries)
    if hass.config_entries.async_entries("influxdb"):
        with pytest.raises(InfluxError, match="influx_connected"):
            await _connect(hass, server, username="admin", password="pw")


async def test_version_1_without_administrator(hass: HomeAssistant, make) -> None:
    """A user of an existing database is enough for it, and creates nothing."""
    server = await make(1, users={"me": "pw"}, admins={"root"}, data={"mine": {}})
    with pytest.raises(InfluxError, match="influx_denied"):
        await _connect(hass, server, username="me", password="pw", database="other")
    result = await _connect(hass, server, username="me", password="pw", database="mine")
    assert _settings(hass, result)["username"] == "me" and list(server.users) == ["me"]


async def test_version_1_that_asks_nobody(hass: HomeAssistant, make) -> None:
    """No user is created where none is asked for."""
    server = await make(1)
    result = await _connect(hass, server, username="ignored", password="x")
    assert not _settings(hass, result).get("username") and not server.users


async def test_version_1_takes_back_its_user(
    hass: HomeAssistant, make, caplog: pytest.LogCaptureFixture
) -> None:
    """What was created for nothing goes again, or is named."""
    server = await make(1, users={"admin": "pw"}, admins={"admin"})
    server.broken["GRANT"] = (500, "no")
    with pytest.raises(InfluxError, match="influx_answer"):
        await _connect(hass, server, username="admin", password="pw")
    assert list(server.users) == ["admin"]
    server.broken["DROP USER"] = (500, "no")
    with pytest.raises(InfluxError):
        await _connect(hass, server, username="admin", password="pw")
    assert "The InfluxDB user homeassistant created for nothing stays" in caplog.text


async def test_version_2(hass: HomeAssistant, make) -> None:
    """A bucket and a token for it alone."""
    server = await make(2, tokens={"admin"}, admins={"admin"})
    kept = _settings(hass, await _connect(hass, server, token="admin", database=" ha "))
    assert (kept["bucket"], kept["organization"], kept["token"]) == ("ha", "org1", "made1")


async def test_version_2_with_a_token_for_the_bucket(hass: HomeAssistant, make) -> None:
    """A token that may create nothing is used as it is, for a bucket it knows."""
    server = await make(2, tokens={"mine"}, data={"ha": {}})
    with pytest.raises(InfluxError, match="influx_denied"):
        await _connect(hass, server, token="mine", database="other")
    kept = _settings(hass, await _connect(hass, server, token="mine", database="ha"))
    assert kept["token"] == "mine" and server.tokens == {"mine"}


async def test_version_2_new(hass: HomeAssistant, make) -> None:
    """The first user is created with the name and password entered."""
    server = await make(2, fresh=True)
    with pytest.raises(InfluxError, match="influx_password_short"):
        await _connect(hass, server, username="admin", password="short")
    kept = _settings(hass, await _connect(hass, server, username="admin", password="long enough"))
    assert kept["token"] == "made1" and not server.fresh


async def test_version_2_answers_nonsense(hass: HomeAssistant, make) -> None:
    """A proxy that answers with a page of its own; and a server error."""
    server = await make(2, tokens={"admin"}, admins={"admin"})
    server.broken["/api/v2/buckets"] = (200, "<html>")
    with pytest.raises(InfluxError, match="influx_answer"):
        await _connect(hass, server, token="admin")
    server.broken = {"/api/v2/authorizations": (500, "")}
    with pytest.raises(InfluxError, match="influx_unreachable"):
        await _connect(hass, server, token="admin")


async def test_version_3(hass: HomeAssistant, make) -> None:
    """Version 3 is spoken to as Home Assistant speaks to version 2."""
    server = await make(3, tokens={"tok"})
    kept = _settings(hass, await _connect(hass, server, token="tok"))
    assert (str(kept["api_version"]), kept["bucket"], kept["token"]) == (
        "2",
        "home_assistant",
        "tok",
    )
    assert "home_assistant" in server.data


async def test_the_dialog_refuses(
    hass: HomeAssistant, make, dialog: bool, caplog: pytest.LogCaptureFixture
) -> None:
    """Home Assistant did not accept it: the access created is taken back."""
    if not dialog:
        pytest.skip("no dialog before 2026.3")
    server = await make(2, tokens={"admin"}, admins={"admin"})
    server.broken["/api/v2/write"] = (500, "no")
    with pytest.raises(InfluxError, match="influx_dialog"):
        await _connect(hass, server, token="admin")
    assert server.tokens == {"admin"}
    assert not hass.config_entries.flow.async_progress()
    server.broken["DELETE"] = server.broken["/authorizations/made1"] = (500, "")
    with pytest.raises(InfluxError, match="influx_dialog"):
        await _connect(hass, server, token="admin")
    assert "An InfluxDB token created for nothing stays" in caplog.text


async def test_the_dialog_changed(hass: HomeAssistant, make, caplog) -> None:
    """A later Home Assistant asks something else: said, without what was entered."""
    server = await make(1, users={"admin": "pw"}, admins={"admin"})
    flow = hass.config_entries.flow
    with (
        patch.object(
            influx_setup,
            "async_get_integration",
            AsyncMock(return_value=SimpleNamespace(config_flow=True)),
        ),
        patch.object(flow, "async_init", AsyncMock(return_value={"type": "menu", "flow_id": "f"})),
        patch.object(flow, "async_configure", AsyncMock(side_effect=ValueError("pw in here"))),
        pytest.raises(InfluxError, match="influx_dialog"),
    ):
        await _connect(hass, server, username="admin", password="pw")
    assert list(server.users) == ["admin"] and "pw in here" not in caplog.text


@pytest.mark.parametrize("major", [1, 2])
async def test_lines_where_there_is_no_dialog(hass: HomeAssistant, make, major: int) -> None:
    """Before 2026.3 the panel shows the lines for configuration.yaml."""
    server = await make(
        major, users={"admin": "pw"} if major == 1 else {}, tokens={"t"}, admins={"admin", "t"}
    )
    with patch.object(
        influx_setup,
        "async_get_integration",
        AsyncMock(return_value=SimpleNamespace(config_flow=False)),
    ):
        result = await _connect(hass, server, username="admin", password="pw", token="t")
    lines = yaml.safe_load(result["yaml"])["influxdb"]
    assert lines["host"] == "127.0.0.1" and lines["api_version"] == major
    assert lines.get("username") == ("homeassistant" if major == 1 else None)
    assert not hass.config_entries.async_entries("influxdb")
    behind = influx_setup.Connection("1", "https://h/influx", "d")
    assert yaml.safe_load(influx_setup._lines(behind))["influxdb"]["path"] == "/influx"


async def test_connected_already(hass: HomeAssistant, make) -> None:
    """Home Assistant has one connection: it is used, not replaced."""
    MockConfigEntry(domain="influxdb").add_to_hass(hass)
    server = await make(1)
    with pytest.raises(InfluxError, match="influx_connected"):
        await _connect(hass, server)
    assert not server.calls
