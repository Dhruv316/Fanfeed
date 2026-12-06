"""Scheduler settings (A09 part 1): how often to poll and when a match is watched.

A separate model from `Settings` so the accepted settings (A01 to A06a) stay exactly as they
were. Variables are named FANFEED_<FIELD>, for example FANFEED_LIVE_POLL_BASE_SECONDS. Nothing
here is a secret. Nothing here reads a clock or a database.

WHERE EACH DEFAULT COMES FROM (docs/BUILD_LOG.md, build 23):
- OWNER_FIELDS: decided by the owner (live 15 s plus up to 5 s, ratings about every 5 minutes,
  window 10 minutes before kickoff to 15 minutes after the final whistle).
- PROPOSAL_FIELDS: proposed in the A09 prompt, the owner may change them (fixtures refresh every
  8 hours, hard cap of 3 hours after kickoff, 2 jobs at once for the 0.15 CPU host).
- planning lookahead (48 hours) is a default from the prompt, neither of the two groups.
There is NO stale-data alert setting: that alert is built in A20.
"""

import os
from collections.abc import Mapping

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
)

from fanfeed.config.settings import SettingsError, variable_name

_MINUTE = 60
_HOUR = 3600

# Live data. Each poll waits the base time plus a random extra of up to the jitter, so with the
# defaults a live match is polled every 15 to 20 seconds. The base must not go below 10 s: more
# often would hurt the sources and the 0.15 CPU host.
DEFAULT_LIVE_POLL_BASE_SECONDS = 15.0
MIN_LIVE_POLL_BASE_SECONDS = 10.0
MAX_LIVE_POLL_BASE_SECONDS = 120.0
DEFAULT_LIVE_POLL_JITTER_SECONDS = 5.0
MAX_LIVE_POLL_JITTER_SECONDS = 60.0

# Player ratings: about every 5 minutes, plus or minus up to 10 % (a random extra of at most
# `fraction` of the interval).
DEFAULT_RATINGS_POLL_INTERVAL_SECONDS = 300.0
MIN_RATINGS_POLL_INTERVAL_SECONDS = 60.0
MAX_RATINGS_POLL_INTERVAL_SECONDS = 3600.0
DEFAULT_RATINGS_POLL_JITTER_FRACTION = 0.10
MAX_RATINGS_POLL_JITTER_FRACTION = 0.5

# Fixtures refresh (PROPOSAL): every 8 hours is three times a day.
DEFAULT_FIXTURES_REFRESH_INTERVAL_SECONDS = 8 * _HOUR
MIN_FIXTURES_REFRESH_INTERVAL_SECONDS = 15 * _MINUTE
MAX_FIXTURES_REFRESH_INTERVAL_SECONDS = 24 * _HOUR

# Watch window. Opens 10 minutes before kickoff, stays open 15 minutes after the final whistle.
DEFAULT_WINDOW_LEAD_SECONDS = 10 * _MINUTE
MAX_WINDOW_LEAD_SECONDS = _HOUR
DEFAULT_WINDOW_GRACE_SECONDS = 15 * _MINUTE
MAX_WINDOW_GRACE_SECONDS = 2 * _HOUR

# Hard cap on how long after kickoff a match that is not (yet) known to be live or finished is
# watched (PROPOSAL). A match with extra time and penalties can last about 2.5 hours.
DEFAULT_MATCH_MAX_DURATION_SECONDS = 3 * _HOUR
MIN_MATCH_MAX_DURATION_SECONDS = 2 * _HOUR
MAX_MATCH_MAX_DURATION_SECONDS = 6 * _HOUR

# How far ahead the planner looks (used by the later parts of A09).
DEFAULT_PLANNING_LOOKAHEAD_SECONDS = 48 * _HOUR
MIN_PLANNING_LOOKAHEAD_SECONDS = _HOUR
MAX_PLANNING_LOOKAHEAD_SECONDS = 14 * 24 * _HOUR

# Jobs running at the same time (PROPOSAL, for the 0.15 CPU host).
DEFAULT_MAX_CONCURRENT_JOBS = 2
MAX_MAX_CONCURRENT_JOBS = 10

OWNER_FIELDS: frozenset[str] = frozenset(
    {
        "live_poll_base_seconds",
        "live_poll_jitter_seconds",
        "ratings_poll_interval_seconds",
        "ratings_poll_jitter_fraction",
        "window_lead_seconds",
        "window_grace_seconds",
    }
)
PROPOSAL_FIELDS: frozenset[str] = frozenset(
    {
        "fixtures_refresh_interval_seconds",
        "match_max_duration_seconds",
        "max_concurrent_jobs",
    }
)


class SchedulerSettings(BaseModel):
    """Scheduler settings. A field is read from FANFEED_<FIELD>. All times are in seconds."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    live_poll_base_seconds: float = Field(
        default=DEFAULT_LIVE_POLL_BASE_SECONDS,
        ge=MIN_LIVE_POLL_BASE_SECONDS,
        le=MAX_LIVE_POLL_BASE_SECONDS,
        allow_inf_nan=False,
    )
    live_poll_jitter_seconds: float = Field(
        default=DEFAULT_LIVE_POLL_JITTER_SECONDS,
        ge=0,
        le=MAX_LIVE_POLL_JITTER_SECONDS,
        allow_inf_nan=False,
    )
    ratings_poll_interval_seconds: float = Field(
        default=DEFAULT_RATINGS_POLL_INTERVAL_SECONDS,
        ge=MIN_RATINGS_POLL_INTERVAL_SECONDS,
        le=MAX_RATINGS_POLL_INTERVAL_SECONDS,
        allow_inf_nan=False,
    )
    ratings_poll_jitter_fraction: float = Field(
        default=DEFAULT_RATINGS_POLL_JITTER_FRACTION,
        ge=0,
        le=MAX_RATINGS_POLL_JITTER_FRACTION,
        allow_inf_nan=False,
    )
    # PROPOSAL
    fixtures_refresh_interval_seconds: float = Field(
        default=DEFAULT_FIXTURES_REFRESH_INTERVAL_SECONDS,
        ge=MIN_FIXTURES_REFRESH_INTERVAL_SECONDS,
        le=MAX_FIXTURES_REFRESH_INTERVAL_SECONDS,
        allow_inf_nan=False,
    )
    window_lead_seconds: float = Field(
        default=DEFAULT_WINDOW_LEAD_SECONDS,
        ge=0,
        le=MAX_WINDOW_LEAD_SECONDS,
        allow_inf_nan=False,
    )
    window_grace_seconds: float = Field(
        default=DEFAULT_WINDOW_GRACE_SECONDS,
        ge=0,
        le=MAX_WINDOW_GRACE_SECONDS,
        allow_inf_nan=False,
    )
    # PROPOSAL
    match_max_duration_seconds: float = Field(
        default=DEFAULT_MATCH_MAX_DURATION_SECONDS,
        ge=MIN_MATCH_MAX_DURATION_SECONDS,
        le=MAX_MATCH_MAX_DURATION_SECONDS,
        allow_inf_nan=False,
    )
    planning_lookahead_seconds: float = Field(
        default=DEFAULT_PLANNING_LOOKAHEAD_SECONDS,
        ge=MIN_PLANNING_LOOKAHEAD_SECONDS,
        le=MAX_PLANNING_LOOKAHEAD_SECONDS,
        allow_inf_nan=False,
    )
    # PROPOSAL
    max_concurrent_jobs: int = Field(
        default=DEFAULT_MAX_CONCURRENT_JOBS, ge=1, le=MAX_MAX_CONCURRENT_JOBS
    )

    @field_validator("*", mode="before")
    @classmethod
    def _strip_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


def load_scheduler_settings(env: Mapping[str, str] | None = None) -> SchedulerSettings:
    """Read the scheduler settings from `env` (default: the process environment) and validate."""
    source = os.environ if env is None else env
    raw: dict[str, str] = {}
    for field_name in SchedulerSettings.model_fields:
        variable = variable_name(field_name)
        if variable in source:
            raw[field_name] = source[variable]
    try:
        return SchedulerSettings.model_validate(raw)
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
