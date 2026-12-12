"""365Scores `read_game_minute` (A17a step 3). Offline, pure.

Values marked REAL were copied from the real samples in tests/fixtures/scores365 (file and place
in each comment, read by hand from the raw text). Values marked MADE UP are invented here and never
saved as a file. Added time of the game clock, extra time and a shoot-out in progress are NOT
observed in any sample, so no test claims what the source writes for them: the tests only check
that a text which is not the observed form is refused.
"""

import copy
import math
import pickle

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.scores365.game_minute import (
    Scores365Minute,
    Scores365MinuteError,
    read_game_minute,
)

POSITION = 7  # MADE UP: any position


# ---------------------------------------------------------------- REAL values


@pytest.mark.parametrize(
    ("game_time", "display", "expected", "where"),
    [
        # match_detail_live_20261129-164915.json: game.gameTime 19.0, gameTimeDisplay "19'",
        # statusText "1st Half" (Arsenal v Manchester City, game 4741992).
        (19.0, "19'", 19, "live game data, 1st half"),
        # live_list_na_20261129-092659.json, games[21] (game 4744085) 1st Half: 12.0 and "12'".
        (12.0, "12'", 12, "day list, 1st half"),
        # same file, games[19] (game 4663604) 1st Half: 26.0 and "26'".
        (26.0, "26'", 26, "day list, 1st half"),
        # same file, games[14] (game 4858042) 2nd Half: 70.0 and "70'".
        (70.0, "70'", 70, "day list, 2nd half"),
        # same file, games[15] (game 4854910) 2nd Half: 71.0 and "71'".
        (71.0, "71'", 71, "day list, 2nd half"),
        # same file, games[16] (game 4803335) Halftime: 45.0 and "45'".
        (45.0, "45'", 45, "day list, half time"),
        # match_detail_finished_20261211-103835.json: game.gameTime 90.0, gameTimeDisplay "".
        (90.0, "", 90, "finished game data, empty display"),
    ],
)
def test_real_clock_values_are_read(
    game_time: float, display: str, expected: int, where: str
) -> None:
    result = read_game_minute(game_time, display, POSITION)
    assert result == Scores365Minute(minute=expected, added_time=None), where


def test_the_result_is_immutable_and_has_no_added_time_for_any_real_value() -> None:
    result = read_game_minute(19.0, "19'", POSITION)
    with pytest.raises(AttributeError):
        result.minute = 20  # type: ignore[misc]
    assert result.added_time is None


# ---------------------------------------------------------------- MADE UP values


@pytest.mark.parametrize(
    ("game_time", "display", "expected"),
    [
        (0.0, "0'", 0),  # MADE UP: kickoff minute
        (0, None, 0),  # MADE UP: whole number without a decimal point, no display
        (1.0, None, 1),  # MADE UP: display missing
        (45, "45'", 45),  # MADE UP: plain integer
        (90.0, "90'", 90),  # MADE UP: a display on minute 90
        (120.0, "", 120),  # MADE UP: empty display (the finished samples write it)
        (-0.0, None, 0),  # MADE UP: negative zero is zero
        (9999.0, "9999'", 9999),  # MADE UP: not judged here (plausibility is A11)
    ],
)
def test_made_up_plain_values(game_time: float, display: str | None, expected: int) -> None:
    assert read_game_minute(game_time, display, POSITION) == Scores365Minute(expected)


@pytest.mark.parametrize(
    "game_time",
    [
        None,  # MADE UP: missing
        True,  # MADE UP: a JSON true is not a number
        False,
        -1.0,  # REAL mark for "no time" (game not started): not a minute
        -1,
        -0.5,
        19.5,  # MADE UP: not whole
        45.0000001,
        math.nan,
        math.inf,
        -math.inf,
    ],
)
def test_an_unreadable_time_raises_with_the_position(game_time: float | None) -> None:
    with pytest.raises(Scores365MinuteError) as error:
        read_game_minute(game_time, "19'", POSITION)
    assert error.value.position == POSITION
    assert f"entry {POSITION}" in str(error.value)
    assert error.value.__context__ is None


@pytest.mark.parametrize(
    "display",
    [
        "45+2'",  # MADE UP: an added-time text; NOT observed in any sample, so not read
        "45 +2'",
        "19",  # no tick
        "19''",
        " 19'",
        "19' ",
        "20'",  # disagrees with the time
        "0019'",  # a leading zero: not the observed form
        "12345'",
        "１９'",  # full-width digits
        "nineteen'",
        "-19'",
        "19.0'",
        "9" * 5000 + "'",  # a very long digit text is refused, never turned into a number
        "'",
    ],
)
def test_a_display_that_is_not_the_minute_and_a_tick_raises(display: str) -> None:
    with pytest.raises(Scores365MinuteError) as error:
        read_game_minute(19.0, display, POSITION)
    assert error.value.position == POSITION
    assert display not in str(error.value)
    assert "45+2" not in str(error.value)


def test_the_message_never_holds_the_clock_values() -> None:
    secret = "SECRET-CLOCK-TEXT"
    with pytest.raises(Scores365MinuteError) as error:
        read_game_minute(19.0, secret, POSITION)
    assert secret not in str(error.value)
    assert secret not in repr(error.value)
    assert "19" not in str(error.value).replace(str(POSITION), "")
    assert error.value.__context__ is None


def test_the_error_is_a_source_format_error_for_the_365scores_source() -> None:
    with pytest.raises(SourceFormatError) as error:
        read_game_minute(None, None, POSITION)
    assert isinstance(error.value, Scores365MinuteError)
    assert error.value.source is Source.SCORES365


def test_the_error_can_be_pickled_and_copied() -> None:
    with pytest.raises(Scores365MinuteError) as error:
        read_game_minute(None, None, POSITION)
    for clone in (pickle.loads(pickle.dumps(error.value)), copy.copy(error.value)):
        assert isinstance(clone, Scores365MinuteError)
        assert clone.position == POSITION
        assert str(clone) == str(error.value)


def test_the_same_input_gives_an_equal_result() -> None:
    assert read_game_minute(70.0, "70'", POSITION) == read_game_minute(70.0, "70'", POSITION)


def test_the_position_is_the_one_given() -> None:
    with pytest.raises(Scores365MinuteError) as error:
        read_game_minute(-1.0, "", 123)
    assert error.value.position == 123
