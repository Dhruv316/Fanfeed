"""CPU time of one live handler run (A12 step 2). The network is NOT included.

What is measured: the whole handler run (decision, plan, save step, summary, log check) over
fakes: a fake adapter that hands out made-up records (no parsing, no request) and a lean
in-memory store (dictionaries, no SQL, no driver). So it excludes the request, the parse of the
real 600 KB feed (measured on its own below, on the real sample) and the database driver and
server. The numbers go into docs/BUILD_LOG.md. The assertions are GENEROUS on purpose: they only
catch a change that makes a run a hundred times slower, and cannot fail on a slow machine.
All data is MADE UP.
"""

import time
from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from fanfeed.config.live_update import LiveUpdateSettings
from fanfeed.db.live_matches import LiveRowUpdate
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.pipeline.save_live import LiveStore
from fanfeed.scheduler.due_jobs import JobKey, JobKind
from fanfeed.scheduler.jobs import JobContext
from fanfeed.scheduler.live_job import LivePoll
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.live_state_parser import parse_live_states
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import LiveStateRecord
from fanfeed.validate.live_update_types import StoredLiveState
from tests.unit.day_feed_raw_helpers import LIVE_TAB, SAMPLES

S = MatchStatus
NOW = datetime(2026, 12, 13, 15, 38, 24, tzinfo=UTC)
KEY = JobKey.of(JobKind.LIVE_POLL, None, Source.FLASHSCORE)
RUNS = 20
# GENEROUS: 2 seconds of CPU for one run of 400 matches (the real number is about 1000 times less).
GENEROUS_SECONDS_PER_RUN = 2.0


class LeanStore:
    """A made-up store with plain dictionaries. Follows the `LiveStore` protocol."""

    def __init__(self, count: int) -> None:
        self.states = {
            f"m{i}": StoredLiveState(
                match_id=f"m{i}",
                status=S.LIVE,
                kickoff_utc=NOW - timedelta(hours=1),
                source=Source.FLASHSCORE,
                home_score=0,
                away_score=0,
            )
            for i in range(count)
        }
        self.mapping = {f"s{i}": f"m{i}" for i in range(count)}

    @asynccontextmanager
    async def transaction(self) -> Any:
        yield

    async def read_id_map(self, source: Source, ids: Sequence[str]) -> dict[str, str]:
        return {i: self.mapping[i] for i in ids if i in self.mapping}

    async def read_live_states(
        self, match_ids: Sequence[str], *, include_live: bool = False
    ) -> dict[str, StoredLiveState]:
        wanted = set(match_ids)
        if include_live:
            wanted |= {i for i, s in self.states.items() if s.status in (S.LIVE, S.HALF_TIME)}
        return {i: self.states[i] for i in wanted if i in self.states}

    async def apply_live_updates(self, updates: Sequence[LiveRowUpdate]) -> int:
        for update in updates:
            state = self.states[update.match_id]
            values: dict[str, Any] = {c.field.value: c.value for c in update.changes}
            self.states[update.match_id] = replace(state, **values)
        return len(updates)


class Stores:
    def __init__(self, store: LeanStore) -> None:
        self.store = store

    def open_store(self) -> AbstractAsyncContextManager[LiveStore]:
        return self._open()

    @asynccontextmanager
    async def _open(self) -> Any:
        yield self.store


class Feed:
    source = Source.FLASHSCORE

    def __init__(self, goals: int, count: int) -> None:
        self.records = tuple(
            LiveStateRecord(
                source=Source.FLASHSCORE,
                fetched_at=NOW,
                match_id=f"s{i}",
                status=S.LIVE,
                home_score=goals,
                away_score=0,
            )
            for i in range(count)
        )

    async def fetch_live_state(self, day_offset: int | str = 0) -> ParseResult[LiveStateRecord]:
        return ParseResult(
            source=Source.FLASHSCORE,
            fetched_at=NOW,
            body_sha256="0" * 64,
            records=self.records,
        )


async def measure(count: int) -> dict[str, float]:
    """CPU seconds: the first run (every match scores, so every row is written) and the mean of
    RUNS later runs (the same feed: no change, no write)."""
    store = LeanStore(count)
    feed = Feed(goals=1, count=count)
    handler = LivePoll(stores=Stores(store), adapter=feed, settings=LiveUpdateSettings())
    started = time.process_time()
    first = await handler(JobContext.from_key(KEY, NOW))
    first_cpu = time.process_time() - started
    assert first.summary["updated"] == count
    started = time.process_time()
    for step in range(1, RUNS + 1):
        later = await handler(JobContext.from_key(KEY, NOW + timedelta(seconds=15 * step)))
        assert later.summary["updated"] == 0 and later.summary["no_change"] == count
    steady_cpu = (time.process_time() - started) / RUNS
    return {"first_run": first_cpu, "steady_run": steady_cpu}


@pytest.mark.parametrize("count", [20, 400])
async def test_made_up_cpu_time_of_one_handler_run_is_small(count: int) -> None:
    numbers = await measure(count)
    print(
        f"\nSPEED handler, {count} matches in the feed, fakes, no network: "
        f"first run (all rows written) {numbers['first_run'] * 1000:.2f} ms CPU, "
        f"steady run (no change) {numbers['steady_run'] * 1000:.2f} ms CPU"
    )
    assert numbers["first_run"] < GENEROUS_SECONDS_PER_RUN
    assert numbers["steady_run"] < GENEROUS_SECONDS_PER_RUN


def test_real_cpu_time_of_parsing_the_real_live_tab_feed_once() -> None:
    path = SAMPLES / LIVE_TAB
    if not path.is_file():
        pytest.skip(f"the real sample {LIVE_TAB} is not in tests/fixtures/flashscore")
    raw = RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/day-feed",
        status=200,
        headers={"content-type": "text/plain"},
        body=path.read_bytes(),
        fetched_at=NOW,
        elapsed_ms=0,
    )
    parse_live_states(raw)  # a first call, so imports and caches are not counted
    started = time.process_time()
    for _ in range(RUNS):
        parsed = parse_live_states(raw)
    mean = (time.process_time() - started) / RUNS
    print(
        f"\nSPEED parse_live_states on the real {len(raw.body)} byte feed: "
        f"{mean * 1000:.2f} ms CPU per parse, {len(parsed.records)} records"
    )
    assert mean < GENEROUS_SECONDS_PER_RUN
