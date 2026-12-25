"""Helpers for the A18a step 2 tests: candidate matches and games from the REAL samples.

Test code only. Samples are read, never written. The internal match ids are MADE UP (the source
match id with a `made-up-` prefix): no database is read. Absent samples skip with a reason.
"""

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

import pytest

from fanfeed.config.match_link import MatchLinkSettings
from fanfeed.domain.enums import Source
from fanfeed.matching.alias_matcher import AliasMatcher, AliasRow
from fanfeed.matching.alias_seed_reader import load_alias_seed
from fanfeed.matching.match_links import LinkCandidate, LinkResult, decide_match_links
from fanfeed.matching.team_seed_reader import load_team_seed
from fanfeed.normalize.fixtures import NormalizedFixtures, normalize_fixtures
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY, build_fixtures_url
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.scores365.fixtures_parser import parse_scores365_fixtures
from tests.fakes.match_lookup import InMemoryMatchLookup

FIXTURES: Final = Path(__file__).resolve().parents[1] / "fixtures"
FLASHSCORE: Final = FIXTURES / "flashscore"
SCORES365: Final = FIXTURES / "scores365"
LEAGUES: Final = (PREMIER_LEAGUE_KEY, LA_LIGA_KEY)
# The Flashscore fixtures pages (the only Flashscore samples that hold a fixtures feed).
FLASHSCORE_PAGES: Final = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
# The 365Scores day lists (`/web/games/allscores/`). No sample lists one competition's games.
DAY_LISTS: Final = ("live_list_na_20261129-092659.json", "fixtures_na_20261211-103835.json")
MADE_UP_PREFIX: Final = "made-up-"


def sample_body(folder: Path, name: str) -> bytes:
    path = folder / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/{folder.name}")
    return path.read_bytes()


def fixture_hashes() -> dict[str, str]:
    """Relative path -> SHA-256 of every file under tests/fixtures."""
    return {
        path.relative_to(FIXTURES).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(FIXTURES.rglob("*"))
        if path.is_file()
    }


def raw_response(source: Source, body: bytes, content_type: str) -> RawResponse:
    return RawResponse(
        source=source,
        url="https://made-up.invalid/",
        status=200,
        headers={"content-type": content_type},
        body=body,
        fetched_at=datetime(2026, 12, 11, 10, 0, tzinfo=UTC),
        elapsed_ms=0,
    )


async def flashscore_parsed(league_key: str) -> ParseResult[FixtureRecord]:
    """The A07 parser (through its adapter) on the real page of this league."""
    name = FLASHSCORE_PAGES[league_key]
    sample_body(FLASHSCORE, name)
    routes = {build_fixtures_url(league_key): ReplaySelection(file_name=name)}
    fetcher = ReplayFetcher(FIXTURES, Source.FLASHSCORE, routes=routes)
    return await FlashscoreFixturesAdapter(fetcher).fetch_fixtures(league_key)


def flashscore_matcher() -> AliasMatcher:
    """The A08 matcher: the aliases the team seed migration writes for source flashscore."""
    rows: list[AliasRow] = []
    for team in load_team_seed():
        assert team.flashscore_team_id is not None
        rows.append(AliasRow(Source.FLASHSCORE, team.name, team.flashscore_team_id))
    return AliasMatcher(rows)


def scores365_matcher() -> AliasMatcher:
    """The A18 matcher: the reviewed 365Scores seed data."""
    return AliasMatcher(
        AliasRow(Source.SCORES365, row.alias, row.team_id) for row in load_alias_seed()
    )


async def normalized(league_key: str) -> NormalizedFixtures:
    """The A08a normalizer over an empty database, as the A08b load does for a first run."""
    return await normalize_fixtures(
        await flashscore_parsed(league_key),
        league_key=league_key,
        league_ids={key: key for key in LEAGUES},
        matcher=flashscore_matcher(),
        lookup=InMemoryMatchLookup(),
        now=datetime(2026, 12, 11, 10, 0, tzinfo=UTC),
    )


@dataclass(frozen=True)
class Candidates:
    """Our matches as the pipeline would store them, and what the normalizer held back."""

    matches: tuple[LinkCandidate, ...]
    held: int

    def of(self, league_key: str) -> list[LinkCandidate]:
        return [match for match in self.matches if match.league_key == league_key]


async def flashscore_candidates() -> Candidates:
    matches: list[LinkCandidate] = []
    held = 0
    for league_key in LEAGUES:
        out = await normalized(league_key)
        held += out.counts.held
        matches.extend(
            LinkCandidate(
                match_id=MADE_UP_PREFIX + fixture.source_match_id,
                league_key=fixture.league_id,
                home_team_id=fixture.home_team_id,
                away_team_id=fixture.away_team_id,
                kickoff=fixture.kickoff,
                status=fixture.status,
            )
            for fixture in out.to_save
        )
    return Candidates(tuple(matches), held)


def day_list_games() -> list[FixtureRecord]:
    """Every game of our leagues in the 365Scores day lists, through the real parser."""
    games: list[FixtureRecord] = []
    for name in DAY_LISTS:
        body = sample_body(SCORES365, name)
        raw = raw_response(Source.SCORES365, body, "application/json")
        games.extend(parse_scores365_fixtures(raw).records)
    return games


def run_links(
    games: list[FixtureRecord],
    candidates: Candidates,
    links_by_game: dict[str, str] | None = None,
) -> dict[str, LinkResult]:
    """`decide_match_links` once per league, as the link command will call it."""
    links = links_by_game or {}
    matcher = scores365_matcher()
    return {
        league_key: decide_match_links(
            [game for game in games if game.league_name == league_key],
            league_key=league_key,
            matcher=matcher,
            candidates=candidates.of(league_key),
            links_by_game=links,
            links_by_match={match_id: game_id for game_id, match_id in links.items()},
            settings=MatchLinkSettings(),
        )
        for league_key in LEAGUES
    }
