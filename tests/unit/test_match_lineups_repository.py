"""The lineups repository (A14a). Offline, no database.

WHAT IS TESTED: the fixed SQL texts, a CONSTANT number of statements, the counts, typed errors
without driver text, the single removal statement, the roll back. NOT TESTED here: whether
PostgreSQL accepts the SQL and writes only on a real change
(`tests/integration/test_match_lineups_integration.py`). All values are MADE UP.
"""

import inspect
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
import psycopg.errors
import pytest
from psycopg.types.json import Jsonb

from fanfeed.db import lineup_store, match_lineups
from fanfeed.db.match_lineups import (
    MAX_APPLY_STATEMENTS,
    READ_QUERIES,
    LineupApplyCounts,
    LineupColumn,
    LineupColumnChange,
    LineupInsert,
    LineupRemoval,
    LineupUpdate,
    LineupWrite,
    StoredLineupRow,
    apply_lineup_writes,
    get_stored_lineups,
)
from fanfeed.domain.enums import LineupRole, Source
from fanfeed.domain.errors import (
    DatabaseConstraintError,
    DatabaseError,
    DatabaseQueryError,
    DatabaseUnavailableError,
)
from tests.fakes.recording_connection import as_connection
from tests.fakes.transaction_connection import TransactionConnection

NOW = datetime(2030, 1, 1, 10, 0, tzinfo=UTC)
SECRET_TEXT = "MADE UP secret value 4711"
SECRET_URL = "postgresql://made_up_user:made_up_pw_4711@made-up-host.invalid:5432/made_up_db"
MODULE_SOURCE = Path(inspect.getfile(match_lineups)).read_text(encoding="utf-8")


def insert(key: str = "k-1", match_id: str = "m-1") -> LineupInsert:
    return LineupInsert(
        match_id=match_id,
        team_id="t-a",
        lineup_key=key,
        player_name="Made Up Player",
        role=LineupRole.STARTER,
        source=Source.FLASHSCORE,
        updated_at=NOW,
        shirt_number=7,
        position="Goalkeeper",
        source_player_id=key,
    )


def update(key: str = "k-u", *changes: LineupColumnChange) -> LineupUpdate:
    wanted = changes or (LineupColumnChange(LineupColumn.SHIRT_NUMBER, 9),)
    return LineupUpdate("m-1", "t-a", key, Source.FLASHSCORE, wanted, NOW)


def removal(key: str = "k-r") -> LineupRemoval:
    return LineupRemoval("m-1", "t-a", key, Source.FLASHSCORE)


def counted(sent: int, found: int, changed: int) -> list[dict[str, Any]]:
    return [{"sent": sent, "found": found, "changed": changed}]


def mixed(copies: int) -> list[LineupWrite]:
    writes: list[LineupWrite] = []
    for n in range(copies):
        writes += [insert(f"i{n}"), update(f"u{n}"), removal(f"r{n}")]
    return writes


def payload_of(call: Any) -> Jsonb:
    (payload,) = call.params
    assert isinstance(payload, Jsonb)
    return payload


# ---- the single removal statement --------------------------------------------------------------


def test_the_module_has_exactly_one_removal_statement_in_exactly_one_function() -> None:
    hits = re.findall(r"\b(delete|truncate|drop)\b", MODULE_SOURCE, re.IGNORECASE)
    assert [h.upper() for h in hits] == ["DELETE"]
    assert "DELETE FROM public.match_lineups" in match_lineups._REMOVE_LINEUPS
    users = [
        name
        for name, member in inspect.getmembers(match_lineups, inspect.isfunction)
        if "_REMOVE_LINEUPS" in inspect.getsource(member)
    ]
    assert users == ["_remove_entries"]
    for other in (_ for n, _ in vars(match_lineups).items() if n.startswith("_") and n.isupper()):
        if other is not match_lineups._REMOVE_LINEUPS and isinstance(other, str):
            assert "DELETE" not in other.upper()


def test_no_other_module_of_the_lineup_path_can_take_a_row_away() -> None:
    for module in (lineup_store,):
        text = Path(inspect.getfile(module)).read_text(encoding="utf-8")
        assert not re.search(r"\b(delete|truncate|drop)\b", text, re.IGNORECASE)
    save = Path("src/fanfeed/pipeline/save_lineups.py").read_text(encoding="utf-8")
    assert not re.search(r"\b(delete|truncate|drop)\b", save, re.IGNORECASE)
    assert not re.search(r"\bexecute\b|psycopg", save)


def test_every_statement_names_only_the_lineups_table_and_binds_its_values() -> None:
    for name in ("_INSERT_LINEUPS", "_UPDATE_LINEUPS", "_REMOVE_LINEUPS", "_GET_STORED_LINEUPS"):
        text: str = getattr(match_lineups, name)
        assert "%s" in text
        assert set(re.findall(r"public\.(\w+)", text)) == {"match_lineups"}, name


# ---- the statements ----------------------------------------------------------------------------


def test_the_insert_does_nothing_on_a_repeated_key() -> None:
    text = match_lineups._INSERT_LINEUPS
    assert "ON CONFLICT (match_id, source, team_id, lineup_key) DO NOTHING" in text
    assert "DO UPDATE" not in text


def test_the_update_compares_inside_the_statement_and_never_sets_the_identity() -> None:
    text = match_lineups._UPDATE_LINEUPS
    assert text.count("IS DISTINCT FROM") == 4
    set_clause = text[text.index("SET ") : text.index("\n    FROM u")]
    assigned = set(re.findall(r"^\s*(?:SET )?(\w+) =", set_clause, re.MULTILINE))
    assert assigned == {"player_name", "role", "shirt_number", "position", "updated_at"}
    for part in (
        "l.match_id = u.match_id",
        "l.team_id = u.team_id",
        "l.lineup_key = u.lineup_key",
        "l.source = u.source",
    ):
        assert part in text
    assert text.count("updated_at = u.updated_at") == 1
    assert text.index("IS DISTINCT FROM") > text.index("updated_at = u.updated_at")


def test_the_removal_is_found_by_the_whole_identity() -> None:
    text = match_lineups._REMOVE_LINEUPS
    for part in (
        "l.match_id = u.match_id",
        "l.team_id = u.team_id",
        "l.lineup_key = u.lineup_key",
        "l.source = u.source",
    ):
        assert part in text


def test_no_statement_reads_the_database_clock() -> None:
    for name in dir(match_lineups):
        value = getattr(match_lineups, name)
        if name.startswith("_") and name.isupper() and isinstance(value, str):
            assert not re.search(r"\bnow\(|clock_timestamp|statement_timestamp", value, re.I)


def test_the_read_asks_for_one_source_and_the_given_matches_in_the_apps_order() -> None:
    text = match_lineups._GET_STORED_LINEUPS
    assert "source = %s AND match_id = ANY(%s)" in text
    assert "ORDER BY match_id, team_id, role DESC, shirt_number NULLS LAST, id" in text


# ---- constant number of statements -------------------------------------------------------------


def test_the_documented_constants() -> None:
    assert MAX_APPLY_STATEMENTS == 3 and READ_QUERIES == 1


async def test_an_empty_batch_and_an_empty_read_run_no_query() -> None:
    fake = TransactionConnection()
    assert await apply_lineup_writes(as_connection(fake), []) == LineupApplyCounts()
    assert await get_stored_lineups(as_connection(fake), Source.FLASHSCORE, []) == {}
    assert fake.calls == [] and fake.transaction_log == []


@pytest.mark.parametrize("copies", [1, 5, 80, 400])
async def test_a_mixed_batch_is_three_statements_whatever_its_size(copies: int) -> None:
    fake = TransactionConnection(
        counted(copies, copies, copies),  # removals
        counted(copies, copies, copies),  # updates
        [{"id": f"x{n}"} for n in range(copies)],  # inserts
    )
    counts = await apply_lineup_writes(as_connection(fake), mixed(copies))
    assert len(fake.calls) == MAX_APPLY_STATEMENTS
    # Removals first (they free numbers), then updates, then inserts.
    assert [c.query for c in fake.calls] == [
        match_lineups._REMOVE_LINEUPS,
        match_lineups._UPDATE_LINEUPS,
        match_lineups._INSERT_LINEUPS,
    ]
    assert fake.transaction_log == ["begin", "commit"]
    assert counts == LineupApplyCounts(inserted=copies, updated=copies, removed=copies)
    for call in fake.calls:
        assert len(payload_of(call).obj) == copies


@pytest.mark.parametrize(
    ("write", "query"),
    [(insert(), "_INSERT_LINEUPS"), (update(), "_UPDATE_LINEUPS"), (removal(), "_REMOVE_LINEUPS")],
)
async def test_a_batch_of_one_kind_is_one_statement(write: LineupWrite, query: str) -> None:
    fake = TransactionConnection(
        [{"id": "x"}] if isinstance(write, LineupInsert) else counted(1, 1, 1)
    )
    await apply_lineup_writes(as_connection(fake), [write])
    assert [c.query for c in fake.calls] == [getattr(match_lineups, query)]


async def test_the_read_is_one_query_for_one_or_many_matches() -> None:
    for ids in (["m-1"], [f"m-{n}" for n in range(12)]):
        fake = TransactionConnection([])
        await get_stored_lineups(as_connection(fake), Source.SCORES365, ids)
        assert len(fake.calls) == READ_QUERIES
        assert fake.calls[0].params == ("scores365", ids)


# ---- counts and payloads -----------------------------------------------------------------------


async def test_counts_split_written_unchanged_and_not_found() -> None:
    fake = TransactionConnection(
        counted(3, 2, 1),  # 3 removals: 2 found, 1 taken away, 1 not found
        counted(4, 3, 1),  # 4 updates: 3 found, 1 written, 1 not found
        [{"id": "a"}, {"id": "b"}],  # 5 inserts: 2 created
    )
    writes: list[LineupWrite] = [removal(f"r{n}") for n in range(3)]
    writes += [update(f"u{n}") for n in range(4)]
    writes += [insert(f"i{n}") for n in range(5)]
    counts = await apply_lineup_writes(as_connection(fake), writes)
    assert counts == LineupApplyCounts(
        inserted=2, updated=1, removed=1, unchanged=1 + 2 + 3, not_found=1 + 1
    )
    assert counts.written == 4 and counts.total == len(writes) == 12


async def test_the_insert_payload_holds_every_field_with_enum_values_and_utc_time() -> None:
    fake = TransactionConnection([])
    await apply_lineup_writes(as_connection(fake), [insert("pid")])
    assert payload_of(fake.calls[0]).obj == [
        {
            "match_id": "m-1",
            "team_id": "t-a",
            "lineup_key": "pid",
            "player_name": "Made Up Player",
            "source_player_id": "pid",
            "role": "starter",
            "shirt_number": 7,
            "position": "Goalkeeper",
            "source": "flashscore",
            "updated_at": "2030-01-01T10:00:00+00:00",
        }
    ]


async def test_the_update_payload_marks_only_the_listed_columns_and_keeps_none_as_a_value() -> None:
    fake = TransactionConnection(counted(1, 1, 1))
    write = update(
        "k-1",
        LineupColumnChange(LineupColumn.POSITION, None),
        LineupColumnChange(LineupColumn.ROLE, LineupRole.BENCH),
    )
    await apply_lineup_writes(as_connection(fake), [write])
    (row,) = payload_of(fake.calls[0]).obj
    assert row["set_position"] is True and row["position"] is None
    assert row["set_role"] is True and row["role"] == "bench"
    assert row["set_shirt_number"] is False and row["shirt_number"] is None
    assert row["set_player_name"] is False
    assert (row["match_id"], row["team_id"], row["lineup_key"], row["source"]) == (
        "m-1",
        "t-a",
        "k-1",
        "flashscore",
    )


async def test_the_read_gives_typed_rows_grouped_by_match() -> None:
    def row(**o: Any) -> dict[str, Any]:
        base: dict[str, Any] = {
            "id": "l-1",
            "match_id": "m-1",
            "team_id": "t-a",
            "lineup_key": "k-1",
            "player_name": "Made Up",
            "source_player_id": "k-1",
            "role": "starter",
            "shirt_number": 7,
            "position": None,
            "source": "flashscore",
        }
        return {**base, **o}

    fake = TransactionConnection(
        [row(), row(id="l-2", lineup_key="k-2", role="bench"), row(id="l-3", match_id="m-2")]
    )
    found = await get_stored_lineups(as_connection(fake), Source.FLASHSCORE, ["m-1", "m-2", "m-3"])
    assert list(found) == ["m-1", "m-2"]
    first, second = found["m-1"]
    assert isinstance(first, StoredLineupRow) and first.role is LineupRole.STARTER
    assert second.role is LineupRole.BENCH and second.source is Source.FLASHSCORE


# ---- input checks before any query -------------------------------------------------------------


@pytest.mark.parametrize(
    "writes",
    [
        [insert("k"), insert("k")],
        [insert("k"), removal("k")],
        [update("k"), removal("k")],
        [removal("k"), removal("k")],
    ],
)
async def test_the_same_entry_twice_is_refused_before_any_query(writes: list[LineupWrite]) -> None:
    fake = TransactionConnection()
    with pytest.raises(ValueError, match="twice"):
        await apply_lineup_writes(as_connection(fake), writes)
    assert fake.calls == [] and fake.transaction_log == []


BAD_BUILDS: list[tuple[str, Callable[[], object]]] = [
    (
        "naive time",
        lambda: LineupInsert(
            "m", "t", "k", "N", LineupRole.BENCH, Source.FLASHSCORE, datetime(2030, 1, 1)
        ),
    ),
    ("blank match", lambda: insert(match_id="")),
    ("blank key", lambda: insert(key="")),
    ("blank team", lambda: LineupRemoval("m", "", "k", Source.FLASHSCORE)),
    (
        "bool shirt",
        lambda: LineupInsert(
            "m", "t", "k", "N", LineupRole.BENCH, Source.FLASHSCORE, NOW, shirt_number=True
        ),
    ),
    ("update without changes", lambda: LineupUpdate("m", "t", "k", Source.FLASHSCORE, (), NOW)),
    (
        "update naive time",
        lambda: LineupUpdate(
            "m",
            "t",
            "k",
            Source.FLASHSCORE,
            (LineupColumnChange(LineupColumn.POSITION, "x"),),
            datetime(2030, 1, 1),
        ),
    ),
    (
        "column twice",
        lambda: LineupUpdate(
            "m",
            "t",
            "k",
            Source.FLASHSCORE,
            (
                LineupColumnChange(LineupColumn.POSITION, "x"),
                LineupColumnChange(LineupColumn.POSITION, "y"),
            ),
            NOW,
        ),
    ),
    ("text shirt", lambda: LineupColumnChange(LineupColumn.SHIRT_NUMBER, "7")),
    ("number name", lambda: LineupColumnChange(LineupColumn.PLAYER_NAME, 7)),
    ("plain role", lambda: LineupColumnChange(LineupColumn.ROLE, "starter")),
    ("empty name", lambda: LineupColumnChange(LineupColumn.PLAYER_NAME, None)),
    ("empty role", lambda: LineupColumnChange(LineupColumn.ROLE, None)),
    ("role as position", lambda: LineupColumnChange(LineupColumn.POSITION, LineupRole.BENCH)),
]


@pytest.mark.parametrize(("name", "build"), BAD_BUILDS, ids=[n for n, _ in BAD_BUILDS])
def test_a_badly_built_write_is_refused_when_it_is_built(
    name: str, build: Callable[[], object]
) -> None:
    with pytest.raises(ValueError):
        build()


def test_the_table_decides_about_values_it_checks_itself() -> None:
    LineupInsert("m", "t", "k", "N", LineupRole.BENCH, Source.FLASHSCORE, NOW, shirt_number=100)
    LineupColumnChange(LineupColumn.SHIRT_NUMBER, -3)


# ---- errors ------------------------------------------------------------------------------------


@pytest.mark.parametrize("which", ["read", "apply"])
async def test_a_constraint_error_is_typed_and_has_no_driver_text(which: str) -> None:
    fake = TransactionConnection()
    fake.fail_with = psycopg.errors.CheckViolation(f"Failing row contains ({SECRET_TEXT})")
    with pytest.raises(DatabaseConstraintError) as raised:
        if which == "read":
            await get_stored_lineups(as_connection(fake), Source.FLASHSCORE, ["m-1"])
        else:
            await apply_lineup_writes(as_connection(fake), mixed(2))
    assert SECRET_TEXT not in str(raised.value) and SECRET_TEXT not in repr(raised.value)
    assert raised.value.__suppress_context__ is True


async def test_a_unique_violation_on_a_shirt_number_is_typed_without_the_value() -> None:
    fake = TransactionConnection()
    fake.fail_with = psycopg.errors.UniqueViolation(f"Key (shirt_number)=({SECRET_TEXT}) exists")
    with pytest.raises(DatabaseConstraintError) as raised:
        await apply_lineup_writes(as_connection(fake), [insert()])
    assert SECRET_TEXT not in str(raised.value)


async def test_another_driver_error_is_a_typed_query_error() -> None:
    fake = TransactionConnection()
    fake.fail_with = psycopg.errors.SyntaxError(f"near {SECRET_TEXT}")
    with pytest.raises(DatabaseQueryError) as raised:
        await apply_lineup_writes(as_connection(fake), [removal()])
    assert SECRET_TEXT not in str(raised.value)


async def test_a_connection_error_is_typed_and_a_url_in_it_is_redacted() -> None:
    fake = TransactionConnection()
    fake.fail_with = psycopg.OperationalError(f"could not connect to {SECRET_URL}")
    with pytest.raises(DatabaseUnavailableError) as raised:
        await apply_lineup_writes(as_connection(fake), [update()])
    text = f"{raised.value!s} {raised.value!r}"
    for secret in (SECRET_URL, "made_up_pw_4711", "made_up_user", "made-up-host.invalid"):
        assert secret not in text


async def test_a_failing_statement_rolls_the_transaction_back_and_stops_the_batch() -> None:
    fake = TransactionConnection(counted(1, 1, 1))
    original = fake.run
    seen: list[str] = []

    def fail_on_the_second(query: str, params: object) -> list[dict[str, Any]]:
        seen.append(query)
        if len(seen) == 2:
            raise psycopg.errors.CheckViolation(SECRET_TEXT)
        return original(query, params)

    fake.run = fail_on_the_second  # type: ignore[method-assign]
    with pytest.raises(DatabaseError):
        await apply_lineup_writes(as_connection(fake), mixed(2))
    assert fake.transaction_log == ["begin", "rollback"]
    assert seen == [match_lineups._REMOVE_LINEUPS, match_lineups._UPDATE_LINEUPS]


async def test_our_own_database_errors_pass_through_unchanged() -> None:
    own = DatabaseQueryError("made up own error")
    fake = TransactionConnection()
    fake.fail_with = own
    with pytest.raises(DatabaseQueryError) as raised:
        await apply_lineup_writes(as_connection(fake), [insert()])
    assert raised.value is own


async def test_the_database_store_only_forwards_to_the_repository() -> None:
    fake = TransactionConnection([])
    store = lineup_store.DatabaseLineupStore(as_connection(fake))
    assert await store.read_lineups(Source.FLASHSCORE, ["m-1"]) == {}
    assert await store.apply_writes([]) == LineupApplyCounts()
    assert len(fake.calls) == 1
