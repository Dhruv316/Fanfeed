"""`list_matches_for_planning` (A09 part 3.1). Offline, no database.

WHAT IS TESTED. What the function asks the database (ONE fixed SELECT with bound parameters
only), the range it computes, what it does with the answer (the A02 `Match`, the source id or
None, the order of the rows) and which typed error it raises with no driver text in it.
WHAT IS NOT TESTED. Whether PostgreSQL applies the range rule, the OR with live and half time,
the join and the order: that is `tests/integration/test_planning_matches_integration.py`.
The fake is `tests/fakes/recording_connection.py`. All values here are MADE UP.
"""

import hashlib
import re
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import psycopg
import psycopg.errors
import pytest

from fanfeed.db import planning_matches
from fanfeed.db.planning_matches import (
    DEFAULT_PLANNING_SLACK,
    PLANNING_QUERY_COUNT,
    PlanningMatch,
    list_matches_for_planning,
    planning_range,
)
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import (
    DatabaseQueryError,
    DatabaseTimeoutError,
    DatabaseUnavailableError,
)
from tests.fakes.recording_connection import RecordingConnection, as_connection

NOW = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)
CAP = timedelta(hours=3)
GRACE = timedelta(minutes=15)
LOOKAHEAD = timedelta(hours=48)
HOSTILE = 'MADE UP x\'); DROP TABLE public.matches; -- "q" %s %(n)s \\ ; SELECT 1'
SECRET_TEXT = "MADE UP secret value 4711"
INDIA = timezone(timedelta(hours=5, minutes=30))
ROOT = Path(__file__).resolve().parents[2]


def made_up_row(
    match_id: str,
    *,
    kickoff: datetime = NOW,
    status: str = "not_started",
    flashscore_match_id: str | None = "made-up-fs-1",
    league_id: str = "made-up-league",
) -> dict[str, Any]:
    return {
        "id": match_id,
        "league_id": league_id,
        "kickoff": kickoff,
        "home_team_id": "made-up-team-a",
        "away_team_id": "made-up-team-b",
        "status": status,
        "minute": None,
        "added_time": None,
        "home_score": None,
        "away_score": None,
        "source": "flashscore",
        "updated_at": NOW,
        "flashscore_match_id": flashscore_match_id,
    }


async def run(fake: RecordingConnection, now: datetime = NOW) -> tuple[PlanningMatch, ...]:
    return await list_matches_for_planning(
        as_connection(fake), now=now, hard_cap=CAP, grace=GRACE, lookahead=LOOKAHEAD
    )


# --- the range -------------------------------------------------------------------------------


def test_made_up_range_is_now_minus_cap_grace_slack_to_now_plus_lookahead() -> None:
    start, end = planning_range(NOW, hard_cap=CAP, grace=GRACE, lookahead=LOOKAHEAD)
    assert start == NOW - CAP - GRACE - timedelta(minutes=5)
    assert end == NOW + LOOKAHEAD


def test_the_slack_default_is_five_minutes_and_can_be_changed() -> None:
    assert timedelta(minutes=5) == DEFAULT_PLANNING_SLACK
    start, _end = planning_range(
        NOW, hard_cap=CAP, grace=GRACE, lookahead=LOOKAHEAD, slack=timedelta(0)
    )
    assert start == NOW - CAP - GRACE


def test_range_is_in_utc_for_an_aware_now_in_another_zone() -> None:
    local = NOW.astimezone(INDIA)
    start, end = planning_range(local, hard_cap=CAP, grace=GRACE, lookahead=LOOKAHEAD)
    assert (start.utcoffset(), end.utcoffset()) == (timedelta(0), timedelta(0))
    assert (start, end) == planning_range(NOW, hard_cap=CAP, grace=GRACE, lookahead=LOOKAHEAD)


@pytest.mark.parametrize("name", ["hard_cap", "grace", "lookahead", "slack"])
def test_a_negative_duration_is_refused(name: str) -> None:
    values = {
        "hard_cap": CAP,
        "grace": GRACE,
        "lookahead": LOOKAHEAD,
        "slack": DEFAULT_PLANNING_SLACK,
    }
    values[name] = timedelta(seconds=-1)
    with pytest.raises(ValueError, match=name):
        planning_range(NOW, **values)


def test_a_range_outside_the_dates_python_holds_is_a_value_error() -> None:
    near_the_start = datetime(1, 1, 1, 1, 0, tzinfo=UTC)
    with pytest.raises(ValueError, match="outside"):
        planning_range(near_the_start, hard_cap=CAP, grace=GRACE, lookahead=LOOKAHEAD)


# --- naive now -------------------------------------------------------------------------------


async def test_a_naive_now_is_rejected_and_no_query_is_sent() -> None:
    fake = RecordingConnection()
    with pytest.raises(ValueError, match="timezone-aware"):
        await run(fake, now=datetime(2026, 12, 12, 15, 0))
    assert fake.calls == []


# --- the SQL: bound parameters only ----------------------------------------------------------


async def test_the_sql_is_one_constant_with_only_bound_parameters() -> None:
    fake = RecordingConnection([], [])
    await run(fake)
    await run(fake, now=NOW + timedelta(days=3))
    first, second = fake.calls
    assert first.query == second.query  # the text does not depend on any value
    assert isinstance(first.params, dict)
    # Every value travels as a parameter: the two moments are not written into the text.
    for key in ("range_start", "range_end"):
        moment = first.params[key]
        assert str(moment) not in first.query
        assert moment.isoformat() not in first.query
        assert str(moment.year) not in first.query
    names = re.findall(r"%\((\w+)\)s", first.query)
    assert sorted(names) == sorted(first.params)
    assert len(names) == len(set(names))
    # No other placeholder style and no leftover from string formatting.
    assert "%s" not in first.query
    assert "{" not in first.query


async def test_the_statuses_and_the_source_come_from_the_enum_members() -> None:
    fake = RecordingConnection([])
    await run(fake)
    params = fake.calls[0].params
    assert isinstance(params, dict)
    assert params["live"] == MatchStatus.LIVE.value
    assert params["half_time"] == MatchStatus.HALF_TIME.value
    assert params["source"] == Source.FLASHSCORE.value
    assert params["kind"] == "match"
    assert (params["range_start"], params["range_end"]) == planning_range(
        NOW, hard_cap=CAP, grace=GRACE, lookahead=LOOKAHEAD
    )
    assert params["range_start"].tzinfo is not None
    assert params["range_end"].tzinfo is not None


async def test_made_up_hostile_values_in_the_answer_never_reach_a_query() -> None:
    row = made_up_row(HOSTILE, flashscore_match_id=HOSTILE, league_id=HOSTILE)
    fake = RecordingConnection([row])
    found = await run(fake)
    assert found[0].match.id == HOSTILE
    assert found[0].flashscore_match_id == HOSTILE
    assert HOSTILE not in fake.calls[0].query
    # A second call (the answer is only data) sends the very same text.
    fake2 = RecordingConnection([])
    await run(fake2)
    assert fake2.calls[0].query == fake.calls[0].query


# --- reading only ----------------------------------------------------------------------------


async def test_no_write_statement_is_sent_and_the_text_has_no_write_word() -> None:
    fake = RecordingConnection([made_up_row("made-up-m1")])
    await run(fake)
    assert len(fake.calls) == 1
    text = fake.calls[0].query
    assert text.lstrip().upper().startswith("SELECT")
    words = set(re.findall(r"[A-Za-z_]+", text.upper()))
    forbidden = {"INSERT", "UPDATE", "DELETE", "MERGE", "TRUNCATE", "DROP", "ALTER", "CREATE"}
    assert not (words & forbidden)
    assert not ({"FOR", "LOCK"} <= words)  # no `FOR UPDATE`-style lock either
    assert ";" not in text  # one statement only


def test_the_module_has_no_write_function_or_transaction_control() -> None:
    source = Path(planning_matches.__file__).read_text(encoding="utf-8")
    code = re.sub(r'""".*?"""', "", source, flags=re.S)
    for word in ("commit", "rollback", "executemany", "copy(", "upsert"):
        assert word not in code.lower()


# --- what it does with the answer ------------------------------------------------------------


async def test_a_match_without_a_flashscore_mapping_has_no_source_id() -> None:
    fake = RecordingConnection(
        [
            made_up_row("made-up-m1", flashscore_match_id="made-up-fs-1"),
            made_up_row("made-up-m2", flashscore_match_id=None),
        ]
    )
    found = await run(fake)
    assert [item.flashscore_match_id for item in found] == ["made-up-fs-1", None]


async def test_the_a02_match_model_is_returned_with_enum_status_and_utc_times() -> None:
    local_kickoff = NOW.astimezone(INDIA)
    fake = RecordingConnection(
        [made_up_row("made-up-m1", kickoff=local_kickoff, status="half_time")]
    )
    (item,) = await run(fake)
    assert item.match.status is MatchStatus.HALF_TIME
    assert item.match.source is Source.FLASHSCORE
    assert item.match.kickoff == NOW
    assert item.match.kickoff.utcoffset() == timedelta(0)
    assert item.match.updated_at == NOW


async def test_live_and_half_time_matches_far_outside_the_range_are_still_returned() -> None:
    # The database decides what is in range; the function must not filter the answer again.
    far_past = NOW - timedelta(days=40)
    far_future = NOW + timedelta(days=400)
    fake = RecordingConnection(
        [
            made_up_row("made-up-live", kickoff=far_past, status="live"),
            made_up_row("made-up-half", kickoff=far_future, status="half_time"),
        ]
    )
    found = await run(fake)
    assert [(item.match.id, item.match.status) for item in found] == [
        ("made-up-live", MatchStatus.LIVE),
        ("made-up-half", MatchStatus.HALF_TIME),
    ]
    sql = fake.calls[0].query
    assert re.search(r"OR\s+m\.status\s+IN\s*\(%\(live\)s,\s*%\(half_time\)s\)", sql)


async def test_the_rows_come_back_in_the_order_the_database_gave() -> None:
    rows = [
        made_up_row("made-up-b", kickoff=NOW),
        made_up_row("made-up-a", kickoff=NOW + timedelta(hours=1)),
        made_up_row("made-up-c", kickoff=NOW + timedelta(hours=1)),
    ]
    found = await run(RecordingConnection(rows))
    assert [item.match.id for item in found] == ["made-up-b", "made-up-a", "made-up-c"]


async def test_the_order_is_in_the_sql_kickoff_then_id_in_byte_order() -> None:
    fake = RecordingConnection([])
    await run(fake)
    text = " ".join(fake.calls[0].query.split())
    assert text.endswith('ORDER BY m.kickoff, m.id COLLATE "C"')
    assert "LIMIT 1" in text  # the one source id per match, in a fixed order
    assert 'ORDER BY s.source_id COLLATE "C"' in text


@pytest.mark.parametrize("count", [0, 1, 100])
async def test_the_query_count_is_one_for_any_number_of_matches(count: int) -> None:
    rows = [
        made_up_row(f"made-up-m{index:03d}", flashscore_match_id=None if index % 3 == 0 else "x")
        for index in range(count)
    ]
    fake = RecordingConnection(rows)
    found = await run(fake)
    assert len(found) == count
    assert len(fake.calls) == 1
    assert PLANNING_QUERY_COUNT == 1


async def test_nothing_is_cached_between_calls() -> None:
    fake = RecordingConnection([made_up_row("made-up-m1")], [])
    assert len(await run(fake)) == 1
    assert await run(fake) == ()
    assert len(fake.calls) == 2


# --- errors ----------------------------------------------------------------------------------


async def test_made_up_driver_errors_are_typed_and_carry_no_driver_text() -> None:
    query_error = RecordingConnection()
    query_error.fail_with = psycopg.errors.SyntaxError(f"near {SECRET_TEXT}")
    with pytest.raises(DatabaseQueryError) as raised:
        await run(query_error)
    assert SECRET_TEXT not in str(raised.value)
    assert SECRET_TEXT not in repr(raised.value)
    assert raised.value.__cause__ is None

    down = RecordingConnection()
    down.fail_with = psycopg.OperationalError("connection to server failed")
    with pytest.raises(DatabaseUnavailableError):
        await run(down)


async def test_a_timeout_is_typed_too() -> None:
    slow = RecordingConnection()
    slow.fail_with = TimeoutError()
    with pytest.raises(DatabaseTimeoutError):
        await run(slow)


async def test_a_row_with_an_unknown_status_is_not_hidden_as_a_valid_match() -> None:
    # A status the A02 enum does not know cannot be a `Match`: the error is loud, not silent.
    fake = RecordingConnection([made_up_row("made-up-m1", status="made-up-status")])
    with pytest.raises(ValueError, match="made-up-status"):
        await run(fake)


# --- the real files stay as they are ---------------------------------------------------------

_PINNED = {
    # Re-pinned in A13a: the owner appended the lineup notes (old bytes are an exact prefix).
    "tests/fixtures/flashscore/_notes.md": (
        "9950bd93570355c7761cb6851d4cfb8d46d850c0811a7aade410a8d9eda36f3b"
    ),
    "tests/fixtures/flashscore/fixtures_na_20261129-091451.html": (
        "4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076"
    ),
    "tests/fixtures/flashscore/fixtures_na_20261129-091452.json": (
        "08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae"
    ),
    "tests/fixtures/flashscore/fixtures_na_20261130-202219.html": (
        "a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74"
    ),
    "tests/fixtures/flashscore/fixtures_na_20261130-202221.json": (
        "c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0"
    ),
    "supabase/migrations/20261128120000_create_core_tables.sql": (
        "469f78ba9b007b9b7f425ecf2d4ebad54c75d97cf7629f69f1bfa9999f136919"
    ),
    "supabase/migrations/20261205120000_seed_teams_and_aliases.sql": (
        "5e1ce90e8df7302482d14fde0d7c0429d2fe0f2aaad07493607719cd63d6c47d"
    ),
    "supabase/migrations/20261205150000_create_source_mappings.sql": (
        "f85ffbcc9f0e3b1722ee10434f7ec362a15f13edb147bc14bfa0afbe6aae70b1"
    ),
}


def test_the_real_samples_and_the_migrations_are_unchanged() -> None:
    missing = [name for name in _PINNED if not (ROOT / name).exists()]
    if missing:
        pytest.skip(f"real files not present (the test cannot compare them): {missing}")
    for name, expected in _PINNED.items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == expected, name
