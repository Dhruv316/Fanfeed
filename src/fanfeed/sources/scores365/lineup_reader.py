"""365Scores raw lineup reader (A17 step 4, part 2a): the LINEUP entries of a game data answer.

A pure function from the A06b `RawResponse` of a game data request (`/web/game/?gameId=...`) to
the raw lineup entries (one per player), the raw team-level values and the three top-level
values. No I/O, no network, no clock, no logging. Nothing is mapped, converted or judged here:
every value is exactly as the sample has it (text stays text, `4.6` stays the float 4.6, a shirt
number stays the whole number it is). No position mapping, no team resolution, no trimming, no
case change. Records, position mapping and the link to our players are A17b and A18.

WHERE THE LINEUPS SIT (observed in samples: `match_detail_finished_20261211-103835.json`, the
FINISHED game 4750769, and `match_detail_live_20261129-164915.json`, the LIVE game 4741992; see
docs/BUILD_LOG.md, "365Scores fallback fields: where they sit"). They sit INSIDE the game data
that `read_game_detail` reads, under each competitor of `game`, and the layout is the SAME in
both samples (one layout, no branch). The sample `lineups_live_20261129-164927.json` is NOT a
lineup (season availability metrics): it is not read here.

    game.homeCompetitor.lineups = {"status": "Confirmed", "formation": "4-4-2",
        "hasFieldPositions": true, "members": [<lineup member>, ...], "statsCategory": [...], ...}
    game.awayCompetitor.lineups = { ... the same keys ... }

    <lineup member> = {"status": 1, "statusText": "Starting",
        "position": {"id": 1, "name": "Goalkeeper"},
        "formation": {"id": 1, "name": "Goalkeeper", "shortName": "Goalkeeper"},
        "yardFormation": {"line": 1, "fieldPosition": 1, "fieldLine": 0, "fieldSide": 50},
        "ranking": 4.6, "stats": [...], "competitorId": 0, "id": 325326, ...}

The team side is the competitor block that holds the lineup (`homeCompetitor` or
`awayCompetitor`). A lineup member holds NO name and NO shirt number: they sit in
`game.members[]` under the same `id` (`name`, `shortName`, `jerseyNumber`, `athleteId`). The
reader puts them next to the lineup member by an exact whole-number `id` match (first member
wins); this is a look-up of values, not a mapping. No match gives None.

STARTER OR BENCH MARKER. The marker is the lineup member's own `status` (a whole number) with
`statusText`: 1 "Starting", 2 "Substitute", 3 "Missing", 4 "Management". Both are kept as the
sample writes them. A player who is "Missing" (injured or doubtful) is a player and stays an
entry with status 3. No sample has another status value.

CAPTAIN, RATING. No captain field exists in either sample (UNVERIFIED for other games). The
rating is the member's `ranking` (a float, only on players who played).

WHAT THE READER DOES
- Decodes the body once (through `find_game`, shared with `read_game_detail`), reads the
  `homeCompetitor` block first and the `awayCompetitor` block second, and walks each
  `lineups.members` in file order. `position` is the index of the entry among all entries of the
  answer (0, 1, 2...), home entries first.
- A key that is missing stays None (never 0, never an empty text, never a guess); so does a key
  with another type than the one observed. Keys that are not listed (`stats`, `heatMap`,
  `hasStats`, `popularityRank`, `nationalId`, `createdAt`, `seasonStats`, `statsCategory`,
  `lineupInsightsUrl`, ...) are ignored: statistics are out of scope (D18).
- Returns the team-level values of each competitor that holds a `lineups` object (`status`,
  `formation`, `hasFieldPositions`) and the three top-level values as the answer wrote them.
- SKIPPED NON-PLAYER MARKERS, counted and nothing else. Observed in samples: the coach of each
  team, a member with `status` 4 "Management" and `position` id 0 "Management" (1 per team: 2 in
  each sample). UNVERIFIED guess for items the samples do not hold: an item of `members` that is
  not an object, or has no whole-number `id`, or has no whole-number `status`.

NOT OBSERVED IN SAMPLES: a game whose lineups are not published or only probable (a competitor
without a `lineups` object; a `lineups.status` other than "Confirmed"). The reader does nothing
special for it: a competitor without a `lineups` object gives no team values and no entries.

WHEN IT RAISES
`SourceFormatError` (through `changed_format`, so the text never holds the body or a piece of it)
only when the overall structure is not recognised: the body is not JSON text, the top level is
not an object, it has no `game` object with a whole-number `id`, or neither `homeCompetitor` nor
`awayCompetitor` is an object. Single broken entries, truncation and partial results are A17c.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal

from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import changed_format
from fanfeed.sources.scores365.answer_format import (
    AnswerHeader,
    flag_of,
    list_of,
    mapping_of,
    number_of,
    read_header,
    text_of,
    whole_number_of,
)
from fanfeed.sources.scores365.game_detail_reader import (
    AWAY_KEY,
    HOME_KEY,
    MEMBERS_KEY,
    find_game,
    member_names,
)

# Observed in samples: the keys under each competitor of `game`.
LINEUPS_KEY: Final = "lineups"
# Observed in samples: `status` 4 is "Management" (the coach of each team).
MANAGEMENT_STATUS: Final = 4

Side = Literal["home", "away"]


@dataclass(frozen=True, slots=True)
class RawLineupSubstitution:
    """`substitution` of a lineup member: on players who came on (5 and 4 in the finished sample).

    Observed in samples: `playerId` (whole number, the member id of the player replaced),
    `time` (a float, 73.0), `type` (1), `status` (8) and `eventOrder` (whole number, the `order`
    of the substitution event). Meaning of `type` and `status` UNVERIFIED. None means the key
    was missing. The live sample has none (no substitution yet).
    """

    player_id: int | None
    time: int | float | None
    type: int | None
    status: int | None
    event_order: int | None


@dataclass(frozen=True, slots=True)
class RawLineupInjury:
    """`injury` of a lineup member: only on "Missing" players (2 per team finished, 2 to 3 live).

    Observed in samples: `categoryId` (1 and 3), `reason` (text, e.g. "Knee injury"; missing in
    the live sample), `expectedReturn` (text, e.g. "Early January 2027", "Doubtful for the
    match"). The image keys are not read. Meaning of `categoryId` UNVERIFIED.
    """

    category_id: int | None
    reason: str | None
    expected_return: str | None


@dataclass(frozen=True, slots=True)
class RawYardFormation:
    """`yardFormation` of a lineup member: the place on the pitch. Observed in samples.

    `line` and `fieldPosition` are on every member that has the key (11 starters and the bench);
    `fieldLine` and `fieldSide` only on the 11 starters. Whole numbers. Meaning UNVERIFIED.
    """

    line: int | None
    field_position: int | None
    field_line: int | None
    field_side: int | None


@dataclass(frozen=True, slots=True)
class RawLineupTeam:
    """The team-level values of one competitor's `lineups` object. Observed in samples."""

    side: Side
    # `homeCompetitor.id` or `awayCompetitor.id`: the team id (134 and 146 finished, 104 and 110
    # live). The competitor block itself is the side marker.
    team_id: int | None
    # `lineups.status`: text, "Confirmed" in all four lineups of the samples.
    status: str | None
    # `lineups.formation`: text, e.g. "4-4-2", "4-2-3-1".
    formation: str | None
    # `lineups.hasFieldPositions`: true in all four lineups of the samples.
    has_field_positions: bool | None


@dataclass(frozen=True, slots=True)
class RawLineupEntry:
    """One lineup player. Every value is exactly as in the sample.

    Where it sits: in the lineup member under `game.<side>Competitor.lineups.members`, or, for
    the name, short name, shirt number and athlete id, in `game.members` under the same `id`.
    All "observed in samples" (the finished and the live game). None means the key was missing
    (or had another type than the one observed).
    """

    # Index among the entries of the answer, in source order (0, 1, 2...), home entries first.
    # Not in the sample: it is the place of the entry in the reading order.
    position: int
    # "home" for an entry under `homeCompetitor`, "away" for `awayCompetitor`.
    side: Side
    # The id of the competitor block that holds the entry (`homeCompetitor.id`, ...).
    team_id: int | None
    # Lineup member `id`: whole number, the member id (the same id as in `game.members`, and as
    # `playerId` and `extraPlayers` of the events).
    member_id: int
    # The lineup member's own `competitorId`: 0 on EVERY lineup member of both samples (players
    # and coaches), so it is NOT the team id; the team is the competitor block (`team_id`).
    member_competitor_id: int | None
    # From `game.members` (exact `id` match): `name` (text), `shortName` (text), `jerseyNumber`
    # (whole number, the shirt number) and `athleteId` (whole number).
    name: str | None
    short_name: str | None
    jersey_number: int | None
    athlete_id: int | None
    # The starter or bench marker: the lineup member's `status` (1 Starting, 2 Substitute,
    # 3 Missing) and its `statusText`. NOT mapped.
    status_id: int
    status_text: str | None
    # The member's `position` object: `position.id` (1 Goalkeeper, 2 Defender, 3 Midfielder,
    # 4 Attacker) and `position.name`. NOT mapped. (Named `player_position_*` here because
    # `position` above is the index.)
    player_position_id: int | None
    player_position_name: str | None
    # The member's own `formation` object, the detailed role: `formation.id` (e.g. 1),
    # `formation.name` (e.g. "Goalkeeper", "Centre Back") and `formation.shortName`. Missing on
    # a few bench or "Missing" players (1 to 2 per team in some lineups).
    formation_id: int | None
    formation_name: str | None
    formation_short_name: str | None
    # `yardFormation`, `ranking` (float, 4.6), `substitution`, `injury`: see their classes. The
    # rating is only on players who played (16 and 15 finished, 11 and 11 live).
    yard_formation: RawYardFormation | None
    ranking: int | float | None
    substitution: RawLineupSubstitution | None
    injury: RawLineupInjury | None


@dataclass(frozen=True, slots=True)
class RawLineups:
    """What the reader returns: the entries, the team values, the top-level values."""

    # `game.id` of the answer (4750769 finished, 4741992 live).
    game_id: int
    teams: tuple[RawLineupTeam, ...]
    entries: tuple[RawLineupEntry, ...]
    header: AnswerHeader
    # Items of `members` that are not players (see the module text). Observed: 2 in each sample.
    skipped_markers: int


def _substitution(value: object) -> RawLineupSubstitution | None:
    values = mapping_of(value)
    if values is None:
        return None
    return RawLineupSubstitution(
        player_id=whole_number_of(values, "playerId"),
        time=number_of(values, "time"),
        type=whole_number_of(values, "type"),
        status=whole_number_of(values, "status"),
        event_order=whole_number_of(values, "eventOrder"),
    )


def _injury(value: object) -> RawLineupInjury | None:
    values = mapping_of(value)
    if values is None:
        return None
    return RawLineupInjury(
        category_id=whole_number_of(values, "categoryId"),
        reason=text_of(values, "reason"),
        expected_return=text_of(values, "expectedReturn"),
    )


def _yard(value: object) -> RawYardFormation | None:
    values = mapping_of(value)
    if values is None:
        return None
    return RawYardFormation(
        line=whole_number_of(values, "line"),
        field_position=whole_number_of(values, "fieldPosition"),
        field_line=whole_number_of(values, "fieldLine"),
        field_side=whole_number_of(values, "fieldSide"),
    )


def _member_index(game: Mapping[str, object]) -> Mapping[int, Mapping[str, object]]:
    """The `game.members` objects by whole-number `id`, in the same way as `member_names`.

    Only a member with an `id` and a text `name` is listed and the first one wins, so the name
    found here is the name `member_names` gives.
    """
    index: dict[int, Mapping[str, object]] = {}
    names = member_names(game)
    for item in list_of(game.get(MEMBERS_KEY)) or []:
        values = mapping_of(item)
        if values is None:
            continue
        member_id = whole_number_of(values, "id")
        if member_id is not None and member_id in names and text_of(values, "name") is not None:
            index.setdefault(member_id, values)
    return index


def _player_keys(member: Mapping[str, object]) -> tuple[int, int] | None:
    """The `id` and the `status` of a lineup member that is a player, else None.

    A player is an object with a whole-number `id` and a whole-number `status` that is not 4
    ("Management", the coach).
    """
    member_id = whole_number_of(member, "id")
    status = whole_number_of(member, "status")
    if member_id is None or status is None or status == MANAGEMENT_STATUS:
        return None
    return member_id, status


def _entry(
    position: int,
    side: Side,
    team_id: int | None,
    member: Mapping[str, object],
    keys: tuple[int, int],
    index: Mapping[int, Mapping[str, object]],
    names: Mapping[int, str],
) -> RawLineupEntry:
    member_id, status_id = keys
    known = index.get(member_id)
    player_position = mapping_of(member.get("position"))
    role = mapping_of(member.get("formation"))
    return RawLineupEntry(
        position=position,
        side=side,
        team_id=team_id,
        member_id=member_id,
        member_competitor_id=whole_number_of(member, "competitorId"),
        name=names.get(member_id),
        short_name=None if known is None else text_of(known, "shortName"),
        jersey_number=None if known is None else whole_number_of(known, "jerseyNumber"),
        athlete_id=None if known is None else whole_number_of(known, "athleteId"),
        status_id=status_id,
        status_text=text_of(member, "statusText"),
        player_position_id=None
        if player_position is None
        else whole_number_of(player_position, "id"),
        player_position_name=None if player_position is None else text_of(player_position, "name"),
        formation_id=None if role is None else whole_number_of(role, "id"),
        formation_name=None if role is None else text_of(role, "name"),
        formation_short_name=None if role is None else text_of(role, "shortName"),
        yard_formation=_yard(member.get("yardFormation")),
        ranking=number_of(member, "ranking"),
        substitution=_substitution(member.get("substitution")),
        injury=_injury(member.get("injury")),
    )


def read_lineups(raw: RawResponse) -> RawLineups:
    """Read the raw lineup entries of a 365Scores game data answer. Pure: see the module.

    Raises `SourceFormatError` only when the overall structure is not recognised.
    """
    top, game = find_game(raw)
    blocks: tuple[tuple[Side, Mapping[str, object] | None], ...] = (
        ("home", mapping_of(game.get(HOME_KEY))),
        ("away", mapping_of(game.get(AWAY_KEY))),
    )
    if blocks[0][1] is None and blocks[1][1] is None:
        raise changed_format(raw.source, "the game has no competitor objects")
    game_id = whole_number_of(game, "id")
    if game_id is None:  # find_game checked it; this keeps the type exact for mypy
        raise changed_format(raw.source, "the game object has no whole-number id")
    index = _member_index(game)
    names = member_names(game)
    teams: list[RawLineupTeam] = []
    entries: list[RawLineupEntry] = []
    skipped = 0
    for side, block in blocks:
        lineups = None if block is None else mapping_of(block.get(LINEUPS_KEY))
        if block is None or lineups is None:
            continue  # not observed in samples: nothing special is done for it
        team_id = whole_number_of(block, "id")
        teams.append(
            RawLineupTeam(
                side=side,
                team_id=team_id,
                status=text_of(lineups, "status"),
                formation=text_of(lineups, "formation"),
                has_field_positions=flag_of(lineups, "hasFieldPositions"),
            )
        )
        for item in list_of(lineups.get(MEMBERS_KEY)) or []:
            member = mapping_of(item)
            keys = None if member is None else _player_keys(member)
            if member is None or keys is None:
                skipped += 1
                continue
            entries.append(_entry(len(entries), side, team_id, member, keys, index, names))
    return RawLineups(
        game_id=game_id,
        teams=tuple(teams),
        entries=tuple(entries),
        header=read_header(top),
        skipped_markers=skipped,
    )
