"""Offline guard tests for the opt-in 365Scores smoke test (A17d step 4).

The smoke test (tests/integration/test_scores365_smoke.py) makes up to four real requests when the
owner switches it on. These tests prove, WITHOUT any network call, that it stays off and safe:
- it is skipped for every value of FANFEED_SMOKE_SCORES365 except exactly 1, both as the skip
  condition on the file and as seen by a real pytest run in a child process;
- importing or collecting it runs no network code (no socket, no session, no network import);
- its file holds no URL-like text and no credential words, and reads only its three variables;
- its default game comes from `_notes.md`, its default day is a coming Saturday, and the
  overrides work;
- the whole path (registry, four requests, report, checks) works on the real saved samples, with
  exactly four requests and no retry, and prints only counts and three items;
- the real samples are not changed.

Everything marked MADE UP is invented test data. The real samples are only read; a test that
needs one skips with a reason when it is absent. The tests are plain functions that start their
own event loop, so they do not depend on the pytest-asyncio mode.
"""

import ast
import asyncio
import dataclasses
import importlib.util
import itertools
import os
import re
import subprocess
import sys
from collections.abc import Coroutine, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceUnavailableError
from fanfeed.sources.fetch import Fetcher
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.scores365.request_config import (
    SCORES365_REQUEST_CONFIG,
    build_day_url,
    build_game_url,
)
from tests.fakes.scores365_adapter import FakeFetcher, guard_sockets, sample_hashes

ROOT = Path(__file__).resolve().parents[2]
SMOKE_FILE = ROOT / "tests" / "integration" / "test_scores365_smoke.py"
CONFTEST_FILE = ROOT / "tests" / "integration" / "conftest.py"
SAMPLES = ROOT / "tests" / "fixtures" / "scores365"
NOTES = SAMPLES / "_notes.md"
FINISHED = SAMPLES / "match_detail_finished_20261211-103835.json"
DAY_LIST = SAMPLES / "live_list_na_20261129-092659.json"
SWITCH = "FANFEED_SMOKE_SCORES365"
OVERRIDES = ("FANFEED_SMOKE_SCORES365_GAME_ID", "FANFEED_SMOKE_SCORES365_DAY")
SMOKE_TEST_NAME = "test_scores365_real_world_smoke"
REFERENCE_GAME_ID = "4750769"
SAMPLE_DAY = date(2026, 11, 29)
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


def _load(name: str = "scores365_smoke_copy") -> ModuleType:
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
    for path in (NOTES, FINISHED, DAY_LIST):
        if not path.is_file():
            pytest.skip(f"real sample {path.name} is not in tests/fixtures/scores365")


def _saved_stack(module: ModuleType, day: date = SAMPLE_DAY) -> tuple[ReplayFetcher, Any]:
    """A registry whose 365Scores fetcher replays the real saved samples. Returns both.

    The day list route serves the saved day list (for any day), the game route the saved finished
    game. The minimum interval is made tiny so that the test does not wait. Other sources get a
    made-up fetcher that is never asked.
    """
    routes = {
        build_day_url(day): ReplaySelection(file_name=DAY_LIST.name),
        build_game_url(REFERENCE_GAME_ID): ReplaySelection(file_name=FINISHED.name),
    }
    replay = ReplayFetcher(
        SAMPLES.parent, Source.SCORES365, routes=routes, on_exhausted="repeat_last"
    )
    settings = module.smoke_settings().model_copy(update={"scores365_min_interval_seconds": 0.001})
    inner: dict[Source, Fetcher] = {source: FakeFetcher() for source in Source}
    inner[Source.SCORES365] = replay
    return replay, module.smoke_registry(inner, settings)


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any socket connection to the outside world fails at once (loopback is let through)."""
    guard_sockets(monkeypatch)


@pytest.fixture(scope="module", autouse=True)
def _samples_unchanged() -> Iterator[dict[str, str]]:
    """Hash the real samples before and after this module: no test here may change one."""
    before = sample_hashes()
    yield before
    assert sample_hashes() == before


# ---- the skip condition -------------------------------------------------------------------------


@pytest.mark.parametrize("value", NOT_ONE, ids=repr)
def test_the_scores365_smoke_test_is_skipped_unless_the_variable_is_exactly_1(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    _set_switch(monkeypatch, value)
    module = _load()
    mark = _skip_mark(module)
    assert bool(mark.args[0]) is True
    assert SWITCH in mark.kwargs["reason"]
    assert module.smoke_enabled() is False


def test_the_scores365_smoke_test_runs_only_when_the_variable_is_exactly_1(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SWITCH, "1")
    module = _load()
    assert bool(_skip_mark(module).args[0]) is False
    assert module.smoke_enabled() is True


@pytest.mark.parametrize("value", NOT_ONE, ids=repr)
def test_the_scores365_switch_function_reads_only_the_mapping_it_is_given(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    monkeypatch.setenv(SWITCH, "1")
    module = _load()
    given = {} if value is None else {SWITCH: value}
    assert module.smoke_enabled(given) is False
    assert module.smoke_enabled({SWITCH: "1"}) is True


@pytest.mark.parametrize("value", [None, "0", "true"], ids=repr)
def test_pytest_reports_the_scores365_smoke_test_as_skipped_when_the_variable_is_not_1(
    value: str | None,
) -> None:
    assert value != "1"  # a value of 1 here would start real requests: never allowed
    code, output = _run_child(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", "-rs", str(SMOKE_FILE)],
        value,
    )
    assert code == 0, output
    assert "1 skipped" in output
    assert SWITCH in output
    # Skipped, not collected as failing, and not passed: nothing else was reported.
    assert re.search(r"\d+ (?:passed|failed|error)", output) is None


def test_the_integration_conftest_leaves_the_scores365_smoke_test_to_its_own_switch() -> None:
    # Without this the database skip of the integration conftest would hide the smoke test
    # behind the wrong reason (TEST_DATABASE_URL), even with the switch set.
    assert "test_scores365_smoke.py" in CONFTEST_FILE.read_text(encoding="utf-8")


# ---- the file: no network code, no URL, no credentials ------------------------------------------


def _imported_roots(text: str) -> set[str]:
    roots: set[str] = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def test_the_scores365_smoke_file_imports_no_network_library() -> None:
    roots = _imported_roots(SMOKE_FILE.read_text(encoding="utf-8"))
    assert roots & NETWORK_MODULES == set()


def test_the_scores365_smoke_file_builds_the_real_fetcher_only_inside_functions() -> None:
    tree = ast.parse(SMOKE_FILE.read_text(encoding="utf-8"))
    for statement in tree.body:
        if isinstance(statement, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            continue
        names = {node.id for node in ast.walk(statement) if isinstance(node, ast.Name)}
        assert names & {"CurlFetcher", "smoke_registry", "build_registry", "asyncio"} == set()


def test_the_scores365_smoke_file_holds_no_url_like_text() -> None:
    assert URL_LIKE.findall(SMOKE_FILE.read_text(encoding="utf-8")) == []


def test_the_scores365_smoke_file_holds_no_cookie_or_authorization_text() -> None:
    assert CREDENTIAL_WORDS.findall(SMOKE_FILE.read_text(encoding="utf-8")) == []


def test_no_configured_address_is_written_in_the_scores365_smoke_file() -> None:
    text = SMOKE_FILE.read_text(encoding="utf-8")
    assert SCORES365_REQUEST_CONFIG.base_url.removeprefix("https://") not in text
    assert "/web/game" not in text
    assert "appTypeId" not in text
    # The addresses come from the A17 configuration, through the adapters.
    assert "build_registry" in text
    assert "fetch_events" in text
    assert "fetch_lineups" in text
    assert "fetch_fixtures" in text


def test_the_scores365_smoke_file_reads_only_its_own_variables_from_the_environment() -> None:
    text = SMOKE_FILE.read_text(encoding="utf-8")
    assert set(re.findall(r"\bFANFEED_[A-Z0-9_]+\b", text)) == {SWITCH, *OVERRIDES}
    assert len(re.findall(r"\bos\.environ\b", text)) == 1
    assert "getenv" not in text


@pytest.mark.parametrize("value", [None, "1"], ids=repr)
def test_importing_the_scores365_smoke_file_starts_nothing(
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
    # The test name holds "scores365", so that `-k scores365` selects it.
    assert "scores365" in SMOKE_TEST_NAME


def test_collecting_the_scores365_smoke_test_makes_no_request_even_when_switched_on() -> None:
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
            "scores365",
            str(SMOKE_FILE),
        ],
        "1",
    )
    assert code == 0, output
    assert "NETWORK-ATTEMPT" not in output
    assert f"::{SMOKE_TEST_NAME}" in output


# ---- what to ask for ----------------------------------------------------------------------------


def test_the_default_game_comes_from_the_notes_and_matches_the_builder() -> None:
    _require_samples()
    module = _load()
    game_id = module.default_game_id(NOTES.read_text(encoding="utf-8"))
    assert game_id == REFERENCE_GAME_ID
    assert build_game_url(game_id) in NOTES.read_text(encoding="utf-8")


def test_the_default_game_needs_a_single_matching_entry_in_the_notes() -> None:
    module = _load()
    name = "match_detail_finished_20261211-103835.json"
    with pytest.raises(ValueError, match="no entry"):
        module.default_game_id("MADE UP notes without the entry")
    without_id = f"## {name}\n- URL: https://example.invalid/q?x=1\n"
    with pytest.raises(ValueError, match="gameId"):
        module.default_game_id(without_id)
    other_form = f"## {name}\n- URL: https://example.invalid/q?gameId=1234567\n"
    with pytest.raises(ValueError, match="configured game data URL"):
        module.default_game_id(other_form)
    own_url = build_game_url("1234567")
    assert module.default_game_id(f"## {name}\n- URL: {own_url}\n") == "1234567"


def test_the_game_override_replaces_the_default_and_empty_means_default() -> None:
    module = _load()
    name = "FANFEED_SMOKE_SCORES365_GAME_ID"
    assert module.game_id_from_environment("111", {}) == "111"
    assert module.game_id_from_environment("111", {name: ""}) == "111"
    assert module.game_id_from_environment("111", {name: "222"}) == "222"


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        (date(2026, 12, 14), date(2026, 12, 19)),  # Monday
        (date(2026, 12, 18), date(2026, 12, 19)),  # Friday: tomorrow
        (date(2026, 12, 19), date(2026, 12, 26)),  # Saturday: a week later
        (date(2026, 12, 20), date(2026, 12, 26)),  # Sunday
        (date(2026, 12, 31), date(2027, 1, 2)),  # across the year
    ],
)
def test_the_default_day_is_the_next_saturday_after_today(today: date, expected: date) -> None:
    module = _load()
    day = module.default_day(today)
    assert day == expected
    assert day.weekday() == 5
    assert today < day <= today + timedelta(days=7)


def test_the_day_override_replaces_the_default_and_a_bad_one_is_refused() -> None:
    module = _load()
    default = date(2026, 12, 19)
    name = "FANFEED_SMOKE_SCORES365_DAY"
    assert module.day_from_environment(default, {}) == default
    assert module.day_from_environment(default, {name: ""}) == default
    assert module.day_from_environment(default, {name: "2026-12-20"}) == date(2026, 12, 20)
    for bad in ("20261220", "20/12/2026", "2026-13-01", "2026-2-3", " 2026-12-20"):
        with pytest.raises(ValueError, match="YYYY-MM-DD|month"):
            module.day_from_environment(default, {name: bad})


def test_the_smoke_settings_make_one_attempt_and_change_nothing_else() -> None:
    module = _load()
    from fanfeed.config.settings import Settings

    settings = module.smoke_settings()
    assert settings.scores365_max_attempts == 1
    assert Settings().scores365_max_attempts > 1
    changed = {
        name
        for name in Settings.model_fields
        if getattr(settings, name) != getattr(Settings(), name)
    }
    assert changed == {"scores365_max_attempts"}


# ---- the whole path, on the real saved samples --------------------------------------------------


def test_the_whole_path_on_the_saved_samples_makes_exactly_four_requests(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _require_samples()
    module = _load()
    replay, registry = _saved_stack(module)
    _run(module._run(registry, SAMPLE_DAY, REFERENCE_GAME_ID, True))
    # Fixtures twice (one day list request per league), then the events and the lineups.
    urls = [request.url for request in replay.requests]
    assert urls == [
        build_day_url(SAMPLE_DAY),
        build_day_url(SAMPLE_DAY),
        build_game_url(REFERENCE_GAME_ID),
        build_game_url(REFERENCE_GAME_ID),
    ]
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("fixtures premier-league on 2026-11-29: 6, ")
    assert lines[4].startswith("fixtures la-liga on 2026-11-29: 4, ")
    assert lines[8].startswith("events: 22, ")
    assert lines[9] == "goal events: Atletico Madrid 5, Real Betis 6"
    assert lines[10] == "saved sample goal events: Atletico Madrid 5, Real Betis 6"
    assert lines[14].startswith("lineups: 46, ")
    assert lines[14].endswith("teams: 2")
    # Every list shows three items at most, and nothing but counts and those items is printed.
    assert len(lines) == 15 + 3
    printed = "\n".join(lines)
    for fragment in ("{", "}", "http", "www", "content-type", "gameId", "appTypeId"):
        assert fragment not in printed


def test_the_report_lines_show_names_kickoff_minute_kind_and_player_only(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _require_samples()
    module = _load()
    _, registry = _saved_stack(module)
    _run(module._run(registry, SAMPLE_DAY, REFERENCE_GAME_ID, False))
    lines = capsys.readouterr().out.splitlines()
    for line in (lines[1], lines[2], lines[3], lines[5], lines[6], lines[7]):
        assert re.fullmatch(r"  .+ v .+ \d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC", line)
    assert lines[10] == "saved sample goal events: not compared (another game was asked for)"
    for line in lines[11:14]:
        assert re.fullmatch(r"  \d+(?:\+\d+)?' (?:goal|card|substitution) .+", line)
    for line in lines[15:18]:
        assert re.fullmatch(r"  .+: .+ \((?:starter|bench|substitute)\)", line)


def test_an_outage_ends_the_run_after_one_request_with_the_typed_error_name() -> None:
    module = _load()
    outage = FakeFetcher(error=SourceUnavailableError(Source.SCORES365, "MADE UP outage"))
    settings = module.smoke_settings().model_copy(update={"scores365_min_interval_seconds": 0.001})
    inner: dict[Source, Fetcher] = {source: FakeFetcher() for source in Source}
    inner[Source.SCORES365] = outage
    registry = module.smoke_registry(inner, settings)
    with pytest.raises(pytest.fail.Exception) as info:
        _run(module._run(registry, SAMPLE_DAY, REFERENCE_GAME_ID, False))
    message = str(info.value)
    assert "SourceUnavailableError" in message
    assert "MADE UP outage" in message
    # One attempt (the retry is off) and no later request.
    assert len(outage.requests) == 1


def test_a_parse_error_fails_clearly_and_shows_no_body_text() -> None:
    module = _load()
    junk = FakeFetcher(body=b'{"MADE UP": "SENTINEL-BODY-TEXT"}')
    settings = module.smoke_settings().model_copy(update={"scores365_min_interval_seconds": 0.001})
    inner: dict[Source, Fetcher] = {source: FakeFetcher() for source in Source}
    inner[Source.SCORES365] = junk
    registry = module.smoke_registry(inner, settings)
    with pytest.raises(pytest.fail.Exception) as info:
        _run(module._run(registry, SAMPLE_DAY, REFERENCE_GAME_ID, False))
    assert "SENTINEL-BODY-TEXT" not in str(info.value)
    assert len(junk.requests) == 1


def test_the_fetchers_are_closed_after_the_run() -> None:
    _require_samples()
    module = _load()
    replay, registry = _saved_stack(module)
    _run(module._run(registry, SAMPLE_DAY, REFERENCE_GAME_ID, False))
    assert replay._closed is True


# ---- the checks ---------------------------------------------------------------------------------


def _saved_data(module: ModuleType) -> Any:
    """The four results of the saved samples (offline), as the smoke test fetches them."""
    _, registry = _saved_stack(module)

    async def fetch_and_close() -> Any:
        try:
            return await module.fetch_all(registry, SAMPLE_DAY, REFERENCE_GAME_ID)
        finally:
            await registry.aclose()

    return _run(fetch_and_close())


def test_a_day_with_no_fixtures_fails_the_check_with_a_clear_reason() -> None:
    _require_samples()
    module = _load()
    data = _saved_data(module)
    empty = dataclasses.replace(data.fixtures["la-liga"], records=())
    now = datetime(2026, 12, 14, tzinfo=UTC)
    with pytest.raises(AssertionError, match="no la-liga fixtures on 2026-12-19"):
        module.check_fixtures("la-liga", empty, date(2026, 12, 19), now.date(), now)
    with pytest.raises(AssertionError, match="FANFEED_SMOKE_SCORES365_DAY"):
        module.check_fixtures("la-liga", empty, date(2026, 12, 19), now.date(), now)


def test_most_kickoffs_must_be_in_the_future_only_for_a_coming_day() -> None:
    _require_samples()
    module = _load()
    data = _saved_data(module)
    result = data.fixtures["premier-league"]
    kickoffs = sorted(record.kickoff for record in result.records)
    before_all = kickoffs[0] - timedelta(hours=1)
    after_all = kickoffs[-1] + timedelta(hours=1)
    coming = date(2026, 12, 19)
    module.check_fixtures("premier-league", result, coming, coming - timedelta(days=1), before_all)
    with pytest.raises(AssertionError, match="lie in the future"):
        module.check_fixtures(
            "premier-league", result, coming, coming - timedelta(days=1), after_all
        )
    # A day that is not after today is only reported, never asserted.
    module.check_fixtures("premier-league", result, coming, coming, after_all)


def test_a_kickoff_that_is_not_in_utc_fails_the_check() -> None:
    _require_samples()
    module = _load()
    data = _saved_data(module)
    result = data.fixtures["premier-league"]
    local = result.records[0].kickoff.astimezone(timezone_plus_one())
    changed = dataclasses.replace(
        result, records=(result.records[0].model_copy(update={"kickoff": local}),)
    )
    now = datetime(2026, 12, 14, tzinfo=UTC)
    with pytest.raises(AssertionError, match="not in UTC"):
        module.check_fixtures("premier-league", changed, SAMPLE_DAY, now.date(), now)


def timezone_plus_one() -> Any:
    from datetime import timezone

    return timezone(timedelta(hours=1))


def test_a_difference_in_the_goal_counts_fails_with_a_clear_reason() -> None:
    _require_samples()
    module = _load()
    data = _saved_data(module)
    counts = module.goal_counts(data.events.records)
    assert counts == {"Atletico Madrid": 5, "Real Betis": 6}
    module.check_events(data.events, counts)
    module.check_events(data.events, None)
    first, second = sorted(counts)
    with pytest.raises(AssertionError, match="season-bound parameter went stale"):
        module.check_events(data.events, {**counts, first: counts[first] + 1})
    with pytest.raises(AssertionError, match="season-bound parameter went stale"):
        module.check_events(data.events, {first: counts[first]})
    assert second in counts


def test_an_answer_with_no_events_fails_the_check() -> None:
    _require_samples()
    module = _load()
    data = _saved_data(module)
    empty = dataclasses.replace(data.events, records=())
    with pytest.raises(AssertionError, match="no events"):
        module.check_events(empty, None)


def test_the_lineup_check_needs_exactly_two_teams_that_include_the_scoring_teams() -> None:
    _require_samples()
    module = _load()
    data = _saved_data(module)
    scoring = list(module.goal_counts(data.events.records))
    module.check_lineups(data.lineups, scoring)
    one_team = dataclasses.replace(
        data.lineups,
        records=tuple(r for r in data.lineups.records if r.team_name == scoring[0]),
    )
    with pytest.raises(AssertionError, match="expected both teams"):
        module.check_lineups(one_team, scoring)
    with pytest.raises(AssertionError, match="missing from the lineups"):
        module.check_lineups(data.lineups, [*scoring, "MADE UP Team"])


def test_the_saved_sample_goal_counts_are_the_ones_the_owner_expects() -> None:
    _require_samples()
    module = _load()
    assert _run(module.saved_goal_counts(REFERENCE_GAME_ID)) == {
        "Atletico Madrid": 5,
        "Real Betis": 6,
    }


def test_plain_text_is_ascii_and_keeps_names_readable() -> None:
    module = _load()
    assert module.plain("Atlético Madrid") == "Atletico Madrid"
    assert module.plain("Ünal \u2013 \u4e2d") == "Unal ? ?"
