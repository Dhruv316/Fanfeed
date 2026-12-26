"""Deterministic property test of the mode decision (A19 step 4). Seeded, offline, made up.

The invariants are checked after EVERY step. The documented exceptions are named where they
apply. The same run also proves that no reason code of the flag table is dead and that no body
text, name or URL reaches a decision.
"""

import random
from collections.abc import Iterator
from dataclasses import asdict, replace
from datetime import datetime, timedelta

import pytest

from fanfeed.config.fallback import FallbackSettings
from fanfeed.scheduler.capability_health import HealthErrorCode
from fanfeed.scheduler.source_mode import decide_source_mode
from fanfeed.scheduler.source_mode_types import (
    MODE_REASON_RULES,
    Mode,
    ModeReasonCode,
    ModeState,
)
from tests.unit.source_mode_random import (
    SEED,
    WITH_FALLBACK,
    WITHOUT_FALLBACK,
    Step,
    timeline,
)

TIMELINES = 2000
STEPS = 40
NO_FALLBACK_TIMELINES = 300
SETTINGS = FallbackSettings()
CODE = ModeReasonCode
TRIGGERS = {
    CODE.PRIMARY_BREAKER_OPEN,
    CODE.PRIMARY_CONSECUTIVE_FAILURES,
    CODE.PRIMARY_STALE,
    CODE.PRIMARY_CHANGED_FORMAT,
}
STANDING = {CODE.MODE_FLAPPING, CODE.FALLBACK_UNHEALTHY, CODE.FALLBACK_COVERAGE_LOW}


def seconds(value: float) -> timedelta:
    return timedelta(seconds=value)


class Watcher:
    """What the test itself remembers of one timeline, to check the decision against."""

    def __init__(self) -> None:
        self.probes = 0
        self.seen: datetime | None = None
        self.switches: list[tuple[datetime, bool]] = []  # time, exit of both_down in a freeze

    def check(self, step: Step) -> None:
        old, decision, now = step.before, step.decision, step.now
        new, primary, fallback = decision.state, step.primary, step.fallback
        codes = {reason.code for reason in decision.reasons}
        switched = decision.mode is not old.mode
        frozen = old.frozen_until is not None and now < old.frozen_until
        failing = fallback is not None and (
            fallback.breaker_open or fallback.consecutive_failures >= SETTINGS.fallback_failing_runs
        )
        if step.restarted or old == ModeState():
            self.probes, self.seen, self.switches = 0, None, []
        if step.restarted:
            assert (decision.mode, new.frozen_until, new.probe_successes) == (Mode.PRIMARY, None, 0)
            assert new.switch_times == ()

        assert decision.mode in Mode
        assert decision.mode is not Mode.PRIMARY_ONLY
        assert codes <= set(MODE_REASON_RULES)
        assert decision.changed == switched
        assert decision.probe_primary == (decision.mode is not Mode.PRIMARY)
        if old.mode is not Mode.PRIMARY:
            if primary.consecutive_failures > 0:
                self.probes = 0
            elif primary.last_success_at is not None and primary.last_success_at != self.seen:
                self.probes += 1
                self.seen = primary.last_success_at

        if switched:
            assert codes - STANDING
            # Without open work the ONLY switch is the return to primary after probes.
            if not primary.work_open:
                assert decision.mode is Mode.PRIMARY and CODE.PRIMARY_RECOVERED in codes
            # During a freeze the ONLY switches are the exits of both_down.
            if frozen:
                assert old.mode is Mode.BOTH_DOWN
            if old.mode is Mode.PRIMARY:
                assert old.since is not None
                assert now - old.since >= seconds(SETTINGS.fallback_min_primary_seconds)
                assert codes & TRIGGERS
                self._not_one_failure(step, codes)
                self.probes, self.seen = 0, primary.last_success_at
            if decision.mode is Mode.PRIMARY:
                assert old.since is not None
                assert self.probes >= SETTINGS.fallback_back_probe_successes
                assert now - old.since >= seconds(SETTINGS.fallback_min_fallback_seconds)
            if decision.mode is Mode.BOTH_DOWN:
                # From fallback, or (step 3 choice) straight from primary as one switch.
                assert old.mode in (Mode.FALLBACK, Mode.PRIMARY)
                assert failing and primary.work_open
            if old.mode is Mode.BOTH_DOWN and decision.mode is Mode.FALLBACK:
                assert primary.work_open and not failing

        coverage = step.coverage
        low = coverage is not None and coverage < SETTINGS.fallback_low_coverage_percent / 100
        assert (CODE.FALLBACK_COVERAGE_LOW in codes) == low
        self._state(step, switched, frozen)

    def _not_one_failure(self, step: Step, codes: set[ModeReasonCode]) -> None:
        """One failed run alone never switches: each listed trigger has its own evidence."""
        primary, now = step.primary, step.now
        if CODE.PRIMARY_BREAKER_OPEN in codes:
            assert primary.breaker_open
        if CODE.PRIMARY_CONSECUTIVE_FAILURES in codes:
            assert primary.consecutive_failures >= SETTINGS.fallback_failed_runs_to_switch
        if CODE.PRIMARY_STALE in codes and primary.last_success_at is not None:
            limit = seconds(SETTINGS.fallback_no_success_seconds)
            assert now - primary.last_success_at >= limit
        if CODE.PRIMARY_CHANGED_FORMAT in codes:
            assert primary.last_error is HealthErrorCode.CHANGED_FORMAT
            assert primary.previous_error is HealthErrorCode.CHANGED_FORMAT

    def _state(self, step: Step, switched: bool, frozen: bool) -> None:
        old, decision, now = step.before, step.decision, step.now
        new = decision.state
        assert new.mode is decision.mode
        crossed = switched and Mode.PRIMARY in (old.mode, new.mode)
        assert new.since == (now if crossed else old.since or now)
        if crossed or new.mode is Mode.PRIMARY:
            assert new.probe_successes == 0
        hour = timedelta(hours=1)
        kept = tuple(at for at in old.switch_times if now - at <= hour)
        assert new.switch_times == ((*kept, now) if switched else old.switch_times)

        window = seconds(SETTINGS.fallback_flap_window_seconds)
        recent = sum(1 for at in new.switch_times if now - at <= window)
        limit = SETTINGS.fallback_flap_max_switches
        freeze = seconds(SETTINGS.fallback_flap_freeze_seconds)
        if switched and not frozen and recent > limit:
            assert new.frozen_until == now + freeze  # exactly the configured time
        else:
            # A past time stays in the state (step 3); it is never moved otherwise.
            assert new.frozen_until == old.frozen_until
        flapping = new.frozen_until is not None and now < new.frozen_until
        assert (CODE.MODE_FLAPPING in {r.code for r in decision.reasons}) == flapping

        if switched:
            self.switches.append((now, frozen))
        counted = sum(1 for at, exit_ in self.switches if not exit_ and now - at <= window)
        # The limit, plus one switch per freeze period that fits into the window, plus one.
        assert counted <= limit + int(window / freeze) + 1


Result = tuple[list[Step], set[ModeReasonCode]]


@pytest.fixture(scope="module")
def result() -> Iterator[Result]:
    rng = random.Random(SEED)
    seen: set[ModeReasonCode] = set()
    kept: list[Step] = []
    for number in range(TIMELINES):
        watcher = Watcher()
        capability = WITH_FALLBACK[number % len(WITH_FALLBACK)]
        for index, step in enumerate(timeline(rng, capability, SETTINGS, STEPS)):
            watcher.check(step)
            seen.update(reason.code for reason in step.decision.reasons)
            if (number + index) % 7 == 0 or step.decision.changed:
                kept.append(step)
    yield kept, seen


def test_the_invariants_hold_and_no_reason_code_is_dead(result: Result) -> None:
    _, seen = result
    dead = sorted(code.value for code in set(MODE_REASON_RULES) - seen)
    assert dead == [], f"codes of the table that no timeline produced: {dead}"
    assert set(MODE_REASON_RULES) == set(ModeReasonCode)


def test_the_same_inputs_give_the_same_decision(result: Result) -> None:
    for step in result[0]:
        inputs = (replace(step.before), replace(step.primary), step.fallback)
        again = decide_source_mode(
            capability=step.capability,
            state=step.before,
            primary=step.primary,
            fallback=step.fallback,
            link_coverage=step.coverage,
            now=step.now,
            settings=SETTINGS,
        )
        assert again == step.decision
        assert (step.before, step.primary, step.fallback) == inputs


def test_no_decision_holds_body_text_names_or_urls(result: Result) -> None:
    for step in result[0]:
        decision = step.decision
        text = repr(asdict(decision)) + " ".join(r.message for r in decision.reasons)
        for part in ("PLANTED", "Arsenal", "http", "://", "example.invalid"):
            assert part not in text


def test_a_capability_without_fallback_stays_primary_only() -> None:
    rng = random.Random(SEED + 1)
    for number in range(NO_FALLBACK_TIMELINES):
        capability = WITHOUT_FALLBACK[number % len(WITHOUT_FALLBACK)]
        for step in timeline(rng, capability, SETTINGS, STEPS):
            decision = step.decision
            assert decision.mode is Mode.PRIMARY_ONLY
            assert (decision.changed, decision.probe_primary, decision.reasons) == (
                False,
                False,
                (),
            )
