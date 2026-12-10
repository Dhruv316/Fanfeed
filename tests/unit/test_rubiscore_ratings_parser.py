"""Rubiscore `parse_player_ratings` (A15a step 2). Offline: nothing here touches the network.

Two kinds of input:
- the REAL samples in tests/fixtures/rubiscore (read only; a test is skipped, with a reason, when
  a sample is absent). Counts are checked against plain text counts of the raw bytes, not the
  parser's logic. The hand-checked ratings were read by the author from the raw sample (the
  comment above the table says where) and each one is also found in the raw text by the test;
- JSON that is MADE UP in this file (never saved under tests/fixtures). It proves the rules and
  says nothing about the real site.

The polling files (`match_detail_poll_*.json`) are NOT in the project this build was made from.
The early, middle, last-before-full-time and last poll tests skip with a reason until they are.
"""

import hashlib
import json
import re
import socket
import time
import tracemalloc
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Final
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import PlayerRatingRecord
from fanfeed.sources.rubiscore.ratings_parser import parse_player_ratings
from fanfeed.sources.rubiscore.ratings_reader import read_raw_rating_entries
from tests.unit.conftest import hash_rubiscore_samples

SAMPLES: Final = Path(__file__).resolve().parents[1] / "fixtures" / "rubiscore"
# The browser-captured match data JSON (the ratings source, docs/BUILD_LOG.md "A15 step 1").
BROWSER_JSON: Final = "match_detail_live_20261129-164103.json"
# The page's RSC payload, one minute EARLIER (16:40:02). Not JSON: the parser does not read it.
RSC_TEXT: Final = "match_detail_live_20261129-164002.txt"
POLL_PATTERN: Final = "match_detail_poll_*.json"
FETCHED_AT: Final = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
SECRET: Final = "SECRET-BODY-TOKEN-4711"

# Plain patterns over the raw bytes (key order and no spaces, as observed in the sample).
ENTRY: Final = re.compile(rb'\{"playerId":(\d+),"teamId":(\d+),"rating":([0-9.]+)[,}]')
LINEUP_ID: Final = b'"playerId":%d,"href":"/football/player/'


def _sample_bytes(name: str) -> bytes:
    path = SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/rubiscore")
    return path.read_bytes()


def _response(body: bytes, fetched_at: datetime = FETCHED_AT) -> RawResponse:
    return RawResponse(
        source=Source.RUBISCORE,
        url="https://made-up.invalid/api/match/1",
        status=200,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=fetched_at,
        elapsed_ms=0,
    )


def _parse(body: bytes) -> ParseResult[PlayerRatingRecord]:
    return parse_player_ratings(_response(body))


def _plain_counts(body: bytes) -> tuple[int, int, int]:
    """(rated with a lineup entry, rated without one, unrated) by plain text, no JSON decoding.

    Each `playerStats` entry start is matched by a fixed pattern; a rating written `0` is
    unrated; a rated id counts as "with a lineup entry" when the raw text holds the lineup form
    `"playerId":<id>,"href":"/football/player/` (observed: every lineup entry has `href` after
    `playerId`; `motm` has `award` there, so it is not counted).
    """
    named = unnamed = unrated = 0
    for player_id, _team, rating in ENTRY.findall(body):
        if rating == b"0":
            unrated += 1
        elif body.count(LINEUP_ID % int(player_id)) == 1:
            named += 1
        else:
            unnamed += 1
    return named, unnamed, unrated


def _check_counts(body: bytes) -> ParseResult[PlayerRatingRecord]:
    """The counts every sample kind must satisfy. Returns the result for further checks."""
    result = _parse(body)
    entries = read_raw_rating_entries(_response(body))
    named, unnamed, unrated = _plain_counts(body)
    not_rated = [w for w in result.warnings if w.endswith(": not rated")]
    no_name = [w for w in result.warnings if "is not in the lineups" in w]
    assert len(result.records) + len(not_rated) + len(no_name) == len(entries.entries)
    assert result.skipped == len(not_rated) + len(no_name) + entries.skipped_markers
    assert len(result.records) == named
    assert len(no_name) == unnamed
    assert len(not_rated) == unrated
    return result


# ----------------------------------------------------------------------------------------------
# Real sample: the browser-captured match data JSON.
# ----------------------------------------------------------------------------------------------


def test_browser_sample_counts_equal_plain_text_counts() -> None:
    body = _sample_bytes(BROWSER_JSON)
    result = _check_counts(body)
    # The numbers of the step 1 study: 40 entries, 22 rated (17 join the lineups), 18 unrated.
    assert (len(result.records), result.skipped) == (17, 23)
    assert _plain_counts(body) == (17, 5, 18)


def test_browser_sample_records_come_out_in_source_order() -> None:
    body = _sample_bytes(BROWSER_JSON)
    expected = [
        player_id.decode()
        for player_id, _team, rating in ENTRY.findall(body)
        if rating != b"0" and body.count(LINEUP_ID % int(player_id)) == 1
    ]
    assert [r.source_player_id for r in _parse(body).records] == expected
    offsets = [body.index(b'{"playerId":%s,' % pid.encode()) for pid in expected]
    assert offsets == sorted(offsets)


def test_browser_sample_warnings_name_positions_in_order() -> None:
    result = _parse(_sample_bytes(BROWSER_JSON))
    positions = [int(w.split("position ")[1].split(":")[0]) for w in result.warnings]
    assert positions == sorted(positions)
    # Read by hand: positions 29, 31, 33, 34, 35 are rated ids that are not in `lineups`.
    no_name = [p for p, w in zip(positions, result.warnings, strict=True) if "lineups" in w]
    assert no_name == [29, 31, 33, 34, 35]
    assert (
        "skipped entry at position 35: rated, but player id 10000606219 is not in the lineups,"
        " so it has no player name"
    ) in result.warnings


# Hand-checked ratings. Read by the author from the raw file
# `match_detail_live_20261129-164103.json`
# (Arsenal home, team id 44; Manchester City away, team id 66; about 10 minutes in):
# `rating` from the entry in `data.match.playerStats` at the given index, name, `num`, `pos`
# and role from the entry with the same `playerId` in `data.match.lineups.<side>.<group>`.
# Columns: playerStats index, playerId, team, name, num, pos, rating as written, lineup group.
HAND_CHECKED: Final = [
    # First entry of the file (start), away starter.
    (0, 135295, "Manchester City", "Jeremy Doku", 11, "M", 6.46, "away starting"),
    # One decimal as the source writes it (`"rating":6.5`), home starter.
    (1, 189856, "Arsenal", "Ezri Konsa", 15, "D", 6.5, "home starting"),
    # One decimal (`6.3`); this player is 6.7 one minute earlier in the RSC file (test below).
    (4, 240440, "Arsenal", "Gabriel dos Santos Magalhães", 6, "D", 6.3, "home starting"),
    # Away goalkeeper.
    (9, 428410, "Manchester City", "Gianluigi Donnarumma", 1, "G", 6.09, "away starting"),
    # Lowest rating of the file.
    (12, 586156, "Manchester City", "Marc Guehi", 6, "D", 5.89, "away starting"),
    # Highest rating of the file, also `motm`.
    (17, 691401, "Arsenal", "Noni Madueke", 20, "M", 6.9, "home starting"),
    # Home goalkeeper.
    (19, 774583, "Arsenal", "David Raya", 1, "G", 6.83, "home starting"),
    # One decimal, away.
    (20, 793684, "Manchester City", "Matheus Nunes", 27, "D", 6.6, "away starting"),
    # Forward.
    (21, 900168, "Manchester City", "Erling Haaland", 9, "F", 6.33, "away starting"),
    # Last RECORD of the file (end; index 39 after it is an unrated substitute).
    (38, 10000759190, "Manchester City", "Ayyoub Bouaddi", 32, "M", 6.24, "away starting"),
]


def test_hand_checked_ratings_in_full() -> None:
    by_id = {r.source_player_id: r for r in _parse(_sample_bytes(BROWSER_JSON)).records}
    for _index, player_id, team, name, num, pos, rating, _group in HAND_CHECKED:
        record = by_id[str(player_id)]
        assert record.source is Source.RUBISCORE
        assert record.match_id == "10000167312"
        assert record.team_name == team
        assert record.player_name == name
        assert record.shirt_number == num
        assert record.position == pos
        assert record.rating == rating
        assert record.fetched_at == FETCHED_AT


def test_hand_checked_values_are_in_the_raw_text() -> None:
    # Independent of the parser: the expected values, written as the file writes them, occur in
    # the raw text at the expected index of `playerStats` and in the expected lineup entry.
    text = _sample_bytes(BROWSER_JSON).decode("utf-8")
    starts = [m.start() for m in ENTRY.finditer(text.encode("utf-8"))]
    raw = text.encode("utf-8")
    for index, player_id, team, name, num, pos, rating, _group in HAND_CHECKED:
        team_id = 44 if team == "Arsenal" else 66
        entry = f'{{"playerId":{player_id},"teamId":{team_id},"rating":{rating!r}'.encode()
        assert raw.count(entry) == 1
        assert raw.index(entry) == starts[index]
        lineup = f'"num":{num},"name":{json.dumps(name, ensure_ascii=False)},"pos":"{pos}",'
        assert lineup in text
        assert text.index(f'"playerId":{player_id},"href"') > text.index(lineup)


def test_hand_checked_set_covers_what_the_step_requires() -> None:
    teams = {row[2] for row in HAND_CHECKED}
    assert teams == {"Arsenal", "Manchester City"}
    assert {row[5] for row in HAND_CHECKED} >= {"G", "D", "M", "F"}
    assert any(
        str(row[6]).count(".") == 1 and len(str(row[6]).split(".")[1]) == 1 for row in HAND_CHECKED
    )
    assert HAND_CHECKED[0][0] == 0 and HAND_CHECKED[-1][0] == 38
    assert len(HAND_CHECKED) >= 8


def test_unrated_substitutes_give_no_record_and_are_counted() -> None:
    # Read by hand: index 2 is Ben White (home subs, `"rating":0,"minutes":0`) and index 39,
    # the LAST entry of the file, is Floyd Samba (away subs, rating 0). A substitute WITH a
    # rating is in no real sample (about 10 minutes in, no substitution yet): BLOCKED.
    body = _sample_bytes(BROWSER_JSON)
    assert b'{"playerId":201898,"teamId":44,"rating":0,"minutes":0}' in body
    assert b'{"playerId":10000921471,"teamId":66,"rating":0,"minutes":0}' in body
    result = _parse(body)
    ids = {r.source_player_id for r in result.records}
    assert not ids & {"201898", "10000921471"}
    assert "skipped entry at position 2: not rated" in result.warnings
    assert result.warnings[-1] == "skipped entry at position 39: not rated"
    assert all(r.rating > 0 for r in result.records)


def test_a_rating_differs_between_the_earlier_and_later_snapshot() -> None:
    # STAND-IN for "early poll versus last poll" (the polls are absent, BLOCKED). Gabriel dos
    # Santos Magalhães (240440): read by hand as 6.7 in the RSC file captured at 16:40:02
    # (line 20, its `playerStats`), and 6.3 in the JSON at 16:41:03. The parser reads the JSON.
    rsc = _sample_bytes(RSC_TEXT)
    assert rsc.count(b'"playerId":240440,"teamId":44,"rating":6.7,') == 1
    later = {r.source_player_id: r.rating for r in _parse(_sample_bytes(BROWSER_JSON)).records}
    assert later["240440"] == 6.3


def test_rsc_text_is_refused_with_the_typed_error() -> None:
    with pytest.raises(SourceFormatError):
        _parse(_sample_bytes(RSC_TEXT))


def test_browser_sample_result_contract() -> None:
    body = _sample_bytes(BROWSER_JSON)
    first = _parse(body)
    assert first.source is Source.RUBISCORE
    assert first.fetched_at.utcoffset() == timedelta(0)
    assert first.body_sha256 == hashlib.sha256(body).hexdigest()
    assert _parse(body) == first


def test_fetched_at_given_in_another_zone_comes_out_utc() -> None:
    body = _sample_bytes(BROWSER_JSON)
    india = datetime(2026, 12, 10, 14, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    result = parse_player_ratings(_response(body, india))
    assert result.records[0].fetched_at == india
    assert all(r.fetched_at.tzinfo is not None for r in result.records)
    assert all(r.fetched_at.utcoffset() == timedelta(0) for r in result.records)


def test_parsing_leaves_the_real_samples_unchanged() -> None:
    before = hash_rubiscore_samples(SAMPLES)
    if not before:
        pytest.skip("tests/fixtures/rubiscore is absent")
    _parse(_sample_bytes(BROWSER_JSON))
    assert hash_rubiscore_samples(SAMPLES) == before


def test_parsing_the_largest_real_sample_is_fast_and_small() -> None:
    body = _sample_bytes(BROWSER_JSON)
    tracemalloc.start()
    started = time.perf_counter()
    try:
        _parse(body)
        seconds = time.perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    print(f"\nparse {BROWSER_JSON}: {len(body)} bytes, {seconds * 1000:.2f} ms, peak {peak} B")
    assert seconds < 5.0
    assert peak < 16 * 1024 * 1024


# ----------------------------------------------------------------------------------------------
# Real polls: early, middle, last before full time, last. BLOCKED while the files are absent.
# ----------------------------------------------------------------------------------------------


def _polls() -> list[Path]:
    files = sorted(SAMPLES.glob(POLL_PATTERN))
    if not files:
        pytest.skip(
            "the polling files (match_detail_poll_*.json) are not in tests/fixtures/rubiscore: "
            "they were not in the inputs of A15a step 2 (the project zip held 6 samples)"
        )
    return files


def _status(path: Path) -> object:
    return json.loads(path.read_bytes())["data"]["match"].get("status")


def _pick(kind: str) -> Path:
    files = _polls()
    if kind == "early":
        return files[0]
    if kind == "middle":
        return files[len(files) // 2]
    if kind == "last":
        return files[-1]
    # The last poll whose `data.match.status` is "live" (the observed live value).
    live = [path for path in files if _status(path) == "live"]
    if not live:
        pytest.skip("no polling file has data.match.status 'live'")
    return live[-1]


@pytest.mark.parametrize("kind", ["early", "middle", "last_before_full_time", "last"])
def test_real_poll_counts_equal_plain_text_counts(kind: str) -> None:
    result = _check_counts(_pick(kind).read_bytes())
    assert all(r.team_name in ("Arsenal", "Manchester City") for r in result.records)


# ----------------------------------------------------------------------------------------------
# MADE UP input (built here, never saved under tests/fixtures). Proves rules, not the site.
# ----------------------------------------------------------------------------------------------


def _lineup(player_id: int, name: str, num: Any = 7, pos: Any = "M") -> dict[str, Any]:
    return {"num": num, "name": name, "pos": pos, "rating": None, "playerId": player_id}


def _made_up(
    stats: list[Any],
    *,
    home_lineup: list[Any] | None = None,
    away_lineup: list[Any] | None = None,
    names: tuple[Any, Any] = ("Made Up Home", "Made Up Away"),
    **match: Any,
) -> bytes:
    """MADE UP: an answer in the layout of the sample (home team id 11, away team id 22)."""
    body = {
        "eventId": 99,
        "home": {"name": names[0], "teamId": 11},
        "away": {"name": names[1], "teamId": 22},
        "playerStats": stats,
        "lineups": {
            "home": {"starting": home_lineup or [], "subs": []},
            "away": {"starting": away_lineup or [], "subs": []},
        },
        "note": SECRET,
    }
    body.update(match)
    return json.dumps({"ok": True, "data": {"match": body}}).encode("utf-8")


def _good() -> bytes:
    stats = [
        {"playerId": 2, "teamId": 22, "rating": 7.0, "minutes": 90},
        {"playerId": 1, "teamId": 11, "rating": 6.5, "minutes": 90},
        {"playerId": 3, "teamId": 11, "rating": 0, "minutes": 0},
        {"playerId": 4, "teamId": 22, "rating": 8, "minutes": 9},
    ]
    return _made_up(
        stats,
        home_lineup=[_lineup(1, "Home One", 1, "G"), _lineup(3, "Home Sub")],
        away_lineup=[_lineup(2, "Away Two", 0, ""), _lineup(4, "Away Four", 14, "F")],
    )


def test_made_up_records_skips_and_extra_fields() -> None:
    result = _parse(_good())
    assert [(r.source_player_id, r.team_name, r.player_name, r.rating) for r in result.records] == [
        ("2", "Made Up Away", "Away Two", 7.0),
        ("1", "Made Up Home", "Home One", 6.5),
        ("4", "Made Up Away", "Away Four", 8.0),
    ]
    # `num` 0 and `pos` "" mean "not given" (step 1).
    assert [(r.shirt_number, r.position) for r in result.records] == [
        (None, None),
        (1, "G"),
        (14, "F"),
    ]
    assert all(r.match_id == "99" for r in result.records)
    assert result.skipped == 1
    assert result.warnings == ("skipped entry at position 2: not rated",)


def test_made_up_swapped_names_give_swapped_team_names() -> None:
    stats = [{"playerId": 1, "teamId": 11, "rating": 6.5, "minutes": 5}]
    one = _made_up(stats, home_lineup=[_lineup(1, "P")], names=("Alpha", "Beta"))
    two = _made_up(stats, home_lineup=[_lineup(1, "P")], names=("Beta", "Alpha"))
    assert _parse(one).records[0].team_name == "Alpha"
    assert _parse(two).records[0].team_name == "Beta"


def test_made_up_rated_player_not_in_lineups_is_skipped_and_named() -> None:
    stats = [{"playerId": 5, "teamId": 11, "rating": 6.5, "minutes": 5}]
    result = _parse(_made_up(stats))
    assert result.records == ()
    assert result.skipped == 1
    assert result.warnings == (
        "skipped entry at position 0: rated, but player id 5 is not in the lineups, so it has no"
        " player name",
    )


def test_made_up_markers_are_counted() -> None:
    stats = [{"note": "marker"}, "text", {"playerId": 1, "teamId": 11, "rating": 6.5}]
    result = _parse(_made_up(stats, home_lineup=[_lineup(1, "P")]))
    assert len(result.records) == 1
    assert result.skipped == 2
    assert result.warnings == ("skipped 2 items that are not rating entries",)


def test_made_up_empty_answer_is_a_valid_empty_result() -> None:
    result = _parse(b"")
    assert result.records == ()
    assert result.skipped == 0


def _assert_safe_error(body: bytes, position: int | None) -> None:
    with pytest.raises(SourceFormatError) as caught:
        _parse(body)
    error = caught.value
    for text in (str(error), repr(error), " ".join(map(str, error.args))):
        assert SECRET not in text
        assert "Made Up" not in text
        if position is not None:
            assert f"position {position}" in text
    assert error.__cause__ is None
    assert error.source is Source.RUBISCORE


@pytest.mark.parametrize(
    ("rating", "label"),
    [
        (11.5, "out of scale above"),
        (-1.0, "out of scale below"),
        ("6.5", "text, an impossible type"),
        (True, "bool, an impossible type"),
        ([6.5], "list, an impossible type"),
        (None, "null"),
    ],
)
def test_made_up_bad_rating_raises_naming_the_position(rating: Any, label: str) -> None:
    stats = [
        {"playerId": 1, "teamId": 11, "rating": 6.5},
        {"playerId": 2, "teamId": 22, "rating": rating, "secret": SECRET},
    ]
    _assert_safe_error(
        _made_up(stats, home_lineup=[_lineup(1, "P")], away_lineup=[_lineup(2, "Q")]), 1
    )


def test_made_up_missing_rating_raises() -> None:
    stats = [{"playerId": 1, "teamId": 11, "minutes": 3}]
    _assert_safe_error(_made_up(stats, home_lineup=[_lineup(1, "P")]), 0)


@pytest.mark.parametrize("team_id", [33, None, "11"])
def test_made_up_side_neither_home_nor_away_raises(team_id: Any) -> None:
    stats = [{"playerId": 1, "teamId": 11, "rating": 0}, {"playerId": 2, "teamId": team_id}]
    _assert_safe_error(_made_up(stats), 1)


def test_made_up_unrated_entry_with_a_bad_side_still_raises() -> None:
    stats = [{"playerId": 2, "teamId": 33, "rating": 0, "minutes": 0}]
    _assert_safe_error(_made_up(stats), 0)


def test_made_up_lineup_on_the_other_side_raises() -> None:
    stats = [{"playerId": 1, "teamId": 11, "rating": 6.5}]
    _assert_safe_error(_made_up(stats, away_lineup=[_lineup(1, "P")]), 0)


@pytest.mark.parametrize(
    ("lineup_entry", "label"),
    [
        (_lineup(1, ""), "blank name"),
        (_lineup(1, "P", num="7"), "shirt number as text"),
        (_lineup(1, "P", num=-3), "negative shirt number"),
        (_lineup(1, "P", pos=5), "position not text"),
    ],
)
def test_made_up_broken_lineup_value_of_a_rated_player_raises(
    lineup_entry: dict[str, Any], label: str
) -> None:
    stats = [{"playerId": 1, "teamId": 11, "rating": 6.5}]
    _assert_safe_error(_made_up(stats, home_lineup=[lineup_entry]), 0)


@pytest.mark.parametrize(
    ("extra", "label"),
    [
        ({"eventId": None}, "no match id"),
        ({"eventId": "99"}, "match id as text"),
        ({"lineups": None}, "no lineups"),
        ({"lineups": {"home": {"starting": [], "subs": []}}}, "no away lineup"),
        ({"lineups": {"home": {"starting": []}, "away": {"starting": [], "subs": []}}}, "no subs"),
        ({"home": {"teamId": 11}}, "no home name"),
        ({"away": {"name": "  ", "teamId": 22}}, "blank away name"),
    ],
)
def test_made_up_missing_required_structure_raises(extra: dict[str, Any], label: str) -> None:
    stats = [{"playerId": 1, "teamId": 11, "rating": 6.5}]
    _assert_safe_error(_made_up(stats, home_lineup=[_lineup(1, "P")], **extra), None)


def test_made_up_same_team_names_raise() -> None:
    stats = [{"playerId": 1, "teamId": 11, "rating": 6.5}]
    _assert_safe_error(_made_up(stats, home_lineup=[_lineup(1, "P")], names=("Same", "same")), None)


def test_made_up_lineup_player_id_twice_raises() -> None:
    stats = [{"playerId": 1, "teamId": 11, "rating": 6.5}]
    _assert_safe_error(_made_up(stats, home_lineup=[_lineup(1, "P"), _lineup(1, "Q")]), None)


def test_made_up_same_input_same_output_and_hash() -> None:
    body = _good()
    assert _parse(body) == _parse(body)
    assert _parse(body).body_sha256 == hashlib.sha256(body).hexdigest()


# ----------------------------------------------------------------------------------------------
# No network.
# ----------------------------------------------------------------------------------------------


class _FailingFetcher:
    """A fetcher that fails the test if it is ever called."""

    def __init__(self) -> None:
        self.calls = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        raise AssertionError("the parser must never fetch anything")

    async def aclose(self) -> None:
        return None


@pytest.mark.parametrize("real", [False, True])
def test_the_parser_never_touches_the_network(real: bool) -> None:
    body = _sample_bytes(BROWSER_JSON) if real else _good()
    fetcher = _FailingFetcher()
    with (
        patch.object(socket, "socket", side_effect=AssertionError("network used")),
        patch.object(socket, "getaddrinfo", side_effect=AssertionError("network used")),
        patch.object(socket, "create_connection", side_effect=AssertionError("network used")),
    ):
        result = _parse(body)
    assert result.records
    assert fetcher.calls == 0
