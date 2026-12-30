"""Find a server in the network around Home Assistant, only when the person asks for it.

Every address beside Home Assistant's own (the last of its four numbers, 1 to
254) is tried at the usual ports. Where something listens, one question
without a sign-in tells whether it is what was looked for. Nothing else is
sent, and nothing of what was found is kept.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable, Sequence
from ipaddress import IPv4Address, ip_address
import logging
import socket
from typing import Any

from homeassistant.components import network
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util.hass_dict import HassKey
from yarl import URL

_LOGGER = logging.getLogger(__name__)

# a computer in the same network answers much faster, one that is off never does
CONNECT_TIMEOUT = 1.0
AT_ONCE = 128
NAME_TIMEOUT = 2

# address -> what answers there; HomeAssistantError: something else, or nobody
type Look = Callable[[str], Awaitable[dict[str, Any]]]

# one search after the other, however often the button is pressed
_ONE = HassKey[asyncio.Lock]("storage_manager_network_search")


class SearchError(HomeAssistantError):
    """There is nothing to search; the message is the panel's key."""


async def async_near(places: Iterable[str], look: Look) -> dict[str, Any] | None:
    """The first of a few known addresses where it answers; none outside a private network."""

    async def ask(url: str) -> dict[str, Any] | None:
        return await _async_ask(url, look) if await _async_private(url) else None

    for found in await asyncio.gather(*map(ask, places)):
        if found is not None:
            return found
    return None


async def async_search(hass: HomeAssistant, ports: Sequence[int], look: Look) -> dict[str, Any]:
    """What answers around Home Assistant: ``{"from", "to", "ports", "found"}``."""
    own = _own(await network.async_get_source_ip(hass))
    start = int(own) & ~0xFF
    hosts = [str(IPv4Address(start + last)) for last in range(1, 255)]
    few = asyncio.Semaphore(AT_ONCE)

    async def listens(host: str, port: int) -> bool:
        async with few:
            try:
                async with asyncio.timeout(CONNECT_TIMEOUT):
                    _reader, writer = await asyncio.open_connection(host, port)
            except OSError:  # a timeout is one too
                return False
            writer.close()
            return True

    async def one(host: str, port: int) -> dict[str, Any] | None:
        if not await listens(host, port):
            return None
        found = await _async_ask(f"http://{host}:{port}", look)
        return found and {**found, "name": await _async_name(host)}

    async with hass.data.setdefault(_ONE, asyncio.Lock()):
        answers = await asyncio.gather(*(one(host, port) for host in hosts for port in ports))
    return {
        "from": hosts[0],
        "to": hosts[-1],
        "ports": list(ports),
        "found": [found for found in answers if found],
    }


def _own(source: str | None) -> IPv4Address:
    """Home Assistant's address at home; a public network is not searched."""
    try:
        own = ip_address(source or "")
    except ValueError:
        own = None
    if not isinstance(own, IPv4Address) or not own.is_private or own.is_loopback:
        raise SearchError("search_no_network")
    return own


async def _async_private(url: str) -> bool:
    """Whether every address behind the host's name is one of a private network."""
    host = URL(url).host or ""
    if host == "localhost" or host.endswith(".local"):
        return True  # by definition; Home Assistant looks these up itself
    try:
        async with asyncio.timeout(NAME_TIMEOUT):
            found = await asyncio.get_running_loop().getaddrinfo(
                host, None, type=socket.SOCK_STREAM
            )
    except (OSError, UnicodeError):
        return False
    return bool(found) and all(ip_address(str(a[4][0]).partition("%")[0]).is_private for a in found)


async def _async_ask(url: str, look: Look) -> dict[str, Any] | None:
    try:
        return {"url": url, **await look(url)}
    except HomeAssistantError as err:
        _LOGGER.debug("Not at %s: %s", url, err)
        return None


async def _async_name(host: str) -> str | None:
    """The name the router knows it by."""
    try:
        async with asyncio.timeout(NAME_TIMEOUT):
            name, _port = await asyncio.get_running_loop().getnameinfo(
                (host, 0), socket.NI_NAMEREQD
            )
    except OSError:
        return None
    return name
