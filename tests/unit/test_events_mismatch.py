"""Events poll, A14d step 3: the GOALS-VERSUS-SCORE MISMATCH COUNTER. Offline, on made-up fakes.

The events are the 22 real events of Atletico Madrid v Betis (11 goals). The real final score
5 to 6 is an EXTERNAL HINT (the sample holds no score). Every score sequence, every vanishing goal
and every restart below is MADE UP: no real sample holds a mismatch, a disallowed goal or an event
list that changes over time. Nothing touches the network or a database.
"""

import hashlib
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

from fanfeed.scheduler import events_job
from fanfeed.sources.records import EventRecord, GoalRecord
from fanfeed.validate.event_update_types import GoalConsistencyReport
from tests.fakes.events_poll_fakes import MadeUpMatch
from tests.fakes.events_rig import Rig, load_real_events, made_up_goal, number
from tests.unit.conftest import FIXTURES

PROBLEM = "flag_goals_vs_score_problem"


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
    return load_real_events()


def problem_lines(logs: list[Any]) -> list[Any]:
    return [line for line in logs if line.get("mismatch_problem_match_ids")]


async def run_logged(rig: Rig) -> tuple[Any, list[Any]]:
    with capture_logs() as logs:
        result = await rig.run()
    return result, logs


def made_up_mismatch(match: MadeUpMatch) -> None:
    """MADE UP: the stored score says 5 to 7 while the real events add up to 5 and 6."""
    match.home_score, match.away_score = 5, 7


# --- the real match is consistent ---


async def test_the_real_events_with_the_real_final_score_5_and_6_give_no_mismatch(
    real_events: list[EventRecord],
) -> None:
    """The score 5-6 is an EXTERNAL HINT (the match ended Atletico Madrid 5, Real Betis 6)."""
    goals = [r for r in real_events if isinstance(r, GoalRecord)]
    assert (
        sum(g.team_name == "Atl. Madrid" for g in goals),
        sum(g.team_name == "Betis" for g in goals),
    ) == (5, 6)
    rig = Rig([MadeUpMatch(1, home_score=5, away_score=6)], real_events)
    for _ in range(5):
        result = await rig.run()
        assert number(result, "mismatch_counted") == 0 and PROBLEM not in result.summary
    assert rig.handler.mismatch_counters == {}


# --- the counter ---


async def test_a_mismatch_shorter_than_the_threshold_is_never_reported(
    real_events: list[EventRecord],
) -> None:
    match = MadeUpMatch(1)
    rig = Rig([match], real_events)
    made_up_mismatch(match)
    for polls in (1, 2):
        result, logs = await run_logged(rig)
        assert (
            number(result, "mismatch_counted") == 1 and number(result, "mismatch_in_problem") == 0
        )
        assert PROBLEM not in result.summary and problem_lines(logs) == []
        assert rig.handler.mismatch_counters == {"made-up-m01": polls}
    match.away_score = 6  # the score catches up
    result, logs = await run_logged(rig)
    assert number(result, "mismatch_counted") == 0 and rig.handler.mismatch_counters == {}
    assert PROBLEM not in result.summary and problem_lines(logs) == []


async def test_a_mismatch_that_lasts_the_threshold_is_reported_once_with_one_log_line(
    real_events: list[EventRecord],
) -> None:
    match = MadeUpMatch(1)
    rig = Rig([match], real_events)
    made_up_mismatch(match)
    seen: list[Any] = []
    results = []
    for _ in range(6):
        result, logs = await run_logged(rig)
        results.append(result)
        seen += problem_lines(logs)
    assert [PROBLEM in r.summary for r in results] == [False, False, True, False, False, False]
    assert number(results[2], PROBLEM) == 1
    assert [number(r, "mismatch_in_problem") for r in results] == [0, 0, 1, 1, 1, 1]
    assert [number(r, "mismatch_counted") for r in results] == [1, 1, 1, 1, 1, 1]
    assert len(seen) == 1 and seen[0]["mismatch_problem_match_ids"] == ["made-up-m01"]
    assert rig.handler.mismatch_counters == {"made-up-m01": 6}, "it keeps counting"


async def test_a_consistent_poll_or_an_unknown_score_resets_the_counter_and_it_can_report_again(
    real_events: list[EventRecord],
) -> None:
    match = MadeUpMatch(1)
    rig = Rig([match], real_events, mismatch_polls=2)
    made_up_mismatch(match)
    await rig.run()
    reported = await rig.run()
    assert number(reported, PROBLEM) == 1
    match.home_score = match.away_score = None  # MADE UP: the live pipeline lost the score
    unknown = await rig.run()
    assert number(unknown, "mismatch_counted") == 0 and number(unknown, "mismatch_in_problem") == 0
    made_up_mismatch(match)
    first = await rig.run()
    assert PROBLEM not in first.summary and number(first, "mismatch_counted") == 1
    match.away_score = 6  # consistent again
    await rig.run()
    assert rig.handler.mismatch_counters == {}
    made_up_mismatch(match)
    await rig.run()
    again = await rig.run()
    assert number(again, PROBLEM) == 1, "a new mismatch is a new report"


async def test_the_threshold_comes_from_the_setting(real_events: list[EventRecord]) -> None:
    match = MadeUpMatch(1)
    rig = Rig([match], real_events, mismatch_polls=1)
    made_up_mismatch(match)
    assert number(await rig.run(), PROBLEM) == 1


async def test_a_voided_goal_never_counts_as_a_goal(real_events: list[EventRecord]) -> None:
    """MADE UP VAR sequence: an away goal vanishes and the score goes from 5-6 to 5-5."""
    match = MadeUpMatch(1)
    rig = Rig([match], real_events, mismatch_polls=3)
    await rig.run()
    away = next(
        i for i, r in enumerate(real_events) if isinstance(r, GoalRecord) and r.team_name == "Betis"
    )
    rig.adapter.answer_all([r for i, r in enumerate(real_events) if i != away])
    match.away_score = 5
    peak = 0
    voided = 0
    for _ in range(6):
        result = await rig.run()
        voided += number(result, "voided")
        peak = max(peak, number(result, "mismatch_counted"))
        assert PROBLEM not in result.summary
    assert voided == 1, "the goal was voided by the rules"
    assert rig.handler.mismatch_counters == {}, "the voided goal is not a goal: 5 and 5 add up"
    assert peak <= 1, "at most the single poll in which the goal was still held"


async def test_the_handler_uses_the_goal_consistency_report_of_the_decision_and_nothing_else(
    real_events: list[EventRecord], monkeypatch: pytest.MonkeyPatch
) -> None:
    real = getattr(events_job, "decide_event_updates")  # noqa: B009
    scripted: list[GoalConsistencyReport | None] = []

    def with_report(*args: Any, **kwargs: Any) -> Any:
        result = real(*args, **kwargs)
        report = scripted.pop(0)
        return type(result)(
            decisions=result.decisions,
            hold_state=result.hold_state,
            counts=result.counts,
            flags=result.flags,
            consistency=report,
        )

    monkeypatch.setattr("fanfeed.scheduler.events_job.decide_event_updates", with_report)
    rig = Rig([MadeUpMatch(1)], real_events)
    bad = GoalConsistencyReport(home_goals=1, away_goals=0, home_score=2, away_score=0)
    ok = GoalConsistencyReport(home_goals=1, away_goals=0, home_score=1, away_score=0)
    unknown = GoalConsistencyReport(home_goals=1, away_goals=0, home_score=None, away_score=None)
    scripted += [bad, bad, None, bad, ok, bad, unknown, bad]
    counts = []
    for _ in range(8):
        await rig.run()
        counts.append(rig.handler.mismatch_counters.get("made-up-m01", 0))
    assert counts == [1, 2, 0, 1, 0, 1, 0, 1]


async def test_a_new_match_starts_at_zero_and_a_restart_starts_the_count_again(
    real_events: list[EventRecord],
) -> None:
    match = MadeUpMatch(1)
    rig = Rig([match], real_events)
    made_up_mismatch(match)
    await rig.run()
    await rig.run()
    assert rig.handler.mismatch_counters == {"made-up-m01": 2}
    restarted = rig.new_handler()  # a restart: the private state is gone
    assert restarted.mismatch_counters == {}
    first = await rig.run(restarted)
    assert PROBLEM not in first.summary and restarted.mismatch_counters == {"made-up-m01": 1}
    await rig.run(restarted)
    third = await rig.run(restarted)
    assert number(third, PROBLEM) == 1


async def test_the_counter_is_dropped_with_the_match_and_kept_for_a_match_not_polled(
    real_events: list[EventRecord],
) -> None:
    one, two = MadeUpMatch(1), MadeUpMatch(2)
    rig = Rig([one, two], real_events, cap=1)
    made_up_mismatch(one)
    made_up_mismatch(two)
    await rig.run()  # serves m01
    await rig.run()  # serves m02
    assert rig.handler.mismatch_counters == {"made-up-m01": 1, "made-up-m02": 1}
    await rig.run()  # serves m01 again, m02 is not polled: its count is kept
    assert rig.handler.mismatch_counters == {"made-up-m01": 2, "made-up-m02": 1}
    from fanfeed.domain.enums import MatchStatus

    two.status = MatchStatus.NOT_STARTED  # MADE UP: m02 leaves the read list
    await rig.run()
    assert set(rig.handler.mismatch_counters) == {"made-up-m01"}


async def test_a_match_that_errors_keeps_its_count_unchanged(
    real_events: list[EventRecord],
) -> None:
    from fanfeed.domain.enums import Source
    from fanfeed.domain.errors import SourceTimeoutError

    match = MadeUpMatch(1)
    rig = Rig([match], real_events)
    made_up_mismatch(match)
    await rig.run()
    rig.adapter.answers("fs-01", SourceTimeoutError(Source.FLASHSCORE, "made up"))
    await rig.run()
    assert rig.handler.mismatch_counters == {"made-up-m01": 1}


async def test_a_mismatch_never_changes_blocks_or_holds_a_decision(
    real_events: list[EventRecord],
) -> None:
    matching, mismatching = MadeUpMatch(1), MadeUpMatch(2)
    made_up_mismatch(mismatching)
    rig = Rig([matching, mismatching], real_events)
    first = await rig.run()
    assert number(first, "inserted") == 44, "both matches saved all their events"
    extra = made_up_goal(real_events)
    rig.adapter.answer_all([*real_events, extra])  # MADE UP: a new goal for both
    second = await rig.run()
    assert number(second, "inserted") == 2 and number(second, "held") == 0
    batch = rig.stores.write_batches[-1]
    assert sorted(write.match_id for write in batch) == ["made-up-m01", "made-up-m02"]
    assert type(batch[0]) is type(batch[1])
    third = await rig.run()
    assert number(third, PROBLEM) == 1
    assert number(third, "held") == 0 and number(third, "inserted") == 0
    assert {write.match_id for batch in rig.stores.write_batches for write in batch} == {
        "made-up-m01",
        "made-up-m02",
    }
