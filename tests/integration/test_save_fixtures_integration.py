"""The fixtures save step on a real PostgreSQL (A08b part 1).

Runs only when TEST_DATABASE_URL is set (see conftest.py). Each test starts from an empty
database to which the REAL migrations are applied (the `migrated` fixture), so repeated runs do
not interfere. Three kinds of data, each marked:
- The REAL Flashscore pages in tests/fixtures/flashscore (read only), served by `ReplayFetcher`,
  parsed by the A07 parser and normalized by the A08a normalizer, with the matcher and the lookup
  read from the seeded database. A test that needs them skips with a reason when a page is absent.
- The REAL seed (league ids, team ids), loaded by the real migrations.
- Anything starting with `made-up` or `MADE UP`: the blocking match of the collision test, the
  edited copies of real records (changed in memory only, never on disk) and the failure injection.

Every test name has `save` in it, so `-k "save or fixtures"` runs them all. The statements of the
save step are counted by wrapping the connection it uses (`CountingConnection`): every repository
query opens exactly one cursor.
"""

import hashlib
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, LiteralString, cast

import psycopg
import pytest

from fanfeed.db.fixture_store import DatabaseFixtureStore
from fanfeed.db.match_lookup import DatabaseMatchLookup
from fanfeed.db.pool import Database
from fanfeed.db.repositories import Connection
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import DatabaseConstraintError
from fanfeed.matching.alias_loader import load_alias_matcher
from fanfeed.normalize.fixtures import NormalizedFixtures, normalize_fixtures
from fanfeed.pipeline.save_fixtures import (
    FixtureStore,
    HoldReason,
    SaveReport,
    save_fixtures,
)
from fanfeed.sources.fetch.models import FetchRequest
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY, build_fixtures_url
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

Conn = psycopg.Connection[Any]
Runner = Callable[[Callable[[Database], Awaitable[None]]], None]

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = ROOT / "supabase" / "migrations"
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
EXPECTED_FIXTURES = {PREMIER_LEAGUE_KEY: 110, LA_LIGA_KEY: 120}
LEAGUE_IDS = {PREMIER_LEAGUE_KEY: "premier-league", LA_LIGA_KEY: "la-liga"}
NOW = datetime(2026, 12, 6, 10, 0, tzinfo=UTC)
SAVE_AT = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
LATER_SAVE_AT = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)
# The documented number of queries of one league's save (docs/BUILD_LOG.md, A08b part 1): two
# reads (mappings, natural keys) and at most three writes (insert matches, update matches, insert
# mappings). A step with nothing to do makes no query. BEGIN and COMMIT are not counted.
READ_QUERIES = 2
MAX_QUERIES_PER_LEAGUE = 5
FIRST_RUN_QUERIES = 4  # two reads, one insert of matches, one insert of mappings (no update)


def hash_folder(folder: Path) -> dict[str, str]:
    if not folder.is_dir():
        return {}
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.iterdir())
        if path.is_file()
    }


@pytest.fixture(scope="module", autouse=True)
def files_unchanged() -> Iterator[None]:
    """Hash the real samples and the migration files before and after this module."""
    before = {"samples": hash_folder(SAMPLES), "migrations": hash_folder(MIGRATIONS_DIR)}
    yield
    after = {"samples": hash_folder(SAMPLES), "migrations": hash_folder(MIGRATIONS_DIR)}
    assert after == before


@pytest.fixture(scope="module", autouse=True)
def clean_up_after_module(test_database_url: str) -> Iterator[None]:
    """Every test starts from an empty database; this empties the rows of the LAST test too."""
    yield
    with psycopg.connect(test_database_url, autocommit=True) as connection:
        if scalar(connection, "SELECT to_regclass('public.source_mappings') IS NOT NULL"):
            connection.execute("DELETE FROM public.source_mappings")
        if scalar(connection, "SELECT to_regclass('public.matches') IS NOT NULL"):
            connection.execute("DELETE FROM public.matches")


def scalar(conn: Conn, query: LiteralString, params: tuple[Any, ...] = ()) -> Any:
    row = conn.execute(query, params).fetchone()
    assert row is not None
    return row[0]


def skip_without_real_pages() -> None:
    for file_name in PAGES.values():
        if not (SAMPLES / file_name).is_file():
            pytest.skip(f"real sample {file_name} is not in tests/fixtures/flashscore")


async def fetch_and_parse() -> dict[str, ParseResult[FixtureRecord]]:
    """Both real pages, served by `ReplayFetcher` and parsed by `parse_fixtures`."""
    results: dict[str, ParseResult[FixtureRecord]] = {}
    for league_key, file_name in PAGES.items():
        url = build_fixtures_url(league_key)
        selection = ReplaySelection(file_name=file_name)
        fetcher = ReplayFetcher(SAMPLES.parent, Source.FLASHSCORE, routes={url: selection})
        raw = await fetcher.fetch(FetchRequest(source=Source.FLASHSCORE, url=url, expect="html"))
        results[league_key] = parse_fixtures(raw, league_key)
    return results


async def normalized(
    db: Database, league_key: str, parsed: ParseResult[FixtureRecord]
) -> NormalizedFixtures:
    """Normalize with the matcher and the lookup read from the database (own connection)."""
    async with db.connection() as conn:
        matcher = await load_alias_matcher(conn)
        return await normalize_fixtures(
            parsed,
            league_key=league_key,
            league_ids=LEAGUE_IDS,
            matcher=matcher,
            lookup=DatabaseMatchLookup(conn),
            now=NOW,
        )


class CountingConnection:
    """Wraps an open connection and counts the cursors the repository opens (one per query)."""

    def __init__(self, inner: Connection) -> None:
        self._inner = inner
        self.statements = 0

    def cursor(self, *args: Any, **kwargs: Any) -> Any:
        self.statements += 1
        return self._inner.cursor(*args, **kwargs)

    def transaction(self) -> Any:
        return self._inner.transaction()


async def save_league(
    db: Database,
    league: NormalizedFixtures,
    *,
    at: datetime = SAVE_AT,
    statements: list[int] | None = None,
    wrap: Callable[[FixtureStore], FixtureStore] | None = None,
) -> SaveReport:
    """Save one league on a FRESH connection, so its transaction is a real one."""
    async with db.connection() as conn:
        counting = CountingConnection(conn)
        store: FixtureStore = DatabaseFixtureStore(cast(Connection, counting))
        if wrap is not None:
            store = wrap(store)
        report = await save_fixtures(store, league, now=at)
        if statements is not None:
            statements.append(counting.statements)
        return report


def match_rows(conn: Conn, league_id: str) -> list[tuple[Any, ...]]:
    """Every match of a league with its row version (xmin) and updated_at."""
    return conn.execute(
        "SELECT id, kickoff, status, home_score, away_score, updated_at, xmin::text "
        "FROM public.matches WHERE league_id = %s ORDER BY id",
        (league_id,),
    ).fetchall()


def mapping_rows(conn: Conn) -> list[tuple[Any, ...]]:
    """Every mapping with its row version (xmin): a rewritten row would differ."""
    return conn.execute(
        "SELECT source, kind, source_id, match_id, xmin::text "
        "FROM public.source_mappings ORDER BY source, kind, source_id"
    ).fetchall()


def test_save_real_samples_league_by_league_gives_one_row_and_one_mapping_each(
    migrated: Conn, run_with_db: Runner
) -> None:
    skip_without_real_pages()
    reports: dict[str, SaveReport] = {}
    statements: list[int] = []

    async def scenario(db: Database) -> None:
        parsed = await fetch_and_parse()
        for league_key, result in parsed.items():
            league = await normalized(db, league_key, result)
            assert len(league.to_save) == EXPECTED_FIXTURES[league_key]
            reports[league_key] = await save_league(db, league, statements=statements)

    run_with_db(scenario)
    for league_key, expected in EXPECTED_FIXTURES.items():
        report = reports[league_key]
        league_id = LEAGUE_IDS[league_key]
        assert report.inserted == expected
        assert (report.updated, report.unchanged, report.held) == (0, 0, ())
        assert report.mappings_added == expected
        assert len(match_rows(migrated, league_id)) == expected
        mapped = scalar(
            migrated,
            "SELECT count(*) FROM public.source_mappings AS s JOIN public.matches AS m "
            "ON m.id = s.match_id WHERE m.league_id = %s AND s.kind = 'match'",
            (league_id,),
        )
        assert mapped == expected
    most_per_match = scalar(
        migrated,
        "SELECT max(n) FROM (SELECT count(*) AS n FROM public.source_mappings "
        "WHERE kind = 'match' GROUP BY match_id) AS t",
    )
    assert most_per_match == 1
    without_team = scalar(
        migrated,
        "SELECT count(*) FROM public.matches AS m WHERE NOT EXISTS "
        "(SELECT 1 FROM public.teams AS t WHERE t.id = m.home_team_id) "
        "OR NOT EXISTS (SELECT 1 FROM public.teams AS t WHERE t.id = m.away_team_id)",
    )
    assert without_team == 0
    # The statements per league are the documented constant, whatever the league's size.
    assert statements == [FIRST_RUN_QUERIES, FIRST_RUN_QUERIES]
    assert all(number <= MAX_QUERIES_PER_LEAGUE for number in statements)


def test_save_a_second_identical_run_writes_nothing(migrated: Conn, run_with_db: Runner) -> None:
    skip_without_real_pages()
    second: dict[str, SaveReport] = {}
    statements: list[int] = []
    snapshots: dict[str, Any] = {}

    async def scenario(db: Database) -> None:
        parsed = await fetch_and_parse()
        for league_key, result in parsed.items():
            await save_league(db, await normalized(db, league_key, result))
        snapshots["before"] = (
            [match_rows(migrated, league_id) for league_id in LEAGUE_IDS.values()],
            mapping_rows(migrated),
        )
        for league_key, result in parsed.items():
            league = await normalized(db, league_key, result)
            second[league_key] = await save_league(
                db, league, at=LATER_SAVE_AT, statements=statements
            )

    run_with_db(scenario)
    for league_key, report in second.items():
        assert (report.inserted, report.updated, report.mappings_added) == (0, 0, 0)
        assert report.unchanged == EXPECTED_FIXTURES[league_key]
        assert report.held == ()
    after = (
        [match_rows(migrated, league_id) for league_id in LEAGUE_IDS.values()],
        mapping_rows(migrated),
    )
    # Same xmin (no new row version) and same updated_at for every match and every mapping.
    assert after == snapshots["before"]
    # A second run only reads: no write statement was run at all.
    assert statements == [READ_QUERIES, READ_QUERIES]


def test_save_a_changed_kickoff_updates_the_same_match_and_keeps_one_mapping(
    migrated: Conn, run_with_db: Runner
) -> None:
    skip_without_real_pages()
    seen: dict[str, Any] = {}

    async def scenario(db: Database) -> None:
        parsed = (await fetch_and_parse())[PREMIER_LEAGUE_KEY]
        await save_league(db, await normalized(db, PREMIER_LEAGUE_KEY, parsed))
        seen["before"] = match_rows(migrated, "premier-league")
        record = parsed.records[0]
        moved = record.model_copy(update={"kickoff": record.kickoff + timedelta(hours=3)})
        edited = replace(parsed, records=(moved, *parsed.records[1:]))
        league = await normalized(db, PREMIER_LEAGUE_KEY, edited)
        assert league.to_save[0].kickoff_changed is True
        seen["report"] = await save_league(db, league, at=LATER_SAVE_AT)
        seen["source_id"] = moved.match_id
        seen["kickoff"] = moved.kickoff

    run_with_db(scenario)
    report: SaveReport = seen["report"]
    assert (report.inserted, report.updated, report.mappings_added) == (0, 1, 0)
    assert report.unchanged == EXPECTED_FIXTURES[PREMIER_LEAGUE_KEY] - 1
    after = match_rows(migrated, "premier-league")
    assert len(after) == EXPECTED_FIXTURES[PREMIER_LEAGUE_KEY]
    # Only one row differs from before: the moved match (same id), with the new updated_at.
    changed = [row for row in after if row not in seen["before"]]
    assert len(changed) == 1
    assert changed[0][1] == seen["kickoff"]
    assert changed[0][5] == LATER_SAVE_AT
    linked = migrated.execute(
        "SELECT match_id FROM public.source_mappings WHERE source_id = %s", (seen["source_id"],)
    ).fetchall()
    assert linked == [(changed[0][0],)]


def test_save_an_unknown_team_fixture_is_held_and_not_saved(
    migrated: Conn, run_with_db: Runner
) -> None:
    skip_without_real_pages()
    seen: dict[str, Any] = {}

    async def scenario(db: Database) -> None:
        parsed = (await fetch_and_parse())[PREMIER_LEAGUE_KEY]
        record = parsed.records[0]
        unknown = record.model_copy(update={"home_team_name": "MADE UP Unknown United"})
        edited = replace(parsed, records=(unknown, *parsed.records[1:]))
        league = await normalized(db, PREMIER_LEAGUE_KEY, edited)
        seen["report"] = await save_league(db, league)
        seen["source_id"] = record.match_id

    run_with_db(scenario)
    report: SaveReport = seen["report"]
    assert len(report.held) == 1
    assert report.held[0].reason is HoldReason.FLAGS
    assert report.held[0].flag_codes == ("unknown_team",)
    assert report.held[0].source_match_id == seen["source_id"]
    assert report.inserted == EXPECTED_FIXTURES[PREMIER_LEAGUE_KEY] - 1
    assert len(match_rows(migrated, "premier-league")) == report.inserted
    mappings = scalar(
        migrated,
        "SELECT count(*) FROM public.source_mappings WHERE source_id = %s",
        (seen["source_id"],),
    )
    assert mappings == 0


def test_save_a_key_collision_on_made_up_data_is_held_and_nothing_is_overwritten(
    migrated: Conn, run_with_db: Runner
) -> None:
    skip_without_real_pages()
    seen: dict[str, Any] = {}

    async def scenario(db: Database) -> None:
        parsed = (await fetch_and_parse())[PREMIER_LEAGUE_KEY]
        await save_league(db, await normalized(db, PREMIER_LEAGUE_KEY, parsed))
        first = parsed.records[0]
        teams = migrated.execute(
            "SELECT m.home_team_id, m.away_team_id FROM public.matches AS m "
            "JOIN public.source_mappings AS s ON s.match_id = m.id WHERE s.source_id = %s",
            (first.match_id,),
        ).fetchone()
        assert teams is not None
        # MADE UP: another match already holds the same two teams at a kickoff two days later.
        target = first.kickoff + timedelta(days=2)
        migrated.execute(
            "INSERT INTO public.matches (id, league_id, kickoff, home_team_id, away_team_id, "
            "status, source, updated_at) VALUES ('made-up-blocker', 'premier-league', %s, %s, %s, "
            "'not_started', 'flashscore', %s)",
            (target, teams[0], teams[1], NOW),
        )
        seen["before"] = match_rows(migrated, "premier-league")
        moved = first.model_copy(update={"kickoff": target})
        edited = replace(parsed, records=(moved, *parsed.records[1:]))
        league = await normalized(db, PREMIER_LEAGUE_KEY, edited)
        seen["report"] = await save_league(db, league, at=LATER_SAVE_AT)

    run_with_db(scenario)
    report: SaveReport = seen["report"]
    assert [item.reason for item in report.held] == [HoldReason.KEY_CONFLICT]
    assert (report.inserted, report.updated, report.mappings_added) == (0, 0, 0)
    assert report.unchanged == EXPECTED_FIXTURES[PREMIER_LEAGUE_KEY] - 1
    # Every row, the blocker included, has the same version and updated_at as before.
    assert match_rows(migrated, "premier-league") == seen["before"]


class FailingMappings:
    """Passes everything to the real store, but gives the mapping insert an unknown match id."""

    def __init__(self, inner: FixtureStore) -> None:
        self._inner = inner

    def transaction(self) -> Any:
        return self._inner.transaction()

    async def read_state(self, *args: Any, **kwargs: Any) -> Any:
        return await self._inner.read_state(*args, **kwargs)

    async def insert_matches(self, *args: Any, **kwargs: Any) -> int:
        return await self._inner.insert_matches(*args, **kwargs)

    async def update_matches(self, *args: Any, **kwargs: Any) -> int:
        return await self._inner.update_matches(*args, **kwargs)

    async def add_mappings(self, source: Source, links: Any) -> int:
        # A real database error (foreign key): a mapping to a match that does not exist.
        broken = [(source_id, "made-up-missing-match") for source_id, _match_id in links]
        return await self._inner.add_mappings(source, broken)


def test_save_a_failing_write_leaves_that_league_unchanged(
    migrated: Conn, run_with_db: Runner
) -> None:
    skip_without_real_pages()
    errors: list[BaseException] = []

    async def scenario(db: Database) -> None:
        parsed = await fetch_and_parse()
        league = await normalized(db, PREMIER_LEAGUE_KEY, parsed[PREMIER_LEAGUE_KEY])
        try:
            await save_league(db, league, wrap=FailingMappings)
        except DatabaseConstraintError as error:
            errors.append(error)
        # The other league is saved normally afterwards: a failure never touches other leagues.
        other = await normalized(db, LA_LIGA_KEY, parsed[LA_LIGA_KEY])
        await save_league(db, other)

    run_with_db(scenario)
    assert len(errors) == 1
    # The matches were inserted BEFORE the mapping insert failed, and are gone again.
    assert match_rows(migrated, "premier-league") == []
    laliga = scalar(migrated, "SELECT count(*) FROM public.matches WHERE league_id = 'la-liga'")
    assert laliga == EXPECTED_FIXTURES[LA_LIGA_KEY]
