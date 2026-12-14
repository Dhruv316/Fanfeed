"""Flashscore live state parse function (A10a step 2): raw day feed -> A06b parse result.

`parse_live_states` ASSEMBLES existing pieces and adds no mapping of its own:
- the raw entries come from `read_raw_day_feed` (A10 reader);
- our leagues are chosen by `select_matches_for_league` (ids, never the section name);
- the status comes from `map_live_status` (A10a step 1);
- the scores come from `goals_from_raw_scores` (A10a step 1);
- the result is built with `build_result`, so source, fetched_at (from the raw response, never
  the clock) and the SHA-256 of the raw body follow the A06b contract.
Pure: no network, no clock, no file reads, no global state. Records keep the order of the feed.

THE MINUTE IS NOT BUILT. The day feed has no minute field, and the rule that would derive one
was not established (docs/BUILD_LOG.md, "A10a step 1"). So `minute` and `added_time` are None
for EVERY record, live ones included, and the stage start time of an entry is not read.
The kickoff is not read either: `LiveStateRecord` has no field for it.

WHICH MATCHES. Every match of the asked leagues, whatever its state. A match of any other
section is SKIPPED and COUNTED in `ParseResult.skipped` before its status or score is looked at.
The reader's non-match markers are not counted, so records + skipped = matches of the feed.

SCORES. A not-started match has none; if the feed gives one anyway it is left out and named in
`ParseResult.warnings`. A live, half-time or finished match must have one. Other states keep
what the feed gives (both or neither).

UNKNOWN STATUS. `LiveStateRecord.status` is a required `MatchStatus` with no "unknown" member,
so a match of an asked league whose code is not in the table (including `46`, Break Time)
raises, as the Flashscore fixtures parser does.

FAILURES. Never a silently dropped match and never a partial result. All are
`SourceFormatError`s naming the entry position, never a value or the body. HTTP 204 gives a
valid empty result (A06b: live state).

NOT HERE (A10b): duplicate ids, truncation, a section header or match record that lost its
identifying field, content-type checks and the contract kit run.
"""

from collections.abc import Sequence
from typing import Final, Literal

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.config import (
    FLASHSCORE_FIXTURES_CONFIG,
    LA_LIGA_KEY,
    PREMIER_LEAGUE_KEY,
    FlashscoreFixturesConfig,
)
from fanfeed.sources.flashscore.day_feed_reader import (
    RawDayFeedMatch,
    read_raw_day_feed,
    select_matches_for_league,
)
from fanfeed.sources.flashscore.live_scores import Goals, goals_from_raw_scores
from fanfeed.sources.flashscore.live_status_mapping import map_live_status
from fanfeed.sources.parsing import ParseResult, build_result, empty_result
from fanfeed.sources.records import LiveStateRecord

LiveStep = Literal["fields", "status", "scores"]

DEFAULT_LEAGUE_KEYS: Final = (PREMIER_LEAGUE_KEY, LA_LIGA_KEY)

# A match in one of these states has been played, at least in part, so it must have a score.
_STATES_WITH_SCORE: Final = frozenset(
    {MatchStatus.LIVE, MatchStatus.HALF_TIME, MatchStatus.FINISHED}
)


class FlashscoreLiveStateError(SourceFormatError, ValueError):
    """One match could not be turned into a live state record. `position` is the entry's position
    among the matches of the feed and `step` the step that failed. No body text."""

    def __init__(self, source: Source, message: str, position: int, step: LiveStep) -> None:
        super().__init__(source, message)
        # Passing every value keeps the error picklable and copyable.
        self.args = (source, message, position, step)
        self.position = position
        self.step: LiveStep = step


def _error(position: int, step: LiveStep, what: str) -> FlashscoreLiveStateError:
    message = f"entry {position}, step {step}: {what}"
    return FlashscoreLiveStateError(Source.FLASHSCORE, message, position, step)


def _record(raw: RawResponse, entry: RawDayFeedMatch) -> LiveStateRecord:
    match_id = entry.aa
    # The record model trims text; an id is never altered, so a blank or padded one raises.
    if not match_id or match_id != match_id.strip():
        raise _error(entry.position, "fields", "the match id is missing or not usable")
    mapped = map_live_status(entry.ac)
    if mapped.status is None:
        raise _error(
            entry.position,
            "status",
            "the status is missing or not in the status table, and a live state record "
            "cannot hold an unknown status",
        )
    goals = Goals(home=None, away=None)
    if mapped.status is not MatchStatus.NOT_STARTED:
        goals = goals_from_raw_scores(entry.ag, entry.ah, entry.position)
        if goals.home is None and mapped.status in _STATES_WITH_SCORE:
            raise _error(entry.position, "scores", "a started match has no score")
    return LiveStateRecord(
        source=raw.source,
        fetched_at=raw.fetched_at,
        match_id=match_id,
        status=mapped.status,
        raw_status=mapped.raw_status,
        minute=None,
        added_time=None,
        home_score=goals.home,
        away_score=goals.away,
    )


def parse_live_states(
    raw: RawResponse,
    league_keys: Sequence[str] = DEFAULT_LEAGUE_KEYS,
    config: FlashscoreFixturesConfig = FLASHSCORE_FIXTURES_CONFIG,
) -> ParseResult[LiveStateRecord]:
    """Parse a Flashscore day feed into live state records of the asked leagues. Pure.

    Raises `UnknownLeagueError` for a league key that is not configured and `ValueError` for an
    empty list of keys (both wiring mistakes). Raises `SourceFormatError` (or a subclass: see
    the module text) and never returns a partial result.
    """
    if not league_keys:
        raise ValueError("at least one league key is needed")
    leagues = [config.league(key) for key in league_keys]
    if raw.status == 204:
        return empty_result(raw)
    feed = read_raw_day_feed(raw)
    wanted = {
        match.position
        for league in leagues
        for match in select_matches_for_league(feed.matches, league)
    }
    records: list[LiveStateRecord] = []
    warnings: list[str] = []
    for entry in feed.matches:
        if entry.position not in wanted:
            continue
        record = _record(raw, entry)
        has_score = entry.ag is not None or entry.ah is not None
        if record.status is MatchStatus.NOT_STARTED and has_score:
            warnings.append(
                f"not-started match with a score: entry {entry.position}, score left out"
            )
        records.append(record)
    skipped = len(feed.matches) - len(wanted)
    return build_result(raw, records, skipped=skipped, warnings=warnings)
