"""Test tiers, marked automatically by directory.

    tests/unit/         one module at a time, nothing external
    tests/integration/  several components together; may need a database
    tests/e2e/          real HTTP against a running server

So `pytest -m unit` is the fast loop before every commit, and the slower
tiers only run when the services they need are up.
"""
from __future__ import annotations

import asyncio
import os
import secrets
from urllib.parse import quote_plus

import pytest

# api/core/config.py refuses to load without a SECRET_KEY, and the e2e tests
# import the app. Set here, before any test module is collected, so it is in
# place by then. Random per run, so no usable key is ever committed; a real
# SECRET_KEY in the environment still wins.
os.environ.setdefault("SECRET_KEY", secrets.token_urlsafe(48))

_TIERS = ("unit", "integration", "e2e")


def pytest_collection_modifyitems(config, items):
    """Mark each test by the directory it lives in."""
    for item in items:
        for tier in _TIERS:
            if f"/tests/{tier}/" in str(item.fspath).replace("\\", "/"):
                item.add_marker(getattr(pytest.mark, tier))
                break


# --- A Postgres database of the tests' own -------------------------------
#
# Integration tests drop and recreate every table, so they must never touch
# the app's database (DB_NAME, testdb by default). They share the same server
# and credentials - read from the same DB_* variables, with the same defaults,
# as api/core/config.py - but a database named TEST_DB_NAME, created on first
# use. Read straight from the environment rather than importing settings,
# so these fixtures do not depend on the app's config loading.

TEST_DB_NAME = "harness_test"


def _dsn(database: str) -> str:
    user = quote_plus(os.environ.get("DB_USER", "testadmin"))
    password = quote_plus(os.environ.get("DB_PASSWORD", "test1234"))
    host = os.environ.get("DB_SERVER", "localhost")
    port = os.environ.get("DB_PORT", "5432")
    return f"postgresql://{user}:{password}@{host}:{port}/{database}"


async def _ensure_test_db() -> None:
    import asyncpg

    conn = await asyncpg.connect(_dsn(os.environ.get("DB_NAME", "testdb")),
                                 timeout=3)
    try:
        exists = await conn.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = $1", TEST_DB_NAME)
        if not exists:
            await conn.execute(f'CREATE DATABASE "{TEST_DB_NAME}"')
    finally:
        await conn.close()


@pytest.fixture(scope="session")
def pg_url() -> str:
    """SQLAlchemy URL of the tests' own database, created if missing.

    No server is a skip locally; with TESTS_REQUIRE_SERVICES=1 (CI, the
    compose `tests` service) it is a failure instead.
    """
    try:
        asyncio.run(_ensure_test_db())
    except (OSError, asyncio.TimeoutError) as e:
        if os.environ.get("TESTS_REQUIRE_SERVICES") == "1":
            raise
        pytest.skip(f"Postgres unreachable ({e}); "
                    "start it with `docker compose up -d postgres-db`")
    return _dsn(TEST_DB_NAME).replace("postgresql://",
                                      "postgresql+asyncpg://", 1)
