"""Lineups poll settings (A14b step 1): the numbers behind the `lineups_poll` job.

A separate model, like `EventsPollSettings`, so the accepted settings stay as they were. A field
is read from FANFEED_<FIELD>, for example FANFEED_LINEUPS_ENABLED. Nothing here is a secret and
nothing here reads a clock or a database. Step 1 only DEFINES them (steps 2 to 4 use them).

EVERY DEFAULT IS A PROPOSAL (A14b prompt): the owner may change it.
"""

import os
from collections.abc import Mapping
from typing import Final, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from fanfeed.config.scheduler import (
    DEFAULT_RATINGS_POLL_JITTER_FRACTION,
    DEFAULT_WINDOW_GRACE_SECONDS,
    MAX_RATINGS_POLL_JITTER_FRACTION,
)
from fanfeed.config.settings import SettingsError, variable_name

DEFAULT_LINEUPS_ENABLED: Final = True

# How long before kickoff the window opens.
DEFAULT_LINEUPS_WINDOW_LEAD_SECONDS: Final = 90 * 60.0
MIN_LINEUPS_WINDOW_LEAD_SECONDS: Final = 60.0
MAX_LINEUPS_WINDOW_LEAD_SECONDS: Final = 4 * 3600.0

# While a match in the window has no official lineup stored.
DEFAULT_LINEUPS_SEARCH_INTERVAL_SECONDS: Final = 120.0
MIN_LINEUPS_SEARCH_INTERVAL_SECONDS: Final = 60.0
MAX_LINEUPS_SEARCH_INTERVAL_SECONDS: Final = 600.0

# For a match that already has an official lineup (late changes).
DEFAULT_LINEUPS_WATCH_INTERVAL_SECONDS: Final = 600.0
MAX_LINEUPS_WATCH_INTERVAL_SECONDS: Final = 3600.0

# The window stays open this long after kickoff. The same number as the A09 grace, but counted
# from kickoff, not from the final whistle, so it is its own setting.
MAX_LINEUPS_GRACE_SECONDS: Final = 3600.0

DEFAULT_LINEUPS_MAX_MATCHES_PER_RUN: Final = 12
MAX_LINEUPS_MAX_MATCHES_PER_RUN: Final = 50

# The time budget of one run. The upper bound stays under the runner's 60 s job time limit.
DEFAULT_LINEUPS_RUN_BUDGET_SECONDS: Final = 50.0
MIN_LINEUPS_RUN_BUDGET_SECONDS: Final = 5.0
MAX_LINEUPS_RUN_BUDGET_SECONDS: Final = 55.0

PROPOSAL_FIELDS: Final = frozenset(
    {
        "lineups_enabled",
        "lineups_window_lead_seconds",
        "lineups_search_interval_seconds",
        "lineups_search_jitter_fraction",
        "lineups_watch_interval_seconds",
        "lineups_grace_seconds",
        "lineups_max_matches_per_run",
        "lineups_run_budget_seconds",
    }
)

_TRUE: Final = frozenset({"true", "1", "yes", "on"})
_FALSE: Final = frozenset({"false", "0", "no", "off"})


class LineupsPollSettings(BaseModel):
    """Settings of the lineups poll. All defaults are PROPOSALS. Times are in seconds."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    lineups_enabled: bool = DEFAULT_LINEUPS_ENABLED
    lineups_window_lead_seconds: float = Field(
        default=DEFAULT_LINEUPS_WINDOW_LEAD_SECONDS,
        ge=MIN_LINEUPS_WINDOW_LEAD_SECONDS,
        le=MAX_LINEUPS_WINDOW_LEAD_SECONDS,
        allow_inf_nan=False,
    )
    lineups_search_interval_seconds: float = Field(
        default=DEFAULT_LINEUPS_SEARCH_INTERVAL_SECONDS,
        ge=MIN_LINEUPS_SEARCH_INTERVAL_SECONDS,
        le=MAX_LINEUPS_SEARCH_INTERVAL_SECONDS,
        allow_inf_nan=False,
    )
    # A random extra of at most this fraction of the search interval.
    lineups_search_jitter_fraction: float = Field(
        default=DEFAULT_RATINGS_POLL_JITTER_FRACTION,
        ge=0,
        le=MAX_RATINGS_POLL_JITTER_FRACTION,
        allow_inf_nan=False,
    )
    lineups_watch_interval_seconds: float = Field(
        default=DEFAULT_LINEUPS_WATCH_INTERVAL_SECONDS,
        ge=MIN_LINEUPS_SEARCH_INTERVAL_SECONDS,
        le=MAX_LINEUPS_WATCH_INTERVAL_SECONDS,
        allow_inf_nan=False,
    )
    lineups_grace_seconds: float = Field(
        default=DEFAULT_WINDOW_GRACE_SECONDS,
        ge=0,
        le=MAX_LINEUPS_GRACE_SECONDS,
        allow_inf_nan=False,
    )
    lineups_max_matches_per_run: int = Field(
        default=DEFAULT_LINEUPS_MAX_MATCHES_PER_RUN,
        ge=1,
        le=MAX_LINEUPS_MAX_MATCHES_PER_RUN,
    )
    lineups_run_budget_seconds: float = Field(
        default=DEFAULT_LINEUPS_RUN_BUDGET_SECONDS,
        ge=MIN_LINEUPS_RUN_BUDGET_SECONDS,
        le=MAX_LINEUPS_RUN_BUDGET_SECONDS,
        allow_inf_nan=False,
    )

    @field_validator("*", mode="before")
    @classmethod
    def _clean(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("lineups_enabled", mode="before")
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
        "lineups_window_lead_seconds",
        "lineups_search_interval_seconds",
        "lineups_search_jitter_fraction",
        "lineups_watch_interval_seconds",
        "lineups_grace_seconds",
        "lineups_max_matches_per_run",
        "lineups_run_budget_seconds",
        mode="before",
    )
    @classmethod
    def _no_bool_number(cls, value: object) -> object:
        # A bool is an int to Python; true or false for a number is always a mistake.
        if isinstance(value, bool):
            raise ValueError("a number is needed, not true or false")
        return value

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.lineups_window_lead_seconds < self.lineups_grace_seconds:
            raise ValueError("lineups_window_lead_seconds must not be shorter than the grace")
        if self.lineups_watch_interval_seconds < self.lineups_search_interval_seconds:
            raise ValueError(
                "lineups_watch_interval_seconds must not be shorter than the search interval"
            )
        return self


def load_lineups_poll_settings(env: Mapping[str, str] | None = None) -> LineupsPollSettings:
    """Read the lineups poll settings from `env` (default: the process environment)."""
    source = os.environ if env is None else env
    raw: dict[str, str] = {}
    for field_name in LineupsPollSettings.model_fields:
        variable = variable_name(field_name)
        if variable in source:
            raw[field_name] = source[variable]
    try:
        return LineupsPollSettings.model_validate(raw)
    except ValidationError as exc:
        problems = []
        for error in exc.errors():
            message = str(error["msg"]).removeprefix("Value error, ")
            if error["loc"]:
                name = variable_name(str(error["loc"][0]))
                problems.append(f"{name}: {message} (got {error['input']!r})")
            else:
                problems.append(message)
        raise SettingsError("Invalid configuration. " + "; ".join(problems)) from exc
