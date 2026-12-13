"""365Scores raw games list reader (A17 step 3): the `games` list of a day list, as raw entries.

A pure function from the A06b `RawResponse` of a games list request to the raw game entries, in
source order. No I/O, no network, no clock, no logging. Nothing is mapped, converted or judged
here: every value is exactly as the sample has it (text stays text, `5.0` stays the float 5.0,
`-1.0` stays `-1.0`, a kickoff stays the text `2026-11-29T22:00:00+05:30`, a status stays its
code and its text). No status mapping, no time conversion, no minute parsing, no team or
league resolution, no trimming, no case change. Records, status and time conversion are A17a.
The format helpers (decoding, getters, the three top-level values) are in `answer_format.py`.

WHAT THE SAMPLES LOOK LIKE (observed in samples: `live_list_na_20261129-092659.json`, 58 games,
and `fixtures_na_20261211-103835.json`, 51 games, see docs/BUILD_LOG.md, "What the 365Scores
samples show"). Both are DAY lists (`/web/games/allscores/`) and have the SAME layout: one JSON
object whose first keys are `lastUpdateId`, `requestedUpdateId`, `ttl`, then `summary`, `sports`,
`countries`, `competitions`, `competitors` and `games`. `games` is a list of game objects, one per
game, in the order of ascending kickoff time (not grouped by competition):

    {"id": 4741992, "sportId": 1, "competitionId": 7, "seasonNum": 132, "stageNum": 1,
     "roundNum": 12, "roundName": "Round", "competitionDisplayName": "Premier League",
     "startTime": "2026-11-29T22:00:00+05:30", "statusGroup": 2, "statusText": "Scheduled", ...,
     "gameTime": -1.0, "gameTimeDisplay": "", "homeCompetitor": {"id": 104, "name": "Arsenal",
     "score": -1.0, ...}, "awayCompetitor": {...}, ...}

NO COMPETITION LIST: no sample lists the games of ONE competition (the standings samples hold only
one `nextMatch` per team, see "365Scores fallback fields: where they sit"). This reader is built
and tested on the two day lists only. Whether a competition list would have the same layout is
UNVERIFIED and is not guessed: if a sample of one shows another layout, it gets its own reader on
top of `answer_format.py`.

Every game of both samples is a JSON object with a whole-number `id`, so there are 0 non-game
markers in the samples. The counted rule (UNVERIFIED, a guess for items the samples do not hold):
an item of `games` that is not an object with a whole-number `id` is a skipped marker, counted and
nothing else.

WHAT THE READER DOES
- Decodes the body once, takes the top-level `games` list, walks it in file order. `position` is
  the index of the entry among the game entries (0, 1, 2...).
- Reads the keys listed in `RawGameEntry` and `RawGameTeam`. A key that is missing stays None
  (never 0, never an empty text, never a guess); so does a key with another type than the one
  observed (telling "missing" from "wrong type" and single broken entries is A17c). The samples
  have no `null` value in any game. Keys that are not listed (for example the many `has...`
  flags) are ignored.
- The home side is `homeCompetitor` and the away side `awayCompetitor`, as the sample names them.
  `isHomeAwayInverted` and `homeAwayTeamOrder` are kept raw (false and 0 in all 109 games), so
  that a later step can see a game where they would differ. They are NOT interpreted here.
- Returns the three top-level values (`AnswerHeader`) as the answer wrote them.

WHEN IT RAISES
`SourceFormatError` (through `changed_format`, so the text never holds the body or a piece of
it) only when the overall structure is not recognised: the body is not JSON text, the top level
is not an object, or it has no `games` list. An empty `games` list is understood and gives no
entries (UNVERIFIED: whether the site answers a day without games with `[]` or without the key;
until it is known, a missing key raises, so a renamed key never becomes a silent empty result).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import changed_format
from fanfeed.sources.scores365.answer_format import (
    AnswerHeader,
    decode_answer,
    flag_of,
    list_of,
    mapping_of,
    number_of,
    read_header,
    text_of,
    whole_number_of,
)

# Observed in samples: the key of the games list at the top level of both day lists.
GAMES_KEY: Final = "games"
HOME_KEY: Final = "homeCompetitor"
AWAY_KEY: Final = "awayCompetitor"


@dataclass(frozen=True, slots=True)
class RawGameTeam:
    """One of the two competitor objects of a game. Every value is exactly as in the sample.

    Where it sits: `games[].homeCompetitor` or `games[].awayCompetitor`. All "observed in
    samples". None means the key was not there (or had another type than the one observed).
    """

    # `id`: whole number (e.g. 104 Arsenal, 110 Manchester City). In every competitor.
    id: int | None
    # `name`: text (e.g. "Arsenal", "Manchester City"). In every competitor of both samples.
    name: str | None
    # `shortName`: text, in 11 to 16 of the competitors per list (e.g. "Man City").
    short_name: str | None
    # `longName`: text, in some competitors (e.g. "Manchester City FC").
    long_name: str | None
    # `symbolicName`: text, 3 or 4 letters (e.g. "MCI"), missing in a few competitors.
    symbolic_name: str | None
    # `score`: a float in every competitor (`5.0`; `-1.0` for a game not started or cancelled).
    score: int | float | None
    # `isWinner`: true or false in every competitor. Meaning for a draw: UNVERIFIED.
    is_winner: bool | None
    # `penaltyScore`: a float, only in the games decided on penalties (e.g. `3.0`).
    penalty_score: int | float | None
    # `redCards`: a whole number, only in some competitors (`1`, `0`).
    red_cards: int | None


@dataclass(frozen=True, slots=True)
class RawGameEntry:
    """One item of the top-level `games` list. Every value is exactly as in the sample.

    Where it sits: in the game object, under the key named in each comment. All "observed in
    samples" (the counts say in how many of the 109 games, 58 + 51, the key is there). None means
    the key was not there (or had another type than the one observed).
    """

    # Index among the game entries of the answer, in source order (0, 1, 2...). Not in the
    # sample: it is the place of the entry in the list.
    position: int
    # `id`: whole number, the 365Scores game id (e.g. 4741992). Always set (an item without a
    # whole-number `id` is a skipped marker).
    game_id: int
    # `competitionId`: whole number (7 Premier League, 11 LaLiga, 111 Bundesliga...). In all 109.
    # NOTE: other competitions are ALSO called "Premier League" in `competitionDisplayName`
    # (ids 42, 5799 and 7298 in the samples): the id is the key, not the name.
    competition_id: int | None
    # `competitionDisplayName`: text as the sample writes it (e.g. "LaLiga"). In all 109.
    competition_display_name: str | None
    # `seasonNum`: whole number (132 for competition 7). In 108 of 109.
    season_num: int | None
    # Round and stage markers. `roundNum`: whole number (12), in 89 of 109 (missing in cups).
    round_num: int | None
    # `roundName`: text, "Round" in all 109.
    round_name: str | None
    # `stageNum`: whole number (1), in 106 of 109. `stageName`: text such as "Quarter Finals",
    # in 24 of 109.
    stage_num: int | None
    stage_name: str | None
    # `groupNum`: whole number, in 38 of 109. `groupName`: text such as "QF4" or "West region",
    # only in 13 games of the 2026-12-07 list.
    group_num: int | None
    group_name: str | None
    # `legNum`: whole number, in 7 of 109 (two-legged ties). Meaning UNVERIFIED.
    leg_num: int | None
    # `startTime`: TEXT, ISO 8601 with an offset, always `+05:30` in the samples (the time zone
    # of the request), e.g. "2026-11-29T22:00:00+05:30". NOT converted here (A17a). In all 109.
    start_time: str | None
    # Status values. `statusGroup`: whole number, 2 Scheduled, 3 live or half time, 4 finished or
    # cancelled in the samples; what each means is UNVERIFIED and is NOT mapped here. In all 109.
    status_group: int | None
    # `statusText` ("Scheduled", "1st Half", "Halftime", "2nd Half", "Final", "Ended", "After
    # Penalties", "Cancelled") and `shortStatusText` ("Sched.", "HT", "Canc."...). The text
    # depends on `langId` (step 1). In all 109.
    status_text: str | None
    short_status_text: str | None
    # `gameTimeAndStatusDisplayType`: whole number (0, 1, 2 in the samples). Meaning UNVERIFIED.
    game_time_and_status_display_type: int | None
    # `gameTime`: a float (the minute, `19.0`; `-1.0` for a game not started). `gameTimeDisplay`:
    # text (`"70'"`, `""`). NOT parsed here (A17a). In all 109.
    game_time: int | float | None
    game_time_display: str | None
    # `justEnded`: true or false (false in all 109).
    just_ended: bool | None
    # `winner`: whole number, 0 in all 109 (unusable, UNVERIFIED). `winDescription`: text, only in
    # 8 games (e.g. "Independiente has won 1-3 after Penalties", "Merseyside derby").
    winner: int | None
    win_description: str | None
    # `lineupsStatus`: whole number (1, 2, 3) and `lineupsStatusText` ("Injury Report", "Probable
    # Lineups", "Lineups"), in 84 of 109. Kept for A17a/A17b; not used here.
    lineups_status: int | None
    lineups_status_text: str | None
    # `isHomeAwayInverted`: true or false (false in all 109). `homeAwayTeamOrder`: whole number
    # (0 in all 109). Meaning UNVERIFIED: kept so that a game where they differ is visible.
    is_home_away_inverted: bool | None
    home_away_team_order: int | None
    # `homeCompetitor` and `awayCompetitor`: None when the key is not an object.
    home: RawGameTeam | None
    away: RawGameTeam | None


@dataclass(frozen=True, slots=True)
class RawGames:
    """What the reader returns: the entries in source order, the top-level values, the markers."""

    entries: tuple[RawGameEntry, ...]
    # `lastUpdateId`, `requestedUpdateId` and `ttl` of the answer, as it wrote them.
    header: AnswerHeader
    # Items of `games` that are not game entries (see the module text). Observed: 0.
    skipped_markers: int


def _team(value: object) -> RawGameTeam | None:
    values = mapping_of(value)
    if values is None:
        return None
    return RawGameTeam(
        id=whole_number_of(values, "id"),
        name=text_of(values, "name"),
        short_name=text_of(values, "shortName"),
        long_name=text_of(values, "longName"),
        symbolic_name=text_of(values, "symbolicName"),
        score=number_of(values, "score"),
        is_winner=flag_of(values, "isWinner"),
        penalty_score=number_of(values, "penaltyScore"),
        red_cards=whole_number_of(values, "redCards"),
    )


def _entry(position: int, game_id: int, values: Mapping[str, object]) -> RawGameEntry:
    return RawGameEntry(
        position=position,
        game_id=game_id,
        competition_id=whole_number_of(values, "competitionId"),
        competition_display_name=text_of(values, "competitionDisplayName"),
        season_num=whole_number_of(values, "seasonNum"),
        round_num=whole_number_of(values, "roundNum"),
        round_name=text_of(values, "roundName"),
        stage_num=whole_number_of(values, "stageNum"),
        stage_name=text_of(values, "stageName"),
        group_num=whole_number_of(values, "groupNum"),
        group_name=text_of(values, "groupName"),
        leg_num=whole_number_of(values, "legNum"),
        start_time=text_of(values, "startTime"),
        status_group=whole_number_of(values, "statusGroup"),
        status_text=text_of(values, "statusText"),
        short_status_text=text_of(values, "shortStatusText"),
        game_time_and_status_display_type=whole_number_of(values, "gameTimeAndStatusDisplayType"),
        game_time=number_of(values, "gameTime"),
        game_time_display=text_of(values, "gameTimeDisplay"),
        just_ended=flag_of(values, "justEnded"),
        winner=whole_number_of(values, "winner"),
        win_description=text_of(values, "winDescription"),
        lineups_status=whole_number_of(values, "lineupsStatus"),
        lineups_status_text=text_of(values, "lineupsStatusText"),
        is_home_away_inverted=flag_of(values, "isHomeAwayInverted"),
        home_away_team_order=whole_number_of(values, "homeAwayTeamOrder"),
        home=_team(values.get(HOME_KEY)),
        away=_team(values.get(AWAY_KEY)),
    )


def read_games(raw: RawResponse) -> RawGames:
    """Read the raw game entries of a 365Scores day list. Pure: see the module text.

    Raises `SourceFormatError` only when the overall structure is not recognised.
    """
    return games_of(raw.source, decode_answer(raw))


def games_of(source: Source, top: Mapping[str, object]) -> RawGames:
    """The raw game entries of an answer that was already decoded (A17c step 1). Pure."""
    items = list_of(top.get(GAMES_KEY))
    if items is None:
        raise changed_format(source, "the answer has no games list")
    entries: list[RawGameEntry] = []
    skipped = 0
    for item in items:
        values = mapping_of(item)
        game_id = None if values is None else whole_number_of(values, "id")
        if values is None or game_id is None:
            skipped += 1
            continue
        entries.append(_entry(len(entries), game_id, values))
    return RawGames(entries=tuple(entries), header=read_header(top), skipped_markers=skipped)
