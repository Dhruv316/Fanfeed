"""Watch windows on REAL Flashscore fixtures (A09 part 1). Offline, the samples are only read.

The two real pages (tests/fixtures/flashscore) are served by `ReplayFetcher`, parsed by the A07c
adapter and normalized by the A08a normalizer (A08 team seed, in-memory fake lookup), the same way
as tests/unit/test_normalize_fixtures_real_samples.py. Each fixture is turned into an in-memory
`Match` (MADE UP: the internal id and `updated_at`; REAL: league, teams, kickoff, status).

The fixture used for the window check was read by hand from the raw fields of the page (the same
one that file checks): Everton v Liverpool, source match id U5EV20Ls, AD 1795953600, that is
2026-11-29 12:00 UTC. A test that needs a real page skips with a reason when the page is absent.
"""

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fanfeed.config.scheduler import SchedulerSettings
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.models import Match
from fanfeed.matching.alias_matcher import AliasMatcher, AliasRow
from fanfeed.matching.team_seed_reader import load_team_seed
from fanfeed.normalize.fixtures import NormalizedFixtures, normalize_fixtures
from fanfeed.scheduler.windows import WindowReason, plan_watch_windows
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY, build_fixtures_url
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from tests.fakes.match_lookup import InMemoryMatchLookup

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
LEAGUE_IDS = {PREMIER_LEAGUE_KEY: "premier-league", LA_LIGA_KEY: "la-liga"}
LEAGUES = [PREMIER_LEAGUE_KEY, LA_LIGA_KEY]
# Pinned sha256 of the four real fixtures_* files as they were in build_22 (the notes file is not
# pinned: the sample tool appends to it).
REAL_SAMPLE_HASHES = {
    "fixtures_na_20261129-091451.html": (
        "4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076"
    ),
    "fixtures_na_20261129-091452.json": (
        "08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae"
    ),
    "fixtures_na_20261130-202219.html": (
        "a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74"
    ),
    "fixtures_na_20261130-202221.json": (
        "c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0"
    ),
}
# Read by hand from the raw fields of the Premier League page: Everton v Liverpool.
HAND_CHECKED_ID = "U5EV20Ls"
HAND_CHECKED_KICKOFF = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
NORMALIZED_AT = datetime(2026, 12, 6, 10, 0, tzinfo=UTC)
SETTINGS = SchedulerSettings()
MINUTE = timedelta(minutes=1)


def _require_page(league_key: str) -> None:
    if not (SAMPLES / PAGES[league_key]).is_file():
        pytest.skip(f"real sample {PAGES[league_key]} is not in tests/fixtures/flashscore")


async def _parsed(league_key: str) -> ParseResult[FixtureRecord]:
    selection = ReplaySelection(file_name=PAGES[league_key])
    routes = {build_fixtures_url(league_key): selection}
    fetcher = ReplayFetcher(SAMPLES.parent, Source.FLASHSCORE, routes=routes)
    return await FlashscoreFixturesAdapter(fetcher).fetch_fixtures(league_key)


def _matcher() -> AliasMatcher:
    rows: list[AliasRow] = []
    for team in load_team_seed():
        assert team.flashscore_team_id is not None
        rows.append(AliasRow(Source.FLASHSCORE, team.name, team.flashscore_team_id))
    return AliasMatcher(rows)


async def _normalized(league_key: str) -> NormalizedFixtures:
    return await normalize_fixtures(
        await _parsed(league_key),
        league_key=league_key,
        league_ids=LEAGUE_IDS,
        matcher=_matcher(),
        lookup=InMemoryMatchLookup(),
        now=NORMALIZED_AT,
    )


async def _matches(league_key: str) -> list[Match]:
    """In-memory matches from the real fixtures. The internal id is MADE UP (source id based)."""
    out = await _normalized(league_key)
    return [
        Match(
            id=f"made-up-{fixture.source_match_id}",
            league_id=fixture.league_id,
            kickoff=fixture.kickoff,
            home_team_id=fixture.home_team_id,
            away_team_id=fixture.away_team_id,
            status=fixture.status,
            source=fixture.source,
            updated_at=fixture.fetched_at,
        )
        for fixture in out.to_save
    ]


def _hashes() -> dict[str, str]:
    result: dict[str, str] = {}
    for name in REAL_SAMPLE_HASHES:
        path = SAMPLES / name
        if path.is_file():
            result[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_real_every_fixture_gets_exactly_one_window(league_key: str) -> None:
    _require_page(league_key)
    matches = await _matches(league_key)
    assert len(matches) > 0
    windows = plan_watch_windows(matches, SETTINGS, now=NORMALIZED_AT)
    assert [window.match_id for window in windows] == [match.id for match in matches]
    for match, window in zip(matches, windows, strict=True):
        assert window.kickoff == match.kickoff
        assert window.league_id == match.league_id
        assert match.status is MatchStatus.NOT_STARTED
        assert window.opens_at == match.kickoff - 10 * MINUTE
        assert window.closes_at == match.kickoff + timedelta(hours=3)


async def test_real_a_hand_checked_fixture_opens_ten_minutes_before_kickoff() -> None:
    _require_page(PREMIER_LEAGUE_KEY)
    matches = await _matches(PREMIER_LEAGUE_KEY)
    chosen = [match for match in matches if match.id == f"made-up-{HAND_CHECKED_ID}"]
    assert len(chosen) == 1
    match = chosen[0]
    assert match.kickoff == HAND_CHECKED_KICKOFF
    assert match.status is MatchStatus.NOT_STARTED

    five_before = plan_watch_windows([match], SETTINGS, now=HAND_CHECKED_KICKOFF - 5 * MINUTE)[0]
    assert five_before.is_open is True
    assert five_before.reason is WindowReason.NOT_STARTED_OPEN

    twelve_before = plan_watch_windows([match], SETTINGS, now=HAND_CHECKED_KICKOFF - 12 * MINUTE)[0]
    assert twelve_before.is_open is False
    assert twelve_before.reason is WindowReason.NOT_STARTED_WAITING

    ten_before = plan_watch_windows([match], SETTINGS, now=HAND_CHECKED_KICKOFF - 10 * MINUTE)[0]
    assert ten_before.is_open is True

    two_days_later = HAND_CHECKED_KICKOFF + timedelta(days=2)
    long_after = plan_watch_windows([match], SETTINGS, now=two_days_later)[0]
    assert long_after.is_open is False
    assert long_after.reason is WindowReason.STALE_FIXTURE


async def test_real_only_the_matches_near_a_moment_are_open() -> None:
    _require_page(PREMIER_LEAGUE_KEY)
    matches = await _matches(PREMIER_LEAGUE_KEY)
    now = HAND_CHECKED_KICKOFF - 5 * MINUTE
    windows = plan_watch_windows(matches, SETTINGS, now=now)
    open_ids = {window.match_id for window in windows if window.is_open}
    expected = {
        match.id
        for match in matches
        if match.kickoff - 10 * MINUTE <= now <= match.kickoff + timedelta(hours=3)
    }
    assert open_ids == expected
    assert f"made-up-{HAND_CHECKED_ID}" in open_ids


def test_real_the_sample_files_have_the_pinned_hashes() -> None:
    found = _hashes()
    if not found:
        pytest.skip("no real fixtures_* sample in tests/fixtures/flashscore: nothing to compare")
    for name, digest in found.items():
        assert digest == REAL_SAMPLE_HASHES[name], f"{name} was changed"


async def test_real_planning_does_not_change_the_sample_files() -> None:
    _require_page(PREMIER_LEAGUE_KEY)
    before = _hashes()
    matches = await _matches(PREMIER_LEAGUE_KEY)
    plan_watch_windows(matches, SETTINGS, now=HAND_CHECKED_KICKOFF)
    assert _hashes() == before
