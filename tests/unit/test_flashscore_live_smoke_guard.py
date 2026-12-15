"""Offline guard tests for the opt-in Flashscore live state smoke test (A10b step 3).

The smoke test (tests/integration/test_flashscore_live_smoke.py) makes ONE real request when the
owner switches it on. These tests prove, WITHOUT any network call, that it stays off and safe:
- it is skipped for every value of FANFEED_SMOKE_FLASHSCORE_LIVE except exactly 1, both as the
  skip condition on the file and as seen by a real pytest run in a child process;
- importing or collecting it runs no network code;
- its recording wrapper passes a response through unchanged and records the body and the content
  type (a MADE UP fake fetcher);
- the whole path (registry, one request, report, checks) works on a real saved day feed served by
  a made-up fetcher, with exactly one request, and prints only counts and three records.

Everything marked MADE UP is invented test data. The real samples are only read. The tests are
plain functions that start their own event loop.
"""

import ast
import asyncio
import importlib.util
import itertools
import os
import re
import subprocess
import sys
from collections.abc import Coroutine
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch import Fetcher
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from tests.fakes.scores365_adapter import FakeFetcher, guard_sockets, sample_hashes

ROOT = Path(__file__).resolve().parents[2]
SMOKE_FILE = ROOT / "tests" / "integration" / "test_flashscore_live_smoke.py"
CONFTEST_FILE = ROOT / "tests" / "integration" / "conftest.py"
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
LIVE_DAY_FEED = SAMPLES / "live_list_live_20261213-153824.txt"
SWITCH = "FANFEED_SMOKE_FLASHSCORE_LIVE"
SMOKE_TEST_NAME = "test_flashscore_live_real_world_smoke"
NOT_ONE = [None, "", "0", "true", "True", "yes", "2", " 1", "1 ", "01", "on"]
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
CREDENTIAL_WORDS = re.compile(r"(?i)cookie|authorization|bearer|api[_-]?key|password|secret|token")
URL_LIKE = re.compile(
    r"(?i)(?:https?|wss?|ftp)://|www\.|\b[a-z0-9-]+\.(?:com|net|org|io|in|ninja)\b"
)
_COPIES = itertools.count()
# MADE UP.
MADE_UP_TIME = datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)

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


def _load() -> ModuleType:
    """Import the smoke file under a new module name, the way pytest imports it."""
    spec = importlib.util.spec_from_file_location(
        f"flashscore_live_copy_{next(_COPIES)}", SMOKE_FILE
    )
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


def _child_env(value: str | None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in {SWITCH, "TEST_DATABASE_URL"}}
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


def _skip_mark(module: ModuleType) -> pytest.Mark:
    decorator = module.pytestmark
    assert isinstance(decorator, pytest.MarkDecorator)
    assert decorator.mark.name == "skipif"
    return decorator.mark


class MadeUpDayFeedFetcher:
    """MADE UP. Answers every request with the given body and headers and counts the requests."""

    def __init__(self, body: bytes, headers: dict[str, str]) -> None:
        self.body = body
        self.headers = headers
        self.requests: list[FetchRequest] = []
        self.closed = 0
        self.error: Exception | None = None

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return RawResponse(
            source=request.source,
            url=request.url,
            status=200,
            headers=self.headers,
            body=self.body,
            fetched_at=MADE_UP_TIME,
            elapsed_ms=1,
        )

    async def aclose(self) -> None:
        self.closed += 1


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any socket connection to the outside world fails at once (loopback is let through)."""
    guard_sockets(monkeypatch)


@pytest.fixture(scope="module", autouse=True)
def _samples_unchanged() -> Any:
    before = sample_hashes()
    yield before
    assert sample_hashes() == before


# ---- the skip condition -------------------------------------------------------------------------


@pytest.mark.parametrize("value", NOT_ONE, ids=repr)
def test_the_flashscore_live_smoke_test_is_skipped_unless_the_variable_is_exactly_1(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    _set_switch(monkeypatch, value)
    module = _load()
    mark = _skip_mark(module)
    assert bool(mark.args[0]) is True
    assert SWITCH in mark.kwargs["reason"]
    assert module.smoke_enabled() is False


def test_the_flashscore_live_smoke_test_runs_only_when_the_variable_is_exactly_1(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SWITCH, "1")
    module = _load()
    assert bool(_skip_mark(module).args[0]) is False
    assert module.smoke_enabled() is True


@pytest.mark.parametrize("value", NOT_ONE, ids=repr)
def test_the_flashscore_live_switch_function_reads_only_the_mapping_it_is_given(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    monkeypatch.setenv(SWITCH, "1")
    module = _load()
    given = {} if value is None else {SWITCH: value}
    assert module.smoke_enabled(given) is False
    assert module.smoke_enabled({SWITCH: "1"}) is True


@pytest.mark.parametrize("value", [None, "0", "true"], ids=repr)
def test_pytest_reports_the_flashscore_live_smoke_test_as_skipped_without_the_variable(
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


def test_the_integration_conftest_leaves_the_flashscore_live_smoke_test_to_its_own_switch() -> None:
    assert "test_flashscore_live_smoke.py" in CONFTEST_FILE.read_text(encoding="utf-8")


# ---- the file: no network code, no URL, no credentials ------------------------------------------


def _imported_roots(text: str) -> set[str]:
    roots: set[str] = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def test_the_flashscore_live_smoke_file_imports_no_network_library() -> None:
    roots = _imported_roots(SMOKE_FILE.read_text(encoding="utf-8"))
    assert roots & NETWORK_MODULES == set()


def test_the_flashscore_live_smoke_file_builds_the_real_fetcher_only_inside_functions() -> None:
    tree = ast.parse(SMOKE_FILE.read_text(encoding="utf-8"))
    for statement in tree.body:
        if isinstance(statement, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            continue
        names = {node.id for node in ast.walk(statement) if isinstance(node, ast.Name)}
        assert names & {"CurlFetcher", "smoke_registry", "build_registry", "asyncio"} == set()


def test_the_flashscore_live_smoke_file_holds_no_url_like_text_and_no_credential_words() -> None:
    text = SMOKE_FILE.read_text(encoding="utf-8")
    assert URL_LIKE.findall(text) == []
    assert CREDENTIAL_WORDS.findall(text) == []


def test_the_flashscore_live_smoke_file_reads_only_its_own_variable() -> None:
    text = SMOKE_FILE.read_text(encoding="utf-8")
    assert set(re.findall(r"\bFANFEED_[A-Z0-9_]+\b", text)) == {SWITCH}
    assert len(re.findall(r"\bos\.environ\b", text)) == 1
    assert "getenv" not in text


def test_the_flashscore_live_smoke_file_makes_one_request_with_no_loop_around_it() -> None:
    text = SMOKE_FILE.read_text(encoding="utf-8")
    assert text.count("fetch_live_state(") == 1
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.For | ast.While | ast.AsyncFor):
            names = {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)}
            assert "fetch_live_state" not in names


@pytest.mark.parametrize("value", [None, "1"], ids=repr)
def test_importing_the_flashscore_live_smoke_file_starts_nothing(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    attempts: list[str] = []

    def record_attempt(*args: Any, **kwargs: Any) -> Any:
        attempts.append("attempt")
        raise AssertionError("importing the smoke file reached for the network")

    monkeypatch.setattr("socket.socket.connect", record_attempt)
    monkeypatch.setattr("socket.getaddrinfo", record_attempt)
    monkeypatch.setattr("fanfeed.sources.fetch.curl_fetcher._curl_session_factory", record_attempt)
    _set_switch(monkeypatch, value)
    module = _load()
    assert attempts == []
    assert [name for name in dir(module) if name.startswith("test_")] == [SMOKE_TEST_NAME]
    # The test name holds "flashscore_live", so that `-k flashscore_live` selects it.
    assert "flashscore_live" in SMOKE_TEST_NAME


def test_collecting_the_flashscore_live_smoke_test_makes_no_request_even_when_switched_on() -> None:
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
            "flashscore_live",
            str(SMOKE_FILE),
        ],
        "1",
    )
    assert code == 0, output
    assert "NETWORK-ATTEMPT" not in output
    assert f"::{SMOKE_TEST_NAME}" in output


# ---- the recording wrapper ----------------------------------------------------------------------


def test_the_recording_wrapper_passes_the_response_through_unchanged_and_records_it() -> None:
    module = _load()
    # MADE UP body and header.
    inner = MadeUpDayFeedFetcher(b"MADE UP BODY", {"Content-Type": "text/made-up; charset=x"})
    recorder = module.RecordingFetcher(inner)
    request = FetchRequest(source=Source.FLASHSCORE, url="https://made-up.invalid/day")

    async def scenario() -> RawResponse:
        try:
            answer: RawResponse = await recorder.fetch(request)
            return answer
        finally:
            await recorder.aclose()

    response = _run(scenario())
    assert response.body == b"MADE UP BODY"
    assert response.headers == {"Content-Type": "text/made-up; charset=x"}
    assert response.status == 200
    assert recorder.calls == 1
    assert recorder.body == b"MADE UP BODY"
    assert recorder.content_type == "text/made-up; charset=x"
    assert recorder.has_response is True
    assert inner.requests == [request]
    assert inner.closed == 1


def test_the_recording_wrapper_records_a_missing_content_type_as_none() -> None:
    module = _load()
    recorder = module.RecordingFetcher(MadeUpDayFeedFetcher(b"x", {}))
    request = FetchRequest(source=Source.FLASHSCORE, url="https://made-up.invalid/day")
    _run(recorder.fetch(request))
    assert recorder.content_type is None
    assert recorder.has_response is True
    assert "no content-type" in module.content_type_line(recorder)


def test_the_recording_wrapper_lets_an_error_through_and_records_no_response() -> None:
    module = _load()
    inner = MadeUpDayFeedFetcher(b"x", {})
    inner.error = SourceFormatError(Source.FLASHSCORE, "made up failure")
    recorder = module.RecordingFetcher(inner)
    request = FetchRequest(source=Source.FLASHSCORE, url="https://made-up.invalid/day")
    with pytest.raises(SourceFormatError):
        _run(recorder.fetch(request))
    assert recorder.calls == 1
    assert recorder.has_response is False
    assert recorder.body is None
    assert "no response" in module.content_type_line(recorder)


@pytest.mark.parametrize(
    ("header", "accepted"),
    [
        ("text/plain", True),
        ("text/plain; charset=UTF-8", True),
        ("TEXT/PLAIN", True),
        ("application/json", False),
        ("text/html; charset=utf-8", False),
    ],
)
def test_the_content_type_line_says_whether_the_configuration_accepts_it(
    header: str, accepted: bool
) -> None:
    module = _load()
    recorder = module.RecordingFetcher(MadeUpDayFeedFetcher(b"x", {"content-type": header}))
    request = FetchRequest(source=Source.FLASHSCORE, url="https://made-up.invalid/day")
    _run(recorder.fetch(request))
    line = module.content_type_line(recorder)
    assert line.startswith("content type: " + header)
    assert line.endswith("yes" if accepted else "NO")


# ---- the whole path on a real saved day feed ----------------------------------------------------


def _saved_stack(module: ModuleType, headers: dict[str, str]) -> tuple[Any, Any, Any]:
    """A registry whose Flashscore fetcher serves the real saved live tab feed (MADE UP headers)."""
    if not LIVE_DAY_FEED.is_file():
        pytest.skip(f"real sample {LIVE_DAY_FEED.name} is not in tests/fixtures/flashscore")
    served = MadeUpDayFeedFetcher(LIVE_DAY_FEED.read_bytes(), headers)
    settings = module.smoke_settings().model_copy(update={"flashscore_min_interval_seconds": 0.001})
    inner: dict[Source, Fetcher] = {source: FakeFetcher() for source in Source}
    inner[Source.FLASHSCORE] = served
    registry, recorder = module.smoke_registry(inner, settings)
    return served, registry, recorder


def test_the_whole_smoke_path_works_on_the_saved_feed_with_one_request(
    capsys: pytest.CaptureFixture[str],
) -> None:
    module = _load()
    served, registry, recorder = _saved_stack(module, {"content-type": "text/plain; charset=utf-8"})
    _run(module.run_smoke(registry, recorder))
    output = capsys.readouterr().out
    assert len(served.requests) == 1
    assert recorder.calls == 1
    assert served.closed == 1
    assert "content type: text/plain; charset=utf-8" in output
    assert "accepted by DAY_FEED_ACCEPTED_CONTENT_TYPES (text/plain): yes" in output
    assert re.search(r"matches in the feed in total: [1-9]\d*", output)
    assert "records premier-league:" in output
    assert "records la-liga:" in output
    assert "records per status:" in output
    # Only the content type, counts and at most three records: no raw data, no minute.
    assert "÷" not in output
    assert "¬" not in output
    assert "minute" not in output.lower()
    record_lines = [line for line in output.splitlines() if line.startswith("  ")]
    assert len(record_lines) <= 3


def test_a_content_type_the_configuration_refuses_is_still_printed_before_the_failure(
    capsys: pytest.CaptureFixture[str],
) -> None:
    module = _load()
    _served, registry, recorder = _saved_stack(module, {"content-type": "application/json"})
    with pytest.raises(pytest.fail.Exception, match="SourceFormatError"):
        _run(module.run_smoke(registry, recorder))
    output = capsys.readouterr().out
    assert "content type: application/json" in output
    assert output.rstrip().endswith("NO")


def test_the_smoke_settings_make_one_attempt_and_change_nothing_else() -> None:
    from fanfeed.config.settings import Settings

    module = _load()
    settings = module.smoke_settings()
    assert settings.flashscore_max_attempts == 1
    assert Settings().flashscore_max_attempts > 1
    changed = {
        name
        for name in Settings.model_fields
        if getattr(settings, name) != getattr(Settings(), name)
    }
    assert changed == {"flashscore_max_attempts"}
