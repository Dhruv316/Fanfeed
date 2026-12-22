"""Lineup update settings (A14a): the numbers behind the lineup update rules.

A separate model, like `EventUpdateSettings`, so the accepted settings stay as they were. A field
is read from FANFEED_<FIELD>, for example FANFEED_LINEUP_REMOVAL_CONFIRM_POLLS. Nothing here is a
secret and nothing here reads a clock or a database. The settings are not wired into the service
yet (the lineup poll job is A14b).

EVERY DEFAULT IS A PROPOSAL: the owner may change it.
"""

import os
from collections.abc import Mapping
from typing import Final, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from fanfeed.config.settings import SettingsError, variable_name

# Polls (in a row, including the one that first sees it) needed to confirm that a stored player
# is really gone from the official lineup. Until then the removal is held.
DEFAULT_LINEUP_REMOVAL_CONFIRM_POLLS: Final = 2
MIN_LINEUP_REMOVAL_CONFIRM_POLLS: Final = 2
MAX_LINEUP_REMOVAL_CONFIRM_POLLS: Final = 10

# Polls needed to confirm a MASS removal (the shrink guard). The poll that creates the hold is
# the first; "confirmed twice" is read as two more agreeing polls, so 3 in all (a proposal).
DEFAULT_LINEUP_MASS_REMOVAL_CONFIRM_POLLS: Final = 3
MIN_LINEUP_MASS_REMOVAL_CONFIRM_POLLS: Final = 2
MAX_LINEUP_MASS_REMOVAL_CONFIRM_POLLS: Final = 10

# A hold that is not confirmed after this long expires (the rules use it with `now`).
DEFAULT_LINEUP_HOLD_EXPIRY_SECONDS: Final = 600.0
MIN_LINEUP_HOLD_EXPIRY_SECONDS: Final = 30.0
MAX_LINEUP_HOLD_EXPIRY_SECONDS: Final = 3600.0

PROPOSAL_FIELDS: Final = frozenset(
    {
        "lineup_removal_confirm_polls",
        "lineup_mass_removal_confirm_polls",
        "lineup_hold_expiry_seconds",
    }
)


class LineupUpdateSettings(BaseModel):
    """Settings of the lineup update rules. All defaults are PROPOSALS."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    lineup_removal_confirm_polls: int = Field(
        default=DEFAULT_LINEUP_REMOVAL_CONFIRM_POLLS,
        ge=MIN_LINEUP_REMOVAL_CONFIRM_POLLS,
        le=MAX_LINEUP_REMOVAL_CONFIRM_POLLS,
    )
    lineup_mass_removal_confirm_polls: int = Field(
        default=DEFAULT_LINEUP_MASS_REMOVAL_CONFIRM_POLLS,
        ge=MIN_LINEUP_MASS_REMOVAL_CONFIRM_POLLS,
        le=MAX_LINEUP_MASS_REMOVAL_CONFIRM_POLLS,
    )
    lineup_hold_expiry_seconds: float = Field(
        default=DEFAULT_LINEUP_HOLD_EXPIRY_SECONDS,
        ge=MIN_LINEUP_HOLD_EXPIRY_SECONDS,
        le=MAX_LINEUP_HOLD_EXPIRY_SECONDS,
        allow_inf_nan=False,
    )

    @field_validator("*", mode="before")
    @classmethod
    def _clean(cls, value: object) -> object:
        # A bool is an int to Python; a setting of True or False is always a mistake.
        if isinstance(value, bool):
            raise ValueError("a number is needed, not true or false")
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _mass_needs_at_least_the_normal_polls(self) -> Self:
        if self.lineup_mass_removal_confirm_polls < self.lineup_removal_confirm_polls:
            raise ValueError(
                "lineup_mass_removal_confirm_polls must not be smaller than "
                "lineup_removal_confirm_polls"
            )
        return self


def load_lineup_update_settings(env: Mapping[str, str] | None = None) -> LineupUpdateSettings:
    """Read the lineup update settings from `env` (default: the process environment)."""
    source = os.environ if env is None else env
    raw: dict[str, str] = {}
    for field_name in LineupUpdateSettings.model_fields:
        variable = variable_name(field_name)
        if variable in source:
            raw[field_name] = source[variable]
    try:
        return LineupUpdateSettings.model_validate(raw)
    except ValidationError as exc:
        problems = []
        for error in exc.errors():
            location = error["loc"]
            if location:
                name = variable_name(str(location[0]))
                problems.append(f"{name}: {error['msg']} (got {error['input']!r})")
            else:
                problems.append(str(error["msg"]))
        raise SettingsError("Invalid configuration. " + "; ".join(problems)) from exc
