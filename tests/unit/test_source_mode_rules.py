"""The rules of A19 step 3: both down, fallback coverage and the flap guard.

Every timeline here is MADE UP. Health values are built with the step 1 adapter from the summary
and error line shapes of the live poll job (the fallback has no job yet, so it uses the same).
"""

import copy
import socket
from dataclasses import asdict, replace
from datetime import datetime
from typing import Literal

import pytest

from fanfeed.config.fallback import FallbackSettings
from fanfeed.domain.enums import Source
from fanfeed.scheduler.capability_health import CapabilityHealth, JobRun, build_capability_health
from fanfeed.scheduler.source_mode import decide_source_mode
from fanfeed.scheduler.source_mode_types import (
    MODE_REASON_RULES,
    Mode,
    ModeDecision,
    ModeSeverity,
    ModeState,
)
from fanfeed.sources.fetch.health import HealthSnapshot
from tests.unit.test_source_mode import (
    CODE,
    LIVE,
    OK,
    SETTINGS,
    T0,
    at,
    codes,
    failed,
    samples_unchanged,
)

__all__ = ["samples_unchanged"]  # the module fixture: no sample file changes

DOWN = failed()


class Pair:
    """Both sources through the adapter, then the decision."""

    def __init__(self, state: ModeState | None = None, settings: FallbackSettings = SETTINGS):
        self.state = state or ModeState(since=at(-1000))
        self.settings = settings
        self.primary = CapabilityHealth(LIVE, Source.FLASHSCORE)
        self.fallback = CapabilityHealth(LIVE, Source.SCORES365)

    def _health(
        self,
        previous: CapabilityHealth,
        run: JobRun | None,
        breaker: bool,
        work: bool,
        now: datetime,
    ) -> CapabilityHealth:
        state: Literal["open", "closed"] = "open" if breaker else "closed"
        snapshot = HealthSnapshot(previous.source, now, 0, 0, 0, 0, 0, None, state, None)
        return build_capability_health(
            capability=LIVE,
            source=previous.source,
            previous=previous,
            snapshot=snapshot,
            run=run,
            work_open=work,
            now=now,
        ).health

    def step(
        self,
        seconds: float,
        primary: JobRun | None = None,
        fallback: JobRun | None = None,
        *,
        work: bool = True,
        primary_breaker: bool = False,
        fallback_breaker: bool = False,
        coverage: float | None = None,
    ) -> ModeDecision:
        now = at(seconds)
        self.primary = self._health(self.primary, primary, primary_breaker, work, now)
        self.fallback = self._health(self.fallback, fallback, fallback_breaker, work, now)
        decision = decide_source_mode(
            capability=LIVE,
            state=self.state,
            primary=self.primary,
            fallback=self.fallback,
            link_coverage=coverage,
            now=now,
            settings=self.settings,
        )
        self.state = decision.state
        return decision


def in_mode(mode: Mode) -> Pair:
    """A pair that has been in `mode` since second 0."""
    return Pair(ModeState(mode=mode, since=at(0)))


def test_every_step_3_code_has_its_severity() -> None:
    severities = {code: rule.severity for code, rule in MODE_REASON_RULES.items() if rule.step == 3}
    assert severities == {
        CODE.FALLBACK_FAILING: ModeSeverity.WARNING,
        CODE.FALLBACK_RECOVERED: ModeSeverity.WARNING,
        CODE.MODE_FLAPPING: ModeSeverity.WARNING,
        CODE.FALLBACK_UNHEALTHY: ModeSeverity.INFO,
        CODE.FALLBACK_COVERAGE_LOW: ModeSeverity.INFO,
    }


def test_a_failing_fallback_in_primary_mode_is_only_a_flag() -> None:
    pair = Pair()
    pair.step(0, OK, DOWN)
    assert codes(pair.step(15, OK, DOWN)) == []  # two failures
    decision = pair.step(30, OK, DOWN)
    assert codes(decision) == [CODE.FALLBACK_UNHEALTHY]
    assert (decision.mode, decision.changed, decision.probe_primary) == (Mode.PRIMARY, False, False)
    assert codes(pair.step(45, OK, OK)) == []
    assert codes(pair.step(60, OK, fallback_breaker=True)) == [CODE.FALLBACK_UNHEALTHY]


def test_the_third_failure_of_the_fallback_gives_both_down() -> None:
    pair = in_mode(Mode.FALLBACK)
    pair.step(10, DOWN, DOWN)
    assert pair.step(20, DOWN, DOWN).mode is Mode.FALLBACK
    decision = pair.step(30, DOWN, DOWN)
    assert (decision.mode, decision.changed, decision.probe_primary) == (Mode.BOTH_DOWN, True, True)
    assert codes(decision) == [CODE.FALLBACK_FAILING]
    stays = pair.step(40, DOWN, DOWN)
    assert (stays.mode, stays.changed, codes(stays), stays.probe_primary) == (
        Mode.BOTH_DOWN,
        False,
        [],
        True,
    )


def test_an_open_fallback_breaker_gives_both_down() -> None:
    decision = in_mode(Mode.FALLBACK).step(10, DOWN, fallback_breaker=True)
    assert (decision.mode, codes(decision)) == (Mode.BOTH_DOWN, [CODE.FALLBACK_FAILING])


def test_without_open_work_a_failing_fallback_changes_no_mode() -> None:
    pair = in_mode(Mode.FALLBACK)
    decision = pair.step(10, work=False, fallback_breaker=True)
    assert (decision.mode, decision.changed, codes(decision)) == (Mode.FALLBACK, False, [])
    pair = in_mode(Mode.BOTH_DOWN)
    assert pair.step(10, work=False).mode is Mode.BOTH_DOWN  # no exit to the fallback either


def test_an_unknown_fallback_is_neither_failing_nor_recovered() -> None:
    primary = CapabilityHealth(LIVE, Source.FLASHSCORE, work_open=True)
    for mode in (Mode.FALLBACK, Mode.BOTH_DOWN):
        decision = decide_source_mode(
            capability=LIVE,
            state=ModeState(mode=mode, since=at(-100)),
            primary=primary,
            fallback=None,
            link_coverage=None,
            now=T0,
            settings=SETTINGS,
        )
        assert (decision.mode, decision.changed) == (mode, False)


def test_a_trigger_with_a_failing_fallback_goes_to_both_down_as_one_switch() -> None:
    decision = Pair().step(0, primary_breaker=True, fallback_breaker=True)
    assert decision.mode is Mode.BOTH_DOWN
    assert codes(decision) == [CODE.PRIMARY_BREAKER_OPEN, CODE.FALLBACK_FAILING]
    assert decision.state.switch_times == (at(0),)


def test_both_down_leaves_to_primary_and_since_is_the_start_of_not_primary() -> None:
    pair = Pair()
    pair.step(0, primary_breaker=True)  # to fallback, since 0
    assert pair.step(10, fallback_breaker=True).mode is Mode.BOTH_DOWN
    assert pair.state.since == at(0)
    for seconds in (30, 60, 90):
        decision = pair.step(seconds, OK, fallback_breaker=True)
        assert (decision.mode, decision.probe_primary) == (Mode.BOTH_DOWN, True)
    assert pair.step(119, fallback_breaker=True).mode is Mode.BOTH_DOWN
    decision = pair.step(120, fallback_breaker=True)  # 120 s after 0, not after 10
    assert codes(decision) == [CODE.PRIMARY_RECOVERED, CODE.FALLBACK_UNHEALTHY]
    assert (decision.mode, decision.state.since, decision.state.probe_successes) == (
        Mode.PRIMARY,
        at(120),
        0,
    )
    assert decision.state.switch_times == (at(0), at(10), at(120))


def test_both_down_leaves_to_fallback_and_keeps_since_and_probes() -> None:
    pair = in_mode(Mode.BOTH_DOWN)
    pair.step(10, OK, fallback_breaker=True)
    decision = pair.step(20)
    assert (decision.mode, codes(decision)) == (Mode.FALLBACK, [CODE.FALLBACK_RECOVERED])
    assert (decision.state.since, decision.state.probe_successes) == (at(0), 1)
    assert decision.state.switch_times == (at(20),)


@pytest.mark.parametrize("start", [Mode.FALLBACK, Mode.BOTH_DOWN])
def test_a_ready_primary_wins(start: Mode) -> None:
    pair = in_mode(start)
    broken = start is Mode.BOTH_DOWN
    for seconds in (10, 20, 30):
        pair.step(seconds, OK, fallback_breaker=broken)
    # At 120 the primary is ready. The other rule holds too: recovery from both_down, or entry.
    decision = pair.step(120, fallback_breaker=not broken)
    assert decision.mode is Mode.PRIMARY
    assert codes(decision)[0] is CODE.PRIMARY_RECOVERED
    assert len(decision.state.switch_times) == 1


def test_a_failed_probe_in_both_down_resets_the_counter() -> None:
    pair = in_mode(Mode.BOTH_DOWN)
    pair.step(10, OK, fallback_breaker=True)
    pair.step(20, OK, fallback_breaker=True)
    pair.step(30, DOWN, fallback_breaker=True)
    assert pair.state.probe_successes == 0
    for seconds in (130, 140):
        assert pair.step(seconds, OK, fallback_breaker=True).mode is Mode.BOTH_DOWN
    assert pair.step(150, OK, fallback_breaker=True).mode is Mode.PRIMARY


def test_a_fallback_that_fails_again_goes_back_to_both_down() -> None:
    pair = in_mode(Mode.BOTH_DOWN)
    assert pair.step(10).mode is Mode.FALLBACK
    decision = pair.step(11, fallback_breaker=True)
    assert (decision.mode, codes(decision)) == (Mode.BOTH_DOWN, [CODE.FALLBACK_FAILING])
    assert decision.state.switch_times == (at(10), at(11))


@pytest.mark.parametrize("mode", [Mode.PRIMARY, Mode.FALLBACK, Mode.BOTH_DOWN])
@pytest.mark.parametrize(
    ("coverage", "text"),
    [(0.49, "49"), (0.0, "0"), (0.5, None), (0.51, None), (None, None)],
)
def test_the_coverage_flag(mode: Mode, coverage: float | None, text: str | None) -> None:
    broken = mode is Mode.BOTH_DOWN
    decision = in_mode(mode).step(10, OK, OK, coverage=coverage, fallback_breaker=broken)
    without = in_mode(mode).step(10, OK, OK, fallback_breaker=broken)
    assert (decision.mode, decision.state) == (without.mode, without.state)  # never a switch
    low = [r for r in decision.reasons if r.code is CODE.FALLBACK_COVERAGE_LOW]
    if text is None:
        assert low == []
    else:
        assert [r.message for r in low] == [
            f"the fallback covers too few of the matches (coverage {text} percent)"
        ]


def test_the_coverage_limit_is_exact_for_other_percents() -> None:
    settings = FallbackSettings(fallback_low_coverage_percent=57)
    assert codes(Pair(settings=settings).step(0, OK, coverage=0.57)) == []


def after_switches(*ago: float) -> Pair:
    """In primary mode at second 0 with switches that many seconds ago; next, one more."""
    times = tuple(at(-seconds) for seconds in ago)
    return Pair(ModeState(since=at(-1000), switch_times=times))


@pytest.mark.parametrize(("earlier", "frozen"), [(3, False), (4, True)])
def test_the_switch_that_goes_over_the_limit_happens_then_freezes(
    earlier: int, frozen: bool
) -> None:
    pair = after_switches(*[600.0] * earlier)
    decision = pair.step(0, primary_breaker=True)
    assert (decision.mode, decision.changed) == (Mode.FALLBACK, True)
    assert decision.state.frozen_until == (at(900) if frozen else None)
    assert (CODE.MODE_FLAPPING in codes(decision)) is frozen


@pytest.mark.parametrize(("minutes", "frozen"), [(29, True), (30, True), (31, False)])
def test_only_switches_inside_the_window_count(minutes: int, frozen: bool) -> None:
    pair = after_switches(minutes * 60.0, 300.0, 200.0, 100.0)
    decision = pair.step(0, primary_breaker=True)
    assert (decision.state.frozen_until is not None) is frozen


def flapping() -> Pair:
    """Five switches between second 10 and 370; the fifth freezes until 1270."""
    pair = Pair()
    pair.step(0, OK)
    for start in (10, 190):
        assert pair.step(start, primary_breaker=True).mode is Mode.FALLBACK
        for offset in (10, 20, 30):
            pair.step(start + offset, OK)
        assert pair.step(start + 120).mode is Mode.PRIMARY
        assert pair.state.frozen_until is None  # four switches are not too many
    decision = pair.step(370, primary_breaker=True)
    assert decision.mode is Mode.FALLBACK
    assert codes(decision) == [
        CODE.PRIMARY_BREAKER_OPEN,
        CODE.PRIMARY_STALE,
        CODE.MODE_FLAPPING,
    ]
    assert pair.state.frozen_until == at(1270)
    return pair


def test_the_freeze_holds_exactly_its_time() -> None:
    pair = flapping()
    for seconds in (400, 410, 420):
        pair.step(seconds, OK)
    for seconds in (600, 1210, 1269):
        decision = pair.step(seconds)
        assert (decision.mode, decision.changed) == (Mode.FALLBACK, False)
        assert codes(decision) == [CODE.MODE_FLAPPING]
        assert decision.state.frozen_until == at(1270)  # never extended
    decision = pair.step(1270)
    # Over: the ready primary takes back. Older switches are still inside the window.
    assert (decision.mode, codes(decision)) == (
        Mode.PRIMARY,
        [CODE.PRIMARY_RECOVERED, CODE.MODE_FLAPPING],
    )
    assert decision.state.frozen_until == at(2170)


def test_the_release_is_silent() -> None:
    pair = flapping()
    decision = pair.step(1270)
    assert (decision.mode, decision.changed, codes(decision)) == (Mode.FALLBACK, False, [])


def test_a_freeze_stops_the_entry_to_both_down() -> None:
    decision = flapping().step(400, fallback_breaker=True)
    assert (decision.mode, codes(decision)) == (Mode.FALLBACK, [CODE.MODE_FLAPPING])


@pytest.mark.parametrize("primary_recovers", [False, True])
def test_a_freeze_does_not_hold_both_down(primary_recovers: bool) -> None:
    pair = Pair(ModeState(mode=Mode.BOTH_DOWN, since=at(0), frozen_until=at(2000)))
    if primary_recovers:
        for seconds in (10, 20, 30):
            pair.step(seconds, OK, fallback_breaker=True)
    decision = pair.step(130, fallback_breaker=primary_recovers)
    assert decision.mode is (Mode.PRIMARY if primary_recovers else Mode.FALLBACK)
    assert CODE.MODE_FLAPPING in codes(decision)
    assert decision.state.frozen_until == at(2000)


def test_a_restart_has_no_freeze_and_the_new_rules_work_again() -> None:
    pair = flapping()
    pair.state = ModeState()
    first = pair.step(400, DOWN, fallback_breaker=True)
    assert (first.mode, codes(first)) == (Mode.PRIMARY, [CODE.FALLBACK_UNHEALTHY])
    assert (first.state.frozen_until, first.state.probe_successes, first.state.switch_times) == (
        None,
        0,
        (),
    )
    decision = pair.step(460, DOWN, fallback_breaker=True, primary_breaker=True)
    assert decision.mode is Mode.BOTH_DOWN


def test_several_rules_at_once_keep_the_fixed_order() -> None:
    pair = Pair(ModeState(since=at(-1000), frozen_until=at(100)))
    decision = pair.step(0, DOWN, primary_breaker=True, fallback_breaker=True, coverage=0.2)
    assert (decision.mode, decision.changed) == (Mode.PRIMARY, False)
    assert codes(decision) == [
        CODE.MODE_FLAPPING,
        CODE.FALLBACK_UNHEALTHY,
        CODE.FALLBACK_COVERAGE_LOW,
    ]


def test_a_made_up_outage_through_the_adapter_and_the_decision() -> None:
    pair = Pair()
    timeline: list[tuple[int, JobRun, JobRun | None, Mode]] = [
        (0, OK, None, Mode.PRIMARY),  # healthy
        (15, DOWN, None, Mode.PRIMARY),  # outage
        (30, DOWN, None, Mode.PRIMARY),
        (45, DOWN, None, Mode.FALLBACK),  # the fallback takes over
        (60, DOWN, OK, Mode.FALLBACK),
        (75, DOWN, DOWN, Mode.FALLBACK),  # the fallback fails
        (90, DOWN, DOWN, Mode.FALLBACK),
        (105, DOWN, DOWN, Mode.BOTH_DOWN),
        (120, DOWN, OK, Mode.FALLBACK),  # the fallback recovers
        (180, OK, OK, Mode.FALLBACK),  # the primary recovers
        (240, OK, OK, Mode.FALLBACK),
        (300, OK, OK, Mode.PRIMARY),
    ]
    for seconds, primary, fallback, mode in timeline:
        assert pair.step(seconds, primary, fallback).mode is mode, seconds


def test_messages_of_the_new_rules_hold_no_names_or_body_text() -> None:
    decisions = [
        flapping().step(400, fallback_breaker=True, coverage=0.25),
        in_mode(Mode.FALLBACK).step(10, DOWN, fallback_breaker=True, coverage=0.25),
        in_mode(Mode.BOTH_DOWN).step(10, DOWN, OK),
        Pair().step(0, DOWN, fallback_breaker=True),
    ]
    text = repr([(asdict(d), [r.message for r in d.reasons]) for d in decisions]).lower()
    for forbidden in ("http", "://", "flashscore", "365", "scores", "error:", "live poll"):
        assert forbidden not in text
    assert "coverage 25 percent" in text


def test_pure_and_deterministic_with_every_new_rule(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("network used")

    monkeypatch.setattr(socket, "socket", refuse)
    pair = flapping()
    fallback = replace(pair.fallback, breaker_open=True)
    inputs = (pair.primary, fallback, pair.state, SETTINGS)
    before = copy.deepcopy(inputs)
    results = [
        decide_source_mode(
            capability=LIVE,
            state=pair.state,
            primary=pair.primary,
            fallback=fallback,
            link_coverage=0.1,
            now=at(500),
            settings=SETTINGS,
        )
        for _ in range(2)
    ]
    assert results[0] == results[1]
    assert inputs == before


def test_a_smaller_flap_limit_freezes_earlier() -> None:
    settings = SETTINGS.model_copy(update={"fallback_flap_max_switches": 2})
    pair = Pair(settings=settings)
    assert pair.step(0, primary_breaker=True).state.frozen_until is None
    assert pair.step(10, fallback_breaker=True).state.frozen_until is None
    assert pair.step(20).state.frozen_until == at(920)  # the third switch
