"""The `load_fixtures` command (A08b part 3) on a real PostgreSQL.

Runs only when TEST_DATABASE_URL is set (see conftest.py). Each test starts from an empty database
to which the REAL migrations are applied (the `migrated` fixture). The command logic (`main`) is
called with `--from-samples`, so the REAL Flashscore pages in tests/fixtures/flashscore (read only)
are replayed and nothing reaches the network. A test that needs them skips with a reason when a
page or `_notes.md` is absent. Every test name has `command` in it (`-k "command"`).

The last test is a MEASUREMENT, not a check of behavior: it prints its numbers (run pytest with
`-s` to see them) and asserts only that the second run writes nothing.
"""

import hashlib
import time
import tracemalloc
from collections.abc import Callable, Iterator
from datetime import UTC
from pathlib import Path
from typing import Any, LiteralString

import psycopg
import pytest

from fanfeed.pipeline.load_fixtures_command import main
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY

Conn = psycopg.Connection[Any]

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = ROOT / "supabase" / "migrations"
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
PAGES = (
    "fixtures_na_20261129-091451.html",
    "fixtures_na_20261130-202219.html",
)
KEYS = (PREMIER_LEAGUE_KEY, LA_LIGA_KEY)
# The numbers that the A08b part 1 and part 2 integration tests expect for the same real pages.
EXPECTED_FIXTURES = {PREMIER_LEAGUE_KEY: 110, LA_LIGA_KEY: 120}
Run = tuple[int, str, str]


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


@pytest.fixture
def command(test_database_url: str) -> Callable[..., Run]:
    """Run the command logic against the test database: (exit code, stdout, stderr)."""

    def run(*argv: str) -> Run:
        out: list[str] = []
        err: list[str] = []
        code = main(
            list(argv),
            {"DATABASE_URL": test_database_url},
            out=out.append,
            err=err.append,
        )
        shown = "\n".join(out + err)
        assert test_database_url not in shown  # the URL is never printed
        return code, "\n".join(out), "\n".join(err)

    return run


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


def stored_summary_line(conn: Conn, league_id: str) -> str:
    """The summary line of the report, built from the database itself."""
    row = conn.execute(
        "SELECT count(*), min(kickoff), max(kickoff) FROM public.matches WHERE league_id = %s",
        (league_id,),
    ).fetchone()
    assert row is not None

    def shown(value: Any) -> str:
        return "none" if value is None else value.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")

    return (
        f"  {league_id}: {row[0]} matches, earliest kickoff {shown(row[1])}, "
        f"latest kickoff {shown(row[2])}"
    )


def test_command_from_samples_writes_both_leagues_and_a_second_run_changes_nothing(
    migrated: Conn, command: Callable[..., Run]
) -> None:
    skip_without_real_pages()
    code, text, err = command("--from-samples")
    assert (code, err) == (0, "")
    assert "RESULT: OK" in text
    for key in KEYS:
        count = EXPECTED_FIXTURES[key]
        block = text.split(f"League {key}:")[1].split("League ")[0]
        assert f"inserted: {count}" in block
        assert f"mappings added: {count}" in block
        assert "held: 0" in block
        # Rows per league equal the normalized fixtures, and the printed summary equals the table.
        assert (
            scalar(migrated, "SELECT count(*) FROM public.matches WHERE league_id = %s", (key,))
            == count
        )
        assert stored_summary_line(migrated, key) in text
    after_first = row_versions(migrated)

    code, text, err = command("--from-samples")
    assert (code, err) == (0, "")
    for key in KEYS:
        block = text.split(f"League {key}:")[1].split("League ")[0]
        assert "inserted: 0   updated: 0" in block
        assert "mappings added: 0" in block
        assert f"unchanged: {EXPECTED_FIXTURES[key]}" in block
        assert stored_summary_line(migrated, key) in text
    # The proof of "nothing changed": the same row versions (xmin) and updated_at as before, even
    # though the second run used a later real clock.
    assert row_versions(migrated) == after_first


def test_command_dry_run_on_a_fresh_database_writes_zero_rows(
    migrated: Conn, command: Callable[..., Run]
) -> None:
    skip_without_real_pages()
    code, text, err = command("--from-samples", "--dry-run")
    assert (code, err) == (0, "")
    assert row_versions(migrated) == ([], [])  # zero rows in matches and in source_mappings
    assert "DRY RUN (nothing is written)" in text
    for key in KEYS:
        block = text.split(f"League {key}:")[1].split("League ")[0]
        assert f"would insert: {EXPECTED_FIXTURES[key]}" in block
        assert f"{key}: 0 matches, earliest kickoff none, latest kickoff none" in text
    # What the dry-run planned is what the real run then does.
    code, text, err = command("--from-samples")
    assert (code, err) == (0, "")
    for key in KEYS:
        assert f"inserted: {EXPECTED_FIXTURES[key]}" in text


def test_command_one_league_only_touches_that_league(
    migrated: Conn, command: Callable[..., Run]
) -> None:
    skip_without_real_pages()
    code, _text, err = command("--from-samples", "--league", LA_LIGA_KEY)
    assert (code, err) == (0, "")
    leagues = {row[0] for row in migrated.execute("SELECT DISTINCT league_id FROM public.matches")}
    assert leagues == {LA_LIGA_KEY}


class StatementCounter:
    """Counts the statements that psycopg runs through `AsyncCursor.execute` (empty ones, such as
    the pool's health check, are not counted)."""

    def __init__(self) -> None:
        self.count = 0


def test_command_measurement_of_a_full_from_samples_load(
    migrated: Conn,
    command: Callable[..., Run],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """MEASUREMENT. Prints time, peak memory, statements and rows for three runs."""
    skip_without_real_pages()
    counter = StatementCounter()
    original = psycopg.AsyncCursor.execute

    async def counting_execute(self: Any, query: Any, *args: Any, **kwargs: Any) -> Any:
        if query:
            counter.count += 1
        return await original(self, query, *args, **kwargs)

    monkeypatch.setattr(psycopg.AsyncCursor, "execute", counting_execute)
    lines: list[str] = []

    def measured(label: str, *argv: str) -> None:
        counter.count = 0
        tracemalloc.start()
        started = time.perf_counter()
        code, _text, err = command(*argv)
        seconds = time.perf_counter() - started
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        rows = scalar(migrated, "SELECT count(*) FROM public.matches")
        assert (code, err) == (0, "")
        lines.append(
            f"MEASURED {label}: {seconds:.2f} s, peak {peak / 1_000_000:.1f} MB (tracemalloc), "
            f"{counter.count} statements, rows in matches afterwards {rows}"
        )

    measured("league premier-league, first run", "--from-samples", "--league", PREMIER_LEAGUE_KEY)
    measured("league la-liga, first run", "--from-samples", "--league", LA_LIGA_KEY)
    migrated.execute("DELETE FROM public.source_mappings")
    migrated.execute("DELETE FROM public.matches")
    measured("both leagues, first run", "--from-samples")
    first = row_versions(migrated)
    measured("both leagues, second run", "--from-samples")
    assert row_versions(migrated) == first  # the second run wrote nothing
    with capsys.disabled():
        print()
        print("\n".join(lines))
