"""Hardening checks of the Flashscore day feed for `parse_live_states` (A10b step 1).

Pure: no I/O, no clock, no logging. No message holds body text, a header value or a team name.
The rules and their evidence are in docs/BUILD_LOG.md, "A10b step 1".

`check_day_feed` judges the whole answer before any entry is mapped:
- the content type is in `DAY_FEED_ACCEPTED_CONTENT_TYPES` (UNVERIFIED) or absent;
- the first record is `SA÷1` (both real feeds; the reading "1 = football" is UNVERIFIED);
- END MARKER: the body ends with `~` and its last record is `A1÷...¬` (both real feeds);
- every record is a match, a header or a known marker, and no two records are glued;
- every tournament header has `ZE` and `ZC`, so our leagues cannot be skipped by accident.

`entry_warnings` flags a readable but odd match. It never changes a record.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Final

from fanfeed.domain.common import same_name
from fanfeed.domain.enums import MatchStatus
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.day_feed_reader import (
    MATCH_FIRST_FIELD,
    TOURNAMENT_FIRST_FIELD,
    RawDayFeedMatch,
)
from fanfeed.sources.flashscore.live_kickoff import day_feed_kickoff_to_utc
from fanfeed.sources.flashscore.live_status_config import DAY_FEED_ACCEPTED_CONTENT_TYPES
from fanfeed.sources.flashscore.text_feed import decode_feed_text, field_pairs, iter_records
from fanfeed.sources.parsing import changed_format
from fanfeed.sources.records import LiveStateRecord

# Observed in samples: the first record and the start of the last record of both day feeds.
FIRST_RECORD: Final = "SA÷1¬"
LAST_RECORD_START: Final = "A1÷"
RECORD_END: Final = "¬~"

# Real day feeds: at most 14 goals for a side. Same bound as the other parsers.
MAX_GOALS_PER_SIDE: Final = 25
# A match cannot still be unstarted this long after its kickoff without something being wrong.
MAX_START_DELAY: Final = timedelta(hours=3)
# Same bound as the fixtures parser.
MAX_KICKOFF_DISTANCE: Final = timedelta(days=365)

# Observed in samples: the only records that are neither a match nor a tournament header.
_MARKER_STARTS: Final = ("SA÷", "QA÷", LAST_RECORD_START)
_GLUED: Final = ("¬" + MATCH_FIRST_FIELD, "¬" + TOURNAMENT_FIRST_FIELD)


def _check_content_type(raw: RawResponse, accepted: Sequence[str]) -> None:
    value = next((v for name, v in raw.headers.items() if name.lower() == "content-type"), None)
    if value is None:
        return
    media = value.split(";", 1)[0].strip().lower()
    if media and media not in accepted:
        raise changed_format(raw.source, "the content type is not plain text")


def _record_problem(record: str, matches: int, sections: int) -> str | None:
    """What is wrong with the structure of one record, or None."""
    if record.startswith((MATCH_FIRST_FIELD, TOURNAMENT_FIRST_FIELD)):
        is_match = record.startswith(MATCH_FIRST_FIELD)
        where = f"entry {matches}" if is_match else f"section {sections}"
        if any(start in record for start in _GLUED):
            return f"{where} runs into the next record"
        if not is_match:
            values = dict(field_pairs(record))
            if not values.get("ZE") or not values.get("ZC"):
                return f"{where} has no tournament or stage id"
        return None
    # A match or header that lost its first field ends here, never silently skipped.
    if record.startswith(_MARKER_STARTS):
        return None
    return f"unknown record after {matches} matches: a match id or section name may be lost"


def check_day_feed(raw: RawResponse, accepted_content_types: Sequence[str] | None = None) -> None:
    """Raise `SourceFormatError` unless the answer is a complete, intact day feed.

    `accepted_content_types` is None for the configured default (`DAY_FEED_ACCEPTED_CONTENT_TYPES`,
    read at call time).
    """
    accepted = (
        DAY_FEED_ACCEPTED_CONTENT_TYPES
        if accepted_content_types is None
        else accepted_content_types
    )
    _check_content_type(raw, accepted)
    text = decode_feed_text(raw.source, raw.body, "the day feed")
    if not text.startswith(FIRST_RECORD):
        raise changed_format(raw.source, "the answer does not start as a football day feed")
    if not text.endswith(RECORD_END):
        raise changed_format(raw.source, "the day feed is cut off")
    matches = 0
    sections = 0
    last = ""
    for record in iter_records(text):
        problem = _record_problem(record, matches, sections)
        if problem is not None:
            raise changed_format(raw.source, problem)
        matches += record.startswith(MATCH_FIRST_FIELD)
        sections += record.startswith(TOURNAMENT_FIRST_FIELD)
        last = record
    if not last.startswith(LAST_RECORD_START):
        raise changed_format(raw.source, "the day feed has no end record")


def _kickoff_warning(
    entry: RawDayFeedMatch, status: MatchStatus, fetched_at: datetime
) -> str | None:
    # The record has no kickoff field, so a missing `AD` loses nothing and is not flagged.
    if entry.ad is None:
        return None
    try:
        kickoff = day_feed_kickoff_to_utc(entry.ad, entry.position)
    except SourceFormatError:
        return f"kickoff not readable: entry {entry.position}, not checked"
    if abs(kickoff - fetched_at) > MAX_KICKOFF_DISTANCE:
        return f"kickoff more than a year from fetch time: entry {entry.position}, kept"
    if status is MatchStatus.NOT_STARTED and fetched_at - kickoff > MAX_START_DELAY:
        return f"not-started match long after its kickoff: entry {entry.position}, kept"
    return None


def entry_warnings(entry: RawDayFeedMatch, record: LiveStateRecord) -> list[str]:
    """Warning lines (positions only) for a match that is kept but looks odd. Pure.

    No minute check exists: this parser never builds a minute.
    """
    found: list[str] = []
    scores = (record.home_score, record.away_score)
    if any(score is not None and score > MAX_GOALS_PER_SIDE for score in scores):
        found.append(f"implausible score at position {entry.position}, kept")
    if entry.ae and entry.af and same_name(entry.ae.strip(), entry.af.strip()):
        found.append(f"home and away are the same team: entry {entry.position}, kept")
    kickoff = _kickoff_warning(entry, record.status, record.fetched_at)
    if kickoff is not None:
        found.append(kickoff)
    return found
