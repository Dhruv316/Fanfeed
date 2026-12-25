"""The cross-source match link decision (A18a step 1): a pure function, nothing else.

`decide_match_links` takes the 365Scores fixture records of ONE league, the alias matcher, our
candidate matches, the stored links of source scores365 and the settings, and says for every game
what should happen: `link`, `no_change`, `skip` or `conflict`. It writes nothing and reads no
database, file, network, clock or environment. It never changes its inputs. Docs/04: matches are
linked by league, team pair and kickoff window, and an unknown team is flagged, never guessed.
Stored links are never moved or removed: a `conflict` needs a person.

THE FLAG TABLE (codes, severity, action) is in `match_link_flags.py`.

THE RULES, for each game, in this order. The first rule that applies decides.
1. A team name that the matcher does not know (source scores365): `unknown_team`.
2. The game already has a stored link:
   - the linked match is not among the candidates: `link_disagrees`. A link that cannot be
     checked is never reported as agreeing. So the caller should pass every linked match of the
     batch among the candidates, whatever its kickoff;
   - its league, its ordered team pair or its kickoff (outside the window) does not fit the game:
     `link_disagrees`;
   - another game is also linked to that match: `match_already_linked`;
   - otherwise `no_change`.
3. No stored link. The candidates of the call's league with the same ORDERED team pair:
   - more than one inside the window: `ambiguous_candidates`, even if one of them is taken;
   - exactly one inside the window: `match_already_linked` if another game holds it, else `link`;
   - none inside the window, but the pair exists: `kickoff_outside_window`;
   - no such pair, and the reversed pair is inside the window: `sides_swapped`;
   - otherwise `no_candidate`.

THE WINDOW IS INCLUSIVE: a kickoff difference of exactly the configured minutes, before or after,
links. One second more does not.

ONE MATCH, ONE GAME. A `link` takes its match for the rest of the call, so a later game for the
same match gets `match_already_linked`. The games are decided in the order given.

The status of a candidate is carried but not used by any rule.

PROGRAMMING ERRORS raise `ValueError` before anything is decided: a game of another league or of
another source, the same game id twice, the same candidate id twice, or stored links that give one
game two different matches.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from types import MappingProxyType

from fanfeed.config.match_link import MatchLinkSettings
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.matching.alias_matcher import AliasMatcher, TeamMatch
from fanfeed.matching.match_link_flags import LinkAction, LinkFlag, LinkFlagCode
from fanfeed.sources.records import FixtureRecord


@dataclass(frozen=True, slots=True)
class LinkCandidate:
    """One of OUR matches, as far as linking needs it. `kickoff` is timezone-aware (UTC)."""

    match_id: str
    league_key: str
    home_team_id: str
    away_team_id: str
    kickoff: datetime
    status: MatchStatus

    def __post_init__(self) -> None:
        if not self.match_id.strip():
            raise ValueError("match_id must not be empty")
        if self.kickoff.tzinfo is None or self.kickoff.utcoffset() is None:
            raise ValueError("the kickoff of a candidate must be timezone-aware")


@dataclass(frozen=True, slots=True)
class LinkDecision:
    """What to do with one game.

    `match_id` is our match: the new one for `link`, the stored one for `no_change` and
    `link_disagrees`, the taken one for `match_already_linked`. It is None for every `skip`.
    `flag` is None for `link` and `no_change`.
    """

    game_id: str
    action: LinkAction
    match_id: str | None = None
    flag: LinkFlag | None = None


@dataclass(frozen=True, slots=True)
class LinkResult:
    """One decision per game, in the order of the games, and the counts.

    Both count maps hold EVERY action and every flag code, with 0 where there is none.
    """

    decisions: tuple[LinkDecision, ...]
    action_counts: Mapping[LinkAction, int]
    flag_counts: Mapping[LinkFlagCode, int]


def _flagged(game_id: str, flag: LinkFlag, match_id: str | None = None) -> LinkDecision:
    return LinkDecision(game_id, flag.action, match_id, flag)


def _check_games(games: Sequence[FixtureRecord], league_key: str) -> None:
    seen: set[str] = set()
    for position, game in enumerate(games):
        if game.source is not Source.SCORES365:
            raise ValueError(f"game at position {position} is not a scores365 record")
        if game.league_name != league_key:
            raise ValueError(f"game at position {position} is not of the league {league_key!r}")
        if game.match_id in seen:
            raise ValueError(f"game at position {position} repeats an earlier game id")
        seen.add(game.match_id)


def _stored_links(
    links_by_game: Mapping[str, str], links_by_match: Mapping[str, str]
) -> tuple[dict[str, str], dict[str, set[str]]]:
    """Both directions merged: game id -> match id, and match id -> the games that hold it.

    Each mapping may be partial (one is read by game ids, the other by match ids), so neither is
    trusted to be the whole inverse of the other. New dicts: the inputs are only read.
    """
    match_of: dict[str, str] = {}
    games_of: dict[str, set[str]] = {}
    pairs = [*links_by_game.items(), *((game, match) for match, game in links_by_match.items())]
    for game_id, match_id in pairs:
        if match_of.setdefault(game_id, match_id) != match_id:
            raise ValueError(f"the stored links give game {game_id!r} two different matches")
        games_of.setdefault(match_id, set()).add(game_id)
    return match_of, games_of


def decide_match_links(
    games: Sequence[FixtureRecord],
    *,
    league_key: str,
    matcher: AliasMatcher,
    candidates: Sequence[LinkCandidate],
    links_by_game: Mapping[str, str],
    links_by_match: Mapping[str, str],
    settings: MatchLinkSettings,
) -> LinkResult:
    """Decide every game. See the module text for the rules, their order and the errors.

    `links_by_game` maps a scores365 game id to our match id and `links_by_match` is the other
    direction, both for source scores365.
    """
    _check_games(games, league_key)
    by_id: dict[str, LinkCandidate] = {}
    by_pair: dict[tuple[str, str], list[LinkCandidate]] = {}
    for candidate in candidates:
        if candidate.match_id in by_id:
            raise ValueError(f"the candidate {candidate.match_id!r} is given twice")
        by_id[candidate.match_id] = candidate
        if candidate.league_key == league_key:
            pair = (candidate.home_team_id, candidate.away_team_id)
            by_pair.setdefault(pair, []).append(candidate)
    match_of, games_of = _stored_links(links_by_game, links_by_match)
    window = timedelta(minutes=settings.link_kickoff_window_minutes)

    decisions: list[LinkDecision] = []
    for game in games:
        game_id = game.match_id
        home = matcher.match(Source.SCORES365, game.home_team_name)
        away = matcher.match(Source.SCORES365, game.away_team_name)
        if not (isinstance(home, TeamMatch) and isinstance(away, TeamMatch)):
            names = tuple(
                result.raw_name for result in (home, away) if not isinstance(result, TeamMatch)
            )
            flag = LinkFlag(LinkFlagCode.UNKNOWN_TEAM, team_names=names)
            decisions.append(_flagged(game_id, flag))
            continue
        pair = (home.team_id, away.team_id)

        linked_id = match_of.get(game_id)
        if linked_id is not None:
            linked = by_id.get(linked_id)
            agrees = (
                linked is not None
                and linked.league_key == league_key
                and (linked.home_team_id, linked.away_team_id) == pair
                and abs(game.kickoff - linked.kickoff) <= window
            )
            if not agrees:
                flag = LinkFlag(LinkFlagCode.LINK_DISAGREES)
                decisions.append(_flagged(game_id, flag, linked_id))
            elif games_of[linked_id] != {game_id}:
                flag = LinkFlag(LinkFlagCode.MATCH_ALREADY_LINKED)
                decisions.append(_flagged(game_id, flag, linked_id))
            else:
                decisions.append(LinkDecision(game_id, LinkAction.NO_CHANGE, linked_id))
            continue

        same_pair = by_pair.get(pair, [])
        inside = [c for c in same_pair if abs(game.kickoff - c.kickoff) <= window]
        if len(inside) > 1:
            decisions.append(_flagged(game_id, LinkFlag(LinkFlagCode.AMBIGUOUS_CANDIDATES)))
        elif inside:
            match_id = inside[0].match_id
            if match_id in games_of:
                flag = LinkFlag(LinkFlagCode.MATCH_ALREADY_LINKED)
                decisions.append(_flagged(game_id, flag, match_id))
            else:
                games_of[match_id] = {game_id}
                decisions.append(LinkDecision(game_id, LinkAction.LINK, match_id))
        elif same_pair:
            smallest = min(abs(game.kickoff - c.kickoff) for c in same_pair)
            minutes = math.ceil(smallest / timedelta(minutes=1))
            flag = LinkFlag(LinkFlagCode.KICKOFF_OUTSIDE_WINDOW, minutes=minutes)
            decisions.append(_flagged(game_id, flag))
        elif any(
            abs(game.kickoff - c.kickoff) <= window for c in by_pair.get((pair[1], pair[0]), [])
        ):
            decisions.append(_flagged(game_id, LinkFlag(LinkFlagCode.SIDES_SWAPPED)))
        else:
            decisions.append(_flagged(game_id, LinkFlag(LinkFlagCode.NO_CANDIDATE)))

    action_counts = dict.fromkeys(LinkAction, 0)
    flag_counts = dict.fromkeys(LinkFlagCode, 0)
    for decision in decisions:
        action_counts[decision.action] += 1
        if decision.flag is not None:
            flag_counts[decision.flag.code] += 1
    return LinkResult(
        decisions=tuple(decisions),
        action_counts=MappingProxyType(action_counts),
        flag_counts=MappingProxyType(flag_counts),
    )
