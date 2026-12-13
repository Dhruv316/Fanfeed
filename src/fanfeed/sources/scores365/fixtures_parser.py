"""365Scores fixtures parse function (A17a step 2): raw response -> A06b parse result.

`parse_scores365_fixtures` only ASSEMBLES existing pieces, as the Flashscore `parse_fixtures` does:
- the answer is opened and checked by `open_answer` (A17c step 1, `answer_checks.py`);
- the raw entries come from `games_of` (the A17 step 3 reader);
- the status comes from `map_raw_status` (A17a step 1);
- the kickoff comes from `start_time_to_utc` (A17a step 1);
- the league comes from the A17 configuration (`SCORES365_REQUEST_CONFIG.leagues`);
- the result is built with `build_result`, so source, fetched_at (from the raw response, never the
  clock) and the SHA-256 of the raw body follow the A06b contract.
Pure: no network, no clock, no file reads, no global state. Records keep the order of the list.
The function has its own name so that it does not clash with the Flashscore `parse_fixtures`.

WHICH GAMES. A day list holds the games of many competitions. The two configured leagues are
found by `competitionId` (observed in samples: 7 Premier League, 11 LaLiga; the NAME is not the
key, other competitions are also called "Premier League"). A game of any other competition is
SKIPPED and COUNTED in `ParseResult.skipped` BEFORE its status, kickoff or teams are looked at, so
an odd value in another league never breaks a day list. A game without a readable competition id
cannot be sorted, so it raises (it is never dropped silently).

THE RECORD FIELDS (observed in samples: both day lists, see docs/BUILD_LOG.md, "A17a step 2"):
- `match_id`: the game `id`, written as text (`4750769`).
- `league_name`: OUR league key (`premier-league`, `la-liga`), as the Flashscore parser does and as
  `normalize/fixtures.py` checks. `source_league_id`: the competition id as text (`7`, `11`).
- `kickoff`: `start_time_to_utc(startTime)`. Only day-list and game-data times may be used.
- `home_team_name` and `away_team_name`: `homeCompetitor.name`, `awayCompetitor.name`, as the
  source writes them (the record model strips outer spaces, which no sample has);
  `home_source_team_id` and `away_source_team_id`: the competitor `id` as text.
- `status` and `raw_status`: the step 1 mapping and its `group:text` audit text.
- `home_score`, `away_score`: the competitor `score` (a float such as `5.0`) as a whole number.
  `-1.0` is the source's mark for "no score" (observed in samples: every game not started and the
  one cancelled game): it becomes None, never 0. It is accepted ONLY for a game that is not
  started or cancelled; a finished, live or half-time game with `-1.0` raises. A score that is
  missing, not a number, not whole, or below -1 raises. A score on a game not started is kept as
  the source gives it (no sample has one).
- Not carried: the competition name, the round, the stage and the minute. `FixtureRecord` has no
  field for them, and the minute is the live state record (step 3).
`isHomeAwayInverted` and `homeAwayTeamOrder` are not interpreted (false and 0 in all samples).

UNKNOWN STATUS (owner decision). `FixtureRecord.status` is a required `MatchStatus` with no
"unknown" member and none is added. A game of a configured league whose (`statusGroup`,
`statusText`) pair is not in the table raises `Scores365FixtureError` (step `status`) naming the
entry position, never its content. The language (`langId`) is not looked at (owner decision).

FAILURES. Never a silently dropped game, never a partial result; all are `SourceFormatError`s:
- the reader's own error (structure not recognised) passes through unchanged;
- the kickoff conversion's own error (names the position, never the value) passes through;
- a missing field, an unknown status, a score problem or a record the model refuses become
  `Scores365FixtureError`, which names the entry position and the step.
Per game the order is: competition, (skip), fields, status, kickoff, scores, teams, record.
The first failing game stops the parse.

HARDENING (A17c step 1, docs/BUILD_LOG.md, "A17c step 1"). The mapping above is unchanged. In
the order the checks run:
1. THE ANSWER (`answer_checks.open_answer`): HTTP 204 raises `SourceEmptyResultError`; an empty
   body, a wrong content type, anything that is not a JSON object (every cut document), an update
   answer and an answer without a `games` list raise `SourceFormatError`.
2. NO GAME AT ALL. A `games` list that has items but not one game entry raises (never a silent
   empty result). `[]` stays a valid empty result (UNVERIFIED as what the site sends), and so
   does a list that holds no game of our competitions.
3. LOST ID. An item that the reader cannot count as a game (no whole-number `id`) but that looks
   like one (`homeCompetitor`, `awayCompetitor` or `startTime`) raises, naming its position, when
   its competition is ours or cannot be read. Other markers are counted in `skipped` as before.
4. A missing required field of a game of ours, and home equal to away, raise (rules above).
5. KICKOFF more than 365 days from the response's `fetched_at` (never the clock; exactly 365
   days is inside): the game is kept and one warning is added (the A07b rule).
6. A NOT-STARTED game with a score, or with a minute (`gameTime` other than -1, or a non-blank
   `gameTimeDisplay`): kept, one warning each. A FINISHED game with the no-score mark is not a
   warning: it raises, as since A17a (stricter; no rule of A17a is weakened).
7. DUPLICATE GAME ID among our games: the first is kept, each later one is dropped with a
   warning. A later copy is checked in full first, so a broken copy raises.
"""

import datetime as dt
from typing import Final, Literal

from pydantic import ValidationError

from fanfeed.domain.common import same_name
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import (
    Capability,
    ParseResult,
    build_result,
    changed_format,
    empty_result,
)
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.scores365.answer_checks import duplicate_warning, open_answer
from fanfeed.sources.scores365.answer_format import list_of, mapping_of, whole_number_of
from fanfeed.sources.scores365.games_reader import (
    AWAY_KEY,
    GAMES_KEY,
    HOME_KEY,
    RawGameEntry,
    RawGames,
    RawGameTeam,
    games_of,
)
from fanfeed.sources.scores365.kickoff import start_time_to_utc
from fanfeed.sources.scores365.request_config import (
    SCORES365_REQUEST_CONFIG,
    Scores365RequestConfig,
)
from fanfeed.sources.scores365.status_mapping import map_raw_status

EntryStep = Literal["fields", "status", "kickoff", "scores", "record"]

# Observed in samples: the score of a game that has no score (not started, cancelled).
NO_SCORE: Final = -1
_STATES_WITHOUT_SCORE: Final = frozenset({MatchStatus.NOT_STARTED, MatchStatus.CANCELLED})
# The A07b threshold (an assumption there too): a kickoff further from fetched_at is flagged.
MAX_KICKOFF_DISTANCE: Final = dt.timedelta(days=365)
# Observed in samples: `gameTime` of every game that has not started.
NO_MINUTE: Final = -1
# A skipped item with one of these keys is a game that lost its id, not a marker.
_GAME_LOOKING_KEYS: Final = (HOME_KEY, AWAY_KEY, "startTime")


class Scores365FixtureError(SourceFormatError, ValueError):
    """One game could not be turned into a record. `position` is the entry's position and `step`
    the step that failed. The text never holds the body or a value of the game."""

    def __init__(self, source: Source, message: str, position: int, step: EntryStep) -> None:
        super().__init__(source, message)
        # Passing every value keeps the error picklable and copyable.
        self.args = (source, message, position, step)
        self.position = position
        self.step: EntryStep = step


def _error(position: int, step: EntryStep, what: str) -> Scores365FixtureError:
    message = f"entry {position}, step {step}: {what}"
    return Scores365FixtureError(Source.SCORES365, message, position, step)


def _team_fields(
    team: RawGameTeam | None, side: str, position: int
) -> tuple[str, str, int | float | None]:
    """The name, the id (as text) and the raw score of one side. Raises (`fields`)."""
    if team is None:
        raise _error(position, "fields", f"the {side} team is missing")
    if team.name is None:
        raise _error(position, "fields", f"the {side} team has no name")
    if team.id is None:
        raise _error(position, "fields", f"the {side} team has no id")
    return team.name, str(team.id), team.score


def _score(value: int | float | None, status: MatchStatus, side: str, position: int) -> int | None:
    """One score as a whole number, or None for the source's "no score" mark. Pure."""
    if value is None:
        raise _error(position, "scores", f"the {side} score is missing or not a number")
    if isinstance(value, float) and not value.is_integer():  # also NaN and infinity
        raise _error(position, "scores", f"the {side} score is not a whole number")
    number = int(value)
    if number == NO_SCORE:
        if status in _STATES_WITHOUT_SCORE:
            return None
        raise _error(
            position, "scores", f"the {side} score has the no-score mark in a started game"
        )
    if number < 0:
        raise _error(position, "scores", f"the {side} score is below the no-score mark")
    return number


def _record(
    raw: RawResponse, entry: RawGameEntry, league_key: str, competition_id: str
) -> FixtureRecord:
    position = entry.position
    home_name, home_id, home_raw = _team_fields(entry.home, "home", position)
    away_name, away_id, away_raw = _team_fields(entry.away, "away", position)
    mapped = map_raw_status(entry.status_group, entry.status_text)
    if mapped.status is None:
        raise _error(
            position,
            "status",
            "the raw status is not in the status table, and a fixture record cannot hold "
            "an unknown status",
        )
    kickoff = start_time_to_utc(entry.start_time, position)
    home_score = _score(home_raw, mapped.status, "home", position)
    away_score = _score(away_raw, mapped.status, "away", position)
    if same_name(home_name.strip(), away_name.strip()) or home_id == away_id:
        raise _error(position, "record", "the home team and the away team are the same team")
    problem: str | None = None
    record: FixtureRecord | None = None
    try:
        record = FixtureRecord(
            source=raw.source,
            fetched_at=raw.fetched_at,
            match_id=str(entry.game_id),
            league_name=league_key,
            source_league_id=competition_id,
            kickoff=kickoff,
            home_team_name=home_name,
            home_source_team_id=home_id,
            away_team_name=away_name,
            away_source_team_id=away_id,
            status=mapped.status,
            raw_status=mapped.raw_status,
            home_score=home_score,
            away_score=away_score,
        )
    except ValidationError as refused:
        # Only the names of the fields that failed, never their values.
        names = ", ".join(
            sorted({".".join(str(part) for part in e["loc"]) for e in refused.errors()})
        )
        problem = f"the record was refused (fields: {names})"
    # Raised OUTSIDE the `except` block, so the validation error (which holds the values) is not
    # reachable as `__context__`.
    if record is None:
        raise _error(position, "record", problem or "the record was refused")
    return record


def _check_lost_games(raw: RawResponse, items: list[object], our_ids: frozenset[str]) -> None:
    """Rule 3: a game of ours that lost its id is never dropped silently."""
    position = 0  # the number of game entries before the item, as the reader counts them
    for item in items:
        values = mapping_of(item)
        if values is None:
            continue
        if whole_number_of(values, "id") is not None:
            position += 1
            continue
        if not any(key in values for key in _GAME_LOOKING_KEYS):
            continue
        competition = whole_number_of(values, "competitionId")
        if competition is None or str(competition) in our_ids:
            raise _error(position, "fields", "the game has no id")


def _warnings_of(record: FixtureRecord, entry: RawGameEntry) -> list[str]:
    """Rules 5 and 6: lines for a game that is kept but looks odd. Positions only."""
    found: list[str] = []
    distance = record.kickoff - record.fetched_at
    gap = abs(distance)
    if gap > MAX_KICKOFF_DISTANCE:
        side = "after" if distance > dt.timedelta(0) else "before"
        days = gap.days + (1 if gap.seconds or gap.microseconds else 0)  # rounded up
        found.append(
            f"kickoff far from fetch time: entry {entry.position} is {days} days {side} "
            f"fetched_at (limit {MAX_KICKOFF_DISTANCE.days} days)"
        )
    if record.status is MatchStatus.NOT_STARTED:
        if record.home_score is not None or record.away_score is not None:
            found.append(f"not-started game with a score: entry {entry.position}, kept")
        has_time = entry.game_time is not None and entry.game_time != NO_MINUTE
        if has_time or (entry.game_time_display or "").strip():
            found.append(f"not-started game with a minute: entry {entry.position}, kept")
    return found


def _read(raw: RawResponse, our_ids: frozenset[str]) -> RawGames | None:
    """The checked raw entries (rules 1 to 3), or None for a valid empty answer."""
    top = open_answer(raw, Capability.FIXTURES, "games")
    if top is None:
        return None
    read = games_of(raw.source, top)
    _check_lost_games(raw, list_of(top.get(GAMES_KEY)) or [], our_ids)
    if not read.entries and read.skipped_markers:
        raise changed_format(raw.source, "the games list holds no game entry")
    return read


def parse_scores365_fixtures(
    raw: RawResponse, config: Scores365RequestConfig = SCORES365_REQUEST_CONFIG
) -> ParseResult[FixtureRecord]:
    """Parse a 365Scores day list into fixture records of the configured leagues. Pure.

    Records come in the order of the list. Games of other competitions are skipped and counted in
    `ParseResult.skipped` (together with the reader's non-game markers); odd but readable games
    and dropped duplicates are named in `ParseResult.warnings`. Raises `SourceFormatError` (or a
    subclass: see the module text) or `SourceEmptyResultError` (HTTP 204) and never returns a
    partial result.
    """
    league_of = {league.competition_id: league.league_key for league in config.leagues}
    read = _read(raw, frozenset(league_of))
    if read is None:
        return empty_result(raw)
    records: list[FixtureRecord] = []
    warnings: list[str] = []
    first_position: dict[str, int] = {}
    skipped = read.skipped_markers
    for entry in read.entries:
        if entry.competition_id is None:
            raise _error(entry.position, "fields", "the game has no competition id")
        competition_id = str(entry.competition_id)
        league_key = league_of.get(competition_id)
        if league_key is None:
            skipped += 1
            continue
        record = _record(raw, entry, league_key, competition_id)
        warnings.extend(_warnings_of(record, entry))
        dropped = duplicate_warning(first_position, "match", record.match_id, entry.position)
        if dropped is not None:
            warnings.append(dropped)
            continue
        records.append(record)
    return build_result(raw, records, skipped=skipped, warnings=warnings)
