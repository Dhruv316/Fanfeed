"""The pipeline model of a fixture that is ready to save (A08a part 1).

WHY A NEW MODEL. The A02 domain `Match` needs an internal `id` and an `updated_at`. A fixture that
is new has no internal id yet (A08b creates it), and `updated_at` means "when the content last
changed" (A04), which only A08b can say. `Match` can already say "no score" and "no minute"
(both are None, never 0), so it is NOT changed. The smaller model below holds only what the
normalizer knows: the internal league and team ids, the kickoff in UTC, the status, the scores
only if the source gave them, the source ids, and how the fixture was linked.
A fixtures list has no minute and no added time, so this model has no such field: A08b builds the
`Match` with minute None.

LINKING (`MatchResolution`), in the order the normalizer tries:
- `MAPPED`: a source mapping exists, so the internal match is that one (`match_id` is set).
  `stored_kickoff` is the kickoff stored for it and `kickoff_changed` says it differs.
- `NATURAL_KEY`: no mapping, but a match with the exact natural key exists (`match_id` is set).
  A mapping must be added for it (part 2).
- `NEW`: neither. `match_id` is None.
`needs_mapping` is true for the last two: a source id is linked once in `source_mappings`.

A fixture that cannot be saved is a `HeldFixture`: the record as it came, and its flags.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.sources.records import FixtureRecord
from fanfeed.validate.fixture_flags import FixtureFlag

_UTC_OFFSET: Final = timedelta(0)


class MatchResolution(StrEnum):
    """How a fixture was linked to an internal match."""

    MAPPED = "mapped"
    NATURAL_KEY = "natural_key"
    NEW = "new"


def _check_utc(name: str, value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() != _UTC_OFFSET:
        raise ValueError(f"{name} must be timezone-aware and in UTC")


@dataclass(frozen=True, slots=True)
class FixtureToSave:
    """One fixture that passed the checks and is ready for A08b. Nothing here is invented."""

    source: Source
    source_match_id: str
    league_id: str
    home_team_id: str
    away_team_id: str
    kickoff: datetime
    status: MatchStatus
    fetched_at: datetime
    resolution: MatchResolution
    match_id: str | None = None
    kickoff_changed: bool = False
    stored_kickoff: datetime | None = None
    home_score: int | None = None
    away_score: int | None = None

    def __post_init__(self) -> None:
        _check_utc("kickoff", self.kickoff)
        _check_utc("fetched_at", self.fetched_at)
        if self.home_team_id == self.away_team_id:
            raise ValueError("home_team_id and away_team_id must be different teams")
        if (self.home_score is None) != (self.away_score is None):
            raise ValueError("home_score and away_score must both be set or both be empty")
        self._check_resolution()

    def _check_resolution(self) -> None:
        if self.resolution is MatchResolution.NEW:
            linked = self.match_id is not None or self.stored_kickoff is not None
            if linked or self.kickoff_changed:
                raise ValueError("a new fixture has no match id, no stored kickoff, no change")
            return
        if self.match_id is None:
            raise ValueError("a linked fixture needs a match id")
        if self.resolution is MatchResolution.NATURAL_KEY:
            if self.kickoff_changed or self.stored_kickoff is not None:
                raise ValueError("a fixture linked by natural key has no stored kickoff")
            return
        if self.stored_kickoff is None:
            raise ValueError("a mapped fixture needs the stored kickoff")
        _check_utc("stored_kickoff", self.stored_kickoff)
        if self.kickoff_changed != (self.stored_kickoff != self.kickoff):
            raise ValueError("kickoff_changed must say whether the kickoffs differ")

    @property
    def needs_mapping(self) -> bool:
        """True when the source id has no mapping yet (the fixture is new or found by key)."""
        return self.resolution is not MatchResolution.MAPPED


@dataclass(frozen=True, slots=True)
class HeldFixture:
    """A fixture that is NOT saved: the record exactly as parsed, and why (its flags).

    The raw team names are on the record. They are shown to a person who looks at the held list,
    never in a flag message.
    """

    record: FixtureRecord
    flags: tuple[FixtureFlag, ...]

    def __post_init__(self) -> None:
        if not any(flag.holds for flag in self.flags):
            raise ValueError("a held fixture needs at least one flag that holds it")

    @property
    def source_match_id(self) -> str:
        return self.record.match_id

    @property
    def raw_team_names(self) -> tuple[str, str]:
        """The home and the away name exactly as the source wrote them."""
        return (self.record.home_team_name, self.record.away_team_name)
