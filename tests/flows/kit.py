"""Shared helpers for the A14c step 4 flow tests (offline and database).

What is REAL and what is MADE UP:
- REAL: the events of the finished match Atletico Madrid v Real Betis, parsed by the real
  parsers from the real samples in `tests/fixtures/flashscore` and `tests/fixtures/scores365`.
- MADE UP: every change over time (a goal missing from a list, an assist that appears, a corrected
  name or colour). No real disallowed goal and no real changing event list exists, so each such
  sequence is built here from a real record and is labeled made up where it is used.
- EXTERNAL HINT: the final score of that match, Atletico Madrid 5, Real Betis 6.

`run_loop` is the three lines of a future poll (read, decide, save) and nothing else. The poll job
itself is A14d.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fanfeed.config.event_update import EventUpdateSettings
from fanfeed.domain.enums import Source
from fanfeed.pipeline.save_events import (
    EventSaveReport,
    EventStore,
    read_stored_events,
    save_event_decisions,
)
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.events_parser import parse_match_events
from fanfeed.sources.records import EventRecord
from fanfeed.sources.scores365.events_parser import parse_scores365_match_events
from fanfeed.validate.event_update import decide_event_updates
from fanfeed.validate.event_update_types import (
    EventDecision,
    EventHoldState,
    EventUpdateResult,
    MatchContext,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
FLASHSCORE_SAMPLE = FIXTURES / "flashscore" / "lineups_finished_20261207-105333.json"
SCORES365_SAMPLE = FIXTURES / "scores365" / "match_detail_finished_20261211-103835.json"
FLASHSCORE_MATCH_ID = "tUkaf7Sj"
FETCHED_AT = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
FIRST_POLL = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
POLL_GAP = timedelta(seconds=30)
SOURCES = (Source.FLASHSCORE, Source.SCORES365)
# EXTERNAL HINT: the finished match ended Atletico Madrid 5, Real Betis 6.
HINT_SCORE = (5, 6)
DEFAULT_SETTINGS = EventUpdateSettings()


def samples_missing() -> str | None:
    """A skip reason when a real sample this module needs is absent, else None."""
    for path in (FLASHSCORE_SAMPLE, SCORES365_SAMPLE):
        if not path.is_file():
            return f"real sample {path.name} is absent from {path.parent}"
    return None


def hash_tree(root: Path = FIXTURES) -> dict[str, str]:
    """SHA-256 of every file under `root`, by relative path."""
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def poll_time(number: int) -> datetime:
    """The clock of poll `number` (1 is the first). 30 seconds apart, well inside the hold expiry
    of 300 seconds, so no hold expires unless a test asks for it."""
    return FIRST_POLL + POLL_GAP * (number - 1)


def _response(source: Source, body: bytes) -> RawResponse:
    return RawResponse(
        source=source,
        url="https://made-up.invalid/sample",
        status=200,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


@dataclass(frozen=True)
class RealEvents:
    """The 22 real events of one source and the team names exactly as that source writes them."""

    home_name: str
    away_name: str
    records: tuple[EventRecord, ...]


def parse_real_events(source: Source) -> RealEvents:
    if source is Source.FLASHSCORE:
        names = ("Atl. Madrid", "Betis")  # the names the A13 tests use
        result = parse_match_events(
            _response(source, FLASHSCORE_SAMPLE.read_bytes()),
            match_id=FLASHSCORE_MATCH_ID,
            home_team_name=names[0],
            away_team_name=names[1],
        )
    else:
        body = SCORES365_SAMPLE.read_bytes()
        game = json.loads(body)["game"]
        names = (game["homeCompetitor"]["name"], game["awayCompetitor"]["name"])
        result = parse_scores365_match_events(_response(source, body))
    return RealEvents(names[0], names[1], tuple(result.records))


def context_for(
    events: RealEvents,
    *,
    match_id: str,
    home_team_id: str,
    away_team_id: str,
    score: tuple[int, int] | None = None,
) -> MatchContext:
    """The match context for the real names; the score is the test's choice (a hint or made up)."""
    return MatchContext(
        match_id,
        home_team_id,
        away_team_id,
        events.home_name,
        events.away_name,
        None if score is None else score[0],
        None if score is None else score[1],
    )


def with_score(context: MatchContext, score: tuple[int, int] | None) -> MatchContext:
    return MatchContext(
        context.match_id,
        context.home_team_id,
        context.away_team_id,
        context.home_team_name,
        context.away_team_name,
        None if score is None else score[0],
        None if score is None else score[1],
    )


def goals_of(records: tuple[EventRecord, ...], team_name: str) -> list[EventRecord]:
    return [r for r in records if r.type.value == "goal" and r.team_name == team_name]


def without(records: tuple[EventRecord, ...], gone: EventRecord) -> list[EventRecord]:
    """MADE UP: the list a source would give if `gone` were missing from it."""
    return [record for record in records if record is not gone]


def corrected(record: EventRecord, **changes: Any) -> EventRecord:
    """MADE UP: a copy of a real record with some fields changed (validated again)."""
    return record.__class__.model_validate({**record.model_dump(), **changes})


@dataclass(frozen=True)
class LoopResult:
    report: EventSaveReport
    result: EventUpdateResult

    @property
    def decisions(self) -> tuple[EventDecision, ...]:
        return self.result.decisions

    @property
    def hold_state(self) -> EventHoldState:
        return self.result.hold_state


async def run_loop(
    store: EventStore,
    context: MatchContext,
    source: Source,
    records: Sequence[EventRecord],
    at: datetime,
    hold_state: EventHoldState,
    settings: EventUpdateSettings = DEFAULT_SETTINGS,
    *,
    complete: bool = True,
) -> LoopResult:
    """One poll of one source and one match: read, decide, save."""
    stored = await read_stored_events(store, source, context)
    result = decide_event_updates(
        context,
        stored,
        records,
        source=source,
        complete=complete,
        hold_state=hold_state,
        now=at,
        settings=settings,
    )
    report = await save_event_decisions(
        store, result.decisions, context=context, source=source, now=at, records=records
    )
    return LoopResult(report, result)
