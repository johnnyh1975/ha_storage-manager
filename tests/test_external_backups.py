"""Backups made past Home Assistant's own schedule, and hiding a warning about them."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.storage_manager import external_backups, health
from custom_components.storage_manager.const import (
    CONF_BACKUP_ROTATION,
    CONF_NIGHTLY_THINNING,
    DOMAIN,
)
from custom_components.storage_manager.store import ManagerData

from .conftest import setup_entry
from .helpers import _ws

pytestmark = pytest.mark.usefixtures("prepared_hass")

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=dt_util.UTC)
LOCAL = {"hassio.local": False}


def _ago(**kwargs: float) -> str:
    return (NOW - timedelta(**kwargs)).isoformat()


def _backup(hours: float, **kwargs: Any) -> dict[str, Any]:
    return {
        "date": _ago(hours=hours),
        "size": 10**9,
        "database_included": True,
        "agents": LOCAL,
        "failed_agent_ids": [],
        "automatic": False,
        "routine": True,
        **kwargs,
    }


def _info(backups: list[dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
    """Home Assistant's own schedule is off."""
    return {
        "recurrence": "never",
        "last_attempted": None,
        "last_completed": None,
        "include_database": True,
        "agent_ids": ["hassio.local"],
        "protected": {},
        "local_ids": ["hassio.local"],
        "agent_errors": [],
        "backups": backups,
        **kwargs,
    }


def _tool(name: str = "google_drive_backup", **kwargs: Any) -> dict[str, Any]:
    return {
        "tool": name,
        "last": _ago(hours=5),
        "offsite": _ago(hours=5),
        "problem": False,
        **kwargs,
    }


def _checks(
    info: dict[str, Any], external: list[dict[str, Any]] | None = None, **kwargs: Any
) -> dict[str, Any]:
    checks = health.backup_checks(
        info, disk_free=10**12, attestations={}, now=NOW, external=external, **kwargs
    )
    return {c["key"]: c for c in checks}


# ----------------------------------------------------------------------
# what the tools report
# ----------------------------------------------------------------------


async def test_google_drive_backup(hass: HomeAssistant) -> None:
    """Its sensor, the older one, "Never", an error, and a sensor of another kind."""
    attrs = {
        "last_backup": "2026-12-25T03:00:00+01:00",
        "last_uploaded": "2026-12-25T03:20:00+01:00",
        "next_backup": "2026-12-26T03:00:00+01:00",
        "backups_in_google_drive": 7,
    }
    hass.states.async_set("sensor.backup_state", "backed_up", attrs)
    assert external_backups.read(hass) == {
        "google_drive_backup": {
            "last": "2026-12-25T03:00:00+01:00",
            "offsite": "2026-12-25T03:20:00+01:00",
            "problem": False,
        }
    }
    hass.states.async_set(
        "sensor.backup_state",
        "error",
        {"last_backup": "Never", "last_uploaded": "Never", "backups_in_google_drive": 0},
    )
    assert external_backups.read(hass)["google_drive_backup"] == {
        "last": None,
        "offsite": None,
        "problem": True,
    }
    # looks like a date and is none: no reason to fail
    hass.states.async_set(
        "sensor.backup_state",
        "error",
        {"last_backup": "0000-00-00 00:00", "backups_in_google_drive": 0},
    )
    assert external_backups.read(hass)["google_drive_backup"]["last"] is None
    # somebody else's sensor of that name says nothing
    hass.states.async_set("sensor.backup_state", "idle", {"friendly_name": "Backup"})
    assert external_backups.read(hass) == {}
    hass.states.async_set(
        "sensor.snapshot_backup",
        "backed_up",
        {"last_snapshot": "2026-12-25T03:00:00+01:00", "snapshots_in_google_drive": 3},
    )
    report = external_backups.read(hass)["google_drive_backup"]
    assert report["last"] == "2026-12-25T03:00:00+01:00"
    assert report["offsite"] is None  # it does not say when it uploaded
    hass.states.async_set("sensor.snapshot_backup", "unavailable")
    assert external_backups.read(hass) == {}


async def test_samba_and_onedrive_backup(hass: HomeAssistant) -> None:
    """Both write the local time, and numbers as text."""
    zone = dt_util.DEFAULT_TIME_ZONE
    local = datetime(2026, 12, 25, 3, 0, tzinfo=zone).isoformat()
    hass.states.async_set(
        "sensor.samba_backup", "IDLE", {"last_backup": "2026-12-25 03:00", "backups_remote": "4"}
    )
    assert external_backups.read(hass)["samba_backup"] == {
        "last": local,
        "offsite": local,
        "problem": False,
    }
    hass.states.async_set(
        "sensor.samba_backup", "FAILED", {"last_backup": "never", "backups_remote": "0"}
    )
    assert external_backups.read(hass)["samba_backup"] == {
        "last": None,
        "offsite": None,
        "problem": True,
    }
    hass.states.async_set(
        "sensor.onedrivebackup",
        "Backed_Up",
        {
            "Last Local backup date": "2026-12-24 03:00:00",
            "Last OneDrive backup date": "2026-12-25 03:00:00",
            "Backups in OneDrive": "5",
        },
    )
    assert external_backups.read(hass)["onedrive_backup"] == {
        "last": local,
        "offsite": local,
        "problem": False,
    }
    hass.states.async_set("sensor.onedrivebackup", "Stale", {"Backups in OneDrive": "0"})
    assert external_backups.read(hass)["onedrive_backup"]["problem"] is True
    hass.states.async_set("sensor.onedrivebackup", "x", {})
    hass.states.async_set("sensor.samba_backup", "x", {})
    assert external_backups.read(hass) == {}


async def test_the_last_word_is_kept(hass: HomeAssistant) -> None:
    """After a restart the sensor is missing for a while; after a month it is forgotten."""
    data = ManagerData()
    assert external_backups.current(hass, data) == ([], False)
    attrs = {"last_backup": _ago(hours=5), "last_uploaded": _ago(hours=5)}
    hass.states.async_set(
        "sensor.backup_state", "backed_up", {**attrs, "backups_in_google_drive": 1}
    )
    hass.states.async_set(
        "sensor.samba_backup", "IDLE", {"last_backup": "2026-12-25 10:00", "backups_remote": "1"}
    )
    tools, changed = external_backups.current(hass, data)
    assert changed
    assert {t["tool"] for t in tools} == {"google_drive_backup", "samba_backup"}
    # newest first
    assert tools == sorted(
        tools, key=lambda t: dt_util.parse_datetime(t["last"], raise_on_error=True), reverse=True
    )
    # nothing new: nothing to save
    assert external_backups.current(hass, data)[1] is False

    data = ManagerData.from_dict(data.as_dict())
    hass.states.async_remove("sensor.backup_state")
    hass.states.async_remove("sensor.samba_backup")
    kept, changed = external_backups.current(hass, data)
    assert (kept, changed) == (tools, False)

    for report in data.external_backups.values():
        report["seen"] -= external_backups.FORGET_AFTER + 1
    assert external_backups.current(hass, data) == ([], True)
    assert data.external_backups == {}
    # damaged entries are dropped when the store is read
    assert ManagerData.from_dict({"external_backups": {"a": 1, "b": {}}}).external_backups == {}


def test_rhythm() -> None:
    """Regular backups have one; a handful made by hand do not."""

    def dates(*hours: float) -> list[datetime]:
        return [NOW - timedelta(hours=h) for h in hours]

    day = timedelta(days=1)
    assert external_backups.rhythm(dates(5, 29, 53)) == day
    assert external_backups.rhythm(dates(5, 29)) is None
    # weekly
    assert external_backups.rhythm(dates(1, 169, 337)) == 7 * day
    # a missed day
    assert external_backups.rhythm(dates(5, 29, 77, 101)) == day
    # two at once count as one
    assert external_backups.rhythm(dates(5, 6, 7)) is None
    # now and then
    assert external_backups.rhythm(dates(5, 29, 200)) is None
    assert external_backups.rhythm(dates(5, 300, 600)) is None
    # only the newest count: older ones are thinned out
    assert external_backups.rhythm(dates(5, 29, 53, 77, 101, 900, 2000)) == day
    assert external_backups.due_after(day) == timedelta(hours=48)


# ----------------------------------------------------------------------
# the checks
# ----------------------------------------------------------------------


def test_a_tool_makes_the_backups() -> None:
    """Nothing to warn about, although Home Assistant's own schedule is off."""
    info = _info([_backup(5 + 24 * i) for i in range(4)])
    before = _checks(info)
    assert before["offsite"]["status"] == health.WARNING

    checks = _checks(info, [_tool()])
    assert checks["schedule"]["status"] == health.OK
    assert checks["schedule"]["values"]["tool"] == "google_drive_backup"
    assert checks["last_attempt"]["status"] == health.OK
    assert checks["newest"]["status"] == health.OK
    assert "tool" not in checks["newest"]["values"]
    assert checks["offsite"]["status"] == health.OK
    assert checks["offsite"]["values"]["tool"] == "google_drive_backup"
    assert checks["encryption"]["status"] == health.UNKNOWN
    assert checks["encryption"]["values"]["unscheduled"] is True
    assert "database_included" not in checks
    assert health.summary(list(checks.values())) == health.OK


def test_a_tool_with_a_problem_or_that_stopped() -> None:
    """Its own error is passed on, and a tool that went quiet is a warning again."""
    info = _info([_backup(5 + 24 * i) for i in range(4)])
    problem = _checks(info, [_tool(problem=True)])
    assert problem["last_attempt"]["status"] == health.WARNING
    assert problem["schedule"]["status"] == health.OK

    old = _tool(last=_ago(days=12), offsite=_ago(days=12))
    stopped = _checks(_info([_backup(24 * 12)]), [old])
    assert stopped["schedule"]["status"] == health.WARNING
    assert stopped["schedule"]["values"]["tool"] == "google_drive_backup"
    assert stopped["newest"]["status"] == health.WARNING
    assert stopped["offsite"]["status"] == health.WARNING
    # nothing in the list and a tool that stopped: there is no backup to count on
    assert _checks(_info([]), [old])["newest"]["status"] == health.ERROR


def test_a_tool_that_keeps_no_copy_here() -> None:
    """Home Assistant lists nothing: neither "no backup" nor "all fine" would be true."""
    only_there = _checks(_info([]), [_tool("samba_backup")])
    assert only_there["newest"]["status"] == health.INFO
    assert only_there["newest"]["values"]["tool"] == "samba_backup"
    assert health.summary(list(only_there.values())) == health.OK
    # an old one is still listed here
    assert _checks(_info([_backup(24 * 40)]), [_tool()])["newest"]["status"] == health.INFO
    # it is listed, and without the database: that is known, and bad
    partial = _checks(_info([_backup(5, database_included=False)]), [_tool()])
    assert partial["newest"]["status"] == health.ERROR


def test_regular_backups_of_any_tool() -> None:
    """An automation or an app without a sensor is seen by its result."""
    checks = _checks(_info([_backup(5 + 24 * i) for i in range(4)]))
    assert checks["schedule"]["status"] == health.OK
    assert checks["schedule"]["values"]["regular"] is True
    assert checks["newest"]["status"] == health.OK
    assert "database_included" not in checks
    # where the copies are is not known
    assert checks["offsite"]["status"] == health.WARNING

    # daily until three days ago: late, although eight days are fine without a schedule
    late = _checks(_info([_backup(72 + 24 * i) for i in range(4)]))
    assert late["schedule"]["status"] == health.WARNING
    assert late["newest"]["status"] == health.WARNING

    for other in (
        {"routine": False},  # before updates or a cleanup
        {"automatic": True},  # of Home Assistant's schedule, which is off now
        {"database_included": False},
    ):
        checks = _checks(_info([_backup(5 + 24 * i, **other) for i in range(4)]))
        assert checks["schedule"]["status"] == health.WARNING, other


async def test_auto_backup_is_read(hass: HomeAssistant) -> None:
    """Its sensors are found by their unique id, whatever they are called."""
    assert external_backups.auto_backup(hass) is None
    entry = MockConfigEntry(domain="auto_backup", options={"auto_purge": True})
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    ids = {
        key: registry.async_get_or_create(
            "sensor", "auto_backup", key, suggested_object_id=f"renamed_{key}", config_entry=entry
        ).entity_id
        for key in ("last-success", "last-failure", "monitored")
    }
    assert external_backups.auto_backup(hass) is None, "installed, but not running"
    entry.mock_state(hass, ConfigEntryState.LOADED)
    nothing = {"last": None, "failed": None, "error": None, "expiring": 0}
    assert external_backups.auto_backup(hass) == nothing

    hass.states.async_set(ids["last-success"], _ago(hours=2))
    hass.states.async_set(ids["last-failure"], _ago(hours=5), {"error": "busy"})
    hass.states.async_set(ids["monitored"], "7")
    works = {"last": _ago(hours=2), "failed": None, "error": None, "expiring": 7}
    assert external_backups.auto_backup(hass) == works, "a backup worked since the failure"

    hass.states.async_set(ids["last-failure"], _ago(hours=1), {"error": "x" * 999})
    report = external_backups.auto_backup(hass)
    assert report is not None
    assert report["failed"] == _ago(hours=1)
    assert report["error"] == "x" * external_backups.ERROR_LENGTH

    hass.config_entries.async_update_entry(entry, options={"auto_purge": False})
    hass.states.async_set(ids["last-success"], "unknown")
    report = external_backups.auto_backup(hass)
    assert report is not None
    assert (report["last"], report["expiring"]) == (None, 0), "it deletes only when asked"


def test_auto_backup_makes_them() -> None:
    """Named when its backups arrive in a rhythm; one backup is no schedule."""
    auto = {"last": _ago(hours=5), "failed": None, "error": None, "expiring": 0}
    daily = _info([_backup(5 + 24 * i) for i in range(4)])
    checks = _checks(daily, auto=auto)
    assert checks["schedule"]["status"] == health.OK
    assert checks["schedule"]["values"]["tool"] == "auto_backup"
    assert checks["last_attempt"]["status"] == health.OK
    assert checks["last_attempt"]["values"]["tool"] == "auto_backup"

    # started by hand once, or something else makes the regular ones
    assert _checks(_info([_backup(5)]), auto=auto)["schedule"]["status"] == health.WARNING
    other = _checks(daily, auto={**auto, "last": _ago(days=20)})
    assert "tool" not in other["schedule"]["values"]
    assert other["last_attempt"]["status"] == health.UNKNOWN
    # an app next to it keeps its own problem
    both = _checks(daily, [_tool(problem=True)], auto=auto)
    assert both["last_attempt"]["status"] == health.WARNING


def test_auto_backup_failed() -> None:
    """The failure and its reason are shown, also next to Home Assistant's schedule."""
    auto = {"last": _ago(days=2), "failed": _ago(hours=3), "error": "No space", "expiring": 0}
    own = {"last_attempted": _ago(hours=8), "last_completed": _ago(hours=8)}
    daily = [_backup(8 + 24 * i) for i in range(4)]
    for info in (_info(daily), _info(daily, recurrence="daily", **own)):
        check = _checks(info, auto=auto)["last_attempt"]
        assert check["status"] == health.WARNING
        assert check["values"]["error"] == "No space"
        assert check["values"]["failed"] is True
        # given up days ago
        old = _checks(info, auto={**auto, "last": _ago(days=30), "failed": _ago(days=9)})
        assert old["last_attempt"]["status"] != health.WARNING
    # a failure of Home Assistant's own schedule comes first
    broken = _info(daily, recurrence="daily", last_attempted=_ago(hours=8))
    assert _checks(broken, auto=auto)["last_attempt"]["status"] == health.ERROR


def test_two_tools_delete_backups() -> None:
    """Only a warning when both delete, and it can be hidden."""
    auto = {"last": _ago(hours=5), "failed": None, "error": None, "expiring": 3}
    info = _info([_backup(5 + 24 * i) for i in range(4)])
    assert "cleaners" not in _checks(info, auto=auto)
    assert "cleaners" not in _checks(info, auto={**auto, "expiring": 0}, rotation=True)
    checks = _checks(info, auto=auto, rotation=True)
    assert checks["cleaners"]["status"] == health.WARNING
    assert checks["cleaners"]["values"] == {"tool": "auto_backup", "count": 3}
    hidden: dict[str, str] = {}
    assert health.hide(list(checks.values()), "cleaners", hidden)
    # one backup more is the same situation
    more = _checks(info, auto={**auto, "expiring": 4}, rotation=True)
    assert not health.mark_hidden(list(more.values()), hidden)
    assert more["cleaners"]["hidden"] is True


@pytest.mark.parametrize(
    ("options", "warned"),
    [
        ({CONF_BACKUP_ROTATION: False}, False),
        ({CONF_BACKUP_ROTATION: True, CONF_NIGHTLY_THINNING: True}, True),
        # the rotation from 1.x that waits for a yes deletes nothing yet
        ({CONF_BACKUP_ROTATION: True}, False),
    ],
)
async def test_two_tools_in_the_health(
    hass: HomeAssistant, options: dict[str, Any], warned: bool
) -> None:
    """The health takes the rotation from the options and Auto Backup from its sensors."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    report = {"last": None, "failed": None, "error": None, "expiring": 2}
    kept = {k: v for k, v in coordinator.options.items() if k != CONF_NIGHTLY_THINNING}
    with (
        patch.object(coordinator, "options", {**kept, **options}),
        patch.object(health, "async_backup_info", AsyncMock(return_value=_info([]))),
        patch.object(external_backups, "auto_backup", return_value=report),
    ):
        checks = (await coordinator.health.async_health(force=True))["backups"]["checks"]
    assert ("cleaners" in {c["key"] for c in checks}) is warned


def test_next_to_home_assistants_schedule() -> None:
    """With the schedule on, a tool only adds its copy elsewhere."""
    info = _info([_backup(5, automatic=True)], recurrence="daily", last_attempted=_ago(hours=5))
    info["last_completed"] = _ago(hours=5)
    checks = _checks(info, [_tool(problem=True)])
    assert "tool" not in checks["schedule"]["values"]
    assert checks["last_attempt"]["status"] == health.OK
    assert checks["database_included"]["status"] == health.OK
    assert checks["offsite"]["values"]["tool"] == "google_drive_backup"
    # the newer copy counts
    info["backups"].append(_backup(1, agents={"hassio.nas": True}))
    assert "tool" not in _checks(info, [_tool()])["offsite"]["values"]


def test_encryption_without_a_schedule() -> None:
    """The settings of a schedule that is off say nothing; real copies do."""
    settings = {"agent_ids": ["hassio.nas"], "protected": {"hassio.nas": False}}
    unused = _checks(_info([_backup(5)], **settings))
    assert unused["encryption"]["status"] == health.UNKNOWN
    copy = {"hassio.local": False, "hassio.nas": False}
    real = _checks(_info([_backup(5, agents=copy)], **settings))
    assert real["encryption"]["status"] == health.WARNING
    assert real["encryption"]["values"]["agents"] == ["hassio.nas"]
    protected = _checks(_info([_backup(5, agents={"hassio.nas": True})], **settings))
    assert protected["encryption"]["status"] == health.OK
    # on: the settings count, as before
    on = _checks(_info([_backup(5)], recurrence="daily", **settings))
    assert on["encryption"]["status"] == health.WARNING


def test_an_old_failure_of_the_schedule() -> None:
    """The last automatic backup failed, then another tool took over."""
    failed = {"last_attempted": _ago(days=20), "last_completed": _ago(days=30)}
    assert _checks(_info([], **failed))["last_attempt"]["status"] == health.ERROR
    newer = _checks(_info([_backup(5)], **failed))
    assert newer["last_attempt"]["status"] == health.OK
    assert _checks(_info([], **failed), [_tool()])["last_attempt"]["status"] == health.OK
    # with the schedule on it is a failure
    on = _checks(_info([_backup(5)], recurrence="daily", **failed))
    assert on["last_attempt"]["status"] == health.ERROR


@pytest.mark.parametrize(
    ("name", "extra", "routine"),
    [
        ("Nightly", {}, True),
        ("Storage Manager 2026-12-25 10:00", {}, False),
        ("Mosquitto 6.4", {"supervisor.addon_update": "core_mosquitto"}, False),
        (None, None, True),
    ],
)
def test_backups_for_an_occasion(name: str | None, extra: Any, routine: bool) -> None:
    """Before an update or a cleanup here: no sign of a schedule."""
    backup = type("B", (), {"name": name, "extra_metadata": extra})()
    assert health._routine(backup) is routine


# ----------------------------------------------------------------------
# hiding a warning
# ----------------------------------------------------------------------


def test_a_hidden_warning_comes_back() -> None:
    """Hidden while it is about the same thing; never an error."""
    hidden: dict[str, str] = {}
    info = _info([_backup(5, agents={"hassio.nas": False})])
    checks = list(_checks(info).values())
    for key in ("schedule", "encryption"):
        assert health.hide(checks, key, hidden)
    assert not health.hide(checks, "newest", hidden)
    assert not health.hide(checks, "offsite", hidden)  # it is fine
    assert not health.hide(checks, "nonsense", hidden)
    assert health.mark_hidden(checks, hidden) is False
    assert health.summary(checks) == health.OK
    assert {c["key"] for c in checks if c.get("hidden")} == {"schedule", "encryption"}

    # another place without encryption
    info["backups"][0]["agents"] = {"hassio.nas": False, "x.cloud": False}
    checks = list(_checks(info).values())
    assert health.mark_hidden(checks, hidden) is True
    assert set(hidden) == {"schedule"}
    assert health.summary(checks) == health.WARNING

    # it went away: the next one is seen
    checks = list(_checks(info, [_tool()]).values())
    assert health.mark_hidden(checks, hidden) is True
    assert hidden == {}

    # "no copy elsewhere" is not "the copy is old", and nothing known changes nothing
    checks = list(_checks(_info([_backup(5)])).values())
    assert health.hide(checks, "offsite", hidden)
    assert (
        health.mark_hidden(
            health.backup_checks(None, disk_free=0, attestations={}, now=NOW), hidden
        )
        is False
    )
    old = list(_checks(_info([_backup(24 * 20, agents={"hassio.nas": True})])).values())
    assert health.mark_hidden(old, hidden) is True

    tested = [health._check("restore_test", health.WARNING, date="2026-01-01")]
    assert health.hide(tested, "restore_test", hidden)
    tested = [health._check("restore_test", health.WARNING, date="2026-02-01")]
    assert health.mark_hidden(tested, hidden) is True


async def test_hide_over_the_websocket(hass: HomeAssistant, hass_ws_client) -> None:
    """Kept across a restart, out of the summary, and shown again on request."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    client = await hass_ws_client(hass)
    recent = [_backup(0, date=dt_util.utcnow().isoformat())]
    with patch.object(health, "async_backup_info", AsyncMock(return_value=_info(recent))):
        await _ws(client, {"type": f"{DOMAIN}/health", "force": True})
        for key in ("schedule", "offsite"):
            msg = await _ws(client, {"type": f"{DOMAIN}/hide_check", "key": key, "hidden": True})
            assert msg["success"], msg
        backups = msg["result"]["backups"]
        assert backups["status"] == health.OK
        assert {c["key"] for c in backups["checks"] if c.get("hidden")} == {"schedule", "offsite"}
        saved = ManagerData.from_dict(coordinator.store.data.as_dict())
        assert saved.hidden_checks == {"schedule": "on", "offsite": "none"}

        msg = await _ws(
            client, {"type": f"{DOMAIN}/hide_check", "key": "schedule", "hidden": False}
        )
        assert msg["result"]["backups"]["status"] == health.WARNING
        # not one that is there now
        msg = await _ws(
            client, {"type": f"{DOMAIN}/hide_check", "key": "encryption", "hidden": True}
        )
        assert not msg["success"]
        with pytest.raises(HomeAssistantError):
            await coordinator.health.async_hide_check("newest", True)

        # the tool reports: the hidden warning is over, for good
        now = dt_util.utcnow().isoformat()
        hass.states.async_set(
            "sensor.backup_state",
            "backed_up",
            {"last_backup": now, "last_uploaded": now, "backups_in_google_drive": 1},
        )
        result = await coordinator.health.async_health(force=True)
        assert result["backups"]["status"] == health.OK
        assert not [c for c in result["backups"]["checks"] if c.get("hidden")]
        assert coordinator.store.data.hidden_checks == {}
        assert "google_drive_backup" in coordinator.store.data.external_backups


async def test_the_problem_sensor_knows_the_tool(hass: HomeAssistant) -> None:
    """No red alarm when the only backups are where the tool put them."""
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    info = _info([])
    assert coordinator.problems(10, 10**12, info) == ["backups"]
    local = dt_util.now().strftime("%Y-%m-%d %H:%M")
    hass.states.async_set(
        "sensor.samba_backup", "IDLE", {"last_backup": local, "backups_remote": "2"}
    )
    assert coordinator.problems(10, 10**12, info) == []


def test_the_place_a_tool_reports_is_listed_too() -> None:
    """Its copy stands beside those Home Assistant knows, and is never called outdated."""
    nas = _backup(24 * 40, agents={"hassio.nas": True})
    old = _tool(offsite=_ago(days=12))
    for recurrence, tools in (("never", [_tool()]), ("never", [_tool(), old]), ("daily", [old])):
        info = _info([_backup(4, agents={"cloud.x": True}), nas], recurrence=recurrence)
        offsite = _checks({**info, "agent_ids": ["cloud.x"]}, tools)["offsite"]
        assert offsite["status"] == health.OK, (recurrence, tools)
        assert "stale" not in offsite["values"]
        assert [p.get("tool") or p["agent"] for p in offsite["values"]["places"]] == [
            "cloud.x",
            "hassio.nas",
            *["google_drive_backup"] * len(tools),
        ]


def test_a_lost_app_from_before_a_tool_took_over() -> None:
    """The tool uploads and deletes its copy here: what is listed is old, and says nothing."""
    for age in (30, 24 * 5, 24 * 40):
        for failed in ([], ["zigbee"]):
            old = _backup(age, made_here=True, apps=["mqtt"], failed_apps=failed)
            tool = _tool()
            assert "parts" not in _checks(_info([old]), [tool], installed=["mqtt", "zigbee"])
    # the listed one is the tool's newest: made through Home Assistant, it counts
    same = _backup(5, made_here=True, apps=["mqtt"], failed_apps=["zigbee"])
    found = _checks(_info([same]), [_tool()], installed=["mqtt", "zigbee"])
    assert found["parts"]["status"] == health.WARNING


APP = "cebe7a76_hassio_google_drive_backup"


@pytest.mark.parametrize(
    ("options", "state", "found"),
    [
        ({"max_backups_in_ha": 4, "max_backups_in_google_drive": 4}, "started", True),
        ({}, "started", True),
        ({"ignore_other_backups": True}, "started", None),
        ({"ignore_other_snapshots": True}, "started", None),
        ({"ignore_other_backups": False}, "stopped", None),
        # 0 keeps every backup, unless they go after the upload
        ({"max_backups_in_ha": 0, "max_backups_in_google_drive": 0}, "started", None),
        (
            {
                "max_backups_in_ha": 0,
                "max_backups_in_google_drive": 0,
                "delete_after_upload": True,
            },
            "started",
            True,
        ),
        ({"max_backups_in_ha": 0}, "started", True),
        (None, "started", False),
    ],
)
async def test_google_drive_backup_that_counts_ours(
    hass: HomeAssistant, options: dict[str, Any] | None, state: str, found: bool | None
) -> None:
    """Its settings decide; when they cannot be read, that is said."""
    apps = [{"slug": "core_ssh", "state": "started"}, {"slug": APP, "state": state}]
    with (
        patch.object(external_backups.addons, "async_installed", AsyncMock(return_value=apps)),
        patch.object(external_backups.addons, "async_options", AsyncMock(return_value=options)),
    ):
        counted = await external_backups.async_counts_ours(hass)
    assert counted == (None if found is None else {"slug": APP, "read": found})


async def test_no_google_drive_backup_here(hass: HomeAssistant) -> None:
    """Without the Supervisor, or with other apps only."""
    assert await external_backups.async_counts_ours(hass) is None
    apps = [{"slug": "core_samba", "state": "started"}]
    with patch.object(external_backups.addons, "async_installed", AsyncMock(return_value=apps)):
        assert await external_backups.async_counts_ours(hass) is None


async def test_the_apps_could_not_be_read(hass: HomeAssistant) -> None:
    """A Supervisor that does not answer is no proof that the app is not there."""
    with (
        patch.object(external_backups.addons, "async_installed", AsyncMock(return_value=None)),
        patch.object(external_backups, "is_hassio", return_value=True),
    ):
        counted = await external_backups.async_counts_ours(hass)
    assert counted == {"slug": None, "read": False}
