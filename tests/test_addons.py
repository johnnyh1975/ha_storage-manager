"""Add-on sizes one add-on at a time."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.core import HomeAssistant
import pytest

from custom_components.storage_manager import (
    addons,
)
from custom_components.storage_manager import addons as addons_mod
from custom_components.storage_manager import disk as disk_mod

from .conftest import setup_entry

pytestmark = pytest.mark.usefixtures("prepared_hass")


def _node(node_id, used, children=()):
    return {"id": node_id, "label": node_id, "used_bytes": used, "children": list(children)}


BREAKDOWN = _node(
    "root",
    500,
    [
        _node("homeassistant", 100),
        _node(
            "apps_data",
            300,
            [
                _node("core_mariadb", 200),
                _node("a0_grafana", 60),
                _node("gone_addon", 40),
                _node("core_broken", 5),
            ],
        ),
        _node("apps_config", 30, [_node("a0_grafana", 20), _node("core_mariadb", 10)]),
    ],
)


INSTALLED = [
    {
        "slug": "core_mariadb",
        "name": "MariaDB",
        "state": "started",
        "version": "2.7",
        "update_available": False,
    },
    {
        "slug": "a0_grafana",
        "name": "Grafana",
        "state": "stopped",
        "version": "10",
        "update_available": True,
    },
    {
        "slug": "core_ssh",
        "name": "SSH",
        "state": "started",
        "version": "9",
        "update_available": False,
    },
    {
        "slug": "core_broken",
        "name": "Broken",
        "state": "error",
        "version": "1",
        "update_available": False,
    },
]


def test_sizes_per_addon() -> None:
    """Each add-on gets its data and config folder; unknown folders are leftovers."""
    result = addons.sizes(BREAKDOWN, INSTALLED)
    assert result is not None
    assert [(a["slug"], a["data"], a["config"], a["total"]) for a in result["items"]] == [
        ("core_mariadb", 200, 10, 210),
        ("a0_grafana", 60, 20, 80),
        ("core_broken", 5, 0, 5),
        ("core_ssh", 0, 0, 0),
    ]
    assert result["leftovers"] == [{"slug": "gone_addon", "data": 40, "config": 0, "total": 40}]
    assert result["total"] == 295 and result["leftover_bytes"] == 40
    assert result["stopped_bytes"] == 80, "an add-on in error is not counted as stopped"
    assert result["measured"] is True
    assert addons.names(INSTALLED)["a0_grafana"] == "Grafana"


def test_sizes_without_supervisor_data() -> None:
    """No tree and no list: nothing to show; a list without a tree is not measured."""
    assert addons.sizes(None, None) is None
    only_list = addons.sizes(None, INSTALLED)
    assert only_list is not None
    assert only_list["measured"] is False
    assert only_list["leftovers"] == []
    # without the add-on list, folders can't be called leftovers
    only_tree = addons.sizes(BREAKDOWN, None)
    assert only_tree is not None
    assert only_tree["items"] == [] and only_tree["leftovers"] == []
    assert addons.names(None) == {}


async def test_installed(hass: HomeAssistant) -> None:
    """The Supervisor's add-on list is read; errors and plain installs give None."""
    assert await addons.async_installed(hass) is None
    client = MagicMock()
    client.addons.list = AsyncMock(
        return_value=[
            SimpleNamespace(
                slug="core_ssh", name="SSH", state="started", version="9", update_available=False
            ),
            SimpleNamespace(
                slug="x_bare", name=None, state=None, version=None, update_available=None
            ),
        ]
    )
    with (
        patch.object(addons, "is_hassio", return_value=True),
        patch("homeassistant.components.hassio.get_supervisor_client", return_value=client),
    ):
        found = await addons.async_installed(hass)
        client.addons.list = AsyncMock(side_effect=RuntimeError("busy"))
        failed = await addons.async_installed(hass)
    assert found == [
        {
            "slug": "core_ssh",
            "name": "SSH",
            "state": "started",
            "version": "9",
            "update_available": False,
        },
        {
            "slug": "x_bare",
            "name": "x_bare",
            "state": "unknown",
            "version": None,
            "update_available": False,
        },
    ]
    assert failed is None


async def test_overview_has_addons(hass: HomeAssistant) -> None:
    """The overview carries the add-on sizes and the names as before."""
    with (
        patch.object(disk_mod, "async_supervisor_breakdown", AsyncMock(return_value=BREAKDOWN)),
        patch.object(addons_mod, "async_installed", AsyncMock(return_value=INSTALLED)),
    ):
        entry = await setup_entry(hass)
        data = entry.runtime_data.data
    assert data["addon_names"]["core_mariadb"] == "MariaDB"
    assert data["addons"]["items"][0]["slug"] == "core_mariadb"
    assert data["addons"]["leftovers"][0]["slug"] == "gone_addon"
