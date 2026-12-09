"""Rubiscore raw ratings reader (A15 step 2). Offline: nothing here touches the network.

Two kinds of input:
- the REAL samples in tests/fixtures/rubiscore (read only; a test is skipped, with a reason, when
  a sample is absent). Counts are checked against counts made by plain text methods on the raw
  bytes, not by the reader's logic. The hand-checked players were read by the author from the raw
  sample (see the comment above each group), and every expected value is checked against the RAW
  TEXT of the file, not against the reader;
- JSON that is MADE UP in this file (never saved under tests/fixtures). It proves how the reader
  treats values and markers, and says nothing about the real site.

The polling files (`match_detail_poll_*.json`) are NOT in the project that this build was made
from, so they are tested in `test_rubiscore_ratings_polls.py` (skipped with a reason when absent).
The ratings source is the match data JSON chosen in docs/BUILD_LOG.md ("A15 step 1").
"""

import json
import re
import socket
import tracemalloc
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.rubiscore.match_answer import MatchTeamIds, read_match, read_team_ids
from fanfeed.sources.rubiscore.ratings_reader import (
    RawRatingEntries,
    RawRatingEntry,
    read_raw_rating_entries,
)

SAMPLES = Path(__file__).resolve().parents[1] / "fixtures" / "rubiscore"
# The ratings source chosen in docs/BUILD_LOG.md: the match data JSON (browser capture).
BROWSER_JSON = "match_detail_live_20261129-164103.json"
# The same match model inside the page's RSC payload: NOT JSON text, NOT read by the reader.
RSC_TEXT = "match_detail_live_20261129-164002.txt"
FETCHED_AT = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
SECRET = "SECRET-BODY-TOKEN-4711"
PLAYER_COUNT = 40


def _sample_bytes(name: str) -> bytes:
    path = SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/rubiscore")
    return path.read_bytes()


def _response(body: bytes) -> RawResponse:
    return RawResponse(
        source=Source.RUBISCORE,
        url="https://made-up.invalid/api/match/1",
        status=200,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def _read(name: str) -> RawRatingEntries:
    return read_raw_rating_entries(_response(_sample_bytes(name)))


# ----------------------------------------------------------------------------------------------
# Real sample: counts by independent plain-text methods.
# ----------------------------------------------------------------------------------------------

# One entry as the raw file writes it starts like this (key order and no spaces, as observed).
ENTRY_START = re.compile(rb'\{"playerId":\d+,"teamId":\d+,"rating":')


def _plain_count_of_entries(body: bytes) -> tuple[int, int]:
    """Two plain counts of the entries of `playerStats` in the raw bytes. No JSON decoding.

    One counts the three-key start of an entry (a fixed pattern, linear in the size). The other
    cuts the raw text of the list (from `"playerStats":[` to the first `]`, the list holds no
    other list) and counts the `{` in it.
    """
    by_pattern = len(ENTRY_START.findall(body))
    start = body.index(b'"playerStats":[') + len(b'"playerStats":[')
    segment = body[start : body.index(b"]", start)]
    return by_pattern, segment.count(b"{")


def test_real_sample_entry_count_equals_independent_counts() -> None:
    body = _sample_bytes(BROWSER_JSON)
    result = read_raw_rating_entries(_response(body))
    by_pattern, by_braces = _plain_count_of_entries(body)
    assert by_pattern == by_braces == PLAYER_COUNT  # 40 as counted in the step 1 study
    assert len(result.entries) == by_pattern
    assert result.skipped_markers == 0


def test_real_sample_has_20_entries_per_team_side() -> None:
    body = _sample_bytes(BROWSER_JSON)
    # Plain counts: the ids of the teams (44 home, 66 away) in the three-key entry start.
    assert len(re.findall(rb'"playerId":\d+,"teamId":44,"rating":', body)) == 20
    assert len(re.findall(rb'"playerId":\d+,"teamId":66,"rating":', body)) == 20
    sides = [entry.team_side for entry in _read(BROWSER_JSON).entries]
    assert sides.count("home") == 20
    assert sides.count("away") == 20


def test_real_sample_says_which_team_id_is_home_in_the_raw_text() -> None:
    # Proof from the raw text, not from the reader: team 44 is the object `"home":{"code":"ARSE"`
    # and team 66 the object `"away":{"code":"MANC"`, each with its `"teamId"` inside that object.
    text = _sample_bytes(BROWSER_JSON).decode("utf-8")
    home = text.index('"home":{"code":"ARSE"')
    away = text.index('"away":{"code":"MANC"')
    assert home < text.index('"slug":"arsenal","teamId":44,') < away
    assert away < text.index('"slug":"manchester-city","teamId":66,')
    assert text.count('"slug":"arsenal","teamId":44,') == 1
    assert text.count('"slug":"manchester-city","teamId":66,') == 1
    ids = read_team_ids(read_match(_response(text.encode("utf-8"))))
    assert ids == MatchTeamIds(home=44, away=66)


def test_real_sample_entries_come_out_in_source_order_with_positions() -> None:
    body = _sample_bytes(BROWSER_JSON)
    result = read_raw_rating_entries(_response(body))
    assert [entry.position for entry in result.entries] == list(range(PLAYER_COUNT))
    # Source order, checked on the raw text: the place of each entry's start (its player id
    # followed by the team id) grows from entry to entry. The list is in ascending `playerId`
    # order (observed), which is NOT grouped by team: both sides are mixed.
    offsets = []
    for entry in result.entries:
        needle = f'{{"playerId":{entry.player_id},"teamId":{entry.team_id},"rating":'.encode()
        assert body.count(needle) == 1
        offsets.append(body.index(needle))
    assert offsets == sorted(offsets)
    assert len(set(offsets)) == PLAYER_COUNT
    ids = [entry.player_id for entry in result.entries]
    assert ids == sorted(ids)
    sides = [entry.team_side for entry in result.entries]
    assert sides[:6] == ["away", "home", "home", "home", "home", "away"]


def test_real_sample_ratings_count_as_in_the_step_1_study() -> None:
    # Step 1 counted by grep: 18 entries with the unrated integer 0 and 22 with a rating.
    entries = _read(BROWSER_JSON).entries
    assert sum(1 for entry in entries if entry.rating == 0) == 18
    assert sum(1 for entry in entries if entry.rating != 0) == 22
    rated = [entry.rating for entry in entries if entry.rating]
    assert min(rated) == 5.89
    assert max(rated) == 6.9


# ----------------------------------------------------------------------------------------------
# Real sample: players checked by hand and in full.
# ----------------------------------------------------------------------------------------------


def _raw_entry_text(entry: RawRatingEntry) -> str:
    """The raw text that the sample must hold for an expected entry, built from its values only.

    In the sample an entry is `{"playerId":P,"teamId":T,"rating":R,"minutes":M,"passes":A,
    "passesAccurate":B}` with no spaces; `passes` and `passesAccurate` are left out when the
    entry has none.
    """
    parts = [f'"playerId":{entry.player_id}', f'"teamId":{entry.team_id}']
    parts.append(f'"rating":{json.dumps(entry.rating)}')
    parts.append(f'"minutes":{entry.minutes}')
    if entry.passes is not None:
        parts.append(f'"passes":{entry.passes}')
    if entry.passes_accurate is not None:
        parts.append(f'"passesAccurate":{entry.passes_accurate}')
    return "{" + ",".join(parts) + "}"


def _lineup_group(text: str, player_id: int) -> str | None:
    """Where a player id sits in the `lineups` of the raw text: `home starting`, `away subs`...

    Cuts the raw text at the four list starts (the lists come in this order in the sample) and
    looks for `"playerId":N,` in each part. None when the id is in no lineup.
    """
    lineups = text.index('"lineups":{')
    home_starting = text.index('"starting":[', lineups)
    home_subs = text.index('"subs":[', home_starting)
    away_start = text.index('"away":{"formation"', home_subs)
    away_starting = text.index('"starting":[', away_start)
    away_subs = text.index('"subs":[', away_starting)
    end = text.index('"absentees"', away_subs)
    parts = {
        "home starting": text[home_starting:home_subs],
        "home subs": text[home_subs:away_start],
        "away starting": text[away_starting:away_subs],
        "away subs": text[away_subs:end],
    }
    found = [name for name, part in parts.items() if f'"playerId":{player_id},' in part]
    assert len(found) <= 1
    return found[0] if found else None


def _entry(position: int, side: str, **values: Any) -> RawRatingEntry:
    """An expected entry. Keys that the sample entry does not have stay None."""
    base: dict[str, Any] = {"passes": None, "passes_accurate": None}
    return RawRatingEntry(position=position, team_side=side, **(base | values))


# Read by hand from match_detail_live_20261129-164103.json (Arsenal v Manchester City, about 10
# minutes in; `data.match.home.teamId` 44 Arsenal, `data.match.away.teamId` 66 Manchester City).
# Where each one sits: `data.match.playerStats[position]`. The role (starter or substitute) is
# from `data.match.lineups` (the `starting` and `subs` lists of that side); the step 1 study says
# all 22 rated players are starters and all 18 unrated are unused substitutes.
# (position, expected entry, role in the lineups or None when the id is in no lineup)
HAND_CHECKED: list[tuple[RawRatingEntry, str | None]] = [
    # FIRST entry of the list. Jeremy Doku, away starter: the first entry is an AWAY player, so
    # the list is not grouped by team.
    (
        _entry(
            0,
            "away",
            player_id=135295,
            team_id=66,
            rating=6.46,
            minutes=10,
            passes=1,
            passes_accurate=1,
        ),
        "away starting",
    ),
    # Ben White, home substitute, not played: the integer 0 and `minutes` 0, no `passes` keys.
    (_entry(2, "home", player_id=201898, team_id=44, rating=0, minutes=0), "home subs"),
    # Phil Foden, away substitute, not played: the same look on the other side.
    (_entry(5, "away", player_id=254579, team_id=66, rating=0, minutes=0), "away subs"),
    # Jurrien Timber, home starter: `passes` 2 but NO `passesAccurate` key.
    (
        _entry(10, "home", player_id=468228, team_id=44, rating=6.48, minutes=10, passes=2),
        "home starting",
    ),
    # Marc Guehi, away starter: the LOWEST rating of the file, two decimals.
    (
        _entry(
            12,
            "away",
            player_id=586156,
            team_id=66,
            rating=5.89,
            minutes=10,
            passes=3,
            passes_accurate=2,
        ),
        "away starting",
    ),
    # Noni Madueke, home starter: the HIGHEST rating of the file (6.9, one decimal; the zero of
    # 6.90 is not kept by the file), the same value as `motm.rating` and `highlights.topRated`.
    (
        _entry(
            17,
            "home",
            player_id=691401,
            team_id=44,
            rating=6.9,
            minutes=10,
            passes=3,
            passes_accurate=3,
        ),
        "home starting",
    ),
    # David Raya, home starter (goalkeeper): rating and both pass counts.
    (
        _entry(
            19,
            "home",
            player_id=774583,
            team_id=44,
            rating=6.83,
            minutes=10,
            passes=5,
            passes_accurate=5,
        ),
        "home starting",
    ),
    # Id 10000275432, away (team 66): rated 6.01 with NO `passes` keys at all. The id is in no
    # lineup (one of the 9 ids that do not join, see the step 1 study), so its role is UNVERIFIED.
    (_entry(29, "away", player_id=10000275432, team_id=66, rating=6.01, minutes=10), None),
    # Ayyoub Bouaddi, away starter, a long `1000...` id that is also in the lineup.
    (
        _entry(
            38,
            "away",
            player_id=10000759190,
            team_id=66,
            rating=6.24,
            minutes=10,
            passes=4,
            passes_accurate=3,
        ),
        "away starting",
    ),
    # The LAST entry of the list. Floyd Samba, away substitute, not played.
    (_entry(39, "away", player_id=10000921471, team_id=66, rating=0, minutes=0), "away subs"),
]


def test_real_sample_hand_checked_players_in_full() -> None:
    entries = _read(BROWSER_JSON).entries
    assert len(HAND_CHECKED) >= 5
    for expected, _role in HAND_CHECKED:
        assert entries[expected.position] == expected


def test_real_sample_hand_checked_values_keep_their_number_type() -> None:
    # "A number stays a number": the unrated 0 is the integer 0 and a rating is a float, as the
    # file writes them. `==` alone would not tell 0 from 0.0.
    entries = _read(BROWSER_JSON).entries
    for expected, _role in HAND_CHECKED:
        actual = entries[expected.position]
        assert type(actual.rating) is type(expected.rating)
        assert type(actual.minutes) is int
        assert type(actual.player_id) is int


@pytest.mark.parametrize(
    ("expected", "role"),
    [pytest.param(item, role, id=f"position-{item.position}") for item, role in HAND_CHECKED],
)
def test_hand_written_expected_values_are_in_the_raw_text(
    expected: RawRatingEntry, role: str | None
) -> None:
    # The expected values above were typed from the sample. This proves it from the raw bytes,
    # without the reader.
    text = _sample_bytes(BROWSER_JSON).decode("utf-8")
    piece = _raw_entry_text(expected)
    assert text.count(piece) == 1
    # The entry sits at the place in the list that the expected position says: exactly
    # `position` entry starts come before it.
    before = text[: text.index(piece)]
    assert len(ENTRY_START.findall(before.encode("utf-8"))) == expected.position
    assert _lineup_group(text, expected.player_id) == role
    # The side: the team id equals the home or the away team id of the raw text.
    team_side = {44: "home", 66: "away"}[expected.team_id or 0]
    assert expected.team_side == team_side


def test_hand_checked_set_covers_what_the_step_requires() -> None:
    roles = {role for _entry_value, role in HAND_CHECKED}
    rated = [item for item, _role in HAND_CHECKED if item.rating]
    unrated = [item for item, _role in HAND_CHECKED if item.rating == 0]
    # Starters with a rating, on both sides.
    assert {"home starting", "away starting"} <= roles
    assert {item.team_side for item, role in HAND_CHECKED if role and "starting" in role} == {
        "home",
        "away",
    }
    # Players with no rating (unused substitutes, on both sides), the integer 0.
    assert {item.team_side for item in unrated} == {"home", "away"}
    assert all(item.minutes == 0 and item.passes is None for item in unrated)
    assert len(rated) >= 5
    # The first and the last entry of the list.
    assert {item.position for item, _role in HAND_CHECKED} >= {0, PLAYER_COUNT - 1}
    # Every shape of the optional keys: both, only `passes`, neither.
    shapes = {
        (item.passes is not None, item.passes_accurate is not None) for item, _r in HAND_CHECKED
    }
    assert shapes == {(True, True), (True, False), (False, False)}


def test_a_substitute_with_a_rating_is_not_in_the_real_samples() -> None:
    # BLOCKED, not tested: the only real samples are about 10 minutes into the match, before any
    # substitution, so every rated player is a starter and every substitute is unrated (the step
    # 1 study counts 22 and 18). A substitute with a rating can only come from the polling files
    # (second half to full time), which are not in the project. This test records the fact that
    # the samples that exist hold none, so a later build does not think it was checked.
    body = _sample_bytes(BROWSER_JSON).decode("utf-8")
    for entry in _read(BROWSER_JSON).entries:
        group = _lineup_group(body, entry.player_id) or ""
        if "subs" in group:
            assert entry.rating == 0


def test_real_rsc_text_is_not_read_by_the_reader() -> None:
    # The same match model sits in the page's RSC payload (`text/x-component`, not JSON). The
    # configured request is the JSON endpoint, so the reader does not read the payload: it says
    # the format is not understood. The payload does hold the same 40 entries (plain count).
    body = _sample_bytes(RSC_TEXT)
    assert len(ENTRY_START.findall(body)) == PLAYER_COUNT
    with pytest.raises(SourceFormatError):
        read_raw_rating_entries(_response(body))


def test_real_html_page_is_not_recognised() -> None:
    # A real sample of another kind (the home page, HTML): the structure is not recognised.
    page = _sample_bytes("live_list_na_20261129-092200.html")
    with pytest.raises(SourceFormatError):
        read_raw_rating_entries(_response(page))


def test_real_list_answers_have_no_data_match_and_are_not_recognised() -> None:
    # Real JSON samples of other kinds (the on-air list, the fixtures list, the live scoreboard):
    # valid JSON, but no `data.match` object.
    for name in (
        "live_list_na_20261129-092138.json",
        "fixtures_na_20261129-092201.json",
        "live_list_na_20261129-164103.json",
    ):
        with pytest.raises(SourceFormatError):
            read_raw_rating_entries(_response(_sample_bytes(name)))


def test_real_sample_entries_are_immutable_and_use_tuples() -> None:
    result = _read(BROWSER_JSON)
    assert isinstance(result.entries, tuple)
    entry = result.entries[0]
    with pytest.raises(FrozenInstanceError):
        entry.rating = 7.0  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        result.skipped_markers = 5  # type: ignore[misc]


def test_real_sample_reading_is_repeatable() -> None:
    body = _sample_bytes(BROWSER_JSON)
    assert read_raw_rating_entries(_response(body)) == read_raw_rating_entries(_response(body))


def test_real_sample_reading_stays_small() -> None:
    # Measured in this build: see docs/BUILD_LOG.md. The limit is far above the measured peak
    # (a few hundred KB for a 24 KB answer), so only a reader that copied the answer many times
    # would trip it, and the 512 MB host is no concern.
    raw = _response(_sample_bytes(BROWSER_JSON))
    tracemalloc.start()
    try:
        read_raw_rating_entries(raw)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 10 * 1024 * 1024


# ----------------------------------------------------------------------------------------------
# MADE UP input (never a real sample, proves nothing about the site).
# ----------------------------------------------------------------------------------------------


def _made_up_answer(player_stats: Any, *, home_id: Any = 11, away_id: Any = 22) -> bytes:
    """MADE UP: an answer in the layout of the sample, with the given `playerStats` value."""
    match = {
        "home": {"name": "Made Up Home", "teamId": home_id},
        "away": {"name": "Made Up Away", "teamId": away_id},
        "playerStats": player_stats,
    }
    return json.dumps({"ok": True, "data": {"match": match}}).encode("utf-8")


def test_made_up_values_stay_exactly_as_given_and_markers_are_counted() -> None:
    stats = [
        {"playerId": 5, "teamId": 22, "rating": 7.25, "minutes": 90, "passes": 30},
        {"note": "not a player"},  # MADE UP marker: an object without a `playerId`
        {"playerId": 6, "teamId": 11, "rating": 0, "minutes": 0},
        "text",  # MADE UP marker: not an object
        {"playerId": 7, "teamId": 99, "rating": 6.0, "minutes": 45, "passesAccurate": 4},
    ]
    result = read_raw_rating_entries(_response(_made_up_answer(stats)))
    assert result.skipped_markers == 2
    assert [entry.position for entry in result.entries] == [0, 1, 2]
    first, second, third = result.entries
    # No mapping, no scale, no rounding: numbers exactly as given, in the type that was given.
    assert first == RawRatingEntry(
        position=0,
        team_side="away",
        player_id=5,
        team_id=22,
        rating=7.25,
        minutes=90,
        passes=30,
        passes_accurate=None,
    )
    assert second == RawRatingEntry(
        position=1,
        team_side="home",
        player_id=6,
        team_id=11,
        rating=0,
        minutes=0,
        passes=None,
        passes_accurate=None,
    )
    assert type(second.rating) is int
    # A team id that is neither side gives no side (nothing is guessed).
    assert third.team_id == 99
    assert third.team_side is None
    assert third.rating == 6.0
    assert type(third.rating) is float
    assert third.passes_accurate == 4


def test_made_up_missing_keys_are_none_not_zero_and_extra_keys_are_ignored() -> None:
    stats = [{"playerId": 5, "extra": "ignored", "rating": 8}]
    (entry,) = read_raw_rating_entries(_response(_made_up_answer(stats))).entries
    assert entry.player_id == 5
    assert entry.rating == 8
    assert entry.team_id is None
    assert entry.team_side is None
    assert entry.minutes is None
    assert entry.passes is None
    assert entry.passes_accurate is None


def test_made_up_values_of_another_type_give_none_for_now() -> None:
    # A15b will tell "missing" from "wrong type"; until then both are None (see the module text).
    stats = [
        {"playerId": 5, "teamId": "22", "rating": "7.5", "minutes": 90.5, "passes": True},
        {"playerId": 6, "teamId": 11, "rating": True, "minutes": None},
    ]
    first, second = read_raw_rating_entries(_response(_made_up_answer(stats))).entries
    assert (first.team_id, first.rating, first.minutes, first.passes) == (None, None, None, None)
    assert first.team_side is None
    assert (second.rating, second.minutes) == (None, None)
    assert second.team_side == "home"


def test_made_up_player_ids_of_another_type_are_markers() -> None:
    # UNVERIFIED rule (see the module text): an item needs a whole-number `playerId`.
    stats = [{"playerId": "5"}, {"playerId": True}, {"playerId": 5.5}, {"playerId": None}]
    result = read_raw_rating_entries(_response(_made_up_answer(stats)))
    assert result == RawRatingEntries(entries=(), skipped_markers=4)


def test_made_up_same_team_id_for_both_sides_gives_no_side() -> None:
    stats = [{"playerId": 5, "teamId": 11}]
    body = _made_up_answer(stats, home_id=11, away_id=11)
    assert read_raw_rating_entries(_response(body)).entries[0].team_side is None
    body = _made_up_answer(stats, home_id=None, away_id="x")
    assert read_raw_rating_entries(_response(body)).entries[0].team_side is None


def test_made_up_empty_player_stats_gives_an_empty_result() -> None:
    result = read_raw_rating_entries(_response(_made_up_answer([])))
    assert result == RawRatingEntries(entries=(), skipped_markers=0)


def test_made_up_missing_home_and_away_objects_still_read_the_entries() -> None:
    body = json.dumps(
        {"data": {"match": {"playerStats": [{"playerId": 1, "teamId": 2, "rating": 5}]}}}
    ).encode("utf-8")
    (entry,) = read_raw_rating_entries(_response(body)).entries
    assert entry.team_side is None
    assert entry.team_id == 2


MADE_UP_BAD_BODIES = [
    pytest.param(b"", id="empty"),
    pytest.param(f"this is not json {SECRET}".encode(), id="not-json"),
    pytest.param(b"\xff\xfe" + SECRET.encode(), id="not-utf8"),
    pytest.param(b"[" * 200_000, id="nested-too-deeply"),
    pytest.param(f'["{SECRET}"]'.encode(), id="list-at-top"),
    pytest.param(f'"{SECRET}"'.encode(), id="text-at-top"),
    pytest.param(f'{{"ok":false,"error":"{SECRET}"}}'.encode(), id="error-object"),
    pytest.param(f'{{"data":["{SECRET}"]}}'.encode(), id="data-is-a-list"),
    pytest.param(f'{{"data":{{"other":"{SECRET}"}}}}'.encode(), id="no-match"),
    pytest.param(b'{"data":{"match":null}}', id="match-is-null"),
    pytest.param(f'{{"data":{{"match":["{SECRET}"]}}}}'.encode(), id="match-is-a-list"),
    pytest.param(f'{{"data":{{"match":{{"x":"{SECRET}"}}}}}}'.encode(), id="no-player-stats"),
    pytest.param(
        f'{{"data":{{"match":{{"playerStats":"{SECRET}"}}}}}}'.encode(), id="stats-not-a-list"
    ),
    pytest.param(
        f'{{"data":{{"match":{{"playerStats":{{"a":"{SECRET}"}}}}}}}}'.encode(),
        id="stats-is-an-object",
    ),
]


@pytest.mark.parametrize("body", MADE_UP_BAD_BODIES)
def test_made_up_unrecognised_input_raises_changed_format_without_the_body(body: bytes) -> None:
    with pytest.raises(SourceFormatError) as caught:
        read_raw_rating_entries(_response(body))
    error = caught.value
    assert error.source is Source.RUBISCORE
    assert "format changed" in str(error)
    assert SECRET not in str(error)
    assert SECRET not in repr(error)
    assert SECRET not in repr(error.args)
    # Raised outside the `except` block that caught the decode error, so nothing that holds the
    # body is reachable from the error.
    assert error.__cause__ is None
    assert error.__context__ is None


# ----------------------------------------------------------------------------------------------
# No network.
# ----------------------------------------------------------------------------------------------


class _FailingFetcher:
    """A fetcher that fails the test if it is ever called."""

    def __init__(self) -> None:
        self.calls = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        raise AssertionError("the reader must never fetch anything")

    async def aclose(self) -> None:
        return None


def _sockets_fail() -> Any:
    return (
        patch.object(socket, "socket", side_effect=AssertionError("network used")),
        patch.object(socket, "getaddrinfo", side_effect=AssertionError("network used")),
        patch.object(socket, "create_connection", side_effect=AssertionError("network used")),
    )


def test_the_reader_never_touches_the_network() -> None:
    # The reader takes no fetcher, so this proves two things: a fetcher that fails if called is
    # never called, and no socket is opened or resolved while the reader runs.
    fetcher = _FailingFetcher()
    body = _made_up_answer([{"playerId": 5, "teamId": 11, "rating": 6.5, "minutes": 3}])
    socket_patch, resolve_patch, connect_patch = _sockets_fail()
    with socket_patch, resolve_patch, connect_patch:
        result = read_raw_rating_entries(_response(body))
    assert len(result.entries) == 1
    assert fetcher.calls == 0


def test_real_sample_reading_never_touches_the_network() -> None:
    body = _sample_bytes(BROWSER_JSON)
    fetcher = _FailingFetcher()
    socket_patch, resolve_patch, connect_patch = _sockets_fail()
    with socket_patch, resolve_patch, connect_patch:
        result = read_raw_rating_entries(_response(body))
    assert len(result.entries) == PLAYER_COUNT
    assert fetcher.calls == 0
