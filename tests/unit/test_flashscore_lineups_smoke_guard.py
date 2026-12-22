"""Offline guard tests for the opt-in Flashscore lineups smoke test (A13e).

They prove, WITHOUT any network call, that the smoke test stays off and safe: it is skipped for
every value of FANFEED_SMOKE_FLASHSCORE_LINEUPS except exactly 1; its file holds no URL-like text
and no credential words; its default match comes from `_notes.md` and the saved finished answer;
the overrides work; its checks pass on the saved finished answer served by `ReplayFetcher` and
fail on the predicted one; it prints only counts and three players. Real samples are only read.
"""

import asyncio
import importlib.util
import itertools
import re
from pathlib import Path
from types import ModuleType
from typing import Any, Final

import pytest

from fanfeed.domain.enums import Source
from fanfeed.sources.flashscore.incidents_config import build_incidents_url
from fanfeed.sources.flashscore.lineups_adapter import FlashscoreLineupsAdapter
from fanfeed.sources.records import SourceMatchRef
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

ROOT: Final = Path(__file__).resolve().parents[2]
SMOKE_FILE: Final = ROOT / "tests" / "integration" / "test_flashscore_lineups_smoke.py"
SAMPLES: Final = ROOT / "tests" / "fixtures" / "flashscore"
PREDICTED: Final = "lineups_lineup_unpublished_20261219-151852.json"
SWITCH: Final = "FANFEED_SMOKE_FLASHSCORE_LINEUPS"
NOT_ONE: Final = [None, "", "0", "true", "True", "yes", "2", " 1", "1 ", "01", "on"]
URL_LIKE: Final = re.compile(
    r"(?i)(?:https?|wss?)://|www\.|\b[a-z0-9-]+\.(?:com|net|org|io|in|invalid)\b"
)
CREDENTIAL_WORDS: Final = re.compile(r"(?i)cookie|authorization|bearer|api[_-]?key|password|secret")
_COPIES = itertools.count()


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"lineups_smoke_copy_{next(_COPIES)}", SMOKE_FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _need_samples() -> None:
    for name in ("_notes.md", "lineups_finished_20261207-105333.json", PREDICTED):
        if not (SAMPLES / name).is_file():
            pytest.skip(f"real sample {name} is not in tests/fixtures/flashscore")


@pytest.mark.parametrize("value", NOT_ONE)
def test_only_the_exact_value_one_switches_it_on(value: str | None) -> None:
    module = _load()
    env = {} if value is None else {SWITCH: value}
    assert module.smoke_enabled(env) is False
    assert module.smoke_enabled({SWITCH: "1"}) is True


def test_the_skip_condition_follows_the_environment_and_gives_a_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(SWITCH, raising=False)
    mark = _load().pytestmark.mark
    assert mark.name == "skipif" and mark.args == (True,)
    assert SWITCH in mark.kwargs["reason"]
    monkeypatch.setenv(SWITCH, "1")
    assert _load().pytestmark.mark.args == (False,)


def test_the_file_holds_no_url_and_no_credential_words() -> None:
    text = SMOKE_FILE.read_text(encoding="utf-8")
    assert not URL_LIKE.search(text)
    assert not CREDENTIAL_WORDS.search(text)


def test_the_default_target_is_the_finished_sample_match_and_overrides_work() -> None:
    _need_samples()
    module = _load()
    default = module.default_target()
    assert default.event_id == "tUkaf7Sj"
    assert (default.home_team_name, default.away_team_name) == ("Atl. Madrid", "Betis")
    same = module.target_from_environment(default, {module.EVENT_ID_VARIABLE: ""})
    assert same == default
    changed = module.target_from_environment(
        default,
        {
            module.EVENT_ID_VARIABLE: "abcd1234",
            module.HOME_VARIABLE: "H",
            module.AWAY_VARIABLE: "A",
        },
    )
    assert (changed.event_id, changed.home_team_name, changed.away_team_name) == (
        "abcd1234",
        "H",
        "A",
    )


def _replay(module: ModuleType, event_id: str, file_name: str) -> ReplayFetcher:
    routes = {build_incidents_url(event_id): ReplaySelection(file_name=file_name)}
    return ReplayFetcher(SAMPLES.parent, Source.FLASHSCORE, routes=routes)


def test_the_checks_pass_on_the_saved_finished_answer_and_print_little(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _need_samples()
    module = _load()
    target = module.default_target()
    replay = _replay(module, target.event_id, module.FINISHED_SAMPLE_NAME)
    asyncio.run(module._run(replay, target, True), loop_factory=asyncio.SelectorEventLoop)
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "availability: official"
    assert "starters: home 11, away 11" in lines
    assert "saved sample starters: home 11, away 11" in lines
    assert len(lines) == 4 + module.SHOWN_PLAYERS
    assert not any("://" in line for line in lines)


def test_the_checks_fail_on_a_predicted_answer() -> None:
    _need_samples()
    module = _load()
    target = module.LineupsTarget("OK3mBwWi", "Liverpool", "Tottenham")
    replay = _replay(module, target.event_id, PREDICTED)

    async def run() -> Any:
        adapter = FlashscoreLineupsAdapter(replay)
        match = SourceMatchRef(source=Source.FLASHSCORE, match_id=target.event_id)
        return await adapter.fetch_lineups(match, "Liverpool", "Tottenham")

    result = asyncio.run(run(), loop_factory=asyncio.SelectorEventLoop)
    counts = module.starter_counts(result, "Liverpool", "Tottenham")
    with pytest.raises(AssertionError, match="not official"):
        module.check_result(result, target, counts, None)


def test_the_policy_allows_exactly_one_attempt() -> None:
    assert _load().smoke_policy().retry.max_attempts == 1
