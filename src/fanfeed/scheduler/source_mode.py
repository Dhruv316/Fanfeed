"""The mode decision of the source fallback (A19 steps 2 and 3). PURE: no I/O, no clock read, no
randomness, no change of an input. It only decides; it never changes data.

THE CALLER (A19a) keeps `decision.state`, passes it back next time, and evaluates after each
finished run of either source.

ORDER OF RULES.
| # | rule | what it does |
|---|------|--------------|
| 1 | no fallback | always `primary_only`, no flags, no probe |
| 2 | no work | no primary trigger, no both_down entry or exit; probes still count |
| 3 | freeze | while frozen no switch, except out of `both_down` |
| 4 | primary triggers | `primary` to `fallback` (or straight to `both_down`, see 5) |
| 5 | both_down | entry from `fallback`; exit to `fallback` |
| 6 | probes | count them; back to `primary` from `fallback` or `both_down` |
| 7 | flap guard | after a switch: freeze when there are too many switches |
| 8 | flags | `mode_flapping`, `fallback_unhealthy`, `fallback_coverage_low` |

PRIMARY TRIGGERS. Only while work is open and after the least time in primary mode (all that hold
are listed, in the order of the codes):
  (a) the primary breaker is open;
  (b) enough failed runs in a row AND enough time since the last success;
  (c) no success for the configured time while work is open;
  (d) `changed_format` in the configured number of runs in a row (1 or 2).
For (b) a primary that never succeeded is measured from `work_open_since`. For (c) the time is
measured from the LATER of the last success and `work_open_since`, so an old success from before
this work opened does not switch by itself.

FAILING FALLBACK: its breaker is open, or its failed runs in a row reach the setting. Nothing else
(no age of a success) makes it failing. Without a fallback health value nothing is known: it is
neither failing nor recovered.

BOTH DOWN. From `fallback`, when the fallback is failing and work is open. When the primary
triggers and the fallback is failing at the same evaluation, the result is `both_down` at once,
as ONE switch. It leaves to `primary` by the probe rule, or to `fallback` when the fallback is
no longer failing and work is open. When both hold, `primary` wins. A primary that is ready also
wins over the entry from `fallback`.

PROBES. A NEW PROBE is a `last_success_at` later than `state.probe_seen_at`; the counter then grows
by one, never above the health value's `consecutive_successes` (so a failure between two
evaluations restarts the count). Failures in the health value reset the counter. The same values
evaluated twice count once. It switches back when the counter is high enough and the least time
in the not-primary state has passed. This needs no open work.

AFTER A SWITCH the switch time is added (times older than one hour are dropped). Between `primary`
and another mode, `since` is now and the counter is zero. Between `fallback` and `both_down` both
are KEPT: `since` is when the not-primary state began, and primary probes are not lost.

FLAP GUARD. The switch that goes over the limit HAPPENS, then the mode is frozen: after a switch,
when more than the limit of switches lie inside the window (a switch exactly one window old still
counts), `frozen_until` is set. A switch out of `both_down` during a freeze does not move it. At
`frozen_until` the freeze is over, silently; the next switch is judged like any other, so it can
freeze again while older switches are still inside the window.

After a restart the state is new: `primary`, no history, no freeze, and `since` and
`work_open_since` start at the first evaluation, so switching again takes about the trigger
thresholds.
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
    reasons: tuple[ModeReason, ...] = (),
) -> ModeDecision:
    return ModeDecision(
        capability=capability,
        mode=state.mode,
        changed=state.mode != old.mode and state.mode is not Mode.PRIMARY_ONLY,
        reasons=reasons,
        state=state,
        probe_primary=state.mode in (Mode.FALLBACK, Mode.BOTH_DOWN),
    )


def _switched(state: ModeState, mode: Mode, now: datetime) -> ModeState:
    recent = tuple(at for at in state.switch_times if now - at <= SWITCH_HISTORY)
    switched = replace(state, mode=mode, switch_times=(*recent, now))
    if Mode.PRIMARY in (state.mode, mode):  # not between `fallback` and `both_down`
        switched = replace(switched, since=now, probe_successes=0)
    return switched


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


def _failing(fallback: CapabilityHealth | None, settings: FallbackSettings) -> bool:
    return fallback is not None and (
        fallback.breaker_open or fallback.consecutive_failures >= settings.fallback_failing_runs
    )


def _frozen(state: ModeState, now: datetime) -> bool:
    return state.frozen_until is not None and now < state.frozen_until


def _guard(state: ModeState, now: datetime, settings: FallbackSettings) -> ModeState:
    """Call after a switch: freeze when the window holds more switches than the limit."""
    if _frozen(state, now):  # a freeze is never extended
        return state
    window = timedelta(seconds=settings.fallback_flap_window_seconds)
    count = sum(1 for at in state.switch_times if now - at <= window)
    if count <= settings.fallback_flap_max_switches:
        return state
    until = now + timedelta(seconds=settings.fallback_flap_freeze_seconds)
    return replace(state, frozen_until=until)


def _standing_flags(
    state: ModeState,
    fallback: CapabilityHealth | None,
    link_coverage: float | None,
    now: datetime,
    settings: FallbackSettings,
) -> tuple[ModeReason, ...]:
    """The flags of the resulting state, in the order of the codes."""
    flags: list[ModeReason] = []
    if _frozen(state, now):
        flags.append(ModeReason(ModeReasonCode.MODE_FLAPPING))
    if state.mode is Mode.PRIMARY and _failing(fallback, settings):
        flags.append(ModeReason(ModeReasonCode.FALLBACK_UNHEALTHY))
    if link_coverage is not None and link_coverage < settings.fallback_low_coverage_percent / 100:
        flags.append(ModeReason(ModeReasonCode.FALLBACK_COVERAGE_LOW, link_coverage))
    return tuple(flags)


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
    held = _frozen(current, now) and current.mode is not Mode.BOTH_DOWN
    needed_but_failing = opened is not None and _failing(fallback, settings)
    reasons: tuple[ModeReasonCode, ...] = ()
    if current.mode is Mode.PRIMARY:
        waited = _passed(since, now, settings.fallback_min_primary_seconds)
        if not held and opened is not None and waited:
            reasons = _triggers(primary, opened, now, settings)
            if reasons:
                target = Mode.FALLBACK
                if needed_but_failing:
                    target = Mode.BOTH_DOWN
                    reasons = (*reasons, ModeReasonCode.FALLBACK_FAILING)
                current = _switched(current, target, now)
                current = replace(current, probe_seen_at=primary.last_success_at)
    else:
        current = _count_probes(current, primary)
        ready = current.probe_successes >= settings.fallback_back_probe_successes and _passed(
            since, now, settings.fallback_min_fallback_seconds
        )
        if held:
            pass
        elif ready:
            reasons = (ModeReasonCode.PRIMARY_RECOVERED,)
            current = _switched(current, Mode.PRIMARY, now)
        elif current.mode is Mode.FALLBACK and needed_but_failing:
            reasons = (ModeReasonCode.FALLBACK_FAILING,)
            current = _switched(current, Mode.BOTH_DOWN, now)
        elif (
            current.mode is Mode.BOTH_DOWN
            and opened is not None
            and fallback is not None
            and not _failing(fallback, settings)
        ):
            reasons = (ModeReasonCode.FALLBACK_RECOVERED,)
            current = _switched(current, Mode.FALLBACK, now)

    if current.mode is not state.mode:
        current = _guard(current, now, settings)
    flags = _standing_flags(current, fallback, link_coverage, now, settings)
    switch_reasons = tuple(ModeReason(code) for code in reasons)
    return _decision(capability, state, current, (*switch_reasons, *flags))
