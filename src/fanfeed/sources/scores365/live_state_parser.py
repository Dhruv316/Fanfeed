"""365Scores live state parse function (A17a step 3): raw response -> A06b parse result.

`parse_scores365_live_state` ASSEMBLES existing pieces, as `parse_scores365_fixtures` does:
- the raw entries come from `read_game_detail` (one game) or `read_games` (many games);
- the status comes from `map_raw_status` (A17a step 1);
- the minute comes from `read_game_minute` (this step, `game_minute.py`);
- the league comes from the A17 configuration (`SCORES365_REQUEST_CONFIG.leagues`);
- the result is built with `build_result`, so source, fetched_at (from the raw response, never
  the clock) and the SHA-256 of the raw body follow the A06b contract.
Pure: no network, no clock, no file reads, no global state. Records keep the order of the list.
The function has its own name so that it does not clash with the Flashscore names.

TWO INPUT FORMS. The answer is a GAME DATA answer when its top level has a `game` object (one
game; the entry's position is 0), otherwise it is read as a GAMES LIST (`games`, many games). An
answer that is neither raises through the readers (no `game` object / no `games` list). Both
forms give the same fields per game (observed in samples, see docs/BUILD_LOG.md, "A17a step 3").

WHICH GAMES. As in `parse_scores365_fixtures`: the configured leagues are found by
`competitionId`; a game of any other competition is SKIPPED and COUNTED in `ParseResult.skipped`
BEFORE its status, minute or scores are looked at. A game without a competition id raises.

THE RECORD FIELDS (`LiveStateRecord`):
- `match_id`: the game `id` as text. `status` and `raw_status`: the step 1 mapping and its
  `group:text` audit text.
- `home_score`, `away_score`: the competitor `score` as a whole number. `-1.0` is the source's
  mark for "no score" (observed in samples: games not started and the cancelled game): it becomes
  None for a game that is not started or cancelled and is NEVER turned into 0. For any other
  status it raises. A score that is missing, not a number, not whole or below -1 raises.
- `minute`: ONLY for a game with the status `live` (`1st Half`, `2nd Half`): `read_game_minute`.
  The A06b record says the minute is None when the source gives none (not started, half time,
  finished), and so it is None for those and for a cancelled game, even though the source writes
  `45.0` at half time and `90.0` after full time (observed in samples). The clock of such a game
  is not read at all, so a strange value there cannot break the parse. `added_time` is what the
  minute function gives (None: no sample shows added time).

UNKNOWN STATUS (owner decision 1): a game of a configured league whose pair is not in the table
raises `Scores365LiveStateError` (step `status`) naming the position. No `MatchStatus` is added.
An unreadable minute of a LIVE game raises `Scores365MinuteError` naming the position (owner
decision 3). `langId` is not looked at (owner decision 2).

FAILURES. Never a silently dropped game and never a partial result; all are `SourceFormatError`s:
the readers' own errors and the minute error pass through; a missing field, an unknown status, a
score problem or a record the model refuses become `Scores365LiveStateError` (position and step,
never a value). Per game the order is: competition, (skip), fields, status, minute, scores,
record. The first failing game stops the parse.

NOT HERE (A17c): empty answer and content-type checks, duplicate ids, truncation, partial
results, the contract kit run.
"""

from typing import Literal

from pydantic import ValidationError

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import ParseResult, build_result
from fanfeed.sources.records import LiveStateRecord
from fanfeed.sources.scores365.answer_format import decode_answer, mapping_of
from fanfeed.sources.scores365.fixtures_parser import NO_SCORE
from fanfeed.sources.scores365.game_detail_reader import (
    GAME_KEY,
    RawGameDetailGame,
    read_game_detail,
)
from fanfeed.sources.scores365.game_minute import Scores365Minute, read_game_minute
from fanfeed.sources.scores365.games_reader import RawGameEntry, RawGameTeam, read_games
from fanfeed.sources.scores365.request_config import (
    SCORES365_REQUEST_CONFIG,
    Scores365RequestConfig,
)
from fanfeed.sources.scores365.status_mapping import map_raw_status

# Both raw forms carry the same fields under the same names (the readers keep them as the sample
# has them), so one function reads either.
RawGame = RawGameEntry | RawGameDetailGame
LiveStep = Literal["fields", "status", "scores", "record"]

# A game not started or cancelled may have no score; every other state must have one.
_STATES_WITHOUT_SCORE = frozenset({MatchStatus.NOT_STARTED, MatchStatus.CANCELLED})
# The position of the one game of a game data answer.
_ONLY_GAME_POSITION = 0


class Scores365LiveStateError(SourceFormatError, ValueError):
    """One game could not be turned into a live state record. `position` is the entry's position
    and `step` the step that failed. The text never holds the body or a value of the game."""

    def __init__(self, source: Source, message: str, position: int, step: LiveStep) -> None:
        super().__init__(source, message)
        # Passing every value keeps the error picklable and copyable.
        self.args = (source, message, position, step)
        self.position = position
        self.step: LiveStep = step


def _error(position: int, step: LiveStep, what: str) -> Scores365LiveStateError:
    message = f"entry {position}, step {step}: {what}"
    return Scores365LiveStateError(Source.SCORES365, message, position, step)


def _side_score(team: RawGameTeam | None, side: str, position: int) -> int | float | None:
    if team is None:
        raise _error(position, "fields", f"the {side} team is missing")
    return team.score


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


def _record(raw: RawResponse, entry: RawGame, position: int) -> LiveStateRecord:
    mapped = map_raw_status(entry.status_group, entry.status_text)
    if mapped.status is None:
        raise _error(position, "status", "the raw status is not in the status table")
    status = mapped.status
    home_raw = _side_score(entry.home, "home", position)
    away_raw = _side_score(entry.away, "away", position)
    clock: Scores365Minute | None = None
    if status is MatchStatus.LIVE:
        clock = read_game_minute(entry.game_time, entry.game_time_display, position)
    home_score = _score(home_raw, status, "home", position)
    away_score = _score(away_raw, status, "away", position)
    problem: str | None = None
    record: LiveStateRecord | None = None
    try:
        record = LiveStateRecord(
            source=raw.source,
            fetched_at=raw.fetched_at,
            match_id=str(entry.game_id),
            status=status,
            raw_status=mapped.raw_status,
            minute=None if clock is None else clock.minute,
            added_time=None if clock is None else clock.added_time,
            home_score=home_score,
            away_score=away_score,
        )
    except ValidationError as refused:
        # Only the names of the fields that failed, never their values.
        names = ", ".join(
            sorted({".".join(str(part) for part in e["loc"]) for e in refused.errors()})
        )
        # A check across several fields (for example one score only) has no field name.
        problem = f"the record was refused (fields: {names or 'a combination of fields'})"
    # Raised OUTSIDE the `except` block, so the validation error (which holds the values) is not
    # reachable as `__context__`.
    if record is None:
        raise _error(position, "record", problem or "the record was refused")
    return record


def parse_scores365_live_state(
    raw: RawResponse, config: Scores365RequestConfig = SCORES365_REQUEST_CONFIG
) -> ParseResult[LiveStateRecord]:
    """Parse a 365Scores game data answer or games list into live state records. Pure.

    Records come in the order of the list. Games of other competitions are skipped and counted in
    `ParseResult.skipped` (together with the reader's non-game markers of a games list). Raises
    `SourceFormatError` (or a subclass: see the module text) and never returns a partial result.
    The body is decoded twice (once to tell the two forms apart, once by the reader): the answers
    are at most about 90 kB in the samples.
    """
    top = decode_answer(raw)
    games: list[tuple[int, RawGame]]
    if mapping_of(top.get(GAME_KEY)) is not None:
        games = [(_ONLY_GAME_POSITION, read_game_detail(raw).game)]
        skipped = 0  # the detail reader's markers are events, not games
    else:
        read = read_games(raw)
        games = [(entry.position, entry) for entry in read.entries]
        skipped = read.skipped_markers
    league_of = {league.competition_id for league in config.leagues}
    records: list[LiveStateRecord] = []
    for position, game in games:
        if game.competition_id is None:
            raise _error(position, "fields", "the game has no competition id")
        if str(game.competition_id) not in league_of:
            skipped += 1
            continue
        records.append(_record(raw, game, position))
    return build_result(raw, records, skipped=skipped)
