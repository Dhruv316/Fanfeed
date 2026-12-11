"""Rubiscore `parse_player_ratings`, A15b step 1: parser hardening. Offline.

Two kinds of input, never mixed up:
- REAL samples (tests/fixtures/rubiscore), only READ. Every mutation is made on an in-memory copy
  (decoded, changed, encoded again). The four real kinds the parser reads are the browser-captured
  JSON and an early, a middle and the last poll. A test that needs a real file skips, with a
  reason, when it is absent.
- MADE UP data, built here and never saved under tests/fixtures. It proves a rule and says nothing
  about what Rubiscore really sends. The "stale query" and error bodies are UNVERIFIED guesses:
  no real sample has one.

Each mutated copy also carries a `note` key holding a secret marker. No error text may hold it,
nor a team name, nor the name of the mutated player.
"""

import json
import random
import re
import socket
import time
import tracemalloc
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import PlayerRatingRecord
from fanfeed.sources.rubiscore.ratings_checks import MAX_PLAYER_ENTRIES
from fanfeed.sources.rubiscore.ratings_parser import parse_player_ratings
from tests.unit.conftest import hash_rubiscore_samples

SAMPLES: Final = Path(__file__).resolve().parents[1] / "fixtures" / "rubiscore"
BROWSER_JSON: Final = "match_detail_live_20261129-164103.json"
RSC_TEXT: Final = "match_detail_live_20261129-164002.txt"
POLL_PATTERN: Final = "match_detail_poll_*.json"
FETCHED_AT: Final = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
SECRET: Final = "SECRET-BODY-TOKEN-4711"
# Words that must never be in an error text (team names of the real samples and the marker).
NEVER_IN_AN_ERROR: Final = ("Arsenal", "Manchester", SECRET)
KINDS: Final = ("browser", "early", "middle", "last")
# 1 byte, 10, 25, 50, 75, 90, 99 percent, and one byte less than the full length.
CUTS: Final = ("1 byte", "10%", "25%", "50%", "75%", "90%", "99%", "length - 1")
MiB: Final = 1024 * 1024
# The documented bound (docs/BUILD_LOG.md, `ratings_checks.py`): written out here on purpose, so
# that a change of the limit must also change this test.
BOUND: Final = 120

type Json = dict[str, Any]


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("a test touched the network")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


# ----------------------------------------------------------------------------------------------
# Helpers: the four real kinds, copies, and the parser call.
# ----------------------------------------------------------------------------------------------


def _polls() -> list[Path]:
    files = sorted(SAMPLES.glob(POLL_PATTERN))
    if not files:
        pytest.skip("the polling files (match_detail_poll_*.json) are absent from the samples")
    return files


def _kind_path(kind: str) -> Path:
    if kind == "browser":
        path = SAMPLES / BROWSER_JSON
    else:
        files = _polls()
        path = {"early": files[0], "middle": files[len(files) // 2], "last": files[-1]}[kind]
    if not path.is_file():
        pytest.skip(f"real sample {path.name} is absent from tests/fixtures/rubiscore")
    return path


def _kind_bytes(kind: str) -> bytes:
    return _kind_path(kind).read_bytes()


def _response(body: bytes, status: int = 200) -> RawResponse:
    return RawResponse(
        source=Source.RUBISCORE,
        url="https://made-up.invalid/api/match/1",
        status=status,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def _parse(body: bytes, status: int = 200) -> ParseResult[PlayerRatingRecord]:
    return parse_player_ratings(_response(body, status))


def _dump(answer: object) -> bytes:
    return json.dumps(answer, separators=(",", ":")).encode("utf-8")


def _mutated(kind: str, mutate: Callable[[Json], object]) -> bytes:
    """A real copy of `kind`, changed by `mutate(data.match)`, with the secret marker added."""
    answer: Json = json.loads(_kind_bytes(kind))
    match = answer["data"]["match"]
    match["note"] = SECRET
    mutate(match)
    return _dump(answer)


def _lineup_spots(match: Json) -> dict[int, tuple[str, str, int]]:
    """`playerId` -> (side, group, index) of every lineup player (found without the parser)."""
    spots: dict[int, tuple[str, str, int]] = {}
    for side in ("home", "away"):
        for group in ("starting", "subs"):
            for number, item in enumerate(match["lineups"][side][group]):
                spots[item["playerId"]] = (side, group, number)
    return spots


def _first_index(match: Json, wanted: str) -> int:
    """Index in `playerStats` of the first `rated_named`, `rated_unnamed` or `unrated` entry."""
    spots = _lineup_spots(match)
    for index, entry in enumerate(match["playerStats"]):
        rated = entry["rating"] != 0
        named = entry["playerId"] in spots
        if (wanted, rated, named) in (
            ("rated_named", True, True),
            ("rated_unnamed", True, False),
        ) or (wanted == "unrated" and not rated):
            return index
    raise AssertionError(f"no {wanted} entry in the copy")


def _assert_typed_error(
    body: bytes,
    *,
    position: int | None = None,
    contains: str | None = None,
    forbidden: tuple[str, ...] = (),
) -> SourceFormatError:
    """The parser raises `SourceFormatError` and nothing else; the text is safe."""
    with pytest.raises(SourceFormatError) as caught:
        _parse(body)
    error = caught.value
    text = " ".join((str(error), repr(error), *map(str, error.args)))
    for word in (*NEVER_IN_AN_ERROR, *forbidden):
        assert word not in text
    assert error.source is Source.RUBISCORE
    assert error.__cause__ is None
    assert error.__context__ is None
    if position is not None:
        assert re.search(rf"position {position}(?!\d)", text), text
    if contains is not None:
        assert contains in text, text
    return error


def _lineup(player_id: int, name: str, num: Any = 7, pos: Any = "M") -> dict[str, Any]:
    return {"num": num, "name": name, "pos": pos, "rating": None, "playerId": player_id}


def _made_up(
    stats: list[Any],
    *,
    home_lineup: list[Any] | None = None,
    away_lineup: list[Any] | None = None,
    **match: Any,
) -> bytes:
    """MADE UP: an answer in the layout of the samples (home team id 11, away team id 22)."""
    body: Json = {
        "eventId": 99,
        "home": {"name": "Made Up Home", "teamId": 11},
        "away": {"name": "Made Up Away", "teamId": 22},
        "playerStats": stats,
        "lineups": {
            "home": {"starting": home_lineup or [], "subs": []},
            "away": {"starting": away_lineup or [], "subs": []},
        },
        "note": SECRET,
    }
    body.update(match)
    return _dump({"ok": True, "data": {"match": body}})


# ----------------------------------------------------------------------------------------------
# Sample evidence: why truncation is detectable (one JSON object, ends in a brace).
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_each_real_kind_is_one_json_object_that_ends_in_a_brace(kind: str) -> None:
    body = _kind_bytes(kind)
    assert body.startswith(b'{"ok":true,"data":{')
    assert body.endswith(b"}")
    assert not body.endswith((b"\n", b" "))
    decoded = json.loads(body)
    assert isinstance(decoded, dict)
    with pytest.raises(ValueError, match="Expecting|Unterminated|Extra"):
        json.loads(body[:-1])


def test_every_real_poll_is_one_json_object_that_ends_in_a_brace() -> None:
    files = _polls()
    assert len(files) >= 1
    for path in files:
        body = path.read_bytes()
        assert body.endswith(b"}"), path.name
        assert isinstance(json.loads(body), dict), path.name


# ----------------------------------------------------------------------------------------------
# Truncation: every cut of every real kind is the typed error.
# ----------------------------------------------------------------------------------------------


def _cut_length(size: int, label: str) -> int:
    if label == "1 byte":
        return 1
    if label == "length - 1":
        return size - 1
    return max(1, size * int(label.rstrip("%")) // 100)


@pytest.mark.parametrize("label", CUTS)
@pytest.mark.parametrize("kind", KINDS)
def test_a_cut_real_body_raises_the_typed_error(kind: str, label: str) -> None:
    body = _kind_bytes(kind)
    cut = body[: _cut_length(len(body), label)]
    assert 0 < len(cut) < len(body)
    _assert_typed_error(cut)


@pytest.mark.parametrize("label", CUTS)
def test_a_cut_rsc_text_is_refused_too(label: str) -> None:
    path = SAMPLES / RSC_TEXT
    if not path.is_file():
        pytest.skip(f"real sample {RSC_TEXT} is absent from tests/fixtures/rubiscore")
    body = path.read_bytes()
    _assert_typed_error(body[: _cut_length(len(body), label)])


def test_a_cut_at_every_byte_of_the_browser_sample_raises_the_typed_error() -> None:
    body = _kind_bytes("browser")
    started = time.perf_counter()
    for length in range(1, len(body)):
        with pytest.raises(SourceFormatError):
            _parse(body[:length])
    print(f"\nevery-byte cuts: {len(body) - 1} cuts in {time.perf_counter() - started:.2f} s")


def test_the_one_limit_of_truncation_detection_is_a_complete_answer_with_fewer_players() -> None:
    # MADE UP state, and the honest limit (docs/BUILD_LOG.md): a body that is complete JSON but
    # was built by the site with fewer players cannot be told from a real one. Nothing is cut
    # from the bytes here; five players are removed from a decoded copy.
    full = _parse(_kind_bytes("browser"))
    fewer = _parse(_mutated("browser", lambda m: m["playerStats"].__delitem__(slice(-5, None))))
    assert len(fewer.records) <= len(full.records)
    assert fewer.skipped < full.skipped


# ----------------------------------------------------------------------------------------------
# Missing required fields of ONE rated player of a real copy.
# ----------------------------------------------------------------------------------------------

PLAYER_FIELDS: Final = (
    "stats.playerId",
    "stats.teamId",
    "stats.rating",
    "lineup.name",
    "lineup.playerId",
)


@pytest.mark.parametrize("field", PLAYER_FIELDS)
@pytest.mark.parametrize("kind", KINDS)
def test_a_missing_required_field_names_the_position(kind: str, field: str) -> None:
    seen: dict[str, Any] = {}

    def mutate(match: Json) -> None:
        index = _first_index(match, "rated_named")
        entry = match["playerStats"][index]
        side, group, number = _lineup_spots(match)[entry["playerId"]]
        seen.update(index=index, lineup=f"{side} {group} lineup item {number}")
        lineup_entry = match["lineups"][side][group][number]
        seen["name"] = lineup_entry["name"]
        target, key = field.split(".")
        (entry if target == "stats" else lineup_entry).pop(key)

    body = _mutated(kind, mutate)
    if field == "lineup.playerId":
        _assert_typed_error(body, contains=seen["lineup"], forbidden=(seen["name"],))
    else:
        _assert_typed_error(body, position=seen["index"], forbidden=(seen["name"],))


@pytest.mark.parametrize("kind", KINDS)
def test_a_rated_entry_without_a_whole_number_id_is_never_a_marker(kind: str) -> None:
    for wrong in ("774583", 774583.5, True, None, [1]):
        index = 0

        def mutate(match: Json, wrong: Any = wrong) -> None:
            nonlocal index
            index = _first_index(match, "rated_named")
            match["playerStats"][index]["playerId"] = wrong

        _assert_typed_error(_mutated(kind, mutate), position=index)


def test_every_player_id_turned_into_text_does_not_give_a_silent_empty_result() -> None:
    def mutate(match: Json) -> None:
        for entry in match["playerStats"]:
            entry["playerId"] = str(entry["playerId"])

    _assert_typed_error(_mutated("browser", mutate), position=0)


GLOBAL_FIELDS: Final[dict[str, Callable[[Json], object]]] = {
    "eventId": lambda m: m.pop("eventId"),
    "home.name": lambda m: m["home"].pop("name"),
    "away.name": lambda m: m["away"].pop("name"),
    "home.teamId": lambda m: m["home"].pop("teamId"),
    "away.teamId": lambda m: m["away"].pop("teamId"),
    "playerStats": lambda m: m.pop("playerStats"),
    "lineups": lambda m: m.pop("lineups"),
    "lineups.home": lambda m: m["lineups"].pop("home"),
    "lineups.away.starting": lambda m: m["lineups"]["away"].pop("starting"),
    "lineups.home.subs": lambda m: m["lineups"]["home"].pop("subs"),
}


@pytest.mark.parametrize("field", list(GLOBAL_FIELDS))
@pytest.mark.parametrize("kind", KINDS)
def test_a_missing_required_part_of_the_answer_raises(kind: str, field: str) -> None:
    _assert_typed_error(_mutated(kind, GLOBAL_FIELDS[field]))


@pytest.mark.parametrize("key", ["home", "away"])
def test_equal_team_ids_raise(key: str) -> None:
    def mutate(match: Json) -> None:
        other = "away" if key == "home" else "home"
        match[key]["teamId"] = match[other]["teamId"]

    _assert_typed_error(_mutated("browser", mutate), contains="team ids are the same")


@pytest.mark.parametrize("flag", [False, None, "true", 0, 1, [], {}])
def test_an_ok_flag_that_is_not_true_raises(flag: Any) -> None:
    answer: Json = json.loads(_kind_bytes("browser"))
    answer["ok"] = flag
    answer["data"]["match"]["note"] = SECRET
    _assert_typed_error(_dump(answer), contains="not ok")


def test_a_missing_ok_flag_is_accepted_because_the_structure_decides() -> None:
    # UNVERIFIED choice (docs/BUILD_LOG.md): 88 of 88 samples have `ok: true`; only a present
    # `ok` that is not true is an error answer.
    answer: Json = json.loads(_kind_bytes("browser"))
    del answer["ok"]
    assert _parse(_dump(answer)).records == _parse(_kind_bytes("browser")).records


# ----------------------------------------------------------------------------------------------
# Ratings outside the range, and the two edges of it.
# ----------------------------------------------------------------------------------------------

BAD_RATINGS: Final[list[Any]] = [
    10.01,
    11,
    100,
    -0.01,
    -5,
    1e9,
    float("nan"),
    float("inf"),
    float("-inf"),
    "7.5",
    True,
    [7],
    None,
]


@pytest.mark.parametrize("rating", BAD_RATINGS, ids=repr)
@pytest.mark.parametrize("kind", KINDS)
def test_a_rating_outside_the_range_or_of_another_type_raises(kind: str, rating: Any) -> None:
    index = 0

    def mutate(match: Json) -> None:
        nonlocal index
        index = _first_index(match, "rated_named")
        match["playerStats"][index]["rating"] = rating

    _assert_typed_error(_mutated(kind, mutate), position=index, contains="rating")


@pytest.mark.parametrize("kind", ["rated_unnamed", "unrated"])
def test_a_bad_rating_raises_for_unnamed_and_unrated_entries_too(kind: str) -> None:
    index = 0

    def mutate(match: Json) -> None:
        nonlocal index
        index = _first_index(match, kind)
        match["playerStats"][index]["rating"] = 11.5

    _assert_typed_error(_mutated("browser", mutate), position=index)


@pytest.mark.parametrize(("rating", "expected"), [(10, 10.0), (10.0, 10.0), (0.01, 0.01)])
def test_the_edges_of_the_range_are_accepted(rating: float, expected: float) -> None:
    index = 0

    def mutate(match: Json) -> None:
        nonlocal index
        index = _first_index(match, "rated_named")
        match["playerStats"][index]["rating"] = rating

    result = _parse(_mutated("browser", mutate))
    assert result.records[0].rating == expected


# ----------------------------------------------------------------------------------------------
# Duplicates: first kept, later dropped, warning; no merge without a reliable key.
# ----------------------------------------------------------------------------------------------


def _warning_for(player_id: int, side: str, kept: int, dropped: int) -> str:
    return (
        f"duplicate player id '{player_id}' for the {side} team: kept the entry at position"
        f" {kept}, dropped the entry at position {dropped}"
    )


@pytest.mark.parametrize("kind", KINDS)
def test_a_duplicated_rated_player_keeps_the_first_entry(kind: str) -> None:
    base = _parse(_kind_bytes(kind))
    seen: dict[str, Any] = {}

    def mutate(match: Json) -> None:
        index = _first_index(match, "rated_named")
        entry = dict(match["playerStats"][index])
        side = "home" if entry["teamId"] == match["home"]["teamId"] else "away"
        seen.update(
            index=index, player=entry["playerId"], side=side, last=len(match["playerStats"])
        )
        entry["rating"] = 9.99
        match["playerStats"].append(entry)

    result = _parse(_mutated(kind, mutate))
    assert result.records == base.records
    assert result.skipped == base.skipped
    expected = _warning_for(seen["player"], seen["side"], seen["index"], seen["last"])
    assert result.warnings == (*base.warnings, expected)


@pytest.mark.parametrize("kind", KINDS)
def test_a_copy_before_the_original_wins_because_it_is_first(kind: str) -> None:
    base = _parse(_kind_bytes(kind))
    seen: dict[str, Any] = {}

    def mutate(match: Json) -> None:
        index = _first_index(match, "rated_named")
        original = match["playerStats"][index]
        first = dict(original)
        first["rating"] = 9.5
        seen["player"] = original["playerId"]
        match["playerStats"].insert(index, first)

    result = _parse(_mutated(kind, mutate))
    kept = [r for r in result.records if r.source_player_id == str(seen["player"])]
    assert [r.rating for r in kept] == [9.5]
    assert len(result.records) == len(base.records)
    assert sum("duplicate player id" in line for line in result.warnings) == 1


@pytest.mark.parametrize("kind", KINDS)
def test_every_named_rated_player_duplicated_twice_gives_the_same_records(kind: str) -> None:
    base = _parse(_kind_bytes(kind))
    added = 0

    def mutate(match: Json) -> None:
        nonlocal added
        spots = _lineup_spots(match)
        for entry in list(match["playerStats"]):
            if entry["rating"] != 0 and entry["playerId"] in spots:
                match["playerStats"].extend([dict(entry), dict(entry)])
                added += 2

    result = _parse(_mutated(kind, mutate))
    assert result.records == base.records
    assert result.skipped == base.skipped
    assert sum("duplicate player id" in line for line in result.warnings) == added
    assert len(result.records) == len(base.records)


@pytest.mark.parametrize("wanted", ["unrated", "rated_unnamed"])
def test_a_duplicate_of_an_unrated_or_unnamed_entry_is_dropped_with_one_warning(
    wanted: str,
) -> None:
    base = _parse(_kind_bytes("browser"))

    def mutate(match: Json) -> None:
        index = _first_index(match, wanted)
        match["playerStats"].append(dict(match["playerStats"][index]))

    result = _parse(_mutated("browser", mutate))
    assert result.records == base.records
    assert result.skipped == base.skipped
    assert len(result.warnings) == len(base.warnings) + 1
    assert "duplicate player id" in result.warnings[-1]


def test_a_broken_later_copy_still_raises() -> None:
    last_index = 0

    def mutate(match: Json) -> None:
        nonlocal last_index
        copy = dict(match["playerStats"][_first_index(match, "rated_named")])
        copy["rating"] = 11.5
        match["playerStats"].append(copy)
        last_index = len(match["playerStats"]) - 1

    _assert_typed_error(_mutated("browser", mutate), position=last_index)


def test_a_copy_without_an_id_is_never_merged_by_name() -> None:
    last_index = 0

    def mutate(match: Json) -> None:
        nonlocal last_index
        copy = dict(match["playerStats"][_first_index(match, "rated_named")])
        del copy["playerId"]
        match["playerStats"].append(copy)
        last_index = len(match["playerStats"]) - 1

    _assert_typed_error(_mutated("browser", mutate), position=last_index)


def test_two_players_with_the_same_name_and_shirt_number_but_other_ids_are_both_kept() -> None:
    base = _parse(_kind_bytes("browser"))
    seen: dict[str, Any] = {}

    def mutate(match: Json) -> None:
        index = _first_index(match, "rated_named")
        entry = match["playerStats"][index]
        side, group, number = _lineup_spots(match)[entry["playerId"]]
        twin_id = 987654321
        twin = dict(match["lineups"][side][group][number])
        twin["playerId"] = twin_id
        match["lineups"][side][group].append(twin)
        match["playerStats"].append({**entry, "playerId": twin_id, "rating": 6.0})
        seen.update(name=twin["name"], num=twin["num"])

    result = _parse(_mutated("browser", mutate))
    assert len(result.records) == len(base.records) + 1
    twins = [r for r in result.records if r.player_name == seen["name"]]
    assert len(twins) == 2
    assert {r.shirt_number for r in twins} == {seen["num"]}
    assert not any("duplicate" in line for line in result.warnings)


def test_the_same_id_on_the_other_side_is_not_a_duplicate_and_the_lineups_decide() -> None:
    index = 0

    def mutate(match: Json) -> None:
        nonlocal index
        entry = dict(match["playerStats"][_first_index(match, "rated_named")])
        entry["teamId"] = (
            match["away"]["teamId"]
            if entry["teamId"] == match["home"]["teamId"]
            else match["home"]["teamId"]
        )
        match["playerStats"].append(entry)
        index = len(match["playerStats"]) - 1

    _assert_typed_error(_mutated("browser", mutate), position=index, contains="other side")


# ----------------------------------------------------------------------------------------------
# Zero rated players, empty bodies and the made up error bodies.
# ----------------------------------------------------------------------------------------------


def test_an_empty_player_stats_list_is_a_valid_empty_result() -> None:
    # A real copy emptied by the test: MADE UP state (what Rubiscore sends before ratings exist
    # is UNVERIFIED).
    result = _parse(_mutated("browser", lambda m: m.__setitem__("playerStats", [])))
    assert result.records == ()
    assert result.skipped == 0
    assert result.warnings == ()
    assert result.is_empty


def test_an_empty_player_stats_list_needs_no_lineups() -> None:
    def mutate(match: Json) -> None:
        match["playerStats"] = []
        del match["lineups"]

    assert _parse(_mutated("browser", mutate)).records == ()


@pytest.mark.parametrize("kind", ["browser", "last"])
def test_only_zero_ratings_is_a_valid_empty_result_with_every_entry_counted(kind: str) -> None:
    def mutate(match: Json) -> None:
        for entry in match["playerStats"]:
            entry["rating"] = 0

    result = _parse(_mutated(kind, mutate))
    assert result.records == ()
    assert result.skipped == 40
    assert result.warnings == tuple(f"skipped entry at position {n}: not rated" for n in range(40))


def test_a_missing_player_stats_key_still_raises_not_a_silent_empty_result() -> None:
    _assert_typed_error(_mutated("browser", lambda m: m.pop("playerStats")), contains="playerStats")


@pytest.mark.parametrize("items", [[1, 2, 3], [{"x": 1}], ["a"], [[]], [None, None]])
def test_a_player_stats_list_with_no_rating_entry_at_all_raises(items: list[Any]) -> None:
    _assert_typed_error(_made_up(items), contains="none of the")


@pytest.mark.parametrize("body", [b"", b"   ", b"\n\r\n\t", b"\x20" * 5000])
def test_an_empty_body_follows_the_a06b_contract(body: bytes) -> None:
    result = _parse(body)
    assert result.records == ()
    assert result.skipped == 0


def test_http_204_is_an_empty_result_whatever_the_body_holds() -> None:
    assert _parse(b"", status=204).is_empty
    assert _parse(b"not json", status=204).is_empty


# MADE UP bodies of "wrong query" kinds. UNVERIFIED: no sample shows what Rubiscore really
# answers for an unknown match id, an error, or a block. None of them is claimed to be real.
MADE_UP_ERROR_BODIES: Final[dict[str, bytes]] = {
    "ok false with an error text": b'{"ok":false,"error":"not found"}',
    "ok false and no data": b'{"ok":false,"data":null}',
    "ok true and null data": b'{"ok":true,"data":null}',
    "empty data": b'{"ok":true,"data":{}}',
    "null match": b'{"ok":true,"data":{"match":null}}',
    "empty match": b'{"ok":true,"data":{"match":{}}}',
    "match is a list": b'{"ok":true,"data":{"match":[]}}',
    "error object": b'{"error":{"code":404,"message":"Not Found"}}',
    "status object": b'{"statusCode":404,"message":"Not Found"}',
    "empty object": b"{}",
    "empty list": b"[]",
    "html page": b"<!DOCTYPE html><html><head><title>Made up page</title></head></html>",
    "html page in upper case": b"<HTML><BODY>made up</BODY></HTML>",
    "plain text": b"Made up: too many requests",
    "a challenge looking page": b"<html><body><h1>Made up: checking</h1></body></html>",
    "match without ratings key": (
        b'{"ok":true,"data":{"match":{"eventId":1,"home":{"name":"A","teamId":1},'
        b'"away":{"name":"B","teamId":2},"players":[]}}}'
    ),
}


@pytest.mark.parametrize("label", list(MADE_UP_ERROR_BODIES))
def test_made_up_error_and_stale_bodies_end_in_the_typed_error(label: str) -> None:
    error = _assert_typed_error(MADE_UP_ERROR_BODIES[label])
    assert not isinstance(error, type(None))
    assert "Made up" not in str(error)


def test_a_real_copy_that_says_not_ok_is_an_error_even_with_a_full_match_inside() -> None:
    answer: Json = json.loads(_kind_bytes("browser"))
    answer["ok"] = False
    _assert_typed_error(_dump(answer), contains="not ok")


# ----------------------------------------------------------------------------------------------
# Garbage: seeded random bytes, JSON that is not an answer, nesting, bad encodings.
# ----------------------------------------------------------------------------------------------


def _random_bodies() -> list[bytes]:
    rng = random.Random(1515)
    bodies: list[bytes] = []
    while len(bodies) < 60:
        body = bytes(rng.randrange(256) for _ in range(rng.randrange(1, 2001)))
        if not body.isspace():
            bodies.append(body)
    return bodies


GARBAGE: Final[dict[str, bytes]] = {
    "json null": b"null",
    "json true": b"true",
    "json zero": b"0",
    "json text": b'"text"',
    "json nan": b"NaN",
    "empty list": b"[]",
    "list of empty lists": b"[[],[]]",
    "list of objects": b'[{"data":{"match":{}}}]',
    "empty object": b"{}",
    "object with data list": b'{"data":[]}',
    "nested lists 900": b"[" * 900 + b"]" * 900,
    "nested lists 200000 open": b"[" * 200_000,
    "nested objects 5000": b'{"a":' * 5000 + b"1" + b"}" * 5000,
    "nested data objects": b'{"data":' * 3000 + b"1" + b"}" * 3000,
    "non utf8 bytes": b"\xff\xfe\x00\x80\xc3\x28",
    "lone continuation byte": b'{"ok":true,"x":"\x80"}',
    "utf16 without bom": '{"ok":true}'.encode("utf-16-le"),
    "number with 6000 digits": b"1" * 6000,
    "object with 6000 digit value": b'{"ok":true,"v":' + b"1" * 6000 + b"}",
    "trailing garbage": _dump({"ok": True, "data": {"match": {}}}) + b"garbage",
    "two objects": b"{}{}",
    "byte order mark only": b"\xef\xbb\xbf",
    "nul bytes": b"\x00" * 100,
    "html": b"<html></html>",
}


@pytest.mark.parametrize("label", list(GARBAGE))
def test_fixed_garbage_bodies_end_in_the_typed_error(label: str) -> None:
    started = time.perf_counter()
    _assert_typed_error(GARBAGE[label])
    assert time.perf_counter() - started < 10.0


@pytest.mark.parametrize("number", range(60))
def test_seeded_random_bytes_end_in_the_typed_error(number: int) -> None:
    _assert_typed_error(_random_bodies()[number])


def test_seeded_random_json_values_end_in_the_typed_error() -> None:
    rng = random.Random(7)

    def value(depth: int) -> Any:
        kind = rng.randrange(7 if depth < 4 else 5)
        if kind == 0:
            return None
        if kind == 1:
            return rng.choice([True, False])
        if kind == 2:
            return rng.randrange(-5, 10**6)
        if kind == 3:
            return rng.random() * 100
        if kind == 4:
            return "".join(rng.choice("abc xyz\n") for _ in range(rng.randrange(8)))
        if kind == 5:
            return [value(depth + 1) for _ in range(rng.randrange(4))]
        return {rng.choice("abcdefg"): value(depth + 1) for _ in range(rng.randrange(4))}

    for _ in range(100):
        _assert_typed_error(_dump(value(0)))


# ----------------------------------------------------------------------------------------------
# Fuzz: seeded random changes inside the parts of a real copy that the parser reads.
# The answer must be a result or the typed error, never another exception.
# ----------------------------------------------------------------------------------------------

READ_KEYS: Final = ("eventId", "home", "away", "playerStats", "lineups")
JUNK: Final[list[Any]] = [
    None,
    True,
    False,
    0,
    1,
    -1,
    7,
    10**30,
    2.5,
    -0.5,
    "",
    "x",
    " ",
    "0",
    [],
    {},
    [None],
    [[]],
    {"a": 1},
    float("nan"),
    float("inf"),
]


def _paths(node: Any, path: tuple[Any, ...]) -> list[tuple[Any, ...]]:
    found = [path]
    if isinstance(node, dict):
        for key, child in node.items():
            found.extend(_paths(child, (*path, key)))
    elif isinstance(node, list):
        for index, child in enumerate(node):
            found.extend(_paths(child, (*path, index)))
    return found


def _fuzz(kind: str, seed: int, count: int) -> int:
    rng = random.Random(seed)
    original: Json = json.loads(_kind_bytes(kind))
    paths = [
        path
        for key in READ_KEYS
        for path in _paths(original["data"]["match"][key], (key,))
        if len(path) > 0
    ]
    results = errors = 0
    for _ in range(count):
        answer: Json = json.loads(_dump(original))
        path = rng.choice(paths)
        parent: Any = answer["data"]["match"]
        for step in path[:-1]:
            parent = parent[step]
        if rng.random() < 0.3:
            del parent[path[-1]]
        else:
            parent[path[-1]] = rng.choice(JUNK)
        answer["data"]["match"]["note"] = SECRET
        try:
            result = _parse(_dump(answer))
        except SourceFormatError as error:
            errors += 1
            assert SECRET not in str(error)
            assert "Arsenal" not in str(error)
            assert error.__context__ is None
            continue
        results += 1
        keys = [(r.team_name, r.source_player_id) for r in result.records]
        assert len(keys) == len(set(keys))
        assert len(result.records) <= 40
    return results + errors


@pytest.mark.parametrize(("kind", "seed", "count"), [("browser", 1, 400), ("last", 2, 200)])
def test_seeded_changes_inside_a_real_copy_give_a_result_or_the_typed_error(
    kind: str, seed: int, count: int
) -> None:
    assert _fuzz(kind, seed, count) == count


# ----------------------------------------------------------------------------------------------
# Sanity: more players than the bound.
# ----------------------------------------------------------------------------------------------


def _stats_for(count: int) -> tuple[list[Any], list[Any], list[Any]]:
    stats: list[Any] = []
    home: list[Any] = []
    away: list[Any] = []
    for number in range(1, count + 1):
        side_home = number % 2 == 1
        stats.append(
            {"playerId": number, "teamId": 11 if side_home else 22, "rating": 6.0, "minutes": 1}
        )
        (home if side_home else away).append(_lineup(number, f"Made Up Player {number}"))
    return stats, home, away


def test_the_documented_bound_is_the_code_bound() -> None:
    assert MAX_PLAYER_ENTRIES == BOUND


def test_made_up_input_at_the_bound_is_accepted() -> None:
    stats, home, away = _stats_for(BOUND)
    result = _parse(_made_up(stats, home_lineup=home, away_lineup=away))
    assert len(result.records) == BOUND


def test_made_up_input_above_the_bound_raises_before_any_record_is_built() -> None:
    stats, home, away = _stats_for(BOUND + 1)
    _assert_typed_error(
        _made_up(stats, home_lineup=home, away_lineup=away), contains="more than the limit"
    )


def test_made_up_lineups_above_the_bound_raise() -> None:
    stats, home, away = _stats_for(BOUND + 2)
    body = _made_up(stats[:2], home_lineup=home, away_lineup=away)
    _assert_typed_error(body, contains="data.match.lineups")


def test_made_up_huge_list_of_markers_raises_fast_and_small() -> None:
    body = _made_up([1] * 200_000)
    tracemalloc.start()
    started = time.perf_counter()
    try:
        _assert_typed_error(body, contains="more than the limit")
        seconds = time.perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    print(f"\n200,000 markers ({len(body)} bytes): {seconds * 1000:.1f} ms, peak {peak} B")
    assert seconds < 10.0
    assert peak < 64 * MiB


# ----------------------------------------------------------------------------------------------
# Real series, size and memory, samples unchanged.
# ----------------------------------------------------------------------------------------------


def test_all_real_polls_parse_through_the_hardened_parser() -> None:
    files = _polls()
    tracemalloc.start()
    started = time.perf_counter()
    records = 0
    try:
        for path in files:
            result = _parse(path.read_bytes())
            assert len(result.records) <= 40, path.name
            assert not any("duplicate" in line for line in result.warnings), path.name
            records += len(result.records)
        seconds = time.perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    print(
        f"\nall polls: {len(files)} files, {records} records, {seconds:.3f} s,"
        f" peak {peak / 1024:.0f} KiB"
    )
    assert len(files) == 87 or len(files) > 0
    assert seconds < 120.0
    assert peak < 128 * MiB


def test_the_largest_real_sample_is_fast_and_small() -> None:
    paths = [_kind_path("browser"), *_polls()]
    largest = max(paths, key=lambda path: path.stat().st_size)
    body = largest.read_bytes()
    tracemalloc.start()
    started = time.perf_counter()
    try:
        result = _parse(body)
        seconds = time.perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    print(
        f"\nlargest real sample {largest.name}: {len(body)} bytes, {len(result.records)} records,"
        f" {seconds * 1000:.2f} ms, peak {peak / 1024:.0f} KiB"
    )
    assert seconds < 5.0
    assert peak < 16 * MiB


def test_the_hardening_tests_leave_the_real_samples_unchanged() -> None:
    before = hash_rubiscore_samples(SAMPLES)
    if not before:
        pytest.skip("tests/fixtures/rubiscore is absent")
    for kind in KINDS:
        body = _kind_bytes(kind)
        _parse(body)
        for label in CUTS:
            with pytest.raises(SourceFormatError):
                _parse(body[: _cut_length(len(body), label)])
        _parse(_mutated(kind, lambda m: m.__setitem__("playerStats", [])))
    assert hash_rubiscore_samples(SAMPLES) == before
