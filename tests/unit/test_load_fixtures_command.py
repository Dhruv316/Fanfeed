"""The `load_fixtures` command (A08b part 3) on fakes: no database, no network.

All data is MADE UP unless a test says it reads the REAL Flashscore samples (only READ; such a test
skips with a reason when a page is absent). The database URL in these tests is made up and holds a
secret marker; no output of the command may ever show it. The fake database, the fake adapter and
the in-memory store come from `tests/fakes`. Nothing here proves that PostgreSQL accepts the SQL:
that is `tests/integration/test_load_fixtures_command_integration.py`.
"""

import itertools
import os
import socket
import subprocess
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from fanfeed.config.settings import Settings
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import DatabaseUnavailableError, SourceBlockedError
from fanfeed.matching.alias_matcher import AliasMatcher
from fanfeed.pipeline.load_fixtures import FixturesAccess, StaticFixturesAccess
from fanfeed.pipeline.load_fixtures_command import (
    LEAGUE_KEYS,
    CommandOptions,
    Wiring,
    ascii_text,
    main,
    parse_options,
)
from fanfeed.sources.flashscore.config import (
    LA_LIGA_KEY,
    PREMIER_LEAGUE_KEY,
    build_fixtures_url,
)
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from tests.fakes.fixture_store import InMemoryFixtureStore
from tests.fakes.load_fakes import (
    FakeDatabase,
    FakeLeagueAdapter,
    StoreSequence,
    made_up_hooks,
)
from tests.fakes.made_up_fixtures import ALPHA, BETA, GAMMA, UNKNOWN, made_up_record, made_up_result

SECRET = "MADE-UP-SECRET-MARKER-7d41"
MADE_UP_URL = f"postgresql://made_up_user:{SECRET}@made-up-host.invalid:5432/made_up_db"
ENVIRON = {"DATABASE_URL": MADE_UP_URL}
RUN_AT = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"
SAMPLES = FIXTURES_DIR / "flashscore"
SRC = Path(__file__).resolve().parents[2] / "src"
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
REAL_COUNTS = {PREMIER_LEAGUE_KEY: 110, LA_LIGA_KEY: 120}
Outcomes = dict[str, ParseResult[FixtureRecord] | Exception]


class OpenableFakeDatabase(FakeDatabase):
    """The fake pool of the load tests, with the `open()` that the command calls."""

    def __init__(self) -> None:
        super().__init__()
        self.open_calls = 0

    async def open(self) -> None:
        self.open_calls += 1


def made_up_pages() -> Outcomes:
    return {
        PREMIER_LEAGUE_KEY: made_up_result(
            made_up_record("made-up-1", ALPHA, BETA, league=PREMIER_LEAGUE_KEY)
        ),
        LA_LIGA_KEY: made_up_result(made_up_record("made-up-2", ALPHA, GAMMA, league=LA_LIGA_KEY)),
    }


class Session:
    """One run of `main` on fakes. Collects everything that was printed."""

    def __init__(
        self,
        outcomes: Outcomes | None = None,
        *,
        store: InMemoryFixtureStore | None = None,
        matcher: AliasMatcher | None = None,
        samples_dir: Path = SAMPLES.parent,
        make_store: StoreSequence | None = None,
        summaries_error: Exception | None = None,
    ) -> None:
        self.store = store if store is not None else InMemoryFixtureStore()
        self.database = OpenableFakeDatabase()
        self.adapter = FakeLeagueAdapter(outcomes if outcomes is not None else made_up_pages())
        self.closed = 0
        self.live_calls = 0
        self.out: list[str] = []
        self.err: list[str] = []
        ticks = itertools.count(0)
        self.wiring = Wiring(
            database_factory=self._database,
            live_access_factory=self._access,
            samples_dir=samples_dir,
            hooks=made_up_hooks(
                self.store,
                matcher=matcher,
                make_store=make_store,
                summaries_error=summaries_error,
            ),
            timer=lambda: float(next(ticks)),
            now=lambda: RUN_AT,
        )

    def _database(self, settings: Settings) -> OpenableFakeDatabase:
        return self.database

    def _access(self, settings: Settings) -> FixturesAccess:
        self.live_calls += 1
        return StaticFixturesAccess(self.adapter, self._close)

    async def _close(self) -> None:
        self.closed += 1

    def run(self, *argv: str, environ: Mapping[str, str] | None = None) -> int:
        code = main(
            list(argv),
            ENVIRON if environ is None else environ,
            out=self.out.append,
            err=self.err.append,
            wiring=self.wiring,
        )
        return code

    @property
    def printed(self) -> str:
        return "\n".join(self.out)

    @property
    def printed_errors(self) -> str:
        return "\n".join(self.err)

    @property
    def everything(self) -> str:
        return self.printed + "\n" + self.printed_errors


def without_database_url() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if key != "DATABASE_URL"}


def python_path() -> str:
    """The import path for a child process: the source folder, then whatever is already set."""
    return os.pathsep.join([str(SRC), os.environ.get("PYTHONPATH", "")])


def have_real_pages() -> bool:
    return (
        all((SAMPLES / name).is_file() for name in PAGES.values())
        and (SAMPLES / "_notes.md").is_file()
    )


def skip_without_real_pages() -> None:
    if not have_real_pages():
        pytest.skip("the real Flashscore pages or _notes.md are not in tests/fixtures/flashscore")


# ---- options -----------------------------------------------------------------------------------


def test_made_up_defaults_are_both_leagues_in_write_mode_with_the_network() -> None:
    options = parse_options([])
    assert options == CommandOptions(LEAGUE_KEYS, False, False)
    assert LEAGUE_KEYS == (PREMIER_LEAGUE_KEY, LA_LIGA_KEY)


def test_made_up_league_is_repeatable_and_keeps_the_order_given() -> None:
    options = parse_options(["--league", LA_LIGA_KEY, "--league", PREMIER_LEAGUE_KEY])
    assert options.leagues == (LA_LIGA_KEY, PREMIER_LEAGUE_KEY)
    assert parse_options(["--league", LA_LIGA_KEY]).leagues == (LA_LIGA_KEY,)


def test_made_up_a_league_given_twice_runs_once() -> None:
    options = parse_options(["--league", LA_LIGA_KEY, "--league", LA_LIGA_KEY])
    assert options.leagues == (LA_LIGA_KEY,)


def test_made_up_an_unknown_league_is_a_clear_usage_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as stop:
        parse_options(["--league", "made-up-league"])
    assert stop.value.code == 2
    shown = capsys.readouterr().err
    assert "made-up-league" in shown
    assert PREMIER_LEAGUE_KEY in shown
    assert LA_LIGA_KEY in shown


def test_made_up_combined_flags() -> None:
    options = parse_options(["--dry-run", "--from-samples", "--league", PREMIER_LEAGUE_KEY])
    assert options == CommandOptions((PREMIER_LEAGUE_KEY,), True, True)
    assert options.mode.value == "dry_run"
    assert parse_options(["--from-samples"]).mode.value == "write"


def test_made_up_an_unknown_option_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        parse_options(["--made-up-option"])
    assert stop.value.code == 2
    assert "made-up-option" in capsys.readouterr().err


# ---- the database URL --------------------------------------------------------------------------


@pytest.mark.parametrize("environ", [{}, {"DATABASE_URL": ""}, {"DATABASE_URL": "   "}])
def test_made_up_a_missing_database_url_is_a_clear_error_and_nothing_runs(
    environ: dict[str, str],
) -> None:
    session = Session()
    code = session.run("--dry-run", environ=environ)
    assert code == 2
    assert "DATABASE_URL is not set" in session.printed_errors
    assert session.printed == ""
    assert (session.live_calls, session.database.open_calls, session.adapter.calls) == (0, 0, [])


def test_made_up_a_wrong_database_url_is_an_error_that_does_not_repeat_it() -> None:
    session = Session()
    bad = f"postgresql://made_up_user:{SECRET}@/made_up_db"  # no host: the settings refuse it
    code = session.run(environ={"DATABASE_URL": bad})
    assert code == 2
    assert "DATABASE_URL" in session.printed_errors
    assert SECRET not in session.everything
    assert session.database.open_calls == 0


def test_made_up_the_secret_is_in_no_output_on_success_failure_dry_run_and_crash() -> None:
    blocked = SourceBlockedError(Source.FLASHSCORE, f"made-up block, url {MADE_UP_URL}", status=403)
    crash = RuntimeError(f"driver said {SECRET} at {MADE_UP_URL}")
    scenarios: list[tuple[tuple[str, ...], Outcomes]] = [
        ((), made_up_pages()),  # success
        (("--dry-run",), made_up_pages()),  # dry-run
        ((), {**made_up_pages(), PREMIER_LEAGUE_KEY: blocked}),  # a league fails
        # an unexpected error that repeats the password and the whole URL
        ((), {**made_up_pages(), LA_LIGA_KEY: crash}),
    ]
    for argv, outcomes in scenarios:
        session = Session(outcomes)
        code = session.run(*argv)
        assert code in (0, 1)
        for piece in (SECRET, MADE_UP_URL, "made_up_user", "made-up-host.invalid"):
            assert piece not in session.everything, (argv, piece)


def test_made_up_the_secret_is_not_in_a_samples_error_either(tmp_path: Path) -> None:
    session = Session(samples_dir=tmp_path)
    code = session.run("--from-samples")
    assert code == 2
    assert SECRET not in session.everything


# ---- exit codes and the report -----------------------------------------------------------------


def test_made_up_all_leagues_ok_exits_0_and_prints_the_documented_fields() -> None:
    session = Session()
    assert session.run() == 0
    text = session.printed
    assert session.err == []
    for expected in (
        "FanFeed fixtures load: WRITE",
        f"League {PREMIER_LEAGUE_KEY}: SAVED",
        f"League {LA_LIGA_KEY}: SAVED",
        "inserted: 1",
        "updated: 0",
        "unchanged: 0",
        "mappings added: 1",
        "held: 0",
        "elapsed:",
        "Database after the run, UTC:",
        f"{PREMIER_LEAGUE_KEY}: 1 matches, earliest kickoff 2026-12-12 15:00 UTC",
        "latest kickoff 2026-12-12 15:00 UTC",
        "Total elapsed:",
        "RESULT: OK",
    ):
        assert expected in text, expected
    assert len(session.store.matches) == 2
    # The pool and the fetchers were closed, the pool was opened once.
    assert (session.database.open_calls, session.database.close_calls, session.closed) == (1, 1, 1)


def test_made_up_a_second_identical_run_reports_zero_inserts_and_zero_updates() -> None:
    store = InMemoryFixtureStore()
    Session(store=store).run()
    second = Session(store=store)
    assert second.run() == 0
    assert "inserted: 0" in second.printed
    assert "updated: 0" in second.printed
    assert "unchanged: 1" in second.printed
    assert "mappings added: 0" in second.printed


def test_made_up_one_league_failed_exits_1_and_the_other_league_is_still_saved() -> None:
    blocked = SourceBlockedError(Source.FLASHSCORE, "made-up block", status=403)
    session = Session({**made_up_pages(), PREMIER_LEAGUE_KEY: blocked})
    assert session.run() == 1
    text = session.printed
    assert f"League {PREMIER_LEAGUE_KEY}: FAILED" in text
    assert "[source] SourceBlockedError" in text
    assert f"League {LA_LIGA_KEY}: SAVED" in text
    assert f"RESULT: FAILED (leagues that failed: {PREMIER_LEAGUE_KEY})" in text
    assert len(session.store.matches) == 1


def test_made_up_held_items_are_reported_but_are_not_a_failure() -> None:
    pages = made_up_pages()
    pages[PREMIER_LEAGUE_KEY] = made_up_result(
        made_up_record("made-up-held-1", ALPHA, UNKNOWN, league=PREMIER_LEAGUE_KEY)
    )
    session = Session(pages)
    assert session.run() == 0
    text = session.printed
    assert "held: 1" in text
    assert "held items (source match id | teams | why):" in text
    assert f"- made-up-held-1 | {ALPHA} v {UNKNOWN} | flag: " in text
    assert "Held items in total: 1" in text
    assert "RESULT: OK" in text


def test_made_up_an_unexpected_error_stops_with_exit_1_and_no_traceback() -> None:
    pages = made_up_pages()
    pages[LA_LIGA_KEY] = RuntimeError("made-up bug")
    session = Session(pages)
    assert session.run() == 1
    assert "stopped by an error. RuntimeError: made-up bug" in session.printed_errors
    assert "Traceback" not in session.everything
    assert (session.database.close_calls, session.closed) == (1, 1)


def test_made_up_a_failed_summary_read_is_printed_and_does_not_change_the_exit_code() -> None:
    session = Session(summaries_error=DatabaseUnavailableError("made-up: summary cannot be read"))
    assert session.run() == 0
    assert "could not be read: [database] DatabaseUnavailableError" in session.printed


# ---- dry-run -----------------------------------------------------------------------------------


def test_made_up_dry_run_plans_and_writes_nothing() -> None:
    # Every store handed out for a dry-run league rejects writes: a write would fail the league.
    store = InMemoryFixtureStore()
    session = Session(store=store, make_store=StoreSequence(store, bad_calls={1, 2}))
    assert session.run("--dry-run") == 0
    text = session.printed
    assert "DRY RUN (nothing is written)" in text
    assert f"League {PREMIER_LEAGUE_KEY}: PLAN (nothing written)" in text
    assert "would insert: 1" in text
    assert "mappings would be added: 1" in text
    assert "Database now (nothing was written), UTC:" in text
    assert f"{PREMIER_LEAGUE_KEY}: 0 matches, earliest kickoff none, latest kickoff none" in text
    assert store.matches == {}
    assert (session.database.open_calls, session.database.close_calls) == (1, 1)


def test_made_up_dry_run_after_a_real_run_plans_nothing() -> None:
    store = InMemoryFixtureStore()
    Session(store=store).run()
    session = Session(store=store)
    assert session.run("--dry-run") == 0
    assert "would insert: 0" in session.printed
    assert "unchanged: 1" in session.printed


# ---- --from-samples ----------------------------------------------------------------------------


LOCAL_HOSTS = ("127.0.0.1", "::1", "localhost")


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Refuse every connection except to this computer itself.

    The loopback exception is needed on Windows: the event loop makes its internal socket pair by
    connecting to 127.0.0.1. Nothing else may connect, and no host name may be looked up.
    """
    original_connect = socket.socket.connect

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("the command reached the network")

    def connect(self: socket.socket, address: Any) -> None:
        host = address[0] if isinstance(address, tuple) else address
        if host not in LOCAL_HOSTS:
            refuse()
        original_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def test_real_samples_replay_never_uses_the_live_source_or_the_network(no_network: None) -> None:
    skip_without_real_pages()
    session = Session(matcher=AliasMatcher([]))  # empty alias table: every fixture is HELD
    assert session.run("--from-samples") == 0
    assert session.live_calls == 0  # the live source side was never even built
    assert session.adapter.calls == []
    text = session.printed
    assert "Pages from: saved samples (no network)" in text
    assert session.store.matches == {}
    # Each league got ITS page: the held counts are the parsed fixtures of that league.
    for key, count in REAL_COUNTS.items():
        league_block = text.split(f"League {key}:")[1].split("League ")[0]
        assert f"held: {count}" in league_block, key
    assert "<html" not in text
    assert "initialFeeds" not in text
    assert (session.database.open_calls, session.database.close_calls) == (1, 1)


def test_real_samples_one_league_only_asks_for_that_leagues_page(no_network: None) -> None:
    skip_without_real_pages()
    session = Session(matcher=AliasMatcher([]))
    assert session.run("--from-samples", "--dry-run", "--league", LA_LIGA_KEY) == 0
    assert f"League {LA_LIGA_KEY}:" in session.printed
    assert f"League {PREMIER_LEAGUE_KEY}:" not in session.printed
    assert f"held: {REAL_COUNTS[LA_LIGA_KEY]}" in session.printed


def test_made_up_a_missing_samples_folder_is_a_clear_error_and_the_database_is_not_opened(
    tmp_path: Path, no_network: None
) -> None:
    session = Session(samples_dir=tmp_path)  # MADE UP: an empty folder
    assert session.run("--from-samples") == 2
    assert "--from-samples: the samples folder 'flashscore' was not found" in session.printed_errors
    assert session.printed == ""
    assert (session.live_calls, session.database.open_calls) == (0, 0)


def test_made_up_a_samples_folder_without_notes_is_a_clear_error(tmp_path: Path) -> None:
    (tmp_path / "flashscore").mkdir()
    session = Session(samples_dir=tmp_path)
    assert session.run("--from-samples") == 2
    assert "_notes.md is missing" in session.printed_errors
    assert session.database.open_calls == 0


def test_made_up_a_league_without_a_saved_page_is_a_clear_error(tmp_path: Path) -> None:
    folder = tmp_path / "flashscore"
    folder.mkdir()
    page = "fixtures_na_20260101-000000.html"
    (folder / page).write_text("MADE UP page", encoding="utf-8")
    url = build_fixtures_url(PREMIER_LEAGUE_KEY)
    (folder / "_notes.md").write_text(f"## {page}\n- URL: {url}\n", encoding="utf-8")
    session = Session(samples_dir=tmp_path)
    assert session.run("--from-samples") == 2
    assert f"no saved Flashscore fixtures page for the league '{LA_LIGA_KEY}'" in (
        session.printed_errors
    )
    # The league that has a page is accepted: the made-up page cannot be parsed, so it FAILS (1),
    # typed and isolated, never reaching the network.
    other = Session(samples_dir=tmp_path)
    assert other.run("--from-samples", "--league", PREMIER_LEAGUE_KEY) == 1
    assert f"League {PREMIER_LEAGUE_KEY}: FAILED" in other.printed
    assert "[source]" in other.printed


# ---- plain output, import ----------------------------------------------------------------------


def test_made_up_output_is_plain_ascii() -> None:
    pages = made_up_pages()
    pages[PREMIER_LEAGUE_KEY] = made_up_result(
        made_up_record("made-up-held-2", "Atlético MADE UP", "Å 中 FC", league=PREMIER_LEAGUE_KEY)
    )
    session = Session(pages)
    session.run()
    session.printed.encode("ascii")  # raises if any character is outside ASCII
    assert "Atletico MADE UP" in session.printed
    assert ascii_text("café 中\n") == "cafe ??"


def test_the_module_has_no_import_time_side_effects() -> None:
    code = (
        "import socket, sys\n"
        "def refuse(*a, **k):\n"
        "    raise AssertionError('network at import time')\n"
        "socket.socket.connect = refuse\n"
        "socket.getaddrinfo = refuse\n"
        "import fanfeed.pipeline.load_fixtures as m1\n"
        "import fanfeed.pipeline.load_fixtures_command as m2\n"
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
    assert result.stdout == ""
    assert result.stderr == ""
    assert SECRET not in result.stdout + result.stderr


def test_the_python_m_entry_point_prints_usage_and_needs_no_database() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "fanfeed.pipeline.load_fixtures", "--help"],
        capture_output=True,
        text=True,
        env={**without_database_url(), "PYTHONPATH": python_path()},
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-500:]
    for option in ("--league", "--dry-run", "--from-samples"):
        assert option in result.stdout
