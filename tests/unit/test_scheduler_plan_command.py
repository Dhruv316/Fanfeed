"""The read-only plan command `python -m fanfeed.scheduler plan` (A09 part 3.2). Offline.

WHAT IS TESTED. Option parsing and validation; the missing or hidden DATABASE_URL; that no secret
reaches any output; the printed table (open, closed, every flag, long and non-ASCII ids, an empty
result); `--now` and the single clock read; the summary counts; that nothing is written (the fake
connection refuses every statement that is not a SELECT) and that no source code is imported;
exit codes; that the pool is closed on every path; no import-time side effects.
WHAT IS NOT TESTED HERE. Whether PostgreSQL gives the same rows: that is
`tests/integration/test_scheduler_plan_integration.py`.

DATA. Everything is MADE UP (ids start with `made-up-`) except the REAL samples test, which
replays the real Flashscore pages in tests/fixtures/flashscore (read only) through the A07c
adapter and the A08a normalizer into in-memory matches. It skips with a reason when a page is
absent. The fake database below runs the REAL `list_matches_for_planning` over made-up rows.
"""

import ast
import asyncio
import hashlib
import os
import subprocess
import sys
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import TracebackType
from typing import Any, Self, cast

import pytest

from fanfeed.config.scheduler import load_scheduler_settings
from fanfeed.config.settings import Settings
from fanfeed.db.planning_matches import PlanningMatch
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import DatabaseUnavailableError
from fanfeed.domain.models import Match
from fanfeed.matching.alias_matcher import AliasMatcher, AliasRow
from fanfeed.matching.team_seed_reader import load_team_seed
from fanfeed.normalize.fixtures import normalize_fixtures
from fanfeed.scheduler.plan_command import (
    COLUMN_WIDTHS,
    FLAG_NO_MAPPING,
    FLAG_PAST_CAP,
    FLAG_STALE,
    FLAG_UNKNOWN,
    SEPARATOR,
    PlanOptions,
    Wiring,
    build_rows,
    format_plan,
    main,
    parse_hours,
    parse_now,
    parse_options,
)
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY, build_fixtures_url
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from tests.fakes.match_lookup import InMemoryMatchLookup

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
MIGRATIONS = ROOT / "supabase" / "migrations"
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
LEAGUE_IDS = {PREMIER_LEAGUE_KEY: "premier-league", LA_LIGA_KEY: "la-liga"}

SECRET = "MADE-UP-SECRET-MARKER-7d41"
USER = "made_up_user"
HOST = "made-up-host.invalid"
MADE_UP_URL = f"postgresql://{USER}:{SECRET}@{HOST}:5432/made_up_db"
ENVIRON = {"DATABASE_URL": MADE_UP_URL}
NOW = datetime(2026, 12, 12, 14, 50, tzinfo=UTC)
HOUR = timedelta(hours=1)
MINUTE = timedelta(minutes=1)
NOW_TEXT = "2026-12-12T14:50:00+00:00"
TABLE_TITLE = "kickoff (UTC)"
ROW_OFFSET = len(SEPARATOR)


# ---- a fake database that only reads ------------------------------------------------------------


class FakeCursor:
    """Records each statement and refuses everything that is not a SELECT."""

    def __init__(self, owner: "FakeConnection") -> None:
        self._owner = owner

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None

    async def execute(self, query: object, params: object = None) -> None:
        text = str(query)
        self._owner.statements.append(text)
        if not text.lstrip().upper().startswith("SELECT"):
            self._owner.refused.append(text)
            raise AssertionError("a statement that is not a SELECT was sent")
        if self._owner.fail_with is not None:
            raise self._owner.fail_with

    async def fetchall(self) -> list[dict[str, Any]]:
        return list(self._owner.rows)


class FakeConnection:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.statements: list[str] = []
        self.refused: list[str] = []
        self.fail_with: BaseException | None = None

    def cursor(self, *, row_factory: object = None) -> FakeCursor:
        return FakeCursor(self)


class FakeDatabase:
    """The same three calls as `Database`: open, connection, close."""

    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.conn = FakeConnection(rows)
        self.opened = 0
        self.closed = 0
        self.open_error: BaseException | None = None

    async def open(self) -> None:
        self.opened += 1
        if self.open_error is not None:
            raise self.open_error

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[Any]:
        yield self.conn

    async def close(self) -> None:
        self.closed += 1


def made_up_row(
    key: str,
    *,
    kickoff: datetime,
    status: str = "not_started",
    updated_at: datetime | None = None,
    flashscore_match_id: str | None = None,
    home: str | None = None,
    away: str | None = None,
) -> dict[str, Any]:
    """One row as the planning SELECT returns it. Ids are MADE UP."""
    return {
        "id": f"made-up-match-{key}",
        "league_id": "made-up-league",
        "kickoff": kickoff,
        "home_team_id": home if home is not None else f"mu-h-{key}",
        "away_team_id": away if away is not None else f"mu-a-{key}",
        "status": status,
        "minute": None,
        "added_time": None,
        "home_score": None,
        "away_score": None,
        "source": "flashscore",
        "updated_at": updated_at if updated_at is not None else kickoff - 24 * HOUR,
        "flashscore_match_id": (
            flashscore_match_id if flashscore_match_id is not None else f"fs-{key}"
        ),
    }


def made_up_rows() -> list[dict[str, Any]]:
    """The made-up set. At NOW (2026-12-12 14:50 UTC) with the default settings:
    lead 10 min, grace 15 min, cap 3 h."""
    return [
        made_up_row("st", kickoff=NOW - 4 * HOUR),  # not_started, older than the cap
        made_up_row("pc", kickoff=NOW - 6 * HOUR, status="live"),
        made_up_row("fc", kickoff=NOW - 4 * HOUR, status="finished", updated_at=NOW - HOUR),
        made_up_row("fo", kickoff=NOW - 2 * HOUR, status="finished", updated_at=NOW - 10 * MINUTE),
        made_up_row("lv", kickoff=NOW - HOUR, status="half_time"),
        made_up_row("on", kickoff=NOW + 10 * MINUTE),  # opens exactly at NOW: open
        made_up_row("wt", kickoff=NOW + HOUR),  # opens in 50 minutes
        made_up_row("pp", kickoff=NOW + 2 * HOUR, status="postponed"),
        made_up_row("nm", kickoff=NOW + 3 * HOUR),
        made_up_row("e24", kickoff=NOW + 24 * HOUR + 10 * MINUTE),  # opens at NOW + 24 h
        made_up_row("b24", kickoff=NOW + 24 * HOUR + 11 * MINUTE),
    ]


def with_no_mapping(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for row in rows:
        if row["id"] == "made-up-match-nm":
            row["flashscore_match_id"] = None
    return rows


class Session:
    """One run of `main` on the fake database. Collects everything that was printed."""

    def __init__(self, rows: list[dict[str, Any]] | None = None, clock: datetime = NOW) -> None:
        self.database = FakeDatabase(with_no_mapping(made_up_rows()) if rows is None else rows)
        self.out: list[str] = []
        self.err: list[str] = []
        self.clock_reads = 0
        self.clock = clock
        self.factory_calls = 0
        self.wiring = Wiring(database_factory=self._database, now=self._now)

    def _database(self, settings: Settings) -> FakeDatabase:
        self.factory_calls += 1
        return self.database

    def _now(self) -> datetime:
        self.clock_reads += 1
        return self.clock

    def run(self, *argv: str, environ: Mapping[str, str] | None = None) -> int:
        return main(
            ["plan", *argv],
            ENVIRON if environ is None else environ,
            out=self.out.append,
            err=self.err.append,
            wiring=self.wiring,
        )

    @property
    def everything(self) -> str:
        return "\n".join([*self.out, *self.err])


def table_lines(out: list[str]) -> list[str]:
    """The rows of the table, without the header."""
    start = next(i for i, line in enumerate(out) if line.startswith(TABLE_TITLE))
    lines: list[str] = []
    for line in out[start + 1 :]:
        if line == "":
            break
        lines.append(line)
    return lines


def column(line: str, index: int) -> str:
    start = sum(width + len(SEPARATOR) for width in COLUMN_WIDTHS[:index])
    return line[start : start + COLUMN_WIDTHS[index]].strip()


def flags_of(line: str) -> str:
    return line[sum(width + len(SEPARATOR) for width in COLUMN_WIDTHS) :].strip()


def line_for(out: list[str], key: str) -> str:
    found = [line for line in table_lines(out) if f"mu-h-{key} " in line]
    assert len(found) == 1, key
    return found[0]


def summary_number(out: list[str], label: str) -> int:
    for line in out:
        if line.strip().startswith(label):
            return int(line.rsplit(":", 1)[1])
    raise AssertionError(f"no summary line {label!r}")


# ---- option parsing -----------------------------------------------------------------------------


def test_defaults_are_no_override_and_the_real_clock() -> None:
    assert parse_options(["plan"]) == PlanOptions(hours=None, now=None)


def test_hours_is_read_as_a_number() -> None:
    assert parse_options(["plan", "--hours", "72"]).hours == 72.0
    assert parse_options(["plan", "--hours", "1.5"]).hours == 1.5


def test_the_hours_limits_are_the_limits_of_the_setting() -> None:
    assert parse_hours("1") == 1.0
    assert parse_hours("336") == 336.0


def test_now_is_read_as_utc() -> None:
    assert parse_options(["plan", "--now", NOW_TEXT]).now == NOW
    assert parse_options(["plan", "--now", "2026-12-12T14:50:00Z"]).now == NOW


def test_now_with_another_offset_is_converted_to_utc() -> None:
    india = timezone(timedelta(hours=5, minutes=30))
    moment = parse_now("2026-12-12T20:20:00+05:30")
    assert moment == NOW
    assert moment.utcoffset() == timedelta(0)
    assert moment.tzinfo is not india


def test_both_options_together() -> None:
    options = parse_options(["plan", "--now", NOW_TEXT, "--hours", "72"])
    assert options == PlanOptions(hours=72.0, now=NOW)


@pytest.mark.parametrize(
    "value",
    ["0", "-5", "0.5", "337", "336.0001", "abc", "", " ", "nan", "inf", "1e3", "1_0", "+5", "7 2"],
)
def test_an_invalid_hours_value_is_rejected_with_exit_code_2(value: str) -> None:
    with pytest.raises(SystemExit) as info:
        parse_options(["plan", "--hours", value])
    assert info.value.code == 2


@pytest.mark.parametrize(
    "value",
    [
        "2026-12-12T14:50:00",  # naive
        "2026-12-12",  # a date only: naive
        "2026-12-12 14:50",  # naive
        "tomorrow",
        "",
        "2026-13-45T00:00:00+00:00",
        "2026-12-12T25:00:00+00:00",
        "14:50",
    ],
)
def test_a_naive_or_malformed_now_is_rejected_with_exit_code_2(value: str) -> None:
    with pytest.raises(SystemExit) as info:
        parse_options(["plan", "--now", value])
    assert info.value.code == 2


def test_the_texts_of_the_errors_tell_what_to_do() -> None:
    with pytest.raises(ValueError, match="time zone"):
        parse_now("2026-12-12T14:50:00")
    with pytest.raises(ValueError, match="ISO"):
        parse_now("tomorrow")
    with pytest.raises(ValueError, match="1 to 336"):
        parse_hours("500")


def test_no_command_and_an_unknown_command_and_an_unknown_option_are_usage_errors() -> None:
    for argv in ([], ["run"], ["plan", "--write"], ["plan", "--hours"]):
        with pytest.raises(SystemExit) as info:
            parse_options(argv)
        assert info.value.code == 2


# ---- DATABASE_URL and secrets -------------------------------------------------------------------


@pytest.mark.parametrize("environ", [{}, {"DATABASE_URL": ""}, {"DATABASE_URL": "   "}])
def test_a_missing_or_blank_database_url_is_a_clear_error_and_nothing_runs(
    environ: dict[str, str],
) -> None:
    session = Session()
    assert session.run(environ=environ) == 2
    assert session.out == []
    assert "DATABASE_URL is not set" in "\n".join(session.err)
    assert session.factory_calls == 0
    assert session.clock_reads == 0


def test_an_invalid_database_url_exit_2_and_its_text_is_not_printed() -> None:
    session = Session()
    bad = f"not-a-url {SECRET}"
    assert session.run(environ={"DATABASE_URL": bad}) == 2
    assert session.out == []
    assert SECRET not in session.everything
    assert session.factory_calls == 0


def assert_no_secret(text: str) -> None:
    for part in (SECRET, MADE_UP_URL, USER, HOST):
        assert part not in text


def test_no_secret_in_the_output_of_a_successful_run() -> None:
    session = Session()
    assert session.run("--now", NOW_TEXT) == 0
    assert_no_secret(session.everything)


def test_a_secret_inside_a_printed_value_never_shows_in_full() -> None:
    row = made_up_row(
        "s", kickoff=NOW + HOUR, home=f"{SECRET}-x", away=HOST, flashscore_match_id=USER
    )
    session = Session([row])
    assert session.run("--now", NOW_TEXT) == 0
    assert_no_secret(session.everything)


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError(f"driver says {MADE_UP_URL} and {SECRET} for {USER}@{HOST}"),
        DatabaseUnavailableError("could not use the database connection"),
        TimeoutError(f"timed out talking to {HOST} with {SECRET}"),
    ],
)
def test_no_secret_in_any_error_path_and_no_exception_leaves_main(error: BaseException) -> None:
    session = Session()
    session.database.conn.fail_with = error
    assert session.run("--now", NOW_TEXT) == 1  # no exception, no traceback
    assert session.out == []
    assert_no_secret(session.everything)
    assert "stopped by an error" in "\n".join(session.err)
    assert type(error).__name__ in "\n".join(session.err)


def test_no_secret_when_the_pool_cannot_be_opened() -> None:
    session = Session()
    session.database.open_error = RuntimeError(f"cannot connect to {MADE_UP_URL}: {SECRET}")
    assert session.run("--now", NOW_TEXT) == 1
    assert_no_secret(session.everything)


# ---- the table ----------------------------------------------------------------------------------


def test_the_table_has_one_row_per_match_in_the_order_read() -> None:
    session = Session()
    assert session.run("--now", NOW_TEXT) == 0
    rows = table_lines(session.out)
    assert len(rows) == len(made_up_rows())
    keys = [row["id"].removeprefix("made-up-match-") for row in made_up_rows()]
    for line, key in zip(rows, keys, strict=True):
        assert f"mu-h-{key} " in line


def test_open_and_closed_windows_and_their_times() -> None:
    session = Session()
    session.run("--now", NOW_TEXT)
    opens_now = line_for(session.out, "on")
    assert column(opens_now, 5) == "open now"
    assert column(opens_now, 3) == "2026-12-12 14:50:00"  # kickoff - 10 minutes
    assert column(opens_now, 4) == "2026-12-12 18:00:00"  # kickoff + 3 h
    assert column(opens_now, 0) == "2026-12-12 15:00"
    assert column(opens_now, 2) == "not_started"
    waiting = line_for(session.out, "wt")
    assert column(waiting, 5) == "closed"
    assert column(waiting, 3) == "2026-12-12 15:40:00"
    assert flags_of(waiting) == "-"
    assert column(line_for(session.out, "lv"), 5) == "open now"
    assert column(line_for(session.out, "lv"), 2) == "half_time"
    assert column(line_for(session.out, "fo"), 5) == "open now"
    assert column(line_for(session.out, "fc"), 5) == "closed"


def test_a_match_that_is_never_watched_has_no_times() -> None:
    session = Session()
    session.run("--now", NOW_TEXT)
    line = line_for(session.out, "pp")
    assert column(line, 5) == "closed"
    assert column(line, 3) == "-"
    assert column(line, 4) == "-"
    assert column(line, 2) == "postponed"


def test_every_flag_is_shown_on_its_own_row_and_on_no_other() -> None:
    session = Session()
    session.run("--now", NOW_TEXT)
    expected = {
        "st": FLAG_STALE,
        "pc": FLAG_PAST_CAP,
        "nm": FLAG_NO_MAPPING,
    }
    for row in made_up_rows():
        key = row["id"].removeprefix("made-up-match-")
        assert flags_of(line_for(session.out, key)) == expected.get(key, "-"), key
    assert column(line_for(session.out, "pc"), 5) == "open now"
    assert column(line_for(session.out, "st"), 5) == "closed"
    assert column(line_for(session.out, "nm"), 6) == "-"
    assert column(line_for(session.out, "lv"), 6) == "fs-lv"


def test_the_unknown_status_flag_and_two_flags_in_one_cell() -> None:
    unknown = Match.model_construct(
        id="made-up-unknown",
        league_id="made-up-league",
        home_team_id="made-up-h-unknown",
        away_team_id="made-up-a-unknown",
        kickoff=NOW + HOUR,
        status=cast(Any, "suspended"),  # not in the enum on purpose: what a future value looks like
        minute=None,
        added_time=None,
        home_score=None,
        away_score=None,
        source=Source.FLASHSCORE,
        updated_at=NOW,
    )
    settings = load_scheduler_settings({})
    rows = build_rows([PlanningMatch(unknown, None)], settings, now=NOW)
    assert rows[0].flags == (FLAG_UNKNOWN, FLAG_NO_MAPPING)
    assert rows[0].window.is_open is False


LONG_ID = "made-up-" + "very-long-team-id-" * 12


def test_long_and_non_ascii_ids_never_break_the_columns_or_the_encoding() -> None:
    rows = [
        made_up_row("long", kickoff=NOW + HOUR, home=LONG_ID, away="made-up-a-long"),
        made_up_row(
            "uni",
            kickoff=NOW + 2 * HOUR,
            home="Fenerbah\u00e7e-\u00dcniversitesi",
            away="\u6771\u4eac",
        ),
        made_up_row("tab", kickoff=NOW + 3 * HOUR, home="made-up\tx\ny", away="made-up-a-tab"),
    ]
    session = Session(rows)
    assert session.run("--now", NOW_TEXT) == 0
    for line in session.out:
        assert all(ord(char) < 128 for char in line), line
        assert all(char.isprintable() for char in line), line
    lines = table_lines(session.out)
    assert len(lines) == 3
    offset = sum(width + len(SEPARATOR) for width in COLUMN_WIDTHS)
    for line in lines:
        assert column(line, 5) in {"open now", "closed"}  # the later columns stayed in place
        assert len(line) >= offset
    assert "..." in column(lines[0], 1)
    assert len(column(lines[0], 1)) <= COLUMN_WIDTHS[1]
    assert "Fenerbahce-Universitesi"[:7] in lines[1]  # accents dropped, not crashed
    assert "??" in lines[1]  # characters that have no ASCII form


def test_every_table_line_has_the_same_cell_positions() -> None:
    session = Session()
    session.run("--now", NOW_TEXT)
    header = next(line for line in session.out if line.startswith(TABLE_TITLE))
    offset = sum(width + len(SEPARATOR) for width in COLUMN_WIDTHS)
    assert header[offset:] == "flags"
    for line in table_lines(session.out):
        # the cell that follows each fixed-width cell starts after the separator
        position = 0
        for width in COLUMN_WIDTHS:
            assert line[position + width : position + width + len(SEPARATOR)] == SEPARATOR
            position += width + len(SEPARATOR)


def test_an_empty_result_prints_a_clear_line_and_exits_0() -> None:
    session = Session([])
    assert session.run("--now", NOW_TEXT) == 0
    assert "No matches in the planning range." in session.out
    assert not any(line.startswith(TABLE_TITLE) for line in session.out)
    assert summary_number(session.out, "matches in the plan") == 0
    assert summary_number(session.out, "windows open now") == 0
    assert session.err == []
    assert session.out[-1] == "RESULT: OK (read only)"


def test_the_header_and_the_settings_mark_the_proposal_values() -> None:
    session = Session()
    session.run("--now", NOW_TEXT)
    text = "\n".join(session.out)
    assert "READ ONLY" in session.out[0]
    assert "Plan time: 2026-12-12 14:50:00 UTC (from --now)" in text
    proposal = {line.split(" = ")[0].strip() for line in session.out if line.endswith("[PROPOSAL]")}
    assert {
        "fixtures_refresh_interval_seconds",
        "match_max_duration_seconds",
        "max_concurrent_jobs",
    } <= proposal
    owner_line = next(line for line in session.out if "window_lead_seconds" in line)
    assert "PROPOSAL" not in owner_line
    assert "600 s (10 min)" in owner_line
    assert "Teams are shown as team ids" in text


# ---- the summary and the intervals --------------------------------------------------------------


def test_the_summary_counts_are_right() -> None:
    session = Session()
    session.run("--now", NOW_TEXT)
    # open: pastcap (live), finopen, live (half_time), opensnow
    assert summary_number(session.out, "windows open now") == 4
    # opening within 24 h and not open yet: waiting (50 min), nomapping, edge24 (exactly 24 h).
    # Not counted: postponed (never), stale and finclosed (already past), beyond24 (24 h + 1 min).
    assert summary_number(session.out, "windows opening in the next 24 hours") == 3
    assert summary_number(session.out, "matches in the plan") == len(made_up_rows())
    flag_line = next(line for line in session.out if line.strip().startswith("flags:"))
    assert f"{FLAG_STALE} 1" in flag_line
    assert f"{FLAG_UNKNOWN} 0" in flag_line
    assert f"{FLAG_PAST_CAP} 1" in flag_line
    assert f"{FLAG_NO_MAPPING} 1" in flag_line


def test_the_job_intervals_follow_the_settings() -> None:
    session = Session()
    session.run("--now", NOW_TEXT)
    text = "\n".join(session.out)
    assert "live poll: every 15 to 20 s per open window" in text
    assert "ratings poll: every 270 to 330 s (about 5 min) per open window" in text
    assert "fixtures refresh: every 8 h (28800 s), one job in total  [PROPOSAL]" in text
    changed = {
        "DATABASE_URL": MADE_UP_URL,
        "FANFEED_LIVE_POLL_BASE_SECONDS": "12",
        "FANFEED_LIVE_POLL_JITTER_SECONDS": "0",
        "FANFEED_FIXTURES_REFRESH_INTERVAL_SECONDS": "7200",
    }
    other = Session()
    other.run("--now", NOW_TEXT, environ=changed)
    other_text = "\n".join(other.out)
    assert "live poll: every 12 s per open window" in other_text
    assert "fixtures refresh: every 2 h (7200 s)" in other_text


def test_hours_changes_the_lookahead_in_the_read_and_in_the_settings_lines() -> None:
    plain = Session()
    plain.run("--now", NOW_TEXT)
    seventy_two = Session()
    seventy_two.run("--now", NOW_TEXT, "--hours", "72")
    plain_line = next(line for line in plain.out if "planning_lookahead_seconds" in line)
    changed_line = next(line for line in seventy_two.out if "planning_lookahead_seconds" in line)
    assert "172800 s (48 h)" in plain_line
    assert any(line.strip() == "live_poll_base_seconds = 15 s" for line in plain.out)
    assert "from --hours" not in plain_line
    assert "259200 s (72 h)" in changed_line
    assert "from --hours 72" in changed_line
    # the read got the range of 72 hours: its last bound is NOW + 72 h
    assert "2026-12-15 14:50:00" in "\n".join(seventy_two.out)
    assert "2026-12-14 14:50:00" in "\n".join(plain.out)


# ---- --now and the clock ------------------------------------------------------------------------


def test_now_changes_the_result_as_expected() -> None:
    early = Session()
    early.run("--now", "2026-12-12T10:00:00+00:00")
    middle = Session()
    middle.run("--now", NOW_TEXT)
    late = Session()
    late.run("--now", "2026-12-12T20:00:00+00:00")
    # 10:00: the two live rows. 14:50: those two plus the finished one in its grace time and the
    # one that opens now. 20:00: the two live rows plus the 17:50 kickoff (still inside its cap).
    assert summary_number(early.out, "windows open now") == 2
    assert summary_number(middle.out, "windows open now") == 4
    assert summary_number(late.out, "windows open now") == 3
    # the match that kicks off at 15:00: not yet, open, then too old (stale)
    assert column(line_for(early.out, "on"), 5) == "closed"
    assert flags_of(line_for(early.out, "on")) == "-"
    assert column(line_for(middle.out, "on"), 5) == "open now"
    assert column(line_for(late.out, "on"), 5) == "closed"
    assert flags_of(line_for(late.out, "on")) == FLAG_STALE
    assert early.out != late.out


def test_two_runs_with_the_same_now_print_identical_output_and_never_read_the_clock() -> None:
    first = Session(clock=NOW + 100 * HOUR)
    second = Session(clock=NOW - 100 * HOUR)  # a different clock must make no difference
    assert first.run("--now", NOW_TEXT, "--hours", "72") == 0
    assert second.run("--now", NOW_TEXT, "--hours", "72") == 0
    assert first.out == second.out
    assert first.clock_reads == 0
    assert second.clock_reads == 0


def test_without_now_the_clock_is_read_exactly_once_at_the_entry_point() -> None:
    session = Session(clock=NOW)
    assert session.run() == 0
    assert session.clock_reads == 1
    assert "Plan time: 2026-12-12 14:50:00 UTC (real clock, read once)" in session.out
    again = Session(clock=NOW)
    again.run("--now", NOW_TEXT)
    assert [line for line in session.out if "real clock" not in line] == [
        line for line in again.out if "from --now" not in line
    ]


def test_the_read_gets_the_moment_that_main_chose() -> None:
    session = Session()
    session.run("--now", NOW_TEXT)
    assert len(session.database.conn.statements) == 1


# ---- nothing is written, nothing is fetched -----------------------------------------------------


def test_nothing_is_written_one_select_only() -> None:
    session = Session()
    assert session.run("--now", NOW_TEXT) == 0
    conn = session.database.conn
    assert conn.refused == []
    assert len(conn.statements) == 1
    assert conn.statements[0].lstrip().upper().startswith("SELECT")
    for word in ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "DROP", "ALTER", "CREATE", "COMMIT"):
        assert word not in conn.statements[0].upper().split()


def test_the_module_imports_no_source_or_fetch_code() -> None:
    tree = ast.parse((SRC / "fanfeed" / "scheduler" / "plan_command.py").read_text("utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.append(node.module or "")
    assert names, "the import list was not read"
    for name in names:
        lowered = name.lower()
        assert not lowered.startswith("fanfeed.sources"), name
        assert not lowered.startswith("fanfeed.pipeline"), name
        for word in ("fetch", "curl", "httpx", "requests", "urllib.request", "aiohttp", "socket"):
            assert word not in lowered, name


def test_importing_the_module_and_running_it_loads_no_source_code_in_a_child_process() -> None:
    code = (
        "import socket, sys\n"
        "def refuse(*a, **k):\n"
        "    raise AssertionError('network used')\n"
        "socket.socket.connect = refuse\n"
        "socket.getaddrinfo = refuse\n"
        "import fanfeed.scheduler.plan_command as m\n"
        "assert not [n for n in sys.modules if n.startswith('fanfeed.sources')], 'sources loaded'\n"
        "assert 'curl_cffi' not in sys.modules\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": python_path(), "DATABASE_URL": MADE_UP_URL},
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-500:]
    assert result.stdout == ""  # no import-time output
    assert result.stderr == ""
    assert_no_secret(result.stdout + result.stderr)


def python_path() -> str:
    return os.pathsep.join([str(SRC), os.environ.get("PYTHONPATH", "")])


def test_python_m_help_works_without_a_database() -> None:
    env = {key: value for key, value in os.environ.items() if key != "DATABASE_URL"}
    result = subprocess.run(
        [sys.executable, "-m", "fanfeed.scheduler", "plan", "--help"],
        capture_output=True,
        text=True,
        env={**env, "PYTHONPATH": python_path()},
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-500:]
    assert "--hours" in result.stdout
    assert "--now" in result.stdout


def test_python_m_without_a_database_url_is_a_clear_error_with_exit_code_2() -> None:
    env = {key: value for key, value in os.environ.items() if key != "DATABASE_URL"}
    result = subprocess.run(
        [sys.executable, "-m", "fanfeed.scheduler", "plan"],
        capture_output=True,
        text=True,
        env={**env, "PYTHONPATH": python_path()},
        timeout=120,
        check=False,
    )
    assert result.returncode == 2
    assert "DATABASE_URL is not set" in result.stderr
    assert result.stdout == ""


# ---- exit codes and the pool --------------------------------------------------------------------


def test_success_is_exit_code_0_and_the_pool_is_opened_and_closed_once() -> None:
    session = Session()
    assert session.run("--now", NOW_TEXT) == 0
    assert session.err == []
    assert session.database.opened == 1
    assert session.database.closed == 1


def test_flags_are_information_not_a_failure() -> None:
    session = Session()
    session.run("--now", NOW_TEXT)
    flag_line = next(line for line in session.out if line.strip().startswith("flags:"))
    assert FLAG_STALE + " 1" in flag_line
    assert session.run("--now", NOW_TEXT) == 0


def test_a_database_error_is_exit_code_1_and_the_pool_is_closed() -> None:
    session = Session()
    session.database.conn.fail_with = DatabaseUnavailableError("no connection became available")
    assert session.run("--now", NOW_TEXT) == 1
    assert session.out == []
    assert "DatabaseUnavailableError" in "\n".join(session.err)
    assert session.database.closed == 1


def test_a_pool_that_cannot_open_is_exit_code_1_and_is_still_closed() -> None:
    session = Session()
    session.database.open_error = DatabaseUnavailableError("the pool did not start")
    assert session.run("--now", NOW_TEXT) == 1
    assert session.database.closed == 1


def test_an_unexpected_error_prints_no_traceback() -> None:
    session = Session()
    session.database.conn.fail_with = ValueError("MADE UP unexpected failure")
    assert session.run("--now", NOW_TEXT) == 1
    text = "\n".join(session.err)
    assert "Traceback" not in text
    assert "ValueError: MADE UP unexpected failure" in text
    assert len(session.err) == 1


def test_ctrl_c_is_exit_code_130_and_the_pool_is_closed() -> None:
    session = Session()
    session.database.conn.fail_with = KeyboardInterrupt()
    assert session.run("--now", NOW_TEXT) == 130
    assert session.database.closed == 1


def test_invalid_option_values_exit_before_the_database_is_touched() -> None:
    session = Session()
    with pytest.raises(SystemExit) as info:
        session.run("--hours", "0")
    assert info.value.code == 2
    assert session.factory_calls == 0
    assert session.clock_reads == 0
    assert session.database.opened == 0


def test_a_moment_the_planner_cannot_use_is_a_usage_error() -> None:
    session = Session()
    assert session.run("--now", "9999-12-31T23:59:59+00:00") == 2
    assert "cannot plan for this time" in "\n".join(session.err)
    assert session.database.opened == 0


def test_a_bad_scheduler_setting_is_exit_code_2_with_the_variable_named() -> None:
    session = Session()
    environ = {**ENVIRON, "FANFEED_LIVE_POLL_BASE_SECONDS": "1"}
    assert session.run("--now", NOW_TEXT, environ=environ) == 2
    assert "FANFEED_LIVE_POLL_BASE_SECONDS" in "\n".join(session.err)
    assert session.database.opened == 0


# ---- files that must not change -----------------------------------------------------------------


def hash_folder(folder: Path) -> dict[str, str]:
    if not folder.is_dir():
        return {}
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.iterdir())
        if path.is_file()
    }


def test_the_command_changes_no_sample_and_no_migration_file() -> None:
    before = (hash_folder(SAMPLES), hash_folder(MIGRATIONS))
    Session().run("--now", NOW_TEXT)
    assert (hash_folder(SAMPLES), hash_folder(MIGRATIONS)) == before


# ---- the REAL samples ---------------------------------------------------------------------------


def skip_without_real_pages() -> None:
    for name in PAGES.values():
        if not (SAMPLES / name).is_file():
            pytest.skip(f"real sample {name} is not in tests/fixtures/flashscore")


def seed_matcher() -> AliasMatcher:
    rows: list[AliasRow] = []
    for team in load_team_seed():
        assert team.flashscore_team_id is not None
        rows.append(AliasRow(Source.FLASHSCORE, team.name, team.flashscore_team_id))
    return AliasMatcher(rows)


async def real_matches() -> list[tuple[Match, str]]:
    """The REAL pages through the A07c adapter and the A08a normalizer: (match, Flashscore id)."""
    found: list[tuple[Match, str]] = []
    loaded_at = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
    for key, name in PAGES.items():
        routes = {build_fixtures_url(key): ReplaySelection(file_name=name)}
        fetcher = ReplayFetcher(SAMPLES.parent, Source.FLASHSCORE, routes=routes)
        parsed = await FlashscoreFixturesAdapter(fetcher).fetch_fixtures(key)
        normalized = await normalize_fixtures(
            parsed,
            league_key=key,
            league_ids=LEAGUE_IDS,
            matcher=seed_matcher(),
            lookup=InMemoryMatchLookup(),
            now=loaded_at,
        )
        for fixture in normalized.to_save:
            match = Match(
                id=f"real-{fixture.source_match_id}",
                league_id=fixture.league_id,
                kickoff=fixture.kickoff,
                home_team_id=fixture.home_team_id,
                away_team_id=fixture.away_team_id,
                status=fixture.status,
                home_score=fixture.home_score,
                away_score=fixture.away_score,
                source=fixture.source,
                updated_at=loaded_at,
            )
            found.append((match, fixture.source_match_id))
    return found


def as_row(match: Match, source_id: str) -> dict[str, Any]:
    return {
        "id": match.id,
        "league_id": match.league_id,
        "kickoff": match.kickoff,
        "home_team_id": match.home_team_id,
        "away_team_id": match.away_team_id,
        "status": match.status.value,
        "minute": match.minute,
        "added_time": match.added_time,
        "home_score": match.home_score,
        "away_score": match.away_score,
        "source": match.source.value,
        "updated_at": match.updated_at,
        "flashscore_match_id": source_id,
    }


def test_real_samples_a_window_opens_10_minutes_before_a_real_kickoff() -> None:
    skip_without_real_pages()
    real = asyncio.run(real_matches())
    assert len(real) == 230  # 110 + 120 real fixtures, none held
    not_started = [(m, s) for m, s in real if m.status is MatchStatus.NOT_STARTED]
    assert not_started, "the real samples hold no not_started fixture"
    match, source_id = not_started[len(not_started) // 2]
    rows = [as_row(m, s) for m, s in real]
    kickoff_text = match.kickoff.strftime("%Y-%m-%d %H:%M")

    def my_line(out: list[str]) -> str:
        found = [
            line
            for line in table_lines(out)
            if column(line, 0) == kickoff_text
            and column(line, 1).startswith(match.home_team_id)
            and match.away_team_id in column(line, 1)
            and column(line, 6) == source_id
        ]
        assert len(found) == 1
        return found[0]

    five_before = Session(rows)
    assert five_before.run("--now", (match.kickoff - 5 * MINUTE).isoformat()) == 0
    line = my_line(five_before.out)
    assert column(line, 5) == "open now"
    assert column(line, 3) == (match.kickoff - 10 * MINUTE).strftime("%Y-%m-%d %H:%M:%S")
    assert len(table_lines(five_before.out)) == len(real)

    twelve_before = Session(rows)
    assert twelve_before.run("--now", (match.kickoff - 12 * MINUTE).isoformat()) == 0
    assert column(my_line(twelve_before.out), 5) == "closed"


def test_format_plan_is_pure_and_repeatable() -> None:
    settings = load_scheduler_settings({})
    start, end = NOW - 8 * HOUR, NOW + 48 * HOUR
    rows = build_rows([], settings, now=NOW)
    texts = [
        format_plan(
            rows,
            settings,
            now=NOW,
            now_from_option=True,
            range_start=start,
            range_end=end,
            hours_override=None,
        )
        for _ in range(2)
    ]
    assert texts[0] == texts[1]
