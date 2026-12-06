"""`get_league_summaries` (A08b part 2). Offline, no database. All values are MADE UP.

WHAT IS TESTED. ONE fixed SQL text with one bound parameter, no query for an empty list, a result
for every asked league in the order asked (zero for a league without matches), kickoffs in UTC,
and a typed error with no driver text. WHAT IS NOT TESTED. Whether PostgreSQL accepts the SQL and
groups as expected: that is `tests/integration/test_load_fixtures_integration.py`.
"""

from datetime import UTC, datetime, timedelta, timezone

import psycopg
import pytest

from fanfeed.db.repositories import LeagueSummary, get_league_summaries
from fanfeed.domain.errors import DatabaseQueryError
from tests.fakes.recording_connection import RecordingConnection, as_connection

INDIA = timezone(timedelta(hours=5, minutes=30))
FIRST = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)
LAST = datetime(2027, 5, 20, 18, 30, tzinfo=UTC)


async def test_made_up_an_empty_list_makes_no_query() -> None:
    fake = RecordingConnection()
    assert await get_league_summaries(as_connection(fake), []) == {}
    assert fake.calls == []


async def test_made_up_one_query_for_all_leagues_with_one_bound_list() -> None:
    fake = RecordingConnection(
        [
            {
                "league_id": "made-up-league-b",
                "matches": 2,
                "earliest_kickoff": FIRST,
                "latest_kickoff": LAST,
            }
        ]
    )
    asked = ["made-up-league-a", "made-up-league-b"]
    found = await get_league_summaries(as_connection(fake), asked)
    assert len(fake.calls) == 1
    assert fake.calls[0].params == (asked,)
    assert "GROUP BY league_id" in fake.calls[0].query
    # In the order asked; the league without a row has zero matches and no kickoffs.
    assert list(found) == ["made-up-league-a", "made-up-league-b"]
    assert found["made-up-league-a"] == LeagueSummary("made-up-league-a", 0, None, None)
    assert found["made-up-league-b"] == LeagueSummary("made-up-league-b", 2, FIRST, LAST)


async def test_made_up_kickoffs_leave_in_utc_whatever_the_session_time_zone() -> None:
    local_first = FIRST.astimezone(INDIA)
    local_last = LAST.astimezone(INDIA)
    fake = RecordingConnection(
        [
            {
                "league_id": "made-up-league-a",
                "matches": 5,
                "earliest_kickoff": local_first,
                "latest_kickoff": local_last,
            }
        ]
    )
    found = await get_league_summaries(as_connection(fake), ["made-up-league-a"])
    summary = found["made-up-league-a"]
    assert summary.earliest_kickoff == FIRST
    assert summary.latest_kickoff == LAST
    assert summary.earliest_kickoff is not None
    assert summary.earliest_kickoff.utcoffset() == timedelta(0)
    assert summary.latest_kickoff is not None
    assert summary.latest_kickoff.utcoffset() == timedelta(0)


async def test_made_up_a_query_error_leaves_as_a_typed_error_without_driver_text() -> None:
    fake = RecordingConnection()
    fake.fail_with = psycopg.errors.UndefinedTable("made-up driver text with value 4711")
    with pytest.raises(DatabaseQueryError) as raised:
        await get_league_summaries(as_connection(fake), ["made-up-league-a"])
    assert "4711" not in str(raised.value)
