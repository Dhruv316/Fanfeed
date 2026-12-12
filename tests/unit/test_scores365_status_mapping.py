"""365Scores status table (A17a step 1). Offline: nothing here touches the network.

Real values are copied from the samples in tests/fixtures/scores365 (the comment of each says
where). Counts come from simple, separate methods (a regular expression over the raw text), not
from the code under test. Values that are MADE UP are labeled made up and prove nothing about the
real site.
"""

import json
import re
import socket
from collections import Counter
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.scores365.game_detail_reader import read_game_detail
from fanfeed.sources.scores365.games_reader import read_games
from fanfeed.sources.scores365.status_mapping import (
    STATUS_TABLE,
    MappedStatus,
    StatusRow,
    map_raw_status,
)
from tests.unit.conftest import SCORES365_SAMPLES

DOCS = Path(__file__).resolve().parents[2] / "docs" / "BUILD_LOG.md"
FETCHED_AT = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)

DAY_29_NOV = "live_list_na_20261129-092659.json"
DAY_07_DEC = "fixtures_na_20261211-103835.json"
GAME_LIVE = "match_detail_live_20261129-164915.json"
GAME_FINISHED = "match_detail_finished_20261211-103835.json"

# The states the table deliberately does not know: no sample shows them (BUILD_LOG, "States no
# sample shows"). A real value for one of these must stay unknown until a sample exists.
UNMAPPED_MATCH_STATUSES = frozenset({MatchStatus.POSTPONED, MatchStatus.ABANDONED})
# Raw status pairs found in the samples and left unmapped on purpose. Empty: all 8 are mapped.
DELIBERATELY_UNKNOWN: frozenset[tuple[int, str]] = frozenset()


def _skip_without(name: str) -> Path:
    path = SCORES365_SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/scores365")
    return path


def _response(body: bytes) -> RawResponse:
    return RawResponse(
        source=Source.SCORES365,
        url="https://made-up.invalid/web/games/allscores/",
        status=200,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


# ---------------------------------------------------------------------------------------------
# The table: one test per mapped value, with a value copied from a sample.
# ---------------------------------------------------------------------------------------------

# (group, text, expected status, where the raw pair was copied from)
MAPPED_VALUES = [
    # live_list_na_20261129-092659.json, games[53], Arsenal v Man City (4741992)
    pytest.param(2, "Scheduled", MatchStatus.NOT_STARTED, id="scheduled"),
    # match_detail_live_20261129-164915.json, game 4741992 (statusId 6)
    pytest.param(3, "1st Half", MatchStatus.LIVE, id="first_half"),
    # live_list_na_20261129-092659.json, games[14], Taichung v Leopard Cat FC
    pytest.param(3, "2nd Half", MatchStatus.LIVE, id="second_half"),
    # live_list_na_20261129-092659.json, games[16], Hong Kong FC (short text HT)
    pytest.param(3, "Halftime", MatchStatus.HALF_TIME, id="halftime"),
    # live_list_na_20261129-092659.json, games[0], Austria Lustenau (langId 9)
    pytest.param(4, "Final", MatchStatus.FINISHED, id="final"),
    # fixtures_na_20261211-103835.json, games[8], Atletico v Betis (statusId 3)
    pytest.param(4, "Ended", MatchStatus.FINISHED, id="ended"),
    # live_list_na_20261129-092659.json, games[12], Velez Sarsfield (4898845)
    pytest.param(4, "After Penalties", MatchStatus.FINISHED, id="after_penalties"),
    # fixtures_na_20261211-103835.json, games[30], Oita Trinita (short text Canc.)
    pytest.param(4, "Cancelled", MatchStatus.CANCELLED, id="cancelled"),
]


@pytest.mark.parametrize(("group", "text", "expected"), MAPPED_VALUES)
def test_each_mapped_value_maps_and_keeps_the_raw_values(
    group: int, text: str, expected: MatchStatus
) -> None:
    result = map_raw_status(group, text)
    assert result.status is expected
    assert result.is_known
    assert result.raw_group == group
    assert result.raw_text == text
    assert result.raw_status == f"{group}:{text}"


def test_the_table_has_exactly_the_rows_the_tests_know() -> None:
    # A row added to the table without a test above (and without sample evidence) fails here.
    expected = {(p.values[0], p.values[1], p.values[2]) for p in MAPPED_VALUES}
    assert {(r.status_group, r.status_text, r.status) for r in STATUS_TABLE} == expected
    assert len(STATUS_TABLE) == len(MAPPED_VALUES) == 8


def test_no_pair_is_in_the_table_twice() -> None:
    pairs = [(r.status_group, r.status_text) for r in STATUS_TABLE]
    assert len(pairs) == len(set(pairs))


def test_the_table_is_immutable() -> None:
    assert isinstance(STATUS_TABLE, tuple)
    row = STATUS_TABLE[0]
    assert isinstance(row, StatusRow)
    with pytest.raises(FrozenInstanceError):
        row.status = MatchStatus.LIVE  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        cast(Any, map_raw_status(2, "Scheduled")).status = MatchStatus.LIVE


def test_postponed_and_abandoned_have_no_row_because_no_sample_shows_them() -> None:
    mapped = {row.status for row in STATUS_TABLE}
    assert mapped.isdisjoint(UNMAPPED_MATCH_STATUSES)
    assert mapped | UNMAPPED_MATCH_STATUSES == set(MatchStatus)


# ---------------------------------------------------------------------------------------------
# Unknown values: never a crash, never a guess.
# ---------------------------------------------------------------------------------------------

UNKNOWN_PAIRS = [
    # MADE UP: states that no sample shows
    pytest.param(4, "Postponed", id="made_up_postponed"),
    pytest.param(4, "Abandoned", id="made_up_abandoned"),
    pytest.param(3, "Extra Time", id="made_up_extra_time"),
    pytest.param(3, "Interrupted", id="made_up_interrupted"),
    pytest.param(99, "Scheduled", id="made_up_group"),
    pytest.param(2, "Planificado", id="made_up_other_language"),
    # MADE UP: a real text with a group it was never seen with
    pytest.param(2, "Ended", id="made_up_text_in_the_wrong_group"),
    pytest.param(4, "Scheduled", id="made_up_scheduled_in_group_4"),
    # MADE UP: nothing is trimmed or case-folded
    pytest.param(4, "ended", id="made_up_lower_case"),
    pytest.param(4, "ENDED", id="made_up_upper_case"),
    pytest.param(4, " Ended", id="made_up_leading_space"),
    pytest.param(4, "Ended ", id="made_up_trailing_space"),
    pytest.param(4, "Ended\n", id="made_up_newline"),
    pytest.param(4, "", id="made_up_empty_text"),
    pytest.param(4, "   ", id="made_up_blank_text"),
    pytest.param(-1, "Ended", id="made_up_negative_group"),
    pytest.param(0, "", id="made_up_zero_and_empty"),
    pytest.param(4, "Ended\x00", id="made_up_nul"),
    pytest.param(4, "Ended" * 5000, id="made_up_very_long_text"),
]


@pytest.mark.parametrize(("group", "text"), UNKNOWN_PAIRS)
def test_an_unknown_pair_gives_no_status_and_does_not_raise(group: int, text: str) -> None:
    result = map_raw_status(group, text)
    assert result.status is None
    assert not result.is_known
    assert result.raw_group == group


def test_an_unknown_pair_keeps_its_raw_text_exactly() -> None:
    result = map_raw_status(4, " Ended ")  # made up
    assert result == MappedStatus(status=None, raw_group=4, raw_text=" Ended ")
    assert result.raw_status == "4: Ended "


def test_a_blank_text_is_not_kept_because_the_record_field_cannot_hold_it() -> None:
    assert map_raw_status(4, "").raw_text is None  # made up
    assert map_raw_status(4, "  ").raw_text is None  # made up
    assert map_raw_status(4, "").raw_status == "4"


@pytest.mark.parametrize(
    ("group", "text", "shown"),
    [
        pytest.param(None, None, None, id="nothing"),
        pytest.param(3, None, "3", id="group_only"),
        pytest.param(None, "Ended", "Ended", id="text_only"),
        pytest.param(4, "Ended", "4:Ended", id="both"),
    ],
)
def test_the_audit_text_shows_only_what_exists(
    group: int | None, text: str | None, shown: str | None
) -> None:
    result = map_raw_status(group, text)
    assert result.raw_status == shown


def test_a_missing_value_is_unknown_and_a_text_alone_is_never_enough() -> None:
    assert map_raw_status(None, "Ended").status is None  # made up: group missing
    assert map_raw_status(4, None).status is None  # made up: text missing
    assert map_raw_status(None, None).status is None


def test_values_of_the_wrong_type_are_unknown_and_are_not_kept() -> None:
    # MADE UP. The readers give a whole number or None, never these; the lookup must still hold.
    assert map_raw_status(cast(Any, 4.0), "Ended").status is None  # 4.0 == 4 in a dict lookup
    assert map_raw_status(cast(Any, True), "Scheduled").status is None  # True == 1
    assert map_raw_status(cast(Any, "4"), "Ended").status is None
    result = map_raw_status(4, cast(Any, 5))
    assert result.status is None
    assert result.raw_text is None
    assert map_raw_status(cast(Any, 4.0), "Ended").raw_group is None


def test_the_lookup_is_pure_and_deterministic() -> None:
    first = [map_raw_status(row.status_group, row.status_text) for row in STATUS_TABLE]
    second = [map_raw_status(row.status_group, row.status_text) for row in STATUS_TABLE]
    assert first == second
    assert hash(first[0]) == hash(second[0])


def test_the_lookup_does_not_use_the_network() -> None:
    network = AssertionError("the status lookup tried to use the network")
    with (
        patch.object(socket.socket, "connect", side_effect=network) as connect,
        patch.object(socket, "getaddrinfo", side_effect=network) as lookup,
    ):
        for row in STATUS_TABLE:
            map_raw_status(row.status_group, row.status_text)
        map_raw_status(9, "made up")
    assert connect.call_count == 0
    assert lookup.call_count == 0


# ---------------------------------------------------------------------------------------------
# Against the real samples.
# ---------------------------------------------------------------------------------------------

PAIR = re.compile(r'"statusGroup":\s*(\d+),\s*"statusText":\s*"([^"]*)"')


def _pairs_in_all_samples() -> Counter[tuple[int, str]]:
    # An independent method: a regular expression over the raw text of EVERY json file in the
    # folder, not the readers and not json.load.
    files = sorted(SCORES365_SAMPLES.glob("*.json"))
    if not files:
        pytest.skip("no real 365Scores samples in tests/fixtures/scores365")
    found: Counter[tuple[int, str]] = Counter()
    for path in files:
        for group, text in PAIR.findall(path.read_text(encoding="utf-8")):
            found[(int(group), text)] += 1
    return found


def test_every_status_pair_in_every_real_sample_is_in_the_table_or_listed_unknown() -> None:
    found = _pairs_in_all_samples()
    in_table = {(r.status_group, r.status_text) for r in STATUS_TABLE}
    # A new, unmapped pair in a new sample fails here, with the pair in the message.
    assert set(found) <= in_table | DELIBERATELY_UNKNOWN, set(found) - in_table
    for group, text in found:
        assert map_raw_status(group, text).is_known == ((group, text) in in_table)


def test_every_row_of_the_table_is_seen_in_a_real_sample() -> None:
    found = _pairs_in_all_samples()
    in_table = {(r.status_group, r.status_text) for r in STATUS_TABLE}
    assert in_table <= set(found), in_table - set(found)


def test_the_values_seen_in_all_samples_and_their_counts() -> None:
    # Counted by the regular expression over all 15 json files (a game that is in several files,
    # such as 4750769, is counted in each). The same numbers are in BUILD_LOG.
    found = _pairs_in_all_samples()
    if len(list(SCORES365_SAMPLES.glob("*.json"))) != 15:
        pytest.skip("the folder does not hold the 15 json samples these counts were made on")
    assert dict(found) == {
        (2, "Scheduled"): 86,
        (3, "1st Half"): 5,
        (3, "2nd Half"): 2,
        (3, "Halftime"): 3,
        (4, "Final"): 113,
        (4, "Ended"): 151,
        (4, "After Penalties"): 4,
        (4, "Cancelled"): 1,
    }


def _mapped_day_list(name: str) -> Counter[tuple[str | None, MatchStatus | None]]:
    games = read_games(_response(_skip_without(name).read_bytes()))
    return Counter(
        (e.status_text, map_raw_status(e.status_group, e.status_text).status) for e in games.entries
    )


def test_the_day_list_of_29_november_maps_every_game_with_the_counts_seen() -> None:
    # Counts by regular expression over the raw text (36, 3, 2, 3, 13, 1 = 58 games).
    assert _mapped_day_list(DAY_29_NOV) == {
        ("Scheduled", MatchStatus.NOT_STARTED): 36,
        ("1st Half", MatchStatus.LIVE): 3,
        ("2nd Half", MatchStatus.LIVE): 2,
        ("Halftime", MatchStatus.HALF_TIME): 3,
        ("Final", MatchStatus.FINISHED): 13,
        ("After Penalties", MatchStatus.FINISHED): 1,
    }


def test_the_day_list_of_7_december_maps_every_game_with_the_counts_seen() -> None:
    # Counts by regular expression over the raw text (47, 3, 1 = 51 games).
    assert _mapped_day_list(DAY_07_DEC) == {
        ("Ended", MatchStatus.FINISHED): 47,
        ("After Penalties", MatchStatus.FINISHED): 3,
        ("Cancelled", MatchStatus.CANCELLED): 1,
    }


@pytest.mark.parametrize(
    ("name", "position", "group", "text"),
    [
        # Each tuple is copied by hand from the sample file; the test checks that the entry at
        # that position really holds it, then maps it.
        pytest.param(DAY_29_NOV, 53, 2, "Scheduled", id="arsenal_v_manchester_city"),
        pytest.param(DAY_29_NOV, 21, 3, "1st Half", id="slavia_praha_ii"),
        pytest.param(DAY_29_NOV, 14, 3, "2nd Half", id="taichung"),
        pytest.param(DAY_29_NOV, 16, 3, "Halftime", id="hong_kong_fc"),
        pytest.param(DAY_29_NOV, 0, 4, "Final", id="austria_lustenau"),
        pytest.param(DAY_29_NOV, 12, 4, "After Penalties", id="velez_sarsfield"),
        pytest.param(DAY_07_DEC, 8, 4, "Ended", id="atletico_madrid_v_real_betis"),
        pytest.param(DAY_07_DEC, 30, 4, "Cancelled", id="oita_trinita"),
    ],
)
def test_a_real_list_entry_holds_the_copied_values_and_maps(
    name: str, position: int, group: int, text: str
) -> None:
    entry = read_games(_response(_skip_without(name).read_bytes())).entries[position]
    assert (entry.status_group, entry.status_text) == (group, text)
    assert map_raw_status(entry.status_group, entry.status_text).raw_status == f"{group}:{text}"
    assert map_raw_status(entry.status_group, entry.status_text).is_known


def test_the_two_game_data_samples_map_and_their_status_ids_agree_with_the_rows() -> None:
    # statusId is not part of the key. This only shows that what the game data says with its id
    # (6 for the live game, 3 for the finished one) is what the pair says too.
    live = read_game_detail(_response(_skip_without(GAME_LIVE).read_bytes())).game
    finished = read_game_detail(_response(_skip_without(GAME_FINISHED).read_bytes())).game
    assert (live.status_id, live.status_group, live.status_text) == (6, 3, "1st Half")
    assert (finished.status_id, finished.status_group, finished.status_text) == (3, 4, "Ended")
    assert map_raw_status(live.status_group, live.status_text).status is MatchStatus.LIVE
    assert map_raw_status(finished.status_group, finished.status_text).status is (
        MatchStatus.FINISHED
    )


def test_the_samples_are_the_only_input_and_are_not_changed() -> None:
    before = {p.name: p.read_bytes() for p in SCORES365_SAMPLES.glob("*.json")}
    if not before:
        pytest.skip("no real 365Scores samples in tests/fixtures/scores365")
    for body in before.values():
        json.loads(body)
        _pairs_in_all_samples()
    after = {p.name: p.read_bytes() for p in SCORES365_SAMPLES.glob("*.json")}
    assert after == before


# ---------------------------------------------------------------------------------------------
# The docs and the table must not drift apart.
# ---------------------------------------------------------------------------------------------


def test_every_row_of_the_table_is_in_the_build_log_table() -> None:
    if not DOCS.is_file():
        pytest.skip("docs/BUILD_LOG.md is absent")
    text = DOCS.read_text(encoding="utf-8")
    start = text.find("## A17a step 1: status table and kickoff conversion")
    if start < 0:
        pytest.skip("BUILD_LOG.md has no A17a step 1 section")
    section = text[start:]
    for row in STATUS_TABLE:
        wanted = f"| {row.status_group} | {row.status_text} | {row.status.name} |"
        assert wanted in section, wanted
