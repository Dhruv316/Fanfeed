"""The 365Scores team aliases on a real PostgreSQL (A18 step 4).

Runs only when TEST_DATABASE_URL is set (see conftest.py). The A08 tests are in
test_teams_integration.py and are not repeated here. Data: the REAL migrations, seed files and
samples (read only), and texts labeled MADE UP that exist only in the test database.
"""

import hashlib
import json
import shutil
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
import pytest

from fanfeed.db.migrate import apply_migrations, discover_migrations
from fanfeed.db.pool import Database
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import MigrationError
from fanfeed.matching import regenerate_team_seed
from fanfeed.matching.alias_loader import load_alias_matcher
from fanfeed.matching.alias_matcher import AliasMatcher, TeamMatch, UnknownTeam
from fanfeed.matching.alias_seed_reader import load_alias_seed
from fanfeed.matching.team_seed_reader import load_team_seed
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.flashscore.config import build_fixtures_url
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.scores365.fixtures_parser import parse_scores365_fixtures
from fanfeed.sources.scores365.request_config import SCORES365_REQUEST_CONFIG

Conn = psycopg.Connection[Any]
Runner = Callable[[Callable[[Database], Awaitable[None]]], None]

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = ROOT / "supabase" / "migrations"
FLASHSCORE = ROOT / "tests" / "fixtures" / "flashscore"
SCORES365 = ROOT / "tests" / "fixtures" / "scores365"
ALIAS_MIGRATION = "20261224120000_seed_scores365_team_aliases"
# The UNRESOLVED list of docs/BUILD_LOG.md, "A18 step 2": empty.
UNRESOLVED: frozenset[str] = frozenset()
CROSS_CHECKED_GAMES = 37
# Their `startTime` is wrong (docs/BUILD_LOG.md, "A17a step 1").
STATISTICS_ANSWERS = frozenset(
    {
        "match_detail_live_20261129-164915-2.json",
        "match_detail_finished_20261211-103835-2.json",
        "match_detail_finished_20261211-104132.json",
    }
)


def quiet(_line: str) -> None:
    return None


def apply(url: str, directory: Path) -> int:
    return apply_migrations(url, directory, connect_timeout_seconds=5, say=quiet)


def older_migrations(folder: Path) -> Path:
    """A copy of the migrations that come before the 365Scores alias migration."""
    for migration in discover_migrations(MIGRATIONS_DIR):
        if migration.path.stem < ALIAS_MIGRATION:
            shutil.copy(migration.path, folder / migration.path.name)
    return folder


def teams_and_flashscore_rows(conn: Conn) -> tuple[list[Any], list[Any]]:
    teams = conn.execute("SELECT id, name, xmin::text FROM public.teams ORDER BY id")
    aliases = conn.execute(
        "SELECT alias, team_id, xmin::text FROM public.team_aliases "
        "WHERE source = 'flashscore' ORDER BY alias"
    )
    return teams.fetchall(), aliases.fetchall()


def scores365_rows(conn: Conn) -> list[tuple[Any, ...]]:
    return conn.execute(
        "SELECT source, alias, team_id, xmin::text FROM public.team_aliases "
        "WHERE source = 'scores365' ORDER BY alias"
    ).fetchall()


def sample_hashes() -> dict[Path, str]:
    return {
        path: hashlib.sha256(path.read_bytes()).hexdigest()
        for folder in (FLASHSCORE, SCORES365)
        for path in folder.glob("*")
        if path.is_file()
    }


@pytest.fixture(scope="module", autouse=True)
def samples_unchanged() -> Iterator[None]:
    before = sample_hashes()
    yield
    assert sample_hashes() == before


def game_objects(node: object) -> Iterator[dict[str, Any]]:
    """Every game object of our leagues at any depth of a 365Scores answer."""
    ours = {int(league.competition_id) for league in SCORES365_REQUEST_CONFIG.leagues}
    if isinstance(node, dict):
        if "homeCompetitor" in node and node.get("competitionId") in ours:
            yield node
        for value in node.values():
            yield from game_objects(value)
    elif isinstance(node, list):
        for value in node:
            yield from game_objects(value)


def parse_365(body: bytes) -> tuple[FixtureRecord, ...]:
    raw = RawResponse(
        source=Source.SCORES365,
        url="https://made-up.invalid/",
        status=200,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=datetime(2026, 12, 11, 10, 0, tzinfo=UTC),
        elapsed_ms=0,
    )
    return parse_scores365_fixtures(raw).records


def scores365_records() -> list[tuple[str, FixtureRecord]]:
    """(file name, record) of every game of our leagues in the real samples."""
    paths = sorted(SCORES365.glob("*.json"))
    if not paths:
        pytest.skip("no real samples in tests/fixtures/scores365")
    found: list[tuple[str, FixtureRecord]] = []
    for path in paths:
        body = path.read_bytes()
        data = json.loads(body)
        listed: list[object] = []
        records: list[FixtureRecord] = []
        if isinstance(data.get("games"), list):
            listed = data["games"]
            records.extend(parse_365(body))
        for game in game_objects(data):
            if game not in listed:
                records.extend(parse_365(json.dumps({"games": [game]}).encode("utf-8")))
        found.extend((path.name, record) for record in records)
    return found


async def flashscore_records() -> list[FixtureRecord]:
    records: list[FixtureRecord] = []
    for league_key, name in regenerate_team_seed.SAMPLE_PAGES.items():
        if not (FLASHSCORE / name).is_file():
            pytest.skip(f"real sample {name} is not in tests/fixtures/flashscore")
        url = build_fixtures_url(league_key)
        routes = {url: ReplaySelection(file_name=name)}
        fetcher = ReplayFetcher(FLASHSCORE.parent, Source.FLASHSCORE, routes=routes)
        raw = await fetcher.fetch(FetchRequest(source=Source.FLASHSCORE, url=url, expect="html"))
        records.extend(parse_fixtures(raw, league_key).records)
    return records


def with_matcher(run: Runner, check: Callable[[AliasMatcher], Awaitable[None]]) -> None:
    async def scenario(db: Database) -> None:
        async with db.connection() as conn:
            matcher = await load_alias_matcher(conn)
        await check(matcher)

    run(scenario)


def test_the_alias_migration_leaves_the_a08_rows_as_they_were(
    conn: Conn, test_database_url: str, tmp_path: Path
) -> None:
    apply(test_database_url, older_migrations(tmp_path))
    before = teams_and_flashscore_rows(conn)
    assert scores365_rows(conn) == []
    # The alias migration and the later index migration (A18a step 3).
    assert apply(test_database_url, MIGRATIONS_DIR) == 2
    assert teams_and_flashscore_rows(conn) == before
    seed = load_team_seed()
    assert {(team_id, name) for team_id, name, _ in before[0]} == {
        (team.flashscore_team_id, team.name) for team in seed
    }
    assert {(alias, team_id) for alias, team_id, _ in before[1]} == {
        (team.name, team.flashscore_team_id) for team in seed
    }


def test_the_scores365_rows_equal_the_seed_data_file(migrated_twice: Conn) -> None:
    seed = load_alias_seed()
    rows = scores365_rows(migrated_twice)
    assert len(rows) == len(seed) == 40
    assert {(source, alias, team_id) for source, alias, team_id, _ in rows} == {
        ("scores365", row.alias, row.team_id) for row in seed
    }


def test_a_second_run_of_the_runner_writes_nothing(migrated: Conn, test_database_url: str) -> None:
    before = (teams_and_flashscore_rows(migrated), scores365_rows(migrated))
    assert apply(test_database_url, MIGRATIONS_DIR) == 0
    assert (teams_and_flashscore_rows(migrated), scores365_rows(migrated)) == before


def test_every_real_365scores_team_matches_through_the_database(
    migrated_twice: Conn, run_with_db: Runner
) -> None:
    records = [record for _, record in scores365_records()]
    teams: dict[str, set[str]] = {}

    async def check(matcher: AliasMatcher) -> None:
        unknown: set[str] = set()
        for record in records:
            for name in (record.home_team_name, record.away_team_name):
                found = matcher.match(Source.SCORES365, name)
                if isinstance(found, TeamMatch):
                    teams.setdefault(record.league_name, set()).add(found.team_id)
                else:
                    unknown.add(name)
        assert unknown == UNRESOLVED
        for name in (*UNRESOLVED, "MADE UP United"):
            assert matcher.match(Source.SCORES365, name) == UnknownTeam(Source.SCORES365, name)

    with_matcher(run_with_db, check)
    assert {league: len(ids) for league, ids in teams.items()} == {
        "premier-league": 20,
        "la-liga": 20,
    }


def test_the_kickoff_cross_check_agrees_on_database_data(
    migrated_twice: Conn, run_with_db: Runner
) -> None:
    records = scores365_records()
    agreed: set[str] = set()
    disagreed: set[str] = set()

    async def check(matcher: AliasMatcher) -> None:
        def pair(source: Source, record: FixtureRecord) -> tuple[str, str]:
            home = matcher.match(source, record.home_team_name)
            away = matcher.match(source, record.away_team_name)
            assert isinstance(home, TeamMatch) and isinstance(away, TeamMatch)
            return home.team_id, away.team_id

        fixtures: dict[tuple[str, datetime], set[tuple[str, str]]] = {}
        for fixture in await flashscore_records():
            key = (fixture.league_name, fixture.kickoff)
            fixtures.setdefault(key, set()).add(pair(Source.FLASHSCORE, fixture))
        for file_name, record in records:
            pairs = fixtures.get((record.league_name, record.kickoff))
            if file_name in STATISTICS_ANSWERS or pairs is None:
                continue
            target = agreed if pair(Source.SCORES365, record) in pairs else disagreed
            target.add(record.match_id)

    with_matcher(run_with_db, check)
    print(f"CROSS-CHECK agreed={len(agreed)} disagreed={len(disagreed)}")
    assert disagreed == set()
    assert len(agreed) == CROSS_CHECKED_GAMES


@pytest.mark.parametrize(
    ("alias", "team_id", "error"),
    [
        ("MADE UP Name", "made-up-no-team", psycopg.errors.ForeignKeyViolation),
        ("Arsenal", "hA1Zm19f", psycopg.errors.UniqueViolation),
        ("Arsenal", "W00wmLO0", psycopg.errors.UniqueViolation),
    ],
)
def test_the_database_rejects_a_bad_scores365_alias(
    migrated: Conn, alias: str, team_id: str, error: type[psycopg.Error]
) -> None:
    before = scores365_rows(migrated)
    with pytest.raises(error):
        migrated.execute(
            "INSERT INTO public.team_aliases (source, alias, team_id) VALUES ('scores365', %s, %s)",
            (alias, team_id),
        )
    assert scores365_rows(migrated) == before


def test_a_scores365_alias_never_changes_flashscore_matching(
    migrated: Conn, run_with_db: Runner
) -> None:
    ids = {team.name: team.flashscore_team_id for team in load_team_seed()}
    # MADE UP wrong row: a Flashscore spelling, stored for scores365 on ANOTHER team.
    migrated.execute(
        "INSERT INTO public.team_aliases (source, alias, team_id) "
        "VALUES ('scores365', 'Ath Bilbao', %s)",
        (ids["Arsenal"],),
    )

    async def check(matcher: AliasMatcher) -> None:
        flashscore = matcher.match(Source.FLASHSCORE, "Ath Bilbao")
        other = matcher.match(Source.SCORES365, "Ath Bilbao")
        assert isinstance(flashscore, TeamMatch) and flashscore.team_id == ids["Ath Bilbao"]
        assert isinstance(other, TeamMatch) and other.team_id == ids["Arsenal"]

    try:
        with_matcher(run_with_db, check)
    finally:
        migrated.execute("DELETE FROM public.team_aliases WHERE alias = 'Ath Bilbao'")


def test_the_migration_fails_clearly_when_an_official_team_is_missing(
    conn: Conn, test_database_url: str, tmp_path: Path
) -> None:
    older = apply(test_database_url, older_migrations(tmp_path))
    # TEST SETUP: remove one official team (and its alias) from this scratch database.
    team_id = load_alias_seed()[0].team_id
    conn.execute("DELETE FROM public.team_aliases WHERE team_id = %s", (team_id,))
    conn.execute("DELETE FROM public.teams WHERE id = %s", (team_id,))
    with pytest.raises(MigrationError) as info:
        apply(test_database_url, MIGRATIONS_DIR)
    assert ALIAS_MIGRATION in str(info.value)
    assert scores365_rows(conn) == []
    applied = conn.execute("SELECT count(*) FROM fanfeed_internal.applied_migrations").fetchone()
    assert applied == (older,)  # neither the alias migration nor a later one
    print(f"MISSING TEAM: {info.value}")
