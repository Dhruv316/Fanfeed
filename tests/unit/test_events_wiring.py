"""Events poll, A14d step 3: REGISTRATION, the DEV SWITCH and the `plan` line. Offline.

The pool, the network client and the inner fetchers are MADE UP. The real events sample of
Atletico Madrid v Betis (event id tUkaf7Sj) is only READ; tests that need it skip with a reason when
it is absent, and a hash check proves no test changed a sample. Nothing touches the network.
"""

import hashlib
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

import pytest

import fanfeed.scheduler.service_wiring as wiring
from fanfeed.config.events_poll import EventsPollSettings
from fanfeed.config.scheduler import load_scheduler_settings
from fanfeed.config.service import load_service_settings, load_wiring_config
from fanfeed.config.settings import Settings, SettingsError, load_settings
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import SourceEmptyResultError
from fanfeed.scheduler import run_command
from fanfeed.scheduler.due_jobs import JobKind
from fanfeed.scheduler.events_job import EventsPoll
from fanfeed.scheduler.jobs import JobOutcome, JobResult
from fanfeed.scheduler.plan_command import build_rows, events_lines, format_plan
from fanfeed.scheduler.run_command import events_from_access
from fanfeed.scheduler.service_wiring import build_handlers, build_runner
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.records import SourceMatchRef
from fanfeed.sources.registry import AdapterRegistry
from tests.fakes.runner_fakes import START, FixedRandom, made_up_match, make_runner
from tests.unit.conftest import FIXTURES
from tests.unit.test_run_command import ENV as RUN_ENV
from tests.unit.test_run_command import Session, good_loader
from tests.unit.test_service_wiring import ENV, FakeCurlFetcher, FakePool

SAMPLE_FILE = FIXTURES / "flashscore" / "lineups_finished_20261207-105333.json"
needs_sample = pytest.mark.skipif(
    not SAMPLE_FILE.is_file() or not (FIXTURES / "flashscore" / "_notes.md").is_file(),
    reason="the real events sample (lineups_finished_20261207-105333.json) is not present",
)
OFF = {**ENV, "FANFEED_EVENTS_ENABLED": "false"}


@pytest.fixture
def settings() -> Settings:
    return load_settings({"DATABASE_URL": "postgresql://u:pw-made-up-5@db.invalid:5432/postgres"})


@pytest.fixture
def fake_curl(monkeypatch: pytest.MonkeyPatch) -> type[FakeCurlFetcher]:
    FakeCurlFetcher.built = []
    monkeypatch.setattr("fanfeed.sources.fetch.curl_fetcher.CurlFetcher", FakeCurlFetcher)
    return FakeCurlFetcher


@pytest.fixture
def forbidden_curl(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("a network client was created")

    monkeypatch.setattr("fanfeed.sources.fetch.curl_fetcher.CurlFetcher", refuse)


def hash_tree(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture(autouse=True)
def _samples_stay_unchanged():  # type: ignore[no-untyped-def]
    before = hash_tree(FIXTURES)
    yield
    assert hash_tree(FIXTURES) == before, "a real sample file changed"


def ref(match_id: str) -> SourceMatchRef:
    return SourceMatchRef(source=Source.FLASHSCORE, match_id=match_id)


# --- the service wiring ---


async def test_the_service_registers_the_events_poll_on_the_same_flashscore_fetcher(
    settings: Settings, fake_curl: type[FakeCurlFetcher]
) -> None:
    config = load_wiring_config("local", ENV)
    assert config.live_update is not None and config.events is not None
    side = wiring.build_source_side(settings, from_samples=False)
    handlers = build_handlers(
        FakePool(),
        side,
        config.live_update,
        events=config.events,
        scheduler=config.scheduler,
        event_rules=config.event_rules,
    )
    assert handlers.kinds() == {JobKind.FIXTURES_REFRESH, JobKind.LIVE_POLL, JobKind.EVENTS_POLL}
    assert isinstance(handlers.get(JobKind.EVENTS_POLL), EventsPoll)
    flashscore = side.fetchers[Source.FLASHSCORE]
    assert side.events is not None
    assert side.events._fetcher is flashscore  # type: ignore[attr-defined]
    assert side.live._fetcher is flashscore  # type: ignore[attr-defined]
    await side.aclose()


async def test_the_events_poll_is_not_registered_when_events_are_disabled(
    settings: Settings, fake_curl: type[FakeCurlFetcher]
) -> None:
    config = load_wiring_config("local", OFF)
    assert config.events is not None and config.events.events_enabled is False
    runner = build_runner(settings=settings, config=config, pool=FakePool())
    jobs = runner.snapshot()["jobs"]
    assert {kind for kind, stats in jobs.items() if stats["handler"]} == {
        "fixtures_refresh",
        "live_poll",
        "lineups_poll",  # A14b: its own switch, FANFEED_LINEUPS_ENABLED, defaults to true
        "links_refresh",  # A18b step 3: its own switch, FANFEED_LINKS_ENABLED, defaults to true
    }
    assert jobs["events_poll"]["handler"] is False


def test_with_the_scheduler_off_nothing_about_events_is_read_or_created() -> None:
    config = load_wiring_config("local", {})
    assert (config.scheduler, config.runner, config.live_update) == (None, None, None)
    assert (config.events, config.event_rules) == (None, None)
    with pytest.raises(Exception):  # noqa: B017,PT011  (a runner cannot be built: see A12a)
        build_runner(settings=load_settings({}), config=config, pool=FakePool())


def test_a_wrong_events_value_stops_the_start_early_with_the_scheduler_on() -> None:
    with pytest.raises(SettingsError, match="EVENTS_ENABLED"):
        load_wiring_config("local", {**ENV, "FANFEED_EVENTS_ENABLED": "maybe"})
    assert load_wiring_config("local", {"FANFEED_EVENTS_ENABLED": "maybe"}).events is None


async def test_the_planner_and_the_registry_agree_on_the_job_kind_name() -> None:
    assert JobKind.EVENTS_POLL.value == "events_poll"
    handler = _Recorder()
    setup = make_runner(
        {JobKind.EVENTS_POLL: handler},
        matches=[made_up_match("m1", status=MatchStatus.LIVE)],
        rng=FixedRandom(0.0),
        events_settings=EventsPollSettings(),
    )
    await setup.runner.run_once()
    assert [call.key.kind for call in handler.calls] == ["events_poll"]
    assert setup.runner.snapshot()["jobs"]["events_poll"]["handler"] is True


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[Any] = []

    async def __call__(self, context: Any) -> JobResult:
        self.calls.append(context)
        return JobResult(JobOutcome.OK, {})


# --- the dev switch ---


@needs_sample
async def test_the_dev_switch_serves_the_real_events_sample_only_for_its_own_event_id(
    settings: Settings,
    forbidden_curl: None,  # noqa: F811
) -> None:
    side = wiring.build_source_side(settings, from_samples=True)
    assert side.events is not None
    served = await side.events.fetch_events(ref("tUkaf7Sj"), "Atl. Madrid", "Betis")
    assert len(served.records) == 22
    again = await side.events.fetch_events(ref("tUkaf7Sj"), "Atl. Madrid", "Betis")
    assert len(again.records) == 22, "a repeated poll keeps working"
    with pytest.raises(SourceEmptyResultError):
        await side.events.fetch_events(ref("zzzzzzzz"), "Atl. Madrid", "Betis")
    await side.aclose()


@needs_sample
async def test_in_the_dev_switch_the_other_event_ids_of_the_other_samples_are_not_mixed_up(
    settings: Settings,
    forbidden_curl: None,  # noqa: F811
) -> None:
    """Every id other than the one a sample belongs to is an empty result, never a sample."""
    side = wiring.build_source_side(settings, from_samples=True)
    assert side.events is not None
    for other in ("abcdefgh", "tUkaf7SJ", "tUkaf7S", "tUkaf7Sj0"):
        with pytest.raises(SourceEmptyResultError):
            await side.events.fetch_events(ref(other), "Atl. Madrid", "Betis")
    await side.aclose()


def test_production_still_refuses_the_samples_switch() -> None:
    with pytest.raises(SettingsError, match="FANFEED_SOURCES_FROM_SAMPLES"):
        load_service_settings("production", {"FANFEED_SOURCES_FROM_SAMPLES": "true"})


def test_the_samples_events_need_their_notes_file(tmp_path: Path) -> None:
    from fanfeed.pipeline.load_fixtures_command import CommandError, build_samples_events

    with pytest.raises(CommandError, match="Flashscore samples folder"):
        build_samples_events(tmp_path)


# --- the `run` command ---


class _StubEvents:
    source = Source.FLASHSCORE

    async def fetch_events(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("no request in this test")


def _spy(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    real = getattr(run_command, "build_events_poll_handler")  # noqa: B009

    def spy(**kwargs: Any) -> Any:
        calls.append(kwargs)
        return real(**kwargs)

    monkeypatch.setattr("fanfeed.scheduler.run_command.build_events_poll_handler", spy)
    return calls


def test_the_run_command_registers_the_events_poll_when_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _spy(monkeypatch)
    stub = _StubEvents()
    session = Session(good_loader(), events_factory=lambda _access: stub)
    assert session.run("--once") == 0
    assert len(calls) == 1 and calls[0]["adapter"] is stub
    assert calls[0]["poll_settings"].events_enabled is True


def test_the_run_command_does_not_register_it_when_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _spy(monkeypatch)
    asked: list[object] = []

    def factory(access: object) -> None:
        asked.append(access)

    session = Session(good_loader(), events_factory=factory)
    assert session.run("--once", environ={**RUN_ENV, "FANFEED_EVENTS_ENABLED": "false"}) == 0
    assert calls == [] and asked == []


def test_the_run_command_without_a_real_registry_has_no_events_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _spy(monkeypatch)
    assert Session(good_loader()).run("--once") == 0  # a made-up access: nothing to share
    assert calls == []


@needs_sample
def test_the_run_command_in_samples_mode_serves_the_sample_only_for_its_own_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _spy(monkeypatch)
    session = Session(good_loader(), samples_dir=FIXTURES)
    assert session.run("--once", "--from-samples") in (0, 1)
    assert len(calls) == 1
    adapter = calls[0]["adapter"]
    # The adapter reads saved samples (a replay fetcher), never a network client. Serving only
    # the sample's own id is proved on the service side above (the same builder is used here).
    assert type(adapter._fetcher).__name__ == "ReplayFetcher"


def test_the_run_command_shares_the_flashscore_fetcher_of_the_registry(
    settings: Settings,
) -> None:
    class Inner:
        def __init__(self, source: Source) -> None:
            self.source = source

        async def fetch(self, request: Any) -> Any:
            raise AssertionError("no request")

        async def aclose(self) -> None:
            return None

    registry = AdapterRegistry.from_settings(settings, {s: cast(Fetcher, Inner(s)) for s in Source})
    adapter = events_from_access(registry)
    assert adapter is not None
    assert adapter._fetcher is registry.fetcher(Source.FLASHSCORE)  # type: ignore[attr-defined]
    assert events_from_access(object()) is None  # type: ignore[arg-type]


# --- `plan` ---


def _plan(rows: Sequence[Any], events: EventsPollSettings) -> list[str]:
    return events_lines(rows, load_scheduler_settings({}), events)


def test_plan_shows_the_events_poll_as_due_for_a_live_mapped_match() -> None:
    settings = load_scheduler_settings({})
    rows = build_rows([made_up_match("m1", status=MatchStatus.LIVE)], settings, now=START)
    lines = _plan(rows, EventsPollSettings())
    assert any("events poll at the plan time: DUE now, live phase" in line for line in lines)
    text = format_plan(
        rows,
        settings,
        now=START,
        now_from_option=True,
        range_start=START,
        range_end=START,
        hours_override=None,
        events=EventsPollSettings(),
    )
    assert any("events poll" in line for line in text)


def test_plan_shows_not_due_with_no_match_and_off_when_disabled() -> None:
    scheduler = load_scheduler_settings({})
    assert any("not due now" in line for line in _plan([], EventsPollSettings()))
    rows = build_rows([made_up_match("m1")], scheduler, now=START)
    off = _plan(rows, EventsPollSettings(events_enabled=False))
    assert off == ["  events poll: off (FANFEED_EVENTS_ENABLED is false)"]
