"""Settings loaded from environment variables and validated with Pydantic v2."""

import os
from collections.abc import Mapping
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)

ENV_PREFIX = "FANFEED_"

# Fields that are NOT read from FANFEED_<FIELD>. `port` follows the platform convention: Render
# (and most hosts) hand the listening port to the app in the plain variable PORT.
# `database_url` is read from the plain DATABASE_URL, the name Render and Supabase tooling use.
_VARIABLE_OVERRIDES: dict[str, str] = {"port": "PORT", "database_url": "DATABASE_URL"}

# Fields whose value must never appear in an error message, a log line or a repr.
SECRET_FIELDS: frozenset[str] = frozenset({"database_url"})

DEFAULT_PORT = 8000
MIN_PORT = 1
MAX_PORT = 65535

# Database pool. Default 3 connections: the service is one small process that writes a few rows
# per poll, and the free Supabase pooler has a limited number of client connections (the exact
# limit is UNVERIFIED, see docs/BUILD_LOG.md build 8). Each client connection also costs RAM.
DEFAULT_DB_POOL_SIZE = 3
MIN_DB_POOL_SIZE = 1
MAX_DB_POOL_SIZE = 10
DEFAULT_DB_CONNECT_TIMEOUT_SECONDS = 5
MIN_DB_CONNECT_TIMEOUT_SECONDS = 1
MAX_DB_CONNECT_TIMEOUT_SECONDS = 30
DATABASE_URL_SCHEMES = frozenset({"postgresql", "postgres"})

# Shared fetch client (A06). Total timeout covers the whole fetch, redirects included. The
# 8 MB size cap is the default from the A06 prompt: the host has 512 MB RAM and a response is held
# in memory once. The values are plain numbers, never secrets.
DEFAULT_FETCH_TIMEOUT_SECONDS = 20.0
MAX_FETCH_TIMEOUT_SECONDS = 120.0
DEFAULT_FETCH_CONNECT_TIMEOUT_SECONDS = 5.0
DEFAULT_FETCH_MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MIN_FETCH_MAX_RESPONSE_BYTES = 1024
MAX_FETCH_MAX_RESPONSE_BYTES = 64 * 1024 * 1024
DEFAULT_FETCH_MAX_REDIRECTS = 3
MAX_FETCH_MAX_REDIRECTS = 10

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class SettingsError(Exception):
    """Raised when an environment variable holds an invalid value."""


class Settings(BaseModel):
    """Runtime settings. A field is read from FANFEED_<FIELD>, except `port` (variable PORT)."""

    # hide_input_in_errors: a Pydantic error text then never repeats the offending input.
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    environment: str = Field(default="local", pattern=r"^[a-z][a-z0-9_-]*$")
    log_level: LogLevel = "INFO"
    port: int = Field(default=DEFAULT_PORT, ge=MIN_PORT, le=MAX_PORT)
    # Optional. Without it the service runs with no database (`/health` says not_configured).
    # A SecretStr prints as asterisks; repr=False and exclude=True keep it out of reprs and dumps.
    database_url: SecretStr | None = Field(default=None, repr=False, exclude=True)
    db_pool_size: int = Field(
        default=DEFAULT_DB_POOL_SIZE, ge=MIN_DB_POOL_SIZE, le=MAX_DB_POOL_SIZE
    )
    db_connect_timeout_seconds: int = Field(
        default=DEFAULT_DB_CONNECT_TIMEOUT_SECONDS,
        ge=MIN_DB_CONNECT_TIMEOUT_SECONDS,
        le=MAX_DB_CONNECT_TIMEOUT_SECONDS,
    )
    # Shared fetch client. Variables: FANFEED_FETCH_TIMEOUT_SECONDS and so on.
    fetch_timeout_seconds: float = Field(
        default=DEFAULT_FETCH_TIMEOUT_SECONDS,
        gt=0,
        le=MAX_FETCH_TIMEOUT_SECONDS,
        allow_inf_nan=False,
    )
    fetch_connect_timeout_seconds: float = Field(
        default=DEFAULT_FETCH_CONNECT_TIMEOUT_SECONDS,
        gt=0,
        le=MAX_FETCH_TIMEOUT_SECONDS,
        allow_inf_nan=False,
    )
    fetch_max_response_bytes: int = Field(
        default=DEFAULT_FETCH_MAX_RESPONSE_BYTES,
        ge=MIN_FETCH_MAX_RESPONSE_BYTES,
        le=MAX_FETCH_MAX_RESPONSE_BYTES,
    )
    fetch_max_redirects: int = Field(
        default=DEFAULT_FETCH_MAX_REDIRECTS, ge=0, le=MAX_FETCH_MAX_REDIRECTS
    )
    # Optional curl_cffi impersonation target name. Blank or not set: the client picks the newest
    # chrome target the installed curl_cffi lists. The name is checked against that list at
    # run time.
    fetch_impersonate: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_]{1,40}$")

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

    @field_validator("db_pool_size", "db_connect_timeout_seconds", mode="before")
    @classmethod
    def _normalise_whole_number(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator(
        "fetch_timeout_seconds",
        "fetch_connect_timeout_seconds",
        "fetch_max_response_bytes",
        "fetch_max_redirects",
        mode="before",
    )
    @classmethod
    def _normalise_fetch_number(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("fetch_impersonate", mode="before")
    @classmethod
    def _blank_impersonate_means_not_set(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @model_validator(mode="after")
    def _connect_timeout_not_above_total(self) -> Self:
        if self.fetch_connect_timeout_seconds > self.fetch_timeout_seconds:
            raise ValueError(
                "FANFEED_FETCH_CONNECT_TIMEOUT_SECONDS must not be larger than "
                "FANFEED_FETCH_TIMEOUT_SECONDS"
            )
        return self

    @field_validator("database_url", mode="before")
    @classmethod
    def _blank_database_url_means_not_set(cls, value: object) -> object:
        # An empty variable (for example an unfilled secret on the host) counts as "not set".
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("database_url", mode="after")
    @classmethod
    def _check_database_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not is_valid_database_url(value.get_secret_value()):
            # The message must not contain the value: it is a secret.
            raise ValueError("must be a postgresql:// or postgres:// URL with a host")
        return value


def is_valid_database_url(url: str) -> bool:
    """True for a `postgresql://` or `postgres://` URL with a host. Never raises, never echoes."""
    if not url or any(character.isspace() for character in url):
        return False
    try:
        parts = urlsplit(url)
        _ = parts.port  # raises ValueError for a port that is not a number in range
    except ValueError:
        return False
    return parts.scheme in DATABASE_URL_SCHEMES and bool(parts.hostname)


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
        problems = []
        for error in exc.errors():
            if not error["loc"]:
                # A rule that compares several fields has no single field; its message names them.
                problems.append(str(error["msg"]).removeprefix("Value error, "))
                continue
            field_name = str(error["loc"][0])
            shown = "value hidden" if field_name in SECRET_FIELDS else f"got {error['input']!r}"
            problems.append(f"{variable_name(field_name)}: {error['msg']} ({shown})")
        raise SettingsError("Invalid configuration. " + "; ".join(problems)) from exc
