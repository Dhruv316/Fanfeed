"""Opt-in real-world smoke test: the Flashscore LIVE STATE adapter (A10b step 3).

It runs ONLY when the environment variable FANFEED_SMOKE_FLASHSCORE_LIVE is exactly 1. Any other
value (unset, empty, 0, true, ...) skips it with a clear reason, and importing or collecting this
file never touches the network.

What it does when it runs: it builds the registry the normal way (`build_registry`: one real
`CurlFetcher` per source, each inside a `ResilientFetcher`) with the Flashscore attempts set to 1 on
a COPY of the default settings, and asks the registered Flashscore live state adapter for today's
day feed. It makes EXACTLY ONE request and never retries. No address is written in this file: the
request comes from the A10 configuration.

To see the raw answer without a second request, the real Flashscore `CurlFetcher` is wrapped in a
small recording wrapper (`RecordingFetcher`, in this file only). It hands the response through
unchanged and keeps the body and the content type header of that one response.

What it checks:
1. no typed error (a fetch or parse error fails the test and is shown as its name and message);
2. every record is a valid Flashscore live state record;
3. the raw reader (A10) finds more than zero matches in the feed (any league). A day without a
   game of our leagues is a valid empty result, so zero records is NOT a failure;
4. records + skipped matches (+ any dropped duplicate id, named in a warning) = the raw match count.

What it prints: the real content type of the response and whether the configuration value accepts
it (the owner pastes this line back), the matches in total, the records for each of our two
leagues, the records per status, and the first three records (match id, status, score). It never
prints a body, a header other than the content type, or an address, and no minute (none exists).
The content type line is printed even when the adapter fails, because a content type that the
configuration does not accept is exactly what the test must show.

Rules (checked offline by tests/unit/test_flashscore_live_smoke_guard.py): one request, no loop and
no retry; the only environment variable read is the switch.
"""

import asyncio
import os
import unicodedata
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field

import pytest

from fanfeed.config.settings import Settings
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceError
from fanfeed.sources.default_adapters import build_registry
from fanfeed.sources.fetch import (
    CurlFetcher,
    FetchConfig,
    Fetcher,
    ImpersonationError,
    RawResponse,
)
from fanfeed.sources.fetch.models import FetchRequest
from fanfeed.sources.flashscore.config import FLASHSCORE_FIXTURES_CONFIG
from fanfeed.sources.flashscore.day_feed_reader import read_raw_day_feed, select_matches_for_league
from fanfeed.sources.flashscore.live_state_adapter import FlashscoreLiveStateAdapter
from fanfeed.sources.flashscore.live_state_parser import DEFAULT_LEAGUE_KEYS
from fanfeed.sources.flashscore.live_status_config import DAY_FEED_ACCEPTED_CONTENT_TYPES
from fanfeed.sources.parsing import Capability, ParseResult, safe_description
from fanfeed.sources.records import LiveStateRecord
from fanfeed.sources.registry import AdapterRegistry

VARIABLE = "FANFEED_SMOKE_FLASHSCORE_LIVE"
ENABLED_VALUE = "1"
SHOWN_RECORDS = 3
DUPLICATE_WARNING_START = "duplicate match id"
# Recorded when the response has no content type header.
NO_CONTENT_TYPE = "(no content-type header)"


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


# ---- the recording wrapper ------------------------------------------------------------------


@dataclass
class RecordingFetcher:
    """Wraps a fetcher. Returns each response UNCHANGED and keeps the last one's body and type.

    It lives in this test file only. `calls` counts the requests that reached the inner fetcher;
    an error of the inner fetcher passes through unchanged and records nothing.
    """

    inner: Fetcher
    calls: int = 0
    body: bytes | None = None
    content_type: str | None = None
    has_response: bool = field(default=False)

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        response = await self.inner.fetch(request)
        self.body = response.body
        self.content_type = next(
            (value for name, value in response.headers.items() if name.lower() == "content-type"),
            None,
        )
        self.has_response = True
        return response

    async def aclose(self) -> None:
        await self.inner.aclose()


# ---- the real stack -------------------------------------------------------------------------


def smoke_settings() -> Settings:
    """The default settings with exactly ONE Flashscore attempt (no retry), on a copy."""
    return Settings().model_copy(update={"flashscore_max_attempts": 1})


def smoke_registry(
    inner: Mapping[Source, Fetcher] | None = None, settings: Settings | None = None
) -> tuple[AdapterRegistry, RecordingFetcher]:
    """The registry from the normal build path, and the recorder around the Flashscore fetcher.

    Without `inner` it holds one real `CurlFetcher` per source, as the service does. Building it
    connects to nothing.
    """
    chosen = smoke_settings() if settings is None else settings
    if inner is None:
        config = FetchConfig.from_settings(chosen)
        inner = {source: CurlFetcher(source, config) for source in Source}
    recorder = RecordingFetcher(inner[Source.FLASHSCORE])
    wrapped = {**inner, Source.FLASHSCORE: recorder}
    return build_registry(chosen, wrapped), recorder


# ---- the report -----------------------------------------------------------------------------


def plain(text: str) -> str:
    """Plain ASCII: accents dropped, anything else non-ASCII becomes `?` (safe for any console)."""
    decomposed = unicodedata.normalize("NFKD", text)
    kept = (char for char in decomposed if not unicodedata.combining(char))
    return "".join(char if " " <= char < "\x7f" else "?" for char in kept)


def media_type(content_type: str | None) -> str | None:
    """The media type of a content type header value: no parameters, lower case."""
    if content_type is None:
        return None
    return content_type.split(";", 1)[0].strip().lower()


def content_type_line(recorder: RecordingFetcher) -> str:
    """The line the owner pastes back: the real content type and the configuration's verdict."""
    if not recorder.has_response:
        return "content type: no response was received"
    if recorder.content_type is None:
        return f"content type: {NO_CONTENT_TYPE}, accepted by the configuration (no type is fine)"
    media = media_type(recorder.content_type)
    accepted = media in DAY_FEED_ACCEPTED_CONTENT_TYPES or not media
    configured = ", ".join(DAY_FEED_ACCEPTED_CONTENT_TYPES)
    return (
        f"content type: {plain(recorder.content_type)} | accepted by "
        f"DAY_FEED_ACCEPTED_CONTENT_TYPES ({configured}): {'yes' if accepted else 'NO'}"
    )


def score_text(record: LiveStateRecord) -> str:
    if record.home_score is None or record.away_score is None:
        return "no score"
    return f"{record.home_score}-{record.away_score}"


@dataclass(frozen=True)
class RawCounts:
    """What the A10 raw reader finds in the recorded body."""

    total: int
    per_league: Mapping[str, int]


def raw_counts(recorder: RecordingFetcher, result: ParseResult[LiveStateRecord]) -> RawCounts:
    """The matches in total and, per league, the records of the result that sit in that league."""
    assert recorder.body is not None, "no body was recorded"
    raw = RawResponse(
        source=Source.FLASHSCORE,
        url="recorded",
        status=200,
        headers={},
        body=recorder.body,
        fetched_at=result.fetched_at,
        elapsed_ms=0,
    )
    feed = read_raw_day_feed(raw)
    ids_of_records = {record.match_id for record in result.records}
    per_league: dict[str, int] = {}
    for key in DEFAULT_LEAGUE_KEYS:
        league = FLASHSCORE_FIXTURES_CONFIG.league(key)
        in_league = {match.aa for match in select_matches_for_league(feed.matches, league)}
        per_league[key] = len(in_league & ids_of_records)
    return RawCounts(total=len(feed.matches), per_league=per_league)


def print_report(result: ParseResult[LiveStateRecord], counts: RawCounts) -> None:
    """Counts and the first three records only: never raw data, headers or body text."""
    print(f"matches in the feed in total: {counts.total}")
    for key in DEFAULT_LEAGUE_KEYS:
        print(f"records {key}: {counts.per_league[key]}")
    print(f"records in total: {len(result.records)}, {result.skipped} skipped")
    per_status = Counter(record.status.value for record in result.records)
    print(
        "records per status: "
        + (", ".join(f"{k} {n}" for k, n in sorted(per_status.items())) or "none")
    )
    for record in result.records[:SHOWN_RECORDS]:
        print(f"  {plain(record.match_id)} {record.status.value} {score_text(record)}")


def dropped_duplicates(result: ParseResult[LiveStateRecord]) -> int:
    """How many entries the parser dropped as a duplicate id (each has one warning)."""
    return sum(1 for line in result.warnings if line.startswith(DUPLICATE_WARNING_START))


def check_all(result: ParseResult[LiveStateRecord], counts: RawCounts) -> None:
    """All checks of the smoke test."""
    for record in result.records:
        assert isinstance(record, LiveStateRecord), "a record is not a live state record"
        assert record.source is Source.FLASHSCORE, "a record is not from Flashscore"
        assert record.minute is None, "a minute was given where none is built"
    assert counts.total > 0, (
        "the raw reader found no match in the feed: a day feed with zero matches in total is "
        "not expected, so the feed may have changed"
    )
    dropped = dropped_duplicates(result)
    assert len(result.records) + result.skipped + dropped == counts.total, (
        f"{len(result.records)} records + {result.skipped} skipped + {dropped} duplicates "
        f"dropped is not the {counts.total} matches of the raw reader"
    )
    assert sum(counts.per_league.values()) == len(result.records), (
        "the records per league do not add up to the records in total"
    )


def _describe_error(error: SourceError) -> str:
    return f"{type(error).__name__}: {safe_description(error.message)}"


async def fetch_once(registry: AdapterRegistry) -> ParseResult[LiveStateRecord]:
    """The ONE request: today's day feed through the registered adapter."""
    adapter = registry.adapter(Source.FLASHSCORE, Capability.LIVE_STATE)
    if not isinstance(adapter, FlashscoreLiveStateAdapter):
        pytest.fail("the registered Flashscore live state adapter is not the expected one")
    return await adapter.fetch_live_state()


async def run_smoke(registry: AdapterRegistry, recorder: RecordingFetcher) -> None:
    error: SourceError | None = None
    result: ParseResult[LiveStateRecord] | None = None
    try:
        result = await fetch_once(registry)
    except SourceError as caught:
        error = caught
    finally:
        await registry.aclose()
    # Printed before anything can fail: the owner needs this line above all.
    print(content_type_line(recorder))
    assert recorder.calls <= 1, f"{recorder.calls} requests were made, expected exactly one"
    if error is not None:
        pytest.fail(_describe_error(error), pytrace=False)
    assert result is not None
    counts = raw_counts(recorder, result)
    print_report(result, counts)
    check_all(result, counts)
    assert recorder.calls == 1, f"{recorder.calls} requests were made, expected exactly one"


def test_flashscore_live_real_world_smoke() -> None:
    try:
        registry, recorder = smoke_registry()
    except ImpersonationError as error:
        pytest.fail(f"{type(error).__name__}: {safe_description(str(error))}", pytrace=False)
    asyncio.run(run_smoke(registry, recorder), loop_factory=asyncio.SelectorEventLoop)
