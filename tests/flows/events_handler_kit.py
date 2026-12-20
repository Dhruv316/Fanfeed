"""Helpers for the A14d step 4 tests of the events poll HANDLER on a real PostgreSQL.

What is REAL: the La Liga fixtures page of the real samples, loaded by the real `load_fixtures`
(A08b replay), which builds the teams, the matches and the `source_mappings`, among them the
finished match Atletico Madrid v Real Betis (Flashscore match id `tUkaf7Sj`); and its 22 real
events (11 goals, 9 substitutions, 2 cards), served by `ReplayFetcher` through the real Flashscore
events adapter and parser.

What is MADE UP, and labeled where it is used: the status, the score and the `updated_at` of the
real match (test setup by direct statements: the fixtures page holds only the plan of the match,
and no sample carries the finished state of the matches row), every extra match (they reuse the
two real teams so that the real events fit them), every event list that changes over time (built
from the real list), every error, and the clocks. The final score 5-6 is an EXTERNAL HINT.

`ProbeDatabase` is the pool as the handler sees it, counting the statements of every connection
(the read of matches, the read of events, the write statements and the write transactions).
"""

import hashlib
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest

from fanfeed.config.event_update import EventUpdateSettings
from fanfeed.config.events_poll import EventsPollSettings
from fanfeed.config.scheduler import SchedulerSettings
from fanfeed.db.pool import Database
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.scheduler.due_jobs import JobKey, JobKind
from fanfeed.scheduler.events_job import EventsPoll, build_events_poll_handler
from fanfeed.scheduler.jobs import JobContext, JobResult
from fanfeed.sources.flashscore.events_adapter import FlashscoreEventsAdapter
from fanfeed.sources.flashscore.incidents_config import build_incidents_url
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import EventRecord, SourceMatchRef
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from tests.fakes.events_poll_fakes import Call, parsed
from tests.fakes.runner_fakes import FakeClock
from tests.flows.db_kit import Conn, RealMatch, find_real_match, load_real_fixtures
from tests.flows.kit import (
    FIXTURES,
    FLASHSCORE_MATCH_ID,
    HINT_SCORE,
    hash_tree,
    samples_missing,
)
from tests.flows.kit import RealEvents as RealEvents
from tests.flows.kit import parse_real_events as parse_real_events

REAL_SAMPLE = "lineups_finished_20261207-105333.json"
LA_LIGA_PAGE = "fixtures_na_20261130-202219.html"
KEY = JobKey.of(JobKind.EVENTS_POLL, None, Source.FLASHSCORE)
# MADE UP clocks. Run 1 is at RUN_AT, each next run one planner step (15 s) later.
RUN_AT = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
STEP = timedelta(seconds=15)
FINISHED_AT = RUN_AT - timedelta(minutes=5)  # MADE UP: the real match finished 5 minutes ago
GRACE = timedelta(seconds=SchedulerSettings().window_grace_seconds)
MADE_UP_KICKOFF = datetime(2026, 12, 19, 9, 0, tzinfo=UTC)
# The A13 study: 22 real events: 11 goals (5 Atletico Madrid, 6 Betis), 9 substitutions, 2 cards.
REAL_KINDS = {"goal": 11, "substitution": 9, "card": 2}
REAL_GOALS = HINT_SCORE  # EXTERNAL HINT: Atletico Madrid 5, Real Betis 6


def at(number: int) -> datetime:
    """The runner's moment of run `number` (1 is the first)."""
    return RUN_AT + STEP * (number - 1)


def quiet(_line: str) -> None:
    return None


@pytest.fixture(scope="module", autouse=True)
def samples_stay_unchanged() -> Iterator[None]:
    """No test in a module that uses this may change a real sample (hashes before and after)."""
    if not FIXTURES.is_dir():
        pytest.skip("tests/fixtures is absent, so there are no samples to protect")
    before = hash_tree()
    yield
    assert hash_tree() == before


# ---- the made-up world ------------------------------------------------------------------------


@dataclass(frozen=True)
class MadeUp:
    """A made-up match. `source_id` is None when it has no Flashscore mapping."""

    match_id: str
    source_id: str | None


@dataclass(frozen=True)
class World:
    """The real finished match (set to finished 5-6) and the made-up matches around it."""

    real: RealMatch
    not_started: MadeUp  # MADE UP: mapped, not started
    unmapped_live: MadeUp  # MADE UP: live, NO Flashscore mapping
    old_finished: MadeUp  # MADE UP: mapped, finished two hours ago (outside the grace time)


def set_state(
    conn: Conn,
    match_id: str,
    *,
    status: MatchStatus,
    score: tuple[int, int] | None,
    updated_at: datetime,
) -> None:
    """TEST SETUP by a direct statement (the live save step would write these three columns)."""
    home, away = (None, None) if score is None else score
    conn.execute(
        "UPDATE public.matches SET status = %s, home_score = %s, away_score = %s, "
        "updated_at = %s WHERE id = %s",
        (status.value, home, away, updated_at, match_id),
    )


def set_score(conn: Conn, match_id: str, score: tuple[int, int]) -> None:
    """TEST SETUP: only the score changes (as a live poll would do); `updated_at` stays."""
    conn.execute(
        "UPDATE public.matches SET home_score = %s, away_score = %s WHERE id = %s",
        (score[0], score[1], match_id),
    )


def add_match(
    conn: Conn,
    real: RealMatch,
    tag: str,
    *,
    status: MatchStatus,
    updated_at: datetime,
    mapped: bool = True,
    score: tuple[int, int] | None = HINT_SCORE,
    kickoff_minutes: int,
) -> MadeUp:
    """MADE UP match between the two real teams (so the real events fit), with a mapping."""
    match_id = f"made-up-{tag}"
    source_id = f"MadeUp{tag.replace('-', '')}" if mapped else None
    league = conn.execute(
        "SELECT league_id FROM public.matches WHERE id = %s", (real.match_id,)
    ).fetchone()
    assert league is not None
    home, away = (None, None) if score is None else score
    conn.execute(
        "INSERT INTO public.matches (id, league_id, kickoff, home_team_id, away_team_id, status, "
        "home_score, away_score, source, updated_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'flashscore', %s)",
        (
            match_id,
            league[0],
            MADE_UP_KICKOFF + timedelta(minutes=kickoff_minutes),
            real.home_team_id,
            real.away_team_id,
            status.value,
            home,
            away,
            updated_at,
        ),
    )
    if source_id is not None:
        conn.execute(
            "INSERT INTO public.source_mappings (source, kind, source_id, match_id) "
            "VALUES ('flashscore', 'match', %s, %s)",
            (source_id, match_id),
        )
    return MadeUp(match_id, source_id)


def add_live(conn: Conn, real: RealMatch, tag: str, minutes: int) -> MadeUp:
    """MADE UP live match (mapped, score 5-6) for the planner, the order and the error tests."""
    return add_match(
        conn,
        real,
        tag,
        status=MatchStatus.LIVE,
        updated_at=RUN_AT - timedelta(seconds=30),
        kickoff_minutes=minutes,
    )


def load_real_finished(conn: Conn, url: str) -> RealMatch:
    """The real fixtures loaded, the real match set to finished 5-6 five minutes ago (TEST SETUP
    by a direct statement). Skips with a reason when a real sample is absent."""
    reason = samples_missing()
    if reason is None:
        for name in (LA_LIGA_PAGE, REAL_SAMPLE):
            if not (FIXTURES / "flashscore" / name).is_file():
                reason = f"real sample {name} is absent"
                break
    if reason is not None:
        pytest.skip(reason)
    load_real_fixtures(url)
    real = find_real_match(conn)
    set_state(
        conn, real.match_id, status=MatchStatus.FINISHED, score=HINT_SCORE, updated_at=FINISHED_AT
    )
    return real


def build_world(conn: Conn, url: str) -> World:
    """The real finished match plus three made-up matches that must never be polled."""
    real = load_real_finished(conn, url)
    return World(
        real=real,
        not_started=add_match(
            conn,
            real,
            "not-started",
            status=MatchStatus.NOT_STARTED,
            updated_at=RUN_AT - timedelta(hours=3),
            score=None,
            kickoff_minutes=10,
        ),
        unmapped_live=add_match(
            conn,
            real,
            "unmapped-live",
            status=MatchStatus.LIVE,
            updated_at=RUN_AT - timedelta(seconds=30),
            mapped=False,
            kickoff_minutes=20,
        ),
        old_finished=add_match(
            conn,
            real,
            "old-finished",
            status=MatchStatus.FINISHED,
            updated_at=RUN_AT - timedelta(hours=2),
            kickoff_minutes=30,
        ),
    )


# ---- sources ----------------------------------------------------------------------------------


def real_events_adapter() -> tuple[FlashscoreEventsAdapter, ReplayFetcher]:
    """The real events adapter on `ReplayFetcher`, serving the real sample for the real event id
    ONLY: a request for any other id is a `ReplayError`. The fetcher records every request."""
    routes = {build_incidents_url(FLASHSCORE_MATCH_ID): ReplaySelection(file_name=REAL_SAMPLE)}
    replay = ReplayFetcher(FIXTURES, Source.FLASHSCORE, routes=routes)
    return FlashscoreEventsAdapter(replay), replay


class ScriptedEvents:
    """Serves event LISTS per Flashscore match id (a raw made-up body would be a hand-built
    sample that proves nothing, so the made-up sequences are lists built from the real one).
    The last answer of a script repeats; an exception in a script is raised. Records every call."""

    source = Source.FLASHSCORE

    def __init__(self, default: Sequence[EventRecord] = ()) -> None:
        self._default: list[Sequence[EventRecord] | Exception] = [default]
        self._script: dict[str, list[Sequence[EventRecord] | Exception]] = {}
        self.calls: list[Call] = []

    def answers(self, source_id: str, *answers: Sequence[EventRecord] | Exception) -> None:
        self._script[source_id] = list(answers)

    def answer_all(self, *answers: Sequence[EventRecord] | Exception) -> None:
        self._default = list(answers)

    @property
    def requested(self) -> list[str]:
        return [call.source_match_id for call in self.calls]

    async def fetch_events(
        self,
        match: SourceMatchRef,
        home_team_name: str | None = None,
        away_team_name: str | None = None,
    ) -> ParseResult[EventRecord]:
        self.calls.append(Call(match.match_id, home_team_name, away_team_name))
        queue = self._script.get(match.match_id, self._default)
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, Exception):
            raise answer
        return parsed(answer)


# ---- counting ---------------------------------------------------------------------------------


@dataclass(slots=True)
class Probe:
    """The statements of the connections opened since the last `take`."""

    matches_reads: int = 0
    events_reads: int = 0
    write_statements: int = 0
    write_transactions: int = 0
    connections: int = 0

    def numbers(self) -> tuple[int, int, int]:
        """(reads of matches, reads of events, write transactions)."""
        return self.matches_reads, self.events_reads, self.write_transactions


def _classify(probe: Probe, text: str) -> None:
    head = text.lstrip()
    if head.startswith("SELECT m.id, m.status"):
        probe.matches_reads += 1
    elif head.startswith("SELECT id, match_id"):
        probe.events_reads += 1
    else:
        probe.write_statements += 1


@contextmanager
def _counting_cursors(conn: Any, probe: Probe) -> Iterator[None]:
    previous = conn.cursor_factory

    class CountingCursor(psycopg.AsyncCursor[Any]):
        async def execute(self, query: Any, *args: Any, **kwargs: Any) -> Any:
            _classify(probe, str(query))
            return await super().execute(query, *args, **kwargs)

    conn.cursor_factory = CountingCursor
    try:
        yield
    finally:
        conn.cursor_factory = previous


class ProbeConnection:
    """The connection as the repository uses it: `cursor` and `transaction`. Counts a transaction
    each time one is opened (the only caller is the one write of a run)."""

    def __init__(self, inner: Any, probe: Probe) -> None:
        self._inner = inner
        self._probe = probe

    def cursor(self, *args: Any, **kwargs: Any) -> Any:
        return self._inner.cursor(*args, **kwargs)

    def transaction(self) -> Any:
        self._probe.write_transactions += 1
        return self._inner.transaction()


class ProbeDatabase:
    """The pool as the handler sees it, counting what every connection does."""

    def __init__(self, inner: Database) -> None:
        self._inner = inner
        self._probe = Probe()

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[Any]:
        async with self._inner.connection() as conn:
            self._probe.connections += 1
            with _counting_cursors(conn, self._probe):
                yield ProbeConnection(conn, self._probe)

    def take(self) -> Probe:
        """The counts since the last call, then start again from zero."""
        done, self._probe = self._probe, Probe()
        return done


# ---- the handler ------------------------------------------------------------------------------


def make_handler(
    database: Any,
    adapter: Any,
    *,
    mismatch_polls: int = 3,
    cap: int = 12,
    rules: EventUpdateSettings | None = None,
    clock: FakeClock | None = None,
) -> EventsPoll:
    """The handler from its factory: the pool, the adapter and the settings."""
    return build_events_poll_handler(
        database=database,
        adapter=adapter,
        poll_settings=EventsPollSettings(
            events_max_matches_per_run=cap, events_mismatch_polls=mismatch_polls
        ),
        scheduler_settings=SchedulerSettings(),
        rules=rules if rules is not None else EventUpdateSettings(),
        clock=clock if clock is not None else FakeClock(RUN_AT),
    )


async def run_at(handler: EventsPoll, number: int) -> JobResult:
    """Run the handler as the runner would: one `JobContext` for the moment of run `number`."""
    return await handler(JobContext.from_key(KEY, at(number)))


async def run_at_moment(handler: EventsPoll, moment: datetime) -> JobResult:
    """Run the handler for an exact runner moment (a made-up clock)."""
    return await handler(JobContext.from_key(KEY, moment))


def number_of(result: JobResult, name: str) -> int:
    value = result.summary[name]
    assert isinstance(value, int)
    return value


# ---- reading the database ---------------------------------------------------------------------


def kinds_of(conn: Conn, match_id: str) -> dict[str, int]:
    rows = conn.execute(
        "SELECT type, count(*) FROM public.match_events WHERE match_id = %s GROUP BY type",
        (match_id,),
    ).fetchall()
    return {kind: int(count) for kind, count in rows}


def row_count(conn: Conn) -> int:
    row = conn.execute("SELECT count(*) FROM public.match_events").fetchone()
    assert row is not None
    return int(row[0])


def match_row(conn: Conn, match_id: str) -> tuple[Any, ...]:
    """One match row with its row version: a write by the handler would change it."""
    row = conn.execute(
        "SELECT id, status, home_score, away_score, updated_at, xmin::text "
        "FROM public.matches WHERE id = %s",
        (match_id,),
    ).fetchone()
    assert row is not None
    return tuple(row)


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
