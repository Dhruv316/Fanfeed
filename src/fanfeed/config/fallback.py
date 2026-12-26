"""Source fallback settings (A19 step 1): the numbers behind the switch between sources.

A separate model, like `LiveUpdateSettings`, so the accepted settings stay as they were. A field
is read from FANFEED_<FIELD>, for example FANFEED_FALLBACK_FAILED_RUNS_TO_SWITCH. Nothing here is
a secret and nothing here reads a clock or a database. Nothing uses these values yet: A19 steps 2
and 3 (the mode decision) and A19a (the probe planning) do.

EVERY DEFAULT IS A PROPOSAL (A19 prompt), and so is every upper bound: the owner may change them.
Times are in seconds.
"""

import os
from collections.abc import Mapping
from typing import Final, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from fanfeed.config.settings import SettingsError, variable_name

DEFAULT_FAILED_RUNS_TO_SWITCH: Final = 3
DEFAULT_MIN_SECONDS_SINCE_SUCCESS: Final = 45.0
DEFAULT_NO_SUCCESS_SECONDS: Final = 120.0
DEFAULT_FORMAT_ERROR_RUNS: Final = 2
# The health values hold the last and the previous error code, so no more than 2 can be seen.
MAX_FORMAT_ERROR_RUNS: Final = 2
DEFAULT_BACK_PROBE_SUCCESSES: Final = 3
DEFAULT_MIN_FALLBACK_SECONDS: Final = 120.0
DEFAULT_PROBE_INTERVAL_SECONDS: Final = 60.0
DEFAULT_MIN_PRIMARY_SECONDS: Final = 60.0
DEFAULT_FLAP_MAX_SWITCHES: Final = 4  # MORE than this many switches in the window freezes
DEFAULT_FLAP_WINDOW_SECONDS: Final = 1800.0
DEFAULT_FLAP_FREEZE_SECONDS: Final = 900.0
MIN_FLAP_FREEZE_SECONDS: Final = 60.0
DEFAULT_FAILING_RUNS: Final = 3
DEFAULT_LOW_COVERAGE_PERCENT: Final = 50.0
MAX_COUNT: Final = 100
MAX_SECONDS: Final = 86400.0

PROPOSAL_FIELDS: Final = frozenset(
    {
        "fallback_failed_runs_to_switch",
        "fallback_min_seconds_since_success",
        "fallback_no_success_seconds",
        "fallback_format_error_runs",
        "fallback_back_probe_successes",
        "fallback_min_fallback_seconds",
        "fallback_probe_interval_seconds",
        "fallback_min_primary_seconds",
        "fallback_flap_max_switches",
        "fallback_flap_window_seconds",
        "fallback_flap_freeze_seconds",
        "fallback_failing_runs",
        "fallback_low_coverage_percent",
    }
)


class FallbackSettings(BaseModel):
    """Settings of the source fallback. All defaults are PROPOSALS."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    # Switching from the primary to the fallback.
    fallback_failed_runs_to_switch: int = Field(
        default=DEFAULT_FAILED_RUNS_TO_SWITCH, ge=1, le=MAX_COUNT
    )
    fallback_min_seconds_since_success: float = Field(
        default=DEFAULT_MIN_SECONDS_SINCE_SUCCESS, gt=0, le=MAX_SECONDS, allow_inf_nan=False
    )
    fallback_no_success_seconds: float = Field(
        default=DEFAULT_NO_SUCCESS_SECONDS, gt=0, le=MAX_SECONDS, allow_inf_nan=False
    )
    fallback_format_error_runs: int = Field(
        default=DEFAULT_FORMAT_ERROR_RUNS, ge=1, le=MAX_FORMAT_ERROR_RUNS
    )
    # Switching back.
    fallback_back_probe_successes: int = Field(
        default=DEFAULT_BACK_PROBE_SUCCESSES, ge=1, le=MAX_COUNT
    )
    fallback_min_fallback_seconds: float = Field(
        default=DEFAULT_MIN_FALLBACK_SECONDS, gt=0, le=MAX_SECONDS, allow_inf_nan=False
    )
    fallback_probe_interval_seconds: float = Field(
        default=DEFAULT_PROBE_INTERVAL_SECONDS, gt=0, le=MAX_SECONDS, allow_inf_nan=False
    )
    fallback_min_primary_seconds: float = Field(
        default=DEFAULT_MIN_PRIMARY_SECONDS, gt=0, le=MAX_SECONDS, allow_inf_nan=False
    )
    # The flap guard.
    fallback_flap_max_switches: int = Field(default=DEFAULT_FLAP_MAX_SWITCHES, ge=1, le=MAX_COUNT)
    fallback_flap_window_seconds: float = Field(
        default=DEFAULT_FLAP_WINDOW_SECONDS, gt=0, le=MAX_SECONDS, allow_inf_nan=False
    )
    fallback_flap_freeze_seconds: float = Field(
        default=DEFAULT_FLAP_FREEZE_SECONDS,
        ge=MIN_FLAP_FREEZE_SECONDS,
        le=MAX_SECONDS,
        allow_inf_nan=False,
    )
    # Information about the fallback.
    fallback_failing_runs: int = Field(default=DEFAULT_FAILING_RUNS, ge=1, le=MAX_COUNT)
    fallback_low_coverage_percent: float = Field(
        default=DEFAULT_LOW_COVERAGE_PERCENT, ge=0, le=100, allow_inf_nan=False
    )

    @field_validator("*", mode="before")
    @classmethod
    def _clean(cls, value: object) -> object:
        # A bool is an int to Python; a setting of True or False is always a mistake.
        if isinstance(value, bool):
            raise ValueError("a number is needed, not true or false")
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _probe_fits_in_fallback_time(self) -> Self:
        if self.fallback_probe_interval_seconds > self.fallback_min_fallback_seconds:
            raise ValueError(
                f"{variable_name('fallback_probe_interval_seconds')} must not be longer than "
                f"{variable_name('fallback_min_fallback_seconds')}"
            )
        return self


def load_fallback_settings(env: Mapping[str, str] | None = None) -> FallbackSettings:
    """Read the fallback settings from `env` (default: the process environment)."""
    source = os.environ if env is None else env
    raw: dict[str, str] = {}
    for field_name in FallbackSettings.model_fields:
        variable = variable_name(field_name)
        if variable in source:
            raw[field_name] = source[variable]
    try:
        return FallbackSettings.model_validate(raw)
    except ValidationError as exc:
        problems = []
        for error in exc.errors():
            if not error["loc"]:  # the rule across two fields names both itself
                problems.append(error["msg"])
                continue
            field_name = str(error["loc"][0])
            problems.append(f"{variable_name(field_name)}: {error['msg']} (got {error['input']!r})")
        raise SettingsError("Invalid configuration. " + "; ".join(problems)) from exc
