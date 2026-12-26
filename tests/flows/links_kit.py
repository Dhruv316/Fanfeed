"""Helpers for the A18b step 4 tests of the link job on a real PostgreSQL.

What is REAL: the two Flashscore fixtures pages, loaded by the real `load_fixtures` command in
replay (A08b), which makes the matches and their `source_mappings`; the teams and aliases of the
migrations; and the saved 365Scores day lists, served by `ReplayFetcher` through the real adapter.
Everything changed or invented by a test is labeled MADE UP where it is used.
"""

import asyncio
import hashlib
from collections.abc import Iterator, Mapping, Sequence
from contextlib import suppress
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, LiteralString
from urllib.parse import urlsplit

import psycopg
import pytest
from psycopg import sql

from fanfeed.config.links import LinksSettings
from fanfeed.config.match_link import MatchLinkSettings
from fanfeed.config.settings import Settings
from fanfeed.db.pool import Database
from fanfeed.domain.enums import Source
from fanfeed.pipeline import load_fixtures_command as load_command
from fanfeed.pipeline.link_fixtures_command import build_samples_access
from fanfeed.pipeline.links_job import LinkSource, build_links_refresh_handler
from fanfeed.scheduler.due_jobs import JobKey, JobKind
from fanfeed.scheduler.jobs import JobContext, JobResult
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord

Conn = psycopg.Connection[Any]
Rows = list[tuple[Any, ...]]

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
PL, LL = "premier-league", "la-liga"
KEYS = (PL, LL)
# MADE UP clock: the morning of the first saved 365Scores day list.
NOW = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)
REAL_FILES = (
    "flashscore/fixtures_na_20261129-091451.html",
    "flashscore/fixtures_na_20261130-202219.html",
    "flashscore/_notes.md",
    "scores365/live_list_na_20261129-092659.json",
    "scores365/fixtures_na_20261211-103835.json",
    "scores365/_notes.md",
)
ROLE = "fanfeed_links_job_secret_check"
PASSWORD = "MadeUpSecretPw9164"  # MADE UP and recognizable


def sample_hashes() -> dict[Path, str]:
    return {
        path: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(FIXTURES.rglob("*"))
        if path.is_file()
    }


@pytest.fixture(scope="module")
def samples_unchanged() -> Iterator[None]:
    before = sample_hashes()
    yield
    assert sample_hashes() == before


def skip_without_real_samples() -> None:
    for name in REAL_FILES:
        if not (FIXTURES / name).is_file():
            pytest.skip(f"real sample file {name} is not in the project")


def empty_the_tables(url: str) -> None:
    """Remove the rows a module's last test left behind."""
    with psycopg.connect(url, autocommit=True) as connection:
        if scalar(connection, "SELECT to_regclass('public.source_mappings') IS NOT NULL"):
            connection.execute("DELETE FROM public.source_mappings")
            connection.execute("DELETE FROM public.matches")


def load_real_fixtures_pages(conn: Conn, url: str) -> None:
    skip_without_real_samples()
    out: list[str] = []
    code = load_command.main(
        ["--from-samples"], {"DATABASE_URL": url}, out=out.append, err=out.append
    )
    assert code == 0, "\n".join(out)
    assert scalar(conn, "SELECT count(*) FROM public.matches") == 230


def scalar(conn: Conn, query: LiteralString, params: tuple[Any, ...] = ()) -> Any:
    row = conn.execute(query, params).fetchone()
    assert row is not None
    return row[0]


def rows_of(conn: Conn, query: LiteralString, params: tuple[Any, ...] = ()) -> Rows:
    return conn.execute(query, params).fetchall()


def links(conn: Conn) -> Rows:
    """(game id, match id, row version) of every 365Scores match link."""
    return rows_of(
        conn,
        "SELECT source_id, match_id, xmin::text FROM public.source_mappings "
        "WHERE source = 'scores365' AND kind = 'match' ORDER BY source_id",
    )


def older_rows(conn: Conn) -> tuple[Rows, Rows, Rows]:
    """What the link job must never touch: Flashscore links, teams and every alias."""
    return (
        rows_of(
            conn,
            "SELECT source, kind, source_id, match_id, xmin::text FROM public.source_mappings "
            "WHERE source = 'flashscore' ORDER BY kind, source_id",
        ),
        rows_of(conn, "SELECT id, name, xmin::text FROM public.teams ORDER BY id"),
        rows_of(
            conn,
            "SELECT source, alias, team_id, xmin::text FROM public.team_aliases "
            "ORDER BY source, alias",
        ),
    )


def everything(conn: Conn) -> tuple[Rows, Rows, tuple[Rows, Rows, Rows], Any]:
    matches = rows_of(conn, "SELECT m.*, m.xmin::text FROM public.matches AS m ORDER BY m.id")
    mappings = scalar(conn, "SELECT count(*) FROM public.source_mappings")
    return matches, links(conn), older_rows(conn), mappings


# Independent of the handler's code: our matches in [now, now + horizon], per league.
_COVERAGE: LiteralString = """
WITH known AS (
    SELECT DISTINCT team_id FROM public.team_aliases WHERE source = 'scores365'
), horizon AS (
    SELECT m.league_id,
           m.home_team_id IN (SELECT team_id FROM known)
               AND m.away_team_id IN (SELECT team_id FROM known) AS teams_known,
           EXISTS (SELECT 1 FROM public.source_mappings AS s
                   WHERE s.match_id = m.id AND s.source = 'scores365'
                     AND s.kind = 'match') AS linked
    FROM public.matches AS m
    WHERE m.kickoff >= %s AND m.kickoff <= %s
)
SELECT league_id, count(*), count(*) FILTER (WHERE teams_known AND linked),
       count(*) FILTER (WHERE NOT teams_known)
FROM horizon GROUP BY league_id
"""


def independent_coverage(conn: Conn, now: datetime, days: int = 7) -> dict[str, int]:
    """The coverage numbers, counted from the database alone, under the summary's key names."""
    found = {row[0]: row[1:] for row in rows_of(conn, _COVERAGE, (now, now + timedelta(days=days)))}
    expected: dict[str, int] = {}
    for league in KEYS:
        matches, linked, unknown = found.get(league, (0, 0, 0))
        expected[f"{league}.coverage_matches"] = matches
        expected[f"{league}.coverage_linked"] = linked
        expected[f"{league}.coverage_unknown_team"] = unknown
        if matches > unknown:
            expected[f"{league}.coverage_percent"] = 100 * linked // (matches - unknown)
    return expected


def coverage_part(summary: Mapping[str, Any]) -> dict[str, int]:
    return {key: value for key, value in summary.items() if ".coverage_" in key}


class GivenGames:
    """A 365Scores day list made of the records (or the error) given per league."""

    def __init__(self, outcomes: Mapping[str, Sequence[FixtureRecord] | Exception]) -> None:
        self.outcomes = outcomes
        self.calls: list[str] = []

    @property
    def source(self) -> Source:
        return Source.SCORES365

    async def fetch_fixtures(
        self, league_key: str | None = None, day: date | str | None = None
    ) -> ParseResult[FixtureRecord]:
        self.calls.append(league_key or "")
        outcome = self.outcomes[league_key or ""]
        if isinstance(outcome, Exception):
            raise outcome
        return ParseResult(
            source=Source.SCORES365,
            fetched_at=outcome[0].fetched_at if outcome else NOW,
            body_sha256="0" * 64,
            records=tuple(outcome),
            skipped=0,
            warnings=(),
        )


def real_games() -> dict[str, tuple[FixtureRecord, ...]]:
    """The games of each league in the day list the replay chooses for it."""

    async def read() -> dict[str, tuple[FixtureRecord, ...]]:
        access, days = await build_samples_access(FIXTURES, KEYS)
        adapter: Any = access.fixtures(Source.SCORES365)
        found = {key: tuple((await adapter.fetch_fixtures(key, days[key])).records) for key in KEYS}
        await access.aclose()
        return found

    skip_without_real_samples()
    return asyncio.run(read())


def run_handler(
    url: str,
    adapter: LinkSource | None = None,
    *,
    now: datetime = NOW,
    horizon_days: int = 7,
) -> JobResult:
    """Build the handler from its factory on a real pool and run it ONCE, as the runner does.
    Without `adapter` the real 365Scores adapter reads the real samples through `ReplayFetcher`."""

    async def run() -> JobResult:
        access, _ = await build_samples_access(FIXTURES, KEYS)
        source: Any = adapter if adapter is not None else access.fixtures(Source.SCORES365)
        database = Database(Settings(database_url=url))
        await database.open()
        try:
            handler = build_links_refresh_handler(
                database=database,
                adapter=source,
                match_settings=MatchLinkSettings(),
                links_settings=LinksSettings(links_coverage_horizon_days=horizon_days),
            )
            key = JobKey.of(JobKind.LINKS_REFRESH, None, Source.SCORES365)
            async with asyncio.timeout(60):
                return await handler(JobContext.from_key(key, now))
        finally:
            await database.close()
            await access.aclose()

    return asyncio.run(run(), loop_factory=asyncio.SelectorEventLoop)


class Statements:
    """Every statement that goes through `psycopg.AsyncCursor.execute`, as text."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.texts: list[str] = []
        original = psycopg.AsyncCursor.execute

        async def recording(cursor: Any, query: Any, *args: Any, **kwargs: Any) -> Any:
            if query:
                self.texts.append(str(query))
            return await original(cursor, query, *args, **kwargs)

        monkeypatch.setattr(psycopg.AsyncCursor, "execute", recording)

    def writes(self) -> int:
        words = ("INSERT ", "UPDATE ", "DELETE ")
        return sum(1 for text in self.texts if text.lstrip().upper().startswith(words))


def role_url(conn: Conn, url: str) -> Iterator[str]:
    """The test database reached as a temporary role with a MADE UP, recognizable password."""
    conn.execute("DROP ROLE IF EXISTS fanfeed_links_job_secret_check")
    conn.execute("CREATE ROLE fanfeed_links_job_secret_check LOGIN PASSWORD 'MadeUpSecretPw9164'")
    owner = sql.Identifier(scalar(conn, "SELECT current_user"))
    conn.execute(sql.SQL("GRANT {} TO fanfeed_links_job_secret_check").format(owner))
    parts = urlsplit(url)
    host = parts.netloc.rsplit("@", 1)[-1]
    try:
        yield parts._replace(netloc=f"{ROLE}:{PASSWORD}@{host}").geturl()
    finally:
        with suppress(psycopg.Error):
            conn.execute("DROP ROLE fanfeed_links_job_secret_check")
