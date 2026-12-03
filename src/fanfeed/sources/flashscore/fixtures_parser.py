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

A07b PART 2 RULES (decided in docs/BUILD_LOG.md, "A07b part 2"):
6. MISSING REQUIRED FIELD. The required fields are the ones the A07a field mapping reads (observed
   in all 230 entries of the samples): `AA` (match id), `AD` (kickoff), `AB` (status), `AE` (home
   name), `AF` (away name), `PX` (home team id), `PY` (away team id). An entry that lacks one raises
   a `SourceFormatError` that names the entry position and the step or field: `FieldValueError`
   (AE, AF, PX, PY, a blank AA), `FixtureEntryError` step `status` (AB) or `kickoff` (AD). Never
   body text. A record without `AA` is not a fixture entry for the reader (it starts with `AA÷`),
   so it is counted in `ParseResult.skipped`, not raised: see the open question in the log.
   Not required (all other keys of `RawFixtureEntry`): the parser never reads them.
7. SANITY, KICKOFF. A kickoff more than 365 days before or after the response's `fetched_at`
   (never the clock; exactly 365 days is inside) adds one WARNING to `ParseResult.warnings` and
   the entry is kept: `kickoff far from fetch time: entry <position> is <days> days
   (rounded up) <before|after> fetched_at (limit 365 days)`. A06b defines no
   threshold and no flag-or-error choice, so one year and a warning were chosen (see the log). A
   warning, not an error, because a parser does not judge values (A11 does) and a real fixture
   list must not be lost for one odd date.
8. SANITY, TEAMS. The home team equal to the away team (same name ignoring case and outer spaces,
   or the same team id) raises `FixtureEntryError` step `record`, naming the position. The record
   model refused it before too (also step `record`, with an empty field list); this check comes
   first so the message is clear and the step stays the same as in A07a.
9. GARBAGE INPUT. Random bytes, the text `null`, `[]`, `{}`, deeply nested brackets and non-UTF-8
   bytes all end in `SourceFormatError` (the marker is not found, or the feed is not valid UTF-8).
   No guard against nesting or size is needed or added: the body is never parsed as JSON or any
   nested form, only searched and split, so there is no recursion and the work is linear.
   Size limits are part 4.
Order of the checks for each entry: fields, status, kickoff, teams (step `record`), record, then
the kickoff warning, then the duplicate test.

A07b PART 3 RULE (decided in docs/BUILD_LOG.md, "A07b part 3"):
10. TRUNCATION. A cut page must never come back as a complete result. Two parts, both raise the
    changed-format error (`SourceFormatError`), and the text holds no body, only what is missing:
    a) A cut INSIDE the `fixtures` feed. The reader already needs the closing backtick of the
       feed. The feed holds no backtick of its own (observed in both samples), so every cut
       inside the feed, in the middle of an entry, a string, a separator or right before the
       closing backtick, removes it and raises "the fixtures feed has no end". A cut before the
       feed raises "marker not found" or "does not start with its data". Fully detectable.
    b) A cut AFTER the feed. The feed is the fourth of four feeds and sits at about 53% to 69%
       of the page (EPL 53.3% to 68.6%, La Liga 53.2% to 67.1%); the page goes on for about a
       third of its length. A cut there leaves the whole feed readable. The only anchor that
       the sample shows is the end of the document: both pages end with `</html>` and a line
       break (that tag appears once in each file, after the feed). So: a body that opens an HTML
       document (`<html`, any case, followed by a space or `>`) must hold a closing `</html>`
       (any case) after the feed marker. Bytes after the closing tag are not judged (an earlier
       A07b part 2 test adds garbage around a real page). A body that never opens a document (a
       bare script fragment) has nothing to compare with and is not checked by this part.
       Cutting only the final line break is NOT detectable and is harmless (no content is lost).
    NO COUNT GUARD. The page declares `allEventsCount: N` after each feed, but it is the
    season total of that kind, not the length of the feed (EPL fixtures feed 110 entries,
    declared 266; La Liga 120, declared 240), so it cannot be compared for equality; as an upper
    bound it can never trip on a cut (a cut makes the number of entries smaller). So no
    plausibility guard is added. Not covered: a body cut by the network is the fetcher's job;
    a live page whose feed itself is shorter than the site holds is not detectable at all.
Order of the checks: empty answer, content type, reader structure (rule 10a), end of the page
(rule 10b), then entry by entry.
"""

import re
from datetime import timedelta
from typing import Final, Literal

from pydantic import ValidationError

from fanfeed.domain.common import same_name
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceEmptyResultError, SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.config import FLASHSCORE_FIXTURES_CONFIG, FlashscoreFixturesConfig
from fanfeed.sources.flashscore.fields import map_entry_fields
from fanfeed.sources.flashscore.fixtures_reader import (
    FEED_MARKER,
    RawFixtureEntry,
    read_raw_fixture_entries,
)
from fanfeed.sources.flashscore.kickoff import KickoffValueError, kickoff_to_utc
from fanfeed.sources.flashscore.status_mapping import map_raw_status
from fanfeed.sources.parsing import ParseResult, build_result, changed_format, is_empty_answer
from fanfeed.sources.records import FixtureRecord

EntryStep = Literal["status", "kickoff", "record"]

_SHOWN_CHARS: Final = 30
_HTML_MEDIA_TYPES: Final = frozenset({"text/html", "application/xhtml+xml"})
# ASSUMPTION (A06b has no threshold): a kickoff further than this from fetched_at is flagged.
MAX_KICKOFF_DISTANCE: Final = timedelta(days=365)
# Observed in both samples: the page opens with `<html lang=...>` and ends with `</html>` and a
# line break (the closing tag appears once, after the feed). Used only for rule 10b.
_HTML_OPEN: Final = re.compile(rb"<html[\s>]", re.IGNORECASE)
_HTML_CLOSE: Final = re.compile(rb"</html\s*>", re.IGNORECASE)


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
    if same_name(fields.home_team_name.strip(), fields.away_team_name.strip()) or (
        fields.home_source_team_id.strip() == fields.away_source_team_id.strip()
    ):
        raise _entry_error(entry, "record", "the home team and the away team are the same team")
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


def _kickoff_warning(record: FixtureRecord, position: int) -> str | None:
    """A warning line if the kickoff is more than a year from fetched_at, else None."""
    distance = record.kickoff - record.fetched_at
    if abs(distance) <= MAX_KICKOFF_DISTANCE:
        return None
    side = "after" if distance > timedelta(0) else "before"
    gap = abs(distance)
    days = gap.days + (1 if gap.seconds or gap.microseconds else 0)  # rounded up
    return (
        f"kickoff far from fetch time: entry {position} is {days} days {side} "
        f"fetched_at (limit {MAX_KICKOFF_DISTANCE.days} days)"
    )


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


def _check_page_end(raw: RawResponse) -> None:
    """Rule 10b: a page that opens `<html` needs a `</html>` after the feed. No body in the text."""
    body = raw.body
    if _HTML_OPEN.search(body) is None:
        return
    # The reader found the marker (it ran first), so `find` cannot be -1 here.
    if _HTML_CLOSE.search(body, body.find(FEED_MARKER)) is None:
        raise changed_format(raw.source, "the page is cut: no closing HTML tag after the feed")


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
    _check_page_end(raw)
    config.league(league_key)
    records: list[FixtureRecord] = []
    first_position: dict[str, int] = {}
    warnings: list[str] = []
    for entry in read.entries:
        # Every entry is checked in full, so a broken copy of an id is an error, never dropped.
        record = _record(raw, entry, league_key, config)
        far = _kickoff_warning(record, entry.position)
        if far is not None:
            warnings.append(far)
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
