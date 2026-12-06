"""The source mapping functions of the A04 repository (A08a part 2). Offline, no database.

WHAT IS TESTED. The Python logic of `add_source_mapping`, `find_source_mapping`,
`get_mapped_match` and `find_match_id_by_natural_key`: what they ask the database (always a fixed
SQL text with bound parameters), what they do with the answer and which typed error they raise.
WHAT IS NOT TESTED. Whether PostgreSQL accepts the SQL and enforces the keys as the fake pretends:
that is `tests/integration/test_source_mappings_integration.py`.

THE FAKE is `tests/fakes/mapping_connection.py` (see its text). All names, ids and source ids
below are MADE UP.
"""

import copy
import pickle
from datetime import UTC, datetime, timedelta, timezone

import pytest

from fanfeed.db import repositories
from fanfeed.db.repositories import (
    MappingConflictError,
    MappingKind,
    UnknownMatchError,
    UnknownTeamError,
    add_source_mapping,
    find_match_id_by_natural_key,
    find_source_mapping,
    get_mapped_match,
)
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    DatabaseConstraintError,
    DatabaseQueryError,
    DatabaseTimeoutError,
)
from fanfeed.normalize.lookup import MAPPING_KIND_MATCH
from tests.fakes.mapping_connection import (
    FakeMappingConnection,
    StoredMatch,
    as_connection,
)

MATCH_A = "made-up-match-a"
MATCH_B = "made-up-match-b"
TEAM_A = "made-up-team-a"
TEAM_B = "made-up-team-b"
LEAGUE = "made-up-league-id"
KICKOFF = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)
SOURCE_ID = "made-up-source-id-1"
HOSTILE = 'MADE UP x\'); DROP TABLE public.source_mappings; -- "q" %s %(n)s \\ ; SELECT 1'
MAPPING_SQL_NAMES = (
    "_GET_MATCH_MAPPING",
    "_GET_TEAM_MAPPING",
    "_INSERT_MATCH_MAPPING",
    "_INSERT_TEAM_MAPPING",
    "_MATCH_EXISTS",
    "_GET_MAPPED_MATCH",
    "_FIND_MATCH_ID_BY_NATURAL_KEY",
)


@pytest.fixture
def fake() -> FakeMappingConnection:
    connection = FakeMappingConnection()
    connection.teams = {TEAM_A: "Made Up A", TEAM_B: "Made Up B"}
    connection.matches = {
        MATCH_A: StoredMatch(LEAGUE, TEAM_A, TEAM_B, KICKOFF),
        MATCH_B: StoredMatch(LEAGUE, TEAM_B, TEAM_A, KICKOFF + timedelta(days=7)),
    }
    return connection


# ---- the kind ------------------------------------------------------------------------------------


def test_made_up_the_kinds_are_the_two_texts_of_the_check_constraint() -> None:
    assert [kind.value for kind in MappingKind] == ["match", "team"]
    assert MappingKind.MATCH.value == MAPPING_KIND_MATCH


# ---- add_source_mapping --------------------------------------------------------------------------


async def test_made_up_a_new_mapping_is_stored_once(fake: FakeMappingConnection) -> None:
    added = await add_source_mapping(
        as_connection(fake), Source.FLASHSCORE, MappingKind.MATCH, SOURCE_ID, MATCH_A
    )
    assert added is True
    assert fake.mappings == {("flashscore", "match", SOURCE_ID): MATCH_A}


async def test_made_up_the_same_mapping_again_changes_nothing(
    fake: FakeMappingConnection,
) -> None:
    conn = as_connection(fake)
    await add_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, SOURCE_ID, MATCH_A)
    before = fake.snapshot()
    calls_before = len(fake.calls)
    again = await add_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, SOURCE_ID, MATCH_A)
    assert again is False
    assert fake.snapshot() == before
    # The only statement that could write is the insert, and it can only do nothing on a conflict.
    asked = [call.query for call in fake.calls[calls_before:]]
    assert repositories._INSERT_MATCH_MAPPING in asked
    assert "ON CONFLICT (source, kind, source_id) DO NOTHING" in repositories._INSERT_MATCH_MAPPING
    assert "DO UPDATE" not in repositories._INSERT_MATCH_MAPPING


async def test_made_up_a_different_internal_id_raises_and_changes_nothing(
    fake: FakeMappingConnection,
) -> None:
    conn = as_connection(fake)
    await add_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, SOURCE_ID, MATCH_A)
    before = fake.snapshot()
    with pytest.raises(MappingConflictError) as info:
        await add_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, SOURCE_ID, MATCH_B)
    error = info.value
    assert isinstance(error, DatabaseConstraintError)
    assert error.source == Source.FLASHSCORE
    assert error.kind == MappingKind.MATCH
    assert error.existing_id == MATCH_A
    assert error.requested_id == MATCH_B
    text = str(error)
    for part in ("flashscore", "match", MATCH_A, MATCH_B):
        assert part in text
    assert SOURCE_ID not in text
    assert error.constraint == "source_mappings_pkey"
    assert fake.snapshot() == before


def test_made_up_the_conflict_error_survives_pickle_and_copy() -> None:
    error = MappingConflictError(Source.FLASHSCORE, MappingKind.MATCH, MATCH_A, MATCH_B)
    for clone in (pickle.loads(pickle.dumps(error)), copy.copy(error), copy.deepcopy(error)):
        assert isinstance(clone, MappingConflictError)
        assert clone.args == error.args
        assert str(clone) == str(error)
        assert clone.existing_id == MATCH_A
        assert clone.requested_id == MATCH_B
    unknown = UnknownMatchError(MATCH_A)
    assert pickle.loads(pickle.dumps(unknown)).match_id == MATCH_A


async def test_made_up_an_unknown_match_id_raises_before_any_insert(
    fake: FakeMappingConnection,
) -> None:
    before = fake.snapshot()
    with pytest.raises(UnknownMatchError) as info:
        await add_source_mapping(
            as_connection(fake),
            Source.FLASHSCORE,
            MappingKind.MATCH,
            SOURCE_ID,
            "made-up-no-such-match",
        )
    assert isinstance(info.value, DatabaseConstraintError)
    assert info.value.match_id == "made-up-no-such-match"
    assert "made-up-no-such-match" in str(info.value)
    assert fake.snapshot() == before
    inserts = [call for call in fake.calls if "INSERT" in call.query.upper()]
    assert inserts == []


async def test_made_up_the_team_kind_reuses_the_unknown_team_error(
    fake: FakeMappingConnection,
) -> None:
    conn = as_connection(fake)
    with pytest.raises(UnknownTeamError) as info:
        await add_source_mapping(
            conn, Source.FLASHSCORE, MappingKind.TEAM, SOURCE_ID, "made-up-no-such-team"
        )
    assert info.value.team_id == "made-up-no-such-team"
    assert fake.mappings == {}
    assert await add_source_mapping(conn, Source.FLASHSCORE, MappingKind.TEAM, SOURCE_ID, TEAM_A)
    assert fake.mappings == {("flashscore", "team", SOURCE_ID): TEAM_A}


async def test_made_up_one_source_id_can_be_a_match_and_a_team_and_in_two_sources(
    fake: FakeMappingConnection,
) -> None:
    conn = as_connection(fake)
    assert await add_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, SOURCE_ID, MATCH_A)
    assert await add_source_mapping(conn, Source.FLASHSCORE, MappingKind.TEAM, SOURCE_ID, TEAM_A)
    assert await add_source_mapping(conn, Source.SCORES365, MappingKind.MATCH, SOURCE_ID, MATCH_B)
    assert len(fake.mappings) == 3


@pytest.mark.parametrize("blank", ["", "   ", "\t\n"])
async def test_made_up_an_empty_source_id_is_refused_without_asking_the_database(
    fake: FakeMappingConnection, blank: str
) -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        await add_source_mapping(
            as_connection(fake), Source.FLASHSCORE, MappingKind.MATCH, blank, MATCH_A
        )
    assert fake.calls == []


async def test_made_up_the_source_id_is_stored_exactly_with_its_spaces(
    fake: FakeMappingConnection,
) -> None:
    padded = "  made-up-padded-id  "
    conn = as_connection(fake)
    assert await add_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, padded, MATCH_A)
    assert list(fake.mappings) == [("flashscore", "match", padded)]
    assert await find_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, padded) == MATCH_A
    assert await find_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, "x") is None


async def test_made_up_a_mapping_row_that_vanishes_is_a_typed_query_error(
    fake: FakeMappingConnection,
) -> None:
    conn = as_connection(fake)
    await add_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, SOURCE_ID, MATCH_A)
    fake.vanish_on_lookup = True
    with pytest.raises(DatabaseQueryError, match="try again"):
        await add_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, SOURCE_ID, MATCH_A)


async def test_made_up_a_slow_database_is_a_typed_timeout_error(
    fake: FakeMappingConnection,
) -> None:
    fake.fail_with = TimeoutError()
    with pytest.raises(DatabaseTimeoutError):
        await add_source_mapping(
            as_connection(fake), Source.FLASHSCORE, MappingKind.MATCH, SOURCE_ID, MATCH_A
        )


# ---- the look-ups --------------------------------------------------------------------------------


async def test_made_up_the_mapping_is_found_by_source_kind_and_source_id(
    fake: FakeMappingConnection,
) -> None:
    conn = as_connection(fake)
    await add_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, SOURCE_ID, MATCH_A)
    found = await find_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, SOURCE_ID)
    assert found == MATCH_A
    # Another source, another kind or another id finds nothing.
    other_source = await find_source_mapping(conn, Source.SCORES365, MappingKind.MATCH, SOURCE_ID)
    assert other_source is None
    other_kind = await find_source_mapping(conn, Source.FLASHSCORE, MappingKind.TEAM, SOURCE_ID)
    assert other_kind is None
    other_id = await find_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, "made-up-2")
    assert other_id is None


async def test_made_up_the_lookup_is_a_read_only_select(fake: FakeMappingConnection) -> None:
    conn = as_connection(fake)
    await add_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, SOURCE_ID, MATCH_A)
    before = fake.snapshot()
    start = len(fake.calls)
    await find_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, SOURCE_ID)
    await get_mapped_match(conn, Source.FLASHSCORE, SOURCE_ID)
    await find_match_id_by_natural_key(conn, LEAGUE, TEAM_A, TEAM_B, KICKOFF)
    queries = [call.query.lstrip().upper() for call in fake.calls[start:]]
    assert len(queries) == 3
    assert all(query.startswith("SELECT") for query in queries)
    assert fake.snapshot() == before


async def test_made_up_the_mapped_match_comes_with_its_kickoff_in_utc(
    fake: FakeMappingConnection,
) -> None:
    conn = as_connection(fake)
    # The database may answer in the session's time zone: the same instant, another offset.
    plus_two = timezone(timedelta(hours=2))
    fake.matches[MATCH_A] = StoredMatch(LEAGUE, TEAM_A, TEAM_B, KICKOFF.astimezone(plus_two))
    await add_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, SOURCE_ID, MATCH_A)
    found = await get_mapped_match(conn, Source.FLASHSCORE, SOURCE_ID)
    assert found is not None
    match_id, kickoff = found
    assert match_id == MATCH_A
    assert kickoff == KICKOFF
    assert kickoff.utcoffset() == timedelta(0)
    assert await get_mapped_match(conn, Source.FLASHSCORE, "made-up-2") is None
    assert await get_mapped_match(conn, Source.SCORES365, SOURCE_ID) is None


async def test_made_up_a_match_is_found_by_its_exact_natural_key_only(
    fake: FakeMappingConnection,
) -> None:
    conn = as_connection(fake)
    assert await find_match_id_by_natural_key(conn, LEAGUE, TEAM_A, TEAM_B, KICKOFF) == MATCH_A
    # The same instant written with another offset is the same key.
    same_instant = KICKOFF.astimezone(timezone(timedelta(hours=-5)))
    found = await find_match_id_by_natural_key(conn, LEAGUE, TEAM_A, TEAM_B, same_instant)
    assert found == MATCH_A
    # No window: one second later, the reversed teams or another league find nothing.
    later = KICKOFF + timedelta(seconds=1)
    assert await find_match_id_by_natural_key(conn, LEAGUE, TEAM_A, TEAM_B, later) is None
    assert await find_match_id_by_natural_key(conn, LEAGUE, TEAM_B, TEAM_A, KICKOFF) is None
    other_league = await find_match_id_by_natural_key(conn, "made-up-x", TEAM_A, TEAM_B, KICKOFF)
    assert other_league is None


async def test_made_up_a_naive_kickoff_is_refused_without_asking_the_database(
    fake: FakeMappingConnection,
) -> None:
    naive = datetime(2026, 12, 12, 15, 0)
    with pytest.raises(ValueError, match="timezone-aware"):
        await find_match_id_by_natural_key(as_connection(fake), LEAGUE, TEAM_A, TEAM_B, naive)
    assert fake.calls == []


# ---- bound parameters only -----------------------------------------------------------------------


def test_the_mapping_sql_texts_hold_no_quote_and_no_value() -> None:
    for name in MAPPING_SQL_NAMES:
        text: str = getattr(repositories, name)
        assert "'" not in text, name
        assert '"' not in text, name
        assert "{" not in text, name
        assert text.count("%s") >= 1, name


async def test_made_up_a_hostile_source_id_travels_only_as_a_bound_parameter(
    fake: FakeMappingConnection,
) -> None:
    # MADE UP text with quotes, a semicolon, a comment marker and placeholder look-alikes.
    conn = as_connection(fake)
    assert await add_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, HOSTILE, MATCH_A)
    repeated = await add_source_mapping(
        conn, Source.FLASHSCORE, MappingKind.MATCH, HOSTILE, MATCH_A
    )
    assert repeated is False
    found = await find_source_mapping(conn, Source.FLASHSCORE, MappingKind.MATCH, HOSTILE)
    assert found == MATCH_A
    assert await get_mapped_match(conn, Source.FLASHSCORE, HOSTILE) is not None
    assert list(fake.mappings) == [("flashscore", "match", HOSTILE)]
    texts = {getattr(repositories, name) for name in MAPPING_SQL_NAMES}
    # Two adds (2 and 3 statements), one find and one join: 7 statements in all.
    assert len(fake.calls) == 7
    for call in fake.calls:
        assert call.query in texts, "an SQL text outside the fixed constants was sent"
        assert "DROP TABLE" not in call.query
        assert HOSTILE not in call.query
        assert isinstance(call.params, tuple)
    with_hostile = [
        call for call in fake.calls if isinstance(call.params, tuple) and HOSTILE in call.params
    ]
    assert len(with_hostile) == 5
