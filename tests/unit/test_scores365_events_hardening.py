"""Hardening of `parse_scores365_match_events` (A17c step 3). Offline.

Built from the REAL samples (read only). Every change to a copy, and every body called MADE UP,
is invented in memory; no file is written. Determinism, time, memory and the same-player
substitution are already tested in `test_scores365_events_parser.py` and are not repeated,
except the one sanity check of the position.
"""

import hashlib
import json
import random
from dataclasses import replace
from typing import Any

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.parsing import Capability
from fanfeed.sources.records import GoalRecord
from fanfeed.sources.sample_listing import list_samples
from fanfeed.sources.scores365.events_parser import (
    Scores365EventError,
    parse_scores365_match_events,
)
from tests.contract_kit import RULES, Rule, RuleCase, check_parser_contract
from tests.contract_kit.rules import EMPTY_BODY_CASE, _damaged_responses
from tests.unit.conftest import SCORES365_SAMPLES
from tests.unit.test_scores365_events_parser import (
    FINISHED,
    HOME_ID,
    LIVE,
    _detail,
    _event,
    _parse,
    _parse_real,
    _raw_game,
    _response,
    _sample,
)

SAMPLES = (FINISHED, LIVE)


def _copy(name: str) -> dict[str, Any]:
    top: dict[str, Any] = json.loads(_sample(name).read_bytes())
    return top


def _hashes() -> list[str]:
    return [hashlib.sha256(_sample(name).read_bytes()).hexdigest() for name in SAMPLES]


# ---------------------------------------------------------------- shared check is used (MADE UP)


@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        (b'{"game": {"id": 1, "events": []}}', "text/html"),
        (b'{"error": "made up"}', "application/json"),
        (b"<html>made up</html>", "text/html"),
        (b'{"requestedUpdateId": 7, "game": {"id": 1, "events": []}}', "application/json"),
    ],
    ids=["content-type", "error-object", "html", "delta"],
)
def test_a_bad_answer_raises(body: bytes, content_type: str) -> None:
    raw = replace(_response(body), headers={"content-type": content_type})
    with pytest.raises(SourceFormatError):
        parse_scores365_match_events(raw)


@pytest.mark.parametrize("status", [200, 204], ids=["empty-body", "http-204"])
def test_an_empty_answer_is_a_valid_empty_result(status: int) -> None:
    result = parse_scores365_match_events(replace(_response(b""), status=status))
    assert (result.records, result.skipped, result.warnings) == ((), 0, ())


def test_zero_events_is_a_valid_empty_result() -> None:
    result = _parse(_detail([]))  # MADE UP: no sample shows a game without events
    assert (result.records, result.skipped, result.warnings) == ((), 0, ())


# ---------------------------------------------------------------- truncation, garbage


@pytest.mark.parametrize("name", SAMPLES)
def test_every_cut_of_a_real_sample_is_changed_format(name: str) -> None:
    body = _sample(name).read_bytes()
    size = len(body)
    lengths = [1, *(size * p // 100 for p in (10, 25, 50, 75, 90, 99)), size - 1]
    assert len(set(lengths)) == 8
    for length in lengths:
        with pytest.raises(SourceFormatError) as error:
            parse_scores365_match_events(_response(body[:length]))
        assert error.value.__context__ is None


def test_garbage_is_always_the_typed_error() -> None:
    source = random.Random(365)
    bodies = [source.randbytes(source.randrange(1, 400)) for _ in range(200)]
    bodies += [b"null", b"[]", b"\xff\xfe\x00", b"[" * 100_000, b'{"game": {}}']
    bodies += [b'{"game":' + b"[" * 100_000 + b"]" * 100_000 + b"}"]
    bodies += [b'{"game": {"id": 1, "events": {}}}']
    assert len(bodies) == 207
    for body in bodies:
        with pytest.raises(SourceFormatError):
            parse_scores365_match_events(_response(body))


# ---------------------------------------------------------------- missing fields

# Positions in the finished sample: a goal, a substitution, a yellow card.
GOAL_AT, SUB_AT, CARD_AT = 0, 6, 16
COMMON = [
    ("eventType",),
    ("eventType", "id"),
    ("competitorId",),
    ("gameTime",),
    ("addedTime",),
    ("playerId",),
]
MISSING = [(at, path) for at in (GOAL_AT, SUB_AT, CARD_AT) for path in COMMON]
MISSING.append((SUB_AT, ("extraPlayers",)))


@pytest.mark.parametrize(("position", "path"), MISSING)
def test_a_required_field_removed_raises_with_the_position(
    position: int, path: tuple[str, ...]
) -> None:
    top = _copy(FINISHED)
    game = top["game"]
    target = game["events"][position]
    content = [game["homeCompetitor"]["name"], game["awayCompetitor"]["name"]]
    content += [m["name"] for m in game["members"] if m.get("id") == target["playerId"]]
    assert len(content) == 3
    for key in path[:-1]:
        target = target[key]
    del target[path[-1]]
    with pytest.raises(SourceFormatError) as error:
        _parse(top)
    assert getattr(error.value, "position", None) == position
    for value in content:
        assert value not in str(error.value)


# ---------------------------------------------------------------- duplicates


def test_a_repeated_real_event_has_no_id_so_both_stay() -> None:
    top = _copy(FINISHED)
    events = top["game"]["events"]
    events.insert(1, dict(events[0]))
    result = _parse(top)
    assert len(result.records) == 23
    assert result.records[0] == result.records[1]
    assert result.warnings == ()


def test_a_made_up_id_key_is_not_read_as_an_event_id() -> None:
    entry = _event(id=777)  # MADE UP: no sample event has an `id` key
    result = _parse(_detail([entry, dict(entry)]))
    assert [r.source_event_id for r in result.records] == [None, None]


# ---------------------------------------------------------------- sanity (MADE UP)


def test_a_substitution_with_one_player_raises_with_the_position() -> None:
    entry = _event((1000, -1), HOME_ID, 14, [14])
    with pytest.raises(Scores365EventError, match="entry 1, step record") as error:
        _parse(_detail([_event(), entry]))
    assert "Dan Sub" not in str(error.value)


@pytest.mark.parametrize(("minute", "flagged"), [(130, False), (131, True)])
def test_a_minute_beyond_the_bound_is_kept_and_flagged(minute: int, flagged: bool) -> None:
    entry = _event(game_time=float(minute), display=f"{minute}'")
    result = _parse(_detail([entry]))
    assert [r.minute for r in result.records] == [minute]
    line = "implausible minute at position 0: above 130, kept"
    assert result.warnings == ((line,) if flagged else ())


@pytest.mark.parametrize(("count", "flagged"), [(25, False), (26, True)])
def test_too_many_goals_of_one_side_are_kept_and_flagged(count: int, flagged: bool) -> None:
    result = _parse(_detail([_event() for _ in range(count)]))
    assert len(result.records) == count
    line = "implausible goal count for the home side: above 25, kept"
    assert result.warnings == ((line,) if flagged else ())


def test_an_unknown_kind_is_skipped_and_counted() -> None:
    result = _parse(_detail([_event((424242, -1))]))
    assert (result.records, result.skipped, len(result.warnings)) == ((), 1, 1)


# ---------------------------------------------------------------- goal count, contract kit


@pytest.mark.parametrize("name", SAMPLES)
def test_goals_still_equal_the_score_after_the_hardening(name: str) -> None:
    game = _raw_game(name)
    result = _parse_real(name)
    goals = [r.team_name for r in result.records if isinstance(r, GoalRecord)]
    for key in ("homeCompetitor", "awayCompetitor"):
        assert goals.count(game[key]["name"]) == int(game[key]["score"])
    assert not [line for line in result.warnings if line.startswith("implausible")]


def _rule_3_for_match_detail(stock: Rule) -> Rule:
    """Rule 3 with the empty body turned around: A06b makes it a valid empty result for match
    detail (as in A13c). The other sub-cases are the kit's own."""

    def check(case: RuleCase) -> str | None:
        problems: list[str] = []
        for label, damaged in _damaged_responses(case):
            outcome = case.run_parser_on(damaged)
            if label == EMPTY_BODY_CASE:
                if outcome.result is None or outcome.result.records:
                    problems.append(f"{label}: the parser {outcome.summary()}")
            elif not outcome.format_error:
                problems.append(f"{label}: the parser {outcome.summary()}")
        return "; ".join(problems) or None

    return replace(stock, check=check)


def test_the_contract_kit_passes_on_the_real_samples() -> None:
    before = _hashes()
    listed = {s.name: s for s in list_samples(SCORES365_SAMPLES.parent, Source.SCORES365)}
    samples = [listed[name] for name in SAMPLES]
    rules = [_rule_3_for_match_detail(r) if r.number == 3 else r for r in RULES]
    report = check_parser_contract(
        parse_scores365_match_events, Capability.MATCH_DETAIL, samples, rules=rules
    )
    assert report.passed
    assert report.checks == len(RULES) * len(SAMPLES) == 10
    assert _hashes() == before
