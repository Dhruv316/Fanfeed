"""Mode types of the source fallback (A19 step 2): immutable values and the ONE reason table.

Same conventions as `live_update_flags` (A11): codes, severity and fixed message live in
`MODE_REASON_RULES` and nowhere else. A message never holds body text, a name, a URL or a value.

SEVERITY (the A08a `FlagSeverity`): `ERROR` says a source is not doing its job; `WARNING` is
information. The `step` of a rule says which A19 step produces the code: codes of step 3 are
reserved here and are not produced yet.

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
from fanfeed.validate.fixture_flags import FlagSeverity


class Mode(StrEnum):
    """Which source serves a capability. `both_down` is produced from A19 step 3 on."""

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
    FALLBACK_UNHEALTHY = "fallback_unhealthy"
    FALLBACK_COVERAGE_LOW = "fallback_coverage_low"
    MODE_FLAPPING = "mode_flapping"


@dataclass(frozen=True, slots=True)
class ModeReasonRule:
    severity: FlagSeverity
    step: int  # the A19 step that produces the code
    message: str


def _rule(severity: FlagSeverity, step: int, message: str) -> ModeReasonRule:
    return ModeReasonRule(severity, step, message)


_ERROR = FlagSeverity.ERROR
_INFO = FlagSeverity.WARNING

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
            _INFO, 2, "the primary passed enough probes in a row"
        ),
        ModeReasonCode.FALLBACK_FAILING: _rule(_ERROR, 3, "the fallback source is failing"),
        ModeReasonCode.FALLBACK_UNHEALTHY: _rule(_ERROR, 3, "the fallback source is unhealthy"),
        ModeReasonCode.FALLBACK_COVERAGE_LOW: _rule(
            _INFO, 3, "the fallback covers too few of the matches"
        ),
        ModeReasonCode.MODE_FLAPPING: _rule(_INFO, 3, "the mode switched too often"),
    }
)


@dataclass(frozen=True, slots=True)
class ModeReason:
    code: ModeReasonCode

    @property
    def severity(self) -> FlagSeverity:
        return MODE_REASON_RULES[self.code].severity

    @property
    def message(self) -> str:
        return MODE_REASON_RULES[self.code].message


@dataclass(frozen=True, slots=True)
class ModeState:
    """Everything one capability's decision needs from earlier evaluations."""

    mode: Mode = Mode.PRIMARY
    since: datetime | None = None  # None: never evaluated
    probe_successes: int = 0  # successful primary probes in a row, in fallback mode
    switch_times: tuple[datetime, ...] = ()  # the switches of the last hour
    frozen_until: datetime | None = None  # used from A19 step 3 on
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
