"""A18a step 2: the link decision on the REAL 365Scores and Flashscore samples. Offline.

Our matches are derived from the Flashscore fixtures pages (match ids MADE UP). Two sets of real
365Scores games are linked against them:
- DAY LISTS: the fixtures samples proper (`parse_scores365_fixtures` reads them as they are);
- ALL SAMPLE GAMES: also the game objects of standings, game data, suggestions and teaser
  answers, wrapped one by one as in the A18 study. An extra, wider check, not a fixtures list.
The statistics answers are in neither: their `startTime` is wrong (BUILD_LOG, "A17a step 1").
The expected links are worked out here from the seed data file and the raw team ids of the
Flashscore records, without the matcher, the normalizer or `decide_match_links`.
"""

import json
import time
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timedelta
from typing import Final

import pytest

from fanfeed.config.match_link import MatchLinkSettings
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.matching.alias_seed import ALIAS_SEED_PATH
from fanfeed.matching.match_link_flags import LinkAction, LinkFlagCode
from fanfeed.matching.match_links import LinkResult
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.scores365.fixtures_parser import parse_scores365_fixtures
from tests.unit.match_link_real_helpers import (
    FLASHSCORE,
    FLASHSCORE_PAGES,
    LEAGUES,
    MADE_UP_PREFIX,
    SCORES365,
    Candidates,
    day_list_games,
    fixture_hashes,
    flashscore_candidates,
    flashscore_parsed,
    raw_response,
    run_links,
    sample_body,
)
from tests.unit.test_matching_scores365_alias_seed import STATISTICS_ANSWERS, _records_by_file

PL, LL = LEAGUES
SETS: Final = ("day lists", "all sample games")
# The REAL numbers of the samples: (games read, linked). Every other game is `no_candidate`.
EXPECTED: Final = {
    "day lists": {PL: (6, 6), LL: (5, 1)},
    "all sample games": {PL: (68, 15), LL: (62, 22)},
}
WINDOW: Final = timedelta(minutes=MatchLinkSettings().link_kickoff_window_minutes)
SPEED_LIMIT_SECONDS: Final = 60.0


def _by_id(records: list[FixtureRecord]) -> list[FixtureRecord]:
    """One record per game id. Copies of a game in several samples must agree."""
    games: dict[str, FixtureRecord] = {}
    for record in records:
        first = games.setdefault(record.match_id, record)
        assert (first.kickoff, first.home_team_name, first.away_team_name) == (
            record.kickoff,
            record.home_team_name,
            record.away_team_name,
        ), record.match_id
    return list(games.values())


def _games(which: str) -> list[FixtureRecord]:
    if which == "day lists":
        return day_list_games()
    found = _records_by_file()
    return _by_id([r for name, rs in found.items() if name not in STATISTICS_ANSWERS for r in rs])


async def _official_fixtures() -> dict[tuple[str, str, str], list[tuple[str, datetime]]]:
    """(league, home id, away id) -> [(made-up match id, kickoff)], from the RAW team ids."""
    found: dict[tuple[str, str, str], list[tuple[str, datetime]]] = {}
    for league in LEAGUES:
        for record in (await flashscore_parsed(league)).records:
            assert record.home_source_team_id and record.away_source_team_id
            key = (league, record.home_source_team_id, record.away_source_team_id)
            found.setdefault(key, []).append((MADE_UP_PREFIX + record.match_id, record.kickoff))
    return found


def _official_ids() -> dict[str, str]:
    """365Scores name -> official team id, by exact text of the seed data file."""
    data = json.loads(ALIAS_SEED_PATH.read_text(encoding="utf-8"))
    return {row["alias"]: row["flashscore_team_id"] for row in data["aliases"]}


def _key(game: FixtureRecord, ids: dict[str, str]) -> tuple[str, str, str]:
    return game.league_name, ids[game.home_team_name], ids[game.away_team_name]


def _decisions(results: dict[str, LinkResult]) -> dict[str, tuple[LinkAction, str | None]]:
    return {d.game_id: (d.action, d.match_id) for r in results.values() for d in r.decisions}


async def test_real_candidates_are_every_flashscore_fixture_and_none_is_unmatched() -> None:
    candidates = await flashscore_candidates()
    assert candidates.held == 0
    assert (len(candidates.of(PL)), len(candidates.of(LL))) == (110, 120)
    assert len({match.match_id for match in candidates.matches}) == 230


def test_real_no_other_flashscore_fixtures_file_holds_a_fixtures_feed() -> None:
    others = [
        path
        for path in sorted(FLASHSCORE.glob("fixtures_*"))
        if path.name not in FLASHSCORE_PAGES.values()
    ]
    if not others:
        pytest.skip("the other real Flashscore fixtures_* samples are absent")
    for path in others:
        raw = raw_response(Source.FLASHSCORE, path.read_bytes(), "text/html")
        with pytest.raises(SourceFormatError):
            parse_fixtures(raw, PL)


def test_real_the_standings_file_labeled_fixtures_is_not_a_games_list() -> None:
    body = sample_body(SCORES365, "fixtures_na_20261211-104139.json")
    with pytest.raises(SourceFormatError, match="no games list"):
        parse_scores365_fixtures(raw_response(Source.SCORES365, body, "application/json"))


@pytest.mark.parametrize("which", SETS)
async def test_real_overlap_counts(which: str) -> None:
    results = run_links(_games(which), await flashscore_candidates())
    for league, result in results.items():
        read, linked = EXPECTED[which][league]
        assert len(result.decisions) == read
        assert sum(result.action_counts.values()) == read
        assert dict(result.action_counts) == {
            LinkAction.LINK: linked,
            LinkAction.NO_CHANGE: 0,
            LinkAction.SKIP: read - linked,
            LinkAction.CONFLICT: 0,
        }
        expected_flags = dict.fromkeys(LinkFlagCode, 0)
        expected_flags[LinkFlagCode.NO_CANDIDATE] = read - linked
        assert dict(result.flag_counts) == expected_flags


@pytest.mark.parametrize("which", SETS)
async def test_real_links_are_exactly_the_independently_expected_ones(which: str) -> None:
    games, ids = _games(which), _official_ids()
    fixtures = await _official_fixtures()
    expected: dict[str, str] = {}
    for game in games:
        inside = [
            match_id
            for match_id, kickoff in fixtures.get(_key(game, ids), [])
            if abs(game.kickoff - kickoff) <= WINDOW
        ]
        assert len(inside) <= 1
        if inside:
            expected[game.match_id] = inside[0]
    decisions = _decisions(run_links(games, await flashscore_candidates()))
    linked = {
        game_id: match_id
        for game_id, (action, match_id) in decisions.items()
        if action is LinkAction.LINK and match_id is not None
    }
    assert linked == expected
    # No link to another ordered pair, and no match taken twice.
    pair_of = {m: key for key, matches in fixtures.items() for m, _ in matches}
    for game in games:
        if game.match_id in linked:
            assert pair_of[linked[game.match_id]] == _key(game, ids)
    assert len(set(linked.values())) == len(linked)


@pytest.mark.parametrize("which", SETS)
async def test_real_a_second_run_with_the_links_stored_changes_nothing(which: str) -> None:
    games, candidates = _games(which), await flashscore_candidates()
    first = run_links(games, candidates)
    stored = {
        d.game_id: d.match_id
        for result in first.values()
        for d in result.decisions
        if d.action is LinkAction.LINK and d.match_id is not None
    }
    second = run_links(games, candidates, stored)
    for league in LEAGUES:
        for before, after in zip(first[league].decisions, second[league].decisions, strict=True):
            if before.action is LinkAction.LINK:
                assert (after.action, after.match_id, after.flag) == (
                    LinkAction.NO_CHANGE,
                    before.match_id,
                    None,
                )
            else:
                assert after == before


@pytest.mark.parametrize("which", SETS)
async def test_real_kickoff_differences_of_the_same_pair(which: str) -> None:
    ids, fixtures = _official_ids(), await _official_fixtures()
    minutes = [
        (game.kickoff - kickoff) / timedelta(minutes=1)
        for game in _games(which)
        for _, kickoff in fixtures.get(_key(game, ids), [])
    ]
    # Every real same-pair game is at exactly the same instant in both sources.
    linked = sum(linked for _, linked in EXPECTED[which].values())
    assert Counter(minutes) == {0.0: linked}
    assert all(abs(value) * timedelta(minutes=1) <= WINDOW for value in minutes)


async def test_real_statistics_answers_are_330_minutes_off_and_are_not_linked() -> None:
    """Their `startTime` is known to be wrong. The window refuses them."""
    found = _records_by_file()
    records = [r for name in sorted(STATISTICS_ANSWERS) for r in found.get(name, [])]
    if not records:
        pytest.skip("the real statistics answers are absent")
    games = {record.match_id: record for record in records}
    results = run_links(list(games.values()), await flashscore_candidates())
    flags = [d.flag for result in results.values() for d in result.decisions]
    assert len(flags) == 2
    assert [(f.code, f.minutes) for f in flags if f] == [
        (LinkFlagCode.KICKOFF_OUTSIDE_WINDOW, 330)
    ] * 2


@pytest.mark.parametrize("which", SETS)
async def test_real_decisions_hold_no_body_text_and_no_name(which: str) -> None:
    games = _games(which)
    results = run_links(games, await flashscore_candidates())
    text = json.dumps(
        [asdict(d) for result in results.values() for d in result.decisions], default=str
    )
    for game in games:
        assert game.raw_status
        for value in (game.home_team_name, game.away_team_name, game.raw_status):
            assert value not in text
        assert game.kickoff.date().isoformat() not in text


async def test_real_the_whole_run_is_fast_and_changes_no_sample() -> None:
    before = fixture_hashes()
    started = time.perf_counter()
    candidates: Candidates = await flashscore_candidates()
    for which in SETS:
        run_links(_games(which), candidates)
    assert time.perf_counter() - started < SPEED_LIMIT_SECONDS
    assert fixture_hashes() == before
