"""Event update settings (A14 step 1): the numbers behind the event correction rules.

A separate model, like `LiveUpdateSettings`, so the accepted settings stay as they were. A field
is read from FANFEED_<FIELD>, for example FANFEED_EVENT_VANISH_CONFIRM_POLLS. Nothing here is a
secret and nothing here reads a clock or a database. Step 1 only DEFINES them; the rules of
step 2 (`decide_event_updates`) use them. The settings are not wired into the service yet
(the events poll job is A14d).

EVERY DEFAULT IS A PROPOSAL (A14 prompt): the owner may change it. Where a limit is a bound that a
parser already uses, it is imported from that parser and not copied: the most events one match may
hold is limited by the largest number of goals the parsers accept for one side.
"""

import os
from collections.abc import Mapping
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from fanfeed.config.settings import SettingsError, variable_name

# Polls (in a row, including the one that first sees it) needed to accept that a stored valid
# event has vanished from the source list. Until then the event stays valid and the change is held.
DEFAULT_EVENT_VANISH_CONFIRM_POLLS: Final = 2
MIN_EVENT_VANISH_CONFIRM_POLLS: Final = 2
MAX_EVENT_VANISH_CONFIRM_POLLS: Final = 10

# Polls needed to accept that a voided event is back in the source list.
DEFAULT_EVENT_REINSTATE_CONFIRM_POLLS: Final = 2
MIN_EVENT_REINSTATE_CONFIRM_POLLS: Final = 2
MAX_EVENT_REINSTATE_CONFIRM_POLLS: Final = 10

# A hold that is not confirmed after this long expires (step 2 uses it with the `now` parameter).
DEFAULT_EVENT_HOLD_EXPIRY_SECONDS: Final = 300.0
MIN_EVENT_HOLD_EXPIRY_SECONDS: Final = 30.0
MAX_EVENT_HOLD_EXPIRY_SECONDS: Final = 3600.0

# The most events ONE decision round may void. A bigger vanishing is held as suspicious.
DEFAULT_EVENT_MAX_VOIDED_PER_ROUND: Final = 2
MIN_EVENT_MAX_VOIDED_PER_ROUND: Final = 1
MAX_EVENT_MAX_VOIDED_PER_ROUND: Final = 20

# The most events per match accepted before the list is flagged. The real finished match has 22.
DEFAULT_EVENT_MAX_PER_MATCH: Final = 80
MIN_EVENT_MAX_PER_MATCH: Final = 22
MAX_EVENT_MAX_PER_MATCH: Final = 500

# Polls with an EMPTY event list that are tolerated for a match that has stored events. 0 means
# an empty list is always held (the proposal). A larger number is only a tolerance before the
# hold; it never lets an empty list void events by itself.
DEFAULT_EVENT_EMPTY_POLLS_TOLERATED: Final = 0
MIN_EVENT_EMPTY_POLLS_TOLERATED: Final = 0
MAX_EVENT_EMPTY_POLLS_TOLERATED: Final = 10

PROPOSAL_FIELDS: Final = frozenset(
    {
        "event_vanish_confirm_polls",
        "event_reinstate_confirm_polls",
        "event_hold_expiry_seconds",
        "event_max_voided_per_round",
        "event_max_per_match",
        "event_empty_polls_tolerated",
    }
)


class EventUpdateSettings(BaseModel):
    """Settings of the event correction rules. All defaults are PROPOSALS."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    event_vanish_confirm_polls: int = Field(
        default=DEFAULT_EVENT_VANISH_CONFIRM_POLLS,
        ge=MIN_EVENT_VANISH_CONFIRM_POLLS,
        le=MAX_EVENT_VANISH_CONFIRM_POLLS,
    )
    event_reinstate_confirm_polls: int = Field(
        default=DEFAULT_EVENT_REINSTATE_CONFIRM_POLLS,
        ge=MIN_EVENT_REINSTATE_CONFIRM_POLLS,
        le=MAX_EVENT_REINSTATE_CONFIRM_POLLS,
    )
    event_hold_expiry_seconds: float = Field(
        default=DEFAULT_EVENT_HOLD_EXPIRY_SECONDS,
        ge=MIN_EVENT_HOLD_EXPIRY_SECONDS,
        le=MAX_EVENT_HOLD_EXPIRY_SECONDS,
        allow_inf_nan=False,
    )
    event_max_voided_per_round: int = Field(
        default=DEFAULT_EVENT_MAX_VOIDED_PER_ROUND,
        ge=MIN_EVENT_MAX_VOIDED_PER_ROUND,
        le=MAX_EVENT_MAX_VOIDED_PER_ROUND,
    )
    event_max_per_match: int = Field(
        default=DEFAULT_EVENT_MAX_PER_MATCH,
        ge=MIN_EVENT_MAX_PER_MATCH,
        le=MAX_EVENT_MAX_PER_MATCH,
    )
    event_empty_polls_tolerated: int = Field(
        default=DEFAULT_EVENT_EMPTY_POLLS_TOLERATED,
        ge=MIN_EVENT_EMPTY_POLLS_TOLERATED,
        le=MAX_EVENT_EMPTY_POLLS_TOLERATED,
    )

    @field_validator("*", mode="before")
    @classmethod
    def _clean(cls, value: object) -> object:
        # A bool is an int to Python; a setting of True or False is always a mistake.
        if isinstance(value, bool):
            raise ValueError("a number is needed, not true or false")
        return value.strip() if isinstance(value, str) else value


def load_event_update_settings(env: Mapping[str, str] | None = None) -> EventUpdateSettings:
    """Read the event update settings from `env` (default: the process environment)."""
    source = os.environ if env is None else env
    raw: dict[str, str] = {}
    for field_name in EventUpdateSettings.model_fields:
        variable = variable_name(field_name)
        if variable in source:
            raw[field_name] = source[variable]
    try:
        return EventUpdateSettings.model_validate(raw)
    except ValidationError as exc:
        problems = []
        for error in exc.errors():
            field_name = str(error["loc"][0])
            problems.append(f"{variable_name(field_name)}: {error['msg']} (got {error['input']!r})")
        raise SettingsError("Invalid configuration. " + "; ".join(problems)) from exc
