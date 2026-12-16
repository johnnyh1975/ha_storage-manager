"""Error texts for actions and buttons.

The panel reads the short keys of its errors (``schema_unknown``,
``emergency_targets``) and shows its own text. An action in an automation or
a button press shows the error itself: there the keys become translated texts.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN

# the message the services raise -> the translation key under "exceptions"
KNOWN = {
    "Another cleanup is running": "busy",
    "schema_unknown": "schema_unknown",
    "emergency_targets": "emergency_targets",
    "emergency_server": "emergency_server",
    "emergency_not_needed": "emergency_not_needed",
    "orphans_not_ready": "orphans_not_ready",
}


@contextmanager
def for_people() -> Iterator[None]:
    """Turn a known short error into a translated one."""
    try:
        yield
    except HomeAssistantError as err:
        key = KNOWN.get(str(err)) if err.translation_key is None else None
        if key is None:
            raise
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key=key) from err


def blocked(reason: str, *, what: str) -> HomeAssistantError:
    """A safety step stopped the action: nothing was changed or deleted."""
    return HomeAssistantError(
        translation_domain=DOMAIN, translation_key=what, translation_placeholders={"reason": reason}
    )
