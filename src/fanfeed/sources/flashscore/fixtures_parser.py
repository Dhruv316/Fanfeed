"""Flashscore fixtures parse function (A07a part 4): raw response -> A06b parse result.

`parse_fixtures` only ASSEMBLES the existing pieces. It adds no mapping logic:
- the raw entries come from `read_raw_fixture_entries` (A07 reader);
- id, names, team ids and league key come from `map_entry_fields`;
- the status comes from `map_raw_status`;
- the kickoff comes from `kickoff_to_utc`;
- the result is built with `build_result`, so source, fetched_at (from the raw response, never
  the clock) and the SHA-256 of the raw body follow the A06b contract.
Pure: no network, no clock, no file reads, no global state. Entries keep the order of the page.

WHICH LEAGUE. The league is not in the entry, so the caller binds it, as the A06b contract says
for any input the body does not hold: `functools.partial(parse_fixtures, league_key=...)`.

THE TWO RECORD FIELDS THAT NO PIECE FILLS (decided here, see docs/BUILD_LOG.md, A07a part 4):
- `source_league_id` is the configuration's `tournament_id` (observed in samples as `ZE`).
- `league_name` is required by `FixtureRecord`. The samples have the source's own league text
  (`ENGLAND: EPL`) only in the header record that the reader skips, and the configuration has no
  display name. So the record gets our own league key (`premier-league`). UNVERIFIED as the right
  value for later steps: this is an open question for the owner.
- The round (`ER`) has no field in the record and is not carried.

UNKNOWN STATUS. `FixtureRecord.status` is a required `MatchStatus` with no "unknown" member, so
the record cannot say "unknown". No member and no value is invented: an entry whose raw status
is not in the table raises `FixtureEntryError` (step `status`), and no result is returned.

FAILURES (single entry; bulk handling, duplicates and truncation are A07b). Never a dropped entry,
never a partial result. All errors are `SourceFormatError`s:
- the reader's own `SourceFormatError` (structure not recognised) passes through unchanged;
- `UnknownLeagueError` (a wiring mistake) passes through unchanged;
- `FieldValueError` from the field mapping passes through unchanged (it names position and field);
- a kickoff problem, an unknown status or a record the model refuses become `FixtureEntryError`,
  which names the entry position and the step (`status`, `kickoff`, `record`).
The first failing entry stops the parse. Steps run in this order for each entry: fields, status,
kickoff, record.
"""

from typing import Final, Literal

from pydantic import ValidationError

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.config import FLASHSCORE_FIXTURES_CONFIG, FlashscoreFixturesConfig
from fanfeed.sources.flashscore.fields import map_entry_fields
from fanfeed.sources.flashscore.fixtures_reader import RawFixtureEntry, read_raw_fixture_entries
from fanfeed.sources.flashscore.kickoff import KickoffValueError, kickoff_to_utc
from fanfeed.sources.flashscore.status_mapping import map_raw_status
from fanfeed.sources.parsing import ParseResult, build_result
from fanfeed.sources.records import FixtureRecord

EntryStep = Literal["status", "kickoff", "record"]

_SHOWN_CHARS: Final = 30


class FixtureEntryError(SourceFormatError, ValueError):
    """One entry could not be turned into a record. `position` is the entry's position and `step`
    the step that failed (`status`, `kickoff` or `record`). The text never holds the body."""

    def __init__(self, source: Source, message: str, position: int, step: EntryStep) -> None:
        super().__init__(source, message)
        # Passing every value keeps the error picklable and copyable.
        self.args = (source, message, position, step)
        self.position = position
        self.step: EntryStep = step


def _shown(value: str | None) -> str:
    text = repr(value)
    return text if len(text) <= _SHOWN_CHARS else text[: _SHOWN_CHARS - 3] + "..."


def _entry_error(entry: RawFixtureEntry, step: EntryStep, what: str) -> FixtureEntryError:
    message = f"entry {entry.position}, step {step}: {what}"
    return FixtureEntryError(Source.FLASHSCORE, message, entry.position, step)


def _record(
    raw: RawResponse,
    entry: RawFixtureEntry,
    league_key: str,
    config: FlashscoreFixturesConfig,
) -> FixtureRecord:
    fields = map_entry_fields(entry, league_key, config)
    mapped_status = map_raw_status(entry.ab)
    if mapped_status.status is None:
        raise _entry_error(
            entry,
            "status",
            f"the raw status {_shown(entry.ab)} is not in the status table, and a fixture "
            "record cannot hold an unknown status",
        )
    try:
        kickoff = kickoff_to_utc(entry.ad)
    except KickoffValueError as error:
        raise _entry_error(entry, "kickoff", error.message) from error
    try:
        return FixtureRecord(
            source=raw.source,
            fetched_at=raw.fetched_at,
            match_id=fields.match_id,
            league_name=fields.league_key,
            source_league_id=config.league(league_key).tournament_id,
            kickoff=kickoff,
            home_team_name=fields.home_team_name,
            home_source_team_id=fields.home_source_team_id,
            away_team_name=fields.away_team_name,
            away_source_team_id=fields.away_source_team_id,
            status=mapped_status.status,
            raw_status=mapped_status.raw_status,
        )
    except ValidationError as error:
        # Only the names of the fields that failed, never their values.
        names = ", ".join(
            sorted({".".join(str(part) for part in e["loc"]) for e in error.errors()})
        )
        raise _entry_error(entry, "record", f"the record was refused (fields: {names})") from error


def parse_fixtures(
    raw: RawResponse,
    league_key: str,
    config: FlashscoreFixturesConfig = FLASHSCORE_FIXTURES_CONFIG,
) -> ParseResult[FixtureRecord]:
    """Parse a Flashscore fixtures page into fixture records, in page order. Pure.

    Raises `SourceFormatError` (or a subclass: see the module text) and never returns a partial
    result. Bind the league with `functools.partial(parse_fixtures, league_key=...)` to get an A06b
    `Parser`.
    """
    entries = read_raw_fixture_entries(raw).entries
    config.league(league_key)
    return build_result(raw, (_record(raw, entry, league_key, config) for entry in entries))
