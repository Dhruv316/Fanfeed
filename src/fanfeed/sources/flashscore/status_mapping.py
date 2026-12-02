"""Flashscore fixtures status mapping (A07a part 1): the raw status code -> our provisional status.

ONE table, `FIXTURE_STATUS_TABLE`, and one pure function, `map_raw_status`. No I/O, no clock, no
logging. The input is the raw status value of a raw entry exactly as the A07 reader returns it
(`RawFixtureEntry.ab`, text or None). Nothing is trimmed, lower-cased or converted: a value is
mapped only if it is exactly a key of the table.

WHAT THE SAMPLES SHOW (observed in samples: both chosen pages, see docs/BUILD_LOG.md, "A07a part 1:
status table"). In the `fixtures` feed, which is the only feed the reader reads, the status code
`AB` is `1` in all 230 entries (EPL 110, La Liga 120). The same code is also in `AC` and `CR`.
The other feeds of the same pages show one more code, `3`, only in `results` (and its subset
`summary-results`). No other value appears in any feed.

WHAT IS MAPPED, AND HOW SURE IT IS
- `1` -> `MatchStatus.NOT_STARTED`. The code itself is observed. Its MEANING is inferred, not
  stated by the page: it sits only in the upcoming-matches feed, and the captured kickoff times
  are later than the capture times. UNVERIFIED: no field names it in words.
- `3` is seen but deliberately NOT mapped (see `SEEN_BUT_UNMAPPED_RAW_STATUSES`).
- Nothing else is known. No live, half time, postponed, cancelled or abandoned code was seen, so
  none is mapped.

UNKNOWN STATUS. The A06b `FixtureRecord.status` is a required `MatchStatus` and `MatchStatus` has
no "unknown" member, so the record model cannot say "unknown". This module does not invent a
member and does not guess a mapped value. For a value that is not in the table the function
returns `status=None`; what the record step does with that (skip the entry, or ask for a new
`MatchStatus` member) is decided in A07a part 2/A07b, see docs/BUILD_LOG.md.

RAW TEXT. `raw_status` is the value exactly as given. It is None when there was no text to keep:
the key was missing (None) or the value is empty or only spaces, because `FixtureRecord.raw_status`
cannot hold an empty text (it is `NonEmptyStr`, which also strips spaces on a record).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from fanfeed.domain.enums import MatchStatus

# Observed in samples: the raw status code of the `fixtures` feed. Meaning inferred, UNVERIFIED.
FIXTURE_STATUS_TABLE: Final[Mapping[str, MatchStatus]] = MappingProxyType(
    {
        "1": MatchStatus.NOT_STARTED,
    }
)

# Observed in samples, but not in the `fixtures` feed that the reader reads: `3` is in every
# `results` entry of both pages (EPL 108, La Liga 107) and in `summary-results`. Left unmapped on
# purpose: this build maps the `fixtures` feed only, and finished is inferred from the feed name
# alone (UNVERIFIED). A `3` inside the `fixtures` feed would be a surprise, not a known case.
SEEN_BUT_UNMAPPED_RAW_STATUSES: Final[frozenset[str]] = frozenset({"3"})


@dataclass(frozen=True, slots=True)
class MappedStatus:
    """The result of mapping one raw status value.

    `status` is None when the value is not in the table (unknown, never guessed).
    `raw_status` is the raw text exactly as given, or None when there was none to keep.
    """

    status: MatchStatus | None
    raw_status: str | None

    @property
    def is_known(self) -> bool:
        return self.status is not None


def map_raw_status(raw_status: str | None) -> MappedStatus:
    """Map the raw status value of a raw entry. Pure. Never raises, never guesses."""
    kept = raw_status if raw_status is not None and raw_status.strip() else None
    status = FIXTURE_STATUS_TABLE.get(raw_status) if raw_status is not None else None
    return MappedStatus(status=status, raw_status=kept)
