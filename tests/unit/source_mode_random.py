"""Seeded random health timelines for the A19 property and consistency tests.

Everything here is MADE UP. The runs go through the REAL step 1 adapter and the REAL decision.
Error lines and summaries carry a planted marker, so a leak into a decision would be seen.
"""

import random
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Literal

from fanfeed.config.fallback import FallbackSettings
from fanfeed.scheduler.capability_health import (
    CAPABILITY_PLANS,
    CapabilityHealth,
    CapabilityName,
    JobRun,
    build_capability_health,
)
from fanfeed.scheduler.due_jobs import JobKind
from fanfeed.scheduler.source_mode import decide_source_mode
from fanfeed.scheduler.source_mode_types import ModeDecision, ModeState
from fanfeed.sources.fetch.health import HealthSnapshot

SEED = 19_004
T0 = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
MARKER = "PLANTED https://example.invalid/body Arsenal"
WITH_FALLBACK = (CapabilityName.LIVE_STATE, CapabilityName.EVENTS, CapabilityName.LINEUPS)
WITHOUT_FALLBACK = (CapabilityName.RATINGS, CapabilityName.FIXTURES)
ERRORS = (
    "SourceBlockedError",
    "SourceCoolDownError",
    "SourceTimeoutError",
    "SourceFormatError",
    "SourceEmptyResultError",
    "SourceUnavailableError",
)
COVERAGE = (None, 0.0, 0.3, 0.4999, 0.5, 0.8, 1.0)
GAPS = (1, 5, 15, 15, 15, 30, 45, 60, 120, 300, 900, 1900)


@dataclass(frozen=True, slots=True)
class Step:
    capability: CapabilityName
    before: ModeState
    primary: CapabilityHealth
    fallback: CapabilityHealth | None
    coverage: float | None
    now: datetime
    restarted: bool
    decision: ModeDecision


def _run(rng: random.Random, job: JobKind, failing: bool, error: str) -> JobRun | None:
    roll = rng.random()
    if roll < 0.08:
        return None
    if roll < 0.11:
        return JobRun("skipped", {"note": MARKER})
    if roll < 0.13:
        return JobRun("timed_out")
    ok = (rng.random() < 0.08) if failing else (rng.random() < 0.95)
    summary: dict[str, int | str] = {"requests": 1, "note": MARKER}
    if job is JobKind.LIVE_POLL:
        summary["extra_failed"] = int(ok and rng.random() < 0.05)
    elif job in (JobKind.EVENTS_POLL, JobKind.LINEUPS_POLL):
        summary["polled"] = int(ok)
        for code in ("blocked", "timeout", "changed_format", "empty", "cooldown", "other"):
            summary[f"errors_{code}"] = 0
        if not ok:
            summary["errors_other"] = 1
    elif job is JobKind.FIXTURES_REFRESH:
        summary["leagues_failed"] = 0
    if ok:
        return JobRun("ok", summary)
    return JobRun("failed", summary, (f"poll failed: {MARKER} ({error})",))


def timeline(
    rng: random.Random,
    capability: CapabilityName,
    settings: FallbackSettings,
    steps: int,
) -> Iterator[Step]:
    """One random timeline. Health stays good or bad for a while, so every rule can fire."""
    plan = CAPABILITY_PLANS[capability]
    sources = (plan.primary_source, plan.fallback_source)
    health: list[CapabilityHealth | None] = [None, None]
    state = ModeState()
    now = T0
    failing = [False, False]
    breaker = [False, False]
    error = ["SourceTimeoutError", "SourceTimeoutError"]
    work = True
    coverage: float | None = None
    flappy = rng.random() < 0.3  # short phases: many switches, so freezes happen
    for _ in range(steps):
        now += timedelta(seconds=rng.choice(GAPS[:8] if flappy else GAPS))
        restarted = rng.random() < 0.01
        if restarted:
            state = ModeState()
            if rng.random() < 0.5:
                health = [None, None]
        for side in (0, 1):
            if rng.random() < (0.35 if flappy else 0.08):
                failing[side] = not failing[side]
                error[side] = rng.choice(ERRORS)
            breaker[side] = failing[side] and rng.random() < 0.15
        if rng.random() < 0.08:
            work = not work
        if rng.random() < 0.1:
            coverage = rng.choice(COVERAGE)
        for side, source in enumerate(sources):
            if source is None:
                continue
            status: Literal["open", "closed"] = "open" if breaker[side] else "closed"
            health[side] = build_capability_health(
                capability=capability,
                source=source,
                previous=health[side],
                snapshot=HealthSnapshot(source, now, 0, 0, 0, 0, 0, None, status, None),
                run=_run(rng, plan.primary_job, failing[side], error[side]),
                work_open=work,
                now=now,
            ).health
        primary, fallback = health[0], health[1]
        assert primary is not None
        before = replace(state)
        decision = decide_source_mode(
            capability=capability,
            state=state,
            primary=primary,
            fallback=fallback,
            link_coverage=coverage,
            now=now,
            settings=settings,
        )
        assert state == before  # the input state is not mutated
        yield Step(capability, state, primary, fallback, coverage, now, restarted, decision)
        state = decision.state
