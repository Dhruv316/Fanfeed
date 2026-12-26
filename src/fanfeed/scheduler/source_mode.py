"""The mode decision of the source fallback (A19 step 2). PURE: no I/O, no clock read, no
randomness, no change of an input. It only decides; it never changes data.

THE CALLER (A19a) keeps `decision.state`, passes it back next time, and evaluates after each
finished primary run.

RULES.
- NO FALLBACK (the capability table has no fallback source): always `primary_only`.
- PRIMARY MODE switches to `fallback` only while work is open and after the least time in primary
  mode, when any of these holds (all that hold are listed, in the order of the codes):
  (a) the primary breaker is open;
  (b) enough failed runs in a row AND enough time since the last success;
  (c) no success for the configured time while work is open;
  (d) `changed_format` in the configured number of runs in a row (1 or 2).
  For (b) a primary that never succeeded is measured from `work_open_since`. For (c) the time is
  measured from the LATER of the last success and `work_open_since`, so an old success from before
  this work opened does not switch by itself.
- NO WORK in primary mode: the mode never changes.
- FALLBACK MODE: the primary is probed. A NEW PROBE is a `last_success_at` later than
  `state.probe_seen_at`; the counter then grows by one, never above the health value's
  `consecutive_successes` (so a failure between two evaluations restarts the count). Failures in
  the health value reset the counter. The same values evaluated twice count once. It switches back
  when the counter is high enough and the least time in fallback mode has passed. This needs no open
  work: the counter holds real probe results only.
- AFTER A SWITCH: `since` is now, the counter is zero, the switch time is added (times older than
  one hour are dropped) and `frozen_until` stays as it was.

After a restart the state is new: `primary`, and `since` and `work_open_since` start at the first
evaluation, so switching again takes about the trigger thresholds.
"""

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Final

from fanfeed.config.fallback import FallbackSettings
from fanfeed.scheduler.capability_health import (
    CAPABILITY_PLANS,
    CapabilityHealth,
    CapabilityName,
    HealthErrorCode,
    SourceName,
)
from fanfeed.scheduler.source_mode_types import (
    Mode,
    ModeDecision,
    ModeReason,
    ModeReasonCode,
    ModeState,
)

SWITCH_HISTORY: Final = timedelta(hours=1)


def _check(health: CapabilityHealth, capability: CapabilityName, source: SourceName | None) -> None:
    if health.capability != capability or health.source != source:
        raise ValueError("a health value belongs to another capability or source")


def _passed(start: datetime, now: datetime, seconds: float) -> bool:
    return now - start >= timedelta(seconds=seconds)


def _decision(
    capability: CapabilityName,
    old: ModeState,
    state: ModeState,
    reasons: tuple[ModeReasonCode, ...] = (),
) -> ModeDecision:
    return ModeDecision(
        capability=capability,
        mode=state.mode,
        changed=state.mode != old.mode and state.mode is not Mode.PRIMARY_ONLY,
        reasons=tuple(ModeReason(code) for code in reasons),
        state=state,
        probe_primary=state.mode in (Mode.FALLBACK, Mode.BOTH_DOWN),
    )


def _switched(state: ModeState, mode: Mode, now: datetime) -> ModeState:
    recent = tuple(at for at in state.switch_times if now - at <= SWITCH_HISTORY)
    return replace(state, mode=mode, since=now, probe_successes=0, switch_times=(*recent, now))


def _triggers(
    primary: CapabilityHealth,
    work_open_since: datetime,
    now: datetime,
    settings: FallbackSettings,
) -> tuple[ModeReasonCode, ...]:
    """The primary triggers that hold, in the fixed order. Work must be open."""
    found: list[ModeReasonCode] = []
    success = primary.last_success_at
    if primary.breaker_open:
        found.append(ModeReasonCode.PRIMARY_BREAKER_OPEN)
    if primary.consecutive_failures >= settings.fallback_failed_runs_to_switch and _passed(
        success or work_open_since, now, settings.fallback_min_seconds_since_success
    ):
        found.append(ModeReasonCode.PRIMARY_CONSECUTIVE_FAILURES)
    anchor = work_open_since if success is None else max(success, work_open_since)
    if _passed(anchor, now, settings.fallback_no_success_seconds):
        found.append(ModeReasonCode.PRIMARY_STALE)
    last_codes = (primary.last_error, primary.previous_error)
    if all(
        code is HealthErrorCode.CHANGED_FORMAT
        for code in last_codes[: settings.fallback_format_error_runs]
    ):
        found.append(ModeReasonCode.PRIMARY_CHANGED_FORMAT)
    return tuple(found)


def _count_probes(state: ModeState, primary: CapabilityHealth) -> ModeState:
    success = primary.last_success_at
    new = success is not None and (state.probe_seen_at is None or success > state.probe_seen_at)
    count = state.probe_successes
    if primary.consecutive_failures > 0:
        count = 0
    elif new:
        count = min(count + 1, primary.consecutive_successes)
    return replace(
        state, probe_successes=count, probe_seen_at=success if new else state.probe_seen_at
    )


def _later_rules(
    decision: ModeDecision,
    *,
    previous: ModeState,
    fallback: CapabilityHealth | None,
    link_coverage: float | None,
    now: datetime,
    settings: FallbackSettings,
) -> ModeDecision:
    """EXTENSION POINT FOR A19 STEP 3: nothing here is implemented yet.

    Step 3 inserts, in this function: the both-down rule (from `fallback`), the coverage flag
    (from `link_coverage`) and the flap guard (from `decision.state.switch_times`,
    `previous.frozen_until` and `now`). Until then the decision passes through unchanged.
    """
    return decision


def decide_source_mode(
    *,
    capability: CapabilityName,
    state: ModeState,
    primary: CapabilityHealth,
    fallback: CapabilityHealth | None,
    link_coverage: float | None,
    now: datetime,
    settings: FallbackSettings,
) -> ModeDecision:
    """The mode of one capability now. See the module text for the rules.

    A naive `now`, or a health value of another capability or source, is a ValueError.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware (UTC)")
    plan = CAPABILITY_PLANS[capability]
    _check(primary, capability, plan.primary_source)
    if fallback is not None:
        _check(fallback, capability, plan.fallback_source)
    if plan.fallback_source is None:
        return _decision(capability, state, replace(state, mode=Mode.PRIMARY_ONLY))

    since = state.since or now
    opened = (state.work_open_since or now) if primary.work_open else None
    current = replace(state, since=since, work_open_since=opened)
    reasons: tuple[ModeReasonCode, ...] = ()
    if current.mode is Mode.PRIMARY:
        if opened is not None and _passed(since, now, settings.fallback_min_primary_seconds):
            reasons = _triggers(primary, opened, now, settings)
            if reasons:
                current = _switched(current, Mode.FALLBACK, now)
                current = replace(current, probe_seen_at=primary.last_success_at)
    else:
        current = _count_probes(current, primary)
        if current.probe_successes >= settings.fallback_back_probe_successes and _passed(
            since, now, settings.fallback_min_fallback_seconds
        ):
            reasons = (ModeReasonCode.PRIMARY_RECOVERED,)
            current = _switched(current, Mode.PRIMARY, now)

    return _later_rules(
        _decision(capability, state, current, reasons),
        previous=state,
        fallback=fallback,
        link_coverage=link_coverage,
        now=now,
        settings=settings,
    )
