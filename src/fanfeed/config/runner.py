"""Runner settings (A09a): the clock tick, list re-reads, time limits and retry back-off.

A separate model from `Settings` and `SchedulerSettings`, so the accepted settings (A01 to A09)
stay exactly as they were. Variables are named FANFEED_<FIELD>, for example
FANFEED_TICK_INTERVAL_SECONDS. Nothing here is a secret. Nothing here reads a clock or a
database.

EVERY default below is a PROPOSAL (A09a prompt, part 1): the owner has not decided any of them.
All times are in seconds.
"""

import os
from collections.abc import Mapping
from typing import Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from fanfeed.config.settings import SettingsError, variable_name

# How often the runner wakes up to look at the clock. Cheap: no query is made in a tick.
DEFAULT_TICK_INTERVAL_SECONDS = 2.0
MIN_TICK_INTERVAL_SECONDS = 0.5
MAX_TICK_INTERVAL_SECONDS = 30.0

# How often the match list is read again from the database (and right after a fixtures refresh).
DEFAULT_MATCH_LIST_REFRESH_SECONDS = 60.0
MIN_MATCH_LIST_REFRESH_SECONDS = 10.0
MAX_MATCH_LIST_REFRESH_SECONDS = 3600.0

# The longest one job may run. A longer job is cancelled and counted as failed.
DEFAULT_JOB_TIMEOUT_SECONDS = 60.0
MIN_JOB_TIMEOUT_SECONDS = 1.0
MAX_JOB_TIMEOUT_SECONDS = 600.0

# At shutdown, running jobs get this long to finish. After that they are cancelled.
DEFAULT_SHUTDOWN_GRACE_SECONDS = 10.0
MAX_SHUTDOWN_GRACE_SECONDS = 120.0

# Waits between two tries to read the match list while the database cannot be reached: the base,
# doubled after each failure, never more than the cap.
DEFAULT_DB_RETRY_BASE_SECONDS = 5.0
MIN_DB_RETRY_BASE_SECONDS = 1.0
MAX_DB_RETRY_BASE_SECONDS = 300.0
DEFAULT_DB_RETRY_CAP_SECONDS = 60.0
MIN_DB_RETRY_CAP_SECONDS = 1.0
MAX_DB_RETRY_CAP_SECONDS = 3600.0

# How often the one summary line is logged.
DEFAULT_SUMMARY_LOG_INTERVAL_SECONDS = 300.0
MIN_SUMMARY_LOG_INTERVAL_SECONDS = 10.0
MAX_SUMMARY_LOG_INTERVAL_SECONDS = 86400.0

# Every field of this model is a proposal, none is an owner decision.
PROPOSAL_FIELDS: frozenset[str] = frozenset(
    {
        "tick_interval_seconds",
        "match_list_refresh_seconds",
        "job_timeout_seconds",
        "shutdown_grace_seconds",
        "db_retry_base_seconds",
        "db_retry_cap_seconds",
        "summary_log_interval_seconds",
    }
)


class RunnerSettings(BaseModel):
    """Runner settings. A field is read from FANFEED_<FIELD>. All times are in seconds."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    tick_interval_seconds: float = Field(
        default=DEFAULT_TICK_INTERVAL_SECONDS,
        ge=MIN_TICK_INTERVAL_SECONDS,
        le=MAX_TICK_INTERVAL_SECONDS,
        allow_inf_nan=False,
    )
    match_list_refresh_seconds: float = Field(
        default=DEFAULT_MATCH_LIST_REFRESH_SECONDS,
        ge=MIN_MATCH_LIST_REFRESH_SECONDS,
        le=MAX_MATCH_LIST_REFRESH_SECONDS,
        allow_inf_nan=False,
    )
    job_timeout_seconds: float = Field(
        default=DEFAULT_JOB_TIMEOUT_SECONDS,
        ge=MIN_JOB_TIMEOUT_SECONDS,
        le=MAX_JOB_TIMEOUT_SECONDS,
        allow_inf_nan=False,
    )
    shutdown_grace_seconds: float = Field(
        default=DEFAULT_SHUTDOWN_GRACE_SECONDS,
        ge=0,
        le=MAX_SHUTDOWN_GRACE_SECONDS,
        allow_inf_nan=False,
    )
    db_retry_base_seconds: float = Field(
        default=DEFAULT_DB_RETRY_BASE_SECONDS,
        ge=MIN_DB_RETRY_BASE_SECONDS,
        le=MAX_DB_RETRY_BASE_SECONDS,
        allow_inf_nan=False,
    )
    db_retry_cap_seconds: float = Field(
        default=DEFAULT_DB_RETRY_CAP_SECONDS,
        ge=MIN_DB_RETRY_CAP_SECONDS,
        le=MAX_DB_RETRY_CAP_SECONDS,
        allow_inf_nan=False,
    )
    summary_log_interval_seconds: float = Field(
        default=DEFAULT_SUMMARY_LOG_INTERVAL_SECONDS,
        ge=MIN_SUMMARY_LOG_INTERVAL_SECONDS,
        le=MAX_SUMMARY_LOG_INTERVAL_SECONDS,
        allow_inf_nan=False,
    )

    @field_validator("*", mode="before")
    @classmethod
    def _strip_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _cap_not_below_base(self) -> Self:
        if self.db_retry_cap_seconds < self.db_retry_base_seconds:
            raise ValueError(
                "FANFEED_DB_RETRY_CAP_SECONDS must not be smaller than "
                "FANFEED_DB_RETRY_BASE_SECONDS"
            )
        return self


def load_runner_settings(env: Mapping[str, str] | None = None) -> RunnerSettings:
    """Read the runner settings from `env` (default: the process environment) and validate."""
    source = os.environ if env is None else env
    raw: dict[str, str] = {}
    for field_name in RunnerSettings.model_fields:
        variable = variable_name(field_name)
        if variable in source:
            raw[field_name] = source[variable]
    try:
        return RunnerSettings.model_validate(raw)
    except ValidationError as exc:
        problems = []
        for error in exc.errors():
            if not error["loc"]:
                problems.append(str(error["msg"]).removeprefix("Value error, "))
                continue
            field_name = str(error["loc"][0])
            shown = f"got {error['input']!r}"
            problems.append(f"{variable_name(field_name)}: {error['msg']} ({shown})")
        raise SettingsError("Invalid configuration. " + "; ".join(problems)) from exc
