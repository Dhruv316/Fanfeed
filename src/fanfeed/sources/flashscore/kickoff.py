"""Flashscore kickoff conversion (A07a part 2, build 2 of 3): typed errors for one value.

The raw kickoff of a fixtures entry (`AD`, kept as text by the A07 reader) is a Unix timestamp
in seconds. Observed in samples: it is a true UTC epoch, so no time zone and no `zoneinfo` are
needed. The evidence is in docs/BUILD_LOG.md ("Kickoff time format and time-zone evidence").

Because the source gives UTC, no local time is ever read here, so a clock change (the missing
spring hour, the repeated autumn hour) cannot affect the result. See docs/BUILD_LOG.md.

A value that is missing, empty, of the wrong type, not in the form the samples show, or out of
range is never guessed and never dropped silently: `KickoffValueError` is raised and says what
was wrong. This is the single-value case only; many bad entries and truncation are A07b.
"""

from datetime import UTC, datetime, timedelta
from typing import Final, Literal

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError

# Observed in samples: every kickoff is exactly 10 digits (seconds since 1970-01-01 UTC).
_DIGITS: Final = 10
_EPOCH: Final = datetime(1970, 1, 1, tzinfo=UTC)
# ASSUMPTION (not from samples): a kickoff at or after 2100-01-01 00:00:00 UTC is refused. The
# samples span 2026 to 2027. 4102444800 was worked out with `date -u -d "2100-01-01" +%s`.
MAX_KICKOFF_SECONDS: Final = 4102444800
_SHOWN_CHARS: Final = 30

KickoffProblem = Literal[
    "missing", "empty", "wrong_type", "negative", "not_10_digits", "out_of_range"
]


class KickoffValueError(SourceFormatError, ValueError):
    """The raw kickoff value of one entry is unusable. `reason` says which problem it is.

    It is a `SourceFormatError` (the source's data is not in the expected form) and, so that the
    plain `ValueError` handling of build_17_2_1 still works, also a `ValueError`.
    """

    def __init__(self, source: Source, message: str, reason: KickoffProblem) -> None:
        super().__init__(source, message)
        # Passing every value keeps the error picklable and copyable.
        self.args = (source, message, reason)
        self.reason: KickoffProblem = reason


def _shown(raw: str) -> str:
    text = repr(raw)
    return text if len(text) <= _SHOWN_CHARS else text[: _SHOWN_CHARS - 3] + "..."


def _problem(message: str, reason: KickoffProblem) -> KickoffValueError:
    return KickoffValueError(Source.FLASHSCORE, message, reason)


def kickoff_to_utc(raw_kickoff: str | None) -> datetime:
    """Convert the raw `AD` text of a raw entry to a UTC-aware datetime. Pure.

    Raises `KickoffValueError` (never returns a guess) for None, empty or blank text, a value
    that is not text, a negative number, any other form than exactly 10 ASCII digits, and a
    value at or after 2100-01-01 UTC.
    """
    if raw_kickoff is None:
        raise _problem("kickoff value is missing (None); expected 10 ASCII digits", "missing")
    if not isinstance(raw_kickoff, str):
        kind = type(raw_kickoff).__name__
        raise _problem(
            f"kickoff value must be text, got {kind}; expected 10 ASCII digits", "wrong_type"
        )
    if not raw_kickoff.strip():
        raise _problem("kickoff value is empty or only spaces; expected 10 ASCII digits", "empty")
    if raw_kickoff.startswith("-"):
        raise _problem(
            f"kickoff value {_shown(raw_kickoff)} is negative; expected 10 ASCII digits",
            "negative",
        )
    if len(raw_kickoff) != _DIGITS or not (raw_kickoff.isascii() and raw_kickoff.isdigit()):
        raise _problem(
            f"kickoff value {_shown(raw_kickoff)} is not 10 ASCII digits", "not_10_digits"
        )
    seconds = int(raw_kickoff)
    if seconds >= MAX_KICKOFF_SECONDS:
        raise _problem(
            f"kickoff value {raw_kickoff} is out of range: it is at or after 2100-01-01 UTC",
            "out_of_range",
        )
    return _EPOCH + timedelta(seconds=seconds)
