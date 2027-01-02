"""What the store keeps, migrates and drops."""

from __future__ import annotations

from dataclasses import fields
from datetime import timedelta
from pathlib import Path
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.storage_manager.const import (
    DOMAIN,
    HISTORY_MAX,
    PACKAGE_FILE,
    STORAGE_KEY,
)
from custom_components.storage_manager.store import (
    ANALYSIS_KEY,
    SAVE_DELAY,
    ManagerData,
    ManagerStore,
)

from .conftest import setup_entry
from .helpers import _ws, full_disk


def test_every_field_is_saved() -> None:
    """A field missing in as_dict works until the next restart and is lost then."""
    unsaved = {f.name for f in fields(ManagerData)} - set(ManagerData().as_dict())
    assert unsaved == {"unreadable"}  # says how loading went


@pytest.mark.parametrize("samples", [False, True])
def test_a_notice_does_not_run_on_while_nobody_sees_it(samples: bool) -> None:
    """Three hours of it were over; two days off do not use up the rest."""
    hour, now = 3600.0, 1_800_000_000.0
    stopped = now - 48 * hour
    noticed = stopped - 3 * hour
    # 2.2.0b3 wrote no time: the last sample of the disk says it
    last = {"samples": [[stopped, 1, 2]]} if samples else {"saved_at": stopped}
    data = ManagerData.from_dict(
        {
            **last,
            "keep_watch": {"seen": {"a": [400, "area:x"]}, "pending": {"a": noticed}, "let": []},
            "rule_watch": {"seen": {}, "pending": {"b": noticed}},
        }
    )
    data.pass_over_absence(now)
    assert data.keep_watch["pending"] == {"a": now - 3 * hour}
    assert (data.rule_watch or {})["pending"] == {"b": now - 3 * hour}
    # a clock set back is left to the runs, and without any time nothing is known
    data.pass_over_absence(stopped - hour)
    ManagerData().pass_over_absence(now)
    assert data.keep_watch["pending"] == {"a": now - 3 * hour}


pytestmark = pytest.mark.usefixtures("prepared_hass")


async def test_the_stop_of_home_assistant_is_written(hass: HomeAssistant, hass_storage) -> None:
    """A notice goes on from there at the next start."""
    begun = time.time()
    entry = await setup_entry(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    await entry.runtime_data.store.async_save()
    hass_storage["storage_manager.data"]["data"]["saved_at"] = 0
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
    await hass.async_block_till_done()
    assert hass_storage["storage_manager.data"]["data"]["saved_at"] >= begun


async def test_a_start_after_days_off_leaves_the_notice_its_time(
    hass: HomeAssistant, hass_storage
) -> None:
    """The first look after the start would let the longer history go."""
    now, day = time.time(), 86400
    hass_storage["storage_manager.data"] = {
        "version": 1,
        "key": "storage_manager.data",
        "data": {
            "saved_at": now - 5 * day,
            "standard_days": 10,
            "keep_watch": {
                "seen": {"sensor.a": [400, "area:x"]},
                "pending": {"sensor.a": now - 5 * day - 3600},
                "let": [],
            },
        },
    }
    c = (await setup_entry(hass)).runtime_data
    c.keep_longer.check()
    assert c.rules.held() == {"sensor.a": 400}
    assert c.keep_longer.lapsed()[0]["until"] > now + 22 * 3600


PACKAGES_YAML = "homeassistant:\n  packages: !include_dir_named packages\n"


def _write_config(hass: HomeAssistant, text: str) -> Path:
    path = Path(hass.config.config_dir) / "configuration.yaml"
    path.write_text(text, encoding="utf-8")
    return path


async def test_migrates_store_from_01(hass: HomeAssistant, hass_storage) -> None:
    """0.1.x stored only excluded_written; it becomes the written block."""
    hass_storage["storage_manager.data"] = {
        "version": 1,
        "key": "storage_manager.data",
        "data": {"excluded": ["sensor.a"], "excluded_written": ["sensor.a"]},
    }
    _write_config(hass, PACKAGES_YAML)
    (Path(hass.config.config_dir) / "packages").mkdir()
    (Path(hass.config.config_dir) / "packages" / PACKAGE_FILE).write_text(
        "recorder:\n  exclude:\n    entities:\n      - sensor.a\n"
    )
    entry = await setup_entry(hass)
    data = entry.runtime_data.store.data
    assert data.package_written == {"exclude": {"entities": ["sensor.a"]}}
    assert entry.runtime_data.recorder_settings.status()["restart_required"] is False


def test_backups_before_changes_in_a_1x_store_are_kept_by_rotation() -> None:
    """1.x wrote the backup only into the history: it is read from there once.

    Before, after the update the rotation could delete the backup an Undo of
    a change from the days before needs.
    """
    loaded = ManagerData.from_dict(
        {
            "history": [
                {
                    "time": "2026-12-10T08:00:00+00:00",
                    "action": "cleanup",
                    "details": {"backup": "Storage Manager 1"},
                },
                {"time": "2026-12-11T08:00:00+00:00", "action": "cleanup", "details": "odd"},
                "odd",
            ]
        }
    )
    assert loaded.change_backups == {"Storage Manager 1": 1796889600.0}
    # an entry pushed out of the history, but with its Undo file still kept
    older = ManagerData.from_dict(
        {
            "history": [],
            "undo_meta": {
                "1-a": {
                    "time": "2026-12-09T08:00:00+00:00",
                    "action": "cleanup",
                    "details": {"backup": "Storage Manager 0"},
                }
            },
        }
    )
    assert "Storage Manager 0" in older.change_backups
    # a 2.0 store says itself: nothing is added from the history
    assert (
        ManagerData.from_dict({"history": loaded.history, "change_backups": {}}).change_backups
        == {}
    )


def test_store_keeps_the_announced_problems() -> None:
    """Announced problems and their cool-down survive a save; an old list means still there."""
    data = ManagerData.from_dict(
        {"notified": {"low_space": None, "backups": 1700000000, "x": "bad"}}
    )
    assert data.notified == {"low_space": None, "backups": 1700000000.0, "x": None}
    again = ManagerData.from_dict(data.as_dict())
    assert again.notified == data.notified
    assert ManagerData.from_dict({"notified": ["backups"]}).notified == {"backups": None}
    assert ManagerData.from_dict({"notified": 3}).notified == {}


def test_store_keeps_only_valid_rules() -> None:
    """Unknown kinds or values from an old or edited store are dropped."""
    data = ManagerData.from_dict(
        {"kind_rules": {"power": "7", "bogus": "1", "time": "never", "gps": "off"}}
    )
    assert data.kind_rules == {"power": "7", "gps": "off"}
    assert data.as_dict()["kind_rules"] == {"power": "7", "gps": "off"}


def test_store_auto_fields() -> None:
    """Automatic rules survive a restart; broken entries are dropped."""
    data = ManagerData.from_dict(
        {
            "kind_auto": {"power": "2026-11-14T10:00:00+00:00", "gps": "never", "bogus": "x"},
            "auto_applied": ["sensor.b", "sensor.a", "sensor.a"],
        }
    )
    assert data.kind_auto == {"power": "2026-11-14T10:00:00+00:00"}
    assert data.auto_applied == ["sensor.a", "sensor.b"]
    assert data.as_dict()["kind_auto"] == data.kind_auto


def test_store_outside_folders() -> None:
    """Folders of outside programs survive a restart; a damaged time starts afresh."""
    stored = {"/share/node-red": 5, "/config/appdaemon": None, "/x": "soon"}
    data = ManagerData.from_dict({"outside_folders": stored})
    assert data.outside_folders == {
        "/share/node-red": 5.0,
        "/config/appdaemon": None,
        "/x": None,
    }
    assert ManagerData.from_dict(data.as_dict()).outside_folders == data.outside_folders
    assert ManagerData.from_dict({"outside_folders": [1]}).outside_folders == {}


def test_store_writer_fields() -> None:
    """Baselines survive a restart; malformed rows are dropped."""
    data = ManagerData.from_dict(
        {
            "rate_baselines": {"sensor.a": [1, 2, 3], "sensor.b": [1], "sensor.c": "x"},
            "baselines_at": 5,
            "heavy_writers": [{"entity_id": "sensor.a", "per_day": 1, "before": None}],
        }
    )
    assert data.rate_baselines == {"sensor.a": [1.0, 2.0, 3.0]}
    assert data.baselines_at == 5.0
    assert data.as_dict()["heavy_writers"][0]["entity_id"] == "sensor.a"


def test_every_logged_action_has_a_label_in_every_language() -> None:
    """The activity names each entry: an action without a label shows its raw key."""
    from pathlib import Path
    import re

    root = Path(__file__).parent.parent
    source = "\n".join(
        p.read_text() for p in (root / "custom_components/storage_manager").glob("*.py")
    )
    actions = set(re.findall(r'\.log\(\s*"([a-z_]+)"', source))
    actions |= set(re.findall(r'log_action(?:: str)?\s*=\s*"([a-z_]+)"', source))
    actions |= set(re.findall(r'^ACTION = "([a-z_]+)"', source, re.M))
    assert {"cleanup", "event_retention", "retention_run", "statistic_moved"} <= actions
    panel = root / "frontend/src"
    texts = [(panel / "i18n.js").read_text()] + [
        p.read_text() for p in sorted((panel / "lang").glob("*.js"))
    ]
    for action in sorted(actions):
        for text in texts:
            # i18n.js holds two dictionaries (de, en): both need the label
            need = 2 if "export const en" in text or text is texts[0] else 1
            assert len(re.findall(rf"^  action_{action}: ", text, re.M)) >= need, action


async def test_activity_keeps_entries_undo_can_still_revert(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """An entry with a living Undo file stays listed after newer ones pushed it out."""
    coordinator = (await setup_entry(hass)).runtime_data
    store = coordinator.store
    store.log("cleanup", 1, {"undo": {"id": "old-undo"}})
    for n in range(HISTORY_MAX + 5):
        store.log("statistics_on", 0, {"n": n})
    assert all(e["action"] == "statistics_on" for e in store.data.history)
    assert len(store.recent(20, [])) == 20
    kept = store.recent(20, ["old-undo", "gone"])
    assert len(kept) == 21
    assert kept[-1]["details"]["undo"]["id"] == "old-undo"
    assert len(store.recent(None, ["old-undo"])) == HISTORY_MAX + 1

    client = await hass_ws_client(hass)
    with patch.object(
        coordinator.undo_files, "async_available", AsyncMock(return_value=["old-undo"])
    ):
        full = await _ws(client, {"type": f"{DOMAIN}/history"})
        overview = await _ws(client, {"type": f"{DOMAIN}/overview"})
    assert len(full["result"]["history"]) == HISTORY_MAX + 1
    assert full["result"]["undo_available"] == ["old-undo"]
    assert len(overview["result"]["history"]) == 51


def test_the_activity_shows_an_entry_once_after_a_restart() -> None:
    """After loading, history and undo_meta hold separate copies of one entry: shown once."""
    entry = {
        "time": dt_util.utcnow().isoformat(),
        "action": "cleanup",
        "freed_bytes": 1,
        "details": {"undo": {"id": "u1"}},
    }
    data = ManagerData.from_dict({"history": [dict(entry)], "undo_meta": {"u1": dict(entry)}})
    store = SimpleNamespace(data=data)
    assert len(ManagerStore.recent(store, 20, ["u1"])) == 1  # type: ignore[arg-type]


async def test_the_way_back_of_a_change_is_on_disk_at_once(
    hass: HomeAssistant, hass_storage
) -> None:
    """The entry with an Undo file is written without the ten-second delay: the
    running note is already cleared, a crash then would hide the Undo."""
    from homeassistant.util import dt as util

    store = ManagerStore(hass)
    await store.async_load()
    store.log("cleanup", 10, {"undo": {"id": "u1"}})
    # the caller's usual delayed save must not push the write back ten seconds
    store.schedule_save()
    async_fire_time_changed(hass, util.utcnow())
    await hass.async_block_till_done()
    saved = hass_storage[STORAGE_KEY]["data"]
    assert "u1" in saved["undo_meta"]


async def test_a_closed_store_writes_nothing(hass: HomeAssistant, hass_storage) -> None:
    """After the unload a late change of the old instance must not overwrite
    what the instance after a reload saved."""
    old = ManagerStore(hass)
    await old.async_load()
    await old.async_close()
    new = ManagerStore(hass)
    await new.async_load()
    new.data.retention = {"sensor.a": "1"}
    await new.async_save()
    old.log("statistics_on", 0, {"undo": {"id": "late"}})
    old.schedule_save()
    await old.async_save()
    await hass.async_block_till_done()
    assert hass_storage[STORAGE_KEY]["data"]["retention"] == {"sensor.a": "1"}


def test_a_hand_edited_store_with_wrong_list_items_loads() -> None:
    """Samples or history entries of the wrong type are left out, not a failed setup."""
    data = ManagerData.from_dict(
        {
            "samples": [[1, 2, 3], 5, "x"],
            "history": [{"action": "cleanup"}, "text", 3],
            "db_samples": [[1, 2, 3], None],
        }
    )
    assert data.samples == [[1, 2, 3]]
    assert data.history == [{"action": "cleanup"}]
    assert data.db_samples == [[1, 2, 3]]
    assert ManagerData.from_dict({"samples": 7, "history": "x"}).history == []
    # a text where a list belongs is no list of characters (written into the package file)
    odd = ManagerData.from_dict(
        {
            "excluded": "sensor.a",
            "excluded_written": "sensor.a",
            "filters": {"entity_globs": "sensor.*"},
            "migrated_from": 3,
            "auto_applied": "sensor.a",
            "stats_off": 5,
            "freed_total": "lots",
            "baselines_at": "x",
            "renamed": [["a", "b", "when"]],
            "rate_baselines": {"sensor.a": ["x", 1, 2]},
        }
    )
    assert odd.excluded == [] and odd.stats_off == []
    assert odd.excluded_written == [] and odd.auto_applied == []
    assert odd.filters == {"entity_globs": []} and odd.migrated_from == []
    assert odd.freed_total == 0 and odd.baselines_at == 0
    assert odd.renamed == [] and odd.rate_baselines == {}


async def test_closing_takes_no_write_scheduled_during_the_flush(
    hass: HomeAssistant, hass_storage
) -> None:
    """Closed before the flush awaits: a change scheduled meanwhile is not written
    ten seconds later over what the next instance saved."""
    old = ManagerStore(hass)
    await old.async_load()
    real = old._store.async_save

    async def slow(data):
        old.data.retention = {"sensor.late": "1"}
        old.schedule_save()  # a refresh or a rename event while the flush writes
        await real(data)

    with (
        patch.object(old._store, "async_save", slow),
        patch.object(old._store, "async_delay_save") as delayed,
    ):
        await old.async_close()
    delayed.assert_not_called()  # nothing left to write later
    await old.async_flush()  # closed: writes nothing
    assert hass_storage[STORAGE_KEY]["data"]["retention"] == {}


def test_going_back_to_2_0_cuts_no_statistic_kept_forever() -> None:
    """2.0 knows no "forever", but follows confirmed limits: it finds none then."""
    data = ManagerData.from_dict({"stats_keep_months": 12, "stats_limits_applied": [12, None]})
    assert data.as_dict()["stats_limits_applied"] == [12, None]
    data.stats_waiting = ["sensor.meter"]  # waits for a yes: 2.0 would not wait
    assert data.as_dict()["stats_limits_applied"] is None
    data.stats_waiting = []
    data.stats_forever = ["sensor.meter"]
    stored = data.as_dict()
    assert stored["stats_limits_applied"] is None
    assert ManagerData.from_dict(stored).stats_limits_applied == [12, None]
    # written by 2.0 in between: what it says holds
    del stored["stats_limits_confirmed"]
    assert ManagerData.from_dict(stored).stats_limits_applied is None


def test_what_waits_and_was_tried_survives_a_restart() -> None:
    """Statistics that wait for a yes, and the time of a small backup nobody found."""
    data = ManagerData.from_dict(
        {
            "stats_waiting": ["sensor.b", "sensor.a"],
            "small_backups": {"tried": "2026-12-25T10:00:00+00:00"},
        }
    )
    again = ManagerData.from_dict(data.as_dict())
    assert again.stats_waiting == ["sensor.a", "sensor.b"]
    assert again.small_backups["tried"] == "2026-12-25T10:00:00+00:00"


async def test_a_full_disk_stops_no_save(hass: HomeAssistant, caplog) -> None:
    """Home Assistant 2027.1 raises what it only logged before: said, tried again, not raised."""
    store = ManagerStore(hass)
    await store.async_load()
    store.analysis_changed()
    with full_disk() as failed:
        assert await store.async_save() is False
        assert await store.async_flush() is False
        # the entry with an Undo is written by a task of its own: nobody catches there
        store.log("cleanup", 10, {"undo": {"id": "u1"}})
        await hass.async_block_till_done()
        await store.async_mark_running("cleanup", {})
        await store.async_clear_running()
        with pytest.raises(HomeAssistantError, match="not_saved"):
            await store.async_save_or_stop()
        with pytest.raises(HomeAssistantError, match="not_saved"):
            await store.async_mark_running("cleanup", {}, or_stop=True)
    assert set(failed) == {STORAGE_KEY, ANALYSIS_KEY}
    assert "No space left on device" in caplog.text
    # what did not start leaves no note, and the analysis still waits for its file
    assert store.data.running is None and store._analysis_dirty


async def test_what_a_full_disk_refused_is_written_later(hass: HomeAssistant, hass_storage) -> None:
    """There is room again: written without another change."""
    store = ManagerStore(hass)
    await store.async_load()
    store.data.retention = {"sensor.a": "1"}
    with full_disk():
        await store.async_save()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=SAVE_DELAY + 1))
    await hass.async_block_till_done()
    assert hass_storage[STORAGE_KEY]["data"]["retention"] == {"sensor.a": "1"}


@pytest.mark.parametrize("after", [0, 1])
async def test_a_run_nobody_watches_goes_on_with_a_full_disk(
    hass: HomeAssistant, after: int
) -> None:
    """Full from the start, or only at the end: the nightly run deletes, and is logged as done."""
    store = ManagerStore(hass)
    await store.async_load()
    ran, logged = [], []
    with full_disk(after) as failed:
        async with store.async_scheduled("retention", {}, logged.append):
            ran.append(1)
    assert failed and ran == [1] and logged == [{}] and store.data.running is None


async def test_a_full_disk_does_not_keep_the_entry_loaded(hass: HomeAssistant) -> None:
    """Every file is written at the unload: none of them may stop it, nor the next start."""
    entry = await setup_entry(hass)
    folders = entry.runtime_data.folders
    await folders._async_load()
    with full_disk() as failed:
        assert await hass.config_entries.async_unload(entry.entry_id)
    assert len(set(failed)) == 4
    assert await hass.config_entries.async_setup(entry.entry_id)
