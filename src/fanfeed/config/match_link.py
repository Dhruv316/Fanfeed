"""Match link settings (A18a step 1): the numbers behind the cross-source match link.

A separate model, like `LineupUpdateSettings`, so the accepted settings stay as they were. A field
is read from FANFEED_<FIELD>, for example FANFEED_LINK_KICKOFF_WINDOW_MINUTES. Nothing here is a
secret and nothing here reads a clock or a database.

EVERY DEFAULT IS A PROPOSAL: the owner may change it. So are the upper and lower bounds.

- `link_kickoff_window_minutes`: a 365Scores game links only if its kickoff differs from the
  kickoff of our match by no more than this, either way (the limit is included).
- `link_lookback_days` and `link_lookahead_days`: which of our matches will be read as candidates
  for one batch. `decide_match_links` does not use them: the link command (step 3) does.
"""

import os
from collections.abc import Mapping
from typing import Final, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from fanfeed.config.settings import SettingsError, variable_name

DEFAULT_LINK_KICKOFF_WINDOW_MINUTES: Final = 90
MIN_LINK_KICKOFF_WINDOW_MINUTES: Final = 1
MAX_LINK_KICKOFF_WINDOW_MINUTES: Final = 1440

DEFAULT_LINK_LOOKBACK_DAYS: Final = 3
MIN_LINK_LOOKBACK_DAYS: Final = 0
MAX_LINK_LOOKBACK_DAYS: Final = 365

DEFAULT_LINK_LOOKAHEAD_DAYS: Final = 60
MIN_LINK_LOOKAHEAD_DAYS: Final = 1
MAX_LINK_LOOKAHEAD_DAYS: Final = 365

PROPOSAL_FIELDS: Final = frozenset(
    {"link_kickoff_window_minutes", "link_lookback_days", "link_lookahead_days"}
)


class MatchLinkSettings(BaseModel):
    """Settings of the cross-source match link. All defaults are PROPOSALS."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    link_kickoff_window_minutes: int = Field(
        default=DEFAULT_LINK_KICKOFF_WINDOW_MINUTES,
        ge=MIN_LINK_KICKOFF_WINDOW_MINUTES,
        le=MAX_LINK_KICKOFF_WINDOW_MINUTES,
    )
    link_lookback_days: int = Field(
        default=DEFAULT_LINK_LOOKBACK_DAYS,
        ge=MIN_LINK_LOOKBACK_DAYS,
        le=MAX_LINK_LOOKBACK_DAYS,
    )
    link_lookahead_days: int = Field(
        default=DEFAULT_LINK_LOOKAHEAD_DAYS,
        ge=MIN_LINK_LOOKAHEAD_DAYS,
        le=MAX_LINK_LOOKAHEAD_DAYS,
    )

    @field_validator("*", mode="before")
    @classmethod
    def _clean(cls, value: object) -> object:
        # A bool is an int to Python; a setting of True or False is always a mistake.
        if isinstance(value, bool):
            raise ValueError("a number is needed, not true or false")
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _lookahead_covers_lookback(self) -> Self:
        if self.link_lookahead_days < self.link_lookback_days:
            raise ValueError("link_lookahead_days must not be smaller than link_lookback_days")
        return self


def load_match_link_settings(env: Mapping[str, str] | None = None) -> MatchLinkSettings:
    """Read the match link settings from `env` (default: the process environment)."""
    source = os.environ if env is None else env
    raw: dict[str, str] = {}
    for field_name in MatchLinkSettings.model_fields:
        variable = variable_name(field_name)
        if variable in source:
            raw[field_name] = source[variable]
    try:
        return MatchLinkSettings.model_validate(raw)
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
