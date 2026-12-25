"""The storage of the match links (A18a step 3). Offline, no database. All data is MADE UP.

WHAT IS TESTED: the statements and how many of them are sent, what is bound, what is made of the
answer, and the typed errors. WHAT IS NOT: whether PostgreSQL accepts the SQL (step 4).
"""

import re
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg.errors
import pytest

from fanfeed.db import match_links
from fanfeed.db.match_links import (
    LinkCoverage,
    LinkWriteResult,
    add_match_links,
    get_link_candidates,
    get_link_coverage,
    get_match_links,
)
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import DatabaseError
from tests.fakes.link_connection import LinkConnection, as_link_connection

S = Source.SCORES365
NOW = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)
SECRET = "MADE UP secret value 4711"
STATEMENTS = (
    "_GET_CANDIDATES",
    "_GET_LINKS",
    "_INSERT_LINKS",
    "_GET_STORED_LINKS",
    "_GET_COVERAGE",
)


def inserting_all(query: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    if query == match_links._INSERT_LINKS:
        return [{"source_id": row["source_id"]} for row in params["links"].obj]
    return []


@pytest.mark.parametrize("games", [5, 400])
async def test_made_up_the_number_of_queries_does_not_grow_with_the_games(games: int) -> None:
    ids = [f"made-up-game-{n}" for n in range(games)]
    links = [(game, f"made-up-match-{n}") for n, game in enumerate(ids)]
    fake = LinkConnection(inserting_all)
    conn = as_link_connection(fake)
    await get_link_candidates(conn, S, "made-up-league", start=NOW, end=NOW, source_ids=ids)
    await get_match_links(conn, S, [m for _, m in links], ids)
    assert len(fake.calls) == 2
    assert fake.transaction_log == []
    result = await add_match_links(conn, S, links)
    assert result == LinkWriteResult(games, 0, ())
    assert len(fake.calls) == 3
    assert fake.transaction_log == ["begin", "commit"]


async def test_made_up_empty_inputs_make_no_query_and_no_transaction() -> None:
    fake = LinkConnection()
    conn = as_link_connection(fake)
    assert await add_match_links(conn, S, []) == LinkWriteResult(0, 0, ())
    assert await get_link_candidates(conn, S, "x", start=NOW, end=NOW, source_ids=[]) == ()
    assert dict((await get_match_links(conn, S, [], [])).by_game) == {}
    assert await get_link_coverage(conn, S, []) == ()
    assert (fake.calls, fake.transaction_log) == ([], [])


async def test_made_up_candidates_are_read_with_the_window_and_become_link_candidates() -> None:
    row = {
        "id": "made-up-m1",
        "league_id": "made-up-league",
        "home_team_id": "made-up-h",
        "away_team_id": "made-up-a",
        "kickoff": NOW,
        "status": "not_started",
    }
    fake = LinkConnection(lambda query, params: [row])
    found = await get_link_candidates(
        as_link_connection(fake),
        S,
        "made-up-league",
        start=NOW - timedelta(days=3),
        end=NOW + timedelta(days=60),
        source_ids=["1"],
    )
    (candidate,) = found
    assert (candidate.match_id, candidate.league_key) == ("made-up-m1", "made-up-league")
    assert (candidate.kickoff, candidate.status) == (NOW, MatchStatus.NOT_STARTED)
    params = fake.calls[0].params
    assert isinstance(params, dict)
    assert (params["start"], params["end"]) == (NOW - timedelta(days=3), NOW + timedelta(days=60))
    assert (params["source"], params["kind"]) == ("scores365", "match")


async def test_made_up_a_naive_window_is_refused_before_any_query() -> None:
    fake = LinkConnection()
    naive = datetime(2026, 12, 12, 9, 0)
    with pytest.raises(ValueError, match="timezone-aware"):
        await get_link_candidates(
            as_link_connection(fake), S, "x", start=naive, end=NOW, source_ids=["1"]
        )
    assert fake.calls == []


async def test_made_up_links_come_back_in_both_directions() -> None:
    rows = [{"source_id": "1", "match_id": "m1"}, {"source_id": "2", "match_id": "m2"}]
    fake = LinkConnection(lambda query, params: rows)
    links = await get_match_links(as_link_connection(fake), S, ["m1"], ["2"])
    assert dict(links.by_game) == {"1": "m1", "2": "m2"}
    assert dict(links.by_match) == {"m1": "1", "m2": "2"}
    assert len(fake.calls) == 1


async def test_made_up_already_present_and_conflicts_are_told_apart_and_reported() -> None:
    """New: inserted. Stored exactly so: already present. Anything else: a conflict."""

    def answer(query: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        if query == match_links._INSERT_LINKS:
            return [{"source_id": "new"}]
        assert params["source_ids"] == ["same", "game-taken", "match-taken"]
        return [
            {"source_id": "same", "match_id": "m2"},
            {"source_id": "game-taken", "match_id": "made-up-other"},
        ]

    fake = LinkConnection(answer)
    links = [("new", "m1"), ("same", "m2"), ("game-taken", "m3"), ("match-taken", "m4")]
    result = await add_match_links(as_link_connection(fake), S, links)
    assert result == LinkWriteResult(1, 1, ("game-taken", "match-taken"))
    assert len(fake.calls) == 2  # the insert and one read back, in the one transaction
    assert fake.transaction_log == ["begin", "commit"]


def test_no_statement_can_change_or_remove_a_row() -> None:
    for name in STATEMENTS:
        text = getattr(match_links, name).lower()
        assert not re.search(r"\b(update|delete|truncate|drop|alter)\b", text), name
    insert = match_links._INSERT_LINKS.lower()
    assert "on conflict do nothing" in insert
    assert "do update" not in insert
    assert "where not exists" in insert


@pytest.mark.parametrize(
    "links",
    [[(" ", "m1")], [("1", "m1"), ("1", "m2")], [("1", "m1"), ("2", "m1")]],
)
async def test_made_up_a_bad_batch_is_refused_before_any_query(
    links: list[tuple[str, str]],
) -> None:
    fake = LinkConnection()
    with pytest.raises(ValueError):
        await add_match_links(as_link_connection(fake), S, links)
    assert (fake.calls, fake.transaction_log) == ([], [])


async def test_made_up_a_failing_statement_rolls_back_and_raises_a_redacted_error() -> None:
    def answer(query: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        raise psycopg.errors.ForeignKeyViolation(SECRET)

    fake = LinkConnection(answer)
    with pytest.raises(DatabaseError) as caught:
        await add_match_links(as_link_connection(fake), S, [("1", "m1")])
    assert fake.transaction_log == ["begin", "rollback"]
    assert SECRET not in str(caught.value)
    assert caught.value.__cause__ is None


async def test_made_up_coverage_keeps_the_order_asked_and_fills_in_zero() -> None:
    rows = [{"league_id": "b", "matches": 3, "linked": 1}]
    fake = LinkConnection(lambda query, params: rows)
    found = await get_link_coverage(as_link_connection(fake), S, ["a", "b"])
    assert found == (LinkCoverage("a", 0, 0), LinkCoverage("b", 3, 1))
    assert len(fake.calls) == 1
