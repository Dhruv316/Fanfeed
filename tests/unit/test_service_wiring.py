"""What the service wiring builds (A12a step 1): handlers, shared pool, fetchers, replay mode.

The pool and the network client are MADE UP. The real saved samples are only READ (replay); the
tests that need them skip with a reason when they are absent, and a hash check proves that no
test changed them. Nothing here touches the network.
"""

import hashlib
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

import fanfeed.scheduler.service_wiring as wiring
from fanfeed.config.service import load_wiring_config
from fanfeed.config.settings import Settings, load_settings
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import DatabaseUnavailableError
from fanfeed.scheduler.due_jobs import JobKey, JobKind
from fanfeed.scheduler.jobs import JobContext, JobOutcome
from fanfeed.scheduler.service_wiring import SourceSide, build_handlers, build_runner
from fanfeed.sources.fetch.resilient import ResilientFetcher
from fanfeed.sources.flashscore.live_status_config import build_live_tab_day_feed_url
from tests.unit.conftest import FIXTURES, FLASHSCORE_SAMPLES

NEEDED = ("live_list_live_20261213-153824.txt", "fixtures_finished_20261213-205701.txt")
needs_samples = pytest.mark.skipif(
    not (FLASHSCORE_SAMPLES / "_notes.md").is_file()
    or not all((FLASHSCORE_SAMPLES / name).is_file() for name in NEEDED),
    reason="the real Flashscore samples (live list, finished day, _notes.md) are not present",
)
ENV = {"FANFEED_SCHEDULER_ENABLED": "true"}
SAMPLES_ENV = {**ENV, "FANFEED_SOURCES_FROM_SAMPLES": "true"}


class FakePool:
    """The application's pool. Every use is recorded; every connection attempt fails."""

    def __init__(self) -> None:
        self.connection_calls = 0
        self.close_calls = 0

    def connection(self) -> Any:
        self.connection_calls += 1
        raise DatabaseUnavailableError("made-up: no database in this test")

    async def close(self) -> None:
        self.close_calls += 1


class FakeCurlFetcher:
    """Stands in for `CurlFetcher`. Counts what is built and closed. Never fetches."""

    built: list["FakeCurlFetcher"] = []

    def __init__(self, source: Source, config: object) -> None:
        self.source = source
        self.closed = 0
        type(self).built.append(self)

    async def aclose(self) -> None:
        self.closed += 1

    async def fetch(self, request: object) -> object:
        raise AssertionError("no test may fetch")


def hash_tree(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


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


# ---- the network side: one resilient fetcher per source --------------------------------------


async def test_the_network_side_has_one_resilient_fetcher_per_source(
    settings: Settings, fake_curl: type[FakeCurlFetcher]
) -> None:
    side = wiring.build_source_side(settings, from_samples=False)
    assert set(side.fetchers) == set(Source)
    assert all(isinstance(fetcher, ResilientFetcher) for fetcher in side.fetchers.values())
    assert sorted(item.source.value for item in fake_curl.built) == sorted(s.value for s in Source)
    await side.aclose()
    assert [item.closed for item in fake_curl.built] == [1, 1, 1]


async def test_every_restart_builds_a_new_side_so_a_closed_one_is_never_reused(
    settings: Settings, fake_curl: type[FakeCurlFetcher]
) -> None:
    first = wiring.build_source_side(settings, from_samples=False)
    second = wiring.build_source_side(settings, from_samples=False)
    assert first.fetchers[Source.FLASHSCORE] is not second.fetchers[Source.FLASHSCORE]
    assert len(fake_curl.built) == 6
    await first.aclose()
    await second.aclose()


# ---- the handlers ----------------------------------------------------------------------------


async def test_the_fixtures_refresh_and_the_live_poll_are_registered_and_ratings_is_not(
    settings: Settings, fake_curl: type[FakeCurlFetcher]
) -> None:
    config = load_wiring_config("local", ENV)
    assert config.live_update is not None
    side = wiring.build_source_side(settings, from_samples=False)
    handlers = build_handlers(FakePool(), side, config.live_update)
    assert handlers.kinds() == {JobKind.FIXTURES_REFRESH, JobKind.LIVE_POLL}
    assert handlers.get(JobKind.RATINGS_POLL) is None
    await side.aclose()


async def test_the_runner_sees_exactly_the_registered_handlers(
    settings: Settings, fake_curl: type[FakeCurlFetcher]
) -> None:
    runner = build_runner(
        settings=settings, config=load_wiring_config("local", ENV), pool=FakePool()
    )
    jobs = runner.snapshot()["jobs"]
    assert {kind for kind, stats in jobs.items() if stats["handler"]} == {
        "fixtures_refresh",
        "live_poll",
        "events_poll",  # A14d step 3: registered because FANFEED_EVENTS_ENABLED defaults to true
        "lineups_poll",  # A14b: registered because FANFEED_LINEUPS_ENABLED defaults to true
        "links_refresh",  # A18b step 3: registered because FANFEED_LINKS_ENABLED defaults to true
    }
    assert jobs["ratings_poll"]["handler"] is False


def test_a_runner_cannot_be_built_with_the_scheduler_off(settings: Settings) -> None:
    with pytest.raises(ValueError, match="scheduler is off"):
        build_runner(settings=settings, config=load_wiring_config("local", {}), pool=FakePool())


# ---- the runner and the handlers use the application's pool ----------------------------------


@needs_samples
async def test_the_runner_uses_the_applications_pool_and_never_closes_it(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, forbidden_curl: None
) -> None:
    closed: list[str] = []
    real = wiring.build_source_side

    def spy(*args: Any, **kwargs: Any) -> SourceSide:
        side = real(*args, **kwargs)

        async def aclose() -> None:
            closed.append("fetchers")
            await side.aclose()

        return replace(side, aclose=aclose)

    monkeypatch.setattr(wiring, "build_source_side", spy)
    pool = FakePool()
    runner = build_runner(
        settings=settings, config=load_wiring_config("local", SAMPLES_ENV), pool=pool
    )
    await runner.run_once()  # starts, reads the match list from the pool (fails), shuts down
    assert pool.connection_calls >= 1  # the runner read through the application's pool
    assert pool.close_calls == 0  # the pool belongs to the application: not closed here
    assert closed == ["fetchers"]  # the runner closed its own fetchers


@needs_samples
async def test_both_handlers_work_on_the_applications_pool(
    settings: Settings, forbidden_curl: None
) -> None:
    config = load_wiring_config("local", SAMPLES_ENV)
    assert config.live_update is not None
    side = wiring.build_source_side(settings, from_samples=True)
    pool = FakePool()
    handlers = build_handlers(pool, side, config.live_update)
    now = datetime(2026, 12, 13, 15, 40, tzinfo=UTC)
    for kind, source in (
        (JobKind.FIXTURES_REFRESH, Source.FLASHSCORE),
        (JobKind.LIVE_POLL, Source.FLASHSCORE),
    ):
        before = pool.connection_calls
        handler = handlers.get(kind)
        assert handler is not None
        context = JobContext.from_key(JobKey(kind.value, "", source.value), now)
        result = await handler(context)
        assert pool.connection_calls > before, kind  # it reached for the application's pool
        assert result.outcome is JobOutcome.FAILED  # the made-up pool refuses every connection
    assert pool.close_calls == 0
    await side.aclose()


# ---- replay mode: no network client ----------------------------------------------------------


@needs_samples
async def test_samples_mode_reads_the_real_samples_and_creates_no_network_client(
    settings: Settings, forbidden_curl: None
) -> None:
    side = wiring.build_source_side(settings, from_samples=True)
    assert side.fetchers == {}  # no resilient fetcher, so no CurlFetcher either
    live = await side.live.fetch_live_state(0)
    assert len(live.records) > 0
    yesterday = await side.live.fetch_live_state(-1)
    assert len(yesterday.records) > 0
    await side.aclose()


@needs_samples
async def test_samples_mode_serves_the_live_tab_route_with_the_live_sample(
    settings: Settings,
) -> None:
    side = wiring.build_source_side(settings, from_samples=True)
    first = await side.live.fetch_live_state(0)
    again = await side.live.fetch_live_state(0)  # repeated polls keep working (not exhausted)
    assert [record.match_id for record in first.records] == [
        record.match_id for record in again.records
    ]
    assert build_live_tab_day_feed_url().startswith("https://")
    await side.aclose()


def test_samples_mode_with_a_missing_folder_is_a_clear_error(
    settings: Settings, tmp_path: Path
) -> None:
    from fanfeed.pipeline.load_fixtures_command import CommandError

    with pytest.raises(CommandError, match="samples folder"):
        wiring.build_source_side(settings, from_samples=True, samples_dir=tmp_path)


@needs_samples
async def test_a_full_replay_leaves_every_real_sample_unchanged(
    settings: Settings, forbidden_curl: None
) -> None:
    before = hash_tree(FIXTURES / "flashscore")
    side = wiring.build_source_side(settings, from_samples=True)
    await side.live.fetch_live_state(0)
    await side.live.fetch_live_state(-1)
    await side.aclose()
    assert hash_tree(FIXTURES / "flashscore") == before
