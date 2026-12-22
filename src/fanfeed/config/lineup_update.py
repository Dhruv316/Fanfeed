"""Lineup update settings (A14a step 1): the numbers behind the lineup removal rule.

A separate model, like `EventUpdateSettings`. A field is read from FANFEED_<FIELD>, for example
FANFEED_LINEUP_REMOVAL_CONFIRM_POLLS. Nothing here is a secret and nothing here reads a clock or
a database. Step 1 only DEFINES them; the rules of step 2 use them. They are not wired into the
service yet (the lineup poll job is A14b).

EVERY DEFAULT IS A PROPOSAL (A14a prompt): the owner may change it.
"""

import os
from collections.abc import Mapping
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from fanfeed.config.settings import SettingsError, variable_name

# Polls (in a row, including the one that first sees it) needed to accept that a stored player
# is no longer in the official lineup. At least 2: one poll must never remove a player.
DEFAULT_LINEUP_REMOVAL_CONFIRM_POLLS: Final = 2
MIN_LINEUP_REMOVAL_CONFIRM_POLLS: Final = 2
MAX_LINEUP_REMOVAL_CONFIRM_POLLS: Final = 10

# A hold that is not confirmed after this long expires (step 2 uses it with the `now` parameter).
DEFAULT_LINEUP_HOLD_EXPIRY_SECONDS: Final = 600.0
MIN_LINEUP_HOLD_EXPIRY_SECONDS: Final = 30.0
MAX_LINEUP_HOLD_EXPIRY_SECONDS: Final = 3600.0

PROPOSAL_FIELDS: Final = frozenset({"lineup_removal_confirm_polls", "lineup_hold_expiry_seconds"})


class LineupUpdateSettings(BaseModel):
    """Settings of the lineup update rules. All defaults are PROPOSALS."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    lineup_removal_confirm_polls: int = Field(
        default=DEFAULT_LINEUP_REMOVAL_CONFIRM_POLLS,
        ge=MIN_LINEUP_REMOVAL_CONFIRM_POLLS,
        le=MAX_LINEUP_REMOVAL_CONFIRM_POLLS,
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
            field_name = str(error["loc"][0])
            problems.append(f"{variable_name(field_name)}: {error['msg']} (got {error['input']!r})")
        raise SettingsError("Invalid configuration. " + "; ".join(problems)) from exc
