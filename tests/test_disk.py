"""Disk usage from the Supervisor and the forecast."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.core import HomeAssistant

from custom_components.storage_manager import disk

# the real one: every test gets a roomy disk instead (conftest.py)
READ_DISK = disk.local_disk_usage


def _usage(node_id, used, children=None, total=None, label=None):
    return SimpleNamespace(
        id=node_id, used_bytes=used, children=children, total_bytes=total, label=label
    )


def _client(usage=None, addons=None, fail=False):
    client = MagicMock()
    if fail:
        client.host.get_disk_usage = AsyncMock(side_effect=RuntimeError("busy"))
        client.addons.list = AsyncMock(side_effect=RuntimeError("busy"))
    else:
        client.host.get_disk_usage = AsyncMock(return_value=usage)
        client.addons.list = AsyncMock(return_value=addons or [])
    client.supervisor.repair = AsyncMock()
    return client


async def test_supervisor_breakdown(hass: HomeAssistant) -> None:
    """v1 ids are normalized, children sorted by size."""
    tree = _usage(
        "root",
        100,
        total=200,
        children=[
            _usage("addons_data", 10, children=[_usage("core_a", 2), _usage("core_b", 8)]),
            _usage("homeassistant", 50),
            _usage("system", 40, label="System"),
        ],
    )
    client = _client(tree, addons=[SimpleNamespace(slug="core_b", name="B")])
    with (
        patch.object(disk, "is_hassio", return_value=True),
        patch("homeassistant.components.hassio.get_supervisor_client", return_value=client),
    ):
        result = await disk.async_supervisor_breakdown(hass)
        await disk.async_supervisor_repair(hass)
    assert result["total_bytes"] == 200
    assert [c["id"] for c in result["children"]] == ["homeassistant", "system", "apps_data"]
    assert [c["id"] for c in result["children"][2]["children"]] == ["core_b", "core_a"]
    client.supervisor.repair.assert_awaited_once()


async def test_supervisor_unavailable(hass: HomeAssistant) -> None:
    """Errors and non-Supervisor installs return empty results."""
    assert await disk.async_supervisor_breakdown(hass) is None
    with (
        patch.object(disk, "is_hassio", return_value=True),
        patch(
            "homeassistant.components.hassio.get_supervisor_client", return_value=_client(fail=True)
        ),
    ):
        assert await disk.async_supervisor_breakdown(hass) is None


def test_forecast_edges() -> None:
    """Short spans, flat usage and constant timestamps give no forecast."""
    gib = 1024**3
    short = [[1000.0 + i, gib, 2 * gib] for i in range(5)]
    assert disk.forecast(short, 1010.0)["growth_per_day"] is None
    flat = [[i * 3600.0, gib, 2 * gib] for i in range(30)]
    result = disk.forecast(flat, 30 * 3600.0)
    assert result["growth_per_day"] == 0
    assert result["days_until_full"] is None
    same = [[0.0, gib, 2 * gib], [0.0, gib, 2 * gib], [0.0, gib, 2 * gib]]
    assert disk.forecast(same, 0.0)["growth_per_day"] is None
    # samples spanning > window: only the window counts, still needs 12 h
    assert (
        disk.forecast([[0.0, 1, 2], [1.0, 1, 2], [2.0, 1, 2]], 30 * 86400.0)["growth_per_day"]
        is None
    )


def test_forecast() -> None:
    """Linear growth of 100 MiB/day on a 10 GiB disk."""
    gib, mib = 1024**3, 1024**2
    now = 1_800_000_000.0
    samples = [
        [now - h * 3600, 5 * gib - h * (100 * mib / 24), 10 * gib] for h in range(48, -1, -1)
    ]
    fc = disk.forecast(samples, now)
    assert abs(fc["growth_per_day"] - 100 * mib) < mib
    assert 49 < fc["days_until_full"] < 53


def test_forecast_not_enough_data() -> None:
    """Few samples produce no forecast."""
    assert disk.forecast([[1.0, 1.0, 2.0]], 2.0)["days_until_full"] is None


def test_forecast_range() -> None:
    """Noisy growth gives a band around the trend; a steady one gives none."""
    gib, mib = 1024**3, 1024**2
    now = 1_800_000_000.0
    steady = [[now - h * 3600, 5 * gib - h * (100 * mib / 24), 10 * gib] for h in range(48, -1, -1)]
    fc = disk.forecast(steady, now)
    assert fc["span_days"] == 2.0
    assert abs(fc["growth_high"] - fc["growth_low"]) < mib
    noisy = [
        [now - h * 3600, 5 * gib - h * (100 * mib / 24) + (300 * mib if h % 2 else 0), 10 * gib]
        for h in range(48, -1, -1)
    ]
    fc = disk.forecast(noisy, now)
    assert fc["growth_low"] < fc["growth_per_day"] < fc["growth_high"]
    assert fc["days_full_min"] < fc["days_until_full"] < fc["days_full_max"]


def _forecast(growth: int | None, low: int | None, high: int | None) -> disk.Forecast:
    return {
        "growth_per_day": growth,
        "growth_low": low,
        "growth_high": high,
        "days_until_full": None,
        "days_full_min": None,
        "days_full_max": None,
        "span_days": 7.0,
        "after": None,
    }


def test_the_forecast_after_a_cleanup() -> None:
    """The same growth from more free space: 100 MiB a day, 50 to 200, and 2000 MiB then free."""
    mib = 1024**2
    fc = _forecast(100 * mib, 50 * mib, 200 * mib)
    assert disk.after_cleanup(fc, 1500 * mib, 500 * mib) == {
        "freed": 500 * mib,
        "days_full_min": 10.0,
        "days_full_max": 40.0,
    }
    # the slow end does not grow: no latest day
    fc = _forecast(100 * mib, -5 * mib, 200 * mib)
    after = disk.after_cleanup(fc, 1500 * mib, 500 * mib)
    assert after is not None and after["days_full_max"] is None


def test_no_forecast_after_a_cleanup_that_says_nothing() -> None:
    """One percent of the free space or less, no growth, and growth not known."""
    mib = 1024**2
    growing = _forecast(100 * mib, 50 * mib, 200 * mib)
    assert disk.after_cleanup(growing, 1000 * mib, 10 * mib) is None
    assert disk.after_cleanup(growing, 1000 * mib, 11 * mib) is not None
    assert disk.after_cleanup(growing, 0, 0) is None
    flat = _forecast(mib // 2, 0, 2 * mib)
    assert disk.after_cleanup(flat, 1000 * mib, 500 * mib) is None
    assert disk.after_cleanup(_forecast(None, None, None), 1000 * mib, 500 * mib) is None


def test_forecast_range_open_ended() -> None:
    """When the slow end of the band does not grow, the latest day is unknown."""
    gib, mib = 1024**3, 1024**2
    now = 1_800_000_000.0
    samples = [
        [now - h * 3600, 5 * gib - h * (2 * mib / 24) + (400 * mib if h % 2 else 0), 10 * gib]
        for h in range(48, -1, -1)
    ]
    fc = disk.forecast(samples, now)
    assert fc["growth_low"] < 1024 * 1024
    assert fc["days_full_max"] is None
    assert fc["days_full_min"] is not None


def test_reserved_space_counts_as_used(tmp_path) -> None:
    """Blocks only root may use are not free for Home Assistant, so they count as used."""
    # as from a file system with 5 of 100 reserved: used and free do not add up to the total
    reserved = SimpleNamespace(total=100, used=60, free=35)
    with patch.object(disk.shutil, "disk_usage", return_value=reserved):
        found = READ_DISK(str(tmp_path))
    assert found == {"total": 100, "used": 65, "free": 35}
