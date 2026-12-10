"""Rubiscore rating mapping decisions (A15a step 1). Offline: nothing here touches the network.

Two kinds of input:
- values COPIED from the real samples in tests/fixtures/rubiscore (read only). The comment above
  each group says where they were copied. A test that reads a sample is skipped, with a reason,
  when the sample is absent;
- values that are MADE UP in this file (labelled). They prove how the mapping treats values the
  samples do not hold, and say nothing about the real site.
"""

import math
import socket
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.domain.models import RATING_RANGE
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.rubiscore.rating_mapping import (
    NOT_RATED,
    NotRated,
    map_player_name,
    map_position,
    map_rating_value,
    map_shirt_number,
    map_source_player_id,
    resolve_team_name,
)
from fanfeed.sources.rubiscore.ratings_reader import RawRatingEntry, read_raw_rating_entries

SAMPLES = Path(__file__).resolve().parents[1] / "fixtures" / "rubiscore"
BROWSER_JSON = "match_detail_live_20261129-164103.json"
FETCHED_AT = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
SECRET = "SECRET-VALUE-4711"
HOME_NAME = "Arsenal"
AWAY_NAME = "Manchester City"


def _assert_names_position_not_value(error: SourceFormatError, position: int) -> None:
    text = f"{error!s} {error!r} {error.args!r}"
    assert f"position {position}" in text
    assert SECRET not in text
    assert error.source is Source.RUBISCORE
    assert error.__cause__ is None
    assert error.__context__ is None


def _real_entries() -> tuple[RawRatingEntry, ...]:
    path = SAMPLES / BROWSER_JSON
    if not path.is_file():
        pytest.skip(f"real sample {BROWSER_JSON} is absent from tests/fixtures/rubiscore")
    raw = RawResponse(
        source=Source.RUBISCORE,
        url="https://made-up.invalid/api/match/1",
        status=200,
        headers={"content-type": "application/json"},
        body=path.read_bytes(),
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )
    return read_raw_rating_entries(raw).entries


# ----------------------------------------------------------------------------------------------
# The rating value.
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("copied", "position"),
    [
        (6.46, 0),  # BROWSER_JSON playerStats[0] (Doku), a decimal with 2 decimals
        (6.9, 17),  # playerStats[17] (Madueke), a decimal with 1 decimal, the file's highest
        (5.89, 12),  # playerStats[12] (Guehi), the file's lowest
        (6.01, 29),  # playerStats[29], an id that is not in the lineups
    ],
)
def test_a_real_decimal_rating_is_kept_exactly(copied: float, position: int) -> None:
    mapped = map_rating_value(copied, position)
    assert isinstance(mapped, float)
    assert mapped == copied


def test_real_entries_map_to_the_values_the_file_writes() -> None:
    # Expected values copied from the raw file (docs/BUILD_LOG.md, A15 step 2, "ten hand-checked
    # players"), not computed from the reader.
    entries = _real_entries()
    assert map_rating_value(entries[0].rating, 0) == 6.46
    assert map_rating_value(entries[10].rating, 10) == 6.48
    assert map_rating_value(entries[12].rating, 12) == 5.89
    assert map_rating_value(entries[17].rating, 17) == 6.9
    assert map_rating_value(entries[19].rating, 19) == 6.83


def test_the_whole_real_file_gives_22_ratings_and_18_unrated() -> None:
    # 22 and 18 come from the A15 study, which counted `"rating":0,` with grep, not this mapping.
    entries = _real_entries()
    mapped = [map_rating_value(e.rating, e.position) for e in entries]
    unrated = [m for m in mapped if isinstance(m, NotRated)]
    rated = [m for m in mapped if not isinstance(m, NotRated)]
    assert len(entries) == 40
    assert len(unrated) == 18
    assert len(rated) == 22
    assert all(isinstance(m, float) for m in rated)


def test_a_made_up_whole_number_is_a_float_without_rescaling() -> None:
    # MADE UP: no real sample has a whole number other than 0.
    mapped = map_rating_value(7, 3)
    assert isinstance(mapped, float)
    assert mapped == 7.0


def test_the_limits_of_the_range_are_accepted() -> None:
    # MADE UP values at the edges of the domain range. The lower limit is 0.0, which the mapping
    # reads as "not rated", so the lowest rating that can come out is a little above it.
    assert map_rating_value(RATING_RANGE[1], 1) == RATING_RANGE[1]
    assert map_rating_value(0.01, 1) == 0.01


@pytest.mark.parametrize("bad", [-0.1, -7, RATING_RANGE[1] + 0.1, 11, 1000, 10**400])
def test_a_made_up_rating_outside_the_scale_raises_with_the_position(bad: float) -> None:
    with pytest.raises(SourceFormatError) as caught:
        map_rating_value(bad, 7)
    _assert_names_position_not_value(caught.value, 7)
    assert "outside the rating scale" in str(caught.value)


@pytest.mark.parametrize(
    "bad",
    [SECRET, True, False, [6.5], {"v": 6.5}, b"6.5", math.nan, math.inf, -math.inf, None],
)
def test_a_made_up_impossible_type_raises_with_the_position(bad: object) -> None:
    with pytest.raises(SourceFormatError) as caught:
        map_rating_value(bad, 12)
    _assert_names_position_not_value(caught.value, 12)


def test_the_error_never_holds_the_secret_text() -> None:
    # MADE UP: a text rating that looks like a secret must not reach the message.
    with pytest.raises(SourceFormatError) as caught:
        map_rating_value(SECRET, 4)
    _assert_names_position_not_value(caught.value, 4)


# ----------------------------------------------------------------------------------------------
# Unrated.
# ----------------------------------------------------------------------------------------------


def test_the_real_unrated_value_is_reported_as_unrated() -> None:
    # The integer 0 copied from BROWSER_JSON playerStats[2] (Ben White, a substitute who has not
    # played: `"rating":0,"minutes":0`) and [5] (Foden), [39] (Samba): the A15 study found `0`
    # in all 18 of the players with minutes 0, and nothing else as a "no rating" form.
    entries = _real_entries()
    for position in (2, 5, 39):
        value = entries[position].rating
        assert value == 0
        assert isinstance(value, int)
        assert map_rating_value(value, position) is NOT_RATED


def test_unrated_is_not_a_number_and_not_zero() -> None:
    result = map_rating_value(0, 2)
    assert isinstance(result, NotRated)
    assert not isinstance(result, int | float)


def test_a_float_zero_is_unrated_too() -> None:
    # MADE UP: the source writes the integer 0; a 0.0 means the same number. The study showed
    # that zero means "not rated" (18 of 18 zeros had minutes 0), so zero is NOT a rating of 0.
    assert map_rating_value(0.0, 2) is NOT_RATED
    assert map_rating_value(-0.0, 2) is NOT_RATED


def test_a_missing_or_null_rating_is_not_called_unrated() -> None:
    # The reader gives None for a missing key, a `null` and a wrong type alike. None of them is
    # in a real `playerStats`, so none is guessed to be "unrated": it raises (A15b decides).
    with pytest.raises(SourceFormatError) as caught:
        map_rating_value(None, 9)
    _assert_names_position_not_value(caught.value, 9)


# ----------------------------------------------------------------------------------------------
# The team side and the team name.
# ----------------------------------------------------------------------------------------------


def test_both_sides_give_the_right_name_for_real_entries() -> None:
    # Real: playerStats[0] teamId 66 = away = Manchester City; [2] teamId 44 = home = Arsenal.
    entries = _real_entries()
    assert entries[0].team_side == "away"
    assert resolve_team_name(entries[0].team_side, 0, HOME_NAME, AWAY_NAME) == AWAY_NAME
    assert entries[2].team_side == "home"
    assert resolve_team_name(entries[2].team_side, 2, HOME_NAME, AWAY_NAME) == HOME_NAME


def test_swapped_names_give_swapped_results() -> None:
    assert resolve_team_name("home", 0, "Team One", "Team Two") == "Team One"
    assert resolve_team_name("away", 0, "Team One", "Team Two") == "Team Two"
    assert resolve_team_name("home", 0, "Team Two", "Team One") == "Team Two"
    assert resolve_team_name("away", 0, "Team Two", "Team One") == "Team One"


def test_the_team_name_is_returned_exactly_as_given() -> None:
    # MADE UP names with a surrounding space and unusual case.
    assert resolve_team_name("home", 0, " Odd  name ", "x") == " Odd  name "
    assert resolve_team_name("away", 0, "x", "mixed CASE") == "mixed CASE"


@pytest.mark.parametrize("side", [None, "", "HOME", "Home", " home", "away ", SECRET, "neutral"])
def test_an_unknown_side_raises_with_the_position(side: str | None) -> None:
    with pytest.raises(SourceFormatError) as caught:
        resolve_team_name(side, 31, HOME_NAME, AWAY_NAME)
    _assert_names_position_not_value(caught.value, 31)


def test_a_blank_team_name_for_the_chosen_side_is_a_caller_error() -> None:
    with pytest.raises(ValueError, match="team name"):
        resolve_team_name("home", 0, "  ", AWAY_NAME)
    assert resolve_team_name("away", 0, "  ", AWAY_NAME) == AWAY_NAME


# ----------------------------------------------------------------------------------------------
# The player: name, shirt number, position, source player id.
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "copied",
    [
        "David Raya",  # BROWSER_JSON lineups.home.starting[0].name
        "Rúben Dias",  # lineups.away.subs[0].name (non-ASCII, kept as is)
        "allan",  # a lineup name the source writes in lower case; must not be capitalised
        "Vitor nunes",  # a lineup name with a lower case second word
    ],
)
def test_a_real_player_name_comes_through_exactly(copied: str) -> None:
    assert map_player_name(copied, 0) == copied


def test_a_made_up_name_is_not_trimmed_or_changed() -> None:
    # MADE UP: surrounding spaces and a double space stay (the record itself decides later).
    assert map_player_name("  Made  Up NAME ", 0) == "  Made  Up NAME "


@pytest.mark.parametrize("bad", [None, "", "   ", 7, SECRET.encode(), ["x"]])
def test_a_missing_or_blank_name_raises_with_the_position(bad: object) -> None:
    with pytest.raises(SourceFormatError) as caught:
        map_player_name(bad, 14)
    _assert_names_position_not_value(caught.value, 14)


@pytest.mark.parametrize("copied", [1, 20, 82])
def test_a_real_shirt_number_comes_through(copied: int) -> None:
    # Lineups `num` values from BROWSER_JSON: 1 (Raya), 20 (Madueke), 82 (the highest).
    assert map_shirt_number(copied, 0) == copied


def test_no_shirt_number_is_none() -> None:
    # `motm.num` is 0 for Madueke, whose lineup `num` is 20: 0 means "not given" there.
    assert map_shirt_number(0, 0) is None
    assert map_shirt_number(None, 0) is None


@pytest.mark.parametrize("bad", [True, 7.5, "20", -1, [20], SECRET])
def test_an_impossible_shirt_number_raises_with_the_position(bad: object) -> None:
    with pytest.raises(SourceFormatError) as caught:
        map_shirt_number(bad, 5)
    _assert_names_position_not_value(caught.value, 5)


@pytest.mark.parametrize("copied", ["G", "D", "M", "F"])
def test_a_real_position_comes_through_exactly(copied: str) -> None:
    # The four values of lineups[].pos in BROWSER_JSON.
    assert map_position(copied, 0) == copied


def test_no_position_is_none() -> None:
    # `motm.pos` is "" for Madueke, whose lineup `pos` is "M": "" means "not given" there.
    assert map_position("", 0) is None
    assert map_position(None, 0) is None


def test_a_made_up_position_is_kept_as_written() -> None:
    assert map_position("gk", 0) == "gk"  # MADE UP: no case change, no check against G D M F


@pytest.mark.parametrize("bad", [5, True, "  ", [], SECRET.encode()])
def test_an_impossible_position_raises_with_the_position(bad: object) -> None:
    with pytest.raises(SourceFormatError) as caught:
        map_position(bad, 8)
    _assert_names_position_not_value(caught.value, 8)


def test_real_player_ids_become_text_exactly() -> None:
    # playerStats[19] 774583 (Raya) and [29] 10000275432 (an id that is not in the lineups),
    # copied from BROWSER_JSON.
    entries = _real_entries()
    assert entries[19].player_id == 774583
    assert map_source_player_id(entries[19].player_id, 19) == "774583"
    assert map_source_player_id(entries[29].player_id, 29) == "10000275432"


@pytest.mark.parametrize("bad", [0, -5, True, 7.0, "774583", None])
def test_an_impossible_player_id_raises_with_the_position(bad: object) -> None:
    with pytest.raises(SourceFormatError) as caught:
        map_source_player_id(bad, 6)
    _assert_names_position_not_value(caught.value, 6)


# ----------------------------------------------------------------------------------------------
# Purity.
# ----------------------------------------------------------------------------------------------


def test_the_mapping_never_touches_the_network() -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the mapping must not use the network")

    with (
        patch.object(socket, "socket", refuse),
        patch.object(socket, "getaddrinfo", refuse),
        patch.object(socket, "create_connection", refuse),
    ):
        assert map_rating_value(6.5, 0) == 6.5
        assert map_rating_value(0, 1) is NOT_RATED
        assert resolve_team_name("home", 2, "A", "B") == "A"
        assert map_player_name("P", 3) == "P"
        assert map_shirt_number(9, 4) == 9
        assert map_position("M", 5) == "M"
        assert map_source_player_id(7, 6) == "7"
