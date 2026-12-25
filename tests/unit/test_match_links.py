"""The pure cross-source link decision (A18a step 1). ALL input data here is MADE UP.

Team names are real-shaped, but the ids, kickoffs, games and matches are invented. The overlap
tests on the real samples are A18a step 2.
"""

import copy
import hashlib
import json
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import overload

import pytest

from fanfeed.config.match_link import MatchLinkSettings
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.matching.alias_matcher import AliasMatcher, AliasRow
from fanfeed.matching.match_link_flags import (
    LINK_FLAG_RULES,
    LinkAction,
    LinkFlagCode,
    LinkFlagSeverity,
)
from fanfeed.matching.match_links import (
    LinkCandidate,
    LinkDecision,
    LinkResult,
    decide_match_links,
)
from fanfeed.sources.records import FixtureRecord

LEAGUE = "premier-league"
KICKOFF = datetime(2027, 1, 9, 15, 0, tzinfo=UTC)
TEAMS = {"Arsenal": "T-ARS", "Chelsea": "T-CHE", "Everton": "T-EVE", "Fulham": "T-FUL"}
MATCHER = AliasMatcher(AliasRow(Source.SCORES365, name, team_id) for name, team_id in TEAMS.items())
NO_LINKS: Mapping[str, str] = {}


def game(
    game_id: str = "9001",
    home: str = "Arsenal",
    away: str = "Chelsea",
    minutes: float = 0,
    league: str = LEAGUE,
    source: Source = Source.SCORES365,
) -> FixtureRecord:
    return FixtureRecord(
        source=source,
        fetched_at=KICKOFF,
        match_id=game_id,
        league_name=league,
        kickoff=KICKOFF + timedelta(minutes=minutes),
        home_team_name=home,
        away_team_name=away,
        status=MatchStatus.NOT_STARTED,
        raw_status="made-up-body-text",
    )


def match(
    match_id: str = "M1",
    home: str = "Arsenal",
    away: str = "Chelsea",
    minutes: float = 0,
    league: str = LEAGUE,
    status: MatchStatus = MatchStatus.NOT_STARTED,
) -> LinkCandidate:
    return LinkCandidate(
        match_id=match_id,
        league_key=league,
        home_team_id=TEAMS[home],
        away_team_id=TEAMS[away],
        kickoff=KICKOFF + timedelta(minutes=minutes),
        status=status,
    )


def decide(
    games: Sequence[FixtureRecord],
    candidates: Sequence[LinkCandidate],
    by_game: Mapping[str, str] = NO_LINKS,
    by_match: Mapping[str, str] = NO_LINKS,
    window: int = 90,
    matcher: AliasMatcher = MATCHER,
) -> LinkResult:
    return decide_match_links(
        games,
        league_key=LEAGUE,
        matcher=matcher,
        candidates=candidates,
        links_by_game=by_game,
        links_by_match=by_match,
        settings=MatchLinkSettings(link_kickoff_window_minutes=window),
    )


def only(result: LinkResult) -> LinkDecision:
    assert len(result.decisions) == 1
    return result.decisions[0]


def check(
    decision: LinkDecision,
    action: LinkAction,
    match_id: str | None = None,
    code: LinkFlagCode | None = None,
) -> None:
    found = None if decision.flag is None else decision.flag.code
    assert (decision.action, decision.match_id, found) == (action, match_id, code)


# ---- the flag table --------------------------------------------------------------------------


def test_the_flag_table_is_complete_and_as_documented() -> None:
    error, warning, info = LinkFlagSeverity.ERROR, LinkFlagSeverity.WARNING, LinkFlagSeverity.INFO
    skip, conflict = LinkAction.SKIP, LinkAction.CONFLICT
    table = {code: (rule.severity, rule.action) for code, rule in LINK_FLAG_RULES.items()}
    assert table == {
        LinkFlagCode.UNKNOWN_TEAM: (error, skip),
        LinkFlagCode.LINK_DISAGREES: (error, conflict),
        LinkFlagCode.MATCH_ALREADY_LINKED: (error, conflict),
        LinkFlagCode.AMBIGUOUS_CANDIDATES: (error, skip),
        LinkFlagCode.KICKOFF_OUTSIDE_WINDOW: (warning, skip),
        LinkFlagCode.SIDES_SWAPPED: (warning, skip),
        LinkFlagCode.NO_CANDIDATE: (info, skip),
    }
    assert set(table) == set(LinkFlagCode)
    assert all(rule.message for rule in LINK_FLAG_RULES.values())


# ---- one test per row ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("home", "away", "unknown"),
    [
        ("Made Up FC", "Chelsea", ("Made Up FC",)),
        ("Arsenal", "Made Up FC", ("Made Up FC",)),
        ("Made Up FC", "Other Made Up", ("Made Up FC", "Other Made Up")),
    ],
)
def test_unknown_team_is_skipped_with_the_raw_name(
    home: str, away: str, unknown: tuple[str, ...]
) -> None:
    decision = only(decide([game(home=home, away=away)], [match()]))
    check(decision, LinkAction.SKIP, code=LinkFlagCode.UNKNOWN_TEAM)
    assert decision.flag is not None
    assert decision.flag.team_names == unknown


def test_an_alias_of_another_source_does_not_count() -> None:
    matcher = AliasMatcher(
        AliasRow(Source.FLASHSCORE, name, team_id) for name, team_id in TEAMS.items()
    )
    decision = only(decide([game()], [match()], matcher=matcher))
    check(decision, LinkAction.SKIP, code=LinkFlagCode.UNKNOWN_TEAM)


def test_a_new_link() -> None:
    check(only(decide([game()], [match()])), LinkAction.LINK, "M1")


@pytest.mark.parametrize("status", list(MatchStatus))
def test_the_status_of_the_match_does_not_matter(status: MatchStatus) -> None:
    check(only(decide([game()], [match(status=status)])), LinkAction.LINK, "M1")


def test_already_linked_and_agreeing_is_no_change() -> None:
    result = decide([game(minutes=45)], [match()], {"9001": "M1"}, {"M1": "9001"})
    check(only(result), LinkAction.NO_CHANGE, "M1")


@pytest.mark.parametrize("direction", ["by_game", "by_match"])
def test_one_direction_of_the_stored_link_is_enough(direction: str) -> None:
    by_game = {"9001": "M1"} if direction == "by_game" else {}
    by_match = {"M1": "9001"} if direction == "by_match" else {}
    result = decide([game()], [match()], by_game, by_match)
    check(only(result), LinkAction.NO_CHANGE, "M1")


@pytest.mark.parametrize(
    "candidates",
    [
        pytest.param([match(away="Everton")], id="team pair"),
        pytest.param([match(home="Chelsea", away="Arsenal")], id="sides"),
        pytest.param([match(minutes=91)], id="kickoff"),
        pytest.param([match(league="la-liga")], id="league"),
        pytest.param([], id="not among the candidates"),
        pytest.param([match("M2")], id="another match would fit"),
    ],
)
def test_already_linked_and_disagreeing_is_a_conflict(candidates: list[LinkCandidate]) -> None:
    result = decide([game()], candidates, {"9001": "M1"}, {"M1": "9001"})
    check(only(result), LinkAction.CONFLICT, "M1", LinkFlagCode.LINK_DISAGREES)
    assert result.action_counts[LinkAction.LINK] == 0


def test_two_stored_games_on_one_match_are_both_conflicts() -> None:
    games = [game("9001"), game("9002")]
    result = decide(games, [match()], {"9001": "M1", "9002": "M1"})
    for decision in result.decisions:
        check(decision, LinkAction.CONFLICT, "M1", LinkFlagCode.MATCH_ALREADY_LINKED)


def test_ambiguous_candidates() -> None:
    result = decide([game()], [match("M1", minutes=-30), match("M2", minutes=30)])
    check(only(result), LinkAction.SKIP, code=LinkFlagCode.AMBIGUOUS_CANDIDATES)


def test_ambiguous_even_when_one_candidate_is_taken() -> None:
    candidates = [match("M1"), match("M2", minutes=60)]
    result = decide([game()], candidates, by_match={"M1": "7777"})
    check(only(result), LinkAction.SKIP, code=LinkFlagCode.AMBIGUOUS_CANDIDATES)


@pytest.mark.parametrize("direction", ["by_game", "by_match"])
def test_a_candidate_linked_to_another_game_is_a_conflict(direction: str) -> None:
    by_game = {"7777": "M1"} if direction == "by_game" else {}
    by_match = {"M1": "7777"} if direction == "by_match" else {}
    result = decide([game()], [match()], by_game, by_match)
    check(only(result), LinkAction.CONFLICT, "M1", LinkFlagCode.MATCH_ALREADY_LINKED)


def test_same_pair_at_the_wrong_time_carries_the_smallest_difference() -> None:
    candidates = [match("M1", minutes=3000), match("M2", minutes=-200)]
    decision = only(decide([game()], candidates))
    check(decision, LinkAction.SKIP, code=LinkFlagCode.KICKOFF_OUTSIDE_WINDOW)
    assert decision.flag is not None
    assert decision.flag.minutes == 200


def test_wrong_time_is_reported_before_swapped_sides() -> None:
    candidates = [match("M1", minutes=200), match("M2", home="Chelsea", away="Arsenal")]
    decision = only(decide([game()], candidates))
    check(decision, LinkAction.SKIP, code=LinkFlagCode.KICKOFF_OUTSIDE_WINDOW)


@pytest.mark.parametrize("minutes", [0, 90, -90])
def test_sides_swapped_is_never_linked(minutes: int) -> None:
    candidates = [match(home="Chelsea", away="Arsenal", minutes=minutes)]
    decision = only(decide([game()], candidates))
    check(decision, LinkAction.SKIP, code=LinkFlagCode.SIDES_SWAPPED)


@pytest.mark.parametrize(
    "candidates",
    [
        pytest.param([], id="nothing held"),
        pytest.param([match(away="Everton")], id="other teams"),
        pytest.param([match(home="Chelsea", away="Arsenal", minutes=91)], id="return leg"),
        pytest.param([match(league="la-liga")], id="other league"),
    ],
)
def test_no_candidate(candidates: list[LinkCandidate]) -> None:
    check(only(decide([game()], candidates)), LinkAction.SKIP, code=LinkFlagCode.NO_CANDIDATE)


@pytest.mark.parametrize("order", [("9001", "9002"), ("9002", "9001")])
def test_two_games_for_one_match_the_first_wins(order: tuple[str, str]) -> None:
    result = decide([game(order[0]), game(order[1], minutes=10)], [match()])
    first, second = result.decisions
    assert (first.game_id, second.game_id) == order
    check(first, LinkAction.LINK, "M1")
    check(second, LinkAction.CONFLICT, "M1", LinkFlagCode.MATCH_ALREADY_LINKED)


def test_a_skipped_game_does_not_take_the_match() -> None:
    result = decide([game("9001", minutes=200), game("9002")], [match()])
    check(result.decisions[1], LinkAction.LINK, "M1")


# ---- the window boundary ---------------------------------------------------------------------


@pytest.mark.parametrize("sign", [1, -1])
@pytest.mark.parametrize(
    ("window", "difference", "links"),
    [
        (90, 89, True),
        (90, 90, True),
        (90, 91, False),
        (30, 29, True),
        (30, 30, True),
        (30, 31, False),
        (120, 91, True),
    ],
)
def test_the_window_boundary_is_inclusive(
    sign: int, window: int, difference: int, links: bool
) -> None:
    result = decide([game(minutes=sign * difference)], [match()], window=window)
    if links:
        check(only(result), LinkAction.LINK, "M1")
    else:
        check(only(result), LinkAction.SKIP, code=LinkFlagCode.KICKOFF_OUTSIDE_WINDOW)


def test_one_second_over_the_window_reports_the_difference_rounded_up() -> None:
    decision = only(decide([game(minutes=90 + 1 / 60)], [match()]))
    assert decision.flag is not None
    assert decision.flag.code is LinkFlagCode.KICKOFF_OUTSIDE_WINDOW
    assert decision.flag.minutes == 91


def test_kickoffs_are_compared_as_instants_not_as_wall_clock_text() -> None:
    candidate = match()
    local = candidate.kickoff.astimezone(timezone(timedelta(hours=5, minutes=30)))
    moved = LinkCandidate("M1", LEAGUE, "T-ARS", "T-CHE", local, MatchStatus.NOT_STARTED)
    check(only(decide([game()], [moved])), LinkAction.LINK, "M1")


# ---- determinism, idempotence, purity --------------------------------------------------------


def _mixed() -> tuple[list[FixtureRecord], list[LinkCandidate], dict[str, str], dict[str, str]]:
    """One batch that gives every action and every flag code once."""
    games = [
        game("1"),
        game("2", "Everton", "Fulham"),
        game("3", "Made Up FC", "Fulham"),
        game("4", "Chelsea", "Everton"),
        game("5"),
        game("6", "Fulham", "Arsenal"),
        game("7", "Fulham", "Chelsea"),
        game("8", "Arsenal", "Everton"),
        game("9", "Everton", "Chelsea"),
    ]
    candidates = [
        match("A"),
        match("B", "Everton", "Fulham"),
        match("C", "Chelsea", "Everton", minutes=500),
        match("D", "Fulham", "Arsenal"),
        match("E", "Fulham", "Arsenal", minutes=1),
        match("F", "Chelsea", "Fulham"),
    ]
    return games, candidates, {"2": "B", "9": "gone"}, {"B": "2"}


def test_a_mixed_batch_and_its_counts() -> None:
    games, candidates, by_game, by_match = _mixed()
    result = decide(games, candidates, by_game, by_match)
    assert [d.game_id for d in result.decisions] == [g.match_id for g in games]
    assert dict(result.action_counts) == {
        LinkAction.LINK: 1,
        LinkAction.NO_CHANGE: 1,
        LinkAction.SKIP: 5,
        LinkAction.CONFLICT: 2,
    }
    assert dict(result.flag_counts) == dict.fromkeys(LinkFlagCode, 1)


def test_an_empty_batch_has_all_counts_at_zero() -> None:
    result = decide([], [match()])
    assert result.decisions == ()
    assert dict(result.action_counts) == dict.fromkeys(LinkAction, 0)
    assert dict(result.flag_counts) == dict.fromkeys(LinkFlagCode, 0)


def test_the_same_inputs_give_the_same_result_whatever_the_candidate_order() -> None:
    games, candidates, by_game, by_match = _mixed()
    first = decide(games, candidates, by_game, by_match)
    assert decide(games, candidates, by_game, by_match) == first
    assert decide(games, candidates[::-1], by_game, by_match) == first


def test_the_inputs_are_not_changed() -> None:
    games, candidates, by_game, by_match = _mixed()
    before = copy.deepcopy((games, candidates, by_game, by_match))
    decide(games, candidates, by_game, by_match)
    assert (games, candidates, by_game, by_match) == before


def test_applying_the_links_and_running_again_changes_nothing() -> None:
    games, candidates, by_game, by_match = _mixed()
    first = decide(games, candidates, by_game, by_match)
    for decision in first.decisions:
        if decision.action is LinkAction.LINK:
            assert decision.match_id is not None
            by_game[decision.game_id] = decision.match_id
            by_match[decision.match_id] = decision.game_id
    second = decide(games, candidates, by_game, by_match)
    assert second.action_counts[LinkAction.LINK] == 0
    for before, after in zip(first.decisions, second.decisions, strict=True):
        if before.action is LinkAction.LINK:
            check(after, LinkAction.NO_CHANGE, before.match_id)
        else:
            assert after == before


# ---- safe output -----------------------------------------------------------------------------


def test_only_unknown_team_carries_a_name_and_nothing_carries_body_text() -> None:
    games, candidates, by_game, by_match = _mixed()
    result = decide(games, candidates, by_game, by_match)
    for decision in result.decisions:
        text = json.dumps(asdict(decision), default=str)
        assert "made-up-body-text" not in text
        assert "2027" not in text
        assert not any(team_id in text for team_id in TEAMS.values())
        assert not any(name in text for name in TEAMS)
        unknown = decision.flag is not None and decision.flag.code is LinkFlagCode.UNKNOWN_TEAM
        assert ("Made Up FC" in text) is unknown
        if decision.flag is not None:
            assert decision.flag.message == LINK_FLAG_RULES[decision.flag.code].message
            assert "Made Up" not in decision.flag.message


# ---- programming errors ----------------------------------------------------------------------


def test_a_game_of_another_league_raises() -> None:
    with pytest.raises(ValueError, match="position 1 is not of the league 'premier-league'"):
        decide([game("1"), game("2", league="la-liga")], [match()])


def test_a_record_of_another_source_raises() -> None:
    with pytest.raises(ValueError, match="not a scores365 record"):
        decide([game(source=Source.FLASHSCORE)], [match()])


def test_a_repeated_game_id_raises() -> None:
    with pytest.raises(ValueError, match="repeats an earlier game id"):
        decide([game(), game()], [match()])


def test_a_repeated_candidate_id_raises() -> None:
    with pytest.raises(ValueError, match="is given twice"):
        decide([game()], [match(), match()])


def test_contradicting_stored_links_raise() -> None:
    with pytest.raises(ValueError, match="two different matches"):
        decide([game()], [match()], {"9001": "M1"}, {"M2": "9001"})


def test_a_candidate_needs_an_aware_kickoff_and_an_id() -> None:
    naive = KICKOFF.replace(tzinfo=None)
    with pytest.raises(ValueError, match="timezone-aware"):
        LinkCandidate("M1", LEAGUE, "T-ARS", "T-CHE", naive, MatchStatus.NOT_STARTED)
    with pytest.raises(ValueError, match="match_id"):
        LinkCandidate(" ", LEAGUE, "T-ARS", "T-CHE", KICKOFF, MatchStatus.NOT_STARTED)


# ---- speed -----------------------------------------------------------------------------------


class _CountedCandidates(Sequence[LinkCandidate]):
    """Counts how often the whole candidate list is walked."""

    def __init__(self, items: list[LinkCandidate]) -> None:
        self.items = items
        self.walks = 0

    def __len__(self) -> int:
        return len(self.items)

    @overload
    def __getitem__(self, index: int) -> LinkCandidate: ...

    @overload
    def __getitem__(self, index: slice) -> list[LinkCandidate]: ...

    def __getitem__(self, index: int | slice) -> LinkCandidate | list[LinkCandidate]:
        return self.items[index]

    def __iter__(self) -> Iterator[LinkCandidate]:
        self.walks += 1
        return iter(self.items)


def test_400_games_against_400_candidates_are_fast_and_indexed() -> None:
    names = [f"Made Up {number}" for number in range(21)]
    matcher = AliasMatcher(AliasRow(Source.SCORES365, name, name) for name in names)
    pairs = [(home, away) for home in names for away in names if home != away][:400]
    games = [game(str(number), home, away) for number, (home, away) in enumerate(pairs)]
    candidates = _CountedCandidates(
        [
            LinkCandidate(f"M{number}", LEAGUE, home, away, KICKOFF, MatchStatus.NOT_STARTED)
            for number, (home, away) in enumerate(pairs)
        ]
    )
    started = time.perf_counter()
    result = decide(games, candidates, matcher=matcher)
    elapsed = time.perf_counter() - started
    print(f"400 games against 400 candidates: {elapsed * 1000:.1f} ms")
    assert result.action_counts[LinkAction.LINK] == 400
    assert candidates.walks == 1
    assert elapsed < 10.0  # generous on purpose: the measured time is in docs/BUILD_LOG.md


# ---- the real samples ------------------------------------------------------------------------


def _hashes(folders: list[Path]) -> dict[str, str]:
    return {
        f"{folder.name}/{path.name}": hashlib.sha256(path.read_bytes()).hexdigest()
        for folder in folders
        for path in sorted(folder.iterdir())
        if path.is_file()
    }


def test_the_real_samples_are_unchanged_by_a_decision() -> None:
    fixtures = Path(__file__).resolve().parents[1] / "fixtures"
    folders = [fixtures / "flashscore", fixtures / "scores365"]
    if not all(folder.is_dir() for folder in folders):
        pytest.skip("the real Flashscore or 365Scores samples are not present")
    before = _hashes(folders)
    games, candidates, by_game, by_match = _mixed()
    decide(games, candidates, by_game, by_match)
    assert _hashes(folders) == before
