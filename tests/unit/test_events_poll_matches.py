"""The matches read of the events poll and its round-robin order (A14d step 2). Offline.

WHAT IS TESTED. What `list_matches_to_poll` asks the database (ONE fixed SELECT with bound
parameters only, the statuses and the grace start it computes), what it does with the answer, and
the pure round-robin functions. WHAT IS NOT TESTED. Whether PostgreSQL applies the status rule,
the grace rule, the mapping join and the order: that is step 4 (integration tests). All values
here are MADE UP.
"""

import re
from datetime import UTC, datetime, timedelta, timezone

import pytest

from fanfeed.db import events_poll_matches
from fanfeed.db.events_poll_matches import (
    POLL_MATCHES_QUERY_COUNT,
    PollMatch,
    list_matches_to_poll,
)
from fanfeed.domain.enums import MatchStatus
from fanfeed.scheduler.events_round_robin import (
    RoundRobinPosition,
    advance_position,
    order_matches,
)
from tests.fakes.recording_connection import RecordingConnection, as_connection

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
GRACE = timedelta(minutes=15)


def row(match_id: str = "m1", status: str = "live") -> dict[str, object]:
    return {
        "id": match_id,
        "status": status,
        "home_team_id": "h1",
        "away_team_id": "a1",
        "home_score": 1,
        "away_score": None,
        "flashscore_match_id": "fs1",
        "home_team_name": "Made Up Home",
        "away_team_name": "Made Up Away",
    }


async def test_one_select_with_bound_parameters_and_the_grace_start() -> None:
    conn = RecordingConnection([row("m1"), row("m2", "finished")])
    found = await list_matches_to_poll(as_connection(conn), now=NOW, grace=GRACE)
    assert len(conn.calls) == POLL_MATCHES_QUERY_COUNT == 1
    (call,) = conn.calls
    assert isinstance(call.params, dict)
    assert call.params["grace_start"] == NOW - GRACE
    assert {call.params[k] for k in ("live", "half_time", "finished")} == {
        MatchStatus.LIVE.value,
        MatchStatus.HALF_TIME.value,
        MatchStatus.FINISHED.value,
    }
    assert call.params["source"] == "flashscore" and call.params["kind"] == "match"
    assert [m.match_id for m in found] == ["m1", "m2"]
    assert found[0].is_live and not found[1].is_live
    assert found[0].home_score == 1 and found[0].away_score is None
    assert found[0].flashscore_match_id == "fs1"
    assert found[0].home_team_name == "Made Up Home"


async def test_the_statement_reads_names_and_mapping_and_never_writes() -> None:
    sql = events_poll_matches._LIST_MATCHES_TO_POLL
    assert sql.lstrip().upper().startswith("SELECT")
    assert not re.search(r"\b(insert|update|delete|alter|drop|create|truncate)\b", sql, re.I)
    assert "team_aliases" not in sql and "not_started" not in sql
    assert "public.source_mappings" in sql and "LIMIT 1" in sql and 'COLLATE "C"' in sql


async def test_an_aware_now_in_another_zone_gives_the_same_grace_start() -> None:
    conn = RecordingConnection([])
    india = timezone(timedelta(hours=5, minutes=30))
    await list_matches_to_poll(as_connection(conn), now=NOW.astimezone(india), grace=GRACE)
    assert isinstance(conn.calls[0].params, dict)
    assert conn.calls[0].params["grace_start"] == NOW - GRACE


async def test_bad_input_is_refused_before_any_query() -> None:
    conn = RecordingConnection([])
    with pytest.raises(ValueError, match="timezone-aware"):
        await list_matches_to_poll(as_connection(conn), now=datetime(2026, 12, 19), grace=GRACE)
    with pytest.raises(ValueError, match="negative"):
        await list_matches_to_poll(as_connection(conn), now=NOW, grace=-GRACE)
    assert conn.calls == []


def made_up(ids: str, *, live: bool = True) -> list[PollMatch]:
    return [
        PollMatch(
            match_id=i,
            status=MatchStatus.LIVE if live else MatchStatus.FINISHED,
            flashscore_match_id=f"fs-{i}",
            home_team_id="h",
            away_team_id="a",
            home_team_name="H",
            away_team_name="A",
            home_score=None,
            away_score=None,
        )
        for i in ids
    ]


def ids(matches: list[PollMatch]) -> str:
    return "".join(m.match_id for m in matches)


def test_the_order_starts_after_the_last_served_and_wraps() -> None:
    matches = made_up("abcde")
    assert ids(order_matches(matches, RoundRobinPosition())) == "abcde"
    assert ids(order_matches(matches, RoundRobinPosition(live="b"))) == "cdeab"
    assert ids(order_matches(matches, RoundRobinPosition(live="e"))) == "abcde"
    # a cursor whose match left the list still means "after this id"
    assert ids(order_matches(made_up("acde"), RoundRobinPosition(live="b"))) == "cdea"


def test_live_matches_come_first_and_each_group_has_its_own_cursor() -> None:
    matches = made_up("bd") + made_up("ac", live=False)
    assert ids(order_matches(matches, RoundRobinPosition())) == "bdac"
    assert ids(order_matches(matches, RoundRobinPosition(live="b", grace="a"))) == "dbca"


def test_the_order_does_not_depend_on_the_input_order() -> None:
    matches = made_up("cab")
    assert ids(order_matches(matches, RoundRobinPosition())) == "abc"


def test_the_position_follows_the_last_served_and_drops_a_gone_match() -> None:
    matches = made_up("abc") + made_up("xy", live=False)
    position = advance_position(RoundRobinPosition(), made_up("ab"), matches)
    assert position == RoundRobinPosition(live="b", grace=None)
    again = advance_position(position, [], matches)  # nothing served: kept while it is listed
    assert again == position
    gone = advance_position(position, [], made_up("ac") + made_up("xy", live=False))
    assert gone.live is None, "b left the list"
