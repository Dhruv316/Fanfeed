"""Offline guard tests for the opt-in Flashscore smoke test (A07c-4, part 1).

The smoke test (tests/integration/test_flashscore_smoke.py) makes real requests when the owner
switches it on. These tests prove, WITHOUT any network call, that it stays off and safe:
- it is skipped for every value of FANFEED_SMOKE_FLASHSCORE except exactly 1, both as the skip
  condition on the file and as seen by a real pytest run in a child process;
- its file holds no URL-like text and no credential words, and reads only that one variable;
- importing or collecting it starts nothing (no socket, no session);
- its functions make one request per league, never retry, print only counts and three fixtures
  per league, and show an error as the typed error name and short message only;
- the real samples are not changed.

Everything marked MADE UP is invented test data. The real samples are only read; a test that
needs one skips with a reason when it is absent.
"""

import hashlib
import importlib.util
import itertools
import os
import re
import socket
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any, cast
from urllib.parse import urlsplit

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import SourceUnavailableError
from fanfeed.sources.fetch import Fetcher, ResilientFetcher
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.flashscore.config import (
    FIXTURES_BASE_URL,
    FLASHSCORE_FIXTURES_CONFIG,
    LA_LIGA_KEY,
    PREMIER_LEAGUE_KEY,
    build_fixtures_url,
)
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

ROOT = Path(__file__).resolve().parents[2]
SMOKE_FILE = ROOT / "tests" / "integration" / "test_flashscore_smoke.py"
CONFTEST_FILE = ROOT / "tests" / "integration" / "conftest.py"
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
SWITCH = "FANFEED_SMOKE_FLASHSCORE"
SMOKE_TEST_NAME = "test_flashscore_fixtures_real_world_smoke"
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
# SHA-256 of the real pages, as recorded in docs/BUILD_LOG.md and unchanged since.
SAMPLE_SHA256 = {
    PAGES[PREMIER_LEAGUE_KEY]: "4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076",
    PAGES[LA_LIGA_KEY]: "a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74",
}
# Every value that must NOT switch the smoke test on (None means the variable is not set).
NOT_ONE = [None, "", "0", "true", "True", "yes", "2", " 1", "1 ", "01", "on"]
URL_LIKE = re.compile(
    r"(?i)(?:https?|wss?|ftp)://|www\.|\b[a-z0-9-]+\.(?:com|net|org|io|in|co|uk|es|invalid)\b"
)
CREDENTIAL_WORDS = re.compile(r"(?i)cookie|authorization|bearer|api[_-]?key|password|secret|token")
# MADE UP: the moment of the made-up fetches below.
MADE_UP_FETCHED_AT = datetime(2026, 12, 1, 8, 0, 0, tzinfo=UTC)
FUTURE = MADE_UP_FETCHED_AT + timedelta(days=1)
PAST = MADE_UP_FETCHED_AT - timedelta(days=1)
BODY_SENTINEL = "SENTINEL-BODY-TEXT"

_COPIES = itertools.count()

# Run in a child process: any connection to a non-local address is refused and reported.
_COLLECT_SCRIPT = (
    "import socket, sys\n"
    "real_connect = socket.socket.connect\n"
    "def refuse(*args, **kwargs):\n"
    "    sys.stderr.write('NETWORK-ATTEMPT\\n')\n"
    "    raise OSError('the network is not allowed in this check')\n"
    "def guarded_connect(self, address, *args, **kwargs):\n"
    "    host = address[0] if isinstance(address, tuple) else address\n"
    "    if host in ('127.0.0.1', '::1', 'localhost'):\n"
    "        return real_connect(self, address, *args, **kwargs)\n"
    "    return refuse()\n"
    "socket.socket.connect = guarded_connect\n"
    "socket.getaddrinfo = refuse\n"
    "import pytest\n"
    "sys.exit(pytest.main(sys.argv[1:]))\n"
)


# ---- helpers ------------------------------------------------------------------------------------


def _load(path: Path, name: str) -> ModuleType:
    """Import a file under a new module name, the way pytest imports it (runs its top level)."""
    spec = importlib.util.spec_from_file_location(f"{name}_{next(_COPIES)}", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _set_switch(monkeypatch: pytest.MonkeyPatch, value: str | None) -> None:
    if value is None:
        monkeypatch.delenv(SWITCH, raising=False)
    else:
        monkeypatch.setenv(SWITCH, value)


def _skip_mark(module: ModuleType) -> pytest.Mark:
    decorator = module.pytestmark
    assert isinstance(decorator, pytest.MarkDecorator)
    assert decorator.mark.name == "skipif"
    return decorator.mark


def _child_env(value: str | None) -> dict[str, str]:
    """The environment of a child pytest: no database, and the switch set as asked."""
    env = {k: v for k, v in os.environ.items() if k not in (SWITCH, "TEST_DATABASE_URL")}
    if value is not None:
        env[SWITCH] = value
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _run_child(arguments: list[str], value: str | None) -> tuple[int, str]:
    completed = subprocess.run(
        arguments,
        cwd=ROOT,
        env=_child_env(value),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
        check=False,
    )
    return completed.returncode, completed.stdout + completed.stderr


def _require_samples() -> None:
    missing = [name for name in PAGES.values() if not (SAMPLES / name).is_file()]
    if missing:
        pytest.skip(f"real sample {missing[0]} is not in tests/fixtures/flashscore")


def _replay_both_leagues() -> ReplayFetcher:
    """Serves the real page of each league for its exact configured URL and no other URL."""
    routes = {
        build_fixtures_url(key): ReplaySelection(file_name=name) for key, name in PAGES.items()
    }
    return ReplayFetcher(SAMPLES.parent, Source.FLASHSCORE, routes=routes)


def _hash_folder() -> dict[str, str]:
    """SHA-256 of every file in the real samples folder, by file name."""
    if not SAMPLES.is_dir():
        return {}
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(SAMPLES.iterdir())
        if path.is_file()
    }


def _league_keys() -> list[str]:
    return [league.league_key for league in FLASHSCORE_FIXTURES_CONFIG.leagues]


def _record(index: int, kickoff: datetime) -> FixtureRecord:
    """MADE UP fixture."""
    return FixtureRecord(
        source=Source.FLASHSCORE,
        fetched_at=MADE_UP_FETCHED_AT,
        match_id=f"MADE-UP-{index}",
        league_name="MADE UP League",
        kickoff=kickoff,
        home_team_name=f"MADE UP Home {index}",
        away_team_name=f"MADE UP Away {index}",
        status=MatchStatus.NOT_STARTED,
    )


def _result(records: list[FixtureRecord]) -> ParseResult[FixtureRecord]:
    """MADE UP parse result."""
    return ParseResult(
        source=Source.FLASHSCORE,
        fetched_at=MADE_UP_FETCHED_AT,
        body_sha256="0" * 64,
        records=tuple(records),
    )


class NetworkForbiddenFetcher:
    """MADE UP. Fails the test if anything fetches through it, and counts the attempts."""

    def __init__(self) -> None:
        self.calls = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        raise AssertionError("a fetch reached the network fetcher")

    async def aclose(self) -> None:
        return None


class RecordingFetcher:
    """MADE UP. Records the URL of every request, then hands it to the fetcher it wraps."""

    def __init__(self, inner: Fetcher) -> None:
        self._inner = inner
        self.urls: list[str] = []

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.urls.append(request.url)
        return await self._inner.fetch(request)

    async def aclose(self) -> None:
        await self._inner.aclose()


class OutageFetcher:
    """MADE UP. Always fails with an outage that a retry layer WOULD retry, and counts calls."""

    def __init__(self) -> None:
        self.calls = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        raise SourceUnavailableError(Source.FLASHSCORE, "MADE UP outage", retryable=True)

    async def aclose(self) -> None:
        return None


class JunkBodyFetcher:
    """MADE UP. Answers 200 with a body that is not a fixtures page, and counts calls."""

    def __init__(self) -> None:
        self.calls = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        return RawResponse(
            source=Source.FLASHSCORE,
            url=request.url,
            status=200,
            headers={"content-type": "text/html"},
            body=f"MADE UP {BODY_SENTINEL}".encode(),
            fetched_at=MADE_UP_FETCHED_AT,
            elapsed_ms=0,
        )

    async def aclose(self) -> None:
        return None


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any socket connection to the outside world fails at once (loopback is let through)."""

    real_connect = socket.socket.connect

    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a test reached for the network")

    def guarded_connect(self: socket.socket, address: Any, *args: Any, **kwargs: Any) -> Any:
        host = address[0] if isinstance(address, tuple) else address
        if host in ("127.0.0.1", "::1", "localhost"):
            return real_connect(self, address, *args, **kwargs)
        return refuse()

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.fixture(scope="module", autouse=True)
def _samples_unchanged() -> Iterator[dict[str, str]]:
    """Hash the real samples before and after this module: no test here may change one."""
    before = _hash_folder()
    yield before
    assert _hash_folder() == before


# ---- the skip condition -------------------------------------------------------------------------


@pytest.mark.parametrize("value", NOT_ONE, ids=repr)
def test_the_smoke_test_is_skipped_unless_the_variable_is_exactly_1(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    _set_switch(monkeypatch, value)
    module = _load(SMOKE_FILE, "smoke_copy")
    mark = _skip_mark(module)
    assert bool(mark.args[0]) is True
    assert SWITCH in mark.kwargs["reason"]
    assert module.smoke_enabled() is False


def test_the_smoke_test_runs_only_when_the_variable_is_exactly_1(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SWITCH, "1")
    module = _load(SMOKE_FILE, "smoke_copy")
    assert bool(_skip_mark(module).args[0]) is False
    assert module.smoke_enabled() is True


@pytest.mark.parametrize("value", NOT_ONE, ids=repr)
def test_the_switch_function_reads_only_the_mapping_it_is_given(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    monkeypatch.setenv(SWITCH, "1")
    module = _load(SMOKE_FILE, "smoke_copy")
    given = {} if value is None else {SWITCH: value}
    assert module.smoke_enabled(given) is False
    assert module.smoke_enabled({SWITCH: "1"}) is True


@pytest.mark.parametrize("value", [None, "0", "true"], ids=repr)
def test_pytest_reports_the_smoke_test_as_skipped_when_the_variable_is_not_1(
    value: str | None,
) -> None:
    assert value != "1"  # a value of 1 here would start a real request: never allowed
    code, output = _run_child(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", "-rs", str(SMOKE_FILE)],
        value,
    )
    assert code == 0, output
    assert "1 skipped" in output
    assert SWITCH in output
    assert re.search(r"\d+ (?:passed|failed|error)", output) is None


def test_the_integration_conftest_leaves_both_smoke_tests_to_their_own_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    @dataclass
    class FakeItem:
        path: Path
        markers: list[Any] = field(default_factory=list)

        def add_marker(self, marker: Any) -> None:
            self.markers.append(marker)

    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    conftest = _load(CONFTEST_FILE, "integration_conftest_copy")
    folder = CONFTEST_FILE.parent
    names = ["test_fetch_smoke.py", "test_flashscore_smoke.py", "test_repositories_integration.py"]
    items = [FakeItem(folder / name) for name in names]
    conftest.pytest_collection_modifyitems(
        cast(pytest.Config, object()), cast(list[pytest.Item], items)
    )
    marked = {item.path.name: len(item.markers) for item in items}
    assert marked == {
        "test_fetch_smoke.py": 0,
        "test_flashscore_smoke.py": 0,
        "test_repositories_integration.py": 1,
    }


# ---- the file: no URL, no credentials, nothing on import ----------------------------------------


def test_the_smoke_file_holds_no_url_like_text() -> None:
    text = SMOKE_FILE.read_text(encoding="utf-8")
    assert URL_LIKE.findall(text) == []


def test_the_smoke_file_holds_no_cookie_or_authorization_text() -> None:
    text = SMOKE_FILE.read_text(encoding="utf-8")
    assert CREDENTIAL_WORDS.findall(text) == []


def test_no_configured_address_is_written_in_the_smoke_file() -> None:
    text = SMOKE_FILE.read_text(encoding="utf-8")
    hostname = urlsplit(FIXTURES_BASE_URL).hostname
    assert hostname is not None
    assert hostname not in text
    for league in FLASHSCORE_FIXTURES_CONFIG.leagues:
        assert build_fixtures_url(league.league_key) not in text
        assert f"/{league.league_slug}/" not in text
    # The leagues, and with them the addresses, come from the configuration.
    assert "FLASHSCORE_FIXTURES_CONFIG" in text


def test_the_smoke_file_reads_only_its_own_switch_from_the_environment() -> None:
    text = SMOKE_FILE.read_text(encoding="utf-8")
    assert set(re.findall(r"\bFANFEED_[A-Z0-9_]+\b", text)) == {SWITCH}
    assert len(re.findall(r"\bos\.environ\b", text)) == 1
    assert "getenv" not in text


@pytest.mark.parametrize("value", [None, "1"], ids=repr)
def test_importing_the_smoke_file_starts_nothing(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    attempts: list[str] = []

    def record_attempt(*args: Any, **kwargs: Any) -> Any:
        attempts.append("attempt")
        raise AssertionError("importing the smoke file reached for the network")

    monkeypatch.setattr(socket.socket, "connect", record_attempt)
    monkeypatch.setattr(socket, "getaddrinfo", record_attempt)
    monkeypatch.setattr("fanfeed.sources.fetch.curl_fetcher._curl_session_factory", record_attempt)
    _set_switch(monkeypatch, value)
    module = _load(SMOKE_FILE, "smoke_copy")
    assert attempts == []
    assert [name for name in dir(module) if name.startswith("test_")] == [SMOKE_TEST_NAME]


def test_collecting_the_smoke_test_makes_no_request_even_when_it_is_switched_on() -> None:
    # Collection only: no test body runs, so a switch value of 1 cannot start a real request.
    code, output = _run_child(
        [
            sys.executable,
            "-c",
            _COLLECT_SCRIPT,
            "--collect-only",
            "-q",
            "-p",
            "no:cacheprovider",
            str(SMOKE_FILE),
        ],
        "1",
    )
    assert code == 0, output
    assert "NETWORK-ATTEMPT" not in output
    assert f"::{SMOKE_TEST_NAME}" in output


# ---- the behavior of the smoke test's own functions ---------------------------------------------


async def test_building_and_closing_the_smoke_stack_fetches_nothing() -> None:
    module = _load(SMOKE_FILE, "smoke_copy")
    forbidden = NetworkForbiddenFetcher()
    resilient = ResilientFetcher(Source.FLASHSCORE, forbidden, module.smoke_policy())
    await resilient.aclose()
    assert forbidden.calls == 0
    assert module.smoke_policy().retry.max_attempts == 1


async def test_an_error_that_is_not_a_typed_source_error_is_not_hidden() -> None:
    module = _load(SMOKE_FILE, "smoke_copy")
    forbidden = NetworkForbiddenFetcher()
    with pytest.raises(AssertionError, match="reached the network"):
        await module.fetch_each_league(forbidden)
    assert forbidden.calls == 1


async def test_a_fetch_error_fails_clearly_after_one_request_and_without_a_retry() -> None:
    module = _load(SMOKE_FILE, "smoke_copy")
    outage = OutageFetcher()
    resilient = ResilientFetcher(Source.FLASHSCORE, outage, module.smoke_policy())
    with pytest.raises(pytest.fail.Exception) as info:
        await module.fetch_each_league(resilient)
    message = str(info.value)
    assert message.startswith(f"{_league_keys()[0]}: ")
    assert "SourceUnavailableError" in message
    assert "MADE UP outage" in message
    # One attempt only: no retry of the failed league, and the second league was never asked.
    assert outage.calls == 1


async def test_a_parse_error_fails_clearly_and_shows_no_body_text() -> None:
    module = _load(SMOKE_FILE, "smoke_copy")
    junk = JunkBodyFetcher()
    with pytest.raises(pytest.fail.Exception) as info:
        await module.fetch_each_league(junk)
    message = str(info.value)
    assert message.startswith(f"{_league_keys()[0]}: ")
    assert "SourceFormatError" in message
    assert BODY_SENTINEL not in message
    assert junk.calls == 1


async def test_one_request_per_league_and_only_counts_and_three_fixtures_are_printed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _require_samples()
    module = _load(SMOKE_FILE, "smoke_copy")
    recording = RecordingFetcher(_replay_both_leagues())
    resilient = ResilientFetcher(Source.FLASHSCORE, recording, module.smoke_policy())
    try:
        results = await module.fetch_each_league(resilient)
    finally:
        await resilient.aclose()
    expected_urls = [build_fixtures_url(key) for key in _league_keys()]
    assert recording.urls == expected_urls
    assert [key for key, _ in results] == _league_keys()

    module.check_results(results)
    module.print_report(results)
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2 * (1 + 3)
    for block, (key, result) in enumerate(results):
        header = lines[block * 4]
        assert header.startswith(f"{key}: {len(result.records)} fixtures")
        for offset, record in enumerate(result.records[:3], start=1):
            line = lines[block * 4 + offset]
            assert record.home_team_name in line
            assert record.away_team_name in line
            assert record.kickoff.isoformat() in line
    printed = "\n".join(lines)
    for fragment in ("<", "AA÷", "cjs.", "content-type", "text/html", "http", "www"):
        assert fragment not in printed


# ---- the three checks of the smoke test ---------------------------------------------------------


@pytest.mark.parametrize(
    ("future", "past", "passes"),
    [(4, 0, True), (3, 1, True), (1, 0, True), (2, 2, False), (1, 3, False), (0, 4, False)],
)
def test_most_kickoffs_in_the_future_means_more_than_half(
    future: int, past: int, passes: bool
) -> None:
    module = _load(SMOKE_FILE, "smoke_copy")
    records = [_record(index, FUTURE) for index in range(future)]
    records += [_record(future + index, PAST) for index in range(past)]
    results = [("made-up-league", _result(records))]
    if passes:
        module.check_results(results)
    else:
        with pytest.raises(AssertionError, match="in the future"):
            module.check_results(results)


def test_a_league_with_no_fixtures_fails_the_check() -> None:
    module = _load(SMOKE_FILE, "smoke_copy")
    with pytest.raises(AssertionError, match="no fixtures"):
        module.check_results([("made-up-league", _result([]))])


def test_a_kickoff_without_a_time_zone_fails_the_check() -> None:
    module = _load(SMOKE_FILE, "smoke_copy")
    # MADE UP: `model_construct` skips validation on purpose, to build a record a real one
    # would refuse. The check must still catch it.
    naive = FixtureRecord.model_construct(
        source=Source.FLASHSCORE,
        fetched_at=MADE_UP_FETCHED_AT,
        match_id="MADE-UP-naive",
        league_name="MADE UP League",
        kickoff=datetime(2026, 12, 10, 12, 0, 0),
        home_team_name="MADE UP Home",
        away_team_name="MADE UP Away",
        status=MatchStatus.NOT_STARTED,
    )
    with pytest.raises(AssertionError, match="not timezone-aware"):
        module.check_results([("made-up-league", _result([naive]))])


async def test_the_real_samples_pass_the_three_checks_when_replayed_offline() -> None:
    _require_samples()
    # The kickoffs of the real pages are after the capture time in the file name, which is the
    # `fetched_at` the replay hands over, so the smoke checks must hold on them.
    module = _load(SMOKE_FILE, "smoke_copy")
    fetcher = _replay_both_leagues()
    try:
        results = await module.fetch_each_league(fetcher)
    finally:
        await fetcher.aclose()
    module.check_results(results)


# ---- the real samples ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", list(SAMPLE_SHA256))
def test_the_real_pages_still_have_the_recorded_hashes(name: str) -> None:
    path = SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is not in tests/fixtures/flashscore")
    assert hashlib.sha256(path.read_bytes()).hexdigest() == SAMPLE_SHA256[name]
