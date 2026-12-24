"""Lineups poll settings (A14b): the numbers behind the `lineups_poll` job.

A separate model, like `EventsPollSettings`, so the accepted settings stay as they were. A field
is read from FANFEED_<FIELD>, for example FANFEED_LINEUPS_ENABLED. Nothing here is a secret and
nothing here reads a clock or a database.

EVERY DEFAULT IS A PROPOSAL (A14b prompt): the owner may change it. The evidence for the window
start is in docs/BUILD_LOG.md, "How the lineups poll works".
"""

import os
from collections.abc import Mapping
from typing import Final

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from fanfeed.config.settings import SettingsError, variable_name

DEFAULT_LINEUPS_ENABLED: Final = True

# The window opens this long before kickoff. Official lineup seen at 54 minutes (sample).
DEFAULT_LINEUPS_WINDOW_BEFORE_KICKOFF_SECONDS: Final = 5400.0
# While a match in window has no official lineup stored.
DEFAULT_LINEUPS_SEARCH_INTERVAL_SECONDS: Final = 120.0
DEFAULT_LINEUPS_SEARCH_JITTER_FRACTION: Final = 0.1
# For matches that have a stored official lineup, to catch late changes.
DEFAULT_LINEUPS_WATCH_INTERVAL_SECONDS: Final = 600.0
# After kickoff the window stays open only for matches with no stored official lineup.
DEFAULT_LINEUPS_GRACE_AFTER_KICKOFF_SECONDS: Final = 900.0
DEFAULT_LINEUPS_MAX_MATCHES_PER_RUN: Final = 12
# A run starts no new request after this time. The runner stops a job after 60 s.
DEFAULT_LINEUPS_RUN_BUDGET_SECONDS: Final = 50.0
MAX_LINEUPS_RUN_BUDGET_SECONDS: Final = 55.0

_NUMBER_FIELDS: Final = (
    "lineups_window_before_kickoff_seconds",
    "lineups_search_interval_seconds",
    "lineups_search_jitter_fraction",
    "lineups_watch_interval_seconds",
    "lineups_grace_after_kickoff_seconds",
    "lineups_max_matches_per_run",
    "lineups_run_budget_seconds",
)
PROPOSAL_FIELDS: Final = frozenset({"lineups_enabled", *_NUMBER_FIELDS})

_TRUE: Final = frozenset({"true", "1", "yes", "on"})
_FALSE: Final = frozenset({"false", "0", "no", "off"})


class LineupsPollSettings(BaseModel):
    """Settings of the lineups poll job. All defaults are PROPOSALS. Times are in seconds."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    lineups_enabled: bool = DEFAULT_LINEUPS_ENABLED
    lineups_window_before_kickoff_seconds: float = Field(
        default=DEFAULT_LINEUPS_WINDOW_BEFORE_KICKOFF_SECONDS,
        ge=60.0,
        le=21600.0,
        allow_inf_nan=False,
    )
    lineups_search_interval_seconds: float = Field(
        default=DEFAULT_LINEUPS_SEARCH_INTERVAL_SECONDS, ge=30.0, le=3600.0, allow_inf_nan=False
    )
    lineups_search_jitter_fraction: float = Field(
        default=DEFAULT_LINEUPS_SEARCH_JITTER_FRACTION, ge=0.0, le=0.5, allow_inf_nan=False
    )
    lineups_watch_interval_seconds: float = Field(
        default=DEFAULT_LINEUPS_WATCH_INTERVAL_SECONDS, ge=60.0, le=3600.0, allow_inf_nan=False
    )
    lineups_grace_after_kickoff_seconds: float = Field(
        default=DEFAULT_LINEUPS_GRACE_AFTER_KICKOFF_SECONDS,
        ge=0.0,
        le=3600.0,
        allow_inf_nan=False,
    )
    lineups_max_matches_per_run: int = Field(
        default=DEFAULT_LINEUPS_MAX_MATCHES_PER_RUN, ge=1, le=50
    )
    lineups_run_budget_seconds: float = Field(
        default=DEFAULT_LINEUPS_RUN_BUDGET_SECONDS,
        ge=1.0,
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

    @field_validator(*_NUMBER_FIELDS, mode="before")
    @classmethod
    def _no_bool_number(cls, value: object) -> object:
        # A bool is an int to Python; true or false for a number is always a mistake.
        if isinstance(value, bool):
            raise ValueError("a number is needed, not true or false")
        return value

    @model_validator(mode="after")
    def _watch_not_faster_than_search(self) -> "LineupsPollSettings":
        if self.lineups_watch_interval_seconds < self.lineups_search_interval_seconds:
            raise ValueError("the watch interval must not be shorter than the search interval")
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
                name = variable_name("lineups_watch_interval_seconds")
                problems.append(f"{name}: {message}")
        raise SettingsError("Invalid configuration. " + "; ".join(problems)) from exc
