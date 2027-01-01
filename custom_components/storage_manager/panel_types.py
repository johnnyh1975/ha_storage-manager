"""Answers to the panel that are put together in ``websocket_api.py``.

The other commands answer with the type of the service they ask. All of them together are
what ``scripts/generate_panel_types.py`` makes the panel's types from.
"""

from __future__ import annotations

from typing import Any, NotRequired, TypedDict

from .advice import Recommendation
from .advisor import WhatIf
from .backups import Planned
from .cleanup import Shown
from .outlook import InAYear
from .overview_types import Backups, Overview
from .rescue import Waiting
from .rescue_successors import Successor
from .retention import Applied, DraftPreview
from .store import LogEntry


class Ok(TypedDict):
    """Done, and nothing to say about it."""

    ok: bool


class History(TypedDict):
    """What was done, newest first, and what Undo can still take back."""

    history: list[LogEntry]
    undo_available: list[str]


class Page(History):
    """The command ``overview``: the coordinator's data and what goes with it."""

    data: Overview
    # the cleanup that runs now
    cleaning: Shown | None
    recommendations: list[Recommendation]
    options: dict[str, Any]
    rescue: Waiting
    # other integrations to switch over from, and whether that was done or seen
    gui_recorder: bool
    gui_recorder_imported: bool
    db_storage_manager: bool
    db_storage_imported: bool
    rs_db_hygiene: bool
    rs_db_hygiene_seen: bool


class Dismissed(TypedDict):
    """How many recommendations are hidden now."""

    dismissed: int


class WatchDismissed(TypedDict):
    """Whether the hint was there."""

    dismissed: bool


class KindRules(TypedDict):
    """The rules per kind of sensor, and the kinds new sensors get them by themselves."""

    kind_rules: dict[str, str]
    kind_auto: dict[str, str]


class WhatIfs(TypedDict):
    """What other global retention values would change."""

    results: list[WhatIf]


class OutlookAnswer(TypedDict):
    """The size in a year; None while too little is known."""

    outlook: InAYear | None


class Acknowledged(TypedDict):
    """How many heavy writers are no news any more."""

    acknowledged: int


class DraftApplied(Applied):
    """The changes made, and the entities the recorder cannot leave out."""

    not_accepted: list[str]


class DraftShown(DraftPreview):
    """What the changes would do, and the entities the recorder cannot leave out."""

    not_accepted: list[str]


class Analyzed(TypedDict):
    """An analysis that ran; without its times when it was stopped."""

    cancelled: bool
    generated_at: NotRequired[float]
    duration_s: NotRequired[float]


class Stopping(TypedDict):
    """Whether an analysis was running."""

    stopping: bool


class BackupsShown(TypedDict):
    """The local copies with what the rotation does to each."""

    plan: list[Planned]
    summary: Backups


class Successors(TypedDict):
    """Entities of today an old statistic can go on in."""

    items: list[Successor]
