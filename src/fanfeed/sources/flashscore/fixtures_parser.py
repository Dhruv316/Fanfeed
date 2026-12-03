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

FAILURES (single entry). Never a silently dropped entry, never a partial result. These errors are
`SourceFormatError`s:
- the reader's own `SourceFormatError` (structure not recognised) passes through unchanged;
- `UnknownLeagueError` (a wiring mistake) passes through unchanged;
- `FieldValueError` from the field mapping passes through unchanged (it names position and field);
- a kickoff problem, an unknown status or a record the model refuses become `FixtureEntryError`,
  which names the entry position and the step (`status`, `kickoff`, `record`).
The first failing entry stops the parse. Steps run in this order for each entry: fields, status,
kickoff, record.

A07b PART 1 RULES (checks run in this order, before and around the entry work; decided in
docs/BUILD_LOG.md, "A07b part 1"):
1. EMPTY ANSWER. HTTP 204 (with or without a body) raises `SourceEmptyResultError`: the A06b table
   says a fixtures answer with no data is NOT a valid empty result (`answer_is_empty`). A 200 answer
   whose body is empty or only whitespace raises `SourceFormatError` (the changed-format error),
   as rule 3 of the contract kit and docs/04 require. The text never holds body content.
2. CONTENT TYPE. The page is HTML. If the response has a `content-type` header and its media type
   (the part before `;`, lower case) is not `text/html` or `application/xhtml+xml`, a
   `SourceFormatError` is raised. A missing header, or one with no media type, is accepted (the
   same rule as the fetcher's block detection for an HTML answer); the reader's structure check
   still applies. The text does not repeat the header value.
3. ZERO FIXTURES. A well-formed `fixtures` feed with no match record is a VALID EMPTY RESULT
   (A06b: "a well-formed body that lists zero matches is a valid empty result: it was understood").
   The real samples (110 and 120 entries) do NOT show this state, so this follows the contract and
   is tested with a made-up page only. A feed with no `KEY÷value` field at all is not well-formed
   and stays the reader's `SourceFormatError`.
4. DUPLICATE MATCH IDS. The same match id (`AA`, compared as exact text) more than once in one
   response: the FIRST entry is kept, each later one is dropped, and one warning per dropped entry
   is added to `ParseResult.warnings`: `duplicate match id '<id>': kept the entry at position
   <first>, dropped the entry at position <later>`. Positions are the reader's entry positions.
   Every entry is mapped and checked BEFORE the duplicate test, so a broken later copy of an id is
   an error as for any entry (never dropped silently). Only the match id is shown (cut at 30
   characters), no other body text.
5. SKIPPED ENTRIES. Records of the feed that are not fixtures (observed: `SA÷1` and the `ZA÷`
   league header) are skipped by the reader; their number is `ParseResult.skipped`. Duplicates are
   not counted there (they are fixtures, and have a warning).
Mapping behavior (status, kickoff, fields) is unchanged from A07a.
"""

from typing import Final, Literal

from pydantic import ValidationError

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceEmptyResultError, SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.config import FLASHSCORE_FIXTURES_CONFIG, FlashscoreFixturesConfig
from fanfeed.sources.flashscore.fields import map_entry_fields
from fanfeed.sources.flashscore.fixtures_reader import RawFixtureEntry, read_raw_fixture_entries
from fanfeed.sources.flashscore.kickoff import KickoffValueError, kickoff_to_utc
from fanfeed.sources.flashscore.status_mapping import map_raw_status
from fanfeed.sources.parsing import ParseResult, build_result, changed_format, is_empty_answer
from fanfeed.sources.records import FixtureRecord

EntryStep = Literal["status", "kickoff", "record"]

_SHOWN_CHARS: Final = 30
_HTML_MEDIA_TYPES: Final = frozenset({"text/html", "application/xhtml+xml"})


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


def _check_answer(raw: RawResponse) -> None:
    """Rules 1 and 2: empty answers and the content type. Raises; the text holds no body."""
    if is_empty_answer(raw):
        if raw.status == 204:
            raise SourceEmptyResultError(
                raw.source, "the answer was empty (HTTP 204) but fixtures needs data"
            )
        raise changed_format(raw.source, "the body is empty where a fixtures page was expected")
    value = next((v for name, v in raw.headers.items() if name.lower() == "content-type"), None)
    if value is None:
        return
    media = value.split(";", 1)[0].strip().lower()
    if media and media not in _HTML_MEDIA_TYPES:
        raise changed_format(raw.source, "the content type is not HTML")


def parse_fixtures(
    raw: RawResponse,
    league_key: str,
    config: FlashscoreFixturesConfig = FLASHSCORE_FIXTURES_CONFIG,
) -> ParseResult[FixtureRecord]:
    """Parse a Flashscore fixtures page into fixture records, in page order. Pure.

    Raises `SourceFormatError` (or a subclass: see the module text) and never returns a partial
    result; raises `SourceEmptyResultError` for an HTTP 204 answer. Duplicate match ids and
    skipped entries are reported in the result (`warnings`, `skipped`). Bind the league with
    `functools.partial(parse_fixtures, league_key=...)` to get an A06b `Parser`.
    """
    _check_answer(raw)
    read = read_raw_fixture_entries(raw)
    config.league(league_key)
    records: list[FixtureRecord] = []
    first_position: dict[str, int] = {}
    warnings: list[str] = []
    for entry in read.entries:
        # Every entry is checked in full, so a broken copy of an id is an error, never dropped.
        record = _record(raw, entry, league_key, config)
        kept_at = first_position.get(record.match_id)
        if kept_at is not None:
            warnings.append(
                f"duplicate match id {_shown(record.match_id)}: kept the entry at position "
                f"{kept_at}, dropped the entry at position {entry.position}"
            )
            continue
        first_position[record.match_id] = entry.position
        records.append(record)
    return build_result(raw, records, skipped=read.skipped_markers, warnings=warnings)
