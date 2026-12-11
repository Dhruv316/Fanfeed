"""Offline guard tests for the opt-in Rubiscore ratings smoke test (A15b step 3).

The smoke test (tests/integration/test_rubiscore_ratings_smoke.py) makes one real request when
the owner switches it on. These tests prove, WITHOUT any network call, that it stays off and
safe:
- it is skipped for every value of FANFEED_SMOKE_RUBISCORE_RATINGS except exactly 1, both as the
  skip condition on the file and as seen by a real pytest run in a child process (skipped, not
  collected as failing);
- importing or collecting it runs no network code (no network import, no fetcher built, no
  socket), and `-k ratings` selects it;
- its file holds no URL-like text and no credential words, and reads only its two variables;
- its default match id comes from `_notes.md`, and the override works;
- it makes one request, never retries, prints only counts and three ratings, prints the count
  difference with the last saved poll without asserting it, and shows an error as the typed
  error name and short message only;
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
from typing import Any, cast

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceUnavailableError
from fanfeed.sources import fetch as fetch_package
from fanfeed.sources.fetch import Fetcher, ResilientFetcher
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import PlayerRatingRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.rubiscore.match_config import build_match_url

ROOT = Path(__file__).resolve().parents[2]
SMOKE_FILE = ROOT / "tests" / "integration" / "test_rubiscore_ratings_smoke.py"
CONFTEST_FILE = ROOT / "tests" / "integration" / "conftest.py"
SAMPLES = ROOT / "tests" / "fixtures" / "rubiscore"
NOTES = SAMPLES / "_notes.md"
LAST_POLL = SAMPLES / "match_detail_poll_20261129-183037.json"
SWITCH = "FANFEED_SMOKE_RUBISCORE_RATINGS"
OVERRIDE = "FANFEED_SMOKE_RATINGS_MATCH_ID"
SMOKE_TEST_NAME = "test_rubiscore_ratings_real_world_smoke"
# Written out by hand from the two match data poll runs in tests/fixtures/rubiscore/_notes.md
# (`Request URL: .../api/match/10000167312?locale=en-US`); not built by the code under test.
SAMPLE_MATCH_ID = "10000167312"
# Rating records of the last real poll, as recorded in docs/BUILD_LOG.md ("A15a step 3": 30 rated
# players, 6 of them without a lineup name, so 24 records).
LAST_POLL_RECORDS = 24
# Every value that must NOT switch the smoke test on (None means the variable is not set).
NOT_ONE = [None, "", "0", "true", "True", "yes", "2", " 1", "1 ", "01", "on"]
URL_LIKE = re.compile(
    r"(?i)(?:https?|wss?|ftp)://|www\.|\b[a-z0-9-]+\.(?:com|net|org|io|in|co|uk|es|invalid)\b"
)
CREDENTIAL_WORDS = re.compile(r"(?i)cookie|authorization|bearer|api[_-]?key|password|secret|token")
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
MADE_UP_SHA256 = "0" * 64

_COPIES = itertools.count()

# Run in a child process: any connection to a non-local address is refused and reported.
_GUARDED_PYTEST = (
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


def _load(name: str = "ratings_smoke_copy") -> ModuleType:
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


def _run_child(arguments: list[str], value: str | None) -> tuple[int, str]:
    """A child pytest with no database, no override, and the switch set as asked."""
    skipped = {SWITCH, OVERRIDE, "TEST_DATABASE_URL"}
    env = {k: v for k, v in os.environ.items() if k not in skipped}
    if value is not None:
        env[SWITCH] = value
    env["PYTHONIOENCODING"] = "utf-8"
    completed = subprocess.run(
        [sys.executable, "-c", _GUARDED_PYTEST, *arguments],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
        check=False,
    )
    return completed.returncode, completed.stdout + completed.stderr


def _require_samples() -> None:
    for path in (NOTES, LAST_POLL):
        if not path.is_file():
            pytest.skip(f"real sample {path.name} is not in tests/fixtures/rubiscore")


def _hash_folder() -> dict[str, str]:
    """SHA-256 of every file in the real samples folder, by file name."""
    if not SAMPLES.is_dir():
        return {}
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(SAMPLES.iterdir())
        if path.is_file()
    }


def _replay_last_poll(match_id: str) -> ReplayFetcher:
    """Serves the last real poll for the exact configured URL of that match only."""
    routes = {build_match_url(match_id): ReplaySelection(file_name=LAST_POLL.name)}
    return ReplayFetcher(SAMPLES.parent, Source.RUBISCORE, routes=routes)


class RecordingFetcher:
    """MADE UP. Records the URL of every request, then hands it to the fetcher it wraps."""

    def __init__(self, inner: Fetcher) -> None:
        self._inner = inner
        self.urls: list[str] = []
        self.closed = False

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.urls.append(request.url)
        return await self._inner.fetch(request)

    async def aclose(self) -> None:
        self.closed = True
        await self._inner.aclose()


class OutageFetcher:
    """MADE UP. Always fails with an outage that a retry layer WOULD retry, and counts calls."""

    def __init__(self) -> None:
        self.calls = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        raise SourceUnavailableError(Source.RUBISCORE, "MADE UP outage", retryable=True)

    async def aclose(self) -> None:
        return None


class JunkBodyFetcher:
    """MADE UP. Answers 200 with a body that is not a match data answer, and counts calls."""

    def __init__(self) -> None:
        self.calls = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        return RawResponse(
            source=Source.RUBISCORE,
            url=request.url,
            status=200,
            headers={"content-type": "application/json"},
            body=f'{{"MADE UP": "{BODY_SENTINEL}"}}'.encode(),
            fetched_at=MADE_UP_FETCHED_AT,
            elapsed_ms=0,
        )

    async def aclose(self) -> None:
        return None


def _made_up_record(team: str, rating: float, match_id: str = "1") -> PlayerRatingRecord:
    """MADE UP. Built without validation so a rating outside the range can be shown."""
    return PlayerRatingRecord.model_construct(
        source=Source.RUBISCORE,
        fetched_at=MADE_UP_FETCHED_AT,
        match_id=match_id,
        team_name=team,
        player_name=f"MADE UP player of {team}",
        rating=rating,
    )


def _made_up_result(*records: PlayerRatingRecord) -> ParseResult[PlayerRatingRecord]:
    return ParseResult(Source.RUBISCORE, MADE_UP_FETCHED_AT, MADE_UP_SHA256, tuple(records))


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
def test_the_ratings_smoke_test_is_skipped_unless_the_variable_is_exactly_1(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    _set_switch(monkeypatch, value)
    module = _load()
    mark = _skip_mark(module)
    assert bool(mark.args[0]) is True
    assert SWITCH in mark.kwargs["reason"]
    assert module.smoke_enabled() is False


def test_the_ratings_smoke_test_runs_only_when_the_variable_is_exactly_1(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SWITCH, "1")
    module = _load()
    assert bool(_skip_mark(module).args[0]) is False
    assert module.smoke_enabled() is True
    assert module.smoke_enabled({SWITCH: "0"}) is False


@pytest.mark.parametrize("value", [None, "0"], ids=repr)
def test_pytest_reports_the_ratings_smoke_test_as_skipped_not_failing(value: str | None) -> None:
    assert value != "1"  # a value of 1 here would start a real request: never allowed
    code, output = _run_child(["-p", "no:cacheprovider", "-q", "-rs", str(SMOKE_FILE)], value)
    assert code == 0, output
    assert "1 skipped" in output
    assert SWITCH in output
    assert "NETWORK-ATTEMPT" not in output
    # Skipped, not collected as failing, and not passed: nothing else was reported.
    assert re.search(r"\d+ (?:passed|failed|error)", output) is None


def test_collecting_with_the_switch_on_touches_no_network_and_k_ratings_selects_it() -> None:
    arguments = ["--collect-only", "-q", "-p", "no:cacheprovider", "-k", "ratings"]
    code, output = _run_child([*arguments, str(SMOKE_FILE)], "1")
    assert code == 0, output
    assert "NETWORK-ATTEMPT" not in output
    assert f"::{SMOKE_TEST_NAME}" in output


def test_the_integration_conftest_leaves_the_ratings_smoke_test_to_its_own_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    @dataclasses.dataclass
    class FakeItem:
        path: Path
        markers: list[Any] = dataclasses.field(default_factory=list)

        def add_marker(self, marker: Any) -> None:
            self.markers.append(marker)

    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    spec = importlib.util.spec_from_file_location("conftest_copy_ratings", CONFTEST_FILE)
    assert spec is not None
    assert spec.loader is not None
    conftest = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(conftest)
    folder = CONFTEST_FILE.parent
    items = [FakeItem(folder / SMOKE_FILE.name), FakeItem(folder / "test_teams_integration.py")]
    conftest.pytest_collection_modifyitems(
        cast(pytest.Config, object()), cast(list[pytest.Item], items)
    )
    assert [len(item.markers) for item in items] == [0, 1]


# ---- the file: no network code, no URL, no credentials, nothing on import ------------------------


def _imported_roots(text: str) -> set[str]:
    roots: set[str] = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def test_the_smoke_file_imports_no_network_library() -> None:
    roots = _imported_roots(SMOKE_FILE.read_text(encoding="utf-8"))
    assert roots & NETWORK_MODULES == set()


def test_importing_the_smoke_file_builds_no_fetcher(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[str] = []

    def forbidden(self: Any, *args: Any, **kwargs: Any) -> None:
        built.append(type(self).__name__)
        raise AssertionError("a fetcher was built at import time")

    monkeypatch.setattr(fetch_package.CurlFetcher, "__init__", forbidden)
    monkeypatch.setattr(fetch_package.ResilientFetcher, "__init__", forbidden)
    for value in (None, "1"):
        _set_switch(monkeypatch, value)
        _load()
    assert built == []


def test_the_fetcher_is_built_only_inside_functions() -> None:
    tree = ast.parse(SMOKE_FILE.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for call in ast.walk(node):
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name):
                assert call.func.id not in {"CurlFetcher", "ResilientFetcher", "smoke_fetcher"}


def test_the_smoke_file_holds_no_url_like_text_and_no_credential_words() -> None:
    text = SMOKE_FILE.read_text(encoding="utf-8")
    assert URL_LIKE.findall(text) == []
    assert CREDENTIAL_WORDS.findall(text) == []


def test_the_smoke_file_reads_only_its_two_variables() -> None:
    text = SMOKE_FILE.read_text(encoding="utf-8")
    assert set(re.findall(r"\bFANFEED_[A-Z_]+\b", text)) == {SWITCH, OVERRIDE}
    assert text.count("os.environ") == 1
    assert "getenv" not in text


# ---- the default match and the override ---------------------------------------------------------


def test_the_default_match_id_comes_from_the_notes_poll_run_of_the_last_poll() -> None:
    _require_samples()
    module = _load()
    notes = NOTES.read_text(encoding="utf-8")
    assert module.default_match_id(notes) == SAMPLE_MATCH_ID
    assert f"- Request URL: {build_match_url(SAMPLE_MATCH_ID)}\n" in notes
    assert f"- Last file: {LAST_POLL.name}\n" in notes


def test_the_default_match_id_fails_clearly_without_the_poll_run() -> None:
    module = _load()
    made_up = "# MADE UP notes\n\n## another_file.json\n- URL: none\n"
    with pytest.raises(ValueError, match="no poll run"):
        module.default_match_id(made_up)


def test_the_default_match_id_refuses_a_url_that_is_not_the_configured_one() -> None:
    module = _load()
    made_up = (
        "# MADE UP notes\n\n## Poll run 1 (match_detail)\n"
        "- Request URL: https://made-up.invalid/api/match/123\n"
        f"- Last file: {LAST_POLL.name}\n"
    )
    with pytest.raises(ValueError, match="not the configured"):
        module.default_match_id(made_up)


@pytest.mark.parametrize(
    ("env", "expected"),
    [({}, "111"), ({OVERRIDE: ""}, "111"), ({OVERRIDE: "222"}, "222")],
)
def test_the_match_id_override(env: dict[str, str], expected: str) -> None:
    module = _load()
    assert module.match_id_from_environment("111", env) == expected


# ---- one request, no retry, the report ----------------------------------------------------------


def test_one_run_on_the_last_poll_makes_one_request_and_prints_counts_only(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _require_samples()
    module = _load()
    live = RecordingFetcher(_replay_last_poll(SAMPLE_MATCH_ID))
    _run(module._run(live, SAMPLE_MATCH_ID, True))
    assert live.urls == [build_match_url(SAMPLE_MATCH_ID)]
    assert live.closed is True
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith(f"ratings: {LAST_POLL_RECORDS}, ")
    assert lines[1] == "teams with ratings: 2"
    assert (
        lines[2] == f"last saved poll ratings: {LAST_POLL_RECORDS}, difference now minus saved: +0"
    )
    assert len(lines) == 3 + module.SHOWN_RATINGS
    for line in lines[3:]:
        assert re.fullmatch(r"  .+: \d+(?:\.\d+)?", line), line
    printed = "\n".join(lines)
    for raw in ("{", "playerStats", "http", "accept", SAMPLE_MATCH_ID):
        assert raw not in printed


def test_another_match_is_not_compared_with_the_saved_poll(
    capsys: pytest.CaptureFixture[str],
) -> None:
    module = _load()
    result = _made_up_result(_made_up_record("MADE UP home", 7.1))
    module.print_report(result, None)
    assert "not compared" in capsys.readouterr().out


def test_a_difference_is_printed_and_not_asserted(capsys: pytest.CaptureFixture[str]) -> None:
    module = _load()
    result = _made_up_result(_made_up_record("MADE UP home", 7.1), _made_up_record("away", 6.0))
    module.print_report(result, 30)
    module.check_result(result, "1")  # no assertion about the difference of -28
    assert "difference now minus saved: -28" in capsys.readouterr().out


def test_the_smoke_policy_has_one_attempt_and_an_outage_is_tried_once() -> None:
    module = _load()
    policy = module.smoke_policy()
    assert policy.retry.max_attempts == 1
    outage = OutageFetcher()
    fetcher = ResilientFetcher(Source.RUBISCORE, outage, policy)
    with pytest.raises(pytest.fail.Exception) as failure:
        _run(module._run(fetcher, SAMPLE_MATCH_ID, False))
    assert outage.calls == 1
    assert "Error" in str(failure.value)


def test_a_bad_answer_fails_with_the_typed_error_and_no_body_text() -> None:
    module = _load()
    junk = JunkBodyFetcher()
    with pytest.raises(pytest.fail.Exception) as failure:
        _run(module._run(junk, SAMPLE_MATCH_ID, False))
    assert junk.calls == 1
    message = str(failure.value)
    assert message.startswith("SourceFormatError: ")
    assert BODY_SENTINEL not in message


# ---- the checks ---------------------------------------------------------------------------------


def test_the_checks_pass_for_two_teams_in_range_and_the_asked_match() -> None:
    module = _load()
    result = _made_up_result(_made_up_record("home", 0.01), _made_up_record("away", 10.0))
    module.check_result(result, "1")


@pytest.mark.parametrize(
    ("records", "reason"),
    [
        ((), "no rating records"),
        ((_made_up_record("home", 10.5), _made_up_record("away", 6.0)), "outside RATING_RANGE"),
        ((_made_up_record("home", 7.0), _made_up_record("home", 6.0)), "1 teams"),
        ((_made_up_record("home", 7.0), _made_up_record("away", 6.0, "2")), "another match"),
    ],
    ids=["empty", "out-of-range", "one-team", "other-match"],
)
def test_the_checks_fail_with_a_clear_reason(
    records: tuple[PlayerRatingRecord, ...], reason: str
) -> None:
    module = _load()
    with pytest.raises(AssertionError, match=reason):
        module.check_result(_made_up_result(*records), "1")
