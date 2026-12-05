"""The alias helpers of the A04 repository (A08 part 4.1). Offline, no database.

WHAT IS TESTED. The Python logic of `list_aliases` and `add_team_alias`: what they ask the
database (always a fixed SQL text with bound parameters), what they do with the answer and which
typed error they raise. WHAT IS NOT TESTED. Whether PostgreSQL accepts the SQL and enforces the
keys as the fakes pretend: that needs a real database (part 4.2, integration tests).

THE FAKE (the A04 tests have no fake connection, only integration tests on a real PostgreSQL, so
this is the smallest one that follows the repository's own interface: `conn.cursor(row_factory=...)`
as an async context manager, `cursor.execute(query, params)`, `fetchone()` and `fetchall()`).
`FakeConnection` keeps MADE UP teams and aliases in two dicts, answers ONLY the exact SQL texts of
the repository (any other text, for example one with a value written into it, fails the test) and
checks that the parameters are bound. It copies the rules of the table that the code relies on:
the unique key (source, alias text) and the byte order of the list. It does not copy anything else.

All names, ids and aliases below are MADE UP.
"""

import copy
import pickle
import re
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any, Self, cast

import pytest

from fanfeed.db import repositories
from fanfeed.db.repositories import (
    AliasConflictError,
    Connection,
    UnknownTeamError,
    add_team_alias,
    list_aliases,
)
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    DatabaseConstraintError,
    DatabaseQueryError,
    DatabaseTimeoutError,
)
from fanfeed.matching.alias_matcher import AliasRow

MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "supabase"
    / "migrations"
    / "20261128120000_create_core_tables.sql"
)

ALPHA = "made-up-team-alpha"
BETA = "made-up-team-beta"
HOSTILE = 'x\'); DROP TABLE public.team_aliases; -- "quoted" %s %(name)s \\ ; SELECT 1'


@dataclass(frozen=True)
class Call:
    query: str
    params: object


class FakeCursor:
    def __init__(self, owner: "FakeConnection") -> None:
        self._owner = owner
        self._rows: list[dict[str, Any]] = []

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None

    async def execute(self, query: str, params: object = None) -> None:
        self._rows = self._owner.run(query, params)

    async def fetchone(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    async def fetchall(self) -> list[dict[str, Any]]:
        return list(self._rows)


class FakeConnection:
    """MADE UP in-memory stand-in for an open connection (see the module text)."""

    def __init__(self, teams: tuple[str, ...] = (ALPHA, BETA)) -> None:
        self.teams = {team_id: f"Made Up {team_id}" for team_id in teams}
        self.aliases: dict[tuple[str, str], str] = {}
        self.calls: list[Call] = []
        self.vanish_on_lookup = False
        self.fail_with: BaseException | None = None

    def cursor(self, *, row_factory: object = None) -> FakeCursor:
        return FakeCursor(self)

    def snapshot(self) -> tuple[dict[str, str], dict[tuple[str, str], str]]:
        return copy.deepcopy((self.teams, self.aliases))

    def run(self, query: str, params: object) -> list[dict[str, Any]]:
        self.calls.append(Call(query, params))
        if self.fail_with is not None:
            raise self.fail_with
        self._check_bound(query, params)
        if query == repositories._GET_TEAM:
            (team_id,) = cast(tuple[str], params)
            if team_id not in self.teams:
                return []
            return [{"id": team_id, "name": self.teams[team_id]}]
        if query == repositories._INSERT_ALIAS:
            source, alias, team_id = cast(tuple[str, str, str], params)
            # The real table would reject an unknown team with a foreign key error. The code
            # must never get here with one, so the fake fails loudly instead of copying that.
            assert team_id in self.teams, "an insert reached the database with an unknown team"
            if (source, alias) in self.aliases:
                return []
            self.aliases[(source, alias)] = team_id
            return [{"team_id": team_id}]
        if query == repositories._GET_ALIAS_TEAM_ID:
            source, alias = cast(tuple[str, str], params)
            if self.vanish_on_lookup:
                self.aliases.pop((source, alias), None)
            found = self.aliases.get((source, alias))
            return [] if found is None else [{"team_id": found}]
        if query == repositories._LIST_ALIASES:
            assert params is None
            ordered = sorted(self.aliases, key=lambda key: (key[0].encode(), key[1].encode()))
            return [
                {"source": source, "alias": alias, "team_id": self.aliases[(source, alias)]}
                for source, alias in ordered
            ]
        raise AssertionError(f"the fake connection got an SQL text it does not know: {query!r}")

    @staticmethod
    def _check_bound(query: str, params: object) -> None:
        assert params is None or isinstance(params, tuple | dict), "parameters must be bound"
        placeholders = query.count("%s") + len(re.findall(r"%\(\w+\)s", query))
        assert placeholders == (0 if params is None else len(params)), "placeholders != parameters"


def as_connection(fake: FakeConnection) -> Connection:
    return cast(Connection, fake)


@pytest.fixture
def fake() -> FakeConnection:
    return FakeConnection()


def writes(fake: FakeConnection) -> list[Call]:
    return [call for call in fake.calls if not call.query.lstrip().upper().startswith("SELECT")]


# ---- list_aliases --------------------------------------------------------------------------------


async def test_made_up_an_empty_table_gives_an_empty_list(fake: FakeConnection) -> None:
    assert await list_aliases(as_connection(fake)) == []


async def test_made_up_the_rows_come_back_typed_and_in_the_stable_order(
    fake: FakeConnection,
) -> None:
    # Added in a scrambled order on purpose. Byte order: capitals before small letters.
    fake.aliases = {
        ("scores365", "Zeta FC"): BETA,
        ("flashscore", "alpha fc"): ALPHA,
        ("flashscore", "Beta FC"): BETA,
        ("rubiscore", "Alpha"): ALPHA,
        ("flashscore", "Alpha FC"): ALPHA,
    }
    rows = await list_aliases(as_connection(fake))
    assert rows == [
        AliasRow(Source.FLASHSCORE, "Alpha FC", ALPHA),
        AliasRow(Source.FLASHSCORE, "Beta FC", BETA),
        AliasRow(Source.FLASHSCORE, "alpha fc", ALPHA),
        AliasRow(Source.RUBISCORE, "Alpha", ALPHA),
        AliasRow(Source.SCORES365, "Zeta FC", BETA),
    ]
    assert all(isinstance(row.source, Source) for row in rows)
    assert await list_aliases(as_connection(fake)) == rows


async def test_made_up_listing_has_no_side_effect(fake: FakeConnection) -> None:
    fake.aliases = {("flashscore", "Alpha FC"): ALPHA}
    before = fake.snapshot()
    await list_aliases(as_connection(fake))
    await list_aliases(as_connection(fake))
    assert fake.snapshot() == before
    assert writes(fake) == []
    assert [call.query for call in fake.calls] == [repositories._LIST_ALIASES] * 2


def test_the_list_order_is_total_and_does_not_depend_on_the_database_locale() -> None:
    migration = MIGRATION.read_text(encoding="utf-8")
    key = re.search(r"constraint team_aliases_pkey primary key \(([^)]*)\)", migration)
    assert key is not None, "the primary key of team_aliases was not found in the migration"
    key_columns = [column.strip() for column in key.group(1).split(",")]
    order = re.search(r"ORDER BY (.+)", repositories._LIST_ALIASES)
    assert order is not None
    ordered = [part.strip() for part in order.group(1).split(",")]
    assert ordered == [f'{column} COLLATE "C"' for column in key_columns]


async def test_made_up_a_database_error_leaves_as_a_typed_error(fake: FakeConnection) -> None:
    fake.fail_with = TimeoutError("made up: the driver text must not get out")
    with pytest.raises(DatabaseTimeoutError) as raised:
        await list_aliases(as_connection(fake))
    assert "driver text" not in str(raised.value)


# ---- add_team_alias ------------------------------------------------------------------------------


async def test_made_up_a_new_alias_is_added_after_trimming(fake: FakeConnection) -> None:
    added = await add_team_alias(as_connection(fake), Source.FLASHSCORE, "  Alpha FC \n", ALPHA)
    assert added is True
    assert fake.aliases == {("flashscore", "Alpha FC"): ALPHA}
    assert await list_aliases(as_connection(fake)) == [
        AliasRow(Source.FLASHSCORE, "Alpha FC", ALPHA)
    ]


async def test_made_up_the_same_alias_for_the_same_team_twice_changes_nothing(
    fake: FakeConnection,
) -> None:
    conn = as_connection(fake)
    assert await add_team_alias(conn, Source.FLASHSCORE, "Alpha FC", ALPHA) is True
    before = fake.snapshot()
    assert await add_team_alias(conn, Source.FLASHSCORE, "Alpha FC", ALPHA) is False
    assert await add_team_alias(conn, Source.FLASHSCORE, " Alpha FC ", ALPHA) is False
    assert fake.snapshot() == before


async def test_made_up_the_same_text_under_another_source_is_another_alias(
    fake: FakeConnection,
) -> None:
    conn = as_connection(fake)
    assert await add_team_alias(conn, Source.FLASHSCORE, "Alpha FC", ALPHA) is True
    assert await add_team_alias(conn, Source.RUBISCORE, "Alpha FC", BETA) is True
    assert fake.aliases == {("flashscore", "Alpha FC"): ALPHA, ("rubiscore", "Alpha FC"): BETA}


async def test_made_up_the_same_alias_for_a_different_team_is_refused_and_changes_nothing(
    fake: FakeConnection,
) -> None:
    conn = as_connection(fake)
    await add_team_alias(conn, Source.FLASHSCORE, "Alpha FC", ALPHA)
    before = fake.snapshot()
    with pytest.raises(AliasConflictError) as raised:
        await add_team_alias(conn, Source.FLASHSCORE, "Alpha FC", BETA)
    error = raised.value
    assert error.source is Source.FLASHSCORE
    assert error.existing_team_id == ALPHA
    assert error.requested_team_id == BETA
    for text in ("flashscore", ALPHA, BETA):
        assert text in str(error)
    assert "Alpha FC" not in str(error)
    assert isinstance(error, DatabaseConstraintError)
    assert error.constraint == "team_aliases_pkey"
    assert fake.snapshot() == before


def test_made_up_the_new_errors_can_be_pickled_and_copied() -> None:
    conflict = AliasConflictError(Source.FLASHSCORE, ALPHA, BETA)
    unknown = UnknownTeamError(ALPHA)
    for original in (conflict, unknown):
        for clone in (pickle.loads(pickle.dumps(original)), copy.copy(original)):
            assert type(clone) is type(original)
            assert str(clone) == str(original)
            assert clone.args == original.args
    assert pickle.loads(pickle.dumps(conflict)).existing_team_id == ALPHA
    assert pickle.loads(pickle.dumps(unknown)).team_id == ALPHA


async def test_made_up_an_unknown_team_is_a_typed_error_and_nothing_is_written(
    fake: FakeConnection,
) -> None:
    before = fake.snapshot()
    with pytest.raises(UnknownTeamError) as raised:
        await add_team_alias(as_connection(fake), Source.FLASHSCORE, "Ghost FC", "no-such-team")
    assert raised.value.team_id == "no-such-team"
    assert "no-such-team" in str(raised.value)
    assert isinstance(raised.value, DatabaseConstraintError)
    assert fake.snapshot() == before
    assert [call.query for call in fake.calls] == [repositories._GET_TEAM]


async def test_made_up_a_blank_alias_is_refused_before_any_database_call(
    fake: FakeConnection,
) -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        await add_team_alias(as_connection(fake), Source.FLASHSCORE, "  \t", ALPHA)
    assert fake.calls == []


async def test_made_up_an_alias_row_that_vanishes_is_a_typed_error_and_changes_nothing(
    fake: FakeConnection,
) -> None:
    conn = as_connection(fake)
    await add_team_alias(conn, Source.FLASHSCORE, "Alpha FC", ALPHA)
    fake.vanish_on_lookup = True
    with pytest.raises(DatabaseQueryError, match="try again"):
        await add_team_alias(conn, Source.FLASHSCORE, "Alpha FC", ALPHA)


# ---- bound parameters ----------------------------------------------------------------------------


async def test_made_up_a_hostile_alias_reaches_the_database_only_as_a_parameter() -> None:
    hostile_team = "t'); DROP TABLE public.teams; --"
    fake = FakeConnection(teams=(hostile_team, BETA))
    conn = as_connection(fake)
    assert await add_team_alias(conn, Source.FLASHSCORE, HOSTILE, hostile_team) is True
    assert await add_team_alias(conn, Source.FLASHSCORE, HOSTILE, hostile_team) is False
    with pytest.raises(AliasConflictError):
        await add_team_alias(conn, Source.FLASHSCORE, HOSTILE, BETA)
    rows = await list_aliases(conn)
    assert rows == [AliasRow(Source.FLASHSCORE, HOSTILE.strip(), hostile_team)]

    assert fake.calls, "the fake saw no call"
    for call in fake.calls:
        # The SQL text is one of the repository's own constants, with no value in it ...
        assert HOSTILE not in call.query
        assert hostile_team not in call.query
        assert "DROP TABLE" not in call.query
        # ... and the values travel as a tuple of parameters.
        assert call.params is None or isinstance(call.params, tuple)
    sent = [call.params for call in fake.calls if call.params]
    assert (Source.FLASHSCORE.value, HOSTILE.strip(), hostile_team) in sent


def test_every_alias_statement_uses_placeholders_and_no_formatting() -> None:
    statements = {
        "_INSERT_ALIAS": 3,
        "_GET_ALIAS_TEAM_ID": 2,
        "_GET_TEAM": 1,
        "_LIST_ALIASES": 0,
    }
    for name, expected in statements.items():
        text = getattr(repositories, name)
        assert text.count("%s") == expected, name
        assert "{" not in text and "}" not in text, name
        assert "'" not in text, name
