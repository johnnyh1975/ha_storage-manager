"""Keep single entities longer than the standard.

Home Assistant knows one retention for everything (``purge_keep_days``). An
entity with a longer tier (``LONG_TIERS``) needs that number at least as high
as the longest one chosen. Everything else keeps the standard: the daily run
deletes what Home Assistant's purge would have deleted, states, events and
5-minute statistics older than the standard.

Who raises the number:

- Storage Manager, in its package file, when it can.
- The user, when ``configuration.yaml`` sets the number already or there is no
  packages folder: the panel names the number to write (``standard_asked``).
  Until it is there, nothing changes at all. The line is only ever made
  larger, never deleted: without it the recorder would fall back to 10 days.

Nothing is deleted when a longer tier is set; it only takes effect with the
restart. When Storage Manager stops running, the database grows at most up to
the longest tier, because Home Assistant's own purge stays on. The standard is
only enforced here while the recorder runs with a number Storage Manager wrote
or asked for. Any other number is the user's own, and then the standard itself.
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from homeassistant.core import valid_entity_id
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.recorder import get_instance

from . import database, recorder_config, safety
from .const import HA_DEFAULT_KEEP_DAYS, LONG_TIERS

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator

_LOGGER = logging.getLogger(__name__)

KEEP_DAYS = "purge_keep_days"
RAN_WITH = "storage_manager_ran_with"
# entities per purge: the recorder puts them all into one query
PURGE_CHUNK = 400


class KeepLonger:
    """The standard, the longest retention chosen, and the run that keeps them apart."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: hass, store and the lock come from it."""
        self._c = coordinator

    def _recorder_days(self) -> int:
        return int(get_instance(self._c.hass).keep_days)

    @property
    def _locked(self) -> int | None:
        """The number the user's own YAML sets."""
        try:
            return int(self._c.locked_settings[KEEP_DAYS])
        except (KeyError, TypeError, ValueError):
            return None

    def _longest(self) -> int:
        """The longest tier chosen (0: none)."""
        return max((LONG_TIERS.get(t, 0) for t in self._c.store.data.retention.values()), default=0)

    @property
    def by_hand(self) -> bool:
        """The number is the user's to write: it is in their YAML, or there is no package file."""
        return KEEP_DAYS in self._c.locked_settings or not self._c.packages.available

    def raised(self) -> bool:
        """Whether the recorder runs with a number Storage Manager wrote or asked for.

        Only what it runs with counts, not what stands in a file by now: an
        edit there means nothing before the restart.
        """
        data = self._c.store.data
        days = self._recorder_days()
        if data.standard_days is None or days <= data.standard_days:
            return False
        if days in data.standard_asked:
            return True
        # the same number written by the user, unasked, is theirs, and so is one
        # they wrote into the package file: the rest is not cut to the standard then
        return (
            self._c.package_days_ours
            and self._c.package_at_start.get(KEEP_DAYS) == days
            and self._locked != days
        )

    def enforced(self) -> bool:
        """Whether the rest is cut to the standard here: not while the user keeps everything."""
        return self.raised() and bool(get_instance(self._c.hass).auto_purge)

    def standard(self) -> int:
        """Days everything without a setting of its own keeps."""
        standard = self._c.store.data.standard_days
        return int(standard) if standard is not None and self.raised() else self._recorder_days()

    def days(self) -> dict[str, int]:
        """Entity -> days, for the entities with a tier longer than the standard."""
        standard = self.standard()
        return {
            entity_id: LONG_TIERS[tier]
            for entity_id, tier in self._c.store.data.retention.items()
            if LONG_TIERS.get(tier, 0) > standard
        }

    def recorder_setting(self) -> int | None:
        """The ``purge_keep_days`` the package needs; None: nothing to raise there."""
        return None if self.by_hand else self._longest() or None

    def unavailable(self) -> str | None:
        """Why a longer tier cannot be set: the reason's key, None when it can."""
        return None if get_instance(self._c.hass).auto_purge else "purge_off"

    def _step(self) -> dict[str, Any] | None:
        """What the user has to write into configuration.yaml, if anything."""
        data = self._c.store.data
        if not self.by_hand or data.standard_days is None or self.unavailable():
            return None
        now, longest = self._locked, self._longest()
        step = {"now": now, "standard": data.standard_days}
        waits = now in data.standard_asked and self._recorder_days() != now
        if longest > data.standard_days:
            if now is None or now < longest:
                return {**step, "do": "add" if now is None else "change", "set": longest}
            return {**step, "do": "restart", "set": now} if waits else None
        # nobody is kept longer any more: the number may go back
        return (
            {**step, "do": "lower", "set": data.standard_days} if self.raised() or waits else None
        )

    def status(self) -> dict[str, Any]:
        """For the panel: whether longer is possible, in force, and what is left to do by hand."""
        return {
            "unavailable": self.unavailable(),
            "raised": self.raised(),
            # what the recorder runs with now
            "recorder": self._recorder_days(),
            "by_hand": self.by_hand,
            "line": self._locked,
            "longest": self._longest(),
            "asked": self._c.store.data.standard_asked,
            "step": self._step(),
        }

    def note(self) -> None:
        """Remember the standard and the numbers asked for; right to call at any time.

        The standard is only ever a number the recorder runs with (or one chosen
        in the panel), never one that only stands in the user's file.
        """
        data = self._c.store.data
        before = (data.standard_days, list(data.standard_asked), data.settings.get(KEEP_DAYS))
        running, line, longest = self._recorder_days(), self._locked, self._longest()
        raised = self.raised()
        # still counts: the number in force, and one already written for the next restart
        asked = {n for n in data.standard_asked if (raised and n == running) or n == line}
        if not raised:
            panel = int(data.settings.get(KEEP_DAYS) or 0)
            if line is None:
                data.standard_days = panel or running
            elif line == running:
                data.standard_days = running  # the user's own number, in force
            else:
                # it only stands in the file: what was the standard stays so
                data.standard_days = data.standard_days or max(running, panel)
        if longest and self.by_hand and longest > (data.standard_days or 0):
            asked.add(longest)
        data.standard_asked = sorted(asked)
        if not (longest or raised or asked):
            data.standard_days = None
        if longest and not self.by_hand:
            self._keep_in_settings()
        if before != (data.standard_days, data.standard_asked, data.settings.get(KEEP_DAYS)):
            self._c.store.schedule_save()

    def _keep_in_settings(self) -> None:
        """Have the package file carry the standard: without it the recorder falls to its default."""
        data = self._c.store.data
        if data.standard_days not in (None, HA_DEFAULT_KEEP_DAYS):
            data.settings[KEEP_DAYS] = data.standard_days

    def take_over(self, standard: int) -> None:
        """The user's line is gone from their YAML: with longer tiers its standard goes on here."""
        if self._longest():
            self._c.store.data.standard_days = standard
            self._c.store.data.settings[KEEP_DAYS] = standard
            self._c.store.schedule_save()

    def locked_settings(self) -> dict[str, Any]:
        """What the panel shows as locked: a number raised by hand is not the standard."""
        raised = self.raised()
        return {
            key: value
            for key, value in self._c.locked_settings.items()
            if key != KEEP_DAYS or not raised
        }

    def split_standard(self, settings: dict[str, Any]) -> tuple[dict[str, Any], int | None]:
        """New settings without the standard, and the standard on its own.

        Only while the user's line carries the longest time: then the standard
        is no setting of the recorder. None: it is not among them.
        """
        if (
            KEEP_DAYS not in settings
            or KEEP_DAYS not in self._c.locked_settings
            or KEEP_DAYS in self.locked_settings()
        ):
            return settings, None
        chosen = recorder_config.validate_settings({KEEP_DAYS: settings[KEEP_DAYS]}, set())
        days = int(chosen.get(KEEP_DAYS) or HA_DEFAULT_KEEP_DAYS)
        if days >= self._recorder_days():
            raise HomeAssistantError("keep_longer_yaml")
        return {key: value for key, value in settings.items() if key != KEEP_DAYS}, days

    def set_standard(self, days: int | None) -> None:
        """The user changed the global retention: that is the standard from now on."""
        data = self._c.store.data
        if data.standard_days is not None:
            data.standard_days = days or HA_DEFAULT_KEEP_DAYS

    def dropped(self) -> dict[str, int] | None:
        """The recorder ran with a higher number before this start, and entities need it.

        The line in the user's own YAML is gone or smaller again (an older
        configuration restored): their history goes with the next purge.
        """
        before, running = int(self._c.hass.data.get(RAN_WITH) or 0), self._recorder_days()
        if before > running and min(self._longest(), before) > running:
            return {"wanted": before, "running": running}
        return None

    def settle(self) -> None:
        """At a start: what is remembered follows the number the recorder runs with now."""
        data = self._c.store.data
        # once per run of Home Assistant: what the one before it had in force
        self._c.hass.data.setdefault(RAN_WITH, data.ran_with if self._longest() else None)
        # a number that was lost is remembered until it is back, or nobody needs
        # it: a second restart must not end the warning
        if data.ran_with != self._recorder_days() and self.dropped() is None:
            data.ran_with = self._recorder_days()
            self._c.store.schedule_save()
        if (
            self._longest()
            and not self.by_hand
            and not self.raised()
            and self._c.store.data.standard_days is not None
        ):
            # not in force yet, or a line the user removed since the last start:
            # the standard remembered goes on in the package file
            self._keep_in_settings()
            return
        self.note()

    async def async_run(self) -> int:
        """Delete what the standard no longer keeps; the entities it went through."""
        if not self.enforced():
            return 0
        if (self._c.store.data.integrity or {}).get("result") == safety.RESULT_CORRUPT:
            _LOGGER.warning("The standard retention waits: the database failed its integrity check")
            return 0
        if not (await self._c.async_schema())["ok"]:
            _LOGGER.warning(
                "The standard retention waits: the recorder schema is not the expected one"
            )
            return 0
        async with self._c.lock:
            # as it is once it is this run's turn: a tier set meanwhile holds
            if not self.enforced():
                return 0
            standard = self.standard()
            before = time.time() - standard * 86400
            longer = set(self.days())
            recorded = await database.async_recorded_entities(self._c.hass)
            others = [e for e in recorded if e not in longer and valid_entity_id(e)]
            others = self._c.influx.archive.hold_back({standard: others}).get(standard, [])
            details: dict[str, Any] = {"entities": len(others), "days": standard}

            def write(failed: dict[str, Any]) -> None:
                self._c.store.log("standard_run", 0, {**details, **failed})

            async with self._c.store.async_scheduled("retention", {"entities": len(others)}, write):
                left = 0
                for start in range(0, len(others), PURGE_CHUNK):
                    left += await database.async_purge_entities(
                        self._c.hass, others[start : start + PURGE_CHUNK], standard
                    )
                if left:
                    details["rows_left"] = left
                await database.async_delete_events(
                    self._c.hass,
                    await database.async_event_types(self._c.hass),
                    before=before,
                )
                await database.async_delete_short_term(self._c.hass, before)
            self._forget_gone({*recorded, *self._c.known_entities()})
        return len(others)

    def _forget_gone(self, there: set[str]) -> None:
        """Longer tiers of ids without rows and without an entity (left by a rename)."""
        retention = self._c.store.data.retention
        gone = [e for e, tier in retention.items() if tier in LONG_TIERS and e not in there]
        for entity_id in gone:
            del retention[entity_id]
        if gone:
            self._c.store.schedule_save()
