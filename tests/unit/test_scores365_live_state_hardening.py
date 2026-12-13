"""Hardening of `parse_scores365_live_state` (A17c step 2). Offline.

Built from the REAL samples (read only). Every change to a copy, and every body called MADE UP,
is invented in memory; no file is written.
"""

import hashlib
import json
import random
import time
import tracemalloc
from datetime import UTC, datetime
from typing import Any

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import Capability, ParseResult
from fanfeed.sources.records import LiveStateRecord
from fanfeed.sources.sample_listing import list_samples
from fanfeed.sources.scores365.game_minute import Scores365MinuteError
from fanfeed.sources.scores365.live_state_parser import (
    Scores365LiveStateError,
    parse_scores365_live_state,
)
from tests.contract_kit import RULES, check_parser_contract
from tests.unit.conftest import SCORES365_SAMPLES

FETCHED_AT = datetime(2026, 12, 11, 10, 38, 35, tzinfo=UTC)
LIVE_DETAIL = "match_detail_live_20261129-164915.json"
LIVE_LIST = "match_detail_live_20261129-164915-2.json"
DAY_29_NOV = "live_list_na_20261129-092659.json"
SAMPLES = (
    LIVE_DETAIL,
    LIVE_LIST,
    DAY_29_NOV,
    "fixtures_na_20261211-103835.json",
    "match_detail_finished_20261211-103835.json",
    "match_detail_finished_20261211-103835-2.json",
    "match_detail_finished_20261211-103836.json",
    "match_detail_finished_20261211-104008.json",
    "match_detail_finished_20261211-104132.json",
)


def _bytes(name: str) -> bytes:
    path = SCORES365_SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/scores365")
    return path.read_bytes()


def _response(
    body: bytes, status: int = 200, content_type: str = "application/json"
) -> RawResponse:
    return RawResponse(
        source=Source.SCORES365,
        url="https://made-up.invalid/web/game/",
        status=status,
        headers={"content-type": content_type},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def _parse(top: object) -> ParseResult[LiveStateRecord]:
    return parse_scores365_live_state(_response(json.dumps(top).encode()))


def _copy(name: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """A fresh copy of a real live answer and its one game."""
    top: dict[str, Any] = json.loads(_bytes(name))
    game = top["game"] if "game" in top else top["games"][0]
    assert game["id"] == 4741992
    return top, game


# ---------------------------------------------------------------- shared check is used (MADE UP)


@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        (b"", "application/json"),
        (b'{"games": []}', "text/html"),
        (b'{"error": "made up"}', "application/json"),
        (b"<html>made up</html>", "text/html"),
        (b'{"requestedUpdateId": 7, "games": []}', "application/json"),
    ],
    ids=["empty", "content-type", "error-object", "html", "delta"],
)
def test_a_bad_answer_raises(body: bytes, content_type: str) -> None:
    with pytest.raises(SourceFormatError):
        parse_scores365_live_state(_response(body, content_type=content_type))


def test_http_204_is_a_valid_empty_result() -> None:
    assert parse_scores365_live_state(_response(b"", status=204)).records == ()


# ---------------------------------------------------------------- truncation, garbage


@pytest.mark.parametrize("name", SAMPLES)
def test_every_cut_of_a_real_sample_is_changed_format(name: str) -> None:
    body = _bytes(name)
    size = len(body)
    lengths = [1, *(size * p // 100 for p in (10, 25, 50, 75, 90, 99)), size - 1]
    assert len(set(lengths)) == 8
    for length in lengths:
        with pytest.raises(SourceFormatError) as error:
            parse_scores365_live_state(_response(body[:length]))
        assert error.value.__context__ is None


def test_garbage_is_always_the_typed_error() -> None:
    source = random.Random(365)
    bodies = [source.randbytes(source.randrange(1, 400)) for _ in range(200)]
    bodies += [b"null", b"[]", b"\xff\xfe\x00", b'{"games":' + b"[" * 100_000 + b"]" * 100_000]
    bodies += [b"[" * 100_000, b'{"game": {}}', b'{"games": [1, 2]}']
    assert len(bodies) == 207
    for body in bodies:
        with pytest.raises(SourceFormatError):
            parse_scores365_live_state(_response(body))


# ---------------------------------------------------------------- missing fields, duplicates

REQUIRED = [
    ("id",),
    ("competitionId",),
    ("statusGroup",),
    ("statusText",),
    ("gameTime",),
    ("homeCompetitor",),
    ("homeCompetitor", "score"),
    ("awayCompetitor",),
    ("awayCompetitor", "score"),
]


@pytest.mark.parametrize("name", [LIVE_DETAIL, LIVE_LIST])
@pytest.mark.parametrize("path", REQUIRED, ids=".".join)
def test_a_required_field_removed_raises_with_the_position(
    name: str, path: tuple[str, ...]
) -> None:
    top, game = _copy(name)
    content = [game["homeCompetitor"]["name"], game["awayCompetitor"]["name"], "4741992"]
    target = game
    for key in path[:-1]:
        target = target[key]
    del target[path[-1]]
    with pytest.raises((Scores365LiveStateError, Scores365MinuteError)) as error:
        _parse(top)
    assert isinstance(error.value, Scores365LiveStateError | Scores365MinuteError)
    assert error.value.position == 0
    for value in content:
        assert value not in str(error.value)


def test_a_repeated_game_keeps_the_first_and_warns() -> None:
    top, game = _copy(LIVE_LIST)
    later = json.loads(json.dumps(game))
    later["homeCompetitor"]["score"] = 3.0
    top["games"].append(later)
    result = _parse(top)
    assert [(r.match_id, r.home_score) for r in result.records] == [("4741992", 0)]
    assert result.warnings == (
        "duplicate match id '4741992': kept the entry at position 0, "
        "dropped the entry at position 1",
    )


def test_a_list_without_our_games_is_a_valid_empty_result() -> None:
    top, game = _copy(LIVE_LIST)
    game["competitionId"] = 424242  # MADE UP
    result = _parse(top)
    assert (result.records, result.skipped, result.warnings) == ((), 1, ())


# ---------------------------------------------------------------- sanity (MADE UP changes)


def _scores(game: dict[str, Any], value: float) -> None:
    game["homeCompetitor"]["score"] = game["awayCompetitor"]["score"] = value


@pytest.mark.parametrize(
    ("changes", "score", "expected"),
    [
        ({"gameTime": 130.0, "gameTimeDisplay": "130'"}, 25.0, []),
        ({"gameTime": 131.0, "gameTimeDisplay": "131'"}, 0.0, ["implausible minute"]),
        ({}, 26.0, ["implausible score"]),
        (
            {"statusGroup": 2, "statusText": "Scheduled"},
            -1.0,
            ["not-started game with a minute"],
        ),
        (
            {"statusGroup": 2, "statusText": "Scheduled"},
            0.0,
            ["not-started game with a score", "not-started game with a minute"],
        ),
        ({"statusGroup": 4, "statusText": "Ended"}, 1.0, ["finished game with a live minute"]),
        ({"statusGroup": 4, "statusText": "Cancelled"}, -1.0, ["cancelled game with a minute"]),
    ],
    ids=["bounds", "minute", "score", "scheduled", "scheduled-score", "finished", "cancelled"],
)
def test_odd_games_are_kept_and_flagged(
    changes: dict[str, Any], score: float, expected: list[str]
) -> None:
    top, game = _copy(LIVE_LIST)
    game.update(changes)
    _scores(game, score)
    result = _parse(top)
    assert len(result.records) == 1
    assert len(result.warnings) == len(expected)
    for line, start in zip(result.warnings, expected, strict=True):
        assert line.startswith(start)


def test_an_unreadable_live_minute_and_a_missing_score_raise() -> None:
    top, game = _copy(LIVE_LIST)
    game["gameTimeDisplay"] = "made up"
    with pytest.raises(Scores365MinuteError, match="entry 0"):
        _parse(top)
    top, game = _copy(LIVE_LIST)
    _scores(game, -1.0)
    with pytest.raises(Scores365LiveStateError, match="entry 0, step scores"):
        _parse(top)


# ---------------------------------------------------------------- kit, determinism, size


def test_the_contract_kit_passes_on_the_real_samples() -> None:
    hashes = [hashlib.sha256(_bytes(name)).hexdigest() for name in SAMPLES]
    listed = {s.name: s for s in list_samples(SCORES365_SAMPLES.parent, Source.SCORES365)}
    samples = [listed[name] for name in SAMPLES]
    report = check_parser_contract(parse_scores365_live_state, Capability.LIVE_STATE, samples)
    assert report.passed
    assert report.checks == len(RULES) * len(SAMPLES) == 45
    assert [hashlib.sha256(_bytes(name)).hexdigest() for name in SAMPLES] == hashes


@pytest.mark.parametrize("name", SAMPLES)
def test_real_samples_are_deterministic_and_have_no_warnings(name: str) -> None:
    first = parse_scores365_live_state(_response(_bytes(name)))
    assert first == parse_scores365_live_state(_response(_bytes(name)))
    assert first.warnings == ()


def test_the_largest_sample_is_far_below_the_host_limit() -> None:
    raw = _response(_bytes(DAY_29_NOV))
    tracemalloc.start()
    started = time.perf_counter()
    result = parse_scores365_live_state(raw)
    seconds = time.perf_counter() - started
    _held, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert len(result.records) == 10
    assert seconds < 5.0
    assert peak < 50 * 1024 * 1024
