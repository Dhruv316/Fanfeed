"""365Scores fixtures parse function (A17a step 2): raw response -> A06b parse result.

`parse_scores365_fixtures` only ASSEMBLES existing pieces, as the Flashscore `parse_fixtures` does:
- the raw entries come from `read_games` (A17 step 3);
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

NOT HERE (A17c): empty answer and content-type checks, duplicate ids, truncation, kickoff sanity
warnings, the contract kit run.
"""

from typing import Final, Literal

from pydantic import ValidationError

from fanfeed.domain.common import same_name
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import ParseResult, build_result
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.scores365.games_reader import RawGameEntry, RawGameTeam, read_games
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


def parse_scores365_fixtures(
    raw: RawResponse, config: Scores365RequestConfig = SCORES365_REQUEST_CONFIG
) -> ParseResult[FixtureRecord]:
    """Parse a 365Scores day list into fixture records of the configured leagues. Pure.

    Records come in the order of the list. Games of other competitions are skipped and counted in
    `ParseResult.skipped` (together with the reader's non-game markers). Raises
    `SourceFormatError` (or a subclass: see the module text) and never returns a partial result.
    """
    read = read_games(raw)
    league_of = {league.competition_id: league.league_key for league in config.leagues}
    records: list[FixtureRecord] = []
    skipped = read.skipped_markers
    for entry in read.entries:
        if entry.competition_id is None:
            raise _error(entry.position, "fields", "the game has no competition id")
        competition_id = str(entry.competition_id)
        league_key = league_of.get(competition_id)
        if league_key is None:
            skipped += 1
            continue
        records.append(_record(raw, entry, league_key, competition_id))
    return build_result(raw, records, skipped=skipped)
