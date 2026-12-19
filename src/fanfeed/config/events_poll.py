"""Events poll settings (A14d step 1): the numbers behind the `events_poll` job.

A separate model, like `EventUpdateSettings`, so the accepted settings stay as they were. A field
is read from FANFEED_<FIELD>, for example FANFEED_EVENTS_ENABLED. Nothing here is a secret and
nothing here reads a clock or a database. Step 1 only DEFINES them: the planner uses
`events_enabled` and the finished interval now, the handler (steps 2 and 3) uses the rest.

EVERY DEFAULT IS A PROPOSAL (A14d prompt): the owner may change it.

THE LIVE INTERVAL IS NOT A SETTING OF THIS MODEL. While a match is live the events poll runs at
the live poll interval of the A09 settings (`SchedulerSettings.live_poll_base_seconds` plus up to
`live_poll_jitter_seconds`). The helpers below read it from there, so the two can never differ.
The time budget of one run follows the same number: a fraction (default 80 percent) of the live
poll base interval, the shortest step of the live poll.
"""

import os
from collections.abc import Mapping
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from fanfeed.config.scheduler import SchedulerSettings
from fanfeed.config.settings import SettingsError, variable_name

DEFAULT_EVENTS_ENABLED: Final = True

# While the only open windows are finished matches inside the grace time: late corrections only.
DEFAULT_EVENTS_FINISHED_INTERVAL_SECONDS: Final = 60.0
MIN_EVENTS_FINISHED_INTERVAL_SECONDS: Final = 10.0
MAX_EVENTS_FINISHED_INTERVAL_SECONDS: Final = 3600.0

# The time budget of one run, as a fraction of the live poll base interval. When it is used up
# the run starts no new request; the next run continues with the next match (round-robin).
DEFAULT_EVENTS_RUN_BUDGET_FRACTION: Final = 0.8
MIN_EVENTS_RUN_BUDGET_FRACTION: Final = 0.1
MAX_EVENTS_RUN_BUDGET_FRACTION: Final = 1.0

# The most matches one run may poll (each at most once).
DEFAULT_EVENTS_MAX_MATCHES_PER_RUN: Final = 12
MIN_EVENTS_MAX_MATCHES_PER_RUN: Final = 1
MAX_EVENTS_MAX_MATCHES_PER_RUN: Final = 50

# Consecutive polls a goals-versus-score mismatch may last before it is reported as a problem.
DEFAULT_EVENTS_MISMATCH_POLLS: Final = 3
MIN_EVENTS_MISMATCH_POLLS: Final = 1
MAX_EVENTS_MISMATCH_POLLS: Final = 100

PROPOSAL_FIELDS: Final = frozenset(
    {
        "events_enabled",
        "events_finished_interval_seconds",
        "events_run_budget_fraction",
        "events_max_matches_per_run",
        "events_mismatch_polls",
    }
)

_TRUE: Final = frozenset({"true", "1", "yes", "on"})
_FALSE: Final = frozenset({"false", "0", "no", "off"})


class EventsPollSettings(BaseModel):
    """Settings of the events poll job. All defaults are PROPOSALS. Times are in seconds."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    events_enabled: bool = DEFAULT_EVENTS_ENABLED
    events_finished_interval_seconds: float = Field(
        default=DEFAULT_EVENTS_FINISHED_INTERVAL_SECONDS,
        ge=MIN_EVENTS_FINISHED_INTERVAL_SECONDS,
        le=MAX_EVENTS_FINISHED_INTERVAL_SECONDS,
        allow_inf_nan=False,
    )
    events_run_budget_fraction: float = Field(
        default=DEFAULT_EVENTS_RUN_BUDGET_FRACTION,
        ge=MIN_EVENTS_RUN_BUDGET_FRACTION,
        le=MAX_EVENTS_RUN_BUDGET_FRACTION,
        allow_inf_nan=False,
    )
    events_max_matches_per_run: int = Field(
        default=DEFAULT_EVENTS_MAX_MATCHES_PER_RUN,
        ge=MIN_EVENTS_MAX_MATCHES_PER_RUN,
        le=MAX_EVENTS_MAX_MATCHES_PER_RUN,
    )
    events_mismatch_polls: int = Field(
        default=DEFAULT_EVENTS_MISMATCH_POLLS,
        ge=MIN_EVENTS_MISMATCH_POLLS,
        le=MAX_EVENTS_MISMATCH_POLLS,
    )

    @field_validator("*", mode="before")
    @classmethod
    def _clean(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("events_enabled", mode="before")
    @classmethod
    def _plain_switch(cls, value: object) -> object:
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in _TRUE:
            return True
        if text in _FALSE:
            return False
        raise ValueError("must be true or false")

    @field_validator(
        "events_finished_interval_seconds",
        "events_run_budget_fraction",
        "events_max_matches_per_run",
        "events_mismatch_polls",
        mode="before",
    )
    @classmethod
    def _no_bool_number(cls, value: object) -> object:
        # A bool is an int to Python; true or false for a number is always a mistake.
        if isinstance(value, bool):
            raise ValueError("a number is needed, not true or false")
        return value


def events_live_base_seconds(scheduler: SchedulerSettings) -> float:
    """The events interval while a match is live: the live poll base interval (A09 setting)."""
    return scheduler.live_poll_base_seconds


def events_live_jitter_seconds(scheduler: SchedulerSettings) -> float:
    """The extra random time of the live events interval: the live poll jitter (A09 setting)."""
    return scheduler.live_poll_jitter_seconds


def events_run_budget_seconds(scheduler: SchedulerSettings, events: EventsPollSettings) -> float:
    """The time budget of one run: the fraction of the live poll base interval (default 80 %)."""
    return events.events_run_budget_fraction * scheduler.live_poll_base_seconds


def load_events_poll_settings(env: Mapping[str, str] | None = None) -> EventsPollSettings:
    """Read the events poll settings from `env` (default: the process environment)."""
    source = os.environ if env is None else env
    raw: dict[str, str] = {}
    for field_name in EventsPollSettings.model_fields:
        variable = variable_name(field_name)
        if variable in source:
            raw[field_name] = source[variable]
    try:
        return EventsPollSettings.model_validate(raw)
    except ValidationError as exc:
        problems = []
        for error in exc.errors():
            field_name = str(error["loc"][0]) if error["loc"] else "settings"
            message = str(error["msg"]).removeprefix("Value error, ")
            problems.append(f"{variable_name(field_name)}: {message} (got {error['input']!r})")
        raise SettingsError("Invalid configuration. " + "; ".join(problems)) from exc
