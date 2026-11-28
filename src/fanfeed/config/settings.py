"""Settings loaded from environment variables and validated with Pydantic v2."""

import os
from collections.abc import Mapping
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

ENV_PREFIX = "FANFEED_"

# Fields that are NOT read from FANFEED_<FIELD>. `port` follows the platform convention: Render
# (and most hosts) hand the listening port to the app in the plain variable PORT.
_VARIABLE_OVERRIDES: dict[str, str] = {"port": "PORT"}

DEFAULT_PORT = 8000
MIN_PORT = 1
MAX_PORT = 65535

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class SettingsError(Exception):
    """Raised when an environment variable holds an invalid value."""


class Settings(BaseModel):
    """Runtime settings. A field is read from FANFEED_<FIELD>, except `port` (variable PORT)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    environment: str = Field(default="local", pattern=r"^[a-z][a-z0-9_-]*$")
    log_level: LogLevel = "INFO"
    port: int = Field(default=DEFAULT_PORT, ge=MIN_PORT, le=MAX_PORT)

    @field_validator("environment", mode="before")
    @classmethod
    def _normalise_environment(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalise_log_level(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("port", mode="before")
    @classmethod
    def _normalise_port(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


def variable_name(field_name: str) -> str:
    """Name of the environment variable that feeds the settings field `field_name`."""
    return _VARIABLE_OVERRIDES.get(field_name, f"{ENV_PREFIX}{field_name.upper()}")


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Read settings from `env` (default: the process environment) and validate them."""
    source = os.environ if env is None else env
    raw: dict[str, str] = {}
    for field_name in Settings.model_fields:
        variable = variable_name(field_name)
        if variable in source:
            raw[field_name] = source[variable]
    try:
        return Settings.model_validate(raw)
    except ValidationError as exc:
        problems = [
            f"{variable_name(str(error['loc'][0]))}: {error['msg']} (got {error['input']!r})"
            for error in exc.errors()
        ]
        raise SettingsError("Invalid configuration. " + "; ".join(problems)) from exc
