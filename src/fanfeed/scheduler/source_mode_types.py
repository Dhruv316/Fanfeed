"""Mode types of the source fallback (A19 step 2): immutable values and the ONE reason table.

Same conventions as `live_update_flags` (A11): codes, severity and fixed message live in
`MODE_REASON_RULES` and nowhere else. A message never holds body text, a name, a URL or a value.

SEVERITY (`ModeSeverity`): `ERROR` says the primary source is not doing its job; `WARNING` asks
for attention; `INFO` is information only. The `step` of a rule says which A19 step added it.

THE REASONS OF A DECISION are of two kinds. A SWITCH reason (the primary codes,
`primary_recovered`, `fallback_failing`, `fallback_recovered`) is listed only on the decision that
switches. A STANDING flag (`mode_flapping`, `fallback_unhealthy`, `fallback_coverage_low`) is
listed on every decision while its condition holds.

`ModeState` lives in memory and may be lost at any time. A new `ModeState()` is `primary` with no
history, which is safe: the same rules switch again after the same thresholds.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from fanfeed.scheduler.capability_health import CapabilityName


class Mode(StrEnum):
    """Which source serves a capability. `both_down`: primary and fallback are both failing."""

    PRIMARY = "primary"
    FALLBACK = "fallback"
    BOTH_DOWN = "both_down"
    PRIMARY_ONLY = "primary_only"  # the capability has no fallback


class ModeReasonCode(StrEnum):
    """The order here is the order of the reasons on a decision."""

    PRIMARY_BREAKER_OPEN = "primary_breaker_open"
    PRIMARY_CONSECUTIVE_FAILURES = "primary_consecutive_failures"
    PRIMARY_STALE = "primary_stale"
    PRIMARY_CHANGED_FORMAT = "primary_changed_format"
    PRIMARY_RECOVERED = "primary_recovered"
    FALLBACK_FAILING = "fallback_failing"
    FALLBACK_RECOVERED = "fallback_recovered"
    MODE_FLAPPING = "mode_flapping"
    FALLBACK_UNHEALTHY = "fallback_unhealthy"
    FALLBACK_COVERAGE_LOW = "fallback_coverage_low"


class ModeSeverity(StrEnum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


@dataclass(frozen=True, slots=True)
class ModeReasonRule:
    severity: ModeSeverity
    step: int  # the A19 step that produces the code
    message: str


def _rule(severity: ModeSeverity, step: int, message: str) -> ModeReasonRule:
    return ModeReasonRule(severity, step, message)


_ERROR = ModeSeverity.ERROR
_WARNING = ModeSeverity.WARNING
_INFO = ModeSeverity.INFO

MODE_REASON_RULES: Final[Mapping[ModeReasonCode, ModeReasonRule]] = MappingProxyType(
    {
        ModeReasonCode.PRIMARY_BREAKER_OPEN: _rule(
            _ERROR, 2, "the circuit breaker of the primary source is open"
        ),
        ModeReasonCode.PRIMARY_CONSECUTIVE_FAILURES: _rule(
            _ERROR, 2, "the primary failed several runs in a row"
        ),
        ModeReasonCode.PRIMARY_STALE: _rule(
            _ERROR, 2, "the primary had no success for too long while work is open"
        ),
        ModeReasonCode.PRIMARY_CHANGED_FORMAT: _rule(
            _ERROR, 2, "the primary reported a changed format"
        ),
        ModeReasonCode.PRIMARY_RECOVERED: _rule(
            _WARNING, 2, "the primary passed enough probes in a row"
        ),
        ModeReasonCode.FALLBACK_FAILING: _rule(
            _WARNING, 3, "the fallback is failing while it is needed"
        ),
        ModeReasonCode.FALLBACK_RECOVERED: _rule(_WARNING, 3, "the fallback is no longer failing"),
        ModeReasonCode.MODE_FLAPPING: _rule(
            _WARNING, 3, "the mode switched too often and is frozen"
        ),
        ModeReasonCode.FALLBACK_UNHEALTHY: _rule(
            _INFO, 3, "the fallback is failing but is not in use"
        ),
        ModeReasonCode.FALLBACK_COVERAGE_LOW: _rule(
            _INFO, 3, "the fallback covers too few of the matches"
        ),
    }
)


@dataclass(frozen=True, slots=True)
class ModeReason:
    code: ModeReasonCode
    coverage: float | None = None  # the fraction, only on `fallback_coverage_low`

    @property
    def severity(self) -> ModeSeverity:
        return MODE_REASON_RULES[self.code].severity

    @property
    def message(self) -> str:
        text = MODE_REASON_RULES[self.code].message
        if self.coverage is None:
            return text
        return f"{text} (coverage {self.coverage * 100:.4g} percent)"


@dataclass(frozen=True, slots=True)
class ModeState:
    """Everything one capability's decision needs from earlier evaluations."""

    mode: Mode = Mode.PRIMARY
    # When primary mode, or the not-primary state (fallback and both_down together), began.
    since: datetime | None = None  # None: never evaluated
    probe_successes: int = 0  # successful primary probes in a row, when not in primary mode
    switch_times: tuple[datetime, ...] = ()  # the switches of the last hour
    frozen_until: datetime | None = None  # the flap guard; a time that passed means nothing
    probe_seen_at: datetime | None = None  # the newest primary success already looked at
    work_open_since: datetime | None = None  # when the work that is open now was first seen


@dataclass(frozen=True, slots=True)
class ModeDecision:
    capability: CapabilityName
    mode: Mode
    changed: bool
    reasons: tuple[ModeReason, ...]
    state: ModeState
    probe_primary: bool  # run the primary job at the probe interval
