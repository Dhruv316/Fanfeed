"""Opt-in real-world smoke test: the Flashscore fixtures of BOTH leagues (A07c-4, part 1).

It runs ONLY when the environment variable FANFEED_SMOKE_FLASHSCORE is exactly 1. Any other
value (unset, empty, 0, true, ...) skips it with a clear reason, and importing or collecting this
file never touches the network.

What it does when it runs: it builds the real `CurlFetcher`, wraps it in a `ResilientFetcher`
and hands that to `FlashscoreFixturesAdapter`, then asks the adapter for each configured league
once. The league list, the addresses and the request headers all come from the A07 league
configuration; no address is written in this file.

Rules (checked offline by tests/unit/test_flashscore_smoke_guard.py):
- At most ONE request per league: the policy below allows one attempt, and this file has no
  loop that retries. After the first error the test stops, so a block is never hammered.
- It prints only counts and the first three fixtures per league (team names and kickoff time).
  It never prints a body, a header or an address.
- It reads no credentials of any kind; the only environment variable it reads is the switch.
- A fetch or parse error is shown as the typed error name and its short message, nothing else,
  and fails the test.
"""

import asyncio
import dataclasses
import os
from collections.abc import Mapping
from datetime import timedelta

import pytest

from fanfeed.config.settings import Settings
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceError
from fanfeed.sources.fetch import (
    CurlFetcher,
    FetchConfig,
    Fetcher,
    ImpersonationError,
    ResilientFetcher,
    SourcePolicy,
    source_policy_from_settings,
)
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.config import FLASHSCORE_FIXTURES_CONFIG
from fanfeed.sources.parsing import ParseResult, safe_description
from fanfeed.sources.records import FixtureRecord

VARIABLE = "FANFEED_SMOKE_FLASHSCORE"
ENABLED_VALUE = "1"
SHOWN_FIXTURES = 3

LeagueResult = tuple[str, ParseResult[FixtureRecord]]


def smoke_enabled(env: Mapping[str, str] | None = None) -> bool:
    """True only when the switch is exactly 1. Reads the process environment by default."""
    values = os.environ if env is None else env
    return values.get(VARIABLE) == ENABLED_VALUE


# Evaluated when the file is imported. It only reads the switch and makes no request.
pytestmark = pytest.mark.skipif(
    not smoke_enabled(),
    reason=(
        f"{VARIABLE} is not set to {ENABLED_VALUE}. This smoke test makes one real request per "
        f"league and only runs when {VARIABLE}={ENABLED_VALUE}."
    ),
)


def smoke_policy() -> SourcePolicy:
    """The Flashscore policy from the default settings, with exactly ONE attempt (no retry)."""
    policy = source_policy_from_settings(Settings(), Source.FLASHSCORE)
    one_attempt = dataclasses.replace(policy.retry, max_attempts=1)
    return dataclasses.replace(policy, retry=one_attempt)


def smoke_fetcher() -> ResilientFetcher:
    """The real `CurlFetcher` inside a `ResilientFetcher`. Building it connects to nothing."""
    inner = CurlFetcher(Source.FLASHSCORE, FetchConfig())
    return ResilientFetcher(Source.FLASHSCORE, inner, smoke_policy())


def _describe_error(league_key: str, error: SourceError) -> str:
    return f"{league_key}: {type(error).__name__}: {safe_description(error.message)}"


async def fetch_each_league(fetcher: Fetcher) -> list[LeagueResult]:
    """One adapter call per configured league, in order. The first error fails the test."""
    adapter = FlashscoreFixturesAdapter(fetcher)
    results: list[LeagueResult] = []
    for league in FLASHSCORE_FIXTURES_CONFIG.leagues:
        try:
            result = await adapter.fetch_fixtures(league.league_key)
        except SourceError as error:
            pytest.fail(_describe_error(league.league_key, error), pytrace=False)
        results.append((league.league_key, result))
    return results


def _fixture_line(record: FixtureRecord) -> str:
    return f"  {record.home_team_name} vs {record.away_team_name} at {record.kickoff.isoformat()}"


def print_report(results: list[LeagueResult]) -> None:
    """Counts and the first fixtures only: never raw data, headers or body text."""
    for league_key, result in results:
        print(f"{league_key}: {len(result.records)} fixtures, {result.skipped} entries skipped")
        for record in result.records[:SHOWN_FIXTURES]:
            print(_fixture_line(record))


def check_results(results: list[LeagueResult]) -> None:
    """The three checks of the smoke test, for every league."""
    for league_key, result in results:
        records = result.records
        assert len(records) > 0, f"{league_key}: the answer held no fixtures"
        # Valid and timezone-aware: a kickoff with no UTC offset (naive) is counted as bad.
        bad = sum(1 for record in records if record.kickoff.utcoffset() != timedelta(0))
        assert bad == 0, f"{league_key}: {bad} kickoffs are not timezone-aware UTC"
        # "Most" means MORE THAN HALF of the fixtures kick off after the moment of the fetch.
        future = sum(1 for record in records if record.kickoff > result.fetched_at)
        assert future * 2 > len(records), (
            f"{league_key}: only {future} of {len(records)} kickoffs are in the future"
        )


async def _run(fetcher: Fetcher) -> list[LeagueResult]:
    try:
        return await fetch_each_league(fetcher)
    finally:
        await fetcher.aclose()


def test_flashscore_fixtures_real_world_smoke() -> None:
    try:
        fetcher = smoke_fetcher()
    except ImpersonationError as error:
        pytest.fail(f"{type(error).__name__}: {safe_description(str(error))}", pytrace=False)
    results = asyncio.run(_run(fetcher), loop_factory=asyncio.SelectorEventLoop)
    print_report(results)
    check_results(results)
