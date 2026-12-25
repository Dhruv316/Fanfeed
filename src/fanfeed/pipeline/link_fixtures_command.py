"""The command `python -m fanfeed.pipeline.link_fixtures` (A18a step 3).

    uv run python -m fanfeed.pipeline.link_fixtures [--source scores365] [--league KEY]...
        [--dry-run] [--from-samples]

It follows `load_fixtures_command`: it reads DATABASE_URL and the settings, builds the pool and
the source side, calls `link_fixtures` once, prints a short plain report and returns an exit code.

WHICH DAY. 365Scores is asked for the list of ONE day, so one run links the games of one day:
today in the configured 365Scores time zone. With `--from-samples` it is the day of the saved
sample that is replayed.

`--from-samples`: no network. For each league the NEWEST saved day list in
tests/fixtures/scores365 that holds a game of that league is replayed through `ReplayFetcher`
(the newest day list if none does). The candidate window is still counted from NOW, so old
samples need a longer FANFEED_LINK_LOOKBACK_DAYS to find their matches.

EXIT CODES. 0: every requested league succeeded (skips and conflicts are reported, not a
failure). 1: a league failed, or the run stopped on an unexpected error. 2: wrong usage, wrong
settings, a missing DATABASE_URL or missing samples (nothing was fetched or written).
130: interrupted.

SECRETS. As in `load_fixtures_command`: every printed line goes through `redact` (which also
removes every URL), and no traceback, header or body is printed. OUTPUT is plain ASCII.

LIVE FETCH. One request per league: the 365Scores attempts setting is set to 1 on a copy.

Importing this module does nothing: no environment read, no network, no output.
"""

import argparse
import asyncio
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Final, cast
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fanfeed.config.match_link import MatchLinkSettings, load_match_link_settings
from fanfeed.config.settings import Settings, SettingsError, load_settings
from fanfeed.db.pool import Database
from fanfeed.domain.enums import Source
from fanfeed.matching.match_link_flags import LinkAction, LinkFlagCode
from fanfeed.pipeline.link_fixtures import (
    LINK_SOURCE,
    REAL_LINK_HOOKS,
    DayFixturesProvider,
    GameNote,
    LeagueLinkReport,
    LinkHooks,
    LinkRunResult,
    link_fixtures,
)
from fanfeed.pipeline.load_fixtures import FixturesAccess, LoadMode, StaticFixturesAccess
from fanfeed.pipeline.load_fixtures_command import (
    DEFAULT_SAMPLES_DIR,
    EXIT_FAILED,
    EXIT_INTERRUPTED,
    EXIT_OK,
    EXIT_USAGE,
    MAX_ERROR_TEXT,
    NOTES_FILE_NAME,
    CommandError,
    OpenableDatabase,
    _notes_urls,
    _print_error,
    ascii_text,
)
from fanfeed.shared.redact import redact, secret_parts
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.sample_listing import list_samples
from fanfeed.sources.scores365.fixtures_adapter import Scores365FixturesAdapter
from fanfeed.sources.scores365.request_config import SCORES365_REQUEST_CONFIG

PROG = "python -m fanfeed.pipeline.link_fixtures"
SOURCE_CHOICES: Final = (LINK_SOURCE.value,)
LEAGUE_KEYS: Final = tuple(league.league_key for league in SCORES365_REQUEST_CONFIG.leagues)
DAY_LIST_PATH: Final = "/web/games/allscores/"
# 365Scores is sent its own zone name. Some Linux time zone data (Ubuntu and Debian without the
# tzdata-legacy package) no longer has that old name, so the day is computed with the new one.
ZONE_ALIASES: Final = {"Asia/Calcutta": "Asia/Kolkata"}
# Most lines printed per list and league; the rest are counted.
MAX_LINES: Final = 40
MAX_WINDOW_LINES: Final = 5


@dataclass(frozen=True, slots=True)
class LinkOptions:
    """The parsed command line."""

    source: str
    leagues: tuple[str, ...]
    dry_run: bool
    from_samples: bool

    @property
    def mode(self) -> LoadMode:
        return LoadMode.DRY_RUN if self.dry_run else LoadMode.WRITE


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description=(
            "Link the games of one day of another source to the matches in the database in "
            "DATABASE_URL (one request per league)."
        ),
    )
    parser.add_argument(
        "--source",
        choices=SOURCE_CHOICES,
        default=LINK_SOURCE.value,
        help=f"source to link (only {LINK_SOURCE.value} in this build)",
    )
    parser.add_argument(
        "--league",
        action="append",
        choices=LEAGUE_KEYS,
        metavar="KEY",
        help=f"league to link, repeatable (default: all of {', '.join(LEAGUE_KEYS)})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="fetch, read and decide: print the plan, write nothing",
    )
    parser.add_argument(
        "--from-samples",
        action="store_true",
        help="no network: replay the saved real day lists from tests/fixtures/scores365",
    )
    return parser


def parse_options(argv: Sequence[str] | None = None) -> LinkOptions:
    """Parse the command line. A wrong option ends the process with exit code 2 (argparse)."""
    args = build_parser().parse_args(argv)
    chosen: list[str] = args.league if args.league else list(LEAGUE_KEYS)
    leagues = tuple(dict.fromkeys(chosen))
    return LinkOptions(args.source, leagues, bool(args.dry_run), bool(args.from_samples))


# ---- the source side ---------------------------------------------------------------------------


class SampleDayLists:
    """The 365Scores fixtures adapter on saved day lists: one replayed file per league."""

    def __init__(self, adapters: Mapping[str, Scores365FixturesAdapter]) -> None:
        self._adapters = dict(adapters)

    @property
    def source(self) -> Source:
        return LINK_SOURCE

    async def fetch_fixtures(
        self, league_key: str | None = None, day: date | str | None = None
    ) -> ParseResult[FixtureRecord]:
        adapter = self._adapters[league_key or ""]
        return await adapter.fetch_fixtures(league_key, day)


def _day_of_url(url: str) -> date | None:
    """The day of a day list URL (`startDate=dd/mm/yyyy`), or None for any other URL."""
    parts = urlsplit(url)
    values = parse_qs(parts.query).get("startDate", [])
    if parts.path != DAY_LIST_PATH or len(values) != 1:
        return None
    try:
        day, month, year = (int(piece) for piece in values[0].split("/"))
        return date(year, month, day)
    except ValueError:
        return None


def _saved_day_lists(samples_dir: Path) -> list[tuple[str, date]]:
    """(file name, day) of every saved 365Scores day list, newest first."""
    folder = samples_dir / Source.SCORES365.value
    notes = folder / NOTES_FILE_NAME
    if not folder.is_dir() or not notes.is_file():
        raise CommandError(
            f"--from-samples: the 365Scores samples folder or its {NOTES_FILE_NAME} was not found "
            f"under {samples_dir.name!r}. Run the command from the project folder."
        )
    urls = _notes_urls(notes)
    samples = sorted(
        list_samples(samples_dir, Source.SCORES365),
        key=lambda sample: (sample.taken_at, sample.sequence or 0),
        reverse=True,
    )
    found: list[tuple[str, date]] = []
    for sample in samples:
        day = _day_of_url(urls.get(sample.name, ""))
        if day is not None and sample.extension == "json":
            found.append((sample.name, day))
    if not found:
        raise CommandError(
            f"--from-samples: no saved 365Scores day list is listed in {NOTES_FILE_NAME}."
        )
    return found


def _sample_adapter(samples_dir: Path, name: str) -> tuple[Scores365FixturesAdapter, ReplayFetcher]:
    replay = ReplayFetcher(samples_dir, Source.SCORES365, ReplaySelection(file_name=name))
    return Scores365FixturesAdapter(replay), replay


async def build_samples_access(
    samples_dir: Path, league_keys: Sequence[str]
) -> tuple[StaticFixturesAccess, dict[str, date]]:
    """The saved day lists as a source side, and the day of each league. Reads files only."""
    lists = _saved_day_lists(samples_dir)
    adapters: dict[str, Scores365FixturesAdapter] = {}
    days: dict[str, date] = {}
    closers = []
    for key in league_keys:
        chosen = lists[0]
        for name, day in lists:
            adapter, replay = _sample_adapter(samples_dir, name)
            parsed = await adapter.fetch_fixtures(key, day)
            await replay.aclose()
            if parsed.records:
                chosen = (name, day)
                break
        adapters[key], replay = _sample_adapter(samples_dir, chosen[0])
        days[key] = chosen[1]
        closers.append(replay.aclose)
    return StaticFixturesAccess(SampleDayLists(adapters), *closers), days


class LazySampleDayLists:
    """The same sample wiring for the link job (A18b), built at the first request.

    `build_samples_access` is async and the service builds its source side without an event loop
    step. The samples folder is checked at once, so a missing one stops the start. Reads files only.
    """

    def __init__(self, samples_dir: Path, league_keys: Sequence[str] = LEAGUE_KEYS) -> None:
        _saved_day_lists(samples_dir)
        self._samples_dir = samples_dir
        self._league_keys = tuple(league_keys)
        self._access: StaticFixturesAccess | None = None

    @property
    def source(self) -> Source:
        return LINK_SOURCE

    async def fetch_fixtures(
        self, league_key: str | None = None, day: date | str | None = None
    ) -> ParseResult[FixtureRecord]:
        if self._access is None:
            self._access, _ = await build_samples_access(self._samples_dir, self._league_keys)
        adapter = cast(DayFixturesProvider, self._access.fixtures(LINK_SOURCE))
        return await adapter.fetch_fixtures(league_key, day)

    async def aclose(self) -> None:
        if self._access is not None:
            await self._access.aclose()


def build_live_access(settings: Settings) -> FixturesAccess:
    """The real source side: the registry's `ResilientFetcher`s, one attempt for 365Scores.

    Building connects to nothing. Imported here so `--from-samples` never loads the HTTP client.
    """
    from fanfeed.sources.default_adapters import build_registry
    from fanfeed.sources.fetch.config import FetchConfig
    from fanfeed.sources.fetch.curl_fetcher import CurlFetcher

    config = FetchConfig.from_settings(settings)
    inner = {source: CurlFetcher(source, config) for source in Source}
    return build_registry(settings.model_copy(update={"scores365_max_attempts": 1}), inner)


def today_at_source(now: datetime) -> date:
    """The day it is now in the configured 365Scores time zone."""
    name = SCORES365_REQUEST_CONFIG.timezone_name
    for key in (name, ZONE_ALIASES.get(name, name)):
        with suppress(ZoneInfoNotFoundError):
            return now.astimezone(ZoneInfo(key)).date()
    raise CommandError(
        f"the time zone {name!r} is not known on this computer (the time zone data is missing)"
    )


# ---- the report --------------------------------------------------------------------------------


def _teams(note: GameNote) -> str:
    return f"{note.home_team} v {note.away_team}"


def _capped(lines: list[str], limit: int = MAX_LINES) -> list[str]:
    if len(lines) <= limit:
        return lines
    return [*lines[:limit], f"    ... and {len(lines) - limit} more"]


def _skip_lines(item: LeagueLinkReport) -> list[str]:
    counts = [f"{code.value}: {item.flag_count(code)}" for code in LinkFlagCode]
    skip_codes = {note.flag.code for note in item.skipped}
    shown = [text for text, code in zip(counts, LinkFlagCode, strict=True) if code in skip_codes]
    lines = [f"  skipped: {len(item.skipped)}" + (f" ({', '.join(shown)})" if shown else "")]
    unknown = [
        f"    unknown team, game {note.game_id}: {', '.join(note.flag.team_names)}"
        for note in item.skipped
        if note.flag.code is LinkFlagCode.UNKNOWN_TEAM
    ]
    lines.extend(_capped(unknown))
    outside = sorted(
        (note for note in item.skipped if note.flag.code is LinkFlagCode.KICKOFF_OUTSIDE_WINDOW),
        key=lambda note: note.flag.minutes or 0,
    )
    if outside:
        lines.append("  smallest kickoff differences outside the window:")
        lines.extend(
            f"    game {note.game_id} | {_teams(note)} | {note.flag.minutes} minutes"
            for note in outside[:MAX_WINDOW_LINES]
        )
    return lines


def _conflict_lines(item: LeagueLinkReport) -> list[str]:
    if not item.conflict_total:
        return []
    lines = [
        f"    game {note.game_id} | {_teams(note)} | {note.flag.code.value}"
        for note in item.conflicts
    ]
    lines.extend(
        f"    game {game_id} | {home} v {away} | already linked in the database"
        for game_id, home, away in item.write_conflicts
    )
    return ["  CONFLICTS (nothing was changed for these, a person must look):", *_capped(lines)]


def _league_lines(item: LeagueLinkReport, day: str, dry_run: bool) -> list[str]:
    if item.failure is not None:
        failure = item.failure
        return [
            f"League {item.league_key} (day {day}): FAILED. Nothing was written for this league.",
            f"  error: [{failure.stage.value}] {failure.error_type}: "
            f"{failure.message[:MAX_ERROR_TEXT]}",
            f"  games read: {item.games_read}",
            f"  elapsed: {item.elapsed_seconds:.1f} s",
        ]
    head = "PLAN (nothing written)" if dry_run else "DONE"
    planned = item.count(LinkAction.LINK)
    linked = 0 if item.written is None else item.written.inserted
    new = f"would link: {planned}" if dry_run else f"linked new: {linked}"
    lines = [
        f"League {item.league_key} (day {day}): {head}",
        f"  games read: {item.games_read}",
        f"  {new}   already linked (no_change): {item.count(LinkAction.NO_CHANGE)}"
        f"   conflicts: {item.conflict_total}",
    ]
    if item.written is not None and item.written.already_present:
        lines.append(f"  stored by someone else during the run: {item.written.already_present}")
    if dry_run and item.result is not None:
        lines.extend(
            _capped(
                [
                    f"    would link game {d.game_id} -> match {d.match_id}"
                    for d in item.result.decisions
                    if d.action is LinkAction.LINK
                ]
            )
        )
    lines.extend(_skip_lines(item))
    lines.extend(_conflict_lines(item))
    lines.append(f"  elapsed: {item.elapsed_seconds:.1f} s")
    return lines


def format_report(
    result: LinkRunResult,
    options: LinkOptions,
    days: Mapping[str, date],
    settings: MatchLinkSettings,
) -> list[str]:
    """The printed report. Counts, ids, codes, team names, short error texts."""
    mode = "DRY RUN (nothing is written)" if options.dry_run else "WRITE"
    games = "saved samples (no network)" if options.from_samples else "live 365Scores"
    lines = [
        f"FanFeed match linking: {mode}",
        f"Source: {options.source}. Games from: {games}. Leagues: {', '.join(options.leagues)}",
        f"Matches from {settings.link_lookback_days} days back to "
        f"{settings.link_lookahead_days} days ahead; kickoff within "
        f"{settings.link_kickoff_window_minutes} minutes.",
        "",
    ]
    for item in result.leagues:
        day = days[item.league_key].isoformat()
        lines.extend(_league_lines(item, day, options.dry_run))
        lines.append("")
    label = "Database now (nothing was written):" if options.dry_run else "Database after the run:"
    lines.append(label)
    if result.coverage_failure is not None:
        failure = result.coverage_failure
        lines.append(f"  could not be read: {failure.error_type}: {failure.message}")
    lines.extend(
        f"  {row.league_id}: {row.matches} matches, {row.linked} linked to {options.source}"
        for row in result.coverage
    )
    lines.append("")
    lines.append(f"Total elapsed: {result.elapsed_seconds:.1f} s")
    if not result.succeeded:
        lines.append(f"RESULT: FAILED (leagues that failed: {', '.join(result.failed_leagues)})")
        if result.conflict_total:
            lines.append(f"There are also {result.conflict_total} conflicts, listed above.")
    elif result.conflict_total:
        lines.append(f"RESULT: OK, WITH {result.conflict_total} CONFLICTS (listed above)")
    else:
        lines.append("RESULT: OK (every requested league succeeded)")
    return lines


# ---- the run -----------------------------------------------------------------------------------


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class LinkWiring:
    """Everything outside the command that a test may replace. The defaults are the real ones."""

    database_factory: Callable[[Settings], OpenableDatabase] = Database
    live_access_factory: Callable[[Settings], FixturesAccess] = build_live_access
    samples_dir: Path = DEFAULT_SAMPLES_DIR
    hooks: LinkHooks = REAL_LINK_HOOKS
    timer: Callable[[], float] = time.monotonic
    now: Callable[[], datetime] = _utc_now


async def _execute(
    options: LinkOptions, settings: Settings, link: MatchLinkSettings, wiring: LinkWiring
) -> tuple[LinkRunResult, dict[str, date]]:
    """Build the source side and the pool, then run. `link_fixtures` closes both afterwards."""
    now = wiring.now()
    access: FixturesAccess
    if options.from_samples:
        access, days = await build_samples_access(wiring.samples_dir, options.leagues)
    else:
        days = dict.fromkeys(options.leagues, today_at_source(now))
        access = wiring.live_access_factory(settings)
    database: OpenableDatabase | None = None
    try:
        database = wiring.database_factory(settings)
        await database.open()
    except BaseException:
        with suppress(Exception):
            await access.aclose()
        if database is not None:
            with suppress(Exception):
                await database.close()
        raise
    result = await link_fixtures(
        options.leagues,
        database,
        access,
        days=days,
        mode=options.mode,
        now=now,
        settings=link,
        timer=wiring.timer,
        hooks=wiring.hooks,
    )
    return result, days


def main(
    argv: Sequence[str] | None = None,
    environ: Mapping[str, str] | None = None,
    out: Callable[[str], None] | None = None,
    err: Callable[[str], None] | None = None,
    wiring: LinkWiring | None = None,
) -> int:
    """The command. Returns the exit code. See the module text."""
    options = parse_options(argv)  # exits with code 2 on a wrong option
    wiring = wiring if wiring is not None else LinkWiring()
    write_out = out if out is not None else print
    write_err = err if err is not None else _print_error
    secrets: list[str] = []

    def say(line: str, target: Callable[[str], None] = write_out) -> None:
        target(redact(ascii_text(line), secrets))

    try:
        settings = load_settings(environ)
        link = load_match_link_settings(environ)
    except SettingsError as exc:
        say(f"link_fixtures: {exc}", write_err)
        return EXIT_USAGE
    if settings.database_url is None:
        say("link_fixtures: DATABASE_URL is not set. Set it in this window first.", write_err)
        return EXIT_USAGE
    secrets.extend(secret_parts(settings.database_url.get_secret_value()))
    try:
        result, days = asyncio.run(
            _execute(options, settings, link, wiring), loop_factory=asyncio.SelectorEventLoop
        )
    except CommandError as exc:
        say(f"link_fixtures: {exc}", write_err)
        return EXIT_USAGE
    except KeyboardInterrupt:
        say("link_fixtures: interrupted.", write_err)
        return EXIT_INTERRUPTED
    except Exception as exc:  # no traceback: it could carry a driver text
        text = redact(str(exc), secrets)[:MAX_ERROR_TEXT]
        say(f"link_fixtures: stopped by an error. {type(exc).__name__}: {text}", write_err)
        return EXIT_FAILED
    for line in format_report(result, options, days, link):
        say(line)
    return EXIT_OK if result.succeeded else EXIT_FAILED
