"""The panel's WebSocket commands."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
import pytest
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError, ProgrammingError

from custom_components.storage_manager import database
from custom_components.storage_manager.const import DOMAIN

from .conftest import setup_entry


@pytest.mark.usefixtures("prepared_hass")
async def test_an_unreachable_database_is_a_short_answer(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """The database not reachable now (the recorder starting) answers with a code.

    Before, the error went to Home Assistant's handler and was logged at
    ERROR level with a stack trace for a passing state.
    """
    await setup_entry(hass)
    client = await hass_ws_client(hass)
    failing = AsyncMock(
        side_effect=OperationalError("SELECT", {}, Exception("unable to open database file"))
    )
    with (
        patch.object(database, "async_entity_detail", failing),
        patch("custom_components.storage_manager.websocket_api._LOGGER.debug") as debug,
    ):
        await client.send_json(
            {"id": 1, "type": f"{DOMAIN}/entity_detail", "entity_id": "sensor.a"}
        )
        msg = await client.receive_json()
    assert not msg["success"]
    assert msg["error"] == {"code": "storage_manager_error", "message": "database_unavailable"}
    debug.assert_called_once()

    # a dropped connection on a server (psycopg, MariaDB) is "away" too
    for n, away in enumerate(
        (
            InterfaceError("SELECT", {}, Exception("connection already closed")),
            DBAPIError("SELECT", {}, Exception("gone"), connection_invalidated=True),
        ),
        start=10,
    ):
        with patch.object(database, "async_entity_detail", AsyncMock(side_effect=away)):
            await client.send_json(
                {"id": n, "type": f"{DOMAIN}/entity_detail", "entity_id": "sensor.a"}
            )
            msg = await client.receive_json()
        assert msg["error"]["message"] == "database_unavailable", away

    # MySQL's "server has gone away" by its code, PostgreSQL's connection class
    # 08, and the recorder before its first connection
    gone = Exception(2006, "x")
    pg = Exception("y")
    pg.pgcode = "08006"
    for n, away in enumerate(
        (
            OperationalError("SELECT", {}, gone),
            OperationalError("SELECT", {}, pg),
            RuntimeError("The database connection has not been established"),
        ),
        start=20,
    ):
        with patch.object(database, "async_entity_detail", AsyncMock(side_effect=away)):
            await client.send_json(
                {"id": n, "type": f"{DOMAIN}/entity_detail", "entity_id": "sensor.a"}
            )
            msg = await client.receive_json()
        assert msg["error"]["message"] == "database_unavailable", away

    # SQLite reports a wrong column as "operational" too: a bug, not "away"
    wrong = AsyncMock(
        side_effect=OperationalError("SELECT", {}, Exception("no such column: states.x"))
    )
    with patch.object(database, "async_entity_detail", wrong):
        await client.send_json(
            {"id": 30, "type": f"{DOMAIN}/entity_detail", "entity_id": "sensor.a"}
        )
        msg = await client.receive_json()
    assert msg["error"]["message"] != "database_unavailable"

    # a bad query is a bug, not a database that is away: it is not hidden
    broken = AsyncMock(side_effect=ProgrammingError("SELECT", {}, Exception("no such column")))
    with patch.object(database, "async_entity_detail", broken):
        await client.send_json(
            {"id": 2, "type": f"{DOMAIN}/entity_detail", "entity_id": "sensor.a"}
        )
        msg = await client.receive_json()
    assert not msg["success"]
    assert msg["error"]["message"] != "database_unavailable"


@pytest.mark.usefixtures("prepared_hass")
async def test_a_refusal_answers_with_a_short_key(hass: HomeAssistant, hass_ws_client) -> None:
    """Another change running, or a reload closing this instance: a key the panel
    says in its own language (before, the English text reached every language)."""
    from homeassistant.exceptions import HomeAssistantError

    entry = await setup_entry(hass)
    client = await hass_ws_client(hass)
    coordinator = entry.runtime_data
    for n, (error, key) in enumerate(
        (
            (HomeAssistantError("Another cleanup is running"), "busy"),
            (
                HomeAssistantError(translation_domain=DOMAIN, translation_key="not_loaded"),
                "not_loaded",
            ),
            (HomeAssistantError("undo_schema"), "undo_schema"),
        ),
        start=10,
    ):
        with patch.object(coordinator.cleanup, "async_clean", AsyncMock(side_effect=error)):
            await client.send_json({"id": n, "type": f"{DOMAIN}/clean", "targets": ["files"]})
            msg = await client.receive_json()
        assert msg["error"] == {"code": "storage_manager_error", "message": key}


@pytest.mark.usefixtures("prepared_hass")
async def test_no_loaded_entry_answers_not_loaded(hass: HomeAssistant, hass_ws_client) -> None:
    """Between the unload and the setup of a reload: the short key, which the
    panel retries for reads and says in its own language for actions."""
    entry = await setup_entry(hass)
    client = await hass_ws_client(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await client.send_json({"id": 30, "type": f"{DOMAIN}/overview"})
    msg = await client.receive_json()
    assert msg["error"] == {"code": "storage_manager_error", "message": "not_loaded"}
