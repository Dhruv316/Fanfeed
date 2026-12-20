"""Measurements of the events poll handler with fakes (A14d step 4). Run with `-s` for the numbers.

They assert only loose bounds, so a slow machine does not fail them; the numbers go to
docs/BUILD_LOG.md. Everything is offline: made-up matches, a made-up clock, no network, no
database (the statement counts of the real database are measured in the integration tests). Each
request PARSES the real events response (the 22 real events of Atletico Madrid v Betis, the
only real events response, 68,182 bytes) with the real parser: the parse is inside the CPU number,
the network is not.
"""

import asyncio
import time
from collections.abc import Sequence
from datetime import UTC, datetime

import pytest

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.events_parser import parse_match_events
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import EventRecord, SourceMatchRef
from tests.fakes.events_poll_fakes import MadeUpMatch
from tests.fakes.events_rig import SAMPLE, Rig, load_real_events, number
from tests.unit.conftest import FLASHSCORE_SAMPLES

RUNS = 40


class ParsingAdapter:
    """Every request parses the real events response again (as a real request would)."""

    source = Source.FLASHSCORE

    def __init__(self) -> None:
        path = FLASHSCORE_SAMPLES / SAMPLE
        if not path.is_file():
            pytest.skip(f"real sample {SAMPLE} is absent from tests/fixtures/flashscore")
        self._body = path.read_bytes()
        self.requests = 0

    async def fetch_events(
        self,
        match: SourceMatchRef,
        home_team_name: str | None = None,
        away_team_name: str | None = None,
    ) -> ParseResult[EventRecord]:
        self.requests += 1
        response = RawResponse(
            source=Source.FLASHSCORE,
            url="https://made-up.invalid/sample",
            status=200,
            headers={"content-type": "application/json"},
            body=self._body,
            fetched_at=datetime(2026, 12, 19, 11, 59, tzinfo=UTC),
            elapsed_ms=0,
        )
        return parse_match_events(
            response,
            match_id="tUkaf7Sj",
            home_team_name=home_team_name or "Atl. Madrid",
            away_team_name=away_team_name or "Betis",
        )


def measure(count: int) -> tuple[float, float, int, int, int, int]:
    """(CPU ms of the first run, CPU ms per later run, reads of matches, reads of events,
    write transactions of the first run, write transactions of the later runs) for `count`
    live matches."""
    events: Sequence[EventRecord] = load_real_events()
    rig = Rig([MadeUpMatch(index=i) for i in range(count)], list(events))
    adapter = ParsingAdapter()
    rig.adapter = adapter  # type: ignore[assignment]
    rig.handler = rig.new_handler()

    async def go() -> tuple[float, float, int, int, int, int]:
        start = time.process_time()
        first = await rig.run()
        first_ms = (time.process_time() - start) * 1000
        assert number(first, "inserted") == 22 * count
        first_writes = len(rig.stores.write_batches)
        reads = (len(rig.stores.match_reads), rig.stores.event_reads)
        start = time.process_time()
        for _ in range(RUNS):
            later = await rig.run()
            assert number(later, "inserted") == 0
        later_ms = (time.process_time() - start) * 1000 / RUNS
        assert adapter.requests == count * (RUNS + 1)
        return (
            first_ms,
            later_ms,
            reads[0],
            reads[1],
            first_writes,
            len(rig.stores.write_batches) - first_writes,
        )

    return asyncio.run(go())


@pytest.mark.parametrize("count", [2, 12])
def test_cpu_and_queries_per_run(count: int) -> None:
    first_ms, later_ms, match_reads, event_reads, first_writes, later_writes = measure(count)
    print(
        f"EVENTS HANDLER {count} matches: first run {first_ms:.1f} ms CPU (all inserted), "
        f"later run {later_ms:.1f} ms CPU (nothing to write); first run: {match_reads} read of "
        f"matches, {event_reads} read of events, {first_writes} write transaction(s); later runs: "
        f"{later_writes} write transactions in {RUNS} runs"
    )
    assert (match_reads, event_reads, first_writes, later_writes) == (1, 1, 1, 0)
    assert first_ms < 2000 and later_ms < 2000
