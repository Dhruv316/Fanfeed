"""Flashscore lineups parser hardening (A13e). Offline: no network.

Two kinds of input, never mixed up:
- the REAL samples in tests/fixtures/flashscore (read only; a test is skipped, with a reason, when
  a sample is absent). The four lineup sample kinds are: official before kickoff, predicted, live,
  finished;
- bodies that are MADE UP in this file: copies of a real sample changed IN MEMORY, or written out.
  They prove how the parser treats odd shapes, not what the real site does. Nothing is saved
  under tests/fixtures.
"""

import copy
import hashlib
import json
import random
import time
import tracemalloc
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, Final

import pytest

from fanfeed.domain.enums import LineupRole, Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.fetch_and_parse import parse_response
from fanfeed.sources.flashscore.lineups_checks import (
    EXPECTED_STARTERS,
    MAX_BENCH_PER_TEAM,
    MAX_PLAYERS_PER_TEAM,
)
from fanfeed.sources.flashscore.lineups_parser import parse_lineups
from fanfeed.sources.parsing import LineupAvailability, ParseResult
from fanfeed.sources.records import LineupEntryRecord

ROOT: Final = Path(__file__).resolve().parents[2]
SAMPLES: Final = ROOT / "tests" / "fixtures" / "flashscore"
FETCHED_AT: Final = datetime(2026, 12, 20, 21, 0, tzinfo=UTC)

OFFICIAL: Final = "lineups_not_started_20261220-153544.json"  # Arsenal v Manchester Utd
FINISHED: Final = "lineups_finished_20261207-105333.json"  # Atletico Madrid v Betis
LIVE: Final = "match_detail_live_20261129-164504.json"  # Arsenal v Manchester City
PREDICTED: Final = "lineups_lineup_unpublished_20261219-151852.json"  # Liverpool v Tottenham
MISSING_QUERY: Final = "match_detail_live_20261129-164505.json"  # dmpe2: `lineup` without players
NAMES: Final = {
    OFFICIAL: ("Arsenal", "Manchester Utd"),
    FINISHED: ("Atl. Madrid", "Betis"),
    LIVE: ("Arsenal", "Manchester City"),
    PREDICTED: ("Liverpool", "Tottenham"),
    MISSING_QUERY: ("Arsenal", "Manchester City"),
}
LINEUP_KINDS: Final = (OFFICIAL, PREDICTED, LIVE, FINISHED)
OFFICIAL_KINDS: Final = (OFFICIAL, LIVE, FINISHED)
# Real answers of OTHER queries of the same site (A13a table): none is a lineup answer.
OTHER_QUERY_KINDS: Final = (
    "match_detail_live_20261129-164505-2.json",  # dlieu delta
    "match_detail_finished_20261207-105335.json",  # player statistics
    "match_detail_finished_20261207-105306.json",  # team statistics
    "lineups_lineup_unpublished_20261219-151851.json",  # form and table data
    "match_detail_finished_20261207-105305.json",  # configuration flags
)
SAMPLE_HASHES: Final = {
    OFFICIAL: "23cb2382c8bbb99e06505a6ec538d587e0bf43905c88cc8496e0bee7f9d4adb3",
    FINISHED: "86d3ec99aa5f1a565ed304f8df638f813202d90e49f5037892824bc752c77850",
    LIVE: "f59d787f8e2a9aac5abbdac81d0f5464aac4f54916a2048ad13d01ac50323e11",
    PREDICTED: "d241fcb53235400b29db2416e894eee0beb99f7e9462051aa544a04be215c4ff",
}
CUT_FRACTIONS: Final = (0.10, 0.25, 0.50, 0.75, 0.90, 0.99)
MATCH: Final = "byL7b0nn"


def _bytes(name: str) -> bytes:
    path = SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/flashscore")
    return path.read_bytes()


def _response(body: bytes, status: int = 200, headers: dict[str, str] | None = None) -> RawResponse:
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/pq_graphql",
        status=status,
        headers={"content-type": "application/json"} if headers is None else headers,
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def _parse(raw: RawResponse, names: tuple[str, str]) -> ParseResult[LineupEntryRecord]:
    return parse_lineups(raw, match_id=MATCH, home_team_name=names[0], away_team_name=names[1])


def _parse_sample(name: str) -> ParseResult[LineupEntryRecord]:
    return _parse(_response(_bytes(name)), NAMES[name])


def _json(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(_bytes(name))
    return loaded


def _parse_json(body: Any, name: str = OFFICIAL) -> ParseResult[LineupEntryRecord]:
    return _parse(_response(json.dumps(body).encode()), NAMES[name])


def _participants(body: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = body["data"]["findEventById"]["eventParticipants"]
    return found


def _block(participant: dict[str, Any]) -> dict[str, Any]:
    found: dict[str, Any] = participant["lineup"]
    return found


def _group(block: dict[str, Any], group_type: str) -> dict[str, Any]:
    return next(group for group in block["groups"] if group["groupType"] == group_type)


def _raises_format_error(raw: RawResponse, names: tuple[str, str]) -> SourceFormatError:
    """The parse must raise `SourceFormatError` and nothing else."""
    try:
        _parse(raw, names)
    except SourceFormatError as error:
        assert type(error) is SourceFormatError
        return error
    raise AssertionError("the parser returned a result instead of raising")


# ---------- TRUNCATION: every cut of every real sample kind ----------


def _cuts(length: int) -> list[int]:
    return [1, *(int(length * fraction) for fraction in CUT_FRACTIONS), length - 1]


@pytest.mark.parametrize("name", LINEUP_KINDS)
def test_every_cut_of_every_real_sample_kind_raises_the_typed_error(name: str) -> None:
    body = _bytes(name)
    cuts = _cuts(len(body))
    assert len(cuts) == 8 and len(set(cuts)) == 8
    for cut in cuts:
        error = _raises_format_error(_response(body[:cut]), NAMES[name])
        text = str(error)
        # The message names the problem, never a piece of the body.
        assert "Arsenal" not in text and "Raya" not in text and "Liverpool" not in text


def _parser_for(name: str) -> Callable[[RawResponse], ParseResult[LineupEntryRecord]]:
    return partial(
        parse_lineups, match_id=MATCH, home_team_name=NAMES[name][0], away_team_name=NAMES[name][1]
    )


@pytest.mark.parametrize("name", LINEUP_KINDS)
def test_a_cut_body_is_a_typed_error_through_parse_response_too(name: str) -> None:
    body = _bytes(name)
    for cut in _cuts(len(body)):
        with pytest.raises(SourceFormatError):
            parse_response(_response(body[:cut]), _parser_for(name))


@pytest.mark.parametrize("name", LINEUP_KINDS)
def test_every_proper_prefix_is_invalid_json_so_truncation_is_always_detected(name: str) -> None:
    """The finding behind the guard: the answer is ONE JSON object with no trailing text, so no
    proper prefix is valid JSON. Checked at every 97th byte and the last 64 cuts."""
    body = _bytes(name)
    assert json.loads(body) is not None
    assert not body.endswith((b"\n", b" ", b"\r", b"\t"))
    positions = [*range(1, len(body), 97), *range(len(body) - 64, len(body))]
    for cut in positions:
        with pytest.raises(ValueError):
            json.loads(body[:cut])


@pytest.mark.parametrize("name", OFFICIAL_KINDS)
def test_a_cut_official_body_never_gives_an_official_result(name: str) -> None:
    body = _bytes(name)
    for cut in _cuts(len(body)):
        with pytest.raises(SourceFormatError):
            _parse(_response(body[:cut]), NAMES[name])


def test_a_player_list_that_is_cut_but_still_valid_json_is_caught_by_the_group_guard() -> None:
    # MADE UP: the groups still list a player that the (shortened) players list lacks.
    body = _json(OFFICIAL)
    _block(_participants(body)[0])["players"].pop()
    with pytest.raises(SourceFormatError, match="position 0") as caught:
        _parse_json(body)
    assert "does not hold" in str(caught.value)


def test_a_group_that_lists_an_unknown_player_raises_naming_the_participant() -> None:
    body = _json(OFFICIAL)
    _group(_block(_participants(body)[1]), "SUBSTITUTES")["playerIds"].append("zzzzzzzz")
    with pytest.raises(SourceFormatError, match="position 1"):
        _parse_json(body)


# ---------- MISSING FIELDS ----------


def _set_player(body: dict[str, Any], index: int, change: dict[str, Any]) -> None:
    player = _block(_participants(body)[0])["players"][index]
    for key, value in change.items():
        if value is _REMOVE:
            del player[key]
        else:
            player[key] = value


_REMOVE: Final = object()


@pytest.mark.parametrize(
    ("field", "wanted"),
    [("id", "player id is missing"), ("listName", "player name is missing")],
)
def test_a_required_player_field_missing_raises_naming_the_position(
    field: str, wanted: str
) -> None:
    body = _json(OFFICIAL)
    _set_player(body, 3, {field: _REMOVE})
    with pytest.raises(SourceFormatError) as caught:
        _parse_json(body)
    text = str(caught.value)
    assert "position 3" in text and wanted in text
    assert "Raya" not in text


def test_a_blank_required_field_counts_as_missing() -> None:
    body = _json(OFFICIAL)
    _set_player(body, 4, {"listName": "   "})
    with pytest.raises(SourceFormatError, match="position 4"):
        _parse_json(body)


def test_a_player_in_no_group_raises_naming_the_position() -> None:
    body = _json(OFFICIAL)
    del _block(_participants(body)[0])["groups"]
    with pytest.raises(SourceFormatError, match="position 0"):
        _parse_json(body)


def test_a_participant_without_a_side_raises_naming_the_position() -> None:
    body = _json(OFFICIAL)
    del _participants(body)[1]["type"]
    with pytest.raises(SourceFormatError, match="position 20"):
        _parse_json(body)


def test_players_missing_for_one_participant_only_cannot_be_decided() -> None:
    body = _json(OFFICIAL)
    del _block(_participants(body)[1])["players"]
    with pytest.raises(SourceFormatError, match="cannot be decided"):
        _parse_json(body)


def test_a_player_that_is_not_an_object_leaves_a_group_id_without_a_player() -> None:
    body = _json(OFFICIAL)
    _block(_participants(body)[0])["players"][5] = "not a player"
    with pytest.raises(SourceFormatError, match="does not hold"):
        _parse_json(body)


def test_a_missing_shirt_number_is_kept_with_a_warning_naming_the_position() -> None:
    body = _json(OFFICIAL)
    _set_player(body, 6, {"number": _REMOVE})
    result = _parse_json(body)
    assert len(result.records) == 40
    assert result.records[6].shirt_number is None
    assert "entry at position 6: the shirt number is missing" in result.warnings


# ---------- DUPLICATES ----------


def test_the_same_player_twice_keeps_the_first_and_warns() -> None:
    clean = _parse_sample(OFFICIAL)
    body = _json(OFFICIAL)
    players = _block(_participants(body)[0])["players"]
    players.append(copy.deepcopy(players[2]))
    result = _parse_json(body)
    assert result.records == clean.records
    duplicates = [line for line in result.warnings if "duplicate player id" in line]
    assert len(duplicates) == 1
    assert "kept the entry at position 2, dropped the entry at position 20" in duplicates[0]
    assert result.availability is LineupAvailability.OFFICIAL


def test_a_dropped_copy_that_is_broken_still_raises() -> None:
    body = _json(OFFICIAL)
    players = _block(_participants(body)[0])["players"]
    broken = copy.deepcopy(players[2])
    del broken["listName"]
    players.append(broken)
    with pytest.raises(SourceFormatError, match="position 20"):
        _parse_json(body)


def test_two_players_with_the_same_name_and_number_but_different_ids_are_not_merged() -> None:
    body = _json(OFFICIAL)
    block = _block(_participants(body)[0])
    twin = copy.deepcopy(block["players"][12])
    twin["id"] = twin["participantId"] = "twin0001"
    block["players"].append(twin)
    _group(block, "SUBSTITUTES")["playerIds"].append("twin0001")
    result = _parse_json(body)
    assert len(result.records) == 41
    assert not any("duplicate" in line for line in result.warnings)
    # Not merged, but the shared shirt number is flagged.
    assert any("share a shirt number" in line for line in result.warnings)


def test_the_same_id_in_the_two_teams_is_not_a_duplicate() -> None:
    body = _json(OFFICIAL)
    home = _block(_participants(body)[0])
    away = _block(_participants(body)[1])
    player = copy.deepcopy(home["players"][12])
    away["players"].append(player)
    _group(away, "SUBSTITUTES")["playerIds"].append(player["id"])
    result = _parse_json(body)
    assert len(result.records) == 41
    assert not any("duplicate" in line for line in result.warnings)


# ---------- PREDICTED SAFETY ----------


def test_the_real_predicted_sample_gives_no_records_and_the_predicted_outcome() -> None:
    result = _parse_sample(PREDICTED)
    assert result.availability is LineupAvailability.PREDICTED
    assert result.records == ()
    assert result.skipped == 2 + 22  # the two coaches and 22 predicted players, all left out


def test_a_real_official_sample_without_its_official_marker_gives_no_records() -> None:
    for name in OFFICIAL_KINDS:
        body = _json(name)
        for participant in _participants(body):
            del participant["lineup"]
        # No lineup key at all: not a lineup answer, so the typed error (never records).
        with pytest.raises(SourceFormatError):
            _parse_json(body, name)
        # The marker removed but the key kept (null): absent, no records.
        body = _json(name)
        for participant in _participants(body):
            participant["lineup"] = None
        result = _parse_json(body, name)
        assert result.availability is LineupAvailability.ABSENT and result.records == ()


@pytest.mark.parametrize("name", OFFICIAL_KINDS)
def test_an_official_block_that_says_it_is_predicted_gives_no_records(name: str) -> None:
    # MADE UP: the block sits under `lineup` but carries the predicted type name.
    body = _json(name)
    for participant in _participants(body):
        _block(participant)["__typename"] = "PredictedLineup"
    result = _parse_json(body, name)
    assert result.availability is LineupAvailability.PREDICTED and result.records == ()


@pytest.mark.parametrize("name", OFFICIAL_KINDS)
def test_an_official_block_under_the_predicted_key_gives_no_records(name: str) -> None:
    # MADE UP: the official block is moved under `predictedLineup`.
    body = _json(name)
    for participant in _participants(body):
        participant["predictedLineup"] = participant.pop("lineup")
    result = _parse_json(body, name)
    assert result.availability is LineupAvailability.PREDICTED and result.records == ()


def test_a_predicted_group_inside_an_official_block_gives_no_records() -> None:
    # MADE UP: one group of the official block is renamed to the predicted group type.
    body = _json(OFFICIAL)
    for participant in _participants(body):
        _group(_block(participant), "STARTERS")["groupType"] = "PREDICTED_STARTERS"
    result = _parse_json(body)
    assert result.availability is LineupAvailability.PREDICTED and result.records == ()


def test_the_made_up_mixed_body_ends_in_the_safest_result() -> None:
    """MADE UP, documented in docs/BUILD_LOG.md: the home team has an official block, the away
    team a predicted block. Any predicted marker makes the whole answer predicted: not official,
    no records. The same holds for a predicted block grafted on both official participants."""
    mixed = _json(OFFICIAL)
    predicted = _json(PREDICTED)
    away = _participants(mixed)[1]
    away["predictedLineup"] = _participants(predicted)[1]["predictedLineup"]
    del away["lineup"]
    result = _parse_json(mixed)
    assert result.availability is LineupAvailability.PREDICTED and result.records == ()
    grafted = _json(OFFICIAL)
    for index, participant in enumerate(_participants(grafted)):
        participant["predictedLineup"] = _participants(predicted)[index]["predictedLineup"]
    result = _parse_json(grafted)
    assert result.availability is LineupAvailability.PREDICTED and result.records == ()


def test_an_official_block_grafted_on_the_predicted_sample_gives_no_records() -> None:
    body = _json(PREDICTED)
    official = _json(OFFICIAL)
    for index, participant in enumerate(_participants(body)):
        participant["lineup"] = copy.deepcopy(_block(_participants(official)[index]))
    result = _parse_json(body, PREDICTED)
    assert result.availability is LineupAvailability.PREDICTED and result.records == ()


def test_a_predicted_body_with_players_never_gives_records_even_when_all_marked_starters() -> None:
    body = _json(PREDICTED)
    for participant in _participants(body):
        block = participant["predictedLineup"]
        assert len(block["players"]) == 11
    result = _parse_json(body, PREDICTED)
    assert result.records == () and result.availability is LineupAvailability.PREDICTED


@pytest.mark.parametrize("name", LINEUP_KINDS)
def test_only_official_outcomes_ever_hold_records(name: str) -> None:
    result = _parse_sample(name)
    assert bool(result.records) == (result.availability is LineupAvailability.OFFICIAL)


# ---------- GARBAGE ----------


def _garbage_bodies() -> list[tuple[str, bytes]]:
    generator = random.Random(20261221)
    bodies: list[tuple[str, bytes]] = [
        # A first byte above 0x7F, so that no body is only whitespace (that is an empty answer).
        (f"random {size} bytes", b"\x80" + generator.randbytes(size - 1))
        for size in (1, 7, 64, 4096)
    ]
    bodies += [
        ("json null", b"null"),
        ("json empty list", b"[]"),
        ("json empty object", b"{}"),
        ("json true", b"true"),
        ("json number", b"42"),
        ("json text", b'"a text"'),
        ("a list of players", b'[{"id": "a"}]'),
        ("nested lists", b"[" * 100_000 + b"]" * 100_000),
        ("nested objects", b'{"a":' * 100_000 + b"1" + b"}" * 100_000),
        ("a BOM before the JSON", b"\xef\xbb\xbf{}"),
        ("non UTF-8 bytes", b"\xff\xfe\x00\x01 not text"),
        ("latin-1 text", '{"data": "caf\xe9"}'.encode("latin-1")),
        ("NUL bytes", b"\x00" * 50),
    ]
    return bodies


@pytest.mark.parametrize(("label", "body"), _garbage_bodies())
def test_garbage_is_always_the_typed_error(label: str, body: bytes) -> None:
    started = time.perf_counter()
    _raises_format_error(_response(body), ("A", "B"))
    assert time.perf_counter() - started < 10, label


def test_a_real_sample_with_a_non_utf8_byte_inside_is_the_typed_error() -> None:
    body = bytearray(_bytes(OFFICIAL))
    body[len(body) // 2] = 0xFF
    _raises_format_error(_response(bytes(body)), NAMES[OFFICIAL])


# ---------- ZERO PLAYERS, EMPTY, 204, CONTENT TYPE ----------


def test_the_real_missing_players_query_is_a_valid_empty_absent_result() -> None:
    result = _parse_sample(MISSING_QUERY)
    assert result.availability is LineupAvailability.ABSENT and result.records == ()


def test_zero_players_in_both_blocks_is_a_valid_empty_absent_result() -> None:
    body = _json(OFFICIAL)
    for participant in _participants(body):
        _block(participant)["players"] = []
    result = _parse_json(body)
    assert result.availability is LineupAvailability.ABSENT and result.records == ()


@pytest.mark.parametrize(
    ("status", "body"), [(204, b""), (200, b""), (200, b"  \n\t "), (204, b"{}")]
)
def test_204_and_empty_bodies_are_a_valid_empty_absent_result(status: int, body: bytes) -> None:
    result = parse_response(_response(body, status=status), lambda raw: _parse(raw, ("A", "B")))
    assert result.availability is LineupAvailability.ABSENT
    assert result.records == () and result.skipped == 0


@pytest.mark.parametrize("media", ["text/html", "text/plain; charset=utf-8", "application/xml"])
def test_a_wrong_content_type_is_the_typed_error(media: str) -> None:
    raw = _response(_bytes(OFFICIAL), headers={"content-type": media})
    error = _raises_format_error(raw, NAMES[OFFICIAL])
    assert "content type" in str(error) and media not in str(error)


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"content-type": "application/json; charset=utf-8"},
        {"Content-Type": "application/vnd.fs+json"},
    ],
)
def test_json_or_missing_content_types_are_accepted(headers: dict[str, str]) -> None:
    result = _parse(_response(_bytes(OFFICIAL), headers=headers), NAMES[OFFICIAL])
    assert len(result.records) == 40


# ---------- CHANGED FORMAT AND STALE CONFIGURATION (made up, from the real shapes) ----------

MADE_UP_BODIES: Final[tuple[tuple[str, bytes], ...]] = (
    ("a GraphQL error object", b'{"errors": [{"message": "made up"}]}'),
    ("an error object next to data", b'{"data": {"findEventById": null}, "errors": [{}]}'),
    ("an empty object", b"{}"),
    ("an unknown event id", b'{"data": {"findEventById": null}}'),
    ("an HTML challenge page", b"<html><body>Just a moment...</body></html>"),
    ("odds data (another query kind)", b'{"data": {"findOdds": {"markets": []}}}'),
    ("an event without participants", b'{"data": {"findEventById": {"id": "x"}}}'),
    ("participants that are not a list", b'{"data": {"findEventById": {"eventParticipants": 1}}}'),
    ("no participant at all", b'{"data": {"findEventById": {"eventParticipants": []}}}'),
)


@pytest.mark.parametrize(("label", "body"), MADE_UP_BODIES)
def test_changed_format_bodies_are_the_typed_error(label: str, body: bytes) -> None:
    _raises_format_error(_response(body), ("A", "B"))
    # An HTML page with an HTML content type fails earlier, on the content type.
    _raises_format_error(_response(body, headers={"content-type": "text/html"}), ("A", "B"))


def test_the_errors_key_next_to_a_real_lineup_is_the_typed_error() -> None:
    body = _json(OFFICIAL)
    body["errors"] = [{"message": "made up"}]
    with pytest.raises(SourceFormatError, match="reports errors"):
        _parse_json(body)


@pytest.mark.parametrize("name", OTHER_QUERY_KINDS)
def test_the_real_answers_of_other_queries_are_the_typed_error(name: str) -> None:
    # A stale query hash could make the site answer another query kind: never lineup data.
    _raises_format_error(_response(_bytes(name)), ("Arsenal", "Manchester City"))


def test_the_event_stage_keys_do_not_decide_anything() -> None:
    body = _json(OFFICIAL)
    for key in ("eventStage", "shouldUpdate", "updateFeedProviderId"):
        del body["data"]["findEventById"][key]
    assert len(_parse_json(body).records) == 40


def test_more_than_the_hard_player_limit_raises() -> None:
    body = _json(OFFICIAL)
    block = _block(_participants(body)[0])
    for index in range(MAX_PLAYERS_PER_TEAM):
        extra = copy.deepcopy(block["players"][12])
        extra["id"] = extra["participantId"] = f"extra{index:03d}"
        extra["number"] = str(100 + index)
        block["players"].append(extra)
        _group(block, "SUBSTITUTES")["playerIds"].append(extra["id"])
    with pytest.raises(SourceFormatError, match="position 0") as caught:
        _parse_json(body)
    assert f"more than {MAX_PLAYERS_PER_TEAM} players" in str(caught.value)
    assert MAX_PLAYERS_PER_TEAM == 60


# ---------- SANITY (made up lineups, flagged and kept) ----------


@pytest.mark.parametrize("name", OFFICIAL_KINDS)
def test_the_real_samples_raise_no_sanity_warning(name: str) -> None:
    result = _parse_sample(name)
    assert result.warnings == ("skipped 2 non-player entries",)


def _move_player(block: dict[str, Any], from_group: str, to_group: str, index: int) -> None:
    moved = _group(block, from_group)["playerIds"].pop(index)
    _group(block, to_group)["playerIds"].append(moved)


def _lines(result: ParseResult[LineupEntryRecord], text: str) -> list[str]:
    return [line for line in result.warnings if text in line]


def test_twelve_starters_are_flagged_and_kept() -> None:
    body = _json(OFFICIAL)
    _move_player(_block(_participants(body)[0]), "SUBSTITUTES", "STARTERS", 0)
    result = _parse_json(body)
    assert len(result.records) == 40
    starters = [r for r in result.records[:20] if r.role is LineupRole.STARTER]
    assert len(starters) == 12
    assert _lines(result, "home team: 12 starters in an official lineup, expected 11")
    assert not _lines(result, "away team")


def test_ten_starters_are_flagged_and_kept() -> None:
    body = _json(OFFICIAL)
    # The last starter of the away team (an outfield player) moves to the bench group.
    _move_player(_block(_participants(body)[1]), "STARTERS", "SUBSTITUTES", 10)
    result = _parse_json(body)
    assert len(result.records) == 40
    assert _lines(result, "away team: 10 starters in an official lineup, expected 11")
    assert EXPECTED_STARTERS == 11


def test_a_duplicate_shirt_number_in_one_team_is_flagged() -> None:
    body = _json(OFFICIAL)
    players = _block(_participants(body)[0])["players"]
    players[8]["number"] = players[9]["number"]
    result = _parse_json(body)
    assert _lines(result, "home team: 1 players share a shirt number")
    assert len(result.records) == 40


def test_the_same_shirt_number_in_the_two_teams_is_not_flagged() -> None:
    result = _parse_sample(OFFICIAL)
    numbers = [r.shirt_number for r in result.records]
    assert len(numbers) != len(set(numbers))  # the real teams share numbers across teams
    assert not _lines(result, "share a shirt number")


def test_an_oversized_bench_is_flagged() -> None:
    body = _json(OFFICIAL)
    block = _block(_participants(body)[0])
    for index in range(MAX_BENCH_PER_TEAM):
        extra = copy.deepcopy(block["players"][12])
        extra["id"] = extra["participantId"] = f"bench{index:03d}"
        extra["number"] = str(200 + index)
        block["players"].append(extra)
        _group(block, "SUBSTITUTES")["playerIds"].append(extra["id"])
    result = _parse_json(body)
    assert len(result.records) == 40 + MAX_BENCH_PER_TEAM
    assert _lines(result, f"home team: {9 + MAX_BENCH_PER_TEAM} bench players, more than 20")


def test_an_outfield_starter_without_a_position_is_normal_and_not_flagged() -> None:
    # The samples show no position for outfield players: only the goalkeeper has one.
    result = _parse_sample(OFFICIAL)
    starters = [r for r in result.records[:20] if r.role is LineupRole.STARTER]
    assert sum(1 for r in starters if r.position is None) == 10
    assert not _lines(result, "goalkeeper")


def test_a_team_without_a_starting_goalkeeper_is_flagged() -> None:
    body = _json(OFFICIAL)
    for player in _block(_participants(body)[0])["players"]:
        player["playerRoles"] = []
    result = _parse_json(body)
    assert _lines(result, "home team: 0 starters with the goalkeeper position, expected 1")
    assert all(r.position is None for r in result.records[:20])


def test_a_team_with_two_starting_goalkeepers_is_flagged() -> None:
    body = _json(OFFICIAL)
    players = _block(_participants(body)[0])["players"]
    players[4]["playerRoles"] = copy.deepcopy(players[0]["playerRoles"])
    result = _parse_json(body)
    assert _lines(result, "home team: 2 starters with the goalkeeper position, expected 1")


def test_sanity_warnings_never_hold_names_or_numbers_of_players() -> None:
    body = _json(OFFICIAL)
    players = _block(_participants(body)[0])["players"]
    players[8]["number"] = players[9]["number"]
    result = _parse_json(body)
    for line in result.warnings:
        assert not any(record.player_name in line for record in result.records)


# ---------- DETERMINISM, SIZE AND MEMORY, SAMPLES UNCHANGED ----------


@pytest.mark.parametrize("name", LINEUP_KINDS)
def test_the_same_sample_twice_gives_equal_results(name: str) -> None:
    assert _parse_sample(name) == _parse_sample(name)


def test_the_largest_real_lineup_sample_is_parsed_fast_and_light() -> None:
    sizes = {name: len(_bytes(name)) for name in LINEUP_KINDS}
    largest = max(sizes, key=lambda name: sizes[name])
    assert largest == FINISHED
    raw = _response(_bytes(largest))
    names = NAMES[largest]
    timings: list[float] = []
    for _ in range(5):
        started = time.perf_counter()
        _parse(raw, names)
        timings.append(time.perf_counter() - started)
    tracemalloc.start()
    try:
        result = _parse(raw, names)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert len(result.records) == 46
    # Far below the 512 MB host limit and generous enough to never be flaky.
    assert min(timings) < 2.0
    assert peak < 64 * 1024 * 1024


def test_the_real_sample_files_are_unchanged_by_these_tests() -> None:
    for name, expected in SAMPLE_HASHES.items():
        for _ in range(2):
            _parse_sample(name)
        assert hashlib.sha256(_bytes(name)).hexdigest() == expected
