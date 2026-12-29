"""The file that tells Home Assistant which entities go to InfluxDB."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from custom_components.storage_manager import influx_filter
from custom_components.storage_manager.recorder_config import PackagesInfo


def _info(tmp_path: Path, mode: str = "include_dir_named") -> PackagesInfo:
    directory = tmp_path / "packages"
    return PackagesInfo(mode=mode, directory=directory, file=directory / "storage_manager.yaml")


@pytest.mark.parametrize("mode", ["include_dir_named", "include_dir_merge_named"])
def test_write_change_and_take_out(tmp_path: Path, mode: str) -> None:
    """Written once, unchanged when nothing changed, gone without a choice."""
    info = _info(tmp_path, mode)
    file = tmp_path / "packages" / "storage_manager_influxdb.yaml"
    assert influx_filter.write(info, None) is None
    assert influx_filter.write(info, influx_filter.lines(["sensor.b", "sensor.a"])) == ""
    body = yaml.safe_load(file.read_text())
    if mode == "include_dir_merge_named":
        body = body["storage_manager_influxdb"]
    assert body == {"influxdb": {"include": {"entities": ["sensor.a", "sensor.b"]}}}
    assert influx_filter.write(info, influx_filter.lines(["sensor.a", "sensor.b"])) is None
    before = influx_filter.write(info, influx_filter.lines([]))
    assert before and "sensor.a" in before
    # an empty list would mean "everything" to Home Assistant
    assert "exclude" in file.read_text() and '"*"' not in influx_filter.snippet(
        influx_filter.lines(["sensor.a"])
    )
    assert influx_filter.write(info, None)
    assert not file.exists() and list(file.parent.iterdir()) == []


def test_a_file_of_someone_else_stays(tmp_path: Path) -> None:
    """A file of this name that Storage Manager did not write is not touched."""
    info = _info(tmp_path)
    file = tmp_path / "packages" / "storage_manager_influxdb.yaml"
    file.parent.mkdir()
    file.write_text("influxdb: {}\n")
    with pytest.raises(FileExistsError):
        influx_filter.write(info, influx_filter.lines(["sensor.a"]))
    assert influx_filter.write(info, None) is None
    assert file.read_text() == "influxdb: {}\n"


def test_without_a_packages_folder() -> None:
    """There is nowhere to write to."""
    info = PackagesInfo(mode=None, directory=None, file=None)
    assert influx_filter.write(info, None) is None
    influx_filter.put(info, "x")
    with pytest.raises(FileNotFoundError):
        influx_filter.write(info, influx_filter.lines(["sensor.a"]))


@pytest.mark.parametrize(
    ("config", "own", "filtered"),
    [
        (None, None, False),
        ("frontend:\n", None, False),
        ("influxdb:\n  host: h\n", {"host": "h"}, False),
        (
            "influxdb:\n  include:\n    domains: [sensor]\n",
            {"include": {"domains": ["sensor"]}},
            True,
        ),
        # broken: nothing is written beside what is not known
        ("influxdb: [\n", None, True),
        (
            "homeassistant:\n  packages: !include_dir_named packages\n",
            {"host": "p", "exclude": {"domains": ["sun"]}},
            True,
        ),
    ],
)
def test_the_users_own_lines(tmp_path: Path, config: str | None, own, filtered: bool) -> None:
    """Lines in configuration.yaml and in packages count, our own file does not."""
    if config is not None:
        (tmp_path / "configuration.yaml").write_text(config)
    info = _info(tmp_path)
    influx_filter.write(info, influx_filter.lines(["sensor.ours"]))
    (tmp_path / "packages" / "mine.yaml").write_text(
        "influxdb:\n  host: p\n  exclude:\n    domains: [sun]\n"
    )
    assert influx_filter.read_yaml(str(tmp_path)) == (own, filtered)


def test_left_out_and_more_lines() -> None:
    """Left out of a choice, or as lines of their own; nothing wanted: no file."""
    glob = "geo_location.strike_[0-9]*"
    assert influx_filter.lines(None) is None
    assert influx_filter.lines(None, ["sensor.a", glob], {"precision": "ms"}) == {
        "precision": "ms",
        "exclude": {"entities": ["sensor.a"], "entity_globs": [glob]},
    }
    named = ["sensor.a", "sensor.b", "geo_location.strike_12"]
    assert influx_filter.lines(named, ["sensor.a", glob]) == {"include": {"entities": ["sensor.b"]}}
    # everything chosen is left out: not "everything goes"
    assert influx_filter.lines(["sensor.a"], ["sensor.a"]) == {"exclude": {"entity_globs": ["*"]}}
