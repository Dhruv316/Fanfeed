"""Consistency of the A19 settings and names, and the cost of one tick (A19 step 4)."""

import random
from time import perf_counter

from fanfeed.config.fallback import FallbackSettings
from fanfeed.scheduler.capability_health import (
    CAPABILITY_PLANS,
    CapabilityHealth,
    CapabilityName,
    JobRun,
    build_capability_health,
)
from fanfeed.scheduler.due_jobs import JOB_SOURCE
from fanfeed.scheduler.source_mode import decide_source_mode
from fanfeed.scheduler.source_mode_types import Mode, ModeState
from fanfeed.sources.fetch.health import HealthSnapshot
from fanfeed.sources.parsing import Capability
from fanfeed.sources.registry import CAPABILITY_PROTOCOLS
from tests.unit.source_mode_random import SEED, T0, WITH_FALLBACK, timeline

# Not used by A19 itself: A19a plans the probes of the primary with it.
NOT_USED_BY_A19 = {"fallback_probe_interval_seconds"}
CHANGED: dict[str, float] = {
    "fallback_failed_runs_to_switch": 1,
    "fallback_min_seconds_since_success": 500,
    "fallback_no_success_seconds": 30,
    "fallback_format_error_runs": 1,
    "fallback_back_probe_successes": 1,
    "fallback_min_fallback_seconds": 600,
    "fallback_probe_interval_seconds": 10,
    "fallback_min_primary_seconds": 600,
    "fallback_flap_max_switches": 1,
    "fallback_flap_window_seconds": 60,
    "fallback_flap_freeze_seconds": 60,
    "fallback_failing_runs": 1,
    "fallback_low_coverage_percent": 90,
}


def _decisions(settings: FallbackSettings) -> list[object]:
    rng = random.Random(SEED)
    return [
        (step.decision.mode, step.decision.reasons, step.decision.state)
        for number in range(60)
        for step in timeline(rng, WITH_FALLBACK[number % 3], settings, 60)
    ]


def test_every_setting_changes_a_decision_except_the_documented_one() -> None:
    assert set(CHANGED) == set(FallbackSettings.model_fields)
    base = _decisions(FallbackSettings())
    unused = {
        name
        for name, value in CHANGED.items()
        if _decisions(FallbackSettings.model_validate({name: value})) == base
    }
    assert unused == NOT_USED_BY_A19


def test_mode_and_capability_names_fit_the_registry_and_the_job_kinds() -> None:
    assert {mode.value for mode in Mode} == {"primary", "fallback", "both_down", "primary_only"}
    ours = {capability.value for capability in CapabilityName}
    registry = {capability.value for capability in Capability}
    assert set(CAPABILITY_PROTOCOLS) == set(Capability)
    # The ONE documented translation: our `events` is the registry's `match_detail`.
    assert ours - registry == {"events"}
    assert registry - ours == {"match_detail"}
    for plan in CAPABILITY_PLANS.values():
        assert JOB_SOURCE[plan.primary_job] is plan.primary_source


def _tick() -> None:
    """One scheduler tick: both sources of the three fallback capabilities, then the decision."""
    run = JobRun("ok", {"requests": 1, "polled": 1, "extra_failed": 0})
    settings = FallbackSettings()
    for capability in WITH_FALLBACK:
        plan = CAPABILITY_PLANS[capability]
        values: list[CapabilityHealth] = []
        for source in (plan.primary_source, plan.fallback_source):
            assert source is not None
            snapshot = HealthSnapshot(source, T0, 0, 0, 0, 0, 0, None, "closed", None)
            values.append(
                build_capability_health(
                    capability=capability,
                    source=source,
                    previous=None,
                    snapshot=snapshot,
                    run=run,
                    work_open=True,
                    now=T0,
                ).health
            )
        decide_source_mode(
            capability=capability,
            state=ModeState(),
            primary=values[0],
            fallback=values[1],
            link_coverage=0.8,
            now=T0,
            settings=settings,
        )


def test_one_tick_is_cheap() -> None:
    times = []
    for _ in range(200):
        start = perf_counter()
        _tick()
        times.append(perf_counter() - start)
    best, median = min(times), sorted(times)[100]
    print(f"A19 tick: best {best * 1000:.3f} ms, median {median * 1000:.3f} ms")
    assert best < 0.05  # generous on purpose: it must never be flaky
