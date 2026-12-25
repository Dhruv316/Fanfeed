"""The command `python -m fanfeed.scheduler plan` (A09 part 3.2): the READ-ONLY plan.

    uv run python -m fanfeed.scheduler plan [--hours N] [--now ISO]

It only joins what exists: it reads DATABASE_URL, opens the pool, reads the matches with
`list_matches_for_planning` (A09-3.1, ONE SELECT), computes the watch windows with
`plan_watch_windows` (A09-1) and prints plain text. It contains no planning rule of its own.

WHAT IT NEVER DOES. It writes nothing, fetches nothing from any source, runs no job and starts no
loop. This module imports no fetcher, adapter or source code (a test checks the import list and
a child process). The only database call is the one SELECT.

OPTIONS
- `--hours N`: how far ahead to look, instead of the setting (FANFEED_PLANNING_LOOKAHEAD_SECONDS,
  default 48 h). A plain number, 1 to 336 (the limits of the setting itself: 1 hour to 14 days).
  Decimals are allowed (`1.5`). Zero, negative, `nan`, `inf`, exponents and text are rejected.
- `--now ISO`: plan as if this were the current time, for example
  `--now "2026-12-12T14:50:00+00:00"` (a trailing `Z` works too). It must carry a time zone
  (a naive or malformed text is rejected with a clear message); another offset than UTC is
  converted to UTC. Without it the real clock is read ONCE, here at the entry point, and passed
  down: the planners never read a clock.

EXIT CODES. 0: the plan was printed (flags are information, not a failure; no matches is also 0).
1: a database error or another unexpected error. 2: wrong usage (argparse), an invalid option
value, wrong settings or a missing DATABASE_URL (nothing was read). 130: Ctrl+C.

SECRETS. DATABASE_URL is read from the environment only, never printed. Every printed line, the
error lines too, goes through `redact` with the pieces of the URL. No traceback is printed (a
traceback can carry a driver text); the error class name and a short redacted text are.

OUTPUT is plain ASCII (accents dropped, anything else `?`), so it prints the same in Windows cmd
and never fails on an encoding. Table cells have a fixed width; a longer text is cut with `...`.

TEAMS. The read function returns only team ids and the repository has no cheap way to get names
(`get_team` is one query per team). So the table shows the internal team ids, which are the
Flashscore team ids, and no extra query is made. The output says so.

Importing this module does nothing: no environment read, no database, no network, no output.
"""

import argparse
import asyncio
import re
import sys
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final, Protocol

from fanfeed.config.events_poll import EventsPollSettings, load_events_poll_settings
from fanfeed.config.links import LinksSettings, load_links_settings
from fanfeed.config.scheduler import (
    MAX_PLANNING_LOOKAHEAD_SECONDS,
    MIN_PLANNING_LOOKAHEAD_SECONDS,
    PROPOSAL_FIELDS,
    SchedulerSettings,
    load_scheduler_settings,
)
from fanfeed.config.settings import Settings, SettingsError, load_settings
from fanfeed.db.planning_matches import (
    DEFAULT_PLANNING_SLACK,
    PlanningMatch,
    list_matches_for_planning,
    planning_range,
)
from fanfeed.db.pool import Database
from fanfeed.db.repositories import Connection
from fanfeed.scheduler.due_jobs import EventsPhase, events_phase
from fanfeed.scheduler.windows import WatchWindow, plan_watch_windows
from fanfeed.shared.redact import redact, secret_parts

PROG = "python -m fanfeed.scheduler"
EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_INTERRUPTED = 130
MAX_ERROR_TEXT = 300

_HOUR = 3600
MIN_HOURS: Final = MIN_PLANNING_LOOKAHEAD_SECONDS / _HOUR
MAX_HOURS: Final = MAX_PLANNING_LOOKAHEAD_SECONDS / _HOUR
SOON: Final = timedelta(hours=24)  # "opening in the next 24 hours"

# Flag texts (one word each, so a cell never needs a space).
FLAG_STALE = "stale-fixture"
FLAG_UNKNOWN = "unknown-status"
FLAG_PAST_CAP = "past-cap"
FLAG_NO_MAPPING = "no-flashscore-id"

# Fixed cell widths of the table (a longer text is cut with "..."), in the order of the columns:
# kickoff, "home v away", status, window opens, window closes, window state, Flashscore match id.
# The flags column is last and has no fixed width. Cells are separated by `SEPARATOR`.
_W_TEAM = 10
COLUMN_WIDTHS: Final = (16, 2 * _W_TEAM + 3, 11, 19, 19, 8, 8)
SEPARATOR: Final = "  "
_NOT_SECONDS = frozenset({"max_concurrent_jobs", "ratings_poll_jitter_fraction"})
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


@dataclass(frozen=True, slots=True)
class PlanOptions:
    """The parsed command line. `hours` and `now` are None when not given."""

    hours: float | None
    now: datetime | None


# ---- option values -----------------------------------------------------------------------------


def parse_hours(text: str) -> float:
    """`--hours` as a number of hours. Raises `ValueError` with a clear text."""
    shown = text.strip()
    if _NUMBER.fullmatch(shown) is None:
        raise ValueError(f"{text!r} is not a plain positive number of hours (for example 72)")
    hours = float(shown)
    if not MIN_HOURS <= hours <= MAX_HOURS:
        raise ValueError(f"{text!r} is out of range: use {MIN_HOURS:g} to {MAX_HOURS:g} hours")
    return hours


def parse_now(text: str) -> datetime:
    """`--now` as an aware moment in UTC. Raises `ValueError` with a clear text."""
    shown = text.strip()
    try:
        moment = datetime.fromisoformat(shown)
    except ValueError:
        raise ValueError(
            f"{text!r} is not an ISO date and time, for example 2026-12-12T14:50:00+00:00"
        ) from None
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError(f"{text!r} has no time zone: add +00:00 (or Z) for UTC")
    try:
        return moment.astimezone(UTC)
    except (OverflowError, ValueError):
        raise ValueError(f"{text!r} is outside the dates that can be used") from None


def _hours_argument(text: str) -> float:
    try:
        return parse_hours(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def _now_argument(text: str) -> datetime:
    try:
        return parse_now(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="FanFeed scheduler tools. Read only: nothing is written or fetched.",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    plan = commands.add_parser(
        "plan",
        help="print which matches are watched now and when each window opens and closes",
        description=(
            "Read the matches from the database in DATABASE_URL (one SELECT), compute the watch "
            "windows and print them. Writes nothing, fetches nothing, runs no job."
        ),
    )
    plan.add_argument(
        "--hours",
        type=_hours_argument,
        metavar="N",
        help=f"look this many hours ahead instead of the setting ({MIN_HOURS:g} to {MAX_HOURS:g})",
    )
    plan.add_argument(
        "--now",
        type=_now_argument,
        metavar="ISO",
        help='plan as if this were the current time, with a time zone: "2026-12-12T14:50:00+00:00"',
    )
    return parser


def parse_options(argv: Sequence[str] | None = None) -> PlanOptions:
    """Parse the command line. A wrong option ends the process with exit code 2 (argparse)."""
    args = build_parser().parse_args(argv)
    return PlanOptions(hours=args.hours, now=args.now)


# ---- the plan (pure) ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PlanRow:
    """One line of the table: a match, its window and its flags."""

    match: PlanningMatch
    window: WatchWindow
    flags: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PlanSummary:
    """The counts under the table."""

    matches: int
    open_now: int
    opening_soon: int
    stale: int
    unknown: int
    past_cap: int
    no_mapping: int


def build_rows(
    planning: Sequence[PlanningMatch], settings: SchedulerSettings, *, now: datetime
) -> list[PlanRow]:
    """One row per match, in the order given. Pure: `now` is a parameter."""
    windows = plan_watch_windows([item.match for item in planning], settings, now=now)
    rows: list[PlanRow] = []
    for item, window in zip(planning, windows, strict=True):
        flags: list[str] = []
        if window.stale_fixture:
            flags.append(FLAG_STALE)
        if window.unknown_status:
            flags.append(FLAG_UNKNOWN)
        if window.past_cap:
            flags.append(FLAG_PAST_CAP)
        if item.flashscore_match_id is None:
            flags.append(FLAG_NO_MAPPING)
        rows.append(PlanRow(item, window, tuple(flags)))
    return rows


def summarize(rows: Sequence[PlanRow], *, now: datetime) -> PlanSummary:
    """Windows open now, windows opening within the next 24 hours (not yet open), flag counts."""
    soon_end = now + SOON
    opening_soon = 0
    for row in rows:
        opens_at = row.window.opens_at
        if not row.window.is_open and opens_at is not None and now < opens_at <= soon_end:
            opening_soon += 1
    return PlanSummary(
        matches=len(rows),
        open_now=sum(1 for row in rows if row.window.is_open),
        opening_soon=opening_soon,
        stale=sum(1 for row in rows if FLAG_STALE in row.flags),
        unknown=sum(1 for row in rows if FLAG_UNKNOWN in row.flags),
        past_cap=sum(1 for row in rows if FLAG_PAST_CAP in row.flags),
        no_mapping=sum(1 for row in rows if FLAG_NO_MAPPING in row.flags),
    )


# ---- the text ----------------------------------------------------------------------------------


def ascii_text(text: str) -> str:
    """Plain ASCII: accents dropped, anything else non-ASCII or a control character becomes `?`.

    The same rule as the load command (`load_fixtures_command.ascii_text`). It is repeated here
    on purpose: importing that module would load the whole source side into a read-only command.
    """
    plain = unicodedata.normalize("NFKD", text)
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    return "".join(char if " " <= char < "\x7f" else "?" for char in plain)


def _cell(text: str, width: int) -> str:
    """ASCII text cut to `width` (with `...`) and padded with spaces to exactly `width`."""
    plain = ascii_text(text)
    if len(plain) > width:
        plain = plain[: width - 3] + "..." if width > 3 else plain[:width]
    return plain.ljust(width)


def _moment(value: datetime | None, *, seconds: bool = True) -> str:
    if value is None:
        return "-"
    pattern = "%Y-%m-%d %H:%M:%S" if seconds else "%Y-%m-%d %H:%M"
    return value.astimezone(UTC).strftime(pattern)


def _human(seconds: float) -> str:
    if seconds >= _HOUR and seconds % _HOUR == 0:
        return f"{seconds / _HOUR:g} h"
    if seconds >= 60 and seconds % 60 == 0:
        return f"{seconds / 60:g} min"
    return f"{seconds:g} s"


def _setting_line(name: str, value: str, *, proposal: bool, note: str = "") -> str:
    mark = "  [PROPOSAL]" if proposal else ""
    return f"  {name} = {value}{mark}{note}"


def settings_lines(settings: SchedulerSettings, *, hours_override: float | None) -> list[str]:
    """The settings in force. A PROPOSAL value (not decided by the owner) is marked."""
    lines: list[str] = []
    for name in SchedulerSettings.model_fields:
        value = getattr(settings, name)
        shown = str(value) if isinstance(value, int) else f"{float(value):.10g}"
        if name not in _NOT_SECONDS:
            readable = _human(float(value))
            shown = f"{shown} s" if readable == f"{shown} s" else f"{shown} s ({readable})"
        note = ""
        if name == "planning_lookahead_seconds" and hours_override is not None:
            note = f"  <- from --hours {hours_override:g}"
        lines.append(_setting_line(name, shown, proposal=name in PROPOSAL_FIELDS, note=note))
    slack = DEFAULT_PLANNING_SLACK.total_seconds()
    lines.append(_setting_line("planning slack (fixed in the read)", _human(slack), proposal=True))
    return lines


def _interval_lines(settings: SchedulerSettings) -> list[str]:
    live_low = settings.live_poll_base_seconds
    live_high = live_low + settings.live_poll_jitter_seconds
    live = f"{live_low:g} to {live_high:g} s" if live_high > live_low else f"{live_low:g} s"
    rate = settings.ratings_poll_interval_seconds
    spread = settings.ratings_poll_jitter_fraction
    rate_low, rate_high = rate * (1 - spread), rate * (1 + spread)
    rating = f"{rate_low:g} to {rate_high:g} s" if rate_high > rate_low else f"{rate:g} s"
    fixtures = settings.fixtures_refresh_interval_seconds
    return [
        f"  live poll: every {live} per open window",
        f"  ratings poll: every {rating} (about {_human(rate)}) per open window",
        f"  fixtures refresh: every {_human(fixtures)} ({fixtures:g} s), one job in total"
        "  [PROPOSAL]",
        f"  jobs running at once (limit): {settings.max_concurrent_jobs}  [PROPOSAL]",
    ]


def events_lines(
    rows: Sequence[PlanRow], settings: SchedulerSettings, events: EventsPollSettings
) -> list[str]:
    """The events poll (A14d step 3): its intervals and whether it is due at the plan time.

    Pure. It uses the planner's own `events_phase` on the windows of the matches that have a
    Flashscore id, so the plan and the scheduler agree. Nothing runs.
    """
    if not events.events_enabled:
        return ["  events poll: off (FANFEED_EVENTS_ENABLED is false)"]
    live_low = settings.live_poll_base_seconds
    live_high = live_low + settings.live_poll_jitter_seconds
    live = f"{live_low:g} to {live_high:g} s" if live_high > live_low else f"{live_low:g} s"
    finished = events.events_finished_interval_seconds
    mapped = {row.match.match.id for row in rows if row.match.flashscore_match_id is not None}
    phase = events_phase([row.window for row in rows], mapped)
    if phase is EventsPhase.LIVE:
        now_text = f"DUE now, live phase (every {live})"
    elif phase is EventsPhase.FINISHED:
        now_text = f"DUE now, finished phase (every {finished:g} s)"
    else:
        now_text = "not due now (no live or just finished match with a Flashscore id)"
    return [
        f"  events poll: every {live} while a mapped match is live, every {finished:g} s while "
        "only just finished ones remain  [PROPOSAL]",
        f"  events poll at the plan time: {now_text}",
    ]


def links_lines(links: LinksSettings) -> list[str]:
    """The link job (A18b). A standing job: match windows do not matter. Pure."""
    if not links.links_enabled:
        return ["  links_refresh job: off (FANFEED_LINKS_ENABLED is false)"]
    return [
        f"  links_refresh job: first run {_human(links.links_start_delay_seconds)} after the "
        f"scheduler starts, then every {_human(links.links_interval_seconds)} plus up to "
        f"{links.links_jitter_fraction:.0%}, not tied to match windows  [PROPOSAL]",
    ]


def _table_header() -> str:
    titles = (
        "kickoff (UTC)",
        "home v away (team ids)",
        "status",
        "window opens (UTC)",
        "window closes (UTC)",
        "window",
        "fs match",
    )
    cells = [_cell(title, width) for title, width in zip(titles, COLUMN_WIDTHS, strict=True)]
    return SEPARATOR.join([*cells, "flags"])


def _table_line(row: PlanRow) -> str:
    match = row.match.match
    window = row.window
    teams = f"{_cell(match.home_team_id, _W_TEAM)} v {_cell(match.away_team_id, _W_TEAM)}"
    source_id = row.match.flashscore_match_id
    texts = (
        _moment(window.kickoff, seconds=False),
        teams,
        window.status,
        _moment(window.opens_at),
        _moment(window.closes_at),
        "open now" if window.is_open else "closed",
        "-" if source_id is None else source_id,
    )
    cells = [_cell(text, width) for text, width in zip(texts, COLUMN_WIDTHS, strict=True)]
    return SEPARATOR.join([*cells, ",".join(row.flags) if row.flags else "-"]).rstrip()


def format_plan(
    rows: Sequence[PlanRow],
    settings: SchedulerSettings,
    *,
    now: datetime,
    now_from_option: bool,
    range_start: datetime,
    range_end: datetime,
    hours_override: float | None,
    events: EventsPollSettings | None = None,
    links: LinksSettings | None = None,
) -> list[str]:
    """The whole printed plan. Pure."""
    origin = "from --now" if now_from_option else "real clock, read once"
    lines = [
        "FanFeed scheduler plan (READ ONLY: nothing is written, nothing is fetched, no job runs)",
        f"Plan time: {_moment(now)} UTC ({origin})",
        "Matches read: kickoff from "
        f"{_moment(range_start)} to {_moment(range_end)} UTC, plus every live or half-time match",
        "",
        "Settings in force ([PROPOSAL] = proposed, not decided by the owner):",
        *settings_lines(settings, hours_override=hours_override),
        "",
    ]
    if rows:
        lines.append(f"Matches ({len(rows)}). Teams are shown as team ids: no names are read.")
        lines.append(_table_header())
        lines.extend(_table_line(row) for row in rows)
    else:
        lines.append("No matches in the planning range.")
    summary = summarize(rows, now=now)
    lines += [
        "",
        f"Summary at {_moment(now)} UTC:",
        f"  matches in the plan: {summary.matches}",
        f"  windows open now: {summary.open_now}",
        f"  windows opening in the next 24 hours: {summary.opening_soon}",
        f"  flags: {FLAG_STALE} {summary.stale}, {FLAG_UNKNOWN} {summary.unknown}, "
        f"{FLAG_PAST_CAP} {summary.past_cap}, {FLAG_NO_MAPPING} {summary.no_mapping}",
        "Job intervals (what the later scheduler would use; nothing runs now):",
        *_interval_lines(settings),
        *([] if events is None else events_lines(rows, settings, events)),
        *([] if links is None else links_lines(links)),
        "RESULT: OK (read only)",
    ]
    return lines


# ---- the run -----------------------------------------------------------------------------------


class OpenableDatabase(Protocol):
    """The real `Database` fits: it is opened and closed here."""

    async def open(self) -> None: ...

    def connection(self) -> AbstractAsyncContextManager[Connection]: ...

    async def close(self) -> None: ...


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class Wiring:
    """Everything outside the command that a test may replace. The defaults are the real ones."""

    database_factory: Callable[[Settings], OpenableDatabase] = Database
    now: Callable[[], datetime] = _utc_now


async def _read_matches(
    database: OpenableDatabase, settings: SchedulerSettings, *, now: datetime
) -> tuple[PlanningMatch, ...]:
    """Open the pool, run the ONE read, and always close the pool again (also on an error)."""
    try:
        await database.open()
        async with database.connection() as conn:
            return await list_matches_for_planning(
                conn,
                now=now,
                hard_cap=timedelta(seconds=settings.match_max_duration_seconds),
                grace=timedelta(seconds=settings.window_grace_seconds),
                lookahead=timedelta(seconds=settings.planning_lookahead_seconds),
            )
    finally:
        with suppress(Exception):  # the first error is the one to show
            await database.close()


def main(
    argv: Sequence[str] | None = None,
    environ: Mapping[str, str] | None = None,
    out: Callable[[str], None] | None = None,
    err: Callable[[str], None] | None = None,
    wiring: Wiring | None = None,
) -> int:
    """The command. Returns the exit code. See the module text."""
    options = parse_options(argv)  # exits with code 2 on a wrong option or value
    wiring = wiring if wiring is not None else Wiring()
    write_out = out if out is not None else print
    write_err = err if err is not None else _print_error
    secrets: list[str] = []

    def say(line: str, target: Callable[[str], None] = write_out) -> None:
        target(redact(ascii_text(line), secrets))

    try:
        settings = load_settings(environ)
    except SettingsError as exc:
        say(f"plan: {exc}", write_err)
        return EXIT_USAGE
    if settings.database_url is None:
        say("plan: DATABASE_URL is not set. Set it in this window first.", write_err)
        return EXIT_USAGE
    secrets.extend(secret_parts(settings.database_url.get_secret_value()))
    try:
        scheduler = load_scheduler_settings(environ)
        events = load_events_poll_settings(environ)
        links = load_links_settings(environ)
    except SettingsError as exc:
        say(f"plan: {exc}", write_err)
        return EXIT_USAGE
    if options.hours is not None:
        override = {"planning_lookahead_seconds": options.hours * _HOUR}
        scheduler = scheduler.model_copy(update=override)
    # The ONE read of the clock, and only when --now was not given. Everything below gets `now`.
    now = options.now if options.now is not None else wiring.now()
    try:
        range_start, range_end = planning_range(
            now,
            hard_cap=timedelta(seconds=scheduler.match_max_duration_seconds),
            grace=timedelta(seconds=scheduler.window_grace_seconds),
            lookahead=timedelta(seconds=scheduler.planning_lookahead_seconds),
        )
    except ValueError as exc:
        say(f"plan: cannot plan for this time: {exc}", write_err)
        return EXIT_USAGE
    try:
        database = wiring.database_factory(settings)
        planning = asyncio.run(
            _read_matches(database, scheduler, now=now), loop_factory=asyncio.SelectorEventLoop
        )
        rows = build_rows(planning, scheduler, now=now)
    except KeyboardInterrupt:
        say("plan: interrupted.", write_err)
        return EXIT_INTERRUPTED
    except Exception as exc:  # no traceback: it could carry a driver text (see module text)
        text = redact(str(exc), secrets)[:MAX_ERROR_TEXT]
        say(f"plan: stopped by an error. {type(exc).__name__}: {text}", write_err)
        return EXIT_FAILED
    lines = format_plan(
        rows,
        scheduler,
        now=now,
        now_from_option=options.now is not None,
        range_start=range_start,
        range_end=range_end,
        hours_override=options.hours,
        events=events,
        links=links,
    )
    for line in lines:
        say(line)
    return EXIT_OK


def _print_error(line: str) -> None:
    print(line, file=sys.stderr)
