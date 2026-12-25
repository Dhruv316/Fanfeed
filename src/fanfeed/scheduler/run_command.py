"""The command `python -m fanfeed.scheduler run` (A09a): starts the runner by hand.

    uv run python -m fanfeed.scheduler run [--once | --duration-min N] [--from-samples]

It only joins what exists: it reads DATABASE_URL, builds the pool and the source side ONCE, puts
the fixtures refresh handler and (A14d step 3) the events poll handler in the registry, starts the
`Runner` and prints a short plain report. The events poll is registered only when
FANFEED_EVENTS_ENABLED is true (default true); its adapter uses the SAME Flashscore fetcher as the
fixtures adapter. With `--from-samples` it serves the real events sample only for the event id it
belongs to. The lineups poll handler (A14b) is registered the same way when
FANFEED_LINEUPS_ENABLED is true (default true). The link job (A18b) is registered when
FANFEED_LINKS_ENABLED is true (default true), on the 365Scores fetcher; with `--from-samples` it
replays the saved 365Scores day lists. It contains no scheduling rule. It is NOT part of
the Render service (A12 wires it in).

OPTIONS
- no option: loop until Ctrl+C (or SIGTERM), then a clean shutdown.
- `--once`: startup, ONE tick that runs every due job, wait for them, shutdown. Exit code 0 when
  no job failed, 1 when a job failed.
- `--duration-min N`: loop for N minutes (a plain number, 0.1 to 10080), then a clean shutdown
  with the summary. Exit code 0 after a clean shutdown (a failed job is in the summary).
- `--from-samples`: the fixtures refresh replays the saved real Flashscore pages through
  `ReplayFetcher`. The network is never used.
`--once` and `--duration-min` cannot be combined.

EXIT CODES. 0: clean shutdown (also after Ctrl+C), and for `--once` no job failed. 1: `--once`
and a job failed, or an unexpected error. 2: wrong usage, wrong settings, a missing DATABASE_URL
or missing samples (nothing was fetched or written).

LIVE FETCH. The fetchers are built once for the whole run, with one attempt per request (the
A08b rule), so a fixtures refresh makes at most ONE request per league. The A06a rate limit and
cool-down still apply. A refresh that fails is not retried faster than its interval.

SECRETS. DATABASE_URL is read from the environment only and never printed. Every printed line
and every log line goes through `redact` with the pieces of the URL. No traceback is printed.
The `psycopg.pool` logger is silenced: its warnings can repeat the host name of the database.

OUTPUT is plain ASCII, so it prints the same in Windows cmd. The structured log lines (JSON, one
per job run and per state change) go to the same screen.

Importing this module does nothing: no environment read, no network, no output.
"""

import argparse
import asyncio
import logging
import random
import re
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, Final

from fanfeed.config.event_update import EventUpdateSettings, load_event_update_settings
from fanfeed.config.events_poll import EventsPollSettings, load_events_poll_settings
from fanfeed.config.lineup_update import LineupUpdateSettings, load_lineup_update_settings
from fanfeed.config.lineups_poll import LineupsPollSettings, load_lineups_poll_settings
from fanfeed.config.links import LinksSettings, load_links_settings
from fanfeed.config.match_link import MatchLinkSettings, load_match_link_settings
from fanfeed.config.runner import RunnerSettings, load_runner_settings
from fanfeed.config.scheduler import SchedulerSettings, load_scheduler_settings
from fanfeed.config.settings import LogLevel, Settings, SettingsError, load_settings
from fanfeed.domain.enums import Source
from fanfeed.pipeline.link_fixtures_command import LazySampleDayLists
from fanfeed.pipeline.links_job import LinkSource, build_links_refresh_handler
from fanfeed.pipeline.load_fixtures import (
    REAL_HOOKS,
    FixturesAccess,
    LoadHooks,
    load_fixtures,
)
from fanfeed.pipeline.load_fixtures_command import (
    DEFAULT_SAMPLES_DIR,
    CommandError,
    OpenableDatabase,
    ascii_text,
    build_live_access,
    build_samples_access,
    build_samples_events,
    build_samples_lineups,
)
from fanfeed.scheduler.clock import RunnerClock, SystemClock
from fanfeed.scheduler.due_jobs import JobKind, RandomSource
from fanfeed.scheduler.events_job import EventsSource, build_events_poll_handler
from fanfeed.scheduler.fixtures_job import LEAGUE_KEYS, FixturesRefresh, LoadFunction
from fanfeed.scheduler.jobs import HandlerRegistry
from fanfeed.scheduler.lineups_job import LineupsSource, build_lineups_poll_handler
from fanfeed.scheduler.match_reader import DatabaseMatchReader
from fanfeed.scheduler.runner import Runner
from fanfeed.scheduler.signals import InstallSignals, install_signal_handlers
from fanfeed.shared.logging_setup import configure_logging
from fanfeed.shared.redact import redact, secret_parts
from fanfeed.sources.flashscore.events_adapter import FlashscoreEventsAdapter
from fanfeed.sources.flashscore.lineups_adapter import FlashscoreLineupsAdapter
from fanfeed.sources.registry import AdapterRegistry
from fanfeed.sources.scores365.fixtures_adapter import Scores365FixturesAdapter

PROG = "python -m fanfeed.scheduler run"
EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
MAX_ERROR_TEXT = 300
MIN_MINUTES: Final = 0.1
MAX_MINUTES: Final = 10080.0  # one week
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


@dataclass(frozen=True, slots=True)
class RunOptions:
    """The parsed command line. `duration_min` is None when not given."""

    once: bool
    duration_min: float | None
    from_samples: bool


def parse_minutes(text: str) -> float:
    """`--duration-min` as a number of minutes. Raises `ValueError` with a clear text."""
    shown = text.strip()
    if _NUMBER.fullmatch(shown) is None:
        raise ValueError(f"{text!r} is not a plain positive number of minutes (for example 3)")
    minutes = float(shown)
    if not MIN_MINUTES <= minutes <= MAX_MINUTES:
        low, high = f"{MIN_MINUTES:g}", f"{MAX_MINUTES:g}"
        raise ValueError(f"{text!r} is out of range: use {low} to {high} minutes")
    return minutes


def _minutes_argument(text: str) -> float:
    try:
        return parse_minutes(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description=(
            "Run the FanFeed scheduler against the database in DATABASE_URL. With no option it "
            "loops until Ctrl+C. The only job that exists today is the fixtures refresh."
        ),
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--once",
        action="store_true",
        help="start, run every job that is due once, wait for them, stop (exit 1 if a job failed)",
    )
    mode.add_argument(
        "--duration-min",
        type=_minutes_argument,
        metavar="N",
        help=f"loop for N minutes ({MIN_MINUTES:g} to {MAX_MINUTES:g}), then stop cleanly",
    )
    parser.add_argument(
        "--from-samples",
        action="store_true",
        help="no network: the fixtures refresh replays the saved real Flashscore pages",
    )
    return parser


def parse_options(argv: Sequence[str] | None = None) -> RunOptions:
    """Parse the command line. A wrong option ends the process with exit code 2 (argparse)."""
    args = build_parser().parse_args(argv)
    return RunOptions(bool(args.once), args.duration_min, bool(args.from_samples))


# ---- wiring ------------------------------------------------------------------------------------


def _silence_pool_logger() -> None:
    """The pool's own warnings can repeat the database host, so they are not shown."""
    logging.getLogger("psycopg.pool").setLevel(logging.CRITICAL)


def events_from_access(access: FixturesAccess) -> EventsSource | None:
    """The events adapter on the SAME Flashscore fetcher as the fixtures adapter (the registry's).

    A source side that is not the real registry (a test double) has no fetcher to share: None.
    """
    if isinstance(access, AdapterRegistry):
        return FlashscoreEventsAdapter(access.fetcher(Source.FLASHSCORE))
    return None


def lineups_from_access(access: FixturesAccess) -> LineupsSource | None:
    """The lineups adapter on the SAME Flashscore fetcher (see `events_from_access`)."""
    if isinstance(access, AdapterRegistry):
        return FlashscoreLineupsAdapter(access.fetcher(Source.FLASHSCORE))
    return None


def links_from_access(access: FixturesAccess) -> LinkSource | None:
    """The 365Scores day list adapter on the registry's 365Scores fetcher (A18b)."""
    if isinstance(access, AdapterRegistry):
        return Scores365FixturesAdapter(access.fetcher(Source.SCORES365))
    return None


def build_run_access(settings: Settings) -> FixturesAccess:
    """The live source side with ONE attempt for 365Scores too (the link job's only user)."""
    return build_live_access(settings.model_copy(update={"scores365_max_attempts": 1}))


@dataclass(frozen=True, slots=True)
class Wiring:
    """Everything outside the command that a test may replace. The defaults are the real ones."""

    database_factory: Callable[[Settings], OpenableDatabase] | None = None
    live_access_factory: Callable[[Settings], FixturesAccess] = build_run_access
    samples_dir: Path = DEFAULT_SAMPLES_DIR
    hooks: LoadHooks = REAL_HOOKS
    loader: LoadFunction = load_fixtures
    clock: RunnerClock = SystemClock()
    rng: RandomSource = random.Random()
    install_signals: InstallSignals = install_signal_handlers
    setup_logging: Callable[[LogLevel], None] = configure_logging
    runner_settings_update: Mapping[str, float] | None = None
    events_factory: Callable[[FixturesAccess], EventsSource | None] = events_from_access
    lineups_factory: Callable[[FixturesAccess], LineupsSource | None] = lineups_from_access
    links_factory: Callable[[FixturesAccess], LinkSource | None] = links_from_access


def _default_database(settings: Settings) -> OpenableDatabase:
    from fanfeed.db.pool import Database

    return Database(settings)


# ---- the report --------------------------------------------------------------------------------


def _mode_text(options: RunOptions) -> str:
    if options.once:
        return "once (one tick, then stop)"
    if options.duration_min is not None:
        return f"for {options.duration_min:g} minutes, then stop"
    return "until Ctrl+C"


def startup_line(options: RunOptions) -> str:
    pages = "saved samples (no network)" if options.from_samples else "live Flashscore"
    return f"FanFeed scheduler: running {_mode_text(options)}. Fixtures pages from: {pages}."


def _yes_no(value: object) -> str:
    return "yes" if value else "no"


def _summary_text(summary: Mapping[str, Any]) -> str:
    return ", ".join(f"{name}: {value}" for name, value in summary.items())


def final_lines(snapshot: Mapping[str, Any], options: RunOptions) -> list[str]:
    """The printed summary. Counts, short identifiers and short error texts only."""
    lines = [
        "FanFeed scheduler stopped.",
        f"  match list reads: {snapshot['match_list_reads_ok']} ok, "
        f"{snapshot['match_list_reads_failed']} failed. "
        f"Database reachable at the end: {_yes_no(snapshot['database_reachable'])}.",
        f"  matches in the list: {snapshot['matches_cached']}, "
        f"windows open: {snapshot['windows_open']}, live matches: {snapshot['live_matches']}",
    ]
    failed_total = 0
    for kind, stats in snapshot["jobs"].items():
        if not stats["handler"]:
            continue
        failed_total += stats["failed"]
        lines.append(
            f"  job {kind}: started {stats['started']}, ok {stats['ok']}, "
            f"failed {stats['failed']}, timed out {stats['timed_out']}, "
            f"skipped for overlap {stats['skipped_overlap']}"
        )
        if stats["last_outcome"] is not None:
            lines.append(f"    last outcome: {stats['last_outcome']}")
        if stats["last_summary"]:
            lines.append(f"    last result: {_summary_text(stats['last_summary'])}")
        lines.extend(f"    error: {text}" for text in stats["last_errors"][:5])
    if failed_total:
        lines.append(f"RESULT: {failed_total} job run(s) failed")
    else:
        lines.append("RESULT: OK (no job failed)")
    return lines


# ---- the run -----------------------------------------------------------------------------------


async def _execute(
    options: RunOptions,
    settings: Settings,
    scheduler: SchedulerSettings,
    runner_settings: RunnerSettings,
    events_settings: EventsPollSettings,
    event_rules: EventUpdateSettings,
    lineups_settings: LineupsPollSettings,
    lineup_rules: LineupUpdateSettings,
    links_settings: LinksSettings,
    link_rules: MatchLinkSettings,
    wiring: Wiring,
    say: Callable[[str], None],
    secrets: Sequence[str],
) -> int:
    """Build the pool and the source side ONCE, run, and always close both."""
    access: FixturesAccess
    if options.from_samples:
        access = build_samples_access(wiring.samples_dir, LEAGUE_KEYS)
    else:
        access = wiring.live_access_factory(settings)
    closers: list[Callable[[], Awaitable[None]]] = [access.aclose]
    try:
        factory = wiring.database_factory or _default_database
        database = factory(settings)
        handlers = HandlerRegistry()
        handlers.register(
            JobKind.FIXTURES_REFRESH,
            FixturesRefresh(
                database=database,
                access=access,
                loader=wiring.loader,
                hooks=wiring.hooks,
            ),
        )
        events_adapter: EventsSource | None = None
        if events_settings.events_enabled:
            if options.from_samples:
                events_adapter, close_events = build_samples_events(wiring.samples_dir)
                closers.append(close_events)
            else:
                events_adapter = wiring.events_factory(access)
        if events_adapter is not None:
            handlers.register(
                JobKind.EVENTS_POLL,
                build_events_poll_handler(
                    database=database,
                    adapter=events_adapter,
                    poll_settings=events_settings,
                    scheduler_settings=scheduler,
                    rules=event_rules,
                ),
            )
        lineups_adapter: LineupsSource | None = None
        if lineups_settings.lineups_enabled:
            if options.from_samples:
                lineups_adapter, close_lineups = build_samples_lineups(wiring.samples_dir)
                closers.append(close_lineups)
            else:
                lineups_adapter = wiring.lineups_factory(access)
        if lineups_adapter is not None:
            handlers.register(
                JobKind.LINEUPS_POLL,
                build_lineups_poll_handler(
                    database=database,
                    adapter=lineups_adapter,
                    poll_settings=lineups_settings,
                    rules=lineup_rules,
                ),
            )
        links_adapter: LinkSource | None = None
        if links_settings.links_enabled:
            if options.from_samples:
                sample_lists = LazySampleDayLists(wiring.samples_dir)
                closers.append(sample_lists.aclose)
                links_adapter = sample_lists
            else:
                links_adapter = wiring.links_factory(access)
        if links_adapter is not None:
            handlers.register(
                JobKind.LINKS_REFRESH,
                build_links_refresh_handler(
                    database=database,
                    adapter=links_adapter,
                    match_settings=link_rules,
                    links_settings=links_settings,
                ),
            )
        runner = Runner(
            settings=scheduler,
            runner_settings=runner_settings,
            handlers=handlers,
            database=database,
            read_matches=DatabaseMatchReader(database, scheduler),
            clock=wiring.clock,
            rng=wiring.rng,
            fetcher_closers=closers,
            secrets=secrets,
            events_settings=events_settings if events_adapter is not None else None,
            lineups_settings=lineups_settings if lineups_adapter is not None else None,
            links_settings=links_settings if links_adapter is not None else None,
        )
    except BaseException:
        for close in closers:
            await close()
        raise
    restore = wiring.install_signals(asyncio.get_running_loop(), runner.request_stop)
    say(startup_line(options))
    try:
        code = EXIT_OK
        if options.once:
            code = EXIT_OK if await runner.run_once() else EXIT_FAILED
        elif options.duration_min is not None:
            await runner.run(duration=timedelta(minutes=options.duration_min))
        else:
            await runner.run()
    finally:
        restore()
    for line in final_lines(runner.snapshot(), options):
        say(line)
    return code


def main(
    argv: Sequence[str] | None = None,
    environ: Mapping[str, str] | None = None,
    out: Callable[[str], None] | None = None,
    err: Callable[[str], None] | None = None,
    wiring: Wiring | None = None,
) -> int:
    """The command. Returns the exit code. See the module text."""
    options = parse_options(argv)  # exits with code 2 on a wrong option
    wiring = wiring if wiring is not None else Wiring()
    write_out = out if out is not None else print
    write_err = err if err is not None else _print_error
    secrets: list[str] = []

    def say(line: str, target: Callable[[str], None] = write_out) -> None:
        target(redact(ascii_text(line), secrets))

    try:
        settings = load_settings(environ)
    except SettingsError as exc:
        say(f"run: {exc}", write_err)
        return EXIT_USAGE
    if settings.database_url is None:
        say("run: DATABASE_URL is not set. Set it in this window first.", write_err)
        return EXIT_USAGE
    secrets.extend(secret_parts(settings.database_url.get_secret_value()))
    try:
        scheduler = load_scheduler_settings(environ)
        runner_settings = load_runner_settings(environ)
        events_settings = load_events_poll_settings(environ)
        event_rules = load_event_update_settings(environ)
        lineups_settings = load_lineups_poll_settings(environ)
        lineup_rules = load_lineup_update_settings(environ)
        links_settings = load_links_settings(environ)
        link_rules = load_match_link_settings(environ)
    except SettingsError as exc:
        say(f"run: {exc}", write_err)
        return EXIT_USAGE
    if wiring.runner_settings_update:
        runner_settings = runner_settings.model_copy(update=dict(wiring.runner_settings_update))
    wiring.setup_logging(settings.log_level)
    _silence_pool_logger()
    try:
        return asyncio.run(
            _execute(
                options,
                settings,
                scheduler,
                runner_settings,
                events_settings,
                event_rules,
                lineups_settings,
                lineup_rules,
                links_settings,
                link_rules,
                wiring,
                say,
                secrets,
            ),
            loop_factory=asyncio.SelectorEventLoop,
        )
    except CommandError as exc:
        say(f"run: {exc}", write_err)
        return EXIT_USAGE
    except KeyboardInterrupt:
        say("run: interrupted.", write_err)
        return EXIT_OK
    except Exception as exc:  # no traceback: it could carry a driver text (see module text)
        text = redact(str(exc), secrets)[:MAX_ERROR_TEXT]
        say(f"run: stopped by an error. {type(exc).__name__}: {text}", write_err)
        return EXIT_FAILED


def _print_error(line: str) -> None:
    print(line, file=sys.stderr)
