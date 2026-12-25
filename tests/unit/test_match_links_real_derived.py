"""A18a step 2: derived edge cases on REAL 365Scores games. Offline.

The team names and kickoffs are real. The candidates, stored links, match ids, the second game id
and the unknown team name are MADE UP: each candidate is DERIVED from a real game by shifting,
reversing or repeating it. Every case runs on every distinct real game of the samples (statistics
answers excluded). The single-input behavior of each flag is covered by test_match_links.py; the
tests here name the step 1 test that covers the rest.
"""

import dataclasses
from collections.abc import Sequence
from datetime import timedelta

import pytest

from fanfeed.config.match_link import MatchLinkSettings
from fanfeed.domain.enums import Source
from fanfeed.matching.alias_matcher import AliasMatcher, TeamMatch
from fanfeed.matching.match_link_flags import LinkAction, LinkFlagCode
from fanfeed.matching.match_links import LinkCandidate, LinkDecision, decide_match_links
from fanfeed.sources.records import FixtureRecord
from tests.unit.match_link_real_helpers import MADE_UP_PREFIX, scores365_matcher
from tests.unit.test_match_links_real_overlap import _games

UNKNOWN_NAME = "Made Up Wanderers"


@pytest.fixture(scope="module")
def games() -> list[FixtureRecord]:
    return _games("all sample games")


@pytest.fixture(scope="module")
def matcher() -> AliasMatcher:
    return scores365_matcher()


def _candidate(
    matcher: AliasMatcher,
    game: FixtureRecord,
    minutes: int = 0,
    reverse: bool = False,
    suffix: str = "",
) -> LinkCandidate:
    """A MADE UP candidate derived from a real game."""
    home = matcher.match(Source.SCORES365, game.home_team_name)
    away = matcher.match(Source.SCORES365, game.away_team_name)
    assert isinstance(home, TeamMatch) and isinstance(away, TeamMatch)
    first, second = (away, home) if reverse else (home, away)
    return LinkCandidate(
        match_id=f"{MADE_UP_PREFIX}{game.match_id}{suffix}",
        league_key=game.league_name,
        home_team_id=first.team_id,
        away_team_id=second.team_id,
        kickoff=game.kickoff + timedelta(minutes=minutes),
        status=game.status,
    )


def _decide(
    matcher: AliasMatcher,
    games: Sequence[FixtureRecord],
    candidates: Sequence[LinkCandidate],
    links: dict[str, str] | None = None,
) -> tuple[LinkDecision, ...]:
    links = links or {}
    return decide_match_links(
        games,
        league_key=games[0].league_name,
        matcher=matcher,
        candidates=candidates,
        links_by_game=links,
        links_by_match={match_id: game_id for game_id, match_id in links.items()},
        settings=MatchLinkSettings(),
    ).decisions


def _outcome(decision: LinkDecision) -> tuple[LinkAction, LinkFlagCode | None, int | None]:
    flag = decision.flag
    return decision.action, flag.code if flag else None, flag.minutes if flag else None


LINK = (LinkAction.LINK, None, None)


def _outside(minutes: int) -> tuple[LinkAction, LinkFlagCode, int]:
    return LinkAction.SKIP, LinkFlagCode.KICKOFF_OUTSIDE_WINDOW, minutes


# Rest of the boundary: test_the_window_boundary_is_inclusive.
@pytest.mark.parametrize(
    ("minutes", "expected"),
    [
        (0, LINK),
        (89, LINK),
        (-89, LINK),
        (90, LINK),
        (-90, LINK),
        (91, _outside(91)),
        (-91, _outside(91)),
        (180, _outside(180)),
        (-180, _outside(180)),
        (1440, _outside(1440)),
        (-1440, _outside(1440)),
    ],
)
def test_derived_shifted_kickoff(
    games: list[FixtureRecord],
    matcher: AliasMatcher,
    minutes: int,
    expected: tuple[LinkAction, LinkFlagCode | None, int | None],
) -> None:
    for game in games:
        (decision,) = _decide(matcher, [game], [_candidate(matcher, game, minutes)])
        assert _outcome(decision) == expected, game.match_id


# Rest: test_sides_swapped_is_never_linked and test_no_candidate ("return leg").
@pytest.mark.parametrize(
    ("minutes", "code"),
    [(0, LinkFlagCode.SIDES_SWAPPED), (1440, LinkFlagCode.NO_CANDIDATE)],
)
def test_derived_reversed_sides(
    games: list[FixtureRecord], matcher: AliasMatcher, minutes: int, code: LinkFlagCode
) -> None:
    for game in games:
        candidate = _candidate(matcher, game, minutes, reverse=True)
        (decision,) = _decide(matcher, [game], [candidate])
        assert _outcome(decision) == (LinkAction.SKIP, code, None), game.match_id


# Rest: test_ambiguous_candidates and test_ambiguous_even_when_one_candidate_is_taken.
def test_derived_two_candidates_inside_the_window(
    games: list[FixtureRecord], matcher: AliasMatcher
) -> None:
    for game in games:
        candidates = [
            _candidate(matcher, game, -30, suffix="-a"),
            _candidate(matcher, game, 45, suffix="-b"),
        ]
        (decision,) = _decide(matcher, [game], candidates)
        assert _outcome(decision) == (LinkAction.SKIP, LinkFlagCode.AMBIGUOUS_CANDIDATES, None)
        assert decision.match_id is None


# The UNRESOLVED list of A18 is empty, so only a MADE UP name can be unknown.
# Rest: test_unknown_team_is_skipped_with_the_raw_name.
@pytest.mark.parametrize("side", ["home_team_name", "away_team_name"])
def test_derived_unknown_team_name(
    games: list[FixtureRecord], matcher: AliasMatcher, side: str
) -> None:
    for game in games:
        changed = game.model_copy(update={side: UNKNOWN_NAME})
        (decision,) = _decide(matcher, [changed], [_candidate(matcher, game)])
        assert _outcome(decision) == (LinkAction.SKIP, LinkFlagCode.UNKNOWN_TEAM, None)
        assert decision.flag is not None and decision.flag.team_names == (UNKNOWN_NAME,)
        dumped = str(dataclasses.asdict(decision))
        real_side = "away_team_name" if side == "home_team_name" else "home_team_name"
        assert getattr(game, real_side) not in dumped
        assert game.raw_status and game.raw_status not in dumped


# Rest: test_no_candidate. Here the candidates are those of every OTHER real game.
def test_derived_no_candidate_of_the_pair(
    games: list[FixtureRecord], matcher: AliasMatcher
) -> None:
    everything = [_candidate(matcher, game) for game in games]
    for position, game in enumerate(games):
        own = everything[position]
        others = [
            c
            for c in everything
            if {c.home_team_id, c.away_team_id} != {own.home_team_id, own.away_team_id}
        ]
        (decision,) = _decide(matcher, [game], others)
        assert _outcome(decision) == (LinkAction.SKIP, LinkFlagCode.NO_CANDIDATE, None)


# Rest: test_already_linked_and_agreeing_is_no_change, ..._disagreeing_is_a_conflict.
@pytest.mark.parametrize(
    ("minutes", "held", "action", "code"),
    [
        pytest.param(0, True, LinkAction.NO_CHANGE, None, id="still agrees"),
        pytest.param(
            180, True, LinkAction.CONFLICT, LinkFlagCode.LINK_DISAGREES, id="match moved 3 hours"
        ),
        pytest.param(
            0, False, LinkAction.CONFLICT, LinkFlagCode.LINK_DISAGREES, id="match not given"
        ),
    ],
)
def test_derived_stored_link(
    games: list[FixtureRecord],
    matcher: AliasMatcher,
    minutes: int,
    held: bool,
    action: LinkAction,
    code: LinkFlagCode | None,
) -> None:
    for game in games:
        candidate = _candidate(matcher, game, minutes)
        links = {game.match_id: candidate.match_id}
        (decision,) = _decide(matcher, [game], [candidate] if held else [], links)
        assert _outcome(decision) == (action, code, None), game.match_id
        assert decision.match_id == candidate.match_id


# Rest: test_a_candidate_linked_to_another_game_is_a_conflict.
def test_derived_second_game_id_for_a_linked_match(
    games: list[FixtureRecord], matcher: AliasMatcher
) -> None:
    for game in games:
        candidate = _candidate(matcher, game)
        second = game.model_copy(update={"match_id": MADE_UP_PREFIX + game.match_id})
        links = {game.match_id: candidate.match_id}
        (decision,) = _decide(matcher, [second], [candidate], links)
        expected = (LinkAction.CONFLICT, LinkFlagCode.MATCH_ALREADY_LINKED, None)
        assert _outcome(decision) == expected, game.match_id
        assert decision.match_id == candidate.match_id


# Rest: test_two_games_for_one_match_the_first_wins.
def test_derived_two_games_for_one_match_in_one_round(
    games: list[FixtureRecord], matcher: AliasMatcher
) -> None:
    for game in games:
        candidate = _candidate(matcher, game)
        second = game.model_copy(
            update={
                "match_id": MADE_UP_PREFIX + game.match_id,
                "kickoff": game.kickoff + timedelta(minutes=10),
            }
        )
        first, other = _decide(matcher, [game, second], [candidate])
        assert (_outcome(first), first.match_id) == (LINK, candidate.match_id)
        assert _outcome(other) == (LinkAction.CONFLICT, LinkFlagCode.MATCH_ALREADY_LINKED, None)
        assert other.match_id == candidate.match_id
