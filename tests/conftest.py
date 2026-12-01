"""Test tiers, marked automatically by directory.

    tests/unit/         one module at a time, nothing external
    tests/integration/  several components together; may need a database
    tests/e2e/          real HTTP against a running server

So `pytest -m unit` is the fast loop before every commit, and the slower
tiers only run when the services they need are up.
"""
from __future__ import annotations

import pytest

_TIERS = ("unit", "integration", "e2e")


def pytest_collection_modifyitems(config, items):
    """Mark each test by the directory it lives in."""
    for item in items:
        for tier in _TIERS:
            if f"/tests/{tier}/" in str(item.fspath).replace("\\", "/"):
                item.add_marker(getattr(pytest.mark, tier))
                break