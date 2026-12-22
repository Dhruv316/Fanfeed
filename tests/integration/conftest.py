"""Integration test setup. These tests need a real PostgreSQL and run ONLY when
TEST_DATABASE_URL is set. Without it every test here is SKIPPED, with a reason.

Safety: the tests drop and recreate FanFeed's tables. They refuse to run unless the database
name contains "test" and the host is not a Supabase host, so they cannot hit a real project.

The async code runs on a selector event loop that the tests create themselves (`run_with_db`),
because the async database driver does not work on the Windows default loop. That makes the
tests work the same on Windows and Linux, whatever the pytest-asyncio version does.
"""

import asyncio
import os
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import psycopg
import pytest

from fanfeed.config.settings import Settings
from fanfeed.db.migrate import apply_migrations
from fanfeed.db.pool import Database

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = ROOT / "supabase" / "migrations"
# The opt-in smoke tests need no database; each has its own skip condition (an environment
# variable), so the database skip below must not touch them.
SMOKE_TEST_FILES = frozenset(
    {
        "test_fetch_smoke.py",
        "test_flashscore_smoke.py",
        "test_flashscore_detail_smoke.py",
        "test_flashscore_live_smoke.py",
        "test_flashscore_lineups_smoke.py",
        "test_rubiscore_ratings_smoke.py",
        "test_scores365_smoke.py",
    }
)
SKIP_REASON = (
    "TEST_DATABASE_URL is not set. Integration tests need a real PostgreSQL "
    "(same major version as Supabase); see README.md, section 'Integration tests'."
)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("TEST_DATABASE_URL"):
        return
    here = Path(__file__).resolve().parent
    skip = pytest.mark.skip(reason=SKIP_REASON)
    for item in items:
        path = Path(str(item.path)).resolve()
        if here in path.parents and path.name not in SMOKE_TEST_FILES:
            item.add_marker(skip)


def _checked_url() -> str:
    url = os.environ["TEST_DATABASE_URL"]
    parts = urlsplit(url)
    name = parts.path.lstrip("/")
    host = parts.hostname or ""
    if "test" not in name.lower():
        pytest.fail(f"TEST_DATABASE_URL: the database name {name!r} must contain 'test'")
    if "supabase" in host.lower():
        pytest.fail("TEST_DATABASE_URL must not point at Supabase")
    return url


@pytest.fixture(scope="session")
def test_database_url() -> str:
    return _checked_url()


@pytest.fixture
def conn(test_database_url: str) -> Iterator[psycopg.Connection[Any]]:
    """A plain synchronous connection to an EMPTY database (tables dropped first)."""
    with psycopg.connect(test_database_url, autocommit=True) as connection:
        connection.execute("DROP SCHEMA IF EXISTS fanfeed_internal CASCADE")
        connection.execute(
            "DROP TABLE IF EXISTS public.match_lineups, public.match_events, "
            "public.source_mappings, public.matches, "
            "public.team_aliases, public.teams, public.leagues CASCADE"
        )
        yield connection


@pytest.fixture
def migrated(conn: psycopg.Connection[Any], test_database_url: str) -> psycopg.Connection[Any]:
    """The same connection, after the real migrations were applied."""
    apply_migrations(test_database_url, MIGRATIONS_DIR, connect_timeout_seconds=5, say=_quiet)
    return conn


def _quiet(_line: str) -> None:
    return None


@pytest.fixture
def migrated_twice(
    conn: psycopg.Connection[Any], test_database_url: str
) -> psycopg.Connection[Any]:
    """The empty test database after ALL migrations were applied TWICE (A14d step 4): the
    first run applies them, the second must find nothing to apply. The session time zone of the
    returned connection is UTC."""
    first = apply_migrations(
        test_database_url, MIGRATIONS_DIR, connect_timeout_seconds=5, say=_quiet
    )
    second = apply_migrations(
        test_database_url, MIGRATIONS_DIR, connect_timeout_seconds=5, say=_quiet
    )
    assert first > 0 and second == 0
    conn.execute("SET TIME ZONE 'UTC'")
    return conn


@pytest.fixture
def run_with_db(
    migrated: psycopg.Connection[Any], test_database_url: str
) -> Callable[[Callable[[Database], Awaitable[None]]], None]:
    """Run an async scenario against a `Database` (pool) on a selector event loop."""

    def run(scenario: Callable[[Database], Awaitable[None]]) -> None:
        async def main() -> None:
            database = Database(Settings(database_url=test_database_url))
            await database.open()
            try:
                async with asyncio.timeout(60):
                    await scenario(database)
            finally:
                await database.close()

        asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)

    return run
