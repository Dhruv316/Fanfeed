"""The mode decision of the source fallback (A19 step 2).

Every timeline here is MADE UP. Health values are built with the step 1 adapter from the summary
and error line shapes of the live poll job.
"""

import ast
import copy
import hashlib
import inspect
import socket
from collections.abc import Iterator
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import pytest

from fanfeed.config.fallback import FallbackSettings
from fanfeed.domain.enums import Source
from fanfeed.scheduler import source_mode, source_mode_types
from fanfeed.scheduler.capability_health import (
    CAPABILITY_PLANS,
    CapabilityHealth,
    CapabilityName,
    HealthErrorCode,
    JobRun,
    build_capability_health,
)
from fanfeed.scheduler.source_mode import decide_source_mode
from fanfeed.scheduler.source_mode_types import (
    MODE_REASON_RULES,
    Mode,
    ModeDecision,
    ModeReasonCode,
    ModeState,
)
from fanfeed.sources.fetch.health import HealthSnapshot
from tests.unit.conftest import FIXTURES

T0 = datetime(2026, 12, 26, 15, 0, tzinfo=UTC)
LIVE = CapabilityName.LIVE_STATE
SETTINGS = FallbackSettings()
CODE = ModeReasonCode

OK = JobRun("ok", {"requests": 1, "updated": 0, "extra_failed": 0})


def failed(error: str = "SourceTimeoutError") -> JobRun:
    line = f"live poll failed: blocked ({error})"
    return JobRun("failed", {"requests": 1, "updated": 0}, (line,))


FORMAT = failed("SourceFormatError")


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


class Timeline:
    """Feeds runs through the adapter and the decision. The primary mode began long ago."""

    def __init__(self, settings: FallbackSettings = SETTINGS, state: ModeState | None = None):
        self.settings = settings
        self.state = state or ModeState(since=at(-1000))
        self.health: CapabilityHealth | None = None

    def step(
        self,
        seconds: float,
        run: JobRun | None = None,
        *,
        work: bool = True,
        breaker: bool = False,
    ) -> ModeDecision:
        breaker_state: Literal["open", "closed"] = "open" if breaker else "closed"
        snapshot = HealthSnapshot(
            Source.FLASHSCORE, at(seconds), 0, 0, 0, 0, 0, None, breaker_state, None
        )
        self.health = build_capability_health(
            capability=LIVE,
            source=Source.FLASHSCORE,
            previous=self.health,
            snapshot=snapshot,
            run=run,
            work_open=work,
            now=at(seconds),
        ).health
        decision = decide_source_mode(
            capability=LIVE,
            state=self.state,
            primary=self.health,
            fallback=None,
            link_coverage=None,
            now=at(seconds),
            settings=self.settings,
        )
        self.state = decision.state
        return decision


def codes(decision: ModeDecision) -> list[ModeReasonCode]:
    return [reason.code for reason in decision.reasons]


def in_fallback() -> Timeline:
    line = Timeline()
    line.step(0, OK)
    for seconds in (15, 30, 45):
        line.step(seconds, failed())
    assert line.state.mode is Mode.FALLBACK
    return line


@pytest.fixture(scope="module", autouse=True)
def samples_unchanged() -> Iterator[None]:
    def hashes() -> dict[Path, str]:
        files = (path for path in FIXTURES.rglob("*") if path.is_file())
        return {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in files}

    before = hashes()
    assert before
    yield
    assert hashes() == before


def test_the_table_has_every_code_and_marks_the_step_3_ones() -> None:
    assert set(MODE_REASON_RULES) == set(ModeReasonCode)
    reserved = {code for code, rule in MODE_REASON_RULES.items() if rule.step == 3}
    assert reserved == {
        CODE.FALLBACK_FAILING,
        CODE.FALLBACK_UNHEALTHY,
        CODE.FALLBACK_COVERAGE_LOW,
        CODE.FALLBACK_RECOVERED,
        CODE.MODE_FLAPPING,
    }


@pytest.mark.parametrize("capability", [CapabilityName.RATINGS, CapabilityName.FIXTURES])
def test_a_capability_without_fallback_is_always_primary_only(capability: CapabilityName) -> None:
    sick = CapabilityHealth(
        capability,
        CAPABILITY_PLANS[capability].primary_source,
        work_open=True,
        consecutive_failures=50,
        breaker_open=True,
        last_error=HealthErrorCode.CHANGED_FORMAT,
        previous_error=HealthErrorCode.CHANGED_FORMAT,
    )
    state = ModeState()
    for seconds in (0, 500):
        decision = decide_source_mode(
            capability=capability,
            state=state,
            primary=sick,
            fallback=None,
            link_coverage=0.0,
            now=at(seconds),
            settings=SETTINGS,
        )
        state = decision.state
        assert (decision.mode, decision.changed) == (Mode.PRIMARY_ONLY, False)
        assert decision.reasons == ()
        assert not decision.probe_primary


def test_no_work_changes_nothing_in_primary_mode() -> None:
    line = Timeline()
    for seconds in (0, 100, 500):
        decision = line.step(seconds, failed(), work=False, breaker=True)
        assert (decision.mode, decision.changed, codes(decision)) == (Mode.PRIMARY, False, [])
    assert line.state.since == at(-1000)
    assert (line.state.probe_successes, line.state.switch_times) == (0, ())


def test_no_work_and_no_new_probe_changes_nothing_in_fallback_mode() -> None:
    line = in_fallback()
    before = line.state
    decision = line.step(1000, work=False)
    assert (decision.mode, decision.changed, decision.probe_primary) == (Mode.FALLBACK, False, True)
    assert line.state == replace(before, work_open_since=None)


def test_a_healthy_primary_never_switches_and_one_timeout_does_not() -> None:
    line = Timeline()
    for number in range(40):
        decision = line.step(number * 15, failed() if number == 20 else OK)
        assert (decision.mode, decision.probe_primary) == (Mode.PRIMARY, False)


@pytest.mark.parametrize(("third", "mode"), [(44, Mode.PRIMARY), (45, Mode.FALLBACK)])
def test_three_failures_switch_only_45_seconds_after_the_last_success(
    third: int, mode: Mode
) -> None:
    line = Timeline()
    line.step(0, OK)
    line.step(15, failed())
    assert line.step(30, failed()).mode is Mode.PRIMARY  # two failures
    decision = line.step(third, failed())
    assert decision.mode is mode
    expected = [CODE.PRIMARY_CONSECUTIVE_FAILURES] if mode is Mode.FALLBACK else []
    assert codes(decision) == expected


def test_two_failures_do_not_switch_even_long_after_the_success() -> None:
    line = Timeline()
    line.step(0, OK)
    line.step(15, failed())
    assert line.step(100, failed()).mode is Mode.PRIMARY


@pytest.mark.parametrize(("seconds", "mode"), [(59, Mode.PRIMARY), (60, Mode.FALLBACK)])
def test_an_open_breaker_waits_for_the_least_time_in_primary_mode(seconds: int, mode: Mode) -> None:
    line = Timeline(state=ModeState(since=at(0)))
    decision = line.step(seconds, breaker=True)
    # Before the least time the trigger holds, but nothing is listed and the mode stays.
    assert decision.mode is mode
    assert codes(decision) == ([CODE.PRIMARY_BREAKER_OPEN] if mode is Mode.FALLBACK else [])


def test_changed_format_twice_switches_once_and_format_then_timeout_do_not() -> None:
    line = Timeline()
    line.step(0, OK)
    assert line.step(5, FORMAT).mode is Mode.PRIMARY
    assert line.step(10, failed()).mode is Mode.PRIMARY
    line = Timeline()
    line.step(0, OK)
    line.step(5, FORMAT)
    assert codes(line.step(10, FORMAT)) == [CODE.PRIMARY_CHANGED_FORMAT]


@pytest.mark.parametrize(("seconds", "mode"), [(119, Mode.PRIMARY), (120, Mode.FALLBACK)])
def test_no_success_for_120_seconds_with_work_open_switches(seconds: int, mode: Mode) -> None:
    line = Timeline()
    line.step(0, OK)
    decision = line.step(seconds)
    assert decision.mode is mode
    assert codes(decision) == ([CODE.PRIMARY_STALE] if mode is Mode.FALLBACK else [])
    idle = Timeline()
    idle.step(0, OK, work=False)
    assert idle.step(seconds, work=False).mode is Mode.PRIMARY


@pytest.mark.parametrize("success_before", [False, True])
def test_stale_is_measured_from_the_time_work_opened(success_before: bool) -> None:
    line = Timeline()
    if success_before:
        line.step(-500, OK, work=False)
    line.step(0)
    assert line.step(119).mode is Mode.PRIMARY
    assert codes(line.step(120)) == [CODE.PRIMARY_STALE]


def test_all_triggers_are_listed_in_the_fixed_order() -> None:
    line = Timeline(state=ModeState(since=at(100)))
    line.step(0, OK)
    for seconds in (100, 110, 120):
        line.step(seconds, FORMAT)
    line.state = ModeState(since=at(0), work_open_since=at(0))
    assert codes(line.step(130, FORMAT, breaker=True)) == list(ModeReasonCode)[:4]


def test_switching_back_needs_three_probes_and_the_least_time() -> None:
    line = in_fallback()  # since 45, the least time ends at 165
    for seconds in (60, 90, 120):
        decision = line.step(seconds, OK)
        assert (decision.mode, decision.probe_primary) == (Mode.FALLBACK, True)
    assert line.state.probe_successes == 3
    assert line.step(164).mode is Mode.FALLBACK
    decision = line.step(165)
    assert (decision.mode, decision.changed, decision.probe_primary) == (Mode.PRIMARY, True, False)
    assert codes(decision) == [CODE.PRIMARY_RECOVERED]


def test_a_failed_probe_resets_the_counter() -> None:
    line = in_fallback()
    line.step(100, OK)
    line.step(160, OK)
    line.step(220, failed())
    assert line.state.probe_successes == 0
    assert line.step(280, OK).mode is Mode.FALLBACK
    assert line.step(340, OK).mode is Mode.FALLBACK
    assert line.step(400, OK).mode is Mode.PRIMARY


def test_the_same_values_again_are_not_a_new_probe() -> None:
    line = in_fallback()
    for seconds in (60, 70, 200, 300):
        line.step(seconds, OK if seconds == 60 else None)
    assert (line.state.mode, line.state.probe_successes) == (Mode.FALLBACK, 1)


def test_a_failure_between_two_evaluations_restarts_the_count() -> None:
    line = in_fallback()
    line.step(100, OK)
    line.step(160, OK)
    assert line.health is not None
    unseen = replace(line.health, consecutive_successes=1, last_success_at=at(280))
    decision = decide_source_mode(
        capability=LIVE,
        state=line.state,
        primary=unseen,
        fallback=None,
        link_coverage=None,
        now=at(280),
        settings=SETTINGS,
    )
    assert (decision.mode, decision.state.probe_successes) == (Mode.FALLBACK, 1)


def test_probes_count_with_no_open_work() -> None:
    line = in_fallback()
    for seconds in (100, 160):
        line.step(seconds, OK, work=False)
    assert line.step(220, OK, work=False).mode is Mode.PRIMARY


def test_the_state_after_a_switch_and_the_trimming_of_old_times() -> None:
    old = (at(-4000), at(-100))
    frozen = at(-50)
    line = Timeline(state=ModeState(since=at(-100), switch_times=old, frozen_until=frozen))
    line.step(0, OK)
    line.step(10, breaker=True)
    state = line.state
    assert (state.mode, state.since, state.probe_successes) == (Mode.FALLBACK, at(10), 0)
    assert state.switch_times == (at(-100), at(10))
    assert state.frozen_until == frozen


def test_a_restart_starts_in_primary_mode_and_switches_again() -> None:
    line = in_fallback()
    line.state = ModeState()
    first = line.step(60, failed())
    assert (first.mode, first.changed, first.state.switch_times) == (Mode.PRIMARY, False, ())
    assert line.step(119, failed()).mode is Mode.PRIMARY
    assert line.step(120, failed()).mode is Mode.FALLBACK


@pytest.mark.parametrize("start", [Mode.PRIMARY, Mode.FALLBACK])
def test_a_sick_fallback_and_low_coverage_are_reported(start: Mode) -> None:
    primary = CapabilityHealth(LIVE, Source.FLASHSCORE, work_open=True, breaker_open=True)
    sick = CapabilityHealth(LIVE, Source.SCORES365, consecutive_failures=9, breaker_open=True)

    def decide(fallback: CapabilityHealth | None, coverage: float | None) -> ModeDecision:
        return decide_source_mode(
            capability=LIVE,
            state=ModeState(mode=start, since=at(-100)),
            primary=primary,
            fallback=fallback,
            link_coverage=coverage,
            now=T0,
            settings=SETTINGS,
        )

    assert decide(None, None).mode is Mode.FALLBACK
    decision = decide(sick, 0.1)
    assert decision.mode is Mode.BOTH_DOWN
    expected = [CODE.FALLBACK_FAILING, CODE.FALLBACK_COVERAGE_LOW]
    if start is Mode.PRIMARY:
        expected = [CODE.PRIMARY_BREAKER_OPEN, *expected]
    assert codes(decision) == expected


def test_messages_are_fixed_words_only() -> None:
    line = in_fallback()
    decision = line.step(50, failed())
    switched = Timeline().step(0, breaker=True)
    text = repr((asdict(decision), [r.message for r in switched.reasons], MODE_REASON_RULES))
    for forbidden in ("http", "://", "flashscore", "365", "SourceTimeoutError", "live poll"):
        assert forbidden not in text.lower()


def test_pure_deterministic_and_inputs_untouched(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("network used")

    monkeypatch.setattr(socket, "socket", refuse)
    primary = CapabilityHealth(LIVE, Source.FLASHSCORE, work_open=True, breaker_open=True)
    state = ModeState(since=at(-100))
    before = copy.deepcopy((primary, state, SETTINGS))
    results = [
        decide_source_mode(
            capability=LIVE,
            state=state,
            primary=primary,
            fallback=None,
            link_coverage=None,
            now=T0,
            settings=SETTINGS,
        )
        for _ in range(2)
    ]
    assert results[0] == results[1]
    assert (primary, state, SETTINGS) == before
    for module in (source_mode, source_mode_types):
        tree = ast.parse(inspect.getsource(module))
        names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        assert not names & {"utcnow", "today", "monotonic"}
        assert "datetime.now" not in inspect.getsource(module)


def test_the_settings_change_the_behaviour() -> None:
    line = Timeline(FallbackSettings(fallback_failed_runs_to_switch=2))
    line.step(0, OK)
    line.step(30, failed())
    assert codes(line.step(45, failed())) == [CODE.PRIMARY_CONSECUTIVE_FAILURES]


def test_a_wrong_call_is_refused() -> None:
    primary = CapabilityHealth(LIVE, Source.SCORES365)
    with pytest.raises(ValueError):
        decide_source_mode(
            capability=LIVE,
            state=ModeState(),
            primary=primary,
            fallback=None,
            link_coverage=None,
            now=T0,
            settings=SETTINGS,
        )
