"""Service wiring settings (A12a step 1): the scheduler switch, the start delay, the sample switch.

A separate model from `Settings`, `SchedulerSettings` and `RunnerSettings`, so the accepted
settings stay exactly as they were. Variables are named FANFEED_<FIELD>:

- FANFEED_SCHEDULER_ENABLED: true or false. DEFAULT FALSE everywhere. Only when true does the
  service start the scheduler runner inside the web process.
- FANFEED_SCHEDULER_START_DELAY_SECONDS: seconds to wait after the web server started before the
  scheduler starts working (default 10, 0 to 300), so the server and `/health` come up first.
- FANFEED_SOURCES_FROM_SAMPLES: true or false (default false). DEVELOPMENT ONLY. The source
  adapters read the real saved samples instead of the network, so the whole
  wired service can be rehearsed with no network. The service REFUSES to start with it on when
  the environment name is `production`.

A true or false value is read from true, false, 1, 0, yes, no, on, off (any case). Anything else is
a clear error that names the variable. Nothing here is a secret. Nothing here reads a clock, a
database or the network.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from fanfeed.config.event_update import EventUpdateSettings, load_event_update_settings
from fanfeed.config.events_poll import EventsPollSettings, load_events_poll_settings
from fanfeed.config.lineup_update import LineupUpdateSettings, load_lineup_update_settings
from fanfeed.config.lineups_poll import LineupsPollSettings, load_lineups_poll_settings
from fanfeed.config.links import LinksSettings, load_links_settings
from fanfeed.config.live_update import LiveUpdateSettings, load_live_update_settings
from fanfeed.config.match_link import MatchLinkSettings, load_match_link_settings
from fanfeed.config.runner import RunnerSettings, load_runner_settings
from fanfeed.config.scheduler import SchedulerSettings, load_scheduler_settings
from fanfeed.config.settings import SettingsError, variable_name

DEFAULT_SCHEDULER_START_DELAY_SECONDS = 10.0
MAX_SCHEDULER_START_DELAY_SECONDS = 300.0
PRODUCTION_ENVIRONMENT = "production"

_TRUE = frozenset({"true", "1", "yes", "on"})
_FALSE = frozenset({"false", "0", "no", "off"})


class ServiceSettings(BaseModel):
    """The three service wiring settings. A field is read from FANFEED_<FIELD>."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    scheduler_enabled: bool = False
    scheduler_start_delay_seconds: float = Field(
        default=DEFAULT_SCHEDULER_START_DELAY_SECONDS,
        ge=0,
        le=MAX_SCHEDULER_START_DELAY_SECONDS,
        allow_inf_nan=False,
    )
    sources_from_samples: bool = False

    @field_validator("*", mode="before")
    @classmethod
    def _plain_values(cls, value: object) -> object:
        """Strip text and accept only the plain true and false words for a switch."""
        return value.strip() if isinstance(value, str) else value

    @field_validator("scheduler_enabled", "sources_from_samples", mode="before")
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


def load_service_settings(
    environment: str, env: Mapping[str, str] | None = None
) -> ServiceSettings:
    """Read the service settings from `env` (default: the process environment) and validate.

    `environment` is the environment name from `Settings`. The sample switch is refused when it
    is `production`: replayed samples must never feed the real database of the live service.
    """
    source = os.environ if env is None else env
    raw: dict[str, str] = {}
    for field_name in ServiceSettings.model_fields:
        variable = variable_name(field_name)
        if variable in source:
            raw[field_name] = source[variable]
    try:
        settings = ServiceSettings.model_validate(raw)
    except ValidationError as exc:
        problems = []
        for error in exc.errors():
            field_name = str(error["loc"][0]) if error["loc"] else "settings"
            message = str(error["msg"]).removeprefix("Value error, ")
            problems.append(f"{variable_name(field_name)}: {message} (got {error['input']!r})")
        raise SettingsError("Invalid configuration. " + "; ".join(problems)) from exc
    if settings.sources_from_samples and environment == PRODUCTION_ENVIRONMENT:
        raise SettingsError(
            "Invalid configuration. FANFEED_SOURCES_FROM_SAMPLES is a development switch and "
            f"must not be on when FANFEED_ENVIRONMENT is {PRODUCTION_ENVIRONMENT!r}."
        )
    return settings


@dataclass(frozen=True, slots=True)
class WiringConfig:
    """The wiring settings. Everything but `service` is None when the scheduler is off.

    `events` and `event_rules` (A14d step 3) are the events poll settings and the A14 event
    update rules; they are read with the others, so a wrong value stops the start early.
    `lineups` and `lineup_rules` (A14b) are the same for the lineups poll and the A14a rules.
    `links` and `link_rules` (A18b) are the same for the link job and the A18a rules.
    """

    service: ServiceSettings
    scheduler: SchedulerSettings | None
    runner: RunnerSettings | None
    live_update: LiveUpdateSettings | None
    events: EventsPollSettings | None = None
    event_rules: EventUpdateSettings | None = None
    lineups: LineupsPollSettings | None = None
    lineup_rules: LineupUpdateSettings | None = None
    links: LinksSettings | None = None
    link_rules: MatchLinkSettings | None = None


def load_wiring_config(environment: str, env: Mapping[str, str] | None = None) -> WiringConfig:
    """The service settings, plus the settings of the scheduler and its jobs when it is on.

    A wrong value is a `SettingsError`. With the scheduler off nothing else is read, so a wrong
    scheduler variable cannot change how the service starts while the scheduler is off.
    """
    service = load_service_settings(environment, env)
    if not service.scheduler_enabled:
        return WiringConfig(service, None, None, None)
    return WiringConfig(
        service,
        load_scheduler_settings(env),
        load_runner_settings(env),
        load_live_update_settings(env),
        load_events_poll_settings(env),
        load_event_update_settings(env),
        load_lineups_poll_settings(env),
        load_lineup_update_settings(env),
        load_links_settings(env),
        load_match_link_settings(env),
    )
