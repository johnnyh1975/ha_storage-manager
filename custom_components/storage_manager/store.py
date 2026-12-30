"""Persistent state for Storage Manager."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
import time
from typing import Any, TypedDict

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import advisor
from .const import (
    HISTORY_MAX,
    RETENTION_TIERS,
    SAMPLE_MAX_AGE_DAYS,
    SMALL_EVERY,
    SMALL_KEEP_MAX,
    SMALL_KEEP_MIN,
    STORAGE_KEY,
    STORAGE_VERSION,
    TIER_DEFAULT,
    is_rule_tier,
    is_tier,
    long_days,
)

# The panel's id for the WebSocket command now running (set in
# websocket_api._wrap). History entries carry it, so a panel whose answer
# was lost with a dropped connection can tell whether its action ran.
REQUEST_ID: ContextVar[str | None] = ContextVar("storage_manager_request_id", default=None)
# who sent it: an app's page opens for a user (influx_app.py)
USER_ID: ContextVar[str | None] = ContextVar("storage_manager_user_id", default=None)

SAVE_DELAY = 10
DB_SAMPLE_MAX_AGE_DAYS = 90


def _change_backups_from(history: list[Any]) -> dict[str, float]:
    """Backups named in history entries, with the time of their entry."""
    found: dict[str, float] = {}
    for entry in history:
        details = entry.get("details") if isinstance(entry, dict) else None
        if not isinstance(details, dict):
            continue
        backup = details.get("backup")
        when = dt_util.parse_datetime(str(entry.get("time") or ""))
        if isinstance(backup, str) and backup and when is not None:
            found[backup] = when.timestamp()
    return found


def _mapping(value: Any) -> dict[Any, Any]:
    """A stored mapping, or empty when the stored value is something else (hand edits)."""
    return value if isinstance(value, dict) else {}


def _number(value: Any, kind: type[int] | type[float]) -> Any:
    """A stored number, or 0 when a hand edit left something else."""
    return (
        kind(value) if isinstance(value, int | float) and not isinstance(value, bool) else kind(0)
    )


def _purge_backlog(value: Any) -> dict[str, Any] | None:
    """The backlog of the nightly purge as stored; a damaged one starts afresh."""
    raw = _mapping(value)
    numbers = [raw.get(k) for k in ("since", "oldest", "at", "rows", "keep_days")]
    samples = raw.get("samples")
    if not isinstance(samples, list) or not samples:
        return None
    if not all(isinstance(s, list) and len(s) == 2 for s in samples):
        return None
    numbers += [n for s in samples for n in s]
    if not all(isinstance(n, int | float) and not isinstance(n, bool) for n in numbers):
        return None
    return {**raw, "cause": raw.get("cause")}


def _usage_check(value: Any) -> dict[str, Any]:
    """The plausibility state as stored, damaged values left out (a damaged base starts afresh)."""
    raw = _mapping(value)
    out: dict[str, Any] = {}
    for key in ("base", "low", "last"):
        number = raw.get(key)
        if isinstance(number, int) and not isinstance(number, bool) and number >= 0:
            out[key] = number
    low_at = raw.get("low_at")
    if "low" in out and isinstance(low_at, int | float) and not isinstance(low_at, bool):
        out["low_at"] = float(low_at)
    else:
        out.pop("low", None)
    if "low" not in out:
        out.pop("last", None)
    if "base" not in out:
        return {}
    return out


def _outside_folders(value: Any) -> dict[str, float | None]:
    """The folders as stored; a damaged time means the day starts afresh."""
    return {
        str(folder): float(since)
        if isinstance(since, int | float) and not isinstance(since, bool)
        else None
        for folder, since in _mapping(value).items()
    }


def _notified(value: Any) -> dict[str, float | None]:
    """The announced problems as stored; a plain list (written before the cool-down) means all still there."""
    if isinstance(value, list):
        return {str(p): None for p in value}
    out: dict[str, float | None] = {}
    for problem, gone in _mapping(value).items():
        number = isinstance(gone, int | float) and not isinstance(gone, bool)
        out[str(problem)] = float(gone) if number else None
    return out


def _rule_watch(value: Any) -> dict[str, Any] | None:
    """The rules' notice state as stored; damaged entries are left out, damage as a whole starts afresh."""
    if not isinstance(value, dict):
        return None

    def numbers(raw: Any, kind: type[int] | type[float]) -> dict[str, Any]:
        return {
            str(k): kind(v)
            for k, v in _mapping(raw).items()
            if isinstance(v, int | float) and not isinstance(v, bool) and v >= 0
        }

    return {
        "seen": numbers(value.get("seen"), int),
        "pending": numbers(value.get("pending"), float),
    }


def _keep_watch(value: Any) -> KeepWatch:
    """What rules kept longer at the last look (keep_longer.py); damaged entries are left out."""
    stored = _mapping(value)
    seen = {
        str(k): [int(v[0]), str(v[1])]
        for k, v in _mapping(stored.get("seen")).items()
        if isinstance(v, list) and len(v) == 2 and _positive(v[0])
    }
    return {
        "seen": seen,
        "pending": {
            str(k): float(v)
            for k, v in _mapping(stored.get("pending")).items()
            if k in seen and _positive(v)
        },
        "let": sorted({str(e) for e in _sequence(stored.get("let")) if e in seen}),
    }


def _positive(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and value > 0


def _small_backups(value: Any) -> dict[str, Any]:
    """The small schedule as stored; a value of the wrong shape falls back to its default."""
    stored = _mapping(value)
    kept: dict[str, Any] = {}
    for key in ("on", "database"):
        if isinstance(stored.get(key), bool):
            kept[key] = stored[key]
    for key, allowed in (
        ("every", SMALL_EVERY),
        ("keep", range(SMALL_KEEP_MIN, SMALL_KEEP_MAX + 1)),
    ):
        number = stored.get(key)
        if isinstance(number, int) and not isinstance(number, bool) and number in allowed:
            kept[key] = number
    for key in ("agents", "addons", "gone_addons"):
        kept[key] = [a for a in _sequence(stored.get(key)) if isinstance(a, str)]
    for key in ("size", "failures"):
        count = stored.get(key)
        kept[key] = count if isinstance(count, int) and not isinstance(count, bool) else 0
    for key in ("last", "tried", "error", "detail", "failed_at"):
        if isinstance(stored.get(key), str):
            kept[key] = stored[key]
    return kept


def grafana_state(value: Any = None) -> dict[str, Any]:
    """The Grafana that is set up, as stored; what has the wrong shape counts as missing."""
    found = _mapping(value)
    kept: dict[str, Any] = {
        key: found[key] if isinstance(found.get(key), str) else None
        for key in ("url", "app", "token", "token_at", "source", "entity", "target")
    }
    kept["verify_ssl"] = found.get("verify_ssl") is not False
    # the app with its own standard sign-in
    kept["standard"] = found.get("standard") is True
    kept["source_made"] = found.get("source_made") is True
    # whether its dashboards were read once
    kept["read"] = found.get("read") is True
    # and whether some of them could not be
    kept["closed"] = found.get("closed") is True
    kept["read_only"] = found.get("read_only") is True
    kept["empty"] = found.get("empty") is True
    for key in ("readers", "influx_readers"):
        # entity -> the dashboards that read it (grafana.py)
        kept[key] = {
            str(entity_id): [str(title) for title in _sequence(titles)]
            for entity_id, titles in _mapping(found.get(key)).items()
        }
    return kept


def _influx(value: Any) -> dict[str, Any]:
    """The copy to InfluxDB as stored; what has the wrong shape falls back to its default."""
    stored = _mapping(value)
    kept: dict[str, Any] = {
        "mode": "chosen" if stored.get("mode") == "chosen" else "all",
        "renamed": [
            [str(pair[0]), str(pair[1])]
            for pair in _sequence(stored.get("renamed"))
            if isinstance(pair, list) and len(pair) == 2
        ],
    }
    for key in ("copy", "by_hand", "sparse"):
        kept[key] = stored.get(key) is True
    for key in (
        *("entities", "areas", "labels", "left_out"),
        *("added", "added_areas", "added_labels"),
    ):
        kept[key] = sorted({str(v) for v in _sequence(stored.get(key))})
    for key in (
        *("first", "since", "copied_to", "checked_at", "failed_since"),
        *("steady_since", "rate_before", "shard_rate", "away_since"),
    ):
        kept[key] = _float(stored.get(key))
    # [time, bytes] per day
    kept["sizes"] = [
        [at, size]
        for pair in _sequence(stored.get("sizes"))
        if isinstance(pair, list)
        and len(pair) == 2
        and (at := _float(pair[0])) is not None
        and (size := _float(pair[1])) is not None
    ]
    # what InfluxDB missed: from, and until when (None: still away)
    gap = _sequence(stored.get("gap"))
    kept["gap"] = (
        [_float(gap[0]), _float(gap[1])] if len(gap) == 2 and _float(gap[0]) is not None else None
    )
    # switched off in the list: since when; and what was off for a moment only
    kept["off_at"] = {
        str(k): at
        for k, v in _mapping(stored.get("off_at")).items()
        if (at := _float(v)) is not None
    }
    refill = _mapping(stored.get("refill"))
    begin, end = _float(refill.get("from")), _float(refill.get("to"))
    kept["refill"] = (
        None
        if begin is None or end is None
        else {
            "from": begin,
            "to": end,
            "entities": sorted(str(e) for e in _sequence(refill.get("entities"))),
        }
    )
    filled = {k: _float(v) for k, v in _mapping(stored.get("filled")).items()}
    whole = all(filled.get(k) is not None for k in ("from", "to", "points"))
    kept["filled"] = filled if whole else None
    # how long values stay there: days for all, for single entities (0: for ever)
    kept["keep"] = _months(stored.get("keep"))
    kept["keep_own"] = {
        str(k): v
        for k, v in _mapping(stored.get("keep_own")).items()
        if isinstance(v, int) and not isinstance(v, bool) and v >= 0
    }
    # "measurement: entity" that stays, because something else is among its points
    kept["keep_apart"] = [str(v) for v in _sequence(stored.get("keep_apart"))]
    kept["keep_at"] = _float(stored.get("keep_at"))
    # what had passed its limit by then came back with Undo, and stays
    kept["keep_floor"] = _float(stored.get("keep_floor"))
    # the user's tags the times were confirmed with
    kept["keep_tags"] = {str(k): str(v) for k, v in _mapping(stored.get("keep_tags")).items()}
    # confirmed and not finished: of which entities ({"only": None}: all of them)
    begun = stored.get("keep_open")
    kept["keep_open"] = (
        {"only": sorted(map(str, only)) if isinstance(only := begun.get("only"), list) else None}
        if isinstance(begun, dict)
        else None
    )
    kept["archive"] = _archive(stored.get("archive"))
    last = _mapping(stored.get("keep_last"))
    kept["keep_last"] = (
        {k: last.get(k) for k in ("at", "points", "error", "undo", "too_large")} if last else None
    )
    if kept["keep_last"]:
        # [values, the room there was in bytes]
        large = [_float(n) for n in _sequence(last.get("too_large"))]
        kept["keep_last"]["too_large"] = large if len(large) == 2 and None not in large else None
    for key in ("hours", "statistics"):
        kept[key] = _number(stored.get(key), int)
    for key in ("target", "watched", "error", "keep_target"):
        kept[key] = stored[key] if isinstance(stored.get(key), str) else None
    return kept


class ArchiveEntry(TypedDict):
    """An archived entity, as stored (influx_archive.py)."""

    # when it was switched on; None: a damaged note
    since: float | None
    # compared for the first time, up to then
    checked: float | None
    values: int | None
    without: int | None
    missing: int | None
    # the oldest value InfluxDB does not have
    oldest: float | None
    problem: str | None
    # the tier the archive gave it, and the one it had
    set: str | None
    before: str
    freed: int | None


class KeepWatch(TypedDict):
    """What rules kept longer at the last look (keep_longer.py)."""

    # entity -> [days, rule]
    seen: dict[str, Any]
    # those no rule keeps that long any more: since when
    pending: dict[str, float]
    # and those that may go once the notice is over
    let: list[str]


def _archive(value: Any) -> dict[str, Any]:
    """What is kept in InfluxDB only (influx_archive.py), as stored."""
    stored = _mapping(value)

    def entry(found: dict[str, Any]) -> ArchiveEntry:
        before = found.get("before")

        def said(key: str) -> str | None:
            return found[key] if isinstance(found.get(key), str) else None

        def count(key: str) -> int | None:
            return None if (n := _float(found.get(key))) is None else int(n)

        return {
            "since": _float(found.get("since")),
            "oldest": _float(found.get("oldest")),
            "checked": _float(found.get("checked")),
            "values": count("values"),
            "without": count("without"),
            "missing": count("missing"),
            "freed": count("freed"),
            "problem": said("problem"),
            "set": said("set"),
            "before": str(before) if is_tier(before) else TIER_DEFAULT,
        }

    days = stored.get("days")
    return {
        # days in Home Assistant, and in InfluxDB (None: for ever)
        "days": days if days in RETENTION_TIERS.values() and days else 3,
        "keep": _months(stored.get("keep")),
        "on": {
            str(e): entry(found)
            for e, found in _mapping(stored.get("on")).items()
            if isinstance(found, dict)
        },
        # shortened once: InfluxDB may have the only copy, also once it is off
        "held": sorted({str(e) for e in _sequence(stored.get("held"))}),
        **{key: _float(stored.get(key)) for key in ("failed_since", "good_at")},
        "error": stored["error"] if isinstance(stored.get("error"), str) else None,
        **{key: _mapping(stored.get(key)) or None for key in ("last", "run")},
    }


def _float(value: Any) -> float | None:
    """A stored number, or None when the stored value is something else."""
    if isinstance(value, int | float) and not isinstance(value, bool):
        return float(value)
    return None


def _sequence(value: Any) -> list[Any]:
    """A stored list, or empty when the stored value is something else."""
    return value if isinstance(value, list) else []


@dataclass
class ManagerData:
    """Everything Storage Manager keeps between restarts."""

    # entity_id -> retention tier (see const.RETENTION_TIERS)
    retention: dict[str, str] = field(default_factory=dict)
    # entities that should not be recorded at all (written to the package file)
    excluded: list[str] = field(default_factory=list)
    # excluded list as it was when the package file was last written (pre-0.2)
    excluded_written: list[str] = field(default_factory=list)
    # domains / entity_globs / event_types excluded through the package
    filters: dict[str, list[str]] = field(default_factory=dict)
    # global recorder settings managed through the package
    settings: dict[str, Any] = field(default_factory=dict)
    # recorder block as it was last written to the package file
    package_written: dict[str, Any] = field(default_factory=dict)
    # [timestamp, used_bytes, total_bytes]
    samples: list[list[float]] = field(default_factory=list)
    # cleanup log
    history: list[dict[str, Any]] = field(default_factory=list)
    freed_total: int = 0
    # cached database analysis (expensive, refreshed daily / on demand)
    analysis: dict[str, Any] | None = None
    migrated_from: list[str] = field(default_factory=list)
    # entity_id -> recommended action the user dismissed
    dismissed: dict[str, str] = field(default_factory=dict)
    # [timestamp, file_bytes, data_bytes] recorded after each analysis
    db_samples: list[list[float]] = field(default_factory=list)
    # last integrity check {"at", "result", "details"}
    integrity: dict[str, Any] | None = None
    # user confirmations for backup protection {key: iso date}
    attestations: dict[str, str] = field(default_factory=dict)
    # backup warnings a person hid {check: what it was about} (health.mark_hidden)
    hidden_checks: dict[str, str] = field(default_factory=dict)
    # file categories the cleanup leaves alone (files.KEEPABLE)
    kept_files: list[str] = field(default_factory=list)
    # backups a person keeps: no thinning of ours deletes them (thinning.async_keep)
    kept_backups: list[str] = field(default_factory=list)
    # apps that cannot be looked into, their notice hidden
    hidden_unseen: list[str] = field(default_factory=list)
    # what backup tools with a sensor of their own said last (external_backups.py)
    external_backups: dict[str, dict[str, Any]] = field(default_factory=dict)
    # the small schedule: settings and last result (small_backups.py)
    small_backups: dict[str, Any] = field(default_factory=dict)
    # the copy of the statistics to InfluxDB: choice and last result (influx.py);
    # no address and no sign-in, those are Home Assistant's own integration's
    influx: dict[str, Any] = field(default_factory=lambda: _influx(None))
    # the Grafana that shows the data (grafana.py), with the token made there for us
    grafana: dict[str, Any] = field(default_factory=lambda: grafana_state())
    # kind of sensor -> tier or "off" (see advisor.KINDS); missing = built-in rule
    kind_rules: dict[str, str] = field(default_factory=dict)
    # event_type -> days kept (see event_retention.py)
    event_retention: dict[str, int] = field(default_factory=dict)
    # entities kept at the standard although a device or integration rule reaches them
    group_optout: list[str] = field(default_factory=list)
    # entity renames seen, [old id, new id, time] in order: Undo puts rows under the id they have now
    renamed: list[list[Any]] = field(default_factory=list)
    # backup name -> when a change was made right after it (backup rotation holds it)
    change_backups: dict[str, float] = field(default_factory=dict)
    # "device:<id>" / "integration:<domain>" -> retention tier (see group_rules.py)
    group_rules: dict[str, str] = field(default_factory=dict)
    # kind of sensor -> ISO time from which new entities get its rule automatically
    kind_auto: dict[str, str] = field(default_factory=dict)
    # entities that got their kind's rule automatically (never applied twice)
    auto_applied: list[str] = field(default_factory=list)
    # entity -> [usual rows per day, days seen, last seen] for heavy writer alerts
    rate_baselines: dict[str, list[float]] = field(default_factory=dict)
    baselines_at: float = 0.0
    # entities that currently write far more than usual (None = not checked yet)
    heavy_writers: list[dict[str, Any]] | None = None
    # rows Home Assistant's nightly purge should have deleted (purge_watch.py)
    purge_backlog: dict[str, Any] | None = None
    # plausibility of the usage check {"base", "low", "low_at"} (usage.check_plausible)
    usage_check: dict[str, Any] = field(default_factory=dict)
    # folders of programs outside Home Assistant -> when first missing (None: there)
    outside_folders: dict[str, float | None] = field(default_factory=dict)
    # rules per device/integration: {"seen": {entity: days the last run kept},
    # "pending": {entity: when a first or shorter cut was noticed}}; None until the first run
    rule_watch: dict[str, Any] | None = None
    # entities a "don't record" rule per device or integration excludes in the package file
    rule_excluded: list[str] = field(default_factory=list)
    # problems announced to the notify services (notifications.py): problem -> None while
    # it lasts, or the time (epoch seconds) it was first seen gone
    notified: dict[str, float | None] = field(default_factory=dict)
    # entities whose long-term statistics are switched off (state_class removed)
    stats_off: list[str] = field(default_factory=list)
    # of those, the ones whose sensor still compiles until the restart: entity_id -> when
    # it was switched off. The sweep clears what came since, once, and forgets them
    stats_off_sweep: dict[str, float] = field(default_factory=dict)
    # entities Storage Manager disabled as dead: entity_id -> ISO time
    disabled_dead: dict[str, str] = field(default_factory=dict)
    # the global retention before entities kept longer raised it (keep_longer.py); None: not raised
    standard_days: int | None = None
    # entities a rule kept longer at the last look, and since when one of them no longer is
    keep_watch: KeepWatch = field(default_factory=lambda: KeepWatch(seen={}, pending={}, let=[]))
    # the number the recorder ran with at the last start
    ran_with: int | None = None
    # numbers of days the user was asked to write into configuration.yaml for it
    standard_asked: list[int] = field(default_factory=list)
    # statistics kept forever although a limit applies (statistics_age.py)
    stats_forever: list[str] = field(default_factory=list)
    # with rows older than a night can explain: the limits wait for a yes
    stats_waiting: list[str] = field(default_factory=list)
    # months of long-term statistics to keep (None = forever): other / energy dashboard
    stats_keep_months: int | None = None
    energy_stats_keep_months: int | None = None
    # the limits last applied from the panel; the nightly run only follows these
    stats_limits_applied: list[int | None] | None = None
    # entity id -> its registry id, for what is kept longer or forever: a rename
    # while Storage Manager was not loaded is found by it (renames.py)
    entity_refs: dict[str, str] = field(default_factory=dict)
    # the same for shorter times ("" = no entity had the id): such a rule must
    # not hit another entity renamed to its id
    short_refs: dict[str, str] = field(default_factory=dict)
    # a database change in progress; still set after a restart = interrupted
    running: dict[str, Any] | None = None
    # what Undo needs per undo file, kept as long as the file (not the history)
    undo_meta: dict[str, dict[str, Any]] = field(default_factory=dict)
    # lean template copies set up from the panel: original entity_id ->
    # {"attributes", "blocks", "entity_ids", "created", "excluded_by_us"}
    lean_templates: dict[str, dict[str, Any]] = field(default_factory=dict)
    # neighbours watched after disabling dead entities (see watch.py)
    post_disable: list[dict[str, Any]] = field(default_factory=list)
    # automations seen turned off: entity_id -> first seen off (see switched_off.py)
    seen_off: dict[str, float] = field(default_factory=dict)
    # not stored: recorder fields the file held in a shape that could not be
    # read (a hand edit, a damaged file); the start takes them from the
    # package file last written instead of writing it without them
    unreadable: list[str] = field(default_factory=list, compare=False)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> ManagerData:
        """Build from stored dict, tolerating missing keys."""
        if not data:
            return cls()
        retention = {
            str(k): str(v)
            for k, v in _mapping(data.get("retention")).items()
            if is_tier(str(v)) and str(v) != TIER_DEFAULT
        }
        loaded = cls(
            retention=retention,
            excluded=sorted({str(e) for e in _sequence(data.get("excluded"))}),
            excluded_written=sorted({str(e) for e in _sequence(data.get("excluded_written"))}),
            filters={
                str(k): sorted({str(x) for x in _sequence(v)})
                for k, v in _mapping(data.get("filters")).items()
            },
            settings=dict(_mapping(data.get("settings"))),
            package_written=dict(_mapping(data.get("package_written"))),
            # a hand-edited file: what is not a sample or an entry is left out
            samples=[
                list(s)
                for s in _sequence(data.get("samples"))
                if isinstance(s, (list, tuple)) and len(s) == 3
            ],
            history=[h for h in _sequence(data.get("history")) if isinstance(h, dict)][
                -HISTORY_MAX:
            ],
            freed_total=_number(data.get("freed_total"), int),
            analysis=data.get("analysis"),
            migrated_from=list(_sequence(data.get("migrated_from"))),
            dismissed={str(k): str(v) for k, v in _mapping(data.get("dismissed")).items()},
            db_samples=[
                list(x)
                for x in _sequence(data.get("db_samples"))
                if isinstance(x, (list, tuple)) and len(x) in (3, 4)
            ],
            integrity=data.get("integrity"),
            attestations={str(k): str(v) for k, v in _mapping(data.get("attestations")).items()},
            hidden_checks={str(k): str(v) for k, v in _mapping(data.get("hidden_checks")).items()},
            kept_files=sorted({str(k) for k in _sequence(data.get("kept_files"))}),
            kept_backups=sorted({str(b) for b in _sequence(data.get("kept_backups"))}),
            hidden_unseen=sorted({str(n) for n in _sequence(data.get("hidden_unseen"))}),
            external_backups={
                str(k): dict(v)
                for k, v in _mapping(data.get("external_backups")).items()
                if isinstance(v, dict) and isinstance(v.get("seen"), int | float)
            },
            small_backups=_small_backups(data.get("small_backups")),
            influx=_influx(data.get("influx")),
            grafana=grafana_state(data.get("grafana")),
            event_retention={
                str(k): int(v)
                for k, v in _mapping(data.get("event_retention")).items()
                if isinstance(v, int) and v in (1, 3, 7)
            },
            group_optout=sorted({str(e) for e in _sequence(data.get("group_optout"))}),
            change_backups={
                str(k): float(v)
                for k, v in _mapping(data.get("change_backups")).items()
                if isinstance(v, int | float)
            },
            renamed=[
                [str(r[0]), str(r[1]), float(r[2])]
                for r in _sequence(data.get("renamed"))
                if isinstance(r, list) and len(r) == 3 and isinstance(r[2], int | float)
            ],
            entity_refs={str(k): str(v) for k, v in _mapping(data.get("entity_refs")).items()},
            short_refs={str(k): str(v) for k, v in _mapping(data.get("short_refs")).items()},
            group_rules={
                str(k): str(v)
                for k, v in _mapping(data.get("group_rules")).items()
                if is_rule_tier(str(v))
            },
            kind_rules={
                str(k): str(v)
                for k, v in _mapping(data.get("kind_rules")).items()
                if k in advisor.KINDS and v in advisor.POLICY_VALUES
            },
            kind_auto={
                str(k): str(v)
                for k, v in _mapping(data.get("kind_auto")).items()
                if k in advisor.KINDS and dt_util.parse_datetime(str(v)) is not None
            },
            auto_applied=sorted({str(e) for e in _sequence(data.get("auto_applied"))}),
            rate_baselines={
                str(k): [float(x) for x in v]
                for k, v in _mapping(data.get("rate_baselines")).items()
                if isinstance(v, list)
                and len(v) == 3
                and all(isinstance(x, int | float) for x in v)
            },
            baselines_at=_number(data.get("baselines_at"), float),
            heavy_writers=data.get("heavy_writers"),
            purge_backlog=_purge_backlog(data.get("purge_backlog")),
            usage_check=_usage_check(data.get("usage_check")),
            outside_folders=_outside_folders(data.get("outside_folders")),
            rule_watch=_rule_watch(data.get("rule_watch")),
            rule_excluded=sorted({str(e) for e in _sequence(data.get("rule_excluded"))}),
            notified=_notified(data.get("notified")),
            stats_off=sorted({str(e) for e in _sequence(data.get("stats_off"))}),
            stats_off_sweep={
                str(k): float(v)
                for k, v in _mapping(data.get("stats_off_sweep")).items()
                if isinstance(v, int | float) and not isinstance(v, bool)
            },
            disabled_dead={str(k): str(v) for k, v in _mapping(data.get("disabled_dead")).items()},
            standard_days=_months(data.get("standard_days_known", data.get("standard_days"))),
            ran_with=_months(data.get("ran_with")),
            keep_watch=_keep_watch(data.get("keep_watch")),
            standard_asked=[n for v in _sequence(data.get("standard_asked")) if (n := _months(v))],
            stats_forever=sorted({str(e) for e in _sequence(data.get("stats_forever"))}),
            stats_waiting=sorted({str(e) for e in _sequence(data.get("stats_waiting"))}),
            stats_keep_months=_months(data.get("stats_keep_months")),
            energy_stats_keep_months=_months(data.get("energy_stats_keep_months")),
            running=data.get("running") if isinstance(data.get("running"), dict) else None,
            undo_meta=(
                {str(k): v for k, v in data["undo_meta"].items() if isinstance(v, dict)}
                if isinstance(data.get("undo_meta"), dict)
                else {}
            ),
            lean_templates=(
                {
                    str(k): v
                    for k, v in data["lean_templates"].items()
                    if isinstance(v, dict) and isinstance(v.get("blocks"), list)
                }
                if isinstance(data.get("lean_templates"), dict)
                else {}
            ),
            post_disable=[
                w
                for w in data.get("post_disable") or []
                if isinstance(w, dict)
                and {"id", "at", "disabled", "watched", "flagged"} <= set(w)
                and isinstance(w["watched"], dict)
            ],
            seen_off={
                str(k): float(v)
                for k, v in _mapping(data.get("seen_off")).items()
                if isinstance(v, int | float)
            },
            stats_limits_applied=(
                [_months(v) for v in limits]
                if isinstance(
                    limits := data.get("stats_limits_confirmed", data.get("stats_limits_applied")),
                    list,
                )
                and len(limits) == 2
                else None
            ),
        )
        unknown_tiers = False
        stored = data.get("retention")
        if stored is not None and (
            not isinstance(stored, dict) or any(not is_tier(str(v)) for v in stored.values())
        ):
            # which entities are kept longer is not certain any more: nothing is
            # cut to the standard then (keep_longer.py), everything stays longer
            loaded.standard_days = None
            unknown_tiers = True
        # present but not readable: different from a field never set
        loaded.unreadable = [
            key
            for key, kind in (("excluded", list), ("filters", dict), ("settings", dict))
            if key in data and not isinstance(data[key], kind)
        ]
        if unknown_tiers:
            loaded.unreadable.append("retention")
        filters = data.get("filters")
        if isinstance(filters, dict) and any(not isinstance(v, list) for v in filters.values()):
            # one filter as text: left out, more would be recorded
            loaded.unreadable.append("filters")
        if "change_backups" not in data:
            # stored by 1.x: the backups made before a change are only in the
            # history; rotation must keep them for the Undo window all the same.
            # The history keeps 50 entries: an older one with a living Undo
            # file is still in undo_meta
            loaded.change_backups = _change_backups_from(
                [*loaded.history, *loaded.undo_meta.values()]
            )
        return loaded

    def as_dict(self) -> dict[str, Any]:
        """Serialize."""
        return {
            "retention": self.retention,
            "excluded": self.excluded,
            "excluded_written": self.excluded_written,
            "filters": self.filters,
            "settings": self.settings,
            "package_written": self.package_written,
            "samples": self.samples,
            "history": self.history,
            "freed_total": self.freed_total,
            "analysis": self.analysis,
            "migrated_from": self.migrated_from,
            "dismissed": self.dismissed,
            "db_samples": self.db_samples,
            "integrity": self.integrity,
            "attestations": self.attestations,
            "hidden_checks": self.hidden_checks,
            "kept_files": self.kept_files,
            "kept_backups": self.kept_backups,
            "hidden_unseen": self.hidden_unseen,
            "external_backups": self.external_backups,
            "small_backups": self.small_backups,
            "kind_rules": self.kind_rules,
            "group_rules": self.group_rules,
            "group_optout": self.group_optout,
            "renamed": self.renamed,
            "change_backups": self.change_backups,
            "event_retention": self.event_retention,
            "kind_auto": self.kind_auto,
            "auto_applied": self.auto_applied,
            "rate_baselines": self.rate_baselines,
            "baselines_at": self.baselines_at,
            "heavy_writers": self.heavy_writers,
            "purge_backlog": self.purge_backlog,
            "usage_check": self.usage_check,
            "outside_folders": self.outside_folders,
            "rule_watch": self.rule_watch,
            "rule_excluded": self.rule_excluded,
            "notified": self.notified,
            "stats_off": self.stats_off,
            "stats_off_sweep": self.stats_off_sweep,
            "disabled_dead": self.disabled_dead,
            # 2.1 and 2.2.0b2 know no rule that keeps longer: they would cut its
            # entities to the standard the first night after going back
            "standard_days": (
                None if any(map(long_days, self.group_rules.values())) else self.standard_days
            ),
            "standard_days_known": self.standard_days,
            "keep_watch": self.keep_watch,
            "standard_asked": self.standard_asked,
            "ran_with": self.ran_with,
            "stats_forever": self.stats_forever,
            "stats_waiting": self.stats_waiting,
            "stats_keep_months": self.stats_keep_months,
            "energy_stats_keep_months": self.energy_stats_keep_months,
            # 2.0 knows no statistic kept forever and would cut it to the limit the
            # first night after going back: for it, no limit is confirmed then
            # (and one that waits for a yes, just the same)
            "stats_limits_applied": (
                None if self.stats_forever or self.stats_waiting else self.stats_limits_applied
            ),
            "stats_limits_confirmed": self.stats_limits_applied,
            "entity_refs": self.entity_refs,
            "short_refs": self.short_refs,
            "running": self.running,
            "undo_meta": self.undo_meta,
            "lean_templates": self.lean_templates,
            "post_disable": self.post_disable,
            "seen_off": self.seen_off,
            "influx": self.influx,
            "grafana": self.grafana,
        }


def _months(value: Any) -> int | None:
    """A positive number of months (or days); None for anything else."""
    try:
        months = int(value)
    except (TypeError, ValueError):
        return None
    return months if months > 0 else None


ANALYSIS_KEY = f"{STORAGE_KEY}.analysis"
# the analysis is a large cache, rebuilt every night: written seldom, in its own file
ANALYSIS_SAVE_DELAY = 300


class ManagerStore:
    """Wrapper around HA's Store with delayed saving.

    Settings, history and undo information are small and saved soon after
    a change. The database analysis can be megabytes; it lives in its own
    file and is written at most every few minutes (and when HA stops).
    """

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize."""
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY, private=True)
        self._analysis_store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, ANALYSIS_KEY, private=True
        )
        self._analysis_due: float | None = None
        # the analysis changed since it was written: only then is its (big) file written again
        self._analysis_dirty = False
        # set by the flush at unload: a late write of this instance would
        # overwrite what the instance after a reload saved
        self._closed = False
        self.data = ManagerData()

    async def async_load(self) -> ManagerData:
        """Load from disk (an analysis in the main file, from before 1.3, moves on)."""
        self.data = ManagerData.from_dict(await self._store.async_load())
        # one from the main file (before 1.3) is written to its own file once
        self._analysis_dirty = self.data.analysis is not None
        stored = await self._analysis_store.async_load()
        if isinstance(stored, dict) and isinstance(stored.get("analysis"), dict):
            self.data.analysis = stored["analysis"]
            self._analysis_dirty = False
        return self.data

    def analysis_changed(self) -> None:
        """The analysis was replaced or changed: its file is written with the next save."""
        self._analysis_dirty = True

    def _main(self) -> dict[str, Any]:
        data = self.data.as_dict()
        data.pop("analysis", None)
        return data

    def _analysis(self) -> dict[str, Any]:
        self._analysis_due = None
        self._analysis_dirty = False
        return {"analysis": self.data.analysis}

    def schedule_save(self) -> None:
        """Save soon (coalesces bursts of changes)."""
        if self._closed:
            return
        self._store.async_delay_save(self._main, SAVE_DELAY)
        if not self._analysis_dirty:
            return  # the hourly and nightly runs change settings, not the analysis
        # a new call would push the delayed write back again and again
        now = time.monotonic()
        if self._analysis_due is None or now > self._analysis_due:
            self._analysis_due = now + ANALYSIS_SAVE_DELAY
            self._analysis_store.async_delay_save(self._analysis, ANALYSIS_SAVE_DELAY)

    async def async_save(self) -> None:
        """Save the small part now."""
        if self._closed:
            return
        await self._store.async_save(self._main())

    async def async_flush(self) -> None:
        """Write both files now (unload, reload): no delayed write stays behind.

        A reload loads the files again; a pending analysis write of the old
        instance would otherwise come later and overwrite newer data.
        """
        if self._closed:
            return
        await self._store.async_save(self._main())
        await self._analysis_store.async_save(self._analysis())

    async def async_close(self) -> None:
        """Write both files and take no more writes (unload).

        Closed first: a change scheduled while the flush awaits would write
        later and overwrite what the next instance saved.
        """
        self._closed = True
        await self._store.async_save(self._main())
        await self._analysis_store.async_save(self._analysis())

    @property
    def closed(self) -> bool:
        """Unloaded: no more writes from this instance."""
        return self._closed

    async def async_remove(self) -> None:
        """Delete both files (the integration is removed)."""
        await self._store.async_remove()
        await self._analysis_store.async_remove()

    async def async_mark_running(self, action: str, details: dict[str, Any]) -> None:
        """Note a database change before it starts (saved at once)."""
        self.data.running = {
            "action": action,
            "started": dt_util.utcnow().isoformat(),
            "details": details,
        }
        if request_id := REQUEST_ID.get():
            self.data.running["request_id"] = request_id
        await self.async_save()

    @asynccontextmanager
    async def async_scheduled(
        self, action: str, note: dict[str, Any], write: Callable[[dict[str, Any]], None]
    ) -> AsyncIterator[None]:
        """A run nobody watches: noted while it runs, and logged also when it breaks off.

        ``write`` logs it. It gets ``{"failed": why}`` when the run broke off:
        what went until then is gone all the same.
        """
        await self.async_mark_running(action, note)
        failed: dict[str, Any] = {}
        try:
            yield
        except BaseException as err:
            failed = {"failed": str(err)[:200] or type(err).__name__}
            raise
        finally:
            write(failed)
            await self.async_clear_running()

    async def async_clear_running(self) -> None:
        """The change finished (or failed cleanly)."""
        self.data.running = None
        await self.async_save()

    def log_interrupted(self, extra: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """After a start: record a change that a restart cut short (``extra`` goes in its details)."""
        running = self.data.running
        if not running:
            return None
        self.data.running = None
        # what an Undo would put back is for the start, not the activity
        raw = running.get("details")
        details = {k: v for k, v in raw.items() if k != "reverts"} if isinstance(raw, dict) else {}
        self.log(
            "interrupted",
            0,
            {
                "interrupted_action": running.get("action"),
                "started": running.get("started"),
                **details,
                **(extra or {}),
            },
            request_id=running.get("request_id"),
        )
        return running

    # ---- helpers -------------------------------------------------------

    def add_sample(self, used: int, total: int) -> None:
        """Append a disk usage sample and drop old ones."""
        now = dt_util.utcnow().timestamp()
        cutoff = now - SAMPLE_MAX_AGE_DAYS * 86400
        self.data.samples = [s for s in self.data.samples if s[0] >= cutoff]
        self.data.samples.append([now, float(used), float(total)])
        self.schedule_save()

    def add_db_sample(
        self, file_bytes: int | None, data_bytes: int | None, *, live: bool = False
    ) -> None:
        """Remember the database size after an analysis (90 days).

        ``[time, file, data, 1]``: the fourth element marks ``data`` as the
        bytes in use (file without free pages), measured fresh. Older samples
        have three elements and a data value of mixed meaning.
        """
        now = dt_util.utcnow().timestamp()
        cutoff = now - DB_SAMPLE_MAX_AGE_DAYS * 86400
        self.data.db_samples = [s for s in self.data.db_samples if s[0] >= cutoff]
        sample = [now, float(file_bytes or 0), float(data_bytes or 0)]
        if live:
            sample.append(1.0)
        self.data.db_samples.append(sample)
        self.schedule_save()

    def recent(self, limit: int | None, undo_ids: list[str]) -> list[dict[str, Any]]:
        """History entries, newest first: the last ``limit`` and every one Undo can still revert.

        An entry with a living Undo file stays listed after newer ones pushed
        it out of the last ``limit`` (or out of the stored history): Undo is
        only reachable from its entry.
        """
        entries = self.data.history if limit is None else self.data.history[-limit:]
        out = list(entries)

        def undo_of(entry: dict[str, Any]) -> str | None:
            info = (entry.get("details") or {}).get("undo")
            return str(info["id"]) if isinstance(info, dict) and info.get("id") else None

        # by Undo id: after a restart history and undo_meta hold separate copies
        seen = {u for e in out if (u := undo_of(e))}
        for undo_id in undo_ids:
            entry = self.data.undo_meta.get(undo_id)
            if entry is not None and undo_id not in seen:
                out.append(entry)
                seen.add(undo_id)
        out.sort(key=lambda e: str(e.get("time") or ""), reverse=True)
        return out

    def log_daily(
        self,
        action: str,
        freed: int,
        count: int,
        *,
        last: dict[str, Any] | None = None,
        **details: Any,
    ) -> None:
        """Record something that repeats on its own: one entry a day, counted up.

        Otherwise a dozen small deletions a day would push everything else
        out of the activity. ``details`` tell entries apart (a series each);
        ``last`` is what the latest time says, and replaces what stood there.
        Those that broke off (``failed`` in ``last``) have an entry of their own.
        """
        failed = "failed" in (last or {})
        today = dt_util.now().date()
        for index in range(len(self.data.history) - 1, -1, -1):
            entry = self.data.history[index]
            when = dt_util.parse_datetime(str(entry.get("time") or ""))
            if when is None or dt_util.as_local(when).date() != today:
                break
            known = entry.get("details") or {}
            same = all(known.get(k) == v for k, v in details.items())
            if entry.get("action") == action and same and ("failed" in known) == failed:
                del self.data.history[index]
                self.data.freed_total -= int(entry.get("freed_bytes") or 0)
                freed += int(entry.get("freed_bytes") or 0)
                count += int(known.get("count") or 0)
                break
        self.log(action, freed, {"count": count, "automatic": True, **details, **(last or {})})

    def log(
        self,
        action: str,
        freed: int,
        details: dict[str, Any] | None = None,
        *,
        request_id: str | None = None,
    ) -> None:
        """Record a cleanup action (with the panel's request id, if any)."""
        entry: dict[str, Any] = {
            "time": dt_util.utcnow().isoformat(),
            "action": action,
            "freed_bytes": int(max(freed, 0)),
            "details": details or {},
        }
        if request_id := request_id or REQUEST_ID.get():
            entry["request_id"] = request_id
        self.data.history.append(entry)
        undo_info = entry["details"].get("undo")
        if isinstance(undo_info, dict) and undo_info.get("id"):
            # the same entry object: Undo still finds it after the history rolls over
            self.data.undo_meta[str(undo_info["id"])] = entry
        backup = entry["details"].get("backup")
        if isinstance(backup, str) and backup:
            # the backup a change was made after: rotation keeps it for the Undo window,
            # also when the history has rolled over in the meantime
            now = dt_util.utcnow().timestamp()
            self.data.change_backups = {
                k: v for k, v in self.data.change_backups.items() if v >= now - 30 * 86400
            }
            self.data.change_backups[backup] = now
        self.data.history = self.data.history[-HISTORY_MAX:]
        self.data.freed_total += int(max(freed, 0))
        if (isinstance(undo_info, dict) and undo_info.get("id")) or backup:
            # the way back of a change that just ended: on disk at once, not
            # ten seconds later (its running note is already cleared)
            if not self._closed:
                # a write task now: a delayed write (even "0 s") waits behind one pending
                self._store.hass.async_create_task(
                    self._store.async_save(self._main()), eager_start=True
                )
        else:
            self.schedule_save()
