"""Link job settings (A18b step 1): the numbers behind the `links_refresh` job.

A separate model, like `EventsPollSettings`. A field is read from FANFEED_<FIELD>, for example
FANFEED_LINKS_ENABLED. Nothing here is a secret. The planner uses the switch, the start delay, the
interval and the jitter. The handler (step 2 and 3) uses the retry interval and the horizon.

The linking rules themselves are in `match_link.py`. EVERY DEFAULT AND BOUND IS A PROPOSAL.
"""

import os
from collections.abc import Mapping
from typing import Final, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from fanfeed.config.settings import (
    MAX_SOURCE_MIN_INTERVAL_SECONDS,
    SettingsError,
    variable_name,
)

DEFAULT_LINKS_ENABLED: Final = True

DEFAULT_LINKS_START_DELAY_SECONDS: Final = 60.0
MIN_LINKS_START_DELAY_SECONDS: Final = 1.0

DEFAULT_LINKS_INTERVAL_SECONDS: Final = 6 * 3600.0
DEFAULT_LINKS_RETRY_INTERVAL_SECONDS: Final = 30 * 60.0
# Never below the largest source spacing that can be configured, so a retry is never faster.
MIN_LINKS_INTERVAL_SECONDS: Final = float(MAX_SOURCE_MIN_INTERVAL_SECONDS)
MAX_LINKS_INTERVAL_SECONDS: Final = 7 * 24 * 3600.0

DEFAULT_LINKS_JITTER_FRACTION: Final = 0.10
MAX_LINKS_JITTER_FRACTION: Final = 0.5

DEFAULT_LINKS_COVERAGE_HORIZON_DAYS: Final = 7
MIN_LINKS_COVERAGE_HORIZON_DAYS: Final = 1
MAX_LINKS_COVERAGE_HORIZON_DAYS: Final = 60

_TRUE: Final = frozenset({"true", "1", "yes", "on"})
_FALSE: Final = frozenset({"false", "0", "no", "off"})


class LinksSettings(BaseModel):
    """Settings of the link job. Times are in seconds."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    links_enabled: bool = DEFAULT_LINKS_ENABLED
    links_start_delay_seconds: float = Field(
        default=DEFAULT_LINKS_START_DELAY_SECONDS,
        ge=MIN_LINKS_START_DELAY_SECONDS,
        allow_inf_nan=False,
    )
    links_interval_seconds: float = Field(
        default=DEFAULT_LINKS_INTERVAL_SECONDS,
        ge=MIN_LINKS_INTERVAL_SECONDS,
        le=MAX_LINKS_INTERVAL_SECONDS,
        allow_inf_nan=False,
    )
    links_jitter_fraction: float = Field(
        default=DEFAULT_LINKS_JITTER_FRACTION,
        ge=0,
        le=MAX_LINKS_JITTER_FRACTION,
        allow_inf_nan=False,
    )
    links_retry_interval_seconds: float = Field(
        default=DEFAULT_LINKS_RETRY_INTERVAL_SECONDS,
        ge=MIN_LINKS_INTERVAL_SECONDS,
        le=MAX_LINKS_INTERVAL_SECONDS,
        allow_inf_nan=False,
    )
    links_coverage_horizon_days: int = Field(
        default=DEFAULT_LINKS_COVERAGE_HORIZON_DAYS,
        ge=MIN_LINKS_COVERAGE_HORIZON_DAYS,
        le=MAX_LINKS_COVERAGE_HORIZON_DAYS,
    )

    @field_validator("*", mode="before")
    @classmethod
    def _clean(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("links_enabled", mode="before")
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
        "links_start_delay_seconds",
        "links_interval_seconds",
        "links_jitter_fraction",
        "links_retry_interval_seconds",
        "links_coverage_horizon_days",
        mode="before",
    )
    @classmethod
    def _no_bool_number(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("a number is needed, not true or false")
        return value

    @model_validator(mode="after")
    def _within_the_interval(self) -> Self:
        if self.links_retry_interval_seconds > self.links_interval_seconds:
            raise ValueError("links_retry_interval_seconds must not exceed links_interval_seconds")
        if self.links_start_delay_seconds > self.links_interval_seconds:
            raise ValueError("links_start_delay_seconds must not exceed links_interval_seconds")
        return self


def load_links_settings(env: Mapping[str, str] | None = None) -> LinksSettings:
    """Read the link job settings from `env` (default: the process environment)."""
    source = os.environ if env is None else env
    raw: dict[str, str] = {}
    for field_name in LinksSettings.model_fields:
        variable = variable_name(field_name)
        if variable in source:
            raw[field_name] = source[variable]
    try:
        return LinksSettings.model_validate(raw)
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
