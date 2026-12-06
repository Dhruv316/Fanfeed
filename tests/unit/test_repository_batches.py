"""The batch functions of the A04 repository (A08b part 1). Offline, no database.

WHAT IS TESTED. What each function asks the database (ONE fixed SQL text with bound parameters,
and no query at all for an empty batch), what it does with the answer, and which typed error it
raises with no driver text in it. WHAT IS NOT TESTED. Whether PostgreSQL accepts the SQL and
writes only on a real change: that is `tests/integration/test_save_fixtures_integration.py`.
The fake is `tests/fakes/recording_connection.py`. All values are MADE UP.
"""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import psycopg
import psycopg.errors
import pytest
from psycopg.types.json import Jsonb

from fanfeed.db import repositories
from fanfeed.db.repositories import (
    MatchContentUpdate,
    StoredMatchState,
    add_match_mappings,
    get_match_states_by_mapping,
    get_match_states_by_natural_keys,
    insert_matches,
    update_match_contents,
)
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import (
    DatabaseConstraintError,
    DatabaseError,
    DatabaseQueryError,
    DatabaseUnavailableError,
)
from fanfeed.domain.models import Match
from tests.fakes.recording_connection import RecordingConnection, as_connection

KICKOFF = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)
HOSTILE = 'MADE UP x\'); DROP TABLE public.matches; -- "q" %s %(n)s \\ ; SELECT 1'
SECRET_TEXT = "MADE UP secret value 4711"
INDIA = timezone(timedelta(hours=5, minutes=30))


def made_up_match(match_id: str = "made-up-m1") -> Match:
    return Match(
        id=match_id,
        league_id=HOSTILE,
        kickoff=KICKOFF,
        home_team_id="made-up-team-a",
        away_team_id="made-up-team-b",
        status=MatchStatus.NOT_STARTED,
        source=Source.FLASHSCORE,
        updated_at=KICKOFF,
    )


def made_up_update(match_id: str = "made-up-m1") -> MatchContentUpdate:
    return MatchContentUpdate(
        match_id=match_id,
        kickoff=KICKOFF,
        status=MatchStatus.FINISHED,
        home_score=1,
        away_score=0,
        source=Source.FLASHSCORE,
        updated_at=KICKOFF,
    )


Call = Callable[[RecordingConnection], Awaitable[object]]

CALLS: dict[str, tuple[Call, str]] = {
    "mapping": (
        lambda c: get_match_states_by_mapping(as_connection(c), Source.FLASHSCORE, [HOSTILE]),
        "_GET_STATES_BY_MAPPING",
    ),
    "keys": (
        lambda c: get_match_states_by_natural_keys(
            as_connection(c), [(HOSTILE, "made-up-team-a", "made-up-team-b", KICKOFF)]
        ),
        "_GET_STATES_BY_KEYS",
    ),
    "insert": (lambda c: insert_matches(as_connection(c), [made_up_match()]), "_INSERT_MATCHES"),
    "update": (
        lambda c: update_match_contents(as_connection(c), [made_up_update(HOSTILE)]),
        "_UPDATE_MATCH_CONTENTS",
    ),
    "links": (
        lambda c: add_match_mappings(
            as_connection(c), Source.FLASHSCORE, [(HOSTILE, "made-up-m1")]
        ),
        "_INSERT_MATCH_MAPPINGS",
    ),
}

EMPTY_CALLS: dict[str, Call] = {
    "mapping": lambda c: get_match_states_by_mapping(as_connection(c), Source.FLASHSCORE, []),
    "keys": lambda c: get_match_states_by_natural_keys(as_connection(c), []),
    "insert": lambda c: insert_matches(as_connection(c), []),
    "update": lambda c: update_match_contents(as_connection(c), []),
    "links": lambda c: add_match_mappings(as_connection(c), Source.FLASHSCORE, []),
}


@pytest.mark.parametrize("name", list(EMPTY_CALLS))
async def test_made_up_an_empty_batch_makes_no_query(name: str) -> None:
    fake = RecordingConnection()
    await EMPTY_CALLS[name](fake)
    assert fake.calls == []


@pytest.mark.parametrize("name", list(CALLS))
async def test_made_up_a_batch_is_one_statement_with_every_value_bound(name: str) -> None:
    call, constant = CALLS[name]
    fake = RecordingConnection()
    await call(fake)
    assert len(fake.calls) == 1
    recorded = fake.calls[0]
    assert recorded.query == getattr(repositories, constant)
    assert HOSTILE not in recorded.query
    assert isinstance(recorded.params, tuple)
    carried = repr([getattr(p, "obj", p) for p in recorded.params])
    assert HOSTILE in carried or repr(HOSTILE)[1:-1] in carried


async def test_made_up_the_many_rows_travel_as_one_json_parameter() -> None:
    fake = RecordingConnection([])
    matches = [made_up_match(f"made-up-m{n}") for n in range(3)]
    await insert_matches(as_connection(fake), matches)
    (params,) = [call.params for call in fake.calls]
    assert isinstance(params, tuple)
    (payload,) = params
    assert isinstance(payload, Jsonb)
    assert [row["id"] for row in payload.obj] == ["made-up-m0", "made-up-m1", "made-up-m2"]
    assert payload.obj[0]["kickoff"] == "2026-12-12T15:00:00+00:00"
    assert payload.obj[0]["minute"] is None


async def test_made_up_the_mapping_read_gives_states_keyed_by_source_id_with_utc_kickoffs() -> None:
    row: dict[str, Any] = {
        "source_id": "src-1",
        "id": "made-up-m1",
        "league_id": "made-up-league",
        "home_team_id": "made-up-team-a",
        "away_team_id": "made-up-team-b",
        "kickoff": KICKOFF.astimezone(INDIA),
        "status": "finished",
        "home_score": 2,
        "away_score": 1,
    }
    fake = RecordingConnection([row])
    ids = ["src-1", "x"]
    found = await get_match_states_by_mapping(as_connection(fake), Source.FLASHSCORE, ids)
    assert list(found) == ["src-1"]
    state = found["src-1"]
    assert state == StoredMatchState(
        id="made-up-m1",
        league_id="made-up-league",
        home_team_id="made-up-team-a",
        away_team_id="made-up-team-b",
        kickoff=KICKOFF,
        status=MatchStatus.FINISHED,
        home_score=2,
        away_score=1,
    )
    assert state.kickoff.utcoffset() == timedelta(0)
    assert fake.calls[0].params == ("flashscore", "match", ["src-1", "x"])


async def test_made_up_the_key_read_gives_states_keyed_by_natural_key() -> None:
    row: dict[str, Any] = {
        "id": "made-up-m1",
        "league_id": "made-up-league",
        "home_team_id": "made-up-team-a",
        "away_team_id": "made-up-team-b",
        "kickoff": KICKOFF.astimezone(INDIA),
        "status": "not_started",
        "home_score": None,
        "away_score": None,
    }
    fake = RecordingConnection([row])
    key = ("made-up-league", "made-up-team-a", "made-up-team-b", KICKOFF.astimezone(INDIA))
    found = await get_match_states_by_natural_keys(as_connection(fake), [key])
    assert list(found) == [("made-up-league", "made-up-team-a", "made-up-team-b", KICKOFF)]


async def test_made_up_a_naive_kickoff_is_refused_before_any_query() -> None:
    fake = RecordingConnection()
    naive = datetime(2026, 12, 12, 15, 0)
    with pytest.raises(ValueError, match="timezone-aware"):
        await get_match_states_by_natural_keys(as_connection(fake), [("l", "h", "a", naive)])
    assert fake.calls == []


async def test_made_up_a_blank_source_id_is_refused_before_any_query() -> None:
    fake = RecordingConnection()
    with pytest.raises(ValueError, match="empty"):
        await add_match_mappings(as_connection(fake), Source.FLASHSCORE, [("  ", "made-up-m1")])
    assert fake.calls == []


async def test_made_up_the_write_functions_count_the_rows_the_database_returned() -> None:
    inserted = RecordingConnection([{"id": "made-up-m1"}, {"id": "made-up-m2"}])
    two = [made_up_match("made-up-m1"), made_up_match("made-up-m2")]
    assert await insert_matches(as_connection(inserted), two) == 2
    # The statement skips a row whose content is already the new content: fewer rows come back.
    updated = RecordingConnection([{"id": "made-up-m1"}])
    updates = [made_up_update("made-up-m1"), made_up_update("made-up-m2")]
    assert await update_match_contents(as_connection(updated), updates) == 1
    linked = RecordingConnection([])
    assert await add_match_mappings(as_connection(linked), Source.FLASHSCORE, [("a", "b")]) == 0


def test_made_up_the_update_statement_compares_the_content_inside_the_statement() -> None:
    text = repositories._UPDATE_MATCH_CONTENTS
    assert "IS DISTINCT FROM" in text
    assert "minute" not in text
    assert "added_time" not in text


@pytest.mark.parametrize("name", list(CALLS))
async def test_made_up_a_constraint_error_is_typed_and_has_no_driver_text(name: str) -> None:
    call, _constant = CALLS[name]
    fake = RecordingConnection()
    fake.fail_with = psycopg.errors.UniqueViolation(f"Key (id)=({SECRET_TEXT}) already exists")
    with pytest.raises(DatabaseConstraintError) as raised:
        await call(fake)
    assert SECRET_TEXT not in str(raised.value)
    assert SECRET_TEXT not in repr(raised.value)
    assert raised.value.__cause__ is None


@pytest.mark.parametrize("name", list(CALLS))
async def test_made_up_other_driver_errors_are_typed_and_redacted(name: str) -> None:
    call, _constant = CALLS[name]
    query_error = RecordingConnection()
    query_error.fail_with = psycopg.errors.SyntaxError(f"near {SECRET_TEXT}")
    with pytest.raises(DatabaseQueryError) as raised:
        await call(query_error)
    assert SECRET_TEXT not in str(raised.value)
    down = RecordingConnection()
    down.fail_with = psycopg.OperationalError("connection to server failed")
    with pytest.raises(DatabaseUnavailableError):
        await call(down)


@pytest.mark.parametrize("name", list(CALLS))
async def test_made_up_our_own_database_errors_pass_through_unchanged(name: str) -> None:
    call, _constant = CALLS[name]
    fake = RecordingConnection()
    own = DatabaseQueryError("made-up own error")
    fake.fail_with = own
    with pytest.raises(DatabaseError) as raised:
        await call(fake)
    assert raised.value is own
