"""Flashscore field mapping (A07a part 3): the match id, the team names and ids, the league key.

One small pure function takes a raw entry (as `fixtures_reader` returns it) and gives back the
mapped values of these fields only. It does NOT build the A06b `FixtureRecord`: the status, the
kickoff and the assembly of the record are other steps. It does not import the status mapping
or the kickoff conversion, and they do not import it.

Where each value sits in a raw entry (observed in samples, evidence in docs/BUILD_LOG.md):
- match id: `aa` (the `AA` field), text of 8 letters and digits.
- home team name: `ae`. The same text is in `fh` and `cx` in every entry of both samples.
- away team name: `af`. The same text is in `fk` in every entry of both samples.
- home and away team ids: `px` and `py` (the `PX` and `PY` fields), text of 8 letters and digits.
- league: NOT in the entry. The key comes from the A07 configuration for the league the sample
  belongs to, never from the entry text.
- round (`er`, text such as `Round 12`): NOT mapped. The A06b `FixtureRecord` has no field for it.

Rules:
- Text is returned exactly as the entry holds it: no trimming, no case change, no translation,
  no HTML entity decoding, no matching to our teams (that is A08). No entity, extra space or odd
  character is in any sample name, so there is nothing to decode; see docs/BUILD_LOG.md.
- A value that is missing (None), empty or only spaces, or not text is never guessed and never
  dropped silently: `FieldValueError` is raised and names the field, the entry position and what
  was wrong. The first problem found is the one reported. This is the single-entry case only;
  many bad entries, duplicates and truncation are A07b.
"""

from dataclasses import dataclass
from typing import Final, Literal

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.flashscore.config import FLASHSCORE_FIXTURES_CONFIG, FlashscoreFixturesConfig
from fanfeed.sources.flashscore.fixtures_reader import RawFixtureEntry

FieldProblem = Literal["missing", "empty", "wrong_type"]

_SHOWN_CHARS: Final = 30


class FieldValueError(SourceFormatError, ValueError):
    """One field of one raw entry is unusable. `field` is the name used in the mapped result
    (for example `home_team_name`), `position` the entry's position and `reason` the problem.

    It is a `SourceFormatError` (the source's data is not in the expected form) and also a
    `ValueError`, the same way as the kickoff error.
    """

    def __init__(
        self, source: Source, message: str, field: str, position: int, reason: FieldProblem
    ) -> None:
        super().__init__(source, message)
        # Passing every value keeps the error picklable and copyable.
        self.args = (source, message, field, position, reason)
        self.field = field
        self.position = position
        self.reason: FieldProblem = reason


@dataclass(frozen=True, slots=True)
class MappedFields:
    """The mapped values of one entry. Not an A06b record. Every value is non-blank text."""

    # Source match id, text exactly as the entry has it.
    match_id: str
    home_team_name: str
    away_team_name: str
    # The source's own team ids, from `px` (home) and `py` (away).
    home_source_team_id: str
    away_source_team_id: str
    # Our league key, from the A07 configuration.
    league_key: str


def _shown(value: str) -> str:
    text = repr(value)
    return text if len(text) <= _SHOWN_CHARS else text[: _SHOWN_CHARS - 3] + "..."


def _text(entry: RawFixtureEntry, attribute: str, field: str) -> str:
    """The text of one raw field. Raises `FieldValueError`; never trims or changes the text."""
    value: object = getattr(entry, attribute)
    position = entry.position
    where = f"entry {position}, field {field} (raw {attribute.upper()})"
    if value is None:
        raise FieldValueError(
            Source.FLASHSCORE,
            f"{where} is missing (None); expected text",
            field,
            position,
            "missing",
        )
    if not isinstance(value, str):
        kind = type(value).__name__
        raise FieldValueError(
            Source.FLASHSCORE,
            f"{where} must be text, got {kind}; expected text",
            field,
            position,
            "wrong_type",
        )
    if not value.strip():
        raise FieldValueError(
            Source.FLASHSCORE,
            f"{where} is empty or only spaces ({_shown(value)}); expected text",
            field,
            position,
            "empty",
        )
    return value


def map_entry_fields(
    entry: RawFixtureEntry,
    league_key: str,
    config: FlashscoreFixturesConfig = FLASHSCORE_FIXTURES_CONFIG,
) -> MappedFields:
    """Map the id, team and league fields of one raw entry. Pure: no I/O, no clock.

    `league_key` is the league of the sample the entry came from; it must be configured, else
    `UnknownLeagueError` is raised (a wiring mistake, not a data problem). Raises
    `FieldValueError` for a missing, empty or non-text field, checked in this order: match id,
    home name, away name, home id, away id.
    """
    league = config.league(league_key)
    return MappedFields(
        match_id=_text(entry, "aa", "match_id"),
        home_team_name=_text(entry, "ae", "home_team_name"),
        away_team_name=_text(entry, "af", "away_team_name"),
        home_source_team_id=_text(entry, "px", "home_source_team_id"),
        away_source_team_id=_text(entry, "py", "away_source_team_id"),
        league_key=league.league_key,
    )
