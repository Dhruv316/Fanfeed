"""The command `python -m fanfeed.pipeline.load_fixtures` (A08b part 3): the owner's way to load.

    uv run python -m fanfeed.pipeline.load_fixtures [--league KEY]... [--dry-run] [--from-samples]

It only joins what exists: it reads DATABASE_URL, builds the pool and the source side, calls
`load_fixtures` (A08b part 2) once, prints a short plain report and turns the result into an exit
code. It contains no fixtures logic.

OPTIONS
- `--league KEY` (repeatable; default both configured leagues; an unknown key is a usage error
  that lists the configured keys).
- `--dry-run`: fetch, normalize and database READS; prints what would be inserted, updated or
  held; writes nothing.
- `--from-samples`: no network. The saved real Flashscore pages in tests/fixtures/flashscore are
  replayed through `ReplayFetcher`, so the database behavior can be proved without a live fetch.
  The page of a league is the newest saved fixtures page whose URL in `_notes.md` is that
  league's fixtures URL. A missing folder, notes file or page is a clear error before anything
  else happens. Samples are only read.

EXIT CODES. 0: every requested league succeeded (held items are reported, not a failure).
1: a league failed, or the run stopped on an unexpected error. 2: wrong usage, wrong settings, a
missing DATABASE_URL or missing samples (nothing was fetched or written).

SECRETS. DATABASE_URL is read from the environment only, never printed, and every line that is
printed goes through `redact` with the pieces of the URL, so even an unexpected error text cannot
show it. No traceback is printed (a traceback can carry a driver message); the error class name
and a short redacted text are.

LIVE FETCH. One request per league: for this command the Flashscore attempts setting is set to 1
(a copy of the settings; nothing is saved), so the retry layer of the `ResilientFetcher` makes no
second attempt. The A06a rate limit and cool-down still apply. The command never loops or retries:
if the fetch fails or is blocked, run it again later or use `--from-samples`.

OUTPUT is plain ASCII (accents are dropped), so it prints the same in Windows cmd.

Importing this module does nothing: no environment read, no network, no output.
"""

import argparse
import asyncio
import sys
import time
import unicodedata
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol
from urllib.parse import parse_qs, urlsplit

from fanfeed.config.settings import Settings, SettingsError, load_settings
from fanfeed.db.pool import Database
from fanfeed.db.repositories import Connection, LeagueSummary
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import FanFeedError
from fanfeed.pipeline.load_fixtures import (
    FixturesAccess,
    LeagueLoadReport,
    LeagueStatus,
    LoadHooks,
    LoadMode,
    LoadResult,
    StaticFixturesAccess,
    load_fixtures,
)
from fanfeed.pipeline.save_fixtures import HeldEntry, HoldReason
from fanfeed.shared.redact import redact, secret_parts
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.config import FLASHSCORE_FIXTURES_CONFIG, build_fixtures_url
from fanfeed.sources.flashscore.events_adapter import FlashscoreEventsAdapter
from fanfeed.sources.flashscore.incidents_config import build_incidents_url
from fanfeed.sources.flashscore.lineups_adapter import FlashscoreLineupsAdapter
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.sample_listing import list_samples

PROG = "python -m fanfeed.pipeline.load_fixtures"
EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_INTERRUPTED = 130
LEAGUE_KEYS = tuple(league.league_key for league in FLASHSCORE_FIXTURES_CONFIG.leagues)
# The project root is three folders above this file (src/fanfeed/pipeline/<file>).
DEFAULT_SAMPLES_DIR = Path(__file__).resolve().parents[3] / "tests" / "fixtures"
NOTES_FILE_NAME = "_notes.md"
# The two lineup samples of the dev switch (A14b step 2).
OFFICIAL_LINEUPS_SAMPLE = "lineups_not_started_20261220-153544.json"
PREDICTED_LINEUPS_SAMPLE = "lineups_lineup_unpublished_20261219-151852.json"
# The predicted sample has NO entry in `_notes.md`. This id is the one of its match page (the
# `mid` of the companion page sample), recorded in docs/BUILD_LOG.md, A13a.
PREDICTED_LINEUPS_EVENT_ID = "OK3mBwWi"
# Most held items printed per league; the rest are counted. Keeps the output pasteable.
MAX_HELD_LINES = 40
MAX_ERROR_TEXT = 300


class CommandError(FanFeedError):
    """A problem the owner can fix (a missing samples folder, for example). Exit code 2."""


@dataclass(frozen=True, slots=True)
class CommandOptions:
    """The parsed command line."""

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
            "Load the fixtures of the configured leagues into the database in DATABASE_URL "
            "(one run, one request per league)."
        ),
    )
    parser.add_argument(
        "--league",
        action="append",
        choices=LEAGUE_KEYS,
        metavar="KEY",
        help=f"league to load, repeatable (default: all of {', '.join(LEAGUE_KEYS)})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="fetch and plan only: print what would be inserted, updated or held, write nothing",
    )
    parser.add_argument(
        "--from-samples",
        action="store_true",
        help="no network: replay the saved real Flashscore pages from tests/fixtures/flashscore",
    )
    return parser


def parse_options(argv: Sequence[str] | None = None) -> CommandOptions:
    """Parse the command line. A wrong option ends the process with exit code 2 (argparse)."""
    args = build_parser().parse_args(argv)
    chosen: list[str] = args.league if args.league else list(LEAGUE_KEYS)
    leagues = tuple(dict.fromkeys(chosen))  # a key given twice runs once, in the order given
    return CommandOptions(leagues, bool(args.dry_run), bool(args.from_samples))


# ---- the source side ---------------------------------------------------------------------------


def _notes_urls(notes: Path) -> dict[str, str]:
    """File name -> URL, read from the `## <file>` and `- URL: <url>` lines of `_notes.md`."""
    urls: dict[str, str] = {}
    current: str | None = None
    for line in notes.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
        elif line.startswith("- URL:") and current is not None and current not in urls:
            urls[current] = line[len("- URL:") :].strip()
    return urls


def build_samples_access(samples_dir: Path, league_keys: Sequence[str]) -> StaticFixturesAccess:
    """The saved real pages as a source side. Reads files only; the network is never used."""
    folder = samples_dir / Source.FLASHSCORE.value
    if not folder.is_dir():
        raise CommandError(
            f"--from-samples: the samples folder {folder.name!r} was not found under "
            f"{samples_dir.name!r}. Run the command from the project folder."
        )
    notes = folder / NOTES_FILE_NAME
    if not notes.is_file():
        raise CommandError(
            f"--from-samples: {NOTES_FILE_NAME} is missing in the Flashscore samples folder, so "
            "the page of each league cannot be told apart."
        )
    urls = _notes_urls(notes)
    pages = list_samples(samples_dir, Source.FLASHSCORE, what="fixtures")
    routes: dict[str, ReplaySelection] = {}
    for key in league_keys:
        wanted = build_fixtures_url(key)
        matching = [sample for sample in pages if urls.get(sample.name) == wanted]
        if not matching:
            raise CommandError(
                f"--from-samples: no saved Flashscore fixtures page for the league {key!r} "
                f"(its URL is not in {NOTES_FILE_NAME}). Nothing was loaded."
            )
        routes[wanted] = ReplaySelection(file_name=matching[-1].name)  # newest
    replay = ReplayFetcher(samples_dir, Source.FLASHSCORE, routes=routes)
    return StaticFixturesAccess(FlashscoreFixturesAdapter(replay), replay.aclose)


def build_samples_events(
    samples_dir: Path,
) -> tuple[FlashscoreEventsAdapter, Callable[[], Awaitable[None]]]:
    """The events adapter on the saved real samples (the dev switch, A14d step 3).

    A sample is served ONLY for the event id it belongs to: its request URL is the one in
    `_notes.md` (the `- URL:` line under its file name), and it is used only when that URL is
    exactly the incidents URL our code builds for the event id in it. Any other event id gets the
    typed empty-result error, so a local rehearsal never attaches the events of a sample to
    another match. The newest sample of a URL wins. Reads files only; no network.
    """
    folder = samples_dir / Source.FLASHSCORE.value
    notes = folder / NOTES_FILE_NAME
    if not folder.is_dir() or not notes.is_file():
        raise CommandError(
            f"FANFEED_SOURCES_FROM_SAMPLES: the Flashscore samples folder or its {NOTES_FILE_NAME} "
            f"was not found under {samples_dir.name!r}. Run from the project folder."
        )
    urls = _notes_urls(notes)
    routes: dict[str, ReplaySelection] = {}
    for sample in list_samples(samples_dir, Source.FLASHSCORE):
        url = urls.get(sample.name)
        if sample.extension != "json" or url is None:
            continue
        found = parse_qs(urlsplit(url).query).get("eventId", [])
        if len(found) == 1 and url == build_incidents_url(found[0]):
            routes[url] = ReplaySelection(file_name=sample.name)  # the newest comes last
    if not routes:
        raise CommandError(
            "FANFEED_SOURCES_FROM_SAMPLES: no saved Flashscore events sample (the incidents "
            f"request) is listed in {NOTES_FILE_NAME}."
        )
    replay = ReplayFetcher(
        samples_dir,
        Source.FLASHSCORE,
        routes=routes,
        on_exhausted="repeat_last",
        unrouted="empty_result",
    )
    return FlashscoreEventsAdapter(replay), replay.aclose


def build_samples_lineups(
    samples_dir: Path,
) -> tuple[FlashscoreLineupsAdapter, Callable[[], Awaitable[None]]]:
    """The lineups adapter on two saved real samples (the dev switch, A14b step 2).

    The official sample is served ONLY for the event id in its own request URL (`_notes.md`),
    the predicted sample ONLY for `PREDICTED_LINEUPS_EVENT_ID`. Any other event id gets the typed
    empty-result error, so a local rehearsal never attaches a sample lineup to another match.
    The adapter asks one URL per event id, so routing by URL is routing by event id. This replay
    fetcher is separate from the events one. Reads files only; no network.
    """
    folder = samples_dir / Source.FLASHSCORE.value
    notes = folder / NOTES_FILE_NAME
    names = (OFFICIAL_LINEUPS_SAMPLE, PREDICTED_LINEUPS_SAMPLE)
    if not notes.is_file() or not all((folder / name).is_file() for name in names):
        raise CommandError(
            "FANFEED_SOURCES_FROM_SAMPLES: the two Flashscore lineup samples or "
            f"{NOTES_FILE_NAME} were not found under {samples_dir.name!r}. "
            "Run from the project folder."
        )
    url = _notes_urls(notes).get(OFFICIAL_LINEUPS_SAMPLE, "")
    found = parse_qs(urlsplit(url).query).get("eventId", [])
    if len(found) != 1 or url != build_incidents_url(found[0]):
        raise CommandError(
            f"FANFEED_SOURCES_FROM_SAMPLES: {NOTES_FILE_NAME} has no usable request URL for "
            f"{OFFICIAL_LINEUPS_SAMPLE}."
        )
    routes = {
        url: ReplaySelection(file_name=OFFICIAL_LINEUPS_SAMPLE),
        build_incidents_url(PREDICTED_LINEUPS_EVENT_ID): ReplaySelection(
            file_name=PREDICTED_LINEUPS_SAMPLE
        ),
    }
    replay = ReplayFetcher(samples_dir, Source.FLASHSCORE, routes=routes, unrouted="empty_result")
    return FlashscoreLineupsAdapter(replay), replay.aclose


def build_live_access(settings: Settings) -> FixturesAccess:
    """The real source side: one `CurlFetcher` per source inside the registry's resilient ones.

    The Flashscore attempts are set to 1 on a COPY of the settings (one request per league).
    Building connects to nothing. Imported here so `--from-samples` never loads the HTTP client.
    """
    from fanfeed.sources.default_adapters import build_registry
    from fanfeed.sources.fetch.config import FetchConfig
    from fanfeed.sources.fetch.curl_fetcher import CurlFetcher

    config = FetchConfig.from_settings(settings)
    inner = {source: CurlFetcher(source, config) for source in Source}
    return build_registry(settings.model_copy(update={"flashscore_max_attempts": 1}), inner)


# ---- the report --------------------------------------------------------------------------------


def ascii_text(text: str) -> str:
    """Plain ASCII: accents dropped, anything else non-ASCII or a control character becomes `?`."""
    plain = unicodedata.normalize("NFKD", text)
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    return "".join(char if " " <= char < "\x7f" else "?" for char in plain)


def _kickoff(value: datetime | None) -> str:
    return "none" if value is None else value.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def _held_line(entry: HeldEntry) -> str:
    teams = f"{entry.home_team} v {entry.away_team}"
    if entry.reason is HoldReason.FLAGS:
        why = "flag: " + (", ".join(entry.flag_codes) if entry.flag_codes else "unknown")
    else:
        why = f"reason: {entry.reason.value}"
        why += f" ({entry.detail})" if entry.detail else ""
    return f"    - {entry.source_match_id} | {teams} | {why}"


def _league_lines(item: LeagueLoadReport, dry_run: bool) -> list[str]:
    if item.status is LeagueStatus.FAILED:
        failure = item.failure
        assert failure is not None
        text = failure.message[:MAX_ERROR_TEXT]
        return [
            f"League {item.league_key}: FAILED. Nothing was written for this league.",
            f"  error: [{failure.stage.value}] {failure.error_type}: {text}",
            f"  elapsed: {item.elapsed_seconds:.1f} s",
        ]
    report = item.report
    assert report is not None
    head = "PLAN (nothing written)" if dry_run else "SAVED"
    verbs = ("would insert", "would update") if dry_run else ("inserted", "updated")
    mappings = "mappings would be added" if dry_run else "mappings added"
    lines = [
        f"League {item.league_key}: {head}",
        f"  {verbs[0]}: {report.inserted}   {verbs[1]}: {report.updated}"
        f"   unchanged: {report.unchanged}",
        f"  {mappings}: {report.mappings_added}   held: {len(report.held)}"
        f"   warnings: {report.warning_flags}",
    ]
    if report.held:
        lines.append("  held items (source match id | teams | why):")
        lines.extend(_held_line(entry) for entry in report.held[:MAX_HELD_LINES])
        if len(report.held) > MAX_HELD_LINES:
            lines.append(f"    ... and {len(report.held) - MAX_HELD_LINES} more held items")
    lines.append(f"  elapsed: {item.elapsed_seconds:.1f} s")
    return lines


def _summary_lines(result: LoadResult) -> list[str]:
    label = "Database after the run, UTC:"
    if result.mode is LoadMode.DRY_RUN:
        label = "Database now (nothing was written), UTC:"
    if result.summary_failure is not None:
        failure = result.summary_failure
        return [
            label,
            f"  could not be read: [{failure.stage.value}] {failure.error_type}: "
            f"{failure.message[:MAX_ERROR_TEXT]}",
        ]
    lines = [label]
    for summary in result.summaries:
        lines.append(_summary_line(summary))
    return lines


def _summary_line(summary: LeagueSummary) -> str:
    return (
        f"  {summary.league_id}: {summary.matches} matches, "
        f"earliest kickoff {_kickoff(summary.earliest_kickoff)}, "
        f"latest kickoff {_kickoff(summary.latest_kickoff)}"
    )


def format_report(result: LoadResult, options: CommandOptions) -> list[str]:
    """The printed report. Counts, ids, flag codes, team names, short error texts: no page text."""
    mode = "DRY RUN (nothing is written)" if options.dry_run else "WRITE"
    pages = "saved samples (no network)" if options.from_samples else "live Flashscore"
    lines = [
        f"FanFeed fixtures load: {mode}",
        f"Pages from: {pages}. Leagues: {', '.join(options.leagues)}",
        "",
    ]
    for item in result.leagues:
        lines.extend(_league_lines(item, options.dry_run))
        lines.append("")
    lines.extend(_summary_lines(result))
    lines.append("")
    lines.append(f"Held items in total: {result.held_total}")
    lines.append(f"Total elapsed: {result.elapsed_seconds:.1f} s")
    if result.succeeded:
        lines.append("RESULT: OK (every requested league succeeded)")
    else:
        lines.append(f"RESULT: FAILED (leagues that failed: {', '.join(result.failed_leagues)})")
    return lines


# ---- the run -----------------------------------------------------------------------------------


class OpenableDatabase(Protocol):
    """The real `Database` fits: it is opened here and closed by `load_fixtures`."""

    async def open(self) -> None: ...

    def connection(self) -> AbstractAsyncContextManager[Connection]: ...

    async def close(self) -> None: ...


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class Wiring:
    """Everything outside the command that a test may replace. The defaults are the real ones."""

    database_factory: Callable[[Settings], OpenableDatabase] = Database
    live_access_factory: Callable[[Settings], FixturesAccess] = build_live_access
    samples_dir: Path = DEFAULT_SAMPLES_DIR
    hooks: LoadHooks = LoadHooks()
    timer: Callable[[], float] = time.monotonic
    now: Callable[[], datetime] = _utc_now


async def _execute(options: CommandOptions, settings: Settings, wiring: Wiring) -> LoadResult:
    """Build the source side and the pool, then run. `load_fixtures` closes both afterwards."""
    access: FixturesAccess
    if options.from_samples:
        access = build_samples_access(wiring.samples_dir, options.leagues)
    else:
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
    return await load_fixtures(
        options.leagues,
        database,
        access,
        mode=options.mode,
        timer=wiring.timer,
        now=wiring.now,
        hooks=wiring.hooks,
    )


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
        say(f"load_fixtures: {exc}", write_err)
        return EXIT_USAGE
    if settings.database_url is None:
        say("load_fixtures: DATABASE_URL is not set. Set it in this window first.", write_err)
        return EXIT_USAGE
    secrets.extend(secret_parts(settings.database_url.get_secret_value()))
    try:
        result = asyncio.run(
            _execute(options, settings, wiring), loop_factory=asyncio.SelectorEventLoop
        )
    except CommandError as exc:
        say(f"load_fixtures: {exc}", write_err)
        return EXIT_USAGE
    except KeyboardInterrupt:
        say("load_fixtures: interrupted.", write_err)
        return EXIT_INTERRUPTED
    except Exception as exc:  # no traceback: it could carry a driver text (see module text)
        text = redact(str(exc), secrets)[:MAX_ERROR_TEXT]
        say(f"load_fixtures: stopped by an error. {type(exc).__name__}: {text}", write_err)
        return EXIT_FAILED
    for line in format_report(result, options):
        say(line)
    return EXIT_OK if result.succeeded else EXIT_FAILED


def _print_error(line: str) -> None:
    print(line, file=sys.stderr)
