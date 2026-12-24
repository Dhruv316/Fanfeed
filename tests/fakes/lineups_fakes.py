"""Fakes for the lineups poll handler tests (A14b). Under tests/.

MADE UP: every match, id, time, error and changing sequence. The lineup RECORDS are the real
official ones of Arsenal v Manchester Utd (parsed read only by the real parser), so every made-up
match uses those two team names. The fake store applies writes to plain dictionaries in the order
the repository does (removals, updates, inserts). It proves nothing about PostgreSQL.
"""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta

from fanfeed.config.lineup_update import LineupUpdateSettings
from fanfeed.config.lineups_poll import LineupsPollSettings
from fanfeed.db.lineups_poll_matches import LineupPollMatch
from fanfeed.db.match_lineups import (
    LineupApplyCounts,
    LineupInsert,
    LineupRemoval,
    LineupUpdate,
    LineupWrite,
    StoredLineupRow,
)
from fanfeed.domain.enums import LineupRole, MatchStatus, Source
from fanfeed.scheduler.due_jobs import JobKey, JobKind
from fanfeed.scheduler.jobs import JobContext, JobResult
from fanfeed.scheduler.lineups_job import LineupsPoll
from fanfeed.sources.parsing import LineupAvailability, ParseResult
from fanfeed.sources.records import LineupEntryRecord, SourceMatchRef
from tests.fakes.runner_fakes import FakeClock
from tests.unit.lineup_update_helpers import official, result_of

KEY = JobKey.of(JobKind.LINEUPS_POLL, None, Source.FLASHSCORE)
NOW = datetime(2026, 12, 20, 15, 30, tzinfo=official().fetched_at.tzinfo)  # MADE UP
KICKOFF = NOW + timedelta(hours=1)  # MADE UP

type Answer = ParseResult[LineupEntryRecord] | Exception


def made_up(
    number: int,
    *,
    kickoff: datetime = KICKOFF,
    mapped: bool = True,
    status: MatchStatus = MatchStatus.NOT_STARTED,
) -> LineupPollMatch:
    match_id = f"m-{number:02d}"
    return LineupPollMatch(
        match_id=match_id,
        status=status,
        kickoff=kickoff,
        flashscore_match_id=f"fs{number:02d}" if mapped else None,
        home_team_id=f"{match_id}-home",
        away_team_id=f"{match_id}-away",
        home_team_name="Arsenal",
        away_team_name="Manchester Utd",
    )


def real_records() -> tuple[LineupEntryRecord, ...]:
    return official().records


def official_answer(records: tuple[LineupEntryRecord, ...] | None = None) -> Answer:
    return result_of(real_records() if records is None else records)


def predicted_answer() -> Answer:
    return result_of((), LineupAvailability.PREDICTED)


class FakeLineupStores:
    """The stores, the store and the counters in one object."""

    def __init__(self, matches: Sequence[LineupPollMatch]) -> None:
        self.matches = list(matches)
        self.rows: dict[tuple[str, str, str], StoredLineupRow] = {}
        self.match_reads = 0
        self.lineup_reads = 0
        self.write_calls = 0
        self.fail_read: Exception | None = None
        self.fail_write: Exception | None = None

    @asynccontextmanager
    async def open_store(self) -> AsyncIterator["FakeLineupStores"]:
        yield self

    async def read_poll_matches(
        self, now: datetime, lead: timedelta, grace: timedelta
    ) -> tuple[LineupPollMatch, ...]:
        self.match_reads += 1
        if self.fail_read is not None:
            raise self.fail_read
        return tuple(
            match
            for match in sorted(self.matches, key=lambda item: item.match_id)
            if match.status is MatchStatus.NOT_STARTED
            and now - grace <= match.kickoff <= now + lead
        )

    async def read_lineups(
        self, source: Source, match_ids: Sequence[str]
    ) -> dict[str, tuple[StoredLineupRow, ...]]:
        self.lineup_reads += 1
        found: dict[str, list[StoredLineupRow]] = {}
        for row in self.rows.values():
            if row.source is source and row.match_id in match_ids:
                found.setdefault(row.match_id, []).append(row)
        return {key: tuple(value) for key, value in found.items()}

    async def apply_writes(self, writes: Sequence[LineupWrite]) -> LineupApplyCounts:
        self.write_calls += 1
        if self.fail_write is not None:
            raise self.fail_write
        inserted = updated = removed = 0
        for write in sorted(
            writes,
            key=lambda w: (
                (LineupRemoval, LineupUpdate).index(type(w))
                if not isinstance(w, LineupInsert)
                else 2
            ),
        ):
            key = (write.match_id, write.team_id, write.lineup_key)
            if isinstance(write, LineupRemoval):
                del self.rows[key]
                removed += 1
            elif isinstance(write, LineupUpdate):
                changes = {change.column.value: change.value for change in write.changes}
                self.rows[key] = replace(self.rows[key], **changes)  # type: ignore[arg-type]
                updated += 1
            else:
                assert key not in self.rows
                self.rows[key] = StoredLineupRow(
                    id=f"row-{len(self.rows)}-{write.lineup_key}",
                    match_id=write.match_id,
                    team_id=write.team_id,
                    lineup_key=write.lineup_key,
                    player_name=write.player_name,
                    source_player_id=write.source_player_id,
                    role=write.role,
                    shirt_number=write.shirt_number,
                    position=write.position,
                    source=write.source,
                )
                inserted += 1
        return LineupApplyCounts(inserted=inserted, updated=updated, removed=removed)

    def of(self, match_id: str) -> list[StoredLineupRow]:
        return [row for row in self.rows.values() if row.match_id == match_id]

    def names(self, match_id: str) -> set[str]:
        return {row.player_name for row in self.of(match_id)}

    def starters(self, match_id: str) -> int:
        return sum(1 for row in self.of(match_id) if row.role is LineupRole.STARTER)


class FakeLineupsAdapter:
    """Answers by source match id. `default` serves every id without its own answer."""

    def __init__(self, default: Answer | None = None) -> None:
        self.default = predicted_answer() if default is None else default
        self.answers: dict[str, Answer] = {}
        self.requests: list[str] = []

    @property
    def source(self) -> Source:
        return Source.FLASHSCORE

    async def fetch_lineups(
        self,
        match: SourceMatchRef,
        home_team_name: str | None = None,
        away_team_name: str | None = None,
    ) -> ParseResult[LineupEntryRecord]:
        self.requests.append(match.match_id)
        answer = self.answers.get(match.match_id, self.default)
        if isinstance(answer, Exception):
            raise answer
        return answer


class Rig:
    """A handler over the fakes and a made-up clock."""

    def __init__(
        self,
        matches: Sequence[LineupPollMatch],
        *,
        default: Answer | None = None,
        **settings: object,
    ) -> None:
        self.stores = FakeLineupStores(matches)
        self.adapter = FakeLineupsAdapter(default)
        self.clock = FakeClock(NOW)
        self.settings = LineupsPollSettings(**settings)
        self.handler = self.new_handler()

    def new_handler(self) -> LineupsPoll:
        """A handler with empty private state (what a restart leaves)."""
        return LineupsPoll(
            stores=self.stores,
            adapter=self.adapter,
            poll_settings=self.settings,
            rules=LineupUpdateSettings(),
            clock=self.clock,
        )

    async def run(self, seconds: float = 0.0) -> JobResult:
        """Move the clock to NOW + `seconds` and run the handler once."""
        self.clock.advance((NOW + timedelta(seconds=seconds) - self.clock.now()).total_seconds())
        return await self.handler(JobContext.from_key(KEY, self.clock.now()))


def number(result: JobResult, name: str) -> int:
    value = result.summary.get(name, 0)
    assert isinstance(value, int)
    return value
