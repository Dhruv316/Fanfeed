"""Live update settings (A11 step 1): the numbers behind the hold rules.

A separate model, like `SchedulerSettings`, so the accepted settings stay as they were. A field is
read from FANFEED_<FIELD>, for example FANFEED_HOLD_CONFIRM_POLLS. Nothing here is a secret and
nothing here reads a clock or a database.

EVERY DEFAULT IS A PROPOSAL (A11 prompt): the owner may change it. Where a limit is a bound that a
parser already uses, it is imported from that parser and not copied:
- the largest score for one side is `MAX_GOALS_PER_SIDE` (Flashscore live state checks);
- the largest plausible minute is `MAX_PLAUSIBLE_MINUTE` (Flashscore events checks, the same
  number the 365Scores live state parser uses).
"""

import os
from collections.abc import Mapping
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from fanfeed.config.settings import SettingsError, variable_name
from fanfeed.sources.flashscore.events_checks import MAX_PLAUSIBLE_MINUTE
from fanfeed.sources.flashscore.live_state_checks import MAX_GOALS_PER_SIDE

# Polls needed to confirm a held change: the poll that creates the hold plus one that agrees.
DEFAULT_HOLD_CONFIRM_POLLS: Final = 2
MIN_HOLD_CONFIRM_POLLS: Final = 2
MAX_HOLD_CONFIRM_POLLS: Final = 10

# A hold that is not confirmed after this long expires (step 2 uses it with the `now` parameter).
DEFAULT_HOLD_EXPIRY_SECONDS: Final = 300.0
MIN_HOLD_EXPIRY_SECONDS: Final = 30.0
MAX_HOLD_EXPIRY_SECONDS: Final = 3600.0

# The largest score increase for ONE team accepted in a single update. A bigger jump is held.
DEFAULT_MAX_SCORE_JUMP: Final = 2
MIN_MAX_SCORE_JUMP: Final = 1

# Minutes a minute may go back within the same status before the change is held.
DEFAULT_MINUTE_REGRESS_TOLERANCE: Final = 2
MIN_MINUTE_REGRESS_TOLERANCE: Final = 0

# A stored live match missing from the feed is reported after this many polls in a row (step 2).
DEFAULT_ABSENT_POLLS_BEFORE_REPORT: Final = 3
MIN_ABSENT_POLLS_BEFORE_REPORT: Final = 1
MAX_ABSENT_POLLS_BEFORE_REPORT: Final = 20

# A live or half-time status for a kickoff more than this many hours before `now` is flagged.
DEFAULT_LIVE_KICKOFF_MAX_AGE_HOURS: Final = 4
MIN_LIVE_KICKOFF_MAX_AGE_HOURS: Final = 1
MAX_LIVE_KICKOFF_MAX_AGE_HOURS: Final = 24

PROPOSAL_FIELDS: Final = frozenset(
    {
        "hold_confirm_polls",
        "hold_expiry_seconds",
        "max_score_jump",
        "minute_regress_tolerance",
        "absent_polls_before_report",
        "live_kickoff_max_age_hours",
    }
)


class LiveUpdateSettings(BaseModel):
    """Settings of the live update rules. All defaults are PROPOSALS."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    hold_confirm_polls: int = Field(
        default=DEFAULT_HOLD_CONFIRM_POLLS,
        ge=MIN_HOLD_CONFIRM_POLLS,
        le=MAX_HOLD_CONFIRM_POLLS,
    )
    hold_expiry_seconds: float = Field(
        default=DEFAULT_HOLD_EXPIRY_SECONDS,
        ge=MIN_HOLD_EXPIRY_SECONDS,
        le=MAX_HOLD_EXPIRY_SECONDS,
        allow_inf_nan=False,
    )
    max_score_jump: int = Field(
        default=DEFAULT_MAX_SCORE_JUMP, ge=MIN_MAX_SCORE_JUMP, le=MAX_GOALS_PER_SIDE
    )
    minute_regress_tolerance: int = Field(
        default=DEFAULT_MINUTE_REGRESS_TOLERANCE,
        ge=MIN_MINUTE_REGRESS_TOLERANCE,
        le=MAX_PLAUSIBLE_MINUTE,
    )
    absent_polls_before_report: int = Field(
        default=DEFAULT_ABSENT_POLLS_BEFORE_REPORT,
        ge=MIN_ABSENT_POLLS_BEFORE_REPORT,
        le=MAX_ABSENT_POLLS_BEFORE_REPORT,
    )
    live_kickoff_max_age_hours: int = Field(
        default=DEFAULT_LIVE_KICKOFF_MAX_AGE_HOURS,
        ge=MIN_LIVE_KICKOFF_MAX_AGE_HOURS,
        le=MAX_LIVE_KICKOFF_MAX_AGE_HOURS,
    )

    @field_validator("*", mode="before")
    @classmethod
    def _clean(cls, value: object) -> object:
        # A bool is an int to Python; a setting of True or False is always a mistake.
        if isinstance(value, bool):
            raise ValueError("a number is needed, not true or false")
        return value.strip() if isinstance(value, str) else value


def load_live_update_settings(env: Mapping[str, str] | None = None) -> LiveUpdateSettings:
    """Read the live update settings from `env` (default: the process environment)."""
    source = os.environ if env is None else env
    raw: dict[str, str] = {}
    for field_name in LiveUpdateSettings.model_fields:
        variable = variable_name(field_name)
        if variable in source:
            raw[field_name] = source[variable]
    try:
        return LiveUpdateSettings.model_validate(raw)
    except ValidationError as exc:
        problems = []
        for error in exc.errors():
            field_name = str(error["loc"][0])
            problems.append(f"{variable_name(field_name)}: {error['msg']} (got {error['input']!r})")
        raise SettingsError("Invalid configuration. " + "; ".join(problems)) from exc
