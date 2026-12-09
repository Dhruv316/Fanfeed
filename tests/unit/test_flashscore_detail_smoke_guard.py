"""Offline guard tests for the opt-in Flashscore match detail smoke test (A13c step 3).

The smoke test (tests/integration/test_flashscore_detail_smoke.py) makes one real request when
the owner switches it on. These tests prove, WITHOUT any network call, that it stays off and
safe:
- it is skipped for every value of FANFEED_SMOKE_FLASHSCORE_DETAIL except exactly 1, both as the
  skip condition on the file and as seen by a real pytest run in a child process;
- importing or collecting it runs no network code (no socket, no session, no network import);
- its file holds no URL-like text and no credential words, and reads only its four variables;
- its default match comes from `_notes.md` and the saved finished answer, and the overrides work;
- it makes one request, never retries, prints only counts and three events, and shows an error as
  the typed error name and short message only;
- the real samples are not changed.

Everything marked MADE UP is invented test data. The real samples are only read; a test that
needs one skips with a reason when it is absent. The tests are plain functions that start their
own event loop, so they do not depend on the pytest-asyncio mode.
"""

import ast
import asyncio
import dataclasses
import hashlib
import importlib.util
import itertools
import os
import re
import socket
import subprocess
import sys
from collections.abc import Coroutine, Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import urlsplit

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceUnavailableError
from fanfeed.sources.fetch import Fetcher, ResilientFetcher
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.flashscore.incidents_config import (
    DATA_BASE_URL,
    FLASHSCORE_INCIDENTS_CONFIG,
    build_incidents_url,
)
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

ROOT = Path(__file__).resolve().parents[2]
SMOKE_FILE = ROOT / "tests" / "integration" / "test_flashscore_detail_smoke.py"
CONFTEST_FILE = ROOT / "tests" / "integration" / "conftest.py"
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
NOTES = SAMPLES / "_notes.md"
FINISHED = SAMPLES / "lineups_finished_20261207-105333.json"
SWITCH = "FANFEED_SMOKE_FLASHSCORE_DETAIL"
OVERRIDES = (
    "FANFEED_SMOKE_DETAIL_EVENT_ID",
    "FANFEED_SMOKE_DETAIL_HOME",
    "FANFEED_SMOKE_DETAIL_AWAY",
)
SMOKE_TEST_NAME = "test_flashscore_match_detail_real_world_smoke"
# SHA-256 of the real finished answer, as recorded in docs/BUILD_LOG.md and unchanged since.
FINISHED_SHA256 = "86d3ec99aa5f1a565ed304f8df638f813202d90e49f5037892824bc752c77850"
# Every value that must NOT switch the smoke test on (None means the variable is not set).
NOT_ONE = [None, "", "0", "true", "True", "yes", "2", " 1", "1 ", "01", "on"]
URL_LIKE = re.compile(
    r"(?i)(?:https?|wss?|ftp)://|www\.|\b[a-z0-9-]+\.(?:com|net|org|io|in|co|uk|es|invalid)\b"
)
CREDENTIAL_WORDS = re.compile(r"(?i)cookie|authorization|bearer|api[_-]?key|password|secret|token")
# Modules that would mean network code in the smoke file (the real fetcher is reached only through
# `fanfeed.sources.fetch`, and only built inside the test body).
NETWORK_MODULES = {
    "socket",
    "ssl",
    "http",
    "urllib3",
    "requests",
    "httpx",
    "aiohttp",
    "curl_cffi",
    "websockets",
}
BODY_SENTINEL = "SENTINEL-BODY-TEXT"
MADE_UP_FETCHED_AT = datetime(2026, 12, 1, 8, 0, 0, tzinfo=UTC)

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


def _load(name: str = "detail_smoke_copy") -> ModuleType:
    """Import the smoke file under a new module name, the way pytest imports it."""
    spec = importlib.util.spec_from_file_location(f"{name}_{next(_COPIES)}", SMOKE_FILE)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run[T](coroutine: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coroutine, loop_factory=asyncio.SelectorEventLoop)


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
    skipped = {SWITCH, "TEST_DATABASE_URL", *OVERRIDES}
    env = {k: v for k, v in os.environ.items() if k not in skipped}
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
    for path in (NOTES, FINISHED):
        if not path.is_file():
            pytest.skip(f"real sample {path.name} is not in tests/fixtures/flashscore")


def _hash_folder() -> dict[str, str]:
    """SHA-256 of every file in the real samples folder, by file name."""
    if not SAMPLES.is_dir():
        return {}
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(SAMPLES.iterdir())
        if path.is_file()
    }


def _replay_finished(event_id: str) -> ReplayFetcher:
    """Serves the real finished answer for the exact configured URL of that event only."""
    routes = {build_incidents_url(event_id): ReplaySelection(file_name=FINISHED.name)}
    return ReplayFetcher(SAMPLES.parent, Source.FLASHSCORE, routes=routes)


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
    """MADE UP. Answers 200 with a body that is not an incidents answer, and counts calls."""

    def __init__(self) -> None:
        self.calls = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        return RawResponse(
            source=Source.FLASHSCORE,
            url=request.url,
            status=200,
            headers={"content-type": "application/json"},
            body=f'{{"MADE UP": "{BODY_SENTINEL}"}}'.encode(),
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
def test_the_detail_smoke_test_is_skipped_unless_the_variable_is_exactly_1(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    _set_switch(monkeypatch, value)
    module = _load()
    mark = _skip_mark(module)
    assert bool(mark.args[0]) is True
    assert SWITCH in mark.kwargs["reason"]
    assert module.smoke_enabled() is False


def test_the_detail_smoke_test_runs_only_when_the_variable_is_exactly_1(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SWITCH, "1")
    module = _load()
    assert bool(_skip_mark(module).args[0]) is False
    assert module.smoke_enabled() is True


@pytest.mark.parametrize("value", NOT_ONE, ids=repr)
def test_the_detail_switch_function_reads_only_the_mapping_it_is_given(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    monkeypatch.setenv(SWITCH, "1")
    module = _load()
    given = {} if value is None else {SWITCH: value}
    assert module.smoke_enabled(given) is False
    assert module.smoke_enabled({SWITCH: "1"}) is True


@pytest.mark.parametrize("value", [None, "0", "true"], ids=repr)
def test_pytest_reports_the_detail_smoke_test_as_skipped_when_the_variable_is_not_1(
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
    # Skipped, not collected as failing, and not passed: nothing else was reported.
    assert re.search(r"\d+ (?:passed|failed|error)", output) is None


def test_the_integration_conftest_leaves_the_detail_smoke_test_to_its_own_switch() -> None:
    # Without this the database skip of the integration conftest would hide the smoke test
    # behind the wrong reason (TEST_DATABASE_URL), even with the switch set.
    text = CONFTEST_FILE.read_text(encoding="utf-8")
    assert "test_flashscore_detail_smoke.py" in text
    assert "test_flashscore_smoke.py" in text
    assert "test_fetch_smoke.py" in text


# ---- the file: no network code, no URL, no credentials ------------------------------------------


def _imported_roots(text: str) -> set[str]:
    roots: set[str] = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def test_the_smoke_file_imports_no_network_library() -> None:
    roots = _imported_roots(SMOKE_FILE.read_text(encoding="utf-8"))
    assert roots & NETWORK_MODULES == set()


def test_the_smoke_file_builds_the_real_fetcher_only_inside_functions() -> None:
    tree = ast.parse(SMOKE_FILE.read_text(encoding="utf-8"))
    for statement in tree.body:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        names = {node.id for node in ast.walk(statement) if isinstance(node, ast.Name)}
        assert names & {"CurlFetcher", "smoke_fetcher", "asyncio", "ResilientFetcher"} == set()


def test_the_smoke_file_holds_no_url_like_text() -> None:
    text = SMOKE_FILE.read_text(encoding="utf-8")
    assert URL_LIKE.findall(text) == []


def test_the_smoke_file_holds_no_cookie_or_authorization_text() -> None:
    text = SMOKE_FILE.read_text(encoding="utf-8")
    assert CREDENTIAL_WORDS.findall(text) == []


def test_no_configured_address_is_written_in_the_smoke_file() -> None:
    text = SMOKE_FILE.read_text(encoding="utf-8")
    hostname = urlsplit(DATA_BASE_URL).hostname
    assert hostname is not None
    assert hostname not in text
    assert FLASHSCORE_INCIDENTS_CONFIG.path not in text
    assert FLASHSCORE_INCIDENTS_CONFIG.query_hash not in text
    # The address comes from the A13 configuration, through the adapter.
    assert "FlashscoreEventsAdapter" in text


def test_the_smoke_file_reads_only_its_own_variables_from_the_environment() -> None:
    text = SMOKE_FILE.read_text(encoding="utf-8")
    assert set(re.findall(r"\bFANFEED_[A-Z0-9_]+\b", text)) == {SWITCH, *OVERRIDES}
    assert len(re.findall(r"\bos\.environ\b", text)) == 1
    assert "getenv" not in text


@pytest.mark.parametrize("value", [None, "1"], ids=repr)
def test_importing_the_detail_smoke_file_starts_nothing(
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
    module = _load()
    assert attempts == []
    assert [name for name in dir(module) if name.startswith("test_")] == [SMOKE_TEST_NAME]
    # The test name holds "detail", so that `-k detail` selects it.
    assert "detail" in SMOKE_TEST_NAME


def test_collecting_the_detail_smoke_test_makes_no_request_even_when_switched_on() -> None:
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
            "-k",
            "detail",
            str(SMOKE_FILE),
        ],
        "1",
    )
    assert code == 0, output
    assert "NETWORK-ATTEMPT" not in output
    assert f"::{SMOKE_TEST_NAME}" in output


# ---- the default match and the overrides --------------------------------------------------------


def test_the_default_match_comes_from_the_notes_and_the_saved_answer() -> None:
    _require_samples()
    module = _load()
    target = module.default_target()
    # The id is the one in the _notes.md URL of the finished sample, and the configured builder
    # gives back exactly that URL.
    notes = NOTES.read_text(encoding="utf-8")
    entry = re.search(rf"^## {re.escape(FINISHED.name)}\n- URL: (\S+)$", notes, re.MULTILINE)
    assert entry is not None
    assert build_incidents_url(target.event_id) == entry.group(1)
    # The names are the ones the saved answer writes for the home and the away side.
    assert (target.home_team_name, target.away_team_name) == ("Atl. Madrid", "Betis")


def test_every_override_replaces_its_own_part_and_empty_means_default() -> None:
    module = _load()
    default = module.DetailTarget("MADEUP01", "MADE UP Home", "MADE UP Away")
    assert module.target_from_environment(default, {}) == default
    empty = {name: "" for name in OVERRIDES}
    assert module.target_from_environment(default, empty) == default
    changed = module.target_from_environment(
        default,
        {
            "FANFEED_SMOKE_DETAIL_EVENT_ID": "MADEUP02",
            "FANFEED_SMOKE_DETAIL_HOME": "H",
            "FANFEED_SMOKE_DETAIL_AWAY": "A",
        },
    )
    assert changed == module.DetailTarget("MADEUP02", "H", "A")
    only_id = module.target_from_environment(default, {"FANFEED_SMOKE_DETAIL_EVENT_ID": "X1"})
    assert only_id == module.DetailTarget("X1", "MADE UP Home", "MADE UP Away")


def test_the_default_event_id_needs_a_single_entry_in_the_notes() -> None:
    module = _load()
    with pytest.raises(ValueError, match="no entry"):
        module.default_event_id("MADE UP notes without the entry")
    entry = f"## {FINISHED.name}\n- URL: https://example.invalid/q?eventId=MADEUP01&x=1\n"
    assert module.default_event_id(entry) == "MADEUP01"
    without_id = f"## {FINISHED.name}\n- URL: https://example.invalid/q?x=1\n"
    with pytest.raises(ValueError, match="eventId"):
        module.default_event_id(without_id)


# ---- the behavior of the smoke test's own functions ---------------------------------------------


def test_building_and_closing_the_smoke_stack_fetches_nothing() -> None:
    module = _load()
    forbidden = NetworkForbiddenFetcher()
    resilient = ResilientFetcher(Source.FLASHSCORE, forbidden, module.smoke_policy())
    _run(resilient.aclose())
    assert forbidden.calls == 0
    assert module.smoke_policy().retry.max_attempts == 1


def test_an_error_that_is_not_a_typed_source_error_is_not_hidden() -> None:
    module = _load()
    forbidden = NetworkForbiddenFetcher()
    target = module.DetailTarget("MADEUP01", "MADE UP Home", "MADE UP Away")
    with pytest.raises(AssertionError, match="reached the network"):
        _run(module.fetch_events_once(forbidden, target))
    assert forbidden.calls == 1


def test_a_fetch_error_fails_clearly_after_one_request_and_without_a_retry() -> None:
    module = _load()
    outage = OutageFetcher()
    resilient = ResilientFetcher(Source.FLASHSCORE, outage, module.smoke_policy())
    target = module.DetailTarget("MADEUP01", "MADE UP Home", "MADE UP Away")
    with pytest.raises(pytest.fail.Exception) as info:
        _run(module.fetch_events_once(resilient, target))
    message = str(info.value)
    assert "SourceUnavailableError" in message
    assert "MADE UP outage" in message
    assert outage.calls == 1


def test_a_parse_error_fails_clearly_and_shows_no_body_text() -> None:
    module = _load()
    junk = JunkBodyFetcher()
    target = module.DetailTarget("MADEUP01", "MADE UP Home", "MADE UP Away")
    with pytest.raises(pytest.fail.Exception) as info:
        _run(module.fetch_events_once(junk, target))
    message = str(info.value)
    assert "SourceFormatError" in message
    assert BODY_SENTINEL not in message
    assert junk.calls == 1


def test_the_saved_sample_gives_the_goal_counts_the_owner_expects(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _require_samples()
    module = _load()
    target = module.default_target()
    # Replayed from the real saved answer, through the same stack as the real run, so that the
    # whole path (one request, the counts, the report) is checked offline.
    recording = RecordingFetcher(_replay_finished(target.event_id))
    resilient = ResilientFetcher(Source.FLASHSCORE, recording, module.smoke_policy())
    _run(module._run(resilient, target, True))
    assert recording.urls[:1] == [build_incidents_url(target.event_id)]
    # One request for the "real" fetch; the baseline uses its own replay, never this fetcher.
    assert len(recording.urls) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("events: 22, ")
    assert lines[1] == "goal events: home 5, away 6"
    assert lines[2] == "saved sample goal events: home 5, away 6"
    assert len(lines) == 3 + 3
    printed = "\n".join(lines)
    for fragment in ("{", "}", "http", "www", "content-type", "dlie2", "eventParticipants"):
        assert fragment not in printed


def test_the_event_lines_show_minute_kind_and_player_only(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _require_samples()
    module = _load()
    target = module.default_target()
    fetcher = _replay_finished(target.event_id)

    async def fetch_and_close() -> Any:
        try:
            return await module.fetch_events_once(fetcher, target)
        finally:
            await fetcher.aclose()

    result = _run(fetch_and_close())
    counts = module.goal_counts(result, target.home_team_name, target.away_team_name)
    module.print_report(result, counts, None)
    lines = capsys.readouterr().out.splitlines()
    assert lines[2] == "saved sample goal events: not compared (another match was asked for)"
    shown = lines[3:]
    assert len(shown) == 3
    for line, record in zip(shown, result.records[:3], strict=True):
        assert re.fullmatch(r"  \d+(?:\+\d+)?' (?:goal|card|substitution) .+", line)
        assert record.type.value in line


def test_a_difference_in_the_goal_counts_fails_with_a_clear_reason() -> None:
    _require_samples()
    module = _load()
    target = module.default_target()
    fetcher = _replay_finished(target.event_id)

    async def fetch_and_close() -> Any:
        try:
            return await module.fetch_events_once(fetcher, target)
        finally:
            await fetcher.aclose()

    result = _run(fetch_and_close())
    counts = module.goal_counts(result, target.home_team_name, target.away_team_name)
    module.check_result(result, counts, counts)
    module.check_result(result, counts, None)
    with pytest.raises(AssertionError, match="query hash went stale"):
        module.check_result(result, counts, (counts[0] + 1, counts[1]))
    with pytest.raises(AssertionError, match="query hash went stale"):
        module.check_result(result, (counts[0], counts[1] - 1), counts)


def test_an_answer_with_no_events_fails_the_check() -> None:
    _require_samples()
    module = _load()
    target = module.default_target()
    fetcher = _replay_finished(target.event_id)

    async def fetch_and_close() -> Any:
        try:
            return await module.fetch_events_once(fetcher, target)
        finally:
            await fetcher.aclose()

    result = _run(fetch_and_close())
    empty = dataclasses.replace(result, records=())
    with pytest.raises(AssertionError, match="no events"):
        module.check_result(empty, (0, 0), None)


# ---- the real samples ---------------------------------------------------------------------------


def test_the_real_finished_answer_still_has_the_recorded_hash() -> None:
    if not FINISHED.is_file():
        pytest.skip(f"real sample {FINISHED.name} is not in tests/fixtures/flashscore")
    assert hashlib.sha256(FINISHED.read_bytes()).hexdigest() == FINISHED_SHA256
