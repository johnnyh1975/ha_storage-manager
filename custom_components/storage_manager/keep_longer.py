"""Keep entities longer than the standard, one by one or by a rule (group_rules.py).

Home Assistant knows one retention for everything (``purge_keep_days``). An
entity with a longer tier (``long_days``) needs that number at least as high
as the longest one chosen. Everything else keeps the standard: the daily run
(standard_run.py) deletes what Home Assistant's purge would have deleted, states, events and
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

A rule can stop keeping an entity without anybody changing a setting: its device
moves to another area, or is removed. Its longer history would go with the next
run, without a preview. ``check`` notices that, and what it kept stays at least
NOTICE_SECONDS more, with a repair issue and an answer in the panel (``held``).
The time Home Assistant is off does not count (``ManagerData.pass_over_absence``).
"""

from __future__ import annotations

from collections.abc import Iterable
import logging
import time
from typing import TYPE_CHECKING, Any, TypedDict

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from . import estimate, recorder_config
from .const import HA_DEFAULT_KEEP_DAYS, NOTICE_SECONDS
from .retention_rules import KEEP_DAYS

if TYPE_CHECKING:
    from .coordinator import StorageCoordinator

_LOGGER = logging.getLogger(__name__)

RAN_WITH = "storage_manager_ran_with"


class Lapsed(TypedDict):
    """What a rule no longer keeps longer, for one device."""

    name: str
    rule: str
    # as long as it was kept, and what applies now
    days: int
    now: int
    # the end of the notice
    until: float
    entity_ids: list[str]
    bytes: int
    # it may go once the notice is over
    let: bool


class Step(TypedDict):
    """What the user has to write into configuration.yaml."""

    # the number that stands there, and the standard; "do": add, change, lower or restart
    now: int | None
    standard: int
    do: str
    set: int | None


class Dropped(TypedDict):
    """The days that should be in force, and those the recorder runs with."""

    wanted: int
    running: int


class Status(TypedDict):
    """Whether longer is possible, in force, and what is left to do by hand."""

    # the reason's key; None: it is possible
    unavailable: str | None
    raised: bool
    # what the recorder runs with now
    recorder: int
    by_hand: bool
    line: int | None
    longest: int
    asked: list[int]
    step: Step | None
    lapsed: list[Lapsed]


class KeepLonger:
    """What the standard becomes when entities are kept longer, and their notices."""

    def __init__(self, coordinator: StorageCoordinator) -> None:
        """Keep the coordinator: hass, store and the lock come from it."""
        self._c = coordinator

    def wait_again(self, waited: dict[str, list[Any]]) -> None:
        """Undo brought their history back: the notice begins afresh."""
        watch = self._c.store.data.keep_watch
        now = self._c.rules.held()
        # one that waits for more by now goes on with that
        waited = {e: seen for e, seen in waited.items() if now.get(e, 0) <= seen[0]}
        for entity_id, seen in waited.items():
            watch["seen"][entity_id] = seen
            watch["pending"][entity_id] = time.time()
        watch["let"] = [e for e in watch["let"] if e not in waited]
        if waited:
            self._c.entity_refs.remember()
            self._c.store.schedule_save()

    def check(self) -> None:
        """Notice what a rule no longer keeps as long as at the last look.

        An entity with a setting of its own is the user's choice, previewed when
        it was made. What waited its time is let go: the next run cuts it.
        """
        data = self._c.store.data
        watch = data.keep_watch
        by_rule = self._c.rules.by_rule()
        if not (by_rule or watch["seen"]):
            return
        seen, pending, let = watch["seen"], watch["pending"], set(watch["let"])
        before = (dict(seen), dict(pending), set(let))
        own = self._c.rules.settings().own()
        standard, now = self._c.rules.standard(), time.time()
        for entity_id, (days, _rule) in list(seen.items()):
            if entity_id not in own and by_rule.get(entity_id, (standard, ""))[0] < days:
                since = pending.get(entity_id)
                if since is None or since > now:  # a clock set back counts afresh
                    pending[entity_id] = now
                    continue
                if now - since < NOTICE_SECONDS:
                    continue
            del seen[entity_id]
            pending.pop(entity_id, None)
            let.discard(entity_id)
        for entity_id, (days, rule) in by_rule.items():
            if entity_id not in pending:
                seen[entity_id] = [days, rule]
        watch["let"] = sorted(let)
        if before != (seen, pending, let):
            self._c.entity_refs.remember()
            self._c.store.schedule_save()

    def follow_rename(self, old: str, new: str) -> bool:
        """What a rule kept longer, and the notice it waits for, go along to the new id."""
        watch = self._c.store.data.keep_watch
        if (kept := watch["seen"].pop(old, None)) is None:
            return False
        since, let = watch["pending"].pop(old, None), old in watch["let"]
        names = [new]
        if new in ((self._c.store.data.analysis or {}).get("entities") or {}):
            # Home Assistant moves no rows to an id that has some already
            names.append(old)
        if (there := watch["seen"].get(new)) and there[0] >= kept[0]:
            names.remove(new)
        known = set(watch["let"]) - {old}
        for name in names:
            watch["seen"][name] = list(kept)
            watch["pending"].pop(name, None)
            known.discard(name)
            if since is not None:
                watch["pending"][name] = since
                if let:
                    known.add(name)
        watch["let"] = sorted(known)
        self._c.store.schedule_save()
        return True

    def confirm(self, entity_ids: Iterable[str]) -> None:
        """The user changed what keeps these entities, after a preview: no notice for them."""
        watch = self._c.store.data.keep_watch
        by_rule = self._c.rules.by_rule()
        let = set(watch["let"])
        for entity_id in entity_ids:
            watch["pending"].pop(entity_id, None)
            watch["seen"].pop(entity_id, None)
            let.discard(entity_id)
            if entity_id in by_rule:
                watch["seen"][entity_id] = list(by_rule[entity_id])
        watch["let"] = sorted(let)
        self._c.store.schedule_save()

    def lapsed(self) -> list[Lapsed]:
        """What a rule no longer keeps longer, per device: for the panel and the repair issue."""
        watch = self._c.store.data.keep_watch
        if not watch["pending"]:
            return []
        registry, devices = er.async_get(self._c.hass), dr.async_get(self._c.hass)
        entities = (self._c.store.data.analysis or {}).get("entities") or {}
        by_rule, standard = self._c.rules.rule_days(), self._c.rules.standard()
        found: dict[tuple[str, int, str], Lapsed] = {}
        for entity_id, since in sorted(watch["pending"].items()):
            days, rule = watch["seen"][entity_id]
            entry = registry.async_get(entity_id)
            device = devices.async_get(entry.device_id) if entry and entry.device_id else None
            now = by_rule.get(entity_id, standard)
            item = found.setdefault(
                (device.id if device else entity_id, days, f"{rule} {now}"),
                {
                    "name": (device and (device.name_by_user or device.name)) or entity_id,
                    "rule": rule,
                    "days": days,
                    "now": now,
                    "until": since + NOTICE_SECONDS,
                    "entity_ids": [],
                    "bytes": 0,
                    "let": True,
                },
            )
            item["entity_ids"].append(entity_id)
            item["until"] = max(item["until"], since + NOTICE_SECONDS)
            item["bytes"] += estimate.freed_bytes(entities.get(entity_id) or {}, now)
            item["let"] = item["let"] and entity_id in watch["let"]
        return list(found.values())

    def _step(self) -> Step | None:
        """What the user has to write into configuration.yaml, if anything."""
        data = self._c.store.data
        if not self._c.rules.by_hand or data.standard_days is None or self._c.rules.unavailable():
            return None
        now, longest = self._c.rules.locked, self._c.rules.longest()
        standard = data.standard_days

        def step(do: str, days: int | None) -> Step:
            return {"now": now, "standard": standard, "do": do, "set": days}

        waits = now in data.standard_asked and self._c.rules.recorder_days() != now
        if longest > standard:
            if now is None or now < longest:
                return step("add" if now is None else "change", longest)
            return step("restart", now) if waits else None
        # nobody is kept longer any more: the number may go back
        return step("lower", standard) if self._c.rules.raised() or waits else None

    def status(self) -> Status:
        """For the panel."""
        return {
            "unavailable": self._c.rules.unavailable(),
            "raised": self._c.rules.raised(),
            "recorder": self._c.rules.recorder_days(),
            "by_hand": self._c.rules.by_hand,
            "line": self._c.rules.locked,
            "longest": self._c.rules.longest(),
            "asked": self._c.store.data.standard_asked,
            "step": self._step(),
            "lapsed": self.lapsed(),
        }

    def note(self) -> None:
        """Remember the standard and the numbers asked for; right to call at any time.

        The standard is only ever a number the recorder runs with (or one chosen
        in the panel), never one that only stands in the user's file.
        """
        data = self._c.store.data
        before = (data.standard_days, list(data.standard_asked), data.settings.get(KEEP_DAYS))
        running, line = self._c.rules.recorder_days(), self._c.rules.locked
        raised = self._c.rules.raised()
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
        longest = self._c.rules.longest()
        if longest and self._c.rules.by_hand and longest > (data.standard_days or 0):
            asked.add(longest)
        data.standard_asked = sorted(asked)
        if not (longest or raised or asked):
            data.standard_days = None
        if longest and not self._c.rules.by_hand:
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
        if self._c.rules.longest():
            self._c.store.data.standard_days = standard
            self._c.store.data.settings[KEEP_DAYS] = standard
            self._c.store.schedule_save()

    def split_standard(self, settings: dict[str, Any]) -> tuple[dict[str, Any], int | None]:
        """New settings without the standard, and the standard on its own.

        Only while the user's line carries the longest time: then the standard
        is no setting of the recorder. None: it is not among them.
        """
        if (
            KEEP_DAYS not in settings
            or KEEP_DAYS not in self._c.locked_settings
            or KEEP_DAYS in self._c.rules.locked_settings()
        ):
            return settings, None
        chosen = recorder_config.validate_settings({KEEP_DAYS: settings[KEEP_DAYS]}, set())
        days = int(chosen.get(KEEP_DAYS) or HA_DEFAULT_KEEP_DAYS)
        if days >= self._c.rules.recorder_days():
            raise HomeAssistantError("keep_longer_yaml")
        return {key: value for key, value in settings.items() if key != KEEP_DAYS}, days

    def set_standard(self, days: int | None) -> None:
        """The user changed the global retention: that is the standard from now on."""
        data = self._c.store.data
        if data.standard_days is not None:
            data.standard_days = days or HA_DEFAULT_KEEP_DAYS

    def dropped(self) -> Dropped | None:
        """The recorder ran with a higher number before this start, and entities need it.

        The line in the user's own YAML is gone or smaller again (an older
        configuration restored): their history goes with the next purge.
        """
        before, running = int(self._c.hass.data.get(RAN_WITH) or 0), self._c.rules.recorder_days()
        if before > running and min(self._c.rules.longest(), before) > running:
            return {"wanted": before, "running": running}
        return None

    def settle(self) -> None:
        """At a start: what is remembered follows the number the recorder runs with now."""
        data = self._c.store.data
        # once per run of Home Assistant: what the one before it had in force
        self._c.hass.data.setdefault(RAN_WITH, data.ran_with if self._c.rules.longest() else None)
        # a number that was lost is remembered until it is back, or nobody needs
        # it: a second restart must not end the warning
        if data.ran_with != self._c.rules.recorder_days() and self.dropped() is None:
            data.ran_with = self._c.rules.recorder_days()
            self._c.store.schedule_save()
        if (
            self._c.rules.longest()
            and not self._c.rules.by_hand
            and not self._c.rules.raised()
            and self._c.store.data.standard_days is not None
        ):
            # not in force yet, or a line the user removed since the last start:
            # the standard remembered goes on in the package file
            self._keep_in_settings()
            return
        self.note()
