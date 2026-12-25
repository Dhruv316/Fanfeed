"""Joins the scheduler runner to the web service (A12a step 1). Contains no scheduling rule.

WHAT IT BUILDS
- `build_source_side`: ONE `ResilientFetcher` per source from the existing factory (the real
  `CurlFetcher` inside), the Flashscore fixtures, live state and events adapters on the Flashscore
  fetcher. With `from_samples` it builds `ReplayFetcher`s over the real saved samples instead
  (the events sample is served only for the event id it belongs to, any other id gets the typed
  empty-result error), and the network client is never imported. The lineups adapter (A14b) is
  built the same way: each real lineup sample is served only for its own event id.
- `build_runner`: the A09a `Runner` with the fixtures refresh and the live poll handlers on the
  APPLICATION's pool, and (A14d step 3) the events poll handler when `FANFEED_EVENTS_ENABLED` is
  true; the events adapter is built on the SAME Flashscore fetcher as the other Flashscore
  adapters. The lineups poll handler (A14b) is added in the same way when
  `FANFEED_LINEUPS_ENABLED` is true. The link job (A18b) is added when `FANFEED_LINKS_ENABLED` is
  true, on the registry's 365Scores fetcher. The ratings poll has no handler and is ignored (A09a).
- `build_scheduler_service`: the status holder and the supervisor for the service lifespan.

THE POOL IS SHARED, NOT OWNED. The runner would close its database at shutdown, but the pool
belongs to the application: `_SharedDatabase` hands out connections and ignores open and close.
The application's lifespan closes the pool AFTER the supervisor stopped the runner and the runner
closed its fetchers, so the order at shutdown is: jobs, fetchers, pool.

A RESTART BUILDS NEW FETCHERS. The runner closes the fetchers it was given when it ends, so the
supervisor's factory builds a fresh source side for every runner. Building connects to nothing.
The live poll's in-memory hold state is lost on a restart (A12: this only delays confirmations).

Importing this module does nothing: no environment read, no network, no output.
"""

import random
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import structlog
from psycopg import AsyncConnection

from fanfeed.config.event_update import EventUpdateSettings
from fanfeed.config.events_poll import EventsPollSettings
from fanfeed.config.lineup_update import LineupUpdateSettings
from fanfeed.config.lineups_poll import LineupsPollSettings
from fanfeed.config.links import LinksSettings
from fanfeed.config.live_update import LiveUpdateSettings
from fanfeed.config.match_link import MatchLinkSettings
from fanfeed.config.runner import RunnerSettings
from fanfeed.config.scheduler import SchedulerSettings
from fanfeed.config.service import WiringConfig
from fanfeed.config.settings import Settings
from fanfeed.domain.enums import Source
from fanfeed.monitoring.scheduler_report import SchedulerReport
from fanfeed.pipeline.link_fixtures_command import LazySampleDayLists
from fanfeed.pipeline.links_job import LinkSource, build_links_refresh_handler
from fanfeed.pipeline.load_fixtures import REAL_HOOKS, FixturesAccess, load_fixtures
from fanfeed.pipeline.load_fixtures_command import (
    DEFAULT_SAMPLES_DIR,
    CommandError,
    build_samples_access,
    build_samples_events,
    build_samples_lineups,
)
from fanfeed.scheduler.clock import RunnerClock, SystemClock
from fanfeed.scheduler.due_jobs import JobKind, RandomSource
from fanfeed.scheduler.events_job import (
    EventsPoll,
    EventsSource,
    build_events_poll_handler,
)
from fanfeed.scheduler.fixtures_job import LEAGUE_KEYS, FixturesRefresh
from fanfeed.scheduler.health_report import (
    RecordingEventsSource,
    RecordingFixturesAccess,
    RecordingLineupsSource,
    RecordingLinkSource,
    RecordingLiveSource,
    SourceTelemetry,
    build_scheduler_report,
)
from fanfeed.scheduler.jobs import HandlerRegistry
from fanfeed.scheduler.lineups_job import LineupsSource, build_lineups_poll_handler
from fanfeed.scheduler.live_job import (
    LivePoll,
    LiveStateSource,
    build_live_poll_handler,
    register_live_poll_handler,
)
from fanfeed.scheduler.match_reader import ConnectionSource, DatabaseMatchReader
from fanfeed.scheduler.runner import Runner
from fanfeed.scheduler.service_status import SchedulerState, SchedulerStatusHolder
from fanfeed.scheduler.supervisor import RunnerFactory, RunnerSupervisor
from fanfeed.shared.redact import secret_parts
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.flashscore.events_adapter import FlashscoreEventsAdapter
from fanfeed.sources.flashscore.lineups_adapter import FlashscoreLineupsAdapter
from fanfeed.sources.flashscore.live_state_adapter import FlashscoreLiveStateAdapter
from fanfeed.sources.flashscore.live_status_config import (
    build_finished_tab_day_feed_url,
    build_live_tab_day_feed_url,
)
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.sample_listing import list_samples
from fanfeed.sources.scores365.fixtures_adapter import Scores365FixturesAdapter

_log = structlog.get_logger("fanfeed.scheduler")


class _SharedDatabase:
    """The application's pool as the runner and the handlers see it. It never opens or closes it."""

    def __init__(self, pool: ConnectionSource) -> None:
        self._pool = pool

    def connection(self) -> AbstractAsyncContextManager[AsyncConnection[Any]]:
        return self._pool.connection()

    async def open(self) -> None:
        """The application's lifespan opened the pool already."""

    async def close(self) -> None:
        """The application's lifespan closes the pool, after the runner has stopped."""


@dataclass(frozen=True, slots=True)
class SourceSide:
    """What the handlers read from: fixtures, live state, events and lineups adapters.

    `aclose` closes every fetcher of the side. It is idempotent and safe to call twice.
    """

    fixtures: FixturesAccess
    live: LiveStateSource
    aclose: Callable[[], Awaitable[None]]
    fetchers: Mapping[Source, Fetcher]
    events: EventsSource | None = None
    lineups: LineupsSource | None = None
    links: LinkSource | None = None


def _latest_sample(samples_dir: Path, what: str, state: str) -> str:
    """The newest saved Flashscore day feed text sample of `what` and `state`."""
    found = [
        sample
        for sample in list_samples(samples_dir, Source.FLASHSCORE, what=what, state=state)
        if sample.extension == "txt"
    ]
    if not found:
        raise CommandError(
            f"FANFEED_SOURCES_FROM_SAMPLES: no saved Flashscore {what} {state} feed sample "
            f"(.txt) was found under {samples_dir.name!r}. Run from the project folder."
        )
    return found[-1].name


def _build_samples_side(samples_dir: Path) -> SourceSide:
    """Replay of the real samples: the network client is never created."""
    fixtures = build_samples_access(samples_dir, LEAGUE_KEYS)
    live_replay = ReplayFetcher(
        samples_dir,
        Source.FLASHSCORE,
        routes={
            build_live_tab_day_feed_url(): ReplaySelection(
                file_name=_latest_sample(samples_dir, "live_list", "live")
            ),
            build_finished_tab_day_feed_url(): ReplaySelection(
                file_name=_latest_sample(samples_dir, "fixtures", "finished")
            ),
        },
        on_exhausted="repeat_last",
    )

    events, close_events = build_samples_events(samples_dir)
    lineups, close_lineups = build_samples_lineups(samples_dir)
    links = LazySampleDayLists(samples_dir)

    async def aclose() -> None:
        await fixtures.aclose()
        await live_replay.aclose()
        await close_events()
        await close_lineups()
        await links.aclose()

    live = FlashscoreLiveStateAdapter(live_replay)
    return SourceSide(fixtures, live, aclose, {}, events, lineups, links)


def _build_network_side(settings: Settings) -> SourceSide:
    """One `ResilientFetcher` per source around a `CurlFetcher`. Building connects to nothing.

    The Flashscore attempts are set to 1 on a COPY of the settings (one request per call, the
    A08b rule), exactly as the A09a command does. So are the 365Scores attempts (A18b: the link
    job, its only user here, makes at most one request per league).
    """
    from fanfeed.sources.default_adapters import build_registry
    from fanfeed.sources.fetch.config import FetchConfig
    from fanfeed.sources.fetch.curl_fetcher import CurlFetcher

    config = FetchConfig.from_settings(settings)
    inner = {source: CurlFetcher(source, config) for source in Source}
    one_attempt = {"flashscore_max_attempts": 1, "scores365_max_attempts": 1}
    registry = build_registry(settings.model_copy(update=one_attempt), inner)
    live = FlashscoreLiveStateAdapter(registry.fetcher(Source.FLASHSCORE))
    # The SAME Flashscore fetcher as the other Flashscore adapters: one spacing, one cool-down.
    events = FlashscoreEventsAdapter(registry.fetcher(Source.FLASHSCORE))
    lineups = FlashscoreLineupsAdapter(registry.fetcher(Source.FLASHSCORE))
    # The registry's own 365Scores fetcher: one spacing, one cool-down with its other adapters.
    links = Scores365FixturesAdapter(registry.fetcher(Source.SCORES365))
    fetchers = dict(registry.fetchers)
    return SourceSide(registry, live, registry.aclose, fetchers, events, lineups, links)


def build_source_side(
    settings: Settings, *, from_samples: bool, samples_dir: Path = DEFAULT_SAMPLES_DIR
) -> SourceSide:
    """The source side for one runner. With `from_samples` no network client is created."""
    if from_samples:
        return _build_samples_side(samples_dir)
    return _build_network_side(settings)


def build_handlers(
    pool: ConnectionSource,
    side: SourceSide,
    live_update: LiveUpdateSettings,
    *,
    events: EventsPollSettings | None = None,
    scheduler: SchedulerSettings | None = None,
    event_rules: EventUpdateSettings | None = None,
    lineups: LineupsPollSettings | None = None,
    lineup_rules: LineupUpdateSettings | None = None,
    links: LinksSettings | None = None,
    link_rules: MatchLinkSettings | None = None,
) -> HandlerRegistry:
    """The fixtures refresh, the live poll and (A14d step 3) the events poll, all on the shared
    pool. The events poll is registered only when `events` is given and `events_enabled` is true,
    the lineups poll (A14b) only when `lineups` is given and `lineups_enabled` is true, the link
    job (A18b) only when `links` is given and `links_enabled` is true. Ratings: no handler."""
    shared = _SharedDatabase(pool)
    handlers = HandlerRegistry()
    handlers.register(
        JobKind.FIXTURES_REFRESH,
        FixturesRefresh(
            database=shared, access=side.fixtures, loader=load_fixtures, hooks=REAL_HOOKS
        ),
    )
    live: LivePoll = build_live_poll_handler(
        database=shared, adapter=side.live, settings=live_update
    )
    register_live_poll_handler(handlers, live)
    if events is not None and events.events_enabled and side.events is not None:
        poll: EventsPoll = build_events_poll_handler(
            database=shared,
            adapter=side.events,
            poll_settings=events,
            scheduler_settings=scheduler,
            rules=event_rules,
        )
        handlers.register(JobKind.EVENTS_POLL, poll)
    if lineups is not None and lineups.lineups_enabled and side.lineups is not None:
        handlers.register(
            JobKind.LINEUPS_POLL,
            build_lineups_poll_handler(
                database=shared,
                adapter=side.lineups,
                poll_settings=lineups,
                rules=lineup_rules,
            ),
        )
    if links is not None and links.links_enabled and side.links is not None:
        handlers.register(
            JobKind.LINKS_REFRESH,
            build_links_refresh_handler(
                database=shared,
                adapter=side.links,
                match_settings=link_rules,
                links_settings=links,
            ),
        )
    return handlers


def build_runner(
    *,
    settings: Settings,
    config: WiringConfig,
    pool: ConnectionSource,
    clock: RunnerClock | None = None,
    rng: RandomSource | None = None,
    samples_dir: Path = DEFAULT_SAMPLES_DIR,
    telemetry: SourceTelemetry | None = None,
) -> Runner:
    """A new runner with a NEW source side. Raises `ValueError` when the scheduler is off."""
    scheduler: SchedulerSettings | None = config.scheduler
    runner_settings: RunnerSettings | None = config.runner
    live_update = config.live_update
    if scheduler is None or runner_settings is None or live_update is None:
        raise ValueError("the scheduler settings were not loaded (the scheduler is off)")
    side = build_source_side(
        settings, from_samples=config.service.sources_from_samples, samples_dir=samples_dir
    )
    if telemetry is not None:
        telemetry.attach(side.fetchers)
        side = replace(
            side,
            fixtures=RecordingFixturesAccess(side.fixtures, telemetry),
            live=RecordingLiveSource(side.live, telemetry),
            events=None if side.events is None else RecordingEventsSource(side.events, telemetry),
            lineups=None
            if side.lineups is None
            else RecordingLineupsSource(side.lineups, telemetry),
            links=None if side.links is None else RecordingLinkSource(side.links, telemetry),
        )
    shared = _SharedDatabase(pool)
    secrets = (
        []
        if settings.database_url is None
        else secret_parts(settings.database_url.get_secret_value())
    )
    return Runner(
        settings=scheduler,
        runner_settings=runner_settings,
        handlers=build_handlers(
            pool,
            side,
            live_update,
            events=config.events,
            scheduler=scheduler,
            event_rules=config.event_rules,
            lineups=config.lineups,
            lineup_rules=config.lineup_rules,
            links=config.links,
            link_rules=config.link_rules,
        ),
        database=shared,
        read_matches=DatabaseMatchReader(shared, scheduler),
        clock=clock if clock is not None else SystemClock(),
        rng=rng if rng is not None else random.Random(),
        fetcher_closers=[side.aclose],
        secrets=secrets,
        events_settings=_events_planning(config.events),
        lineups_settings=_lineups_planning(config.lineups),
        links_settings=_links_planning(config.links),
    )


def _events_planning(events: EventsPollSettings | None) -> EventsPollSettings | None:
    """The settings the planner needs for `events_poll`: given only when the poll is enabled."""
    return events if events is not None and events.events_enabled else None


def _lineups_planning(lineups: LineupsPollSettings | None) -> LineupsPollSettings | None:
    """The settings the planner needs for `lineups_poll`: given only when the poll is enabled."""
    return lineups if lineups is not None and lineups.lineups_enabled else None


def _links_planning(links: LinksSettings | None) -> LinksSettings | None:
    """The settings the planner needs for `links_refresh`: given only when the job is enabled."""
    return links if links is not None and links.links_enabled else None


@dataclass(frozen=True, slots=True)
class SchedulerService:
    """What the service lifespan holds: the status and, when the scheduler runs, the supervisor."""

    status: SchedulerStatusHolder
    supervisor: RunnerSupervisor | None
    enabled: bool = False
    telemetry: SourceTelemetry = field(default_factory=SourceTelemetry)

    def report(self) -> SchedulerReport:
        """The `scheduler` object of `/health`. In-memory counters only."""
        return build_scheduler_report(
            enabled=self.enabled, status=self.status, telemetry=self.telemetry
        )

    def start(self) -> None:
        if self.supervisor is not None:
            self.supervisor.start()

    async def stop(self) -> None:
        if self.supervisor is not None:
            await self.supervisor.stop()


def build_scheduler_service(
    settings: Settings,
    config: WiringConfig,
    pool: ConnectionSource | None,
    *,
    runner_factory: RunnerFactory | None = None,
    clock: RunnerClock | None = None,
) -> SchedulerService:
    """The scheduler side of the service.

    - switch off: only a status holder in state `disabled`; no supervisor, no runner, no fetcher.
    - switch on and no database (`pool` is None): state `not_configured`, one log line, nothing
      else.
    - switch on with a database: a supervisor (state `starting`) that builds runners with
      `runner_factory` (tests) or the real `build_runner`.
    """
    service = config.service
    if not service.scheduler_enabled:
        return SchedulerService(SchedulerStatusHolder(SchedulerState.DISABLED), None)
    if pool is None:
        _log.warning(
            "scheduler_not_configured",
            reason="FANFEED_SCHEDULER_ENABLED is true but DATABASE_URL is not set",
        )
        return SchedulerService(SchedulerStatusHolder(SchedulerState.NOT_CONFIGURED), None, True)
    runner_settings = config.runner
    if runner_settings is None:
        raise ValueError("the runner settings were not loaded (the scheduler is off)")
    the_clock = clock if clock is not None else SystemClock()
    secrets = (
        []
        if settings.database_url is None
        else secret_parts(settings.database_url.get_secret_value())
    )
    status = SchedulerStatusHolder(SchedulerState.STARTING)

    telemetry = SourceTelemetry()

    def real_factory() -> Runner:
        return build_runner(settings=settings, config=config, pool=pool, telemetry=telemetry)

    supervisor = RunnerSupervisor(
        factory=runner_factory if runner_factory is not None else real_factory,
        status=status,
        clock=the_clock,
        start_delay_seconds=service.scheduler_start_delay_seconds,
        stop_grace_seconds=runner_settings.shutdown_grace_seconds,
        secrets=secrets,
    )
    return SchedulerService(status, supervisor, True, telemetry)
