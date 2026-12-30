"""Programs outside Home Assistant that use entities: AppDaemon, Node-RED, settings of apps."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.core import HomeAssistant
import pytest

from custom_components.storage_manager import addons, group_rules, outside_usage, usage
from custom_components.storage_manager.const import DOMAIN
from custom_components.storage_manager.store import ManagerData

from .conftest import setup_entry

WANTED = {"sensor.lux", "sensor.temp", "sensor.power", "sensor.other", "light.desk"}


@pytest.fixture(autouse=True)
def no_real_folders(tmp_path: Path) -> Any:
    """The folders outside the config folder are the test's own."""
    with (
        patch.object(outside_usage, "SHARE", str(tmp_path / "share")),
        patch.object(outside_usage, "APP_CONFIGS", str(tmp_path / "addon_configs")),
    ):
        yield


def _write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _reads(out: outside_usage.Outside) -> dict[str, dict[str, str]]:
    """Entity -> {place: how it is read}."""
    return {e: {r["where"]: r["reads"] for r in refs} for e, refs in out.refs.items()}


def _scan(root: Path, files: dict[str, str]) -> tuple[dict[str, dict[str, str]], set[str]]:
    _write(root, files)
    out, read = outside_usage.scan_folders(str(root / "config"), WANTED)
    return _reads(out), read


def _flows(root: Path, nodes: Any) -> dict[str, dict[str, str]]:
    found, read = _scan(root, {"config/node-red/flows.json": json.dumps(nodes)})
    assert read == {"nodered"}
    return found


# ------------------------------------------------------------- AppDaemon


def test_appdaemon_history_through_settings(tmp_path: Path) -> None:
    """The entity stands in apps.yaml, the history call in the module it names."""
    found, read = _scan(
        tmp_path,
        {
            "config/appdaemon/apps/light.py": (
                "class Light:\n    def go(self):\n"
                "        self.get_history(entity_id=self.args['sensor'], days=7)\n"
            ),
            "config/appdaemon/apps/desk.py": "self.turn_on('light.desk')\n",
            "config/appdaemon/apps/apps.yaml": (
                "light:\n  module: light\n  sensor: sensor.lux\n"
                "# sensor.other is not used any more\n"
                "desk:\n  module: desk\n  sensor: sensor.temp\n"
            ),
        },
    )
    assert read == {"appdaemon"}
    assert found["sensor.lux"] == {"appdaemon/apps/apps.yaml": "history"}
    assert found["sensor.temp"] == {"appdaemon/apps/apps.yaml": "value"}
    assert found["light.desk"] == {"appdaemon/apps/desk.py": "value"}
    assert "sensor.other" not in found


def test_appdaemon_history_in_an_imported_module(tmp_path: Path) -> None:
    """An app whose history call stands in a module it imports reads history too."""
    found, _ = _scan(
        tmp_path,
        {
            "config/appdaemon/apps/tools/__init__.py": "def past(a, e): return a.get_history(e)\n",
            "config/appdaemon/apps/middle.py": "from tools import past\n",
            "config/appdaemon/apps/app.py": "import middle\nX = 'sensor.power'\n",
            "config/appdaemon/apps/stats.py": (
                "Y = 'sensor.temp'\nstatistics_during_period(hass, start)\n"
            ),
            # a block without a known module: the strongest call anywhere counts
            "config/appdaemon/apps/a.yaml": "x:\n  module: gone\n  s: sensor.other\n",
        },
    )
    assert found["sensor.power"] == {"appdaemon/apps/app.py": "history"}
    assert found["sensor.temp"] == {"appdaemon/apps/stats.py": "statistics"}
    assert found["sensor.other"] == {"appdaemon/apps/a.yaml": "history"}


def test_other_code(tmp_path: Path) -> None:
    """pyscript, NetDaemon and settings files; generated lists and passwords are skipped."""
    found, read = _scan(
        tmp_path,
        {
            "config/pyscript/a.py": "x = sensor.lux\n",
            "config/netdaemon5/App.cs": (
                'http.Get("api/history/period?filter_entity_id=sensor.power");\n'
            ),
            "config/netdaemon5/HomeAssistantGenerated.cs": '"sensor.other"\n',
            "config/pyscript/secrets.yaml": "a: sensor.other\n",
            "config/appdaemon_old/a.py": "get_history('sensor.other')\n",
            "share/emhass/config.json": '{"sensor_power": "sensor.temp"}',
        },
    )
    assert found == {
        "sensor.lux": {"pyscript/a.py": "value"},
        "sensor.power": {"netdaemon5/App.cs": "history"},
        "sensor.temp": {"emhass/config.json": "settings"},
    }
    # NetDaemon mostly names entities through generated classes: never read completely
    assert read == {"emhass"}


def test_limits(tmp_path: Path) -> None:
    """A folder that is not read completely does not count as read."""
    files = {
        "config/appdaemon/a.py": "'sensor.lux'\n",
        "config/appdaemon/b.py": "'sensor.temp'\n",
    }
    _, read = _scan(tmp_path, files)
    assert read == {"appdaemon"}
    with patch.object(outside_usage, "MAX_FILES", 1):
        found, read = _scan(tmp_path, files)
    assert set(found) == {"sensor.lux"} and read == set()
    with patch.object(outside_usage, "MAX_BYTES", 13):
        found, read = _scan(tmp_path, files)
        out, _ = outside_usage.scan_folders(str(tmp_path / "config"), WANTED)
    assert set(found) == {"sensor.lux"} and read == set()
    assert out.unseen == ["AppDaemon"] and out.unknown is False


async def test_unreadable_files_make_the_use_unknown(hass: HomeAssistant, tmp_path: Path) -> None:
    """A history protected yesterday must not be cut because its file refuses to be read today."""
    hass.config.config_dir = str(tmp_path / "config")
    _write(tmp_path, {"config/appdaemon/a.py": "get_history('sensor.lux')\n"})
    assert (await outside_usage.async_collect(hass, WANTED)).unknown is False
    with patch("builtins.open", side_effect=PermissionError("no")):
        assert (await outside_usage.async_collect(hass, WANTED)).unknown is True
    # a folder that refuses, such as a share that does not answer
    with patch.object(outside_usage.os, "scandir", side_effect=OSError("stale")):
        assert (await outside_usage.async_collect(hass, WANTED)).unknown is True
    # deleted while it was read: gone, not refused
    with patch("builtins.open", side_effect=FileNotFoundError("gone")):
        assert (await outside_usage.async_collect(hass, WANTED)).unknown is False


async def test_too_large_is_named_without_a_supervisor(hass: HomeAssistant, tmp_path: Path) -> None:
    """Files left out for their size are said, also where there is no Supervisor."""
    hass.config.config_dir = str(tmp_path / "config")
    _write(tmp_path, {"config/appdaemon/a.py": "get_history('sensor.lux')\n"})
    _write(tmp_path, {"config/netdaemon5/a.cs": "x\n"})
    with patch.object(outside_usage, "MAX_BYTES", 5):
        found = await usage.async_collect(hass, WANTED)
    assert found["sensor.lux"].unseen == ["AppDaemon", "NetDaemon"]


def test_appdaemon_app_calls_another_app(tmp_path: Path) -> None:
    """get_app and dependencies: the caller reads what the app it calls reads."""
    found, _ = _scan(
        tmp_path,
        {
            "config/appdaemon/reader.py": "def past(self, e): return self.get_history(e)\n",
            "config/appdaemon/caller.py": (
                "X = 'sensor.lux'\nself.get_app('hist').past(X)\nself.get_app('desk')\n"
            ),
            "config/appdaemon/open.py": "Y = 'sensor.other'\nself.get_app(self.args['app'])\n",
            "config/appdaemon/plain.py": "Z = 'light.desk'\n",
            "config/appdaemon/apps.yaml": (
                "hist:\n  module: reader\n"
                "desk:\n  module: plain\n"
                "one:\n  module: caller\n  s: sensor.temp\n"
                "two:\n  module: plain\n  dependencies: hist\n  s: sensor.power\n"
            ),
        },
    )
    assert found["sensor.lux"] == {"appdaemon/caller.py": "history"}
    assert found["sensor.other"] == {"appdaemon/open.py": "history"}
    assert found["sensor.temp"] == {"appdaemon/apps.yaml": "history"}
    assert found["sensor.power"] == {"appdaemon/apps.yaml": "history"}
    assert found["light.desk"] == {"appdaemon/plain.py": "value"}


def test_places_are_limited_but_not_how_it_is_read() -> None:
    """The list of places ends, the strongest use does not get lost."""
    out = outside_usage.Outside()
    for number in range(outside_usage.REFS_MAX):
        out.add({"sensor.lux"}, "AppDaemon", f"{number}.py", "value")
    out.add({"sensor.lux"}, "AppDaemon", "last.py", "history")
    assert len(out.refs["sensor.lux"]) == outside_usage.REFS_MAX
    assert "history" in {r["reads"] for r in out.refs["sensor.lux"]}


def test_check_folders_edges() -> None:
    """A read that failed proves nothing gone; a clock set back starts the day afresh."""
    state: dict[str, float | None] = {"/a": None}
    outside_usage.check_folders(state, outside_usage.Outside(unknown=True), 100)
    assert state == {"/a": None}
    state = {"/a": 500.0}
    out = outside_usage.Outside()
    outside_usage.check_folders(state, out, 100)
    assert state == {"/a": 100} and out.unknown is True


# -------------------------------------------------------------- Node-RED


def test_node_red_history_node(tmp_path: Path) -> None:
    """The history node reads its own entity; the others of the tab only give their value."""
    found = _flows(
        tmp_path,
        [
            {"id": "t1", "type": "tab", "label": "Heating"},
            {"id": "a", "type": "api-get-history", "z": "t1", "entityId": "sensor.temp"},
            {
                "id": "b",
                "type": "server-state-changed",
                "z": "t1",
                "entities": {"entity": ["sensor.lux"]},
            },
            {"id": "c", "type": "function", "z": "t1", "func": "x\nsensor.power"},
        ],
    )
    assert found == {
        "sensor.temp": {"Heating": "history"},
        "sensor.lux": {"Heating": "value"},
        "sensor.power": {"Heating": "value"},
    }


def test_node_red_patterns(tmp_path: Path) -> None:
    """A history node that picks by pattern, also as old versions wrote it."""
    found = _flows(
        tmp_path,
        [
            {
                "type": "api-get-history",
                "z": "t",
                "entityIdType": "regex",
                "entityId": r"^sensor\.l",
            },
            {"type": "api-get-history", "z": "t", "entityidtype": "includes", "entityid": "pow"},
        ],
    )
    assert set(found) == {"sensor.lux", "sensor.power"}
    # a pattern that cannot be read may pick anything the tab names
    found = _flows(
        tmp_path,
        [
            {"type": "api-get-history", "z": "t", "entityIdType": "regex", "entityId": "("},
            {"type": "inject", "z": "t", "payload": "sensor.temp"},
        ],
    )
    assert found["sensor.temp"] == {"node-red/flows.json": "history"}


def test_node_red_entity_from_the_message(tmp_path: Path) -> None:
    """A history node without an entity of its own: its tab counts, through subflows too."""
    nodes = [
        {"id": "t1", "type": "tab", "label": "One"},
        {"id": "t2", "type": "tab", "label": "Two"},
        {"id": "s1", "type": "subflow", "name": "Past"},
        {"id": "s2", "type": "subflow", "name": "Outer"},
        {"type": "http request", "z": "s1", "url": "http://ha/api/history/period"},
        {"type": "subflow:s1", "z": "s2"},
        {"type": "subflow:s2", "z": "t1"},
        # subflows that use each other must not loop
        {"type": "subflow:s2", "z": "s1"},
        {"type": "inject", "z": "t1", "payload": "sensor.lux"},
        {"type": "inject", "z": "t2", "payload": "sensor.temp"},
    ]
    found = _flows(tmp_path, nodes)
    assert found == {"sensor.lux": {"One": "history"}, "sensor.temp": {"Two": "value"}}
    # nothing to follow: every entity of the file counts
    found = _flows(tmp_path, {"flows": [*nodes[1:2], {**nodes[4], "z": "gone"}, nodes[9]]})
    assert found == {"sensor.temp": {"Two": "history"}}


def test_node_red_link_nodes(tmp_path: Path) -> None:
    """The entity comes over a link from another tab, while the own tab names a different one."""
    nodes = [
        {"type": "inject", "z": "a", "payload": "sensor.lux"},
        {"id": "o", "type": "link out", "z": "a", "links": ["i", "gone"]},
        {"id": "i", "type": "link in", "z": "b", "links": ["o"]},
        {"type": "api-get-history", "z": "b", "entityId": ""},
        {"type": "inject", "z": "b", "payload": "sensor.temp"},
        {"type": "inject", "z": "c", "payload": "sensor.power"},
    ]
    found = _flows(tmp_path, nodes)
    place = "node-red/flows.json"
    assert {e: r[place] for e, r in found.items()} == {
        "sensor.lux": "history",
        "sensor.temp": "history",
        "sensor.power": "value",
    }
    # a call whose target the message names may go to any tab
    found = _flows(tmp_path, [*nodes, {"type": "link call", "z": "c", "linkType": "dynamic"}])
    assert found["sensor.power"] == {place: "history"}


def test_node_red_damaged_or_other_files(tmp_path: Path) -> None:
    """A file being written is judged as text; JSON without flows proves nothing."""
    found, read = _scan(
        tmp_path, {"config/node-red/flows.json": '[{"type":"api-get-history","e":"sensor.lux"'}
    )
    assert found == {"sensor.lux": {"node-red/flows.json": "history"}} and read == {"nodered"}
    found, read = _scan(
        tmp_path,
        {
            "config/node-red/flows.json": '{"nodes": {"name": "sensor.lux"}}',
            "config/node-red/flows_cred.json": '["sensor.temp"]',
        },
    )
    assert found == {} and read == set()


# ------------------------------------------------------ settings of apps


def _supervisor(options: dict[str, Any], **states: str) -> MagicMock:
    client = MagicMock()
    client.addons.list = AsyncMock(
        return_value=[
            SimpleNamespace(slug=s, name=s.split("_")[-1].title(), state=states.get(s, "started"))
            for s in options
        ]
    )

    async def info(slug: str) -> Any:
        if isinstance(options[slug], Exception):
            raise options[slug]
        return SimpleNamespace(options=options[slug])

    client.addons.addon_info = AsyncMock(side_effect=info)
    return client


def _hassio(client: MagicMock) -> Any:
    class _Both:
        def __enter__(self) -> None:
            self.patches = [
                patch.object(addons, "is_hassio", return_value=True),
                patch.object(outside_usage, "is_hassio", return_value=True),
                patch("homeassistant.components.hassio.get_supervisor_client", return_value=client),
            ]
            for item in self.patches:
                item.start()

        def __exit__(self, *_: object) -> None:
            for item in self.patches:
                item.stop()

    return _Both()


async def test_app_settings_and_unseen_apps(hass: HomeAssistant, tmp_path: Path) -> None:
    """Entities in the settings of an app are protected; apps nobody can look into are named."""
    hass.config.config_dir = str(tmp_path / "config")
    client = _supervisor(
        {
            "x_solar": {"grid": ["sensor.power"], "token": "my.secret", "n": 3},
            "a0d7b954_nodered": {"theme": "dark"},
            "a0d7b954_appdaemon": {},
            "x_broken": RuntimeError("password=hunter2"),
            "x_netdaemon": {},
        },
        x_netdaemon="stopped",
    )
    _write(tmp_path, {"config/appdaemon/apps/a.py": "pass\n"})
    with _hassio(client):
        out = await outside_usage.async_collect(hass, WANTED)
    assert out.refs == {"sensor.power": [{"app": "Solar", "where": "", "reads": "settings"}]}
    # AppDaemon's files are in the config folder, NetDaemon is stopped
    assert out.unseen == ["Broken", "Nodered"]
    assert out.unknown is False


async def test_app_settings_keep_no_secrets(
    hass: HomeAssistant, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Settings hold passwords: nothing but known entity ids is kept or logged."""
    caplog.set_level(logging.DEBUG)
    hass.config.config_dir = str(tmp_path)
    client = _supervisor(
        {
            "x_solar": {"grid": "sensor.power", "password": "hunter.two"},
            "x_broken": RuntimeError("password=hunter2"),
        }
    )
    with _hassio(client):
        await outside_usage.async_collect(hass, WANTED)
    kept = hass.data["storage_manager_outside_apps"]
    assert kept.named == {"x_solar": frozenset({"sensor.power"})}
    assert "hunter" not in repr(kept) and "hunter" not in caplog.text


async def test_supervisor_does_not_answer(hass: HomeAssistant, tmp_path: Path) -> None:
    """Never asked: the use is unknown. Asked before: the last answer stays."""
    hass.config.config_dir = str(tmp_path)
    down = MagicMock()
    down.addons.list = AsyncMock(side_effect=RuntimeError("busy"))
    with _hassio(down):
        assert (await outside_usage.async_collect(hass, WANTED)).unknown is True
    up = _supervisor({"x_solar": {"grid": "sensor.power"}})
    with _hassio(up):
        await outside_usage.async_collect(hass, WANTED)
        await outside_usage.async_collect(hass, WANTED)
    assert up.addons.list.await_count == 1  # asked again only after a while
    key = "storage_manager_outside_apps"
    hass.data[key].at = 0
    with _hassio(down):
        out = await outside_usage.async_collect(hass, WANTED)
    assert set(out.refs) == {"sensor.power"} and out.unknown is False
    # one app does not answer: its last settings stay, and it is not called unreadable
    with _hassio(_supervisor({"x_solar": RuntimeError("busy")})):
        out = await outside_usage.async_collect(hass, WANTED)
    assert set(out.refs) == {"sensor.power"} and out.unseen == []


async def test_own_folders_of_apps(hass: HomeAssistant, tmp_path: Path) -> None:
    """Where the folders of apps are visible, their files are read and nothing is unseen."""
    hass.config.config_dir = str(tmp_path / "config")
    flows = json.dumps([{"type": "api-get-history", "z": "t", "entityId": "sensor.temp"}])
    _write(tmp_path, {"addon_configs/a0d7b954_nodered/flows.json": flows})
    with _hassio(_supervisor({"a0d7b954_nodered": {}})):
        out = await outside_usage.async_collect(hass, WANTED)
    assert _reads(out) == {"sensor.temp": {"a0d7b954_nodered/flows.json": "history"}}
    assert out.unseen == []


async def test_scan_fails(hass: HomeAssistant, tmp_path: Path) -> None:
    """An unexpected failure makes the use unknown: nothing is cut then."""
    hass.config.config_dir = str(tmp_path)
    with patch.object(outside_usage, "scan_folders", side_effect=RuntimeError("odd")):
        assert (await outside_usage.async_collect(hass, WANTED)).unknown is True


# ------------------------------------------------------------ protection


async def test_usage_protects(hass: HomeAssistant, tmp_path: Path) -> None:
    """What reads history outside keeps every rule away; a value alone does not."""
    hass.config.config_dir = str(tmp_path / "config")
    _write(
        tmp_path,
        {
            "config/appdaemon/apps/h.py": "get_history('sensor.lux')\n",
            "config/appdaemon/apps/v.py": "get_state('sensor.temp')\n",
            "config/appdaemon/apps/apps.yaml": "h:\n  module: h\n  s: sensor.lux\n",
            "config/appdaemon/apps/s.py": "statistics_during_period('sensor.power')\n",
        },
    )
    found = await usage.async_collect(hass, WANTED)
    lux, temp, power = (found[f"sensor.{n}"] for n in ("lux", "temp", "power"))
    assert lux.outside_reads and group_rules.protects(lux, "7", 10)
    assert lux.yaml == []  # listed once, with AppDaemon
    assert lux.as_dict()["outside"][0]["app"] == "AppDaemon"
    assert temp.used and not group_rules.protects(temp, "excluded", 10)
    assert not group_rules.protects(power, "1", 10) and group_rules.protects(power, "excluded", 10)
    assert power.needs_statistics and not found["sensor.other"].used
    unknown = usage.EntityUsage(outside_unknown=True)
    assert unknown.unknown and unknown.needs_statistics


@pytest.mark.usefixtures("prepared_hass")
async def test_hiding_the_notice(hass: HomeAssistant, hass_ws_client: Any) -> None:
    """Hidden apps stay hidden across a restart; another app is named, the detail names all."""
    coordinator = (await setup_entry(hass)).runtime_data
    client = await hass_ws_client(hass)

    async def seen(*names: str) -> list[str]:
        found = {"sensor.lux": usage.EntityUsage(unseen=list(names))}
        coordinator.entity_list._usage = found  # noqa: SLF001 - as the last read left it
        return coordinator.entity_list.usage_unseen()

    assert await seen("Node-RED") == ["Node-RED"]
    await client.send_json({"id": 1, "type": f"{DOMAIN}/hide_unseen", "names": ["Node-RED"]})
    assert (await client.receive_json())["result"] == {"hidden": ["Node-RED"]}
    assert await seen("Node-RED") == [] and coordinator.data["usage_unseen"] == []
    assert await seen("AppDaemon", "Node-RED") == ["AppDaemon"]
    assert ManagerData.from_dict(coordinator.store.data.as_dict()).hidden_unseen == ["Node-RED"]
