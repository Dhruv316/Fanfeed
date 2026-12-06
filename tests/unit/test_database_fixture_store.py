"""The database `FixtureStore` (A08b part 1) on the recording fake connection. Offline.

It checks only the wiring: the number of queries of a read, no query for an empty batch, and
that a driver error inside the transaction leaves as a typed error. Whether PostgreSQL commits
and rolls back as expected is covered by the integration tests. All values are MADE UP.
"""

from datetime import UTC, datetime
from types import TracebackType
from typing import Any, cast

import psycopg
import pytest

from fanfeed.db.fixture_store import DatabaseFixtureStore
from fanfeed.db.repositories import Connection
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import DatabaseUnavailableError
from tests.fakes.recording_connection import RecordingConnection, as_connection

KICKOFF = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)


async def test_made_up_a_read_is_two_queries_and_an_empty_read_is_none() -> None:
    fake = RecordingConnection()
    store = DatabaseFixtureStore(as_connection(fake))
    key = ("made-up-league", "made-up-team-a", "made-up-team-b", KICKOFF)
    state = await store.read_state(Source.FLASHSCORE, ["src-1", "src-2", "src-3"], [key, key])
    assert len(fake.calls) == 2
    assert (dict(state.by_mapping), dict(state.by_key)) == ({}, {})
    empty = RecordingConnection()
    await DatabaseFixtureStore(as_connection(empty)).read_state(Source.FLASHSCORE, [], [])
    assert empty.calls == []


async def test_made_up_an_empty_write_makes_no_query() -> None:
    fake = RecordingConnection()
    store = DatabaseFixtureStore(as_connection(fake))
    assert await store.insert_matches([]) == 0
    assert await store.update_matches([]) == 0
    assert await store.add_mappings(Source.FLASHSCORE, []) == 0
    assert fake.calls == []


class _FailingTransaction:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        raise psycopg.OperationalError("made-up commit failure")


class _ConnectionWithFailingCommit:
    def transaction(self) -> _FailingTransaction:
        return _FailingTransaction()


async def test_made_up_a_driver_error_at_commit_leaves_as_a_typed_error() -> None:
    conn = cast(Connection, _ConnectionWithFailingCommit())
    store = DatabaseFixtureStore(conn)
    seen: Any = None
    with pytest.raises(DatabaseUnavailableError) as raised:
        async with store.transaction():
            seen = "inside"
    assert seen == "inside"
    assert raised.value.__cause__ is None
