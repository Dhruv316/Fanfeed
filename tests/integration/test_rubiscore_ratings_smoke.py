"""Opt-in real-world smoke test: the Rubiscore player RATINGS of the finished sample match (A15b-3).

It runs ONLY when the environment variable FANFEED_SMOKE_RUBISCORE_RATINGS is exactly 1. Any
other value (unset, empty, 0, true, ...) skips it with a clear reason, and importing or
collecting this file never touches the network.

What it does when it runs: it builds the real `CurlFetcher`, wraps it in a `ResilientFetcher`
with exactly ONE attempt, and hands that to `RubiscoreRatingsAdapter`. It asks for the ratings of
the FINISHED sample match once, so it makes ONE request in total. The address and the request
headers come from the A15 match data configuration; no address is written in this file.

Which match: by default the match of the real polling samples, which ended at full time. Its id
is read from the `Request URL` of the `_notes.md` poll run whose last file is the last saved poll
(`match_detail_poll_20261129-183037.json`, status `ft`). It can be replaced with
FANFEED_SMOKE_RATINGS_MATCH_ID (an unset or empty variable means the default).

What it checks:
1. more than zero rating records came back;
2. every rating lies inside the domain `RATING_RANGE`;
3. both teams are present: the records name exactly two teams;
4. every record carries the match id that was asked for (the adapter does not check this, see
   docs/BUILD_LOG.md, "A15b step 2", open problems).
It also compares the number of rating records with the parser's result on the LAST SAVED poll
and PRINTS the difference without asserting it: the site may have finalised ratings after that
poll. The comparison is made only for the default match id (another match has no saved poll).

Rules (checked offline by tests/unit/test_rubiscore_ratings_smoke_guard.py):
- ONE request in total, never a retry. After the first error the test stops.
- It prints only counts and the first three ratings (player, rating). It never prints a body, a
  header or an address.
- It reads no credentials; the only environment variables it reads are the two named above.
- A fetch or parse error is shown as the typed error name and its short message, and fails the
  test.
"""

import asyncio
import dataclasses
import os
import re
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from fanfeed.config.settings import Settings
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceError
from fanfeed.domain.models import RATING_RANGE
from fanfeed.sources.fetch import (
    CurlFetcher,
    FetchConfig,
    Fetcher,
    ImpersonationError,
    ResilientFetcher,
    SourcePolicy,
    source_policy_from_settings,
)
from fanfeed.sources.parsing import ParseResult, safe_description
from fanfeed.sources.records import PlayerRatingRecord, SourceMatchRef
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.rubiscore.match_config import build_match_url
from fanfeed.sources.rubiscore.ratings_adapter import RubiscoreRatingsAdapter

VARIABLE = "FANFEED_SMOKE_RUBISCORE_RATINGS"
MATCH_ID_VARIABLE = "FANFEED_SMOKE_RATINGS_MATCH_ID"
ENABLED_VALUE = "1"
SHOWN_RATINGS = 3

SAMPLES = Path(__file__).resolve().parents[1] / "fixtures" / "rubiscore"
NOTES_FILE = SAMPLES / "_notes.md"
LAST_POLL_NAME = "match_detail_poll_20261129-183037.json"

RatingResult = ParseResult[PlayerRatingRecord]


def process_environment() -> Mapping[str, str]:
    """The process environment: the one place this file reads it."""
    return os.environ


def smoke_enabled(env: Mapping[str, str] | None = None) -> bool:
    """True only when the switch is exactly 1. Reads the process environment by default."""
    values = process_environment() if env is None else env
    return values.get(VARIABLE) == ENABLED_VALUE


# Evaluated when the file is imported. It only reads the switch and makes no request.
pytestmark = pytest.mark.skipif(
    not smoke_enabled(),
    reason=(
        f"{VARIABLE} is not set to {ENABLED_VALUE}. This smoke test makes one real request "
        f"and only runs when {VARIABLE}={ENABLED_VALUE}."
    ),
)


def _read_notes() -> str:
    if not NOTES_FILE.is_file():
        pytest.fail("the real sample notes _notes.md are missing from tests/fixtures/rubiscore")
    return NOTES_FILE.read_text(encoding="utf-8")


def default_match_id(notes_text: str) -> str:
    """The match id of the `_notes.md` poll run whose last file is the last saved poll."""
    for section in notes_text.split("\n## ")[1:]:
        if f"\n- Last file: {LAST_POLL_NAME}\n" not in f"\n{section}\n":
            continue
        found = re.search(r"^- Request URL: (\S+)$", section, re.MULTILINE)
        if found is None:
            break
        url = found.group(1)
        match_id = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
        if build_match_url(match_id) != url:
            raise ValueError("the poll run URL in _notes.md is not the configured match data URL")
        return match_id
    raise ValueError(f"_notes.md has no poll run with a request URL ending in {LAST_POLL_NAME}")


def match_id_from_environment(default: str, env: Mapping[str, str]) -> str:
    """The override when it is set and not empty, else the default."""
    return env.get(MATCH_ID_VARIABLE) or default


def smoke_policy() -> SourcePolicy:
    """The Rubiscore policy from the default settings, with exactly ONE attempt (no retry)."""
    policy = source_policy_from_settings(Settings(), Source.RUBISCORE)
    one_attempt = dataclasses.replace(policy.retry, max_attempts=1)
    return dataclasses.replace(policy, retry=one_attempt)


def smoke_fetcher() -> ResilientFetcher:
    """The real `CurlFetcher` inside a `ResilientFetcher`. Building it connects to nothing."""
    inner = CurlFetcher(Source.RUBISCORE, FetchConfig())
    return ResilientFetcher(Source.RUBISCORE, inner, smoke_policy())


def _describe_error(error: SourceError) -> str:
    return f"{type(error).__name__}: {safe_description(error.message)}"


async def fetch_ratings_once(fetcher: Fetcher, match_id: str) -> RatingResult:
    """ONE adapter call for the match. A typed error fails the test."""
    adapter = RubiscoreRatingsAdapter(fetcher)
    match = SourceMatchRef(source=Source.RUBISCORE, match_id=match_id)
    try:
        return await adapter.fetch_ratings(match)
    except SourceError as error:
        pytest.fail(_describe_error(error), pytrace=False)


async def last_poll_count(match_id: str) -> int:
    """The number of rating records the adapter gives on the last saved poll (offline)."""
    routes = {build_match_url(match_id): ReplaySelection(file_name=LAST_POLL_NAME)}
    replay = ReplayFetcher(SAMPLES.parent, Source.RUBISCORE, routes=routes)
    try:
        saved = await fetch_ratings_once(replay, match_id)
    finally:
        await replay.aclose()
    return len(saved.records)


def team_names(result: RatingResult) -> list[str]:
    """The distinct team names of the records, sorted."""
    return sorted({record.team_name for record in result.records})


def print_report(result: RatingResult, saved_count: int | None) -> None:
    """Counts and the first three ratings only: never raw data, headers or body text."""
    teams = team_names(result)
    print(f"ratings: {len(result.records)}, {result.skipped} entries skipped")
    print(f"teams with ratings: {len(teams)}")
    if saved_count is None:
        print("last saved poll: not compared (another match was asked for)")
    else:
        difference = len(result.records) - saved_count
        print(
            f"last saved poll ratings: {saved_count}, difference now minus saved: {difference:+d}"
        )
    for record in result.records[:SHOWN_RATINGS]:
        print(f"  {record.player_name}: {record.rating}")


def check_result(result: RatingResult, match_id: str) -> None:
    """The checks of the smoke test. The count difference is printed, never asserted."""
    lowest, highest = RATING_RANGE
    assert len(result.records) > 0, "the answer held no rating records"
    outside = [record.rating for record in result.records if not lowest <= record.rating <= highest]
    assert not outside, f"{len(outside)} ratings lie outside RATING_RANGE {RATING_RANGE}"
    teams = team_names(result)
    assert len(teams) == 2, f"the ratings name {len(teams)} teams, expected both teams (2)"
    other_ids = {record.match_id for record in result.records} - {match_id}
    assert not other_ids, "the answer is for another match than the one asked for"


async def _run(fetcher: Fetcher, match_id: str, compare: bool) -> None:
    try:
        result = await fetch_ratings_once(fetcher, match_id)
    finally:
        await fetcher.aclose()
    saved_count = await last_poll_count(match_id) if compare else None
    print_report(result, saved_count)
    check_result(result, match_id)


def test_rubiscore_ratings_real_world_smoke() -> None:
    default = default_match_id(_read_notes())
    match_id = match_id_from_environment(default, process_environment())
    compare = match_id == default
    try:
        fetcher = smoke_fetcher()
    except ImpersonationError as error:
        pytest.fail(f"{type(error).__name__}: {safe_description(str(error))}", pytrace=False)
    asyncio.run(_run(fetcher, match_id, compare), loop_factory=asyncio.SelectorEventLoop)
