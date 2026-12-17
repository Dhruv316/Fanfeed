"""The runner supervisor (A12a step 1): delay, restart with back-off, clean stop, safe logs.

Runners, clocks and the status are MADE UP. Stop timings are tiny so no test waits.
"""

import asyncio

import pytest
from structlog.testing import capture_logs

from fanfeed.domain.errors import DatabaseError
from fanfeed.scheduler.service_status import SchedulerState, SchedulerStatusHolder
from fanfeed.scheduler.supervisor import (
    RESTART_BACKOFF_BASE_SECONDS,
    RESTART_BACKOFF_CAP_SECONDS,
    STABLE_RUN_SECONDS,
    RunnerSupervisor,
    restart_delays,
)
from tests.fakes.runner_fakes import FakeClock
from tests.fakes.service_fakes import (
    GatedClock,
    RecordingClock,
    ScriptedFactory,
    wait_until,
)


def make_supervisor(
    factory: ScriptedFactory,
    clock: FakeClock,
    *,
    delay: float = 10.0,
    secrets: tuple[str, ...] = (),
) -> tuple[RunnerSupervisor, SchedulerStatusHolder]:
    status = SchedulerStatusHolder(SchedulerState.STARTING)
    supervisor = RunnerSupervisor(
        factory=factory,
        status=status,
        clock=clock,
        start_delay_seconds=delay,
        stop_grace_seconds=0.0,
        stop_margin_seconds=0.05,
        force_wait_seconds=0.05,
        secrets=secrets,
    )
    return supervisor, status


# ---- the back-off rule itself ----------------------------------------------------------------


def test_the_delays_double_and_stop_at_five_minutes() -> None:
    assert restart_delays(9) == [5.0, 10.0, 20.0, 40.0, 80.0, 160.0, 300.0, 300.0, 300.0]
    assert RESTART_BACKOFF_BASE_SECONDS == 5.0
    assert RESTART_BACKOFF_CAP_SECONDS == 300.0


# ---- the start delay -------------------------------------------------------------------------


async def test_no_runner_is_built_before_the_delay_has_passed() -> None:
    events: list[str] = []
    factory = ScriptedFactory(events, "block")
    clock = GatedClock()
    supervisor, status = make_supervisor(factory, clock, delay=10.0)
    supervisor.start()
    await wait_until(lambda: clock.requested == [10.0])
    for _ in range(50):
        await asyncio.sleep(0)
    assert factory.runners == []
    assert status.read().state is SchedulerState.STARTING
    clock.release()
    await wait_until(lambda: len(factory.runners) == 1)
    assert status.read().state is SchedulerState.RUNNING
    await supervisor.stop()


async def test_a_stop_during_the_delay_builds_no_runner() -> None:
    events: list[str] = []
    factory = ScriptedFactory(events, "block")
    clock = GatedClock()
    supervisor, status = make_supervisor(factory, clock, delay=10.0)
    supervisor.start()
    await wait_until(lambda: clock.requested == [10.0])
    await supervisor.stop()
    assert factory.runners == []
    assert status.read().state is SchedulerState.STOPPING


# ---- supervision -----------------------------------------------------------------------------


async def test_a_crashing_runner_is_restarted_with_doubling_delays_capped_at_five_minutes() -> None:
    events: list[str] = []
    factory = ScriptedFactory(events, "crash")
    clock = RecordingClock()
    supervisor, status = make_supervisor(factory, clock, delay=10.0)
    supervisor.start()
    await wait_until(lambda: len(factory.runners) >= 10)
    await supervisor.stop()
    waits = clock.requested[1:10]  # the first sleep is the start delay
    assert clock.requested[0] == 10.0
    assert waits == restart_delays(9)
    assert waits[-1] == 300.0
    assert max(clock.requested[1:]) == 300.0


async def test_the_restart_count_and_state_are_visible() -> None:
    events: list[str] = []
    factory = ScriptedFactory(events, "crash", "crash", "crash", "block")
    clock = RecordingClock()
    supervisor, status = make_supervisor(factory, clock)
    supervisor.start()
    await wait_until(
        lambda: status.read().state is SchedulerState.RUNNING and len(factory.runners) == 4
    )
    assert status.read().restarts == 3
    await supervisor.stop()
    assert status.read().restarts == 3
    assert status.read().state is SchedulerState.STOPPING


async def test_the_state_is_restarting_while_it_waits_for_the_next_runner() -> None:
    events: list[str] = []
    factory = ScriptedFactory(events, "crash", "block")
    clock = GatedClock()
    supervisor, status = make_supervisor(factory, clock, delay=0.0)
    supervisor.start()
    await wait_until(lambda: clock.requested == [0.0])
    clock.release()
    await wait_until(lambda: status.read().state is SchedulerState.RESTARTING)
    await wait_until(lambda: clock.requested == [0.0, 5.0])
    assert status.read().restarts == 1
    clock.release()
    await wait_until(lambda: status.read().state is SchedulerState.RUNNING)
    await supervisor.stop()


async def test_a_runner_that_returns_without_a_stop_is_restarted() -> None:
    events: list[str] = []
    factory = ScriptedFactory(events, "return", "block")
    supervisor, status = make_supervisor(factory, RecordingClock())
    supervisor.start()
    await wait_until(lambda: len(factory.runners) == 2)
    assert status.read().restarts == 1
    await supervisor.stop()


async def test_a_factory_that_raises_is_a_crash_and_is_retried() -> None:
    events: list[str] = []
    factory = ScriptedFactory(events, "block")
    factory.fail_with = RuntimeError("made-up: cannot build")
    clock = RecordingClock()
    supervisor, status = make_supervisor(factory, clock)
    supervisor.start()
    await wait_until(lambda: status.read().restarts >= 2)
    factory.fail_with = None
    await wait_until(lambda: len(factory.runners) == 1)
    assert clock.requested[1:3] == [5.0, 10.0]
    await supervisor.stop()


async def test_a_long_run_starts_the_back_off_over() -> None:
    events: list[str] = []
    clock = RecordingClock()
    factory = ScriptedFactory(events, "crash", clock=clock, run_seconds=STABLE_RUN_SECONDS + 1)
    supervisor, status = make_supervisor(factory, clock, delay=0.0)
    supervisor.start()
    await wait_until(lambda: len(factory.runners) >= 4)
    await supervisor.stop()
    # Every run lasted longer than five minutes, so every wait is the base again.
    assert set(clock.requested[1:4]) == {RESTART_BACKOFF_BASE_SECONDS}


async def test_the_last_tick_of_the_runner_is_in_the_status_even_after_it_ended() -> None:
    from datetime import UTC, datetime

    events: list[str] = []
    factory = ScriptedFactory(events, "block")
    supervisor, status = make_supervisor(factory, RecordingClock(), delay=0.0)
    assert status.read().last_tick_at is None
    supervisor.start()
    await wait_until(lambda: len(factory.runners) == 1)
    moment = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)
    factory.runners[0].tick = moment
    assert status.read().last_tick_at == moment
    await supervisor.stop()
    assert status.read().last_tick_at == moment


async def test_start_twice_is_an_error() -> None:
    supervisor, _ = make_supervisor(ScriptedFactory([], "block"), GatedClock())
    supervisor.start()
    with pytest.raises(RuntimeError, match="already"):
        supervisor.start()
    await supervisor.stop()


# ---- stopping --------------------------------------------------------------------------------


async def test_a_stop_asks_the_runner_once_and_waits_for_it() -> None:
    events: list[str] = []
    factory = ScriptedFactory(events, "block")
    supervisor, _ = make_supervisor(factory, RecordingClock(), delay=0.0)
    supervisor.start()
    await wait_until(lambda: "runner.run" in events)
    await supervisor.stop()
    runner = factory.runners[0]
    assert runner.stop_calls == 1
    assert events[-2:] == ["runner.stop_requested", "runner.fetchers_closed"]
    assert not runner.cancelled


async def test_a_runner_that_ignores_the_first_stop_gets_the_prompt_stop() -> None:
    events: list[str] = []
    factory = ScriptedFactory(events, "block", ignore_stops=1)
    supervisor, _ = make_supervisor(factory, RecordingClock(), delay=0.0)
    supervisor.start()
    await wait_until(lambda: "runner.run" in events)
    await supervisor.stop()
    runner = factory.runners[0]
    assert runner.stop_calls == 2
    assert not runner.cancelled


async def test_a_runner_that_ignores_every_stop_is_cancelled() -> None:
    events: list[str] = []
    factory = ScriptedFactory(events, "block", ignore_stops=99)
    supervisor, _ = make_supervisor(factory, RecordingClock(), delay=0.0)
    supervisor.start()
    await wait_until(lambda: "runner.run" in events)
    await supervisor.stop()
    runner = factory.runners[0]
    assert runner.stop_calls == 2
    assert runner.cancelled


async def test_a_stop_during_the_back_off_wait_ends_at_once() -> None:
    events: list[str] = []
    factory = ScriptedFactory(events, "crash")
    clock = GatedClock()
    supervisor, status = make_supervisor(factory, clock, delay=0.0)
    supervisor.start()
    await wait_until(lambda: clock.requested == [0.0])
    clock.release()
    await wait_until(lambda: status.read().state is SchedulerState.RESTARTING)
    await supervisor.stop()
    assert len(factory.runners) == 1  # no second runner was built


async def test_stop_before_start_and_stop_twice_are_harmless() -> None:
    supervisor, _ = make_supervisor(ScriptedFactory([], "block"), RecordingClock())
    await supervisor.stop()
    supervisor.start()
    await supervisor.stop()
    await supervisor.stop()


# ---- logging ---------------------------------------------------------------------------------


async def test_a_crash_is_logged_without_secrets_and_without_foreign_messages() -> None:
    secret = "pw-made-up-9911"
    events: list[str] = []
    typed = DatabaseError(f"made-up: connection to postgresql://user:{secret}@host/db failed")
    factory = ScriptedFactory(events, "crash", error=typed)
    clock = RecordingClock()
    supervisor, _ = make_supervisor(factory, clock, delay=0.0, secrets=(secret,))
    with capture_logs() as logs:
        supervisor.start()
        await wait_until(lambda: len(factory.runners) >= 1 and len(clock.requested) >= 2)
        await supervisor.stop()
    crashes = [entry for entry in logs if entry["event"] == "scheduler_runner_ended"]
    assert crashes
    assert crashes[0]["error_type"] == "DatabaseError"
    assert secret not in str(logs)
    assert "postgresql://" not in str(logs)


async def test_an_unknown_error_logs_its_type_only() -> None:
    events: list[str] = []
    body = "BODY-OF-A-PAGE-<html>secret-token-abc"
    factory = ScriptedFactory(events, "crash", error=RuntimeError(body))
    clock = RecordingClock()
    supervisor, _ = make_supervisor(factory, clock, delay=0.0)
    with capture_logs() as logs:
        supervisor.start()
        await wait_until(lambda: len(clock.requested) >= 2)
        await supervisor.stop()
    crash = next(entry for entry in logs if entry["event"] == "scheduler_runner_ended")
    assert crash["error_type"] == "RuntimeError"
    assert "message" not in crash
    assert body not in str(logs)
    assert crash["restart_in_seconds"] == 5.0
