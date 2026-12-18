"""Load tests on a generated recorder database."""

from __future__ import annotations

import pytest


@pytest.fixture
def load_rows(pytestconfig: pytest.Config) -> int:
    """State rows to generate (skips when not asked for)."""
    rows = int(pytestconfig.getoption("load_rows", default=0) or 0)
    if not rows:
        pytest.skip("load tests run only with --load-rows")
    return rows


@pytest.fixture
def persistent_database() -> bool:
    """A file database: the sizes and the page counts are real."""
    return True
