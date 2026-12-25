"""The link job in the wiring, the `run` and `plan` commands, `/health` and the dev switch.

A18b step 3. Offline. The pool and the network client are MADE UP. The real 365Scores samples are
only READ; a test that needs them skips with a reason when they are absent.
"""

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

import fanfeed.scheduler.service_wiring as wiring
from fanfeed.api import create_app
from fanfeed.config.links import LinksSettings
from fanfeed.config.scheduler import load_scheduler_settings
from fanfeed.config.service import load_wiring_config
from fanfeed.config.settings import Settings, SettingsError, load_settings
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import DatabaseTimeoutError, SourceBlockedError
from fanfeed.pipeline.load_fixtures_command import CommandError
from fanfeed.scheduler import plan_command, run_command
from fanfeed.scheduler.due_jobs import JobKind
from fanfeed.scheduler.health_report import (
    LINKS_SUMMARY_KEYS,
    RecordingLinkSource,
    SourceTelemetry,
    build_scheduler_report,
)
from fanfeed.scheduler.runner import Runner
from fanfeed.scheduler.service_status import SchedulerState, SchedulerStatusHolder
from fanfeed.scheduler.service_wiring import build_handlers, build_runner, build_source_side
from tests.fakes.runner_fakes import FakeClock, make_runner
from tests.fakes.service_fakes import asgi_get
from tests.unit.conftest import FIXTURES
from tests.unit.match_link_real_helpers import LEAGUES, fixture_hashes
from tests.unit.test_links_handler import NOW, PL, SECRET, handler, two_leagues
from tests.unit.test_service_wiring import FakeCurlFetcher, FakePool

ENV = {"FANFEED_SCHEDULER_ENABLED": "true"}
OFF = {**ENV, "FANFEED_LINKS_ENABLED": "false"}
# A made-up bound for this test: the `/health` body with two leagues and every job registered.
MAX_HEALTH_BYTES = 4096

needs_samples = pytest.mark.skipif(
    not (FIXTURES / "scores365" / "_notes.md").is_file()
    or not (FIXTURES / "flashscore" / "_notes.md").is_file(),
    reason="the real 365Scores and Flashscore samples are not present",
)


@pytest.fixture
def settings() -> Settings:
    return load_settings({"DATABASE_URL": "postgresql://u:pw-made-up-5@db.invalid:5432/postgres"})


@pytest.fixture
def fake_curl(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeCurlFetcher.built = []
    monkeypatch.setattr("fanfeed.sources.fetch.curl_fetcher.CurlFetcher", FakeCurlFetcher)


# ---- registration --------------------------------------------------------------------------------


async def test_the_link_job_uses_the_shared_365scores_fetcher(
    settings: Settings, fake_curl: None
) -> None:
    config = load_wiring_config("local", ENV)
    assert config.live_update is not None
    side = build_source_side(settings, from_samples=False)
    handlers = build_handlers(
        FakePool(), side, config.live_update, links=config.links, link_rules=config.link_rules
    )
    assert JobKind.LINKS_REFRESH in handlers.kinds()
    shared = side.fetchers[Source.SCORES365]
    assert side.links is not None
    assert side.links._fetcher is shared  # type: ignore[attr-defined]
    others: object = side.fixtures.fixtures(Source.SCORES365)
    assert others._fetcher is shared  # type: ignore[attr-defined]
    assert shared._retrying._policy.max_attempts == 1
    await side.aclose()


@pytest.mark.parametrize(("env", "registered"), [(ENV, True), (OFF, False)])
async def test_the_switch_decides_the_registration(
    settings: Settings, fake_curl: None, env: dict[str, str], registered: bool
) -> None:
    config = load_wiring_config("local", env)
    runner = build_runner(settings=settings, config=config, pool=FakePool())
    assert runner.snapshot()["jobs"]["links_refresh"]["handler"] is registered


def test_with_the_scheduler_off_nothing_about_links_is_read_or_created(
    settings: Settings,
) -> None:
    config = load_wiring_config("local", {"FANFEED_LINKS_ENABLED": "nonsense"})
    assert (config.links, config.link_rules) == (None, None)
    service = wiring.build_scheduler_service(settings, config, None)
    assert service.supervisor is None
    assert "links_refresh" not in service.report().model_dump(mode="json")["jobs"]


def test_a_wrong_links_value_stops_the_start_with_the_scheduler_on() -> None:
    with pytest.raises(SettingsError, match="LINKS_ENABLED"):
        load_wiring_config("local", {**ENV, "FANFEED_LINKS_ENABLED": "maybe"})


@pytest.mark.parametrize(("switch", "registered"), [("true", True), ("false", False)])
def test_the_run_command_registers_the_link_job(
    monkeypatch: pytest.MonkeyPatch, fake_curl: None, switch: str, registered: bool
) -> None:
    built: list[Any] = []

    class Spy(Runner):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)
            built.append(kwargs)

        async def run_once(self) -> bool:
            return True

    monkeypatch.setattr(run_command, "Runner", Spy)
    adapters: list[Any] = []
    real_factory = run_command.links_from_access

    def links_factory(access: Any) -> Any:
        adapter = real_factory(access)
        assert adapter is not None
        assert adapter._fetcher is access.fetcher(Source.SCORES365)  # type: ignore[attr-defined]
        assert access.fetcher(Source.SCORES365)._retrying._policy.max_attempts == 1
        adapters.append(adapter)
        return adapter

    wired = run_command.Wiring(
        database_factory=lambda _settings: FakePool(),  # type: ignore[arg-type, return-value]
        links_factory=links_factory,
        install_signals=lambda _loop, _stop: lambda: None,
        setup_logging=lambda _level: None,
    )
    env = {"DATABASE_URL": "postgresql://u:pw@db.invalid/x", "FANFEED_LINKS_ENABLED": switch}
    assert run_command.main(["--once"], env, out=lambda _: None, wiring=wired) == 0
    assert (JobKind.LINKS_REFRESH in built[0]["handlers"].kinds()) is registered
    assert (built[0]["links_settings"] is not None) is registered
    assert len(adapters) == int(registered)


@needs_samples
def test_the_run_command_from_samples_uses_the_saved_day_lists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built: list[Any] = []

    class Spy(Runner):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)
            built.append(kwargs)

        async def run_once(self) -> bool:
            return True

    def refuse(*args: object) -> Any:
        raise AssertionError("a live source side was built")

    monkeypatch.setattr(run_command, "Runner", Spy)
    wired = run_command.Wiring(
        database_factory=lambda _settings: FakePool(),  # type: ignore[arg-type, return-value]
        live_access_factory=refuse,
        links_factory=refuse,
        install_signals=lambda _loop, _stop: lambda: None,
        setup_logging=lambda _level: None,
    )
    env = {"DATABASE_URL": "postgresql://u:pw@db.invalid/x"}
    argv = ["--once", "--from-samples"]
    assert run_command.main(argv, env, out=lambda _: None, wiring=wired) == 0
    assert JobKind.LINKS_REFRESH in built[0]["handlers"].kinds()


def test_plan_lists_the_link_job() -> None:
    on = plan_command.links_lines(LinksSettings())
    assert "links_refresh job: first run 1 min after" in on[0] and "every 6 h" in on[0]
    off = plan_command.links_lines(LinksSettings(links_enabled=False))
    assert off == ["  links_refresh job: off (FANFEED_LINKS_ENABLED is false)"]
    now = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
    lines = plan_command.format_plan(
        [],
        load_scheduler_settings({}),
        now=now,
        now_from_option=True,
        range_start=now,
        range_end=now,
        hours_override=None,
        links=LinksSettings(),
    )
    assert on[0] in lines


# ---- the dev switch ------------------------------------------------------------------------------


@needs_samples
async def test_the_dev_switch_replays_the_real_day_lists_without_a_network_client(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("a network client or connection was made")

    before = fixture_hashes()
    monkeypatch.setattr("fanfeed.sources.fetch.curl_fetcher.CurlFetcher", refuse)
    side = build_source_side(settings, from_samples=True)
    assert side.links is not None
    for league in LEAGUES:
        for _ in range(2):  # repeated runs are not exhausted
            parsed = await side.links.fetch_fixtures(league, date(2026, 12, 26))
            assert parsed.records
            assert {record.league_name for record in parsed.records} == {league}
    await side.aclose()
    assert fixture_hashes() == before


def test_the_dev_switch_without_365scores_samples_says_so(tmp_path: Path) -> None:
    from fanfeed.pipeline.link_fixtures_command import LazySampleDayLists

    with pytest.raises(CommandError, match="365Scores samples"):
        LazySampleDayLists(tmp_path)


def test_production_still_refuses_the_dev_switch() -> None:
    with pytest.raises(SettingsError, match="development switch"):
        load_wiring_config("production", {"FANFEED_SOURCES_FROM_SAMPLES": "true"})


# ---- /health -------------------------------------------------------------------------------------


async def health_of(setup: Any, telemetry: SourceTelemetry) -> tuple[int, dict[str, Any], str]:
    status = SchedulerStatusHolder(SchedulerState.RUNNING)
    status.watch_runner(setup.runner)
    app = create_app(
        Settings(),
        scheduler_reader=lambda: build_scheduler_report(
            enabled=True, status=status, telemetry=telemetry
        ),
    )
    code, body = await asgi_get(app)
    return code, body, json.dumps(body, separators=(",", ":"))


def make_link_runner(job: Any) -> Any:
    """A runner on the made-up clock of the step 2 fakes, with only the link job."""
    return make_runner(
        {JobKind.LINKS_REFRESH: job}, links_settings=LinksSettings(), clock=FakeClock(NOW)
    )


async def run_link_job(setup: Any) -> None:
    """Start, move past the 60 s start delay, and let the one due job finish."""
    await setup.runner.start()
    await setup.runner.tick()
    for _ in range(40):
        await setup.clock.sleep(2.0)
        await setup.runner.tick()


async def test_health_shows_the_link_job_with_counts_and_coverage_only() -> None:
    repository, games = two_leagues()
    job, _ = handler(repository, games)
    setup = make_link_runner(job)
    await run_link_job(setup)
    queries = sum(repository.queries.values())
    code, body, text = await health_of(setup, SourceTelemetry())
    assert sum(repository.queries.values()) == queries  # /health asks the database nothing
    assert code == 200
    entry = body["scheduler"]["jobs"]["links_refresh"]
    assert (entry["ok"], entry["failed"], entry["last_outcome"]) == (1, 0, "ok")
    assert entry["summary"][f"{PL}.coverage_percent"] == 100
    assert entry["summary"]["total.linked_new"] == 2
    assert set(entry["summary"]) <= LINKS_SUMMARY_KEYS
    for word in (SECRET, "Club", "made-up", "m-", "g-", "http"):
        assert word not in text, word
    assert len(text.encode()) < MAX_HEALTH_BYTES
    await setup.runner.shutdown()


@pytest.mark.parametrize("failure", ["blocked", "database"])
async def test_health_answers_200_while_the_job_is_failing(
    failure: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, games = two_leagues()
    telemetry = SourceTelemetry()
    if failure == "blocked":
        games[PL] = SourceBlockedError(Source.SCORES365, f"MADE UP {SECRET}")
    else:

        async def broken(*args: object) -> Any:
            raise DatabaseTimeoutError(f"MADE UP {SECRET}")

        monkeypatch.setattr(repository, "load_aliases", broken)
    job, adapter = handler(repository, games)
    adapter_seen = RecordingLinkSource(adapter, telemetry)
    job._adapter = adapter_seen
    setup = make_link_runner(job)
    await run_link_job(setup)
    code, body, text = await health_of(setup, telemetry)
    assert code == 200
    assert body["scheduler"]["jobs"]["links_refresh"]["last_outcome"] == "failed"
    if failure == "blocked":
        assert body["scheduler"]["sources"]["scores365"]["last_error"] == "blocked"
    assert SECRET not in text
    await setup.runner.shutdown()


async def test_health_answers_200_while_the_job_is_mid_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    repository, games = two_leagues()
    job, adapter = handler(repository, games)
    gate = asyncio.Event()

    async def waiting(*args: object) -> Any:
        await gate.wait()
        raise OSError("MADE UP")

    monkeypatch.setattr(adapter, "fetch_fixtures", waiting)
    setup = make_link_runner(job)
    await run_link_job(setup)
    code, body, _ = await health_of(setup, SourceTelemetry())
    entry = body["scheduler"]["jobs"]["links_refresh"]
    assert (code, entry["started"], entry["last_outcome"]) == (200, 1, None)
    gate.set()
    await setup.runner.shutdown()
