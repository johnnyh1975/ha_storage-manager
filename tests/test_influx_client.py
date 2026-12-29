"""The calls to InfluxDB: what is sent, what an answer means, what stays out of logs."""

from __future__ import annotations

from collections.abc import AsyncIterator
import logging

import aiohttp
from homeassistant.core import HomeAssistant
import pytest

from custom_components.storage_manager.influx_client import (
    CLOUD_HOST,
    Connection,
    InfluxClient,
    InfluxError,
    from_settings,
    line,
    quoted,
    quoted_text,
    seconds,
)

from .fake_influx import FakeInflux

pytestmark = pytest.mark.usefixtures("socket_enabled")

HOUR = 3600
DAY = 86400


@pytest.fixture
async def server() -> AsyncIterator[FakeInflux]:
    """A version 1 that asks nobody to sign in."""
    fake = FakeInflux(1, data={"ha": {}})
    await fake.start()
    yield fake
    await fake.stop()


def _client(hass: HomeAssistant, server: FakeInflux, **more) -> InfluxClient:
    return InfluxClient(hass, Connection("1", server.url, "ha", **more))


@pytest.mark.parametrize(
    ("settings", "url", "database"),
    [
        # what the dialog stores for version 1
        ({"host": "h", "port": 8086, "database": "d", "path": "/"}, "http://h:8086", "d"),
        ({"host": "h", "ssl": True, "path": "/x/"}, "https://h:8086/x", "home_assistant"),
        ({}, "http://localhost:8086", "home_assistant"),
        # and for version 2, or from configuration.yaml
        ({"api_version": "2", "url": "http://h:8086/", "bucket": "b"}, "http://h:8086", "b"),
        ({"api_version": 2, "host": "h"}, "https://h", "Home Assistant"),
        ({"api_version": 2, "bucket": "b"}, f"https://{CLOUD_HOST}", "b"),
        ({"api_version": 2, "host": "h", "port": 1, "ssl": False}, "http://h:1", "Home Assistant"),
    ],
)
def test_connection_from_home_assistants_settings(settings, url, database) -> None:
    """The connection is read as Home Assistant's own integration reads it."""
    found = from_settings(settings)
    assert (found.url, found.database) == (url, database)


def test_a_connection_shows_no_secret() -> None:
    """Neither the text of a connection nor the address for the panel names a secret."""
    c = Connection("2", "http://u:pw@h:1/x", "d", username="u", password="pw", token="tok")
    assert "tok" not in repr(c).replace("token", "") and "password" not in repr(c)
    assert c.shown == "http://h:1/x"
    assert c.target != Connection("2", "http://h:1/x", "other").target


def test_line_and_quotes() -> None:
    """Names cannot end the text they stand in; a float comes back the same."""
    assert quoted('a"b') == '"a\\"b"'
    assert quoted_text("a'b\\") == "'a\\'b\\\\'"
    made = line(
        "sensor.a,b c", 'k"W', 7200.0, {"mean": 0.1 + 0.2, "min": None, "max": float("nan")}
    )
    assert made == (
        'ha_statistics,statistic_id=sensor.a\\,b\\ c mean=0.30000000000000004,unit="k\\"W" 7200'
    )
    assert line("sensor.a", "W", 0, {"mean": None}) == ""


def test_durations() -> None:
    """How long InfluxDB keeps data; zero is for good."""
    assert seconds("168h0m0s") == 7 * DAY
    assert seconds("0s") is None
    assert seconds("") is None


async def test_write_and_read_back(hass: HomeAssistant, server: FakeInflux) -> None:
    """Points come back as they were written, with their totals."""
    client = _client(hass, server)
    await client.async_write([line("sensor.a", "W", h * HOUR, {"mean": h + 0.5}) for h in range(3)])
    points = await client.async_points(["sensor.a"], 0, 2 * HOUR)
    assert {at: p["mean"] for at, p in points["sensor.a"].items()} == {0: 0.5, HOUR: 1.5}
    assert points["sensor.a"][0]["unit"] == "W"
    totals = await client.async_totals(0, 3 * HOUR)
    assert totals["sensor.a"][:2] == [3, 4.5]
    assert await client.async_version() == "1.13.2"
    assert await client.async_retention() is None
    server.retention = "720h0m0s"
    assert await client.async_retention() == 30 * DAY


async def test_a_range_too_long_is_asked_in_halves(hass: HomeAssistant, server: FakeInflux) -> None:
    """Version 3 Core reads a limited number of files per query."""
    client = _client(hass, server)
    await client.async_write(
        [line("sensor.a", None, h * HOUR, {"mean": 1.0}) for h in range(16 * 24)]
    )
    server.longest = 5 * DAY
    totals = await client.async_totals(0, 16 * DAY)
    assert totals["sensor.a"][:2] == [16 * 24, 16 * 24]
    points = await client.async_points(["sensor.a"], 0, 16 * DAY)
    assert len(points["sensor.a"]) == 16 * 24
    server.longest = 10
    with pytest.raises(InfluxError, match="influx_too_long"):
        await client.async_totals(0, 16 * DAY)


@pytest.mark.parametrize(
    ("status", "body", "key"),
    [
        (401, "authorization failed", "denied"),
        (403, "", "denied"),
        (404, '{"error":"database not found: ha"}', "no_database"),
        (403, "error authorizing query: create admin user first or disable", "no_admin"),
        (500, "boom", "answer"),
        (200, "<html>a sign-in page</html>", "answer"),
        (200, '{"results":[{"error":"database not found: ha"}]}', "no_database"),
        (302, "", "answer"),
    ],
)
async def test_what_an_answer_means(
    hass: HomeAssistant, server: FakeInflux, status: int, body: str, key: str
) -> None:
    """Every kind of refusal has its own key for the panel."""
    server.broken["/query"] = (status, body)
    with pytest.raises(InfluxError) as caught:
        await _client(hass, server).async_query("SHOW DATABASES")
    assert caught.value.key == key


async def test_unreachable_and_certificate(
    hass: HomeAssistant, server: FakeInflux, tmp_path, caplog: pytest.LogCaptureFixture
) -> None:
    """No answer and a refused certificate are told apart; no secret in the log."""
    caplog.set_level(logging.DEBUG)
    client = _client(hass, server, username="admin", password="very-secret")
    await client.async_version()
    with pytest.raises(InfluxError, match="influx_ssl"):
        await _client(hass, server, ca_cert=str(tmp_path / "gone.pem")).async_version()

    def refused(*args, **kwargs):
        raise aiohttp.ClientConnectorCertificateError(None, OSError())

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(aiohttp.ClientSession, "request", refused)
        with pytest.raises(InfluxError, match="influx_ssl"):
            await client.async_version()
    await server.stop()
    with pytest.raises(InfluxError, match="influx_unreachable") as caught:
        await client.async_version()
    assert "very-secret" not in caplog.text + caught.value.detail


async def test_version_2_asks_with_token(hass: HomeAssistant) -> None:
    """Version 2 is asked in the address, and written to by bucket."""
    fake = FakeInflux(2, tokens={"tok"}, data={"ha": {}})
    client = InfluxClient(hass, Connection("2", await fake.start(), "ha", token="tok", org="o"))
    await client.async_write([line("sensor.a", None, 0, {"sum": 1})])
    assert (await client.async_points(["sensor.a"], 0, 1))["sensor.a"][0]["sum"] == 1
    assert fake.calls == ["POST /api/v2/write", "GET /query"]
    await fake.stop()
