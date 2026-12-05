"""The fixture validation flags (A08a part 1): codes, severity, messages and the pure checks.

All data here is MADE UP or a plain value. The flags that need the alias matcher or the lookup
are tested through the normalizer in `test_normalize_fixtures.py`.
"""

from datetime import UTC, datetime, timedelta

import pytest

from fanfeed.domain.enums import MatchStatus
from fanfeed.validate.fixture_flags import (
    FLAG_RULES,
    SUSPECT_PAIR_WINDOW,
    FixtureFlag,
    FlagCode,
    FlagSeverity,
    has_status_score_mismatch,
    is_suspect_pair_distance,
)

ERROR_CODES = {
    FlagCode.UNKNOWN_TEAM,
    FlagCode.SAME_TEAM,
    FlagCode.LEAGUE_MISMATCH,
    FlagCode.DUPLICATE_IN_BATCH,
    FlagCode.STATUS_SCORE_MISMATCH,
}
WARNING_CODES = {FlagCode.SUSPECT_PAIR, FlagCode.KICKOFF_CHANGED}
FIRST = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)


def test_the_codes_are_the_seven_that_were_asked_for() -> None:
    assert {code.value for code in FlagCode} == {
        "unknown_team",
        "same_team",
        "league_mismatch",
        "duplicate_in_batch",
        "suspect_pair",
        "status_score_mismatch",
        "kickoff_changed",
    }


def test_every_code_has_exactly_one_rule() -> None:
    assert set(FLAG_RULES) == set(FlagCode)


def test_error_and_warning_codes_are_as_decided() -> None:
    assert set(FlagCode) == ERROR_CODES | WARNING_CODES
    for code in ERROR_CODES:
        assert FLAG_RULES[code].severity is FlagSeverity.ERROR
    for code in WARNING_CODES:
        assert FLAG_RULES[code].severity is FlagSeverity.WARNING


def test_a_flag_holds_the_fixture_only_when_it_is_an_error() -> None:
    for code in FlagCode:
        flag = FixtureFlag(code, "made-up-id")
        assert flag.holds is (code in ERROR_CODES)
        assert flag.severity is FLAG_RULES[code].severity
        assert flag.message == FLAG_RULES[code].message


def test_messages_are_short_fixed_sentences_without_placeholders() -> None:
    messages = [rule.message for rule in FLAG_RULES.values()]
    assert len(set(messages)) == len(messages)
    for message in messages:
        assert message.strip() == message
        assert 0 < len(message) <= 80
        assert "{" not in message
        assert "%" not in message


def test_a_message_never_holds_the_source_id_or_a_name() -> None:
    flag = FixtureFlag(FlagCode.UNKNOWN_TEAM, "MADE UP secret id 12345")
    assert "12345" not in flag.message
    assert "secret" not in flag.message


@pytest.mark.parametrize(
    ("status", "home", "away", "expected"),
    [
        (MatchStatus.NOT_STARTED, None, None, False),
        (MatchStatus.NOT_STARTED, 0, 0, True),
        (MatchStatus.NOT_STARTED, 2, 1, True),
        (MatchStatus.FINISHED, 2, 1, False),
        (MatchStatus.FINISHED, 0, 0, False),
        (MatchStatus.FINISHED, None, None, True),
        (MatchStatus.FINISHED, 2, None, True),
        (MatchStatus.LIVE, None, None, False),
        (MatchStatus.LIVE, 1, 0, False),
        (MatchStatus.HALF_TIME, None, None, False),
        (MatchStatus.POSTPONED, None, None, False),
        (MatchStatus.CANCELLED, None, None, False),
        (MatchStatus.ABANDONED, 1, 0, False),
    ],
)
def test_status_and_score_mismatch_both_directions(
    status: MatchStatus, home: int | None, away: int | None, expected: bool
) -> None:
    assert has_status_score_mismatch(status, home, away) is expected


def test_the_suspect_window_is_fourteen_days() -> None:
    assert timedelta(days=14) == SUSPECT_PAIR_WINDOW


def test_suspect_distance_boundary() -> None:
    assert is_suspect_pair_distance(FIRST, FIRST)
    assert is_suspect_pair_distance(FIRST, FIRST + timedelta(days=13, hours=23))
    # Exactly 14 days is inside, one second more is outside, in both directions.
    assert is_suspect_pair_distance(FIRST, FIRST + timedelta(days=14))
    assert is_suspect_pair_distance(FIRST + timedelta(days=14), FIRST)
    assert not is_suspect_pair_distance(FIRST, FIRST + timedelta(days=14, seconds=1))
    assert not is_suspect_pair_distance(FIRST + timedelta(days=14, seconds=1), FIRST)
