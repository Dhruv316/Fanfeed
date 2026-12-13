"""The shared pieces of the 365Scores adapters (A17d step 1). Offline, MADE UP values."""

from dataclasses import replace

import pytest

from fanfeed.sources.scores365.adapter_shared import check_game_id
from fanfeed.sources.scores365.request_config import (
    SCORES365_REQUEST_CONFIG,
    InvalidGameIdError,
)


@pytest.mark.parametrize(("given", "expected"), [("1234567", "1234567"), (1234567, "1234567")])
def test_digits_as_text_or_number_are_accepted(given: object, expected: str) -> None:
    assert check_game_id(given) == expected


@pytest.mark.parametrize(
    "given",
    # MADE UP: blank, not text, malformed.
    ["", "   ", None, True, 1.5, b"1234567", ["1"], -5, "12a", " 123", "123\n", "1.0", "१२३"],
)
def test_other_game_ids_are_refused(given: object) -> None:
    with pytest.raises(InvalidGameIdError):
        check_game_id(given)


def test_the_configuration_refuses_a_cookie_header() -> None:
    with pytest.raises(ValueError, match="cookie"):
        replace(SCORES365_REQUEST_CONFIG, headers=(("cookie", "MADE-UP"),))
