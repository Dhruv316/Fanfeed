"""Hardening of `parse_scores365_fixtures` (A17c step 1). Offline.

Built from the two REAL day lists (read only). Every change to a copy is in memory and MADE UP;
no file is written. Rules already covered by A17a (home equal to away, no-score mark in a finished
game, unknown status, an empty `games` list) are not repeated here: see
test_scores365_fixtures_parser.py.
"""

import asyncio
import hashlib
import json
import time
import tracemalloc
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.fetch_and_parse import fetch_and_parse
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.scores365.fixtures_parser import parse_scores365_fixtures
from tests.unit.conftest import SCORES365_SAMPLES

URL = "https://made-up.invalid/web/games/allscores/"
DAY_29_NOV = "live_list_na_20261129-092659.json"
DAY_07_DEC = "fixtures_na_20261211-103835.json"
# Near the captures, so that no real kickoff is "far".
FETCHED_AT = datetime(2026, 12, 11, 10, 38, 35, tzinfo=UTC)
# Sample -> (position, game id) of one game of ours, and the count of records.
TARGETS = {DAY_29_NOV: (10, 4750774, 10), DAY_07_DEC: (8, 4750769, 1)}
SAMPLES = list(TARGETS)


def _bytes(name: str) -> bytes:
    path = SCORES365_SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/scores365")
    return path.read_bytes()


def _response(body: bytes, fetched_at: datetime = FETCHED_AT) -> RawResponse:
    return RawResponse(
        source=Source.SCORES365,
        url=URL,
        status=200,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=fetched_at,
        elapsed_ms=0,
    )


def _parse(top: dict[str, Any], fetched_at: datetime = FETCHED_AT) -> ParseResult[FixtureRecord]:
    return parse_scores365_fixtures(_response(json.dumps(top).encode(), fetched_at))


def _copy(name: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """A fresh copy of a real list and its target game."""
    top: dict[str, Any] = json.loads(_bytes(name))
    position, game_id, _ = TARGETS[name]
    game = top["games"][position]
    assert game["id"] == game_id
    return top, game


# ---------------------------------------------------------------- truncation


def _cut_lengths(size: int) -> list[int]:
    shares = [size * percent // 100 for percent in (10, 25, 50, 75, 90, 99)]
    return [1, *shares, size - 1]


@pytest.mark.parametrize("name", SAMPLES)
def test_every_cut_of_a_real_list_is_changed_format(name: str) -> None:
    body = _bytes(name)
    assert body.startswith(b"{")
    assert body.endswith(b"}")  # the whole document is one object, nothing after it
    lengths = _cut_lengths(len(body))
    assert len(set(lengths)) == 8
    for length in lengths:
        with pytest.raises(SourceFormatError) as error:
            parse_scores365_fixtures(_response(body[:length]))
        assert error.value.__context__ is None


# ---------------------------------------------------------------- missing fields

REQUIRED = [
    ("id",),
    ("competitionId",),
    ("startTime",),
    ("statusGroup",),
    ("statusText",),
    ("homeCompetitor",),
    ("homeCompetitor", "name"),
    ("homeCompetitor", "id"),
    ("homeCompetitor", "score"),
    ("awayCompetitor",),
    ("awayCompetitor", "name"),
    ("awayCompetitor", "id"),
    ("awayCompetitor", "score"),
]


@pytest.mark.parametrize("name", SAMPLES)
@pytest.mark.parametrize("path", REQUIRED, ids=".".join)
def test_a_required_field_removed_from_one_real_game_raises(
    name: str, path: tuple[str, ...]
) -> None:
    top, game = _copy(name)
    position, game_id, _ = TARGETS[name]
    names = [game["homeCompetitor"]["name"], game["awayCompetitor"]["name"]]
    target = game
    for key in path[:-1]:
        target = target[key]
    del target[path[-1]]
    with pytest.raises(SourceFormatError) as error:
        _parse(top)
    message = str(error.value)
    assert f"entry {position}" in message
    for content in (*names, str(game_id)):
        assert content not in message


def test_a_game_of_another_competition_without_an_id_is_only_counted() -> None:
    top, _ = _copy(DAY_29_NOV)
    other = next(g for g in top["games"] if g["competitionId"] not in (7, 11))
    del other["id"]
    result = _parse(top)
    assert (len(result.records), result.skipped) == (10, 48)


def test_a_game_with_neither_id_nor_competition_id_raises() -> None:
    top, game = _copy(DAY_29_NOV)
    del game["id"], game["competitionId"]
    with pytest.raises(SourceFormatError, match="entry 10, step fields"):
        _parse(top)


# ---------------------------------------------------------------- duplicates


@pytest.mark.parametrize("name", SAMPLES)
def test_a_repeated_real_game_keeps_the_first_and_warns(name: str) -> None:
    top, game = _copy(name)
    position, game_id, count = TARGETS[name]
    original = _parse(top)
    later = len(top["games"])
    changed = json.loads(json.dumps(game))
    changed["homeCompetitor"]["name"] = "Made Up Later Copy"
    top["games"].append(changed)
    result = _parse(top)
    assert [r.match_id for r in result.records] == [r.match_id for r in original.records]
    assert len(result.records) == count
    assert all(r.home_team_name != "Made Up Later Copy" for r in result.records)
    assert result.skipped == original.skipped
    assert original.warnings == ()
    assert result.warnings == (
        f"duplicate match id '{game_id}': kept the entry at position {position}, "
        f"dropped the entry at position {later}",
    )
    assert _parse(top) == result  # determinism, warnings included


def test_a_broken_later_copy_is_an_error_and_never_dropped() -> None:
    top, game = _copy(DAY_29_NOV)
    broken = json.loads(json.dumps(game))
    del broken["startTime"]
    top["games"].append(broken)
    with pytest.raises(SourceFormatError, match="entry 58"):
        _parse(top)


def test_a_repeated_game_of_another_competition_is_counted_not_warned() -> None:
    top, _ = _copy(DAY_29_NOV)
    other = next(g for g in top["games"] if g["competitionId"] not in (7, 11))
    top["games"].append(other)
    result = _parse(top)
    assert (result.skipped, result.warnings) == (49, ())


# ---------------------------------------------------------------- zero games of ours


def test_a_real_list_with_our_games_removed_is_a_valid_empty_result() -> None:
    top, _ = _copy(DAY_29_NOV)
    top["games"] = [g for g in top["games"] if g["competitionId"] not in (7, 11)]
    result = _parse(top)
    assert (result.records, result.skipped, result.warnings) == ((), 48, ())


# ---------------------------------------------------------------- sanity warnings


@pytest.mark.parametrize(
    ("shift", "side", "days"),
    [
        (timedelta(days=365), None, 0),
        (-timedelta(days=365), None, 0),
        (timedelta(days=365, seconds=1), "after", 366),
        (-timedelta(days=365, seconds=1), "before", 366),
        (timedelta(days=4000), "after", 4000),
        (-timedelta(days=4000), "before", 4000),
    ],
)
def test_a_kickoff_more_than_a_year_from_the_fetch_time_is_flagged(
    shift: timedelta, side: str | None, days: int
) -> None:
    top, _ = _copy(DAY_07_DEC)
    kickoff = datetime(2026, 12, 6, 20, 0, tzinfo=UTC)  # hand-checked in A17a
    result = _parse(top, kickoff - shift)  # kickoff minus fetched_at is `shift`
    assert len(result.records) == 1
    if side is None:
        assert result.warnings == ()
    else:
        assert result.warnings == (
            f"kickoff far from fetch time: entry 8 is {days} days {side} fetched_at "
            "(limit 365 days)",
        )


SCORE_LINE = "not-started game with a score: entry 28, kept"
MINUTE_LINE = "not-started game with a minute: entry 28, kept"


@pytest.mark.parametrize(
    ("changes", "home_score", "expected"),
    [
        ({"score": 0.0}, 0, [SCORE_LINE]),
        ({"gameTime": 12.0}, None, [MINUTE_LINE]),
        ({"gameTimeDisplay": "12'"}, None, [MINUTE_LINE]),
        ({"score": 2.0, "gameTime": 0.0}, 2, [SCORE_LINE, MINUTE_LINE]),
        ({}, None, []),
    ],
    ids=["score", "minute", "display", "both", "control"],
)
def test_a_not_started_game_with_a_score_or_a_minute_is_kept_and_flagged(
    changes: dict[str, Any], home_score: int | None, expected: list[str]
) -> None:
    top, _ = _copy(DAY_29_NOV)
    game = top["games"][28]  # 4750772, a LaLiga game not started
    assert (game["id"], game["statusText"]) == (4750772, "Scheduled")
    for key, value in changes.items():
        if key == "score":
            game["homeCompetitor"]["score"] = game["awayCompetitor"]["score"] = value
        else:
            game[key] = value
    result = _parse(top)
    assert list(result.warnings) == expected
    record = next(r for r in result.records if r.match_id == "4750772")
    assert record.home_score == home_score


def test_a_not_started_game_with_a_score_on_one_side_only_raises() -> None:
    # The record model (A06b) wants both scores or neither: unchanged behavior.
    top, _ = _copy(DAY_29_NOV)
    top["games"][28]["homeCompetitor"]["score"] = 1.0
    with pytest.raises(SourceFormatError, match="entry 28, step record"):
        _parse(top)


# ---------------------------------------------------------------- size, memory, samples


class _Fake:
    def __init__(self, answer: RawResponse) -> None:
        self.answer = answer

    async def fetch(self, request: FetchRequest) -> RawResponse:
        return self.answer

    async def aclose(self) -> None:
        return None


def test_the_whole_fetch_and_parse_path_is_far_below_the_host_limit() -> None:
    # MEASURED values are in docs/BUILD_LOG.md. The limits are generous on purpose.
    answer = _response(_bytes(DAY_29_NOV))
    request = FetchRequest(source=Source.SCORES365, url=URL, expect="json")
    tracemalloc.start()
    started = time.perf_counter()
    result = asyncio.run(fetch_and_parse(_Fake(answer), request, parse_scores365_fixtures))
    seconds = time.perf_counter() - started
    _held, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert len(result.records) == 10
    assert seconds < 5.0
    assert peak < 50 * 1024 * 1024


def test_the_real_samples_are_unchanged_by_these_parses() -> None:
    def hashes() -> dict[str, str]:
        return {name: hashlib.sha256(_bytes(name)).hexdigest() for name in SAMPLES}

    before = hashes()
    for name in SAMPLES:
        top, _ = _copy(name)
        _parse(top)
    assert hashes() == before
