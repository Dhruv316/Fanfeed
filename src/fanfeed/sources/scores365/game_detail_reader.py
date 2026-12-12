"""365Scores raw game detail reader (A17 step 4, part 1): the GAME entry and the EVENT entries.

A pure function from the A06b `RawResponse` of a game data request (`/web/game/?gameId=...`) to
the raw game entry and the raw event entries, in source order. No I/O, no network, no clock, no
logging. Nothing is mapped, converted or judged here: every value is exactly as the sample has it
(text stays text, `6.0` stays the float 6.0, `90` stays the whole number 90, a kickoff stays the
text `2026-12-07T01:30:00+05:30`). No status mapping, no minute parsing, no event type mapping, no
team resolution, no trimming, no case change. Records, status and time conversion are A17a;
events records are A17b. The format helpers (decoding, getters, the three top-level values) are in
`answer_format.py`, shared with the games list reader.

WHAT THE SAMPLES LOOK LIKE (observed in samples: `match_detail_finished_20261211-103835.json`,
the FINISHED game 4750769, 22 events, and `match_detail_live_20261129-164915.json`, the LIVE
game 4741992, 4 events; see docs/BUILD_LOG.md, "What the 365Scores samples show"). Both are ONE JSON
object with the same layout: the keys `lastUpdateId`, `requestedUpdateId`, `ttl`, then `game`,
`sports`, `countries`, `competitions`. `game` holds the game and, inside it, `events` (a list),
`members` (a list of the people named by the events and lineups), and under `homeCompetitor` and
`awayCompetitor` the `lineups` (NOT read here: the lineup reader is part 2).

    {"lastUpdateId":5855999689,"requestedUpdateId":-1,"ttl":300,"game":{"id":4750769,
     "competitionId":11,"statusId":3,"statusGroup":4,"statusText":"Ended","gameTime":90.0,
     "homeCompetitor":{"id":134,"name":"Atletico Madrid","score":5.0,...},"events":[
     {"competitorId":134,"statusId":6,"stageId":7,"order":1,"num":1,"gameTime":6.0,"addedTime":0,
      "gameTimeDisplay":"6'","playerId":64497047,"extraPlayers":[5533521],"isMajor":true,
      "eventType":{"id":1,"name":"Goal","subTypeId":1,"subTypeName":"Field Goal"}}, ...],...}}

PLAYER NAMES. An event holds only member ids (`playerId`, `extraPlayers`); the names are in
`game.members[]` (`id`, `name`, ...). The reader puts the member's `name` text next to each id,
found by an exact whole-number match on `id` (first member wins). No match gives None (a
`Goal Disallowed` event has no `playerId`; the live sample's `members` holds a made-up member
`{"competitorId": 104, "name": "Goal Disallowed"}` without `id`, which matches nothing).

WHAT THE READER DOES
- Decodes the body once, takes the top-level `game` object, reads the keys listed in
  `RawGameDetailGame`, then walks `game.events` in file order. `position` is the index of the
  entry among the event entries (0, 1, 2...). `order` is the number the sample itself gives.
- A key that is missing stays None (never 0, never an empty text, never a guess); so does a key
  with another type than the one observed. Telling "missing" from "wrong type" and single broken
  entries is A17c. Keys that are not listed (the many `has...` flags, `video`, `venue`, ...) are
  ignored. `game.stages` (the score per period) is not read: no part of this step asked for it.
- The home side is `homeCompetitor` and the away side `awayCompetitor`, as the sample names them.
  An event's team is its `competitorId`, kept as the id the sample has. It is NOT resolved to a
  side here.
- Returns the three top-level values (`AnswerHeader`) as the answer wrote them.
- Events that are not entries are counted and skipped. The counted rule (UNVERIFIED, a guess for
  items the samples do not hold; all 26 events of both samples are entries, so 0 markers): an item
  of `events` that is not an object with an `eventType` object that has a whole-number `id` is a
  skipped marker, counted and nothing else.

ROOM FOR THE LINEUPS (part 2): `RawGameDetail` is the result of THIS function only. The lineup
reader will be a separate function on the same `game` object, reusing `find_game` and
`member_names` below. No lineup code is here.

WHEN IT RAISES
`SourceFormatError` (through `changed_format`, so the text never holds the body or a piece of it)
only when the overall structure is not recognised: the body is not JSON text, the top level is
not an object, it has no `game` object, the game has no whole-number `id`, or it has no `events`
list. A missing `events` raises (UNVERIFIED: whether the site leaves `events` out for a game not
started; no such sample exists; until it is known, a renamed key never becomes a silent empty
result, as in `read_games`). An empty `events` list is understood and gives no entries.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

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
from fanfeed.sources.scores365.games_reader import RawGameTeam

# Observed in samples: the keys of the game object and of its lists at the top level.
GAME_KEY: Final = "game"
EVENTS_KEY: Final = "events"
MEMBERS_KEY: Final = "members"
HOME_KEY: Final = "homeCompetitor"
AWAY_KEY: Final = "awayCompetitor"


@dataclass(frozen=True, slots=True)
class RawPreciseGameTime:
    """`game.preciseGameTime`: the game clock as the sample writes it. Observed in samples.

    Finished sample: 90 minutes, 0 seconds, `autoProgress` false. Live sample: 18 minutes,
    46 seconds, `autoProgress` true. `clockDirection` is 1 in both (meaning UNVERIFIED).
    """

    minutes: int | None
    seconds: int | None
    auto_progress: bool | None
    clock_direction: int | None


@dataclass(frozen=True, slots=True)
class RawGameDetailGame:
    """The GAME entry: `game` of a game data answer. Every value is exactly as in the sample.

    Where it sits: in `game`, under the key named in each comment. All "observed in samples"
    (both game data samples have every key, unless the comment says otherwise). None means the
    key was not there (or had another type than the one observed).
    """

    # `id`: whole number, the 365Scores game id (4750769 finished, 4741992 live). Always set.
    game_id: int
    # `competitionId`: whole number (11 LaLiga, 7 Premier League). The id is the key.
    competition_id: int | None
    # `competitionDisplayName`: text. NOTE: here it is "Spain, LaLiga" and "England, Premier
    # League", while the day lists have "LaLiga" and "Premier League" for the same competitions.
    competition_display_name: str | None
    # Round and stage markers: `seasonNum` (99 and 132), `stageNum` (1), `roundNum` (15 and 12),
    # `roundName` ("Round"), all whole numbers or text. `stageName`, `groupNum` and `legNum` are
    # NOT in either game data sample, so they are not read (they exist in the day lists).
    season_num: int | None
    stage_num: int | None
    round_num: int | None
    round_name: str | None
    # `startTime`: TEXT, ISO 8601 with an offset, `+05:30` in both samples (the time zone of the
    # request), e.g. "2026-12-07T01:30:00+05:30". NOT converted here (A17a).
    start_time: str | None
    # Status values, NOT mapped here. `statusId`: whole number, 3 (finished game, "Ended") and 6
    # (live game, "1st Half"); other values are not in the samples. `statusGroup`: 4 and 3.
    # `statusText`: "Ended", "1st Half". `shortStatusText`: "Ended", "1st Half".
    # `gameTimeAndStatusDisplayType`: 1 and 2 (meaning UNVERIFIED). `justEnded`: false in both.
    status_id: int | None
    status_group: int | None
    status_text: str | None
    short_status_text: str | None
    game_time_and_status_display_type: int | None
    just_ended: bool | None
    # Minute values, NOT parsed here. `gameTime`: a float (`90.0`, `19.0`). `gameTimeDisplay`:
    # text (`""` finished, `"19'"` live). `preciseGameTime`: see `RawPreciseGameTime`.
    game_time: int | float | None
    game_time_display: str | None
    precise_game_time: RawPreciseGameTime | None
    # `isHomeAwayInverted`: true or false (false in both). Meaning UNVERIFIED: kept raw.
    is_home_away_inverted: bool | None
    # `homeCompetitor` and `awayCompetitor`: names, ids and raw scores (`score` is a float:
    # 5.0 and 6.0 finished, 0.0 and 0.0 live). None when the key is not an object. The keys not
    # in `RawGameTeam` (`penaltyScore`, `redCards`, `symbolicName`) are not in the game data
    # samples, so those fields stay None.
    home: RawGameTeam | None
    away: RawGameTeam | None


@dataclass(frozen=True, slots=True)
class RawGameEvent:
    """One item of `game.events`. Every value is exactly as in the sample.

    Where it sits: in the event object, under the key named in each comment. All "observed in
    samples" (counts: the 26 events of both samples, 22 finished and 4 live). None means the key
    was not there (or had another type than the one observed).
    """

    # Index among the event entries of the answer, in source order (0, 1, 2...). Not in the
    # sample: it is the place of the entry in the list.
    position: int
    # `order`: whole number, 1 to n over all events of the game (22 and 4 in the samples).
    order: int | None
    # `num`: whole number, a count inside the event kind and team (a substitution's is the same
    # as its `order`; goals and cards count per team). Meaning UNVERIFIED beyond the samples.
    num: int | None
    # The event type code: `eventType.id` (1 Goal, 2 Yellow Card, 11 Goal Disallowed, 1000
    # Substitution), `eventType.name`, `eventType.subTypeId` (1 Field Goal, 3 Penalty, 25 Var,
    # -1 none) and `eventType.subTypeName` (only in goals and the VAR event). NOT mapped here.
    event_type_id: int
    event_type_name: str | None
    event_sub_type_id: int | None
    event_sub_type_name: str | None
    # The team: `competitorId`, a team id (134 and 146 finished, 104 live), NOT a side marker and
    # not resolved to home or away here. In all 26 events.
    competitor_id: int | None
    # `statusId`: the game status when the event happened (6 and 8 in the finished sample, 6 in
    # the live one) and `stageId` (7, 9). Meaning UNVERIFIED beyond the samples.
    status_id: int | None
    stage_id: int | None
    # Minute values, NOT parsed here. `gameTime`: a float (`6.0`, `90.0`). `addedTime`: a whole
    # number (0 for most events, 5 and 9 for two events at 90.0). `gameTimeDisplay`: text such
    # as `"6'"`; it does NOT show the added time (`"90'"` for `addedTime` 5 and 9).
    # `gameTimeAndStatusDisplayType`: whole number (2 in all 26).
    game_time: int | float | None
    added_time: int | None
    game_time_display: str | None
    game_time_and_status_display_type: int | None
    # The player: `playerId` is a member id (whole number), `player_name` the `name` text of the
    # member with that `id` in `game.members`. `playerId` is missing in the `Goal Disallowed`
    # event (1 of 26), so both are None there.
    player_id: int | None
    player_name: str | None
    # `extraPlayers`: a list of member ids, in 19 of the 22 finished events (goals: the assisting
    # player first; substitutions: the player who goes off first, as found in step 1) and in none
    # of the live events. None when the key is missing (a penalty goal and yellow cards have no
    # such key). The names go with the ids, in the same order (None for an id with no member).
    extra_player_ids: tuple[int, ...] | None
    extra_player_names: tuple[str | None, ...] | None
    # `isMajor`: true or false (true for goals, false for substitutions and cards). In all 26.
    is_major: bool | None
    # `notInPlay`: true, only in 1 event (a card to the coach, live sample); missing elsewhere.
    not_in_play: bool | None


@dataclass(frozen=True, slots=True)
class RawGameDetail:
    """What the reader returns: the game, the events in source order, the top-level values."""

    game: RawGameDetailGame
    events: tuple[RawGameEvent, ...]
    # `lastUpdateId`, `requestedUpdateId` and `ttl` of the answer, as it wrote them (finished
    # sample: 5855999689, -1, 300; live sample: 5844034240, -1, 5).
    header: AnswerHeader
    # Items of `events` that are not event entries (see the module text). Observed: 0.
    skipped_markers: int


def find_game(raw: RawResponse) -> tuple[Mapping[str, object], Mapping[str, object]]:
    """Decode a game data answer: the top-level object and its `game` object.

    Raises `SourceFormatError` when the body is not JSON text, the top level is not an object, or
    it has no `game` object with a whole-number `id`. Shared with the lineup reader (part 2).
    """
    top = decode_answer(raw)
    game = mapping_of(top.get(GAME_KEY))
    if game is None:
        raise changed_format(raw.source, "the answer has no game object")
    if whole_number_of(game, "id") is None:
        raise changed_format(raw.source, "the game object has no whole-number id")
    return top, game


def member_names(game: Mapping[str, object]) -> Mapping[int, str]:
    """The `name` of each member of `game.members` that has a whole-number `id` and a text `name`.

    The first member with an id wins. Members without an `id` (the live sample's made-up
    "Goal Disallowed" member) are left out. Shared with the lineup reader (part 2).
    """
    names: dict[int, str] = {}
    for item in list_of(game.get(MEMBERS_KEY)) or []:
        values = mapping_of(item)
        if values is None:
            continue
        member_id = whole_number_of(values, "id")
        name = text_of(values, "name")
        if member_id is not None and name is not None:
            names.setdefault(member_id, name)
    return names


def _side(value: object) -> RawGameTeam | None:
    values = mapping_of(value)
    if values is None:
        return None
    # Observed in samples: `penaltyScore`, `redCards` and `symbolicName` are not in the game
    # data competitors (they are in some day list competitors), so they stay None here.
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


def _precise_time(value: object) -> RawPreciseGameTime | None:
    values = mapping_of(value)
    if values is None:
        return None
    return RawPreciseGameTime(
        minutes=whole_number_of(values, "minutes"),
        seconds=whole_number_of(values, "seconds"),
        auto_progress=flag_of(values, "autoProgress"),
        clock_direction=whole_number_of(values, "clockDirection"),
    )


def _game(game_id: int, values: Mapping[str, object]) -> RawGameDetailGame:
    return RawGameDetailGame(
        game_id=game_id,
        competition_id=whole_number_of(values, "competitionId"),
        competition_display_name=text_of(values, "competitionDisplayName"),
        season_num=whole_number_of(values, "seasonNum"),
        stage_num=whole_number_of(values, "stageNum"),
        round_num=whole_number_of(values, "roundNum"),
        round_name=text_of(values, "roundName"),
        start_time=text_of(values, "startTime"),
        status_id=whole_number_of(values, "statusId"),
        status_group=whole_number_of(values, "statusGroup"),
        status_text=text_of(values, "statusText"),
        short_status_text=text_of(values, "shortStatusText"),
        game_time_and_status_display_type=whole_number_of(values, "gameTimeAndStatusDisplayType"),
        just_ended=flag_of(values, "justEnded"),
        game_time=number_of(values, "gameTime"),
        game_time_display=text_of(values, "gameTimeDisplay"),
        precise_game_time=_precise_time(values.get("preciseGameTime")),
        is_home_away_inverted=flag_of(values, "isHomeAwayInverted"),
        home=_side(values.get(HOME_KEY)),
        away=_side(values.get(AWAY_KEY)),
    )


def _member_ids(value: object) -> tuple[int, ...] | None:
    """The list of whole numbers, or None when it is not a list of whole numbers."""
    items = list_of(value)
    if items is None:
        return None
    ids = tuple(item for item in items if isinstance(item, int) and not isinstance(item, bool))
    return ids if len(ids) == len(items) else None


def _event(
    position: int,
    type_id: int,
    event_type: Mapping[str, object],
    values: Mapping[str, object],
    names: Mapping[int, str],
) -> RawGameEvent:
    player_id = whole_number_of(values, "playerId")
    extra_ids = _member_ids(values.get("extraPlayers"))
    return RawGameEvent(
        position=position,
        order=whole_number_of(values, "order"),
        num=whole_number_of(values, "num"),
        event_type_id=type_id,
        event_type_name=text_of(event_type, "name"),
        event_sub_type_id=whole_number_of(event_type, "subTypeId"),
        event_sub_type_name=text_of(event_type, "subTypeName"),
        competitor_id=whole_number_of(values, "competitorId"),
        status_id=whole_number_of(values, "statusId"),
        stage_id=whole_number_of(values, "stageId"),
        game_time=number_of(values, "gameTime"),
        added_time=whole_number_of(values, "addedTime"),
        game_time_display=text_of(values, "gameTimeDisplay"),
        game_time_and_status_display_type=whole_number_of(values, "gameTimeAndStatusDisplayType"),
        player_id=player_id,
        player_name=None if player_id is None else names.get(player_id),
        extra_player_ids=extra_ids,
        extra_player_names=None if extra_ids is None else tuple(names.get(i) for i in extra_ids),
        is_major=flag_of(values, "isMajor"),
        not_in_play=flag_of(values, "notInPlay"),
    )


def read_game_detail(raw: RawResponse) -> RawGameDetail:
    """Read the raw game and event entries of a 365Scores game data answer. Pure: see the module.

    Raises `SourceFormatError` only when the overall structure is not recognised.
    """
    top, game = find_game(raw)
    items = list_of(game.get(EVENTS_KEY))
    if items is None:
        raise changed_format(raw.source, "the game has no events list")
    names = member_names(game)
    events: list[RawGameEvent] = []
    skipped = 0
    for item in items:
        values = mapping_of(item)
        event_type = None if values is None else mapping_of(values.get("eventType"))
        type_id = None if event_type is None else whole_number_of(event_type, "id")
        if values is None or event_type is None or type_id is None:
            skipped += 1
            continue
        events.append(_event(len(events), type_id, event_type, values, names))
    game_id = whole_number_of(game, "id")
    if game_id is None:  # find_game checked it; this keeps the type exact for mypy
        raise changed_format(raw.source, "the game object has no whole-number id")
    return RawGameDetail(
        game=_game(game_id, game),
        events=tuple(events),
        header=read_header(top),
        skipped_markers=skipped,
    )
