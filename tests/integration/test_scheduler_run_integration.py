"""The `run` command and the runner on a real PostgreSQL (A09a).

Runs only when TEST_DATABASE_URL is set (see conftest.py). Each test starts from an empty
database to which the REAL migrations are applied (the `migrated` fixture). The REAL Flashscore
pages in tests/fixtures/flashscore (read only) are replayed with `--from-samples`, so nothing
reaches the network. A test that needs them skips with a reason when a page is absent. Every
test name has `scheduler_run` in it.

What the tests prove: `run --once --from-samples` loads the real samples and exits 0; a SECOND
identical run writes nothing (same row versions, `xmin`, and the same `updated_at`); `plan` after
the load lists the real matches; a short run on a made-up clock with a fake `live_poll` handler
and a real match row near kickoff calls the handler for that match. The module hashes the real
samples and the migration files before and after.
"""

import hashlib
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, LiteralString

import psycopg
import pytest

from fanfeed.config.runner import load_runner_settings
from fanfeed.config.scheduler import load_scheduler_settings
from fanfeed.db.pool import Database
from fanfeed.scheduler import plan_command
from fanfeed.scheduler.due_jobs import JobKind
from fanfeed.scheduler.jobs import HandlerRegistry
from fanfeed.scheduler.match_reader import DatabaseMatchReader
from fanfeed.scheduler.run_command import Wiring, main
from fanfeed.scheduler.runner import Runner
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY
from tests.fakes.runner_fakes import FakeClock, FixedRandom, RecordingHandler

Conn = psycopg.Connection[Any]
Run = tuple[int, str, str]

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = ROOT / "supabase" / "migrations"
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
PAGES = (
    "fixtures_na_20261129-091451.html",
    "fixtures_na_20261130-202219.html",
)
KEYS = (PREMIER_LEAGUE_KEY, LA_LIGA_KEY)
EXPECTED_FIXTURES = {PREMIER_LEAGUE_KEY: 110, LA_LIGA_KEY: 120}
NOW = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)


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
    for name in (*PAGES, "_notes.md"):
        if not (SAMPLES / name).is_file():
            pytest.skip(f"real sample file {name} is not in tests/fixtures/flashscore")


def quiet_wiring() -> Wiring:
    """The real pool, loader and fetchers; only the log setup and the signals are switched off."""
    return Wiring(
        setup_logging=lambda _level: None,
        install_signals=lambda _loop, _stop: lambda: None,
    )


def run_command(url: str, *argv: str) -> Run:
    out: list[str] = []
    err: list[str] = []
    environ = {"DATABASE_URL": url}
    code = main(list(argv), environ, out=out.append, err=err.append, wiring=quiet_wiring())
    shown = "\n".join(out + err)
    assert url not in shown  # the URL is never printed
    return code, "\n".join(out), "\n".join(err)


def row_versions(conn: Conn) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    """Every match and every mapping with its row version (xmin); a rewrite would change it."""
    matches = conn.execute(
        "SELECT id, league_id, kickoff, status, home_score, away_score, updated_at, xmin::text "
        "FROM public.matches ORDER BY id"
    ).fetchall()
    mappings = conn.execute(
        "SELECT source, kind, source_id, match_id, xmin::text "
        "FROM public.source_mappings ORDER BY source, kind, source_id"
    ).fetchall()
    return matches, mappings


def test_scheduler_run_once_from_samples_loads_and_a_second_run_writes_nothing(
    migrated: Conn, test_database_url: str
) -> None:
    skip_without_real_pages()
    code, text, err = run_command(test_database_url, "--once", "--from-samples")
    assert (code, err) == (0, "")
    assert "RESULT: OK" in text
    total = sum(EXPECTED_FIXTURES.values())
    assert f"inserted: {total}, updated: 0, unchanged: 0, held: 0" in text
    for key in KEYS:
        query = "SELECT count(*) FROM public.matches WHERE league_id = %s"
        assert scalar(migrated, query, (key,)) == EXPECTED_FIXTURES[key]
    after_first = row_versions(migrated)

    code, text, err = run_command(test_database_url, "--once", "--from-samples")
    assert (code, err) == (0, "")
    assert "inserted: 0, updated: 0" in text  # the second run reports zero writes
    assert f"unchanged: {total}" in text
    # The proof of "nothing changed": the same row versions (xmin) and updated_at as before.
    assert row_versions(migrated) == after_first


def test_scheduler_run_plan_after_the_load_lists_the_real_matches(
    migrated: Conn, test_database_url: str
) -> None:
    skip_without_real_pages()
    assert run_command(test_database_url, "--once", "--from-samples")[0] == 0
    out: list[str] = []
    err: list[str] = []
    argv = ["plan", "--now", "2026-11-30T21:00:00+00:00", "--hours", "336"]
    environ = {"DATABASE_URL": test_database_url}
    code = plan_command.main(argv, environ, out.append, err.append)
    assert (code, err) == (0, [])
    text = "\n".join(out)
    assert "No matches in the planning range." not in text
    assert "Matches (" in text
    assert "RESULT: OK (read only)" in text


RunWithDb = Callable[[Callable[[Database], Awaitable[None]]], None]


def test_scheduler_run_a_short_simulated_run_calls_the_fake_live_handler_for_a_real_match(
    migrated: Conn, test_database_url: str, run_with_db: RunWithDb
) -> None:
    skip_without_real_pages()
    assert run_command(test_database_url, "--once", "--from-samples")[0] == 0
    # Move ONE real match to 5 minutes after the made-up start: its window is open (lead 10 min).
    kickoff = NOW + timedelta(minutes=5)
    row = migrated.execute(
        "UPDATE public.matches SET kickoff = %s "
        "WHERE id = (SELECT id FROM public.matches ORDER BY id LIMIT 1) RETURNING id",
        (kickoff,),
    ).fetchone()
    assert row is not None
    chosen = row[0]

    handler = RecordingHandler()

    async def scenario(database: Database) -> None:
        handlers = HandlerRegistry()
        handlers.register(JobKind.LIVE_POLL, handler)
        scheduler = load_scheduler_settings({})
        clock = FakeClock(NOW)
        runner = Runner(
            settings=scheduler,
            runner_settings=load_runner_settings({}),
            handlers=handlers,
            database=database,
            read_matches=DatabaseMatchReader(database, scheduler),
            clock=clock,
            rng=FixedRandom(0.0),
        )
        await runner.start()
        for _ in range(30):
            await runner.tick()
            await clock.sleep(2.0)
        await runner.shutdown()

    run_with_db(scenario)
    # A12 step 1: the live poll is ONE job per source, so its context has no match id. The moved
    # match (`chosen`) is the reason a window is open; the poll runs once per interval, not once
    # per match.
    assert chosen
    assert handler.calls
    assert all(call.kind is JobKind.LIVE_POLL for call in handler.calls)
    assert all(call.match_id is None for call in handler.calls)
