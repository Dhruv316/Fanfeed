"""The events repository (A14c step 2). Offline, no database.

WHAT IS TESTED. What the repository asks the database (fixed SQL texts, every value bound, a
constant number of statements), how it counts the answers, that a failing statement leaves as a
typed error with no driver text and no secret, that no removal path exists in the source, and
that the transaction is rolled back on an error. WHAT IS NOT TESTED. Whether PostgreSQL accepts
the SQL and writes only on a real change: that is
`tests/integration/test_match_events_repository_integration.py`. The fake is
`tests/fakes/transaction_connection.py`. All values are MADE UP.
"""

import inspect
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, cast

import psycopg
import psycopg.errors
import pytest
from psycopg.types.json import Jsonb

from fanfeed.db import match_events
from fanfeed.db.match_events import (
    MAX_APPLY_STATEMENTS,
    READ_QUERIES,
    EventApplyCounts,
    EventColumn,
    EventColumnChange,
    EventInsert,
    EventReinstate,
    EventUpdate,
    EventVoid,
    EventWrite,
    StoredEventRow,
    apply_event_writes,
    get_stored_events,
)
from fanfeed.domain.enums import CardColour, EventStatus, EventType, Source
from fanfeed.domain.errors import (
    DatabaseConstraintError,
    DatabaseError,
    DatabaseQueryError,
    DatabaseUnavailableError,
)
from tests.fakes.recording_connection import RecordedCall, as_connection
from tests.fakes.transaction_connection import TransactionConnection

NOW = datetime(2030, 1, 1, 10, 0, tzinfo=UTC)
INDIA = timezone(timedelta(hours=5, minutes=30))
SECRET_TEXT = "MADE UP secret value 4711"
SECRET_URL = "postgresql://made_up_user:made_up_pw_4711@made-up-host.invalid:5432/made_up_db"
MODULE_SOURCE = Path(inspect.getfile(match_events)).read_text(encoding="utf-8")


def payload_of(call: RecordedCall) -> Jsonb:
    """The one JSON parameter every statement carries."""
    assert isinstance(call.params, tuple)
    (payload,) = call.params
    assert isinstance(payload, Jsonb)
    return payload


def goal(key: str = "k-goal", match_id: str = "m-1") -> EventInsert:
    return EventInsert(
        match_id=match_id,
        dedupe_key=key,
        type=EventType.GOAL,
        minute=6,
        team_id="t-a",
        source=Source.FLASHSCORE,
        updated_at=NOW,
        player_name="Made Up Scorer",
        assist_player_name="Made Up Assist",
        source_event_id="made-up-incident",
    )


def update(key: str = "k-upd", *changes: EventColumnChange) -> EventUpdate:
    wanted = changes or (EventColumnChange(EventColumn.ASSIST_PLAYER_NAME, "Made Up Assist"),)
    return EventUpdate("m-1", key, Source.FLASHSCORE, wanted, NOW)


def void(key: str = "k-void") -> EventVoid:
    return EventVoid("m-1", key, Source.FLASHSCORE, NOW)


def reinstate(key: str = "k-back") -> EventReinstate:
    return EventReinstate("m-1", key, Source.FLASHSCORE, NOW)


def counted(sent: int, found: int, changed: int) -> list[dict[str, Any]]:
    return [{"sent": sent, "found": found, "changed": changed}]


def mixed_batch(copies: int) -> list[EventWrite]:
    writes: list[EventWrite] = []
    for n in range(copies):
        writes += [goal(f"i{n}"), update(f"u{n}"), void(f"v{n}"), reinstate(f"r{n}")]
    return writes


# ---- no removal path ---------------------------------------------------------------------------


def test_the_module_source_has_no_delete_and_no_truncate() -> None:
    assert not re.search(r"delete|truncate", MODULE_SOURCE, re.IGNORECASE)


def test_the_module_has_no_removal_function_and_no_removal_statement() -> None:
    names = [name for name, _ in inspect.getmembers(match_events)]
    assert not [n for n in names if re.search(r"delete|remove|drop|truncate|purge", n, re.I)]
    for name, text in inspect.getmembers(match_events, lambda v: isinstance(v, str)):
        if name.isupper() or name.lstrip("_").isupper():
            assert not re.search(r"\b(delete|truncate|drop)\b", text, re.IGNORECASE), name


def test_every_statement_writes_only_to_match_events() -> None:
    for name in ("_INSERT_EVENTS", "_UPDATE_EVENTS", "_VOID_EVENTS", "_REINSTATE_EVENTS"):
        text: str = getattr(match_events, name)
        targets = re.findall(r"(?:INSERT INTO|UPDATE)\s+([\w.]+)", text)
        assert targets == ["public.match_events"], name


# ---- the statements ----------------------------------------------------------------------------


def test_the_insert_statement_does_nothing_on_a_repeated_key() -> None:
    assert "ON CONFLICT (match_id, dedupe_key) DO NOTHING" in match_events._INSERT_EVENTS
    assert "DO UPDATE" not in match_events._INSERT_EVENTS
    assert "'valid'" in match_events._INSERT_EVENTS


@pytest.mark.parametrize("name", ["_UPDATE_EVENTS", "_VOID_EVENTS", "_REINSTATE_EVENTS"])
def test_every_change_statement_compares_inside_the_statement(name: str) -> None:
    text: str = getattr(match_events, name)
    assert "IS DISTINCT FROM" in text
    assert "ON CONFLICT" not in text


@pytest.mark.parametrize("name", ["_UPDATE_EVENTS", "_VOID_EVENTS", "_REINSTATE_EVENTS"])
def test_a_change_statement_never_sets_the_key_the_source_or_the_match(name: str) -> None:
    text: str = getattr(match_events, name)
    set_clause = text[text.index("SET ") : text.index("\n    FROM u")]
    assigned = re.findall(r"(?:^|,)\s*(\w+)\s*=", set_clause.replace("SET ", ",", 1), re.MULTILINE)
    assert assigned, name
    assert not {"match_id", "dedupe_key", "source", "id", "created_at"} & set(assigned)
    # The row is found by all three parts of its identity.
    for part in ("e.match_id = u.match_id", "e.dedupe_key = u.dedupe_key", "e.source = u.source"):
        assert part in text


def test_updated_at_moves_only_inside_a_statement_that_filters_on_a_real_change() -> None:
    for name in ("_UPDATE_EVENTS", "_VOID_EVENTS", "_REINSTATE_EVENTS"):
        text: str = getattr(match_events, name)
        assert text.count("updated_at = u.") == 1
        assert text.index("IS DISTINCT FROM") > text.index("updated_at = u.")


def test_no_statement_reads_the_database_clock() -> None:
    for name in dir(match_events):
        value = getattr(match_events, name)
        if name.startswith("_") and name.isupper() and isinstance(value, str):
            assert not re.search(r"\bnow\(|clock_timestamp|statement_timestamp", value, re.I)


def test_a_void_and_a_reinstate_change_the_status_and_the_time_together() -> None:
    assert "status = 'voided', voided_at = u.at" in match_events._VOID_EVENTS
    assert "status = 'valid', voided_at = NULL" in match_events._REINSTATE_EVENTS
    assert "e.status IS DISTINCT FROM 'voided'" in match_events._VOID_EVENTS
    assert "e.status IS DISTINCT FROM 'valid'" in match_events._REINSTATE_EVENTS


def test_the_read_asks_for_one_source_and_the_given_matches() -> None:
    text = match_events._GET_STORED_EVENTS
    assert "source = %s AND match_id = ANY(%s)" in text
    assert "ORDER BY match_id, minute, added_time NULLS FIRST, id" in text


# ---- empty input runs no query -----------------------------------------------------------------


async def test_an_empty_batch_runs_no_query_and_no_transaction() -> None:
    fake = TransactionConnection()
    counts = await apply_event_writes(as_connection(fake), [])
    assert counts == EventApplyCounts()
    assert fake.calls == []
    assert fake.transaction_log == []


async def test_an_empty_set_of_match_ids_runs_no_query() -> None:
    fake = TransactionConnection()
    assert await get_stored_events(as_connection(fake), Source.FLASHSCORE, []) == {}
    assert fake.calls == []


# ---- the number of statements is constant ------------------------------------------------------


def test_the_documented_constants() -> None:
    assert MAX_APPLY_STATEMENTS == 4
    assert READ_QUERIES == 1


@pytest.mark.parametrize("copies", [1, 5, 80])
async def test_a_mixed_batch_is_four_statements_whatever_its_size(copies: int) -> None:
    fake = TransactionConnection(
        [{"id": f"x{n}"} for n in range(copies)],
        counted(copies, copies, copies),  # voids
        counted(copies, copies, copies),  # reinstates
        counted(copies, copies, copies),  # updates
    )
    counts = await apply_event_writes(as_connection(fake), mixed_batch(copies))
    assert len(fake.calls) == MAX_APPLY_STATEMENTS
    assert [call.query for call in fake.calls] == [
        match_events._INSERT_EVENTS,
        match_events._VOID_EVENTS,
        match_events._REINSTATE_EVENTS,
        match_events._UPDATE_EVENTS,
    ]
    assert fake.transaction_log == ["begin", "commit"]
    assert counts == EventApplyCounts(
        inserted=copies, updated=copies, voided=copies, reinstated=copies
    )
    # Every row of the batch travels in ONE json parameter per statement.
    for call in fake.calls:
        assert isinstance(call.params, tuple)
        (payload,) = call.params
        assert isinstance(payload, Jsonb)
        assert len(payload.obj) == copies


@pytest.mark.parametrize(
    ("write", "query"),
    [
        (goal(), "_INSERT_EVENTS"),
        (update(), "_UPDATE_EVENTS"),
        (void(), "_VOID_EVENTS"),
        (reinstate(), "_REINSTATE_EVENTS"),
    ],
)
async def test_a_batch_of_one_kind_is_one_statement(write: EventWrite, query: str) -> None:
    answer = [{"id": "x"}] if isinstance(write, EventInsert) else counted(1, 1, 1)
    fake = TransactionConnection(answer)
    await apply_event_writes(as_connection(fake), [write])
    assert [call.query for call in fake.calls] == [getattr(match_events, query)]


async def test_the_read_is_one_query_for_one_or_many_matches() -> None:
    for ids in (["m-1"], [f"m-{n}" for n in range(10)]):
        fake = TransactionConnection([])
        await get_stored_events(as_connection(fake), Source.SCORES365, ids)
        assert len(fake.calls) == READ_QUERIES
        assert fake.calls[0].params == ("scores365", ids)


# ---- what the answers become -------------------------------------------------------------------


async def test_the_counts_are_split_into_written_unchanged_and_not_found() -> None:
    fake = TransactionConnection(
        [{"id": "a"}, {"id": "b"}],  # 2 of 5 inserts created a row
        counted(2, 2, 0),  # 2 voids: both found, none written
        counted(1, 0, 0),  # 1 reinstate: not found
        counted(4, 3, 1),  # 4 updates: 3 found, 1 written, 1 not found
    )
    writes: list[EventWrite] = [goal(f"i{n}") for n in range(5)]
    writes += [update(f"u{n}") for n in range(4)]
    writes += [void("v0"), void("v1"), reinstate("r0")]
    counts = await apply_event_writes(as_connection(fake), writes)
    assert counts == EventApplyCounts(
        inserted=2, updated=1, voided=0, reinstated=0, unchanged=3 + 2 + 2, not_found=1 + 1
    )
    assert counts.written == 3
    assert counts.total == len(writes) == 12


def test_counts_add_up() -> None:
    one = EventApplyCounts(inserted=1, unchanged=2)
    two = EventApplyCounts(voided=3, not_found=1)
    assert one + two == EventApplyCounts(inserted=1, voided=3, unchanged=2, not_found=1)


# ---- the payload -------------------------------------------------------------------------------


async def test_the_insert_payload_holds_every_field_with_enum_values_and_utc_time() -> None:
    fake = TransactionConnection([])
    write = EventInsert(
        match_id="m-1",
        dedupe_key="k-1",
        type=EventType.CARD,
        minute=90,
        added_time=5,
        team_id="t-a",
        source=Source.SCORES365,
        updated_at=NOW.astimezone(INDIA),
        player_name="Made Up Booked",
        colour=CardColour.YELLOW,
    )
    await apply_event_writes(as_connection(fake), [write])
    payload = payload_of(fake.calls[0])
    assert payload.obj == [
        {
            "match_id": "m-1",
            "dedupe_key": "k-1",
            "type": "card",
            "minute": 90,
            "added_time": 5,
            "team_id": "t-a",
            "player_name": "Made Up Booked",
            "assist_player_name": None,
            "colour": "yellow",
            "player_on_name": None,
            "player_off_name": None,
            "source": "scores365",
            "source_event_id": None,
            "raw_kind": None,
            "updated_at": "2030-01-01T10:00:00+00:00",
        }
    ]


async def test_the_update_payload_marks_only_the_listed_columns_and_keeps_none_as_a_value() -> None:
    fake = TransactionConnection(counted(1, 1, 1))
    write = update(
        "k-1",
        EventColumnChange(EventColumn.ASSIST_PLAYER_NAME, None),
        EventColumnChange(EventColumn.MINUTE, 7),
        EventColumnChange(EventColumn.COLOUR, CardColour.RED),
    )
    await apply_event_writes(as_connection(fake), [write])
    payload = payload_of(fake.calls[0])
    (row,) = payload.obj
    assert row["set_assist_player_name"] is True and row["assist_player_name"] is None
    assert row["set_minute"] is True and row["minute"] == 7
    assert row["set_colour"] is True and row["colour"] == "red"
    for column in EventColumn:
        if column.value not in {"assist_player_name", "minute", "colour"}:
            assert row[f"set_{column.value}"] is False and row[column.value] is None
    assert (row["match_id"], row["dedupe_key"], row["source"]) == ("m-1", "k-1", "flashscore")
    assert row["updated_at"] == "2030-01-01T10:00:00+00:00"


async def test_a_void_and_a_reinstate_carry_the_time_passed_in_as_utc() -> None:
    fake = TransactionConnection(counted(1, 1, 1), counted(1, 1, 1))
    at = datetime(2030, 1, 1, 15, 30, tzinfo=INDIA)
    writes: list[EventWrite] = [
        EventVoid("m-1", "k-1", Source.FLASHSCORE, at),
        EventReinstate("m-1", "k-2", Source.FLASHSCORE, at),
    ]
    await apply_event_writes(as_connection(fake), writes)
    for call in fake.calls:
        payload = payload_of(call)
        assert [row["at"] for row in payload.obj] == ["2030-01-01T10:00:00+00:00"]


def stored_row(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": "e-1",
        "match_id": "m-1",
        "dedupe_key": "k-1",
        "type": "goal",
        "status": "valid",
        "voided_at": None,
        "minute": 6,
        "added_time": None,
        "team_id": "t-a",
        "player_name": "Made Up Scorer",
        "assist_player_name": None,
        "colour": None,
        "player_on_name": None,
        "player_off_name": None,
        "source_event_id": "made-up-incident",
        "raw_kind": None,
        "source": "flashscore",
    }
    row.update(overrides)
    return row


async def test_the_read_gives_typed_rows_grouped_by_match_in_the_order_it_got_them() -> None:
    voided_at = NOW
    rows = [
        stored_row(id="e-1", match_id="m-1"),
        stored_row(
            id="e-2",
            match_id="m-1",
            dedupe_key="k-2",
            type="card",
            colour="yellow",
            player_name="Made Up Booked",
            status="voided",
            voided_at=voided_at,
        ),
        stored_row(
            id="e-3",
            match_id="m-2",
            dedupe_key="k-3",
            type="substitution",
            player_name=None,
            player_on_name="Made Up On",
            player_off_name="Made Up Off",
        ),
    ]
    fake = TransactionConnection(rows)
    found = await get_stored_events(as_connection(fake), Source.FLASHSCORE, ["m-1", "m-2", "m-3"])
    assert list(found) == ["m-1", "m-2"]  # m-3 has no events: absent
    first, second = found["m-1"]
    assert isinstance(first, StoredEventRow)
    assert (first.id, first.type, first.status, first.source) == (
        "e-1",
        EventType.GOAL,
        EventStatus.VALID,
        Source.FLASHSCORE,
    )
    assert second.colour is CardColour.YELLOW and second.status is EventStatus.VOIDED
    assert second.voided_at == voided_at
    (sub,) = found["m-2"]
    assert (sub.player_on_name, sub.player_off_name) == ("Made Up On", "Made Up Off")
    assert sub.source_event_id == "made-up-incident" and sub.raw_kind is None
    # a repeated match id is asked once
    again = TransactionConnection([])
    await get_stored_events(as_connection(again), Source.FLASHSCORE, ["m-1", "m-1", "m-2"])
    assert again.calls[0].params == ("flashscore", ["m-1", "m-2"])


# ---- input checks before any query -------------------------------------------------------------


@pytest.mark.parametrize(
    "writes",
    [
        [goal("k"), goal("k")],
        [goal("k"), void("k")],
        [update("k"), reinstate("k")],
        [void("k"), void("k")],
    ],
)
async def test_the_same_event_twice_in_one_batch_is_refused_before_any_query(
    writes: list[EventWrite],
) -> None:
    fake = TransactionConnection()
    with pytest.raises(ValueError, match="twice"):
        await apply_event_writes(as_connection(fake), writes)
    assert fake.calls == [] and fake.transaction_log == []


async def test_the_same_key_in_two_matches_is_two_events() -> None:
    fake = TransactionConnection([{"id": "a"}, {"id": "b"}])
    writes: list[EventWrite] = [goal("k", "m-1"), goal("k", "m-2")]
    counts = await apply_event_writes(as_connection(fake), writes)
    assert counts.inserted == 2


BAD_BUILDS: list[tuple[str, Callable[[], object]]] = [
    (
        "naive updated_at",
        lambda: EventInsert(
            "m", "k", EventType.GOAL, 1, "t", Source.FLASHSCORE, datetime(2030, 1, 1)
        ),
    ),
    ("blank match id", lambda: goal(match_id="")),
    ("blank key", lambda: goal(key="")),
    (
        "float minute",
        lambda: EventInsert("m", "k", EventType.GOAL, cast(Any, 1.5), "t", Source.FLASHSCORE, NOW),
    ),
    (
        "bool minute",
        lambda: EventInsert("m", "k", EventType.GOAL, True, "t", Source.FLASHSCORE, NOW),
    ),
    ("naive void time", lambda: EventVoid("m", "k", Source.FLASHSCORE, datetime(2030, 1, 1))),
    (
        "naive reinstate time",
        lambda: EventReinstate("m", "k", Source.FLASHSCORE, datetime(2030, 1, 1)),
    ),
    ("void without key", lambda: EventVoid("m", "", Source.FLASHSCORE, NOW)),
    ("update without changes", lambda: EventUpdate("m", "k", Source.FLASHSCORE, (), NOW)),
    (
        "update naming a column twice",
        lambda: EventUpdate(
            "m",
            "k",
            Source.FLASHSCORE,
            (EventColumnChange(EventColumn.MINUTE, 1), EventColumnChange(EventColumn.MINUTE, 2)),
            NOW,
        ),
    ),
    (
        "update with naive time",
        lambda: EventUpdate(
            "m",
            "k",
            Source.FLASHSCORE,
            (EventColumnChange(EventColumn.MINUTE, 1),),
            datetime(2030, 1, 1),
        ),
    ),
    ("text in a minute", lambda: EventColumnChange(EventColumn.MINUTE, "7")),
    ("number in a name", lambda: EventColumnChange(EventColumn.PLAYER_NAME, 7)),
    ("plain text as a kind", lambda: EventColumnChange(EventColumn.TYPE, "goal")),
    ("plain text as a colour", lambda: EventColumnChange(EventColumn.COLOUR, "red")),
    ("a kind as a name", lambda: EventColumnChange(EventColumn.PLAYER_NAME, EventType.GOAL)),
]


@pytest.mark.parametrize(("name", "build"), BAD_BUILDS, ids=[name for name, _ in BAD_BUILDS])
def test_a_badly_built_write_is_refused_when_it_is_built(
    name: str, build: Callable[[], object]
) -> None:
    with pytest.raises(ValueError):
        build()


def test_the_table_decides_about_values_it_can_check_itself() -> None:
    # A negative minute or a missing player is NOT refused here: the table rejects it (CHECK).
    EventInsert("m", "k", EventType.GOAL, -1, "t", Source.FLASHSCORE, NOW)
    EventColumnChange(EventColumn.MINUTE, -3)
    EventColumnChange(EventColumn.MINUTE, None)


# ---- errors ------------------------------------------------------------------------------------


def error_writes() -> list[EventWrite]:
    return [goal("i"), update("u"), void("v"), reinstate("r")]


@pytest.mark.parametrize("which", ["read", "apply"])
async def test_a_constraint_error_is_typed_and_has_no_driver_text(which: str) -> None:
    fake = TransactionConnection()
    fake.fail_with = psycopg.errors.CheckViolation(f"Failing row contains ({SECRET_TEXT})")
    with pytest.raises(DatabaseConstraintError) as raised:
        if which == "read":
            await get_stored_events(as_connection(fake), Source.FLASHSCORE, ["m-1"])
        else:
            await apply_event_writes(as_connection(fake), error_writes())
    assert SECRET_TEXT not in str(raised.value) and SECRET_TEXT not in repr(raised.value)
    assert raised.value.__suppress_context__ is True


async def test_a_unique_violation_is_typed_without_the_key_text() -> None:
    fake = TransactionConnection()
    fake.fail_with = psycopg.errors.UniqueViolation(f"Key (dedupe_key)=({SECRET_TEXT}) exists")
    with pytest.raises(DatabaseConstraintError) as raised:
        await apply_event_writes(as_connection(fake), [goal()])
    assert SECRET_TEXT not in str(raised.value)


async def test_another_driver_error_is_a_typed_query_error() -> None:
    fake = TransactionConnection()
    fake.fail_with = psycopg.errors.SyntaxError(f"near {SECRET_TEXT}")
    with pytest.raises(DatabaseQueryError) as raised:
        await apply_event_writes(as_connection(fake), [void()])
    assert SECRET_TEXT not in str(raised.value)


async def test_a_connection_error_is_typed_and_a_url_in_it_is_redacted() -> None:
    fake = TransactionConnection()
    fake.fail_with = psycopg.OperationalError(f"could not connect to {SECRET_URL}")
    with pytest.raises(DatabaseUnavailableError) as raised:
        await apply_event_writes(as_connection(fake), [reinstate()])
    text = f"{raised.value!s} {raised.value!r}"
    for secret in (SECRET_URL, "made_up_pw_4711", "made_up_user", "made-up-host.invalid"):
        assert secret not in text


async def test_a_failing_statement_rolls_the_transaction_back_and_stops_the_batch() -> None:
    fake = TransactionConnection([{"id": "a"}])
    original = fake.run
    seen: list[str] = []

    def fail_on_the_second(query: str, params: object) -> list[dict[str, Any]]:
        seen.append(query)
        if len(seen) == 2:
            raise psycopg.errors.CheckViolation(SECRET_TEXT)
        return original(query, params)

    fake.run = fail_on_the_second  # type: ignore[method-assign]
    with pytest.raises(DatabaseError):
        await apply_event_writes(as_connection(fake), error_writes())
    assert fake.transaction_log == ["begin", "rollback"]
    assert seen == [match_events._INSERT_EVENTS, match_events._VOID_EVENTS]  # nothing after it


async def test_our_own_database_errors_pass_through_unchanged() -> None:
    own = DatabaseQueryError("made up own error")
    fake = TransactionConnection()
    fake.fail_with = own
    with pytest.raises(DatabaseQueryError) as raised:
        await apply_event_writes(as_connection(fake), [goal()])
    assert raised.value is own
