"""The `run` command (A09a): options, exit codes, no network, no secret on the screen.

Offline. The pool, the source side, the loader, the clock and the signals are made-up stand-ins
(`Wiring`). Nothing reaches a network or a database.
"""

from collections.abc import Callable
from pathlib import Path

import pytest

from fanfeed.config.settings import Settings
from fanfeed.pipeline.load_fixtures import FixturesAccess, LoadMode
from fanfeed.scheduler import run_command
from fanfeed.scheduler.run_command import Wiring, final_lines, parse_minutes, parse_options
from tests.fakes.runner_fakes import START, FakeClock, FixedRandom
from tests.unit.test_fixtures_job import (
    ONE,
    TWO,
    FakeAccess,
    FakeLoader,
    FakePool,
    failed,
    result_of,
    saved,
)

URL = "postgresql://made-up-user:MADE-UP-PASSWORD@made-up-host.invalid:5432/made_up_db"
ENV = {"DATABASE_URL": URL}
ROOT = Path(__file__).resolve().parents[2]


class OpenablePool(FakePool):
    def __init__(self) -> None:
        super().__init__()
        self.open_calls = 0

    async def open(self) -> None:
        self.open_calls += 1


class Session:
    """One run of the command with made-up parts. Keeps what was printed."""

    def __init__(self, loader: FakeLoader, **wiring: object) -> None:
        self.out: list[str] = []
        self.err: list[str] = []
        self.pool = OpenablePool()
        self.access = FakeAccess()
        self.loader = loader
        self.live_calls = 0
        self.signals_installed = 0
        defaults: dict[str, object] = {
            "database_factory": lambda _settings: self.pool,
            "live_access_factory": self._live,
            "loader": loader,
            "clock": FakeClock(),
            "rng": FixedRandom(0.0),
            "install_signals": self._signals,
            "setup_logging": lambda _level: None,
        }
        defaults.update(wiring)
        self.wiring = Wiring(**defaults)  # type: ignore[arg-type]

    def _live(self, _settings: Settings) -> FixturesAccess:
        self.live_calls += 1
        return self.access

    def _signals(self, _loop: object, _on_stop: Callable[[], None]) -> Callable[[], None]:
        self.signals_installed += 1
        return lambda: None

    def run(self, *argv: str, environ: dict[str, str] | None = None) -> int:
        code = run_command.main(
            list(argv),
            ENV if environ is None else environ,
            out=self.out.append,
            err=self.err.append,
            wiring=self.wiring,
        )
        shown = "\n".join(self.out + self.err)
        for secret in (URL, "MADE-UP-PASSWORD", "made-up-user", "made-up-host.invalid"):
            assert secret not in shown
        return code


def good_loader() -> FakeLoader:
    return FakeLoader(result_of(saved(ONE, 3, 0, 0), saved(TWO, 4, 0, 0)))


def bad_loader() -> FakeLoader:
    return FakeLoader(result_of(failed(ONE), saved(TWO, 4, 0, 0)))


# ---- options ------------------------------------------------------------------------------------


def test_options_are_parsed() -> None:
    assert parse_options([]).once is False
    assert parse_options(["--once", "--from-samples"]).from_samples is True
    assert parse_options(["--duration-min", "3"]).duration_min == 3.0


def test_bad_minutes_are_rejected_with_a_clear_text() -> None:
    for text in ("0", "-1", "nan", "inf", "1e3", "abc", "", "20000"):
        with pytest.raises(ValueError):
            parse_minutes(text)
    assert parse_minutes(" 2.5 ") == 2.5


def test_once_and_duration_cannot_be_combined() -> None:
    with pytest.raises(SystemExit) as caught:
        parse_options(["--once", "--duration-min", "3"])
    assert caught.value.code == 2


# ---- exit codes ---------------------------------------------------------------------------------


def test_once_exits_0_when_no_job_failed_and_prints_the_counts() -> None:
    session = Session(good_loader())
    assert session.run("--once") == 0
    text = "\n".join(session.out)
    assert "running once" in text
    assert "job fixtures_refresh: started 1, ok 1, failed 0" in text
    assert "inserted: 7, updated: 0, unchanged: 0, held: 0" in text
    assert "RESULT: OK" in text
    assert session.err == []
    assert session.live_calls == 1  # the source side is built ONCE
    assert session.pool.open_calls == 1
    assert len(session.loader.calls) == 1
    assert session.loader.calls[0]["mode"] is LoadMode.WRITE
    assert session.signals_installed == 1


def test_once_exits_1_when_a_job_failed_and_the_other_leagues_counts_remain() -> None:
    session = Session(bad_loader())
    assert session.run("--once") == 1
    text = "\n".join(session.out)
    assert "RESULT: 1 job run(s) failed" in text
    assert "inserted: 4" in text
    assert "SourceBlockedError" in text


def test_duration_runs_for_the_made_up_time_and_exits_0_with_a_summary() -> None:
    clock = FakeClock()
    session = Session(good_loader(), clock=clock)
    assert session.run("--duration-min", "3") == 0
    assert "for 3 minutes" in "\n".join(session.out)
    assert "FanFeed scheduler stopped." in session.out
    assert 180 <= (clock.now() - START).total_seconds() <= 184


def test_the_pool_and_the_fetchers_are_closed_at_the_end() -> None:
    session = Session(good_loader())
    session.run("--once")
    assert session.pool.close_calls == 1
    assert session.access.close_calls == 1


# ---- no network, secrets, usage -----------------------------------------------------------------


def test_from_samples_never_builds_the_live_fetchers() -> None:
    if not (ROOT / "tests" / "fixtures" / "flashscore" / "_notes.md").is_file():
        pytest.skip("the real Flashscore samples are not in tests/fixtures/flashscore")

    def refuse(_settings: Settings) -> FixturesAccess:
        raise AssertionError("the live fetchers were built with --from-samples")

    session = Session(good_loader(), live_access_factory=refuse)
    assert session.run("--once", "--from-samples") == 0
    assert "saved samples (no network)" in "\n".join(session.out)


def test_from_samples_with_a_missing_folder_is_a_usage_error(tmp_path: Path) -> None:
    session = Session(good_loader(), samples_dir=tmp_path)
    assert session.run("--once", "--from-samples") == 2
    assert "samples folder" in "\n".join(session.err)
    assert session.loader.calls == []


def test_a_missing_database_url_is_a_clear_error_and_nothing_runs() -> None:
    session = Session(good_loader())
    assert session.run("--once", environ={}) == 2
    assert session.err == ["run: DATABASE_URL is not set. Set it in this window first."]
    assert session.out == []
    assert session.live_calls == 0


def test_wrong_runner_settings_are_a_usage_error_with_the_variable_name() -> None:
    session = Session(good_loader())
    code = session.run("--once", environ={**ENV, "FANFEED_JOB_TIMEOUT_SECONDS": "0"})
    assert code == 2
    assert "FANFEED_JOB_TIMEOUT_SECONDS" in "\n".join(session.err)


def test_an_unexpected_error_is_exit_1_without_a_traceback_or_a_secret() -> None:
    def explode(_settings: Settings) -> FixturesAccess:
        raise RuntimeError(f"cannot use {URL}")

    session = Session(good_loader(), live_access_factory=explode)
    assert session.run("--once") == 1
    assert session.err and session.err[0].startswith("run: stopped by an error. RuntimeError")


def test_the_final_summary_is_plain_ascii() -> None:
    session = Session(good_loader())
    session.run("--once")
    assert all(line.isascii() for line in session.out + session.err)


def test_final_lines_handle_a_snapshot_without_a_last_result() -> None:
    snapshot = {
        "match_list_reads_ok": 0,
        "match_list_reads_failed": 2,
        "database_reachable": False,
        "matches_cached": 0,
        "windows_open": 0,
        "live_matches": 0,
        "jobs": {
            "fixtures_refresh": {
                "handler": True,
                "started": 0,
                "ok": 0,
                "failed": 0,
                "timed_out": 0,
                "skipped_overlap": 0,
                "last_outcome": None,
                "last_summary": None,
                "last_errors": [],
            }
        },
    }
    lines = final_lines(snapshot, parse_options([]))
    assert "Database reachable at the end: no." in lines[1]
    assert lines[-1] == "RESULT: OK (no job failed)"
