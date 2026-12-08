"""Flashscore incident minute parsing (A13b step 1). Offline: nothing here touches the network.

Two kinds of input:
- minute texts of the REAL samples in tests/fixtures/flashscore (read only; skipped with a reason
  when a sample is absent). They are found with a regular expression on the raw text and decoded
  with `json`, and checked against a second, independent split of the text, NOT against the
  parser. The raw files write the tick as the JSON escape `\\u0027`; the decoded text is `6'`;
- texts MADE UP in this file. They prove how the parser treats a value and say nothing about the
  real site. Forms that no sample holds (first-half added time, extra time) are marked UNVERIFIED.
"""

import hashlib
import json
import re
import socket
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.flashscore.incident_minute import ParsedMinute, parse_incident_minute

SAMPLES = Path(__file__).resolve().parents[1] / "fixtures" / "flashscore"
FINISHED = "lineups_finished_20261207-105333.json"
MINUTE_VALUE = re.compile(r'"minute":("[^"]*")')
POSITION = 31337
SECRET = "SECRET-BODY-TOKEN-4711"


def _sample_text(name: str) -> str:
    path = SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/flashscore")
    return path.read_text(encoding="utf-8")


def _real_minute_texts() -> list[str]:
    """Every `"minute":"..."` value of every real JSON sample, decoded (tick included)."""
    files = sorted(SAMPLES.glob("*.json"))
    if not files:
        pytest.skip("no real JSON samples in tests/fixtures/flashscore")
    found: list[str] = []
    for path in files:
        for literal in MINUTE_VALUE.findall(path.read_text(encoding="utf-8")):
            found.append(json.loads(literal))
    if not found:
        pytest.skip("no minute texts in the real samples")
    return found


def _hash_folder() -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(SAMPLES.glob("*"))
        if path.is_file()
    }


# ----------------------------------------------------------------------------------------------
# Real values, copied from the samples.
# ----------------------------------------------------------------------------------------------

# Each text is the `minute` of an incident of lineups_finished_20261207-105333.json (the reader's
# position of the entry in the comment) or of match_detail_live_20261129-164504.json.
REAL_MINUTES = [
    # position 0: the first goal of the file, Pubill M.
    pytest.param("6'", 6, None, id="plain-one-digit"),
    # position 21: a yellow card, Bartra M.
    pytest.param("78'", 78, None, id="plain-two-digits"),
    # position 4: a substitution out, Simeone G.
    pytest.param("87'", 87, None, id="plain-second-half"),
    # live sample, position 0: a yellow card, Calafiori R.
    pytest.param("12'", 12, None, id="plain-live"),
    # position 36: a yellow card in added time, Ceballos D.
    pytest.param("90+5'", 90, 5, id="added-time"),
    # position 30: a goal in added time, Ezzalzouli A.
    pytest.param("90+9'", 90, 9, id="added-time-nine"),
]


@pytest.mark.parametrize(("text", "minute", "added_time"), REAL_MINUTES)
def test_a_minute_copied_from_a_real_sample_is_read(
    text: str, minute: int, added_time: int | None
) -> None:
    assert parse_incident_minute(text, 0) == ParsedMinute(minute=minute, added_time=added_time)


@pytest.mark.parametrize(("text", "minute", "added_time"), REAL_MINUTES)
def test_the_copied_minute_is_in_the_real_sample_text(
    text: str, minute: int, added_time: int | None
) -> None:
    # The files write the tick as \u0027, so the raw text of the value is built the same way.
    needle = '"minute":"' + text.replace("'", "\\u0027") + '"'
    both = _sample_text(FINISHED) + _sample_text("match_detail_live_20261129-164504.json")
    assert needle in both


def test_every_minute_text_of_the_real_samples_is_read_and_agrees_with_a_plain_split() -> None:
    texts = _real_minute_texts()
    for text in texts:
        assert text.endswith("'")
        base, _, added = text[:-1].partition("+")
        expected_added = int(added) if added else None
        parsed = parse_incident_minute(text, 0)
        assert parsed.minute == int(base)
        assert parsed.added_time == expected_added


def test_the_real_samples_hold_two_forms_and_22_distinct_minute_texts() -> None:
    # 22 distinct texts, counted with grep -o on the raw files (docs/BUILD_LOG.md, A13b step 1).
    distinct = set(_real_minute_texts())
    assert len(distinct) == 22
    plain = re.compile(r"[0-9]{1,2}'")
    with_added = re.compile(r"90\+[0-9]'")
    assert all(plain.fullmatch(text) or with_added.fullmatch(text) for text in distinct)
    assert {text for text in distinct if "+" in text} == {"90+5'", "90+9'"}


# ----------------------------------------------------------------------------------------------
# Made-up values that should be read.
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "minute", "added_time"),
    [
        pytest.param("0'", 0, None, id="made-up-zero"),
        pytest.param("1'", 1, None, id="made-up-one"),
        pytest.param("45'", 45, None, id="made-up-end-of-first-half"),
        pytest.param("45+2'", 45, 2, id="made-up-first-half-added-time-unverified"),
        pytest.param("90+10'", 90, 10, id="made-up-two-digit-added-time"),
        pytest.param("105'", 105, None, id="made-up-extra-time-unverified"),
        pytest.param("120+1'", 120, 1, id="made-up-extra-time-added-unverified"),
        pytest.param("06'", 6, None, id="made-up-leading-zero"),
    ],
)
def test_made_up_minute_texts_are_read(text: str, minute: int, added_time: int | None) -> None:
    assert parse_incident_minute(text, 5) == ParsedMinute(minute=minute, added_time=added_time)


def test_the_added_time_is_never_added_to_the_minute() -> None:
    parsed = parse_incident_minute("90+9'", 0)
    assert parsed.minute == 90
    assert parsed.added_time == 9


# ----------------------------------------------------------------------------------------------
# Made-up values that cannot be read.
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(None, id="no-text"),
        pytest.param("", id="made-up-empty"),
        pytest.param("'", id="made-up-only-the-tick"),
        pytest.param("6", id="made-up-no-tick"),
        pytest.param("45+2", id="made-up-added-time-no-tick"),
        pytest.param(" 6'", id="made-up-leading-space"),
        pytest.param("6' ", id="made-up-trailing-space"),
        pytest.param("6 '", id="made-up-space-before-tick"),
        pytest.param("6'\n", id="made-up-newline"),
        pytest.param("six'", id="made-up-word"),
        pytest.param("45+'", id="made-up-plus-without-added-time"),
        pytest.param("+2'", id="made-up-added-time-without-minute"),
        pytest.param("45 + 2'", id="made-up-spaces-around-plus"),
        pytest.param("45+2+1'", id="made-up-two-plus"),
        pytest.param("45+2'+3'", id="made-up-two-parts"),
        pytest.param("-1'", id="made-up-negative"),
        pytest.param("6.5'", id="made-up-decimal"),
        pytest.param("1000'", id="made-up-four-digits"),
        pytest.param("90+100'", id="made-up-three-digit-added-time"),
        pytest.param("45+0'", id="made-up-zero-added-time"),
        pytest.param("HT", id="made-up-half-time-word"),
        pytest.param("\u0663'", id="made-up-arabic-indic-digit"),
        pytest.param("\uff16'", id="made-up-full-width-digit"),
        pytest.param("6\u2019", id="made-up-curly-apostrophe"),
        pytest.param("9" * 5000 + "'", id="made-up-huge-number"),
    ],
)
def test_text_that_cannot_be_read_raises_with_the_position(text: str | None) -> None:
    with pytest.raises(SourceFormatError) as caught:
        parse_incident_minute(text, POSITION)
    error = caught.value
    assert error.source is Source.FLASHSCORE
    assert "format changed" in str(error)
    assert f"position {POSITION}" in str(error)


@pytest.mark.parametrize("text", [SECRET, SECRET + "'", "45+" + SECRET + "'", "'" + SECRET])
def test_the_error_never_holds_the_text(text: str) -> None:
    with pytest.raises(SourceFormatError) as caught:
        parse_incident_minute(text, POSITION)
    message = str(caught.value)
    assert "SECRET" not in message
    assert "4711" not in message
    assert text not in message


def test_the_position_in_the_error_is_the_one_passed() -> None:
    with pytest.raises(SourceFormatError) as first:
        parse_incident_minute("bad", 3)
    with pytest.raises(SourceFormatError) as second:
        parse_incident_minute("bad", 12)
    assert "position 3:" in str(first.value)
    assert "position 12:" in str(second.value)
    assert str(first.value) != str(second.value)


def test_a_missing_text_and_an_unreadable_text_say_different_things() -> None:
    with pytest.raises(SourceFormatError) as missing:
        parse_incident_minute(None, 1)
    with pytest.raises(SourceFormatError) as unreadable:
        parse_incident_minute("bad", 1)
    assert "missing" in str(missing.value)
    assert "known format" in str(unreadable.value)


# ----------------------------------------------------------------------------------------------
# The result type, no network, and the real samples stay as they are.
# ----------------------------------------------------------------------------------------------


def test_the_result_is_immutable() -> None:
    parsed = parse_incident_minute("90+9'", 0)
    with pytest.raises(FrozenInstanceError):
        parsed.minute = 91  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        parsed.added_time = None  # type: ignore[misc]


def test_the_result_refuses_values_the_records_would_refuse() -> None:
    with pytest.raises(ValueError, match="negative"):
        ParsedMinute(minute=-1, added_time=None)
    with pytest.raises(ValueError, match="at least 1"):
        ParsedMinute(minute=45, added_time=0)


def test_parsing_is_repeatable() -> None:
    assert parse_incident_minute("90+9'", 0) == parse_incident_minute("90+9'", 99)


def test_minute_parsing_never_touches_the_network() -> None:
    with (
        patch.object(socket, "socket", side_effect=AssertionError("network used")),
        patch.object(socket, "getaddrinfo", side_effect=AssertionError("network used")),
        patch.object(socket, "create_connection", side_effect=AssertionError("network used")),
    ):
        assert parse_incident_minute("90+9'", 0).added_time == 9
        with pytest.raises(SourceFormatError):
            parse_incident_minute("bad", 0)


def test_the_real_samples_are_unchanged_by_these_tests() -> None:
    if not (SAMPLES / FINISHED).is_file():
        pytest.skip(f"real sample {FINISHED} is absent from tests/fixtures/flashscore")
    before = _hash_folder()
    for text in _real_minute_texts():
        parse_incident_minute(text, 0)
    assert _hash_folder() == before
