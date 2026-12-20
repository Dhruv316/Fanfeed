"""The events poll handler CORE (A14d step 2) with a fake adapter, a fake store and a fake clock.

ALL DATA IS MADE UP except the record SHAPES: the events are the real events of the finished
match Atletico Madrid v Betis (5-6, 22 events), read from the real sample by the real parser. The
internal ids, the times and every changing sequence (a goal that vanishes, a glitch, a new goal, an
assist that appears, an empty list, a restart) are MADE UP: no real sample holds a disallowed goal
or an event list that changes over time. The SQL of the matches read is NOT run here (step 4); the
fake store follows its rule. Nothing touches the network or a database.
"""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fanfeed.config.event_update import EventUpdateSettings
from fanfeed.config.events_poll import EventsPollSettings
from fanfeed.config.scheduler import SchedulerSettings
from fanfeed.db.match_events import (
    EventColumn,
    EventColumnChange,
    EventInsert,
    EventReinstate,
    EventUpdate,
    EventVoid,
)
from fanfeed.domain.enums import EventStatus, EventType, MatchStatus, Source
from fanfeed.domain.errors import SourceTimeoutError
from fanfeed.scheduler.due_jobs import JobKey, JobKind
from fanfeed.scheduler.events_job import EventsPoll, build_events_poll_handler
from fanfeed.scheduler.jobs import JobContext, JobOutcome, JobResult
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.events_parser import parse_match_events
from fanfeed.sources.records import EventRecord, GoalRecord
from tests.fakes.events_poll_fakes import (
    NOON,
    FakeEventsAdapter,
    FakeEventsStores,
    MadeUpMatch,
)
from tests.fakes.runner_fakes import FakeClock
from tests.unit.conftest import FIXTURES, FLASHSCORE_SAMPLES

S = MatchStatus
KEY = JobKey.of(JobKind.EVENTS_POLL, None, Source.FLASHSCORE)
SAMPLE = "lineups_finished_20261207-105333.json"
SECRET = "SECRETTOKEN-8f3a"
STEP = timedelta(seconds=15)


def _tree(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture(autouse=True)
def _samples_stay_unchanged():  # type: ignore[no-untyped-def]
    before = _tree(FIXTURES)
    yield
    assert _tree(FIXTURES) == before, "a real sample file changed"


@pytest.fixture(scope="module")
def real_events() -> list[EventRecord]:
    """The 22 real events of Atletico Madrid v Betis, parsed by the real parser."""
    path = FLASHSCORE_SAMPLES / SAMPLE
    if not path.is_file():
        pytest.skip(f"real sample {SAMPLE} is absent from tests/fixtures/flashscore")
    response = RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/sample",
        status=200,
        headers={"content-type": "application/json"},
        body=path.read_bytes(),
        fetched_at=datetime(2026, 12, 8, 10, 0, tzinfo=UTC),
        elapsed_ms=0,
    )
    result = parse_match_events(
        response, match_id="tUkaf7Sj", home_team_name="Atl. Madrid", away_team_name="Betis"
    )
    assert len(result.records) == 22
    return list(result.records)


class Rig:
    """One handler over the fakes."""

    def __init__(
        self,
        matches: list[MadeUpMatch],
        events: list[EventRecord],
        *,
        cap: int = 12,
        cost: float = 0.0,
    ) -> None:
        self.clock = FakeClock(NOON)
        self.stores = FakeEventsStores(matches=matches)
        self.adapter = FakeEventsAdapter(self.stores, events, clock=self.clock, cost_seconds=cost)
        self.scheduler = SchedulerSettings()
        self.poll_settings = EventsPollSettings(events_max_matches_per_run=cap)
        self.rules = EventUpdateSettings()
        self.handler = self.new_handler()
        self.step = 0

    def new_handler(self) -> EventsPoll:
        return EventsPoll(
            stores=self.stores,
            adapter=self.adapter,
            scheduler_settings=self.scheduler,
            poll_settings=self.poll_settings,
            rules=self.rules,
            clock=self.clock,
        )

    async def run(self, handler: EventsPoll | None = None) -> JobResult:
        """One run, 15 s after the one before (the made-up planner step)."""
        context = JobContext.from_key(KEY, NOON + STEP * self.step)
        self.step += 1
        return await (handler or self.handler)(context)


def one_match() -> list[MadeUpMatch]:
    return [MadeUpMatch(1)]


def number(result: JobResult, name: str) -> int:
    value = result.summary[name]
    assert isinstance(value, int)
    return value


def goal_without_assist(events: list[EventRecord]) -> int:
    return next(
        i
        for i, r in enumerate(events)
        if isinstance(r, GoalRecord) and r.assist_player_name is None
    )


def made_up_goal(events: list[EventRecord]) -> EventRecord:
    return events[0].model_copy(
        update={
            "minute": 95,
            "player_name": "Made Up Player",
            "assist_player_name": None,
            "source_event_id": "made-up-incident",
        }
    )


# --- first poll, second poll, new goal, assist ------------------------------------------------


async def test_first_poll_inserts_the_events_and_a_second_identical_poll_writes_nothing(
    real_events: list[EventRecord],
) -> None:
    rig = Rig(one_match(), real_events)
    first = await rig.run()
    assert first.outcome is JobOutcome.OK
    assert number(first, "inserted") == 22 and number(first, "write_transactions") == 1
    assert len(rig.stores.write_batches) == 1 and len(rig.stores.write_batches[0]) == 22
    assert len(rig.stores.events.rows) == 22
    assert {row.status for row in rig.stores.events.rows.values()} == {EventStatus.VALID}
    second = await rig.run()
    assert number(second, "no_change") == 22 and number(second, "inserted") == 0
    assert number(second, "write_transactions") == 0
    assert len(rig.stores.write_batches) == 1, "the second poll wrote nothing"


async def test_a_new_goal_is_inserted_alone(real_events: list[EventRecord]) -> None:
    rig = Rig(one_match(), real_events)
    await rig.run()
    rig.adapter.answer_all([*real_events, made_up_goal(real_events)])  # MADE UP new goal
    result = await rig.run()
    assert number(result, "inserted") == 1 and number(result, "no_change") == 22
    (batch,) = rig.stores.write_batches[1:]
    assert len(batch) == 1 and isinstance(batch[0], EventInsert)
    assert (
        batch[0].player_name == "Made Up Player" and batch[0].source_event_id == "made-up-incident"
    )
    assert len(rig.stores.events.rows) == 23


async def test_an_assist_that_appears_updates_that_column_only(
    real_events: list[EventRecord],
) -> None:
    rig = Rig(one_match(), real_events)
    await rig.run()
    index = goal_without_assist(real_events)
    changed = list(real_events)
    changed[index] = real_events[index].model_copy(
        update={"assist_player_name": "Made Up Assist"}  # MADE UP: the real goal has no assist
    )
    rig.adapter.answer_all(changed)
    result = await rig.run()
    assert number(result, "updated") == 1 and number(result, "inserted") == 0
    assert result.summary["flag_event_corrected"] == 1
    (batch,) = rig.stores.write_batches[1:]
    (write,) = batch
    assert isinstance(write, EventUpdate)
    assert write.changes == (EventColumnChange(EventColumn.ASSIST_PLAYER_NAME, "Made Up Assist"),)


# --- vanishing events, glitches, empty lists, restart -----------------------------------------


async def test_a_vanished_goal_is_held_then_voided_and_stays_stored(
    real_events: list[EventRecord],
) -> None:
    rig = Rig(one_match(), real_events)
    await rig.run()
    index = next(i for i, r in enumerate(real_events) if r.type is EventType.GOAL)
    without = [r for i, r in enumerate(real_events) if i != index]  # MADE UP removal
    rig.adapter.answer_all(without)
    held = await rig.run()
    assert number(held, "held") == 1 and number(held, "voided") == 0
    assert held.summary["flag_event_vanished"] == 1
    assert len(rig.stores.write_batches) == 1, "a held decision is never written"
    voided = await rig.run()
    assert number(voided, "voided") == 1 and number(voided, "held") == 0
    (void,) = rig.stores.write_batches[1]
    assert isinstance(void, EventVoid)
    assert len(rig.stores.events.rows) == 22, "never deleted"
    statuses = [row.status for row in rig.stores.events.rows.values()]
    assert statuses.count(EventStatus.VOIDED) == 1
    assert not rig.handler.hold_state.holds


async def test_a_one_poll_glitch_writes_nothing_at_all(real_events: list[EventRecord]) -> None:
    rig = Rig(one_match(), real_events)
    await rig.run()
    rig.adapter.answer_all(real_events[1:])  # MADE UP: one event missing for one poll
    glitch = await rig.run()
    assert number(glitch, "held") == 1
    rig.adapter.answer_all(real_events)
    back = await rig.run()
    assert number(back, "held") == 0 and number(back, "voided") == 0
    assert back.summary["flag_hold_cleared"] == 1
    assert len(rig.stores.write_batches) == 1, "only the first poll wrote"
    assert not rig.handler.hold_state.holds


async def test_an_empty_list_with_stored_events_never_voids_however_often(
    real_events: list[EventRecord],
) -> None:
    rig = Rig(one_match(), real_events)
    await rig.run()
    rig.adapter.answer_all([])  # MADE UP: the source answers with no event at all
    results = [await rig.run() for _ in range(8)]
    assert all(number(r, "voided") == 0 and number(r, "write_transactions") == 0 for r in results)
    assert number(results[-1], "held") == 22
    assert len(rig.stores.write_batches) == 1
    assert {row.status for row in rig.stores.events.rows.values()} == {EventStatus.VALID}


async def test_a_new_handler_in_the_middle_of_a_hold_applies_nothing_early(
    real_events: list[EventRecord],
) -> None:
    rig = Rig(one_match(), real_events)
    await rig.run()
    without = real_events[1:]  # MADE UP removal
    rig.adapter.answer_all(without)
    await rig.run()  # held by the first handler
    restarted = rig.new_handler()  # a restart: the hold state and the position are gone
    assert not restarted.hold_state.holds
    again = await rig.run(restarted)
    assert number(again, "held") == 1 and number(again, "voided") == 0
    assert len(rig.stores.write_batches) == 1, "nothing was applied early"
    final = await rig.run(restarted)
    assert number(final, "voided") == 1
    assert isinstance(rig.stores.write_batches[1][0], EventVoid)


# --- requests ----------------------------------------------------------------------------------


async def test_one_request_per_match_per_run_one_at_a_time_and_no_connection_held(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(i) for i in range(1, 6)], real_events)
    result = await rig.run()
    assert [call.source_match_id for call in rig.adapter.calls] == [f"fs-0{i}" for i in range(1, 6)]
    assert rig.adapter.max_in_flight == 1
    assert rig.adapter.stores_open_during_calls == [0] * 5, "no database connection while waiting"
    assert number(result, "polled") == 5 and number(result, "requests") == 5


async def test_an_adapter_error_is_isolated_with_no_retry_and_no_write_for_that_match(
    real_events: list[EventRecord],
) -> None:
    """Step 3 replaced the TEMPORARY step 2 behavior (the error used to propagate and fail the run).

    Now the error is counted for its match only: no retry, nothing written or held for that
    match, the other match is served. The full rules are in test_events_isolation.py.
    """
    rig = Rig([MadeUpMatch(1), MadeUpMatch(2)], real_events)
    await rig.run()
    calls_before = len(rig.adapter.calls)
    rows_before = {k: v for k, v in rig.stores.events.rows.items() if k[0] == "made-up-m02"}
    boom = SourceTimeoutError(Source.FLASHSCORE, "made up timeout")
    rig.adapter.answers("fs-02", boom)
    rig.adapter.answers("fs-01", real_events[1:])  # would be held: kept for m01 only
    result = await rig.run()
    assert number(result, "errors_timeout") == 1 and number(result, "polled") == 1
    assert len(rig.adapter.calls) - calls_before == 2, "one request per match, no retry"
    assert {h.match_id for h in rig.handler.hold_state.holds} == {"made-up-m01"}
    assert {k: v for k, v in rig.stores.events.rows.items() if k[0] == "made-up-m02"} == rows_before


# --- round-robin, budget, cap ------------------------------------------------------------------


async def test_round_robin_serves_every_match_over_several_runs(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(i) for i in range(1, 6)], real_events, cap=2)
    served: list[list[str]] = []
    for _ in range(5):
        before = len(rig.adapter.calls)
        result = await rig.run()
        served.append([c.source_match_id for c in rig.adapter.calls[before:]])
        assert number(result, "due") == 5 and number(result, "polled") == 2
        assert number(result, "skipped_cap") == 3
    assert served == [
        ["fs-01", "fs-02"],
        ["fs-03", "fs-04"],
        ["fs-05", "fs-01"],
        ["fs-02", "fs-03"],
        ["fs-04", "fs-05"],
    ]
    flat = [match for run in served for match in run]
    assert {flat.count(f"fs-0{i}") for i in range(1, 6)} == {2}, "none starves"


async def test_a_run_stops_at_its_time_budget_and_the_next_continues_there(
    real_events: list[EventRecord],
) -> None:
    # Made up: every request takes 5 s of the fake clock; the budget is 80 % of 15 s = 12 s.
    rig = Rig([MadeUpMatch(i) for i in range(1, 7)], real_events, cost=5.0)
    first = await rig.run()
    assert [c.source_match_id for c in rig.adapter.calls] == ["fs-01", "fs-02", "fs-03"]
    assert number(first, "polled") == 3 and number(first, "skipped_budget") == 3
    assert number(first, "skipped_cap") == 0
    second = await rig.run()
    assert [c.source_match_id for c in rig.adapter.calls[3:6]] == ["fs-04", "fs-05", "fs-06"]
    assert number(second, "polled") == 3


async def test_a_slow_request_still_leaves_one_request_per_run(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(i) for i in range(1, 4)], real_events, cost=100.0)
    result = await rig.run()
    assert number(result, "polled") == 1 and number(result, "skipped_budget") == 2


async def test_live_matches_are_served_before_finished_ones(real_events: list[EventRecord]) -> None:
    matches = [
        MadeUpMatch(1, S.FINISHED, NOON),
        MadeUpMatch(2, S.HALF_TIME),
        MadeUpMatch(3, S.LIVE),
        MadeUpMatch(4, S.FINISHED, NOON),
    ]
    rig = Rig(matches, real_events, cap=3)
    await rig.run()
    assert [c.source_match_id for c in rig.adapter.calls] == ["fs-02", "fs-03", "fs-01"]
    await rig.run()  # live group starts after fs-03 (wraps to fs-02); grace group after fs-01
    assert [c.source_match_id for c in rig.adapter.calls[3:]] == ["fs-02", "fs-03", "fs-04"]


async def test_a_match_that_leaves_the_read_list_loses_its_position_and_hold_state(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(1), MadeUpMatch(2, S.FINISHED, NOON)], real_events)
    await rig.run()
    assert rig.handler.position.live == "made-up-m01"
    assert rig.handler.position.grace == "made-up-m02"
    rig.adapter.answers("fs-02", real_events[1:])  # MADE UP: an event vanishes in match 2
    await rig.run()
    assert [h.match_id for h in rig.handler.hold_state.holds] == ["made-up-m02"]
    rig.stores.matches[1].status = S.POSTPONED  # leaves the read list
    result = await rig.run()
    assert number(result, "due") == 1
    assert rig.handler.position.grace is None, "the position of the match is dropped"
    assert not rig.handler.hold_state.holds, "and so is its hold state"
    assert rig.handler.position.live == "made-up-m01"


async def test_a_match_that_is_due_but_not_polled_keeps_its_hold(
    real_events: list[EventRecord],
) -> None:
    rig = Rig([MadeUpMatch(1), MadeUpMatch(2)], real_events, cap=1)
    await rig.run()  # polls match 1 (inserts)
    await rig.run()  # polls match 2 (inserts)
    rig.adapter.answers("fs-01", real_events[1:])  # MADE UP removal in match 1
    await rig.run()  # polls match 1: held
    await rig.run()  # polls match 2 only
    assert [h.match_id for h in rig.handler.hold_state.holds] == ["made-up-m01"]


# --- what is not polled ------------------------------------------------------------------------


async def test_not_started_unmapped_and_old_finished_matches_are_not_polled(
    real_events: list[EventRecord],
) -> None:
    grace = timedelta(seconds=SchedulerSettings().window_grace_seconds)
    matches = [
        MadeUpMatch(1, S.NOT_STARTED),
        MadeUpMatch(2, S.LIVE, mapped=False),
        MadeUpMatch(3, S.FINISHED, NOON - grace - timedelta(seconds=1)),
        MadeUpMatch(4, S.FINISHED, NOON - grace),
        MadeUpMatch(5, S.POSTPONED),
        MadeUpMatch(6, S.LIVE),
    ]
    rig = Rig(matches, real_events)
    result = await rig.run()
    assert sorted(c.source_match_id for c in rig.adapter.calls) == ["fs-04", "fs-06"]
    assert number(result, "due") == 2
    assert rig.stores.match_reads == [(NOON, grace)], "the planner's grace time is the one used"


async def test_nothing_due_means_one_read_and_no_request_no_event_read_no_write() -> None:
    rig = Rig([MadeUpMatch(1, S.NOT_STARTED)], [])
    result = await rig.run()
    assert number(result, "due") == 0 and number(result, "polled") == 0
    assert len(rig.stores.match_reads) == 1 and rig.stores.event_reads == 0
    assert rig.adapter.calls == [] and rig.stores.write_batches == []


# --- queries ------------------------------------------------------------------------------------


@pytest.mark.parametrize("count", [2, 12])
async def test_the_queries_per_run_do_not_depend_on_the_number_of_matches(
    count: int, real_events: list[EventRecord]
) -> None:
    rig = Rig([MadeUpMatch(i) for i in range(1, count + 1)], real_events)
    first = await rig.run()
    assert number(first, "polled") == count and number(first, "inserted") == 22 * count
    assert len(rig.stores.match_reads) == 1
    assert rig.stores.event_reads == 1
    assert len(rig.stores.write_batches) == 1, "one write transaction for all matches"
    print(
        f"queries per run, {count} matches: matches read 1, events read 1, "
        f"write transactions {len(rig.stores.write_batches)}"
    )
    again = await rig.run()
    assert number(again, "polled") == count and number(again, "no_change") == 22 * count
    assert len(rig.stores.match_reads) == 2 and rig.stores.event_reads == 2
    assert len(rig.stores.write_batches) == 1, "a run where nothing changed writes nothing"
    assert number(again, "write_transactions") == 0


# --- team names ---------------------------------------------------------------------------------


async def test_the_official_team_names_are_passed_even_when_an_alias_differs(
    real_events: list[EventRecord],
) -> None:
    # MADE UP: the team has the official name "Atl. Madrid" and a second Flashscore alias. The
    # alias is not in the data the handler reads, and the official name is what the adapter gets.
    match = MadeUpMatch(1, home_name="Atl. Madrid", away_name="Betis")
    rig = Rig([match], real_events)
    await rig.run()
    (call,) = rig.adapter.calls
    assert (call.home_team_name, call.away_team_name) == ("Atl. Madrid", "Betis")
    assert call.home_team_name != "Atletico Madrid"  # an alias spelling would be another text


# --- summary, safety ----------------------------------------------------------------------------


async def test_the_summary_holds_only_counts_and_flag_codes(real_events: list[EventRecord]) -> None:
    secret_names = [r.player_name for r in real_events if isinstance(r, GoalRecord)]
    matches = [
        MadeUpMatch(1, home_name=f"{SECRET} Home", away_name=f"{SECRET} Away"),
        MadeUpMatch(2),
    ]
    rig = Rig(matches, [])
    # MADE UP records that carry the secret teams' names are not needed: the team names of the
    # records of match 1 must equal the passed names, so match 1 is answered with no event.
    rig.adapter.answers("fs-02", real_events)
    await rig.run()
    rig.adapter.answers("fs-02", real_events[1:])
    result = await rig.run()
    text = json.dumps(dict(result.summary), sort_keys=True)
    assert "flag_event_vanished" in text
    assert all(isinstance(v, int) for v in result.summary.values())
    for forbidden in [SECRET, "http", "Betis", "Atl.", *[n for n in secret_names if n]]:
        assert forbidden not in text
    assert result.errors == ()
    for name in result.summary:
        assert name.replace("_", "").isalnum()


async def test_the_handler_never_deletes_creates_or_writes_a_held_decision(
    real_events: list[EventRecord],
) -> None:
    rig = Rig(one_match(), real_events)
    await rig.run()
    rig.adapter.answer_all(real_events[2:])  # MADE UP: two events vanish
    await rig.run()
    await rig.run()
    rig.adapter.answer_all(real_events)
    await rig.run()
    await rig.run()
    writes = [write for batch in rig.stores.write_batches for write in batch]
    kinds = [type(write) for write in writes]
    assert kinds == [EventInsert] * 22 + [EventVoid] * 2 + [EventReinstate] * 2
    assert {write.match_id for write in writes} == {"made-up-m01"}
    assert len(rig.stores.events.rows) == 22, "nothing is deleted"
    assert len(rig.stores.write_batches) == 3, "the two holds before each change wrote nothing"


async def test_the_same_fakes_and_clock_give_the_same_result(
    real_events: list[EventRecord],
) -> None:
    async def sequence() -> list[dict[str, int | str]]:
        rig = Rig([MadeUpMatch(i) for i in range(1, 5)], real_events, cap=3, cost=2.0)
        out = [dict((await rig.run()).summary)]
        rig.adapter.answers("fs-02", real_events[1:])
        out += [dict((await rig.run()).summary) for _ in range(3)]
        return out

    assert await sequence() == await sequence()


# --- the factory ---------------------------------------------------------------------------------


async def test_the_factory_builds_the_handler_from_the_pool_the_adapter_and_the_settings(
    real_events: list[EventRecord],
) -> None:
    rig = Rig(one_match(), real_events)

    class Pool:
        def connection(self):  # type: ignore[no-untyped-def]
            raise AssertionError("nothing is opened when the handler is built")

    handler = build_events_poll_handler(
        database=Pool(),
        adapter=rig.adapter,
        poll_settings=EventsPollSettings(events_max_matches_per_run=3),
        scheduler_settings=SchedulerSettings(),
        rules=EventUpdateSettings(),
        clock=rig.clock,
    )
    assert isinstance(handler, EventsPoll)
    assert not handler.hold_state.holds and handler.position.live is None


async def test_a_handler_for_another_source_is_refused() -> None:
    rig = Rig(one_match(), [])

    class Other:
        source = Source.SCORES365

    with pytest.raises(ValueError, match="Flashscore"):
        EventsPoll(
            stores=rig.stores,
            adapter=Other(),  # type: ignore[arg-type]
            scheduler_settings=rig.scheduler,
            poll_settings=rig.poll_settings,
            rules=rig.rules,
            clock=rig.clock,
        )


def test_the_handler_is_used_only_by_the_wiring_and_the_run_command() -> None:
    """Step 3 registers it: only the two wirings (and the health type import) may name it."""
    root = Path(__file__).resolve().parents[2] / "src" / "fanfeed"
    users = {
        str(path.relative_to(root)).replace("\\", "/")
        for path in root.rglob("*.py")
        if path.name != "events_job.py" and ("events_job" in path.read_text(encoding="utf-8"))
    }
    assert users == {
        "scheduler/health_report.py",
        "scheduler/run_command.py",
        "scheduler/service_wiring.py",
    }
