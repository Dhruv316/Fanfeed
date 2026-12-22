"""Registration of the Flashscore live state adapter in the registry (A10b step 2). Offline.

Inner fetchers are MADE UP and fail the test if asked to fetch, except the `ReplayFetcher` that
serves the REAL live tab day feed in the end-to-end test. A socket guard blocks any real
connection. The real samples are only read.
"""

import hashlib
from pathlib import Path
from typing import Any, Final

import pytest

from fanfeed.config.settings import load_settings
from fanfeed.domain.enums import Source
from fanfeed.sources.capabilities import LiveStateProvider
from fanfeed.sources.default_adapters import build_registry, register_default_adapters
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.events_adapter import FlashscoreEventsAdapter
from fanfeed.sources.flashscore.live_state_adapter import FlashscoreLiveStateAdapter
from fanfeed.sources.flashscore.live_status_config import build_live_tab_day_feed_url
from fanfeed.sources.parsing import Capability
from fanfeed.sources.registry import AdapterRegistry, DuplicateAdapterError, RegistryError
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.rubiscore.ratings_adapter import RubiscoreRatingsAdapter
from fanfeed.sources.scores365.events_adapter import Scores365EventsAdapter
from fanfeed.sources.scores365.fixtures_adapter import Scores365FixturesAdapter
from fanfeed.sources.scores365.lineups_adapter import Scores365LineupsAdapter
from fanfeed.sources.scores365.live_state_adapter import Scores365LiveStateAdapter
from tests.fakes.scores365_adapter import FORBIDDEN_HEADERS, guard_sockets

SAMPLES: Final = Path(__file__).resolve().parents[1] / "fixtures" / "flashscore"
LIVE_SAMPLE: Final = "live_list_live_20261213-153824.txt"


class ForbiddenInner:
    """MADE UP inner fetcher. Fails the test when asked to fetch, and counts the attempts."""

    def __init__(self) -> None:
        self.calls = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        raise AssertionError("the registry reached for the network through a fetcher")

    async def aclose(self) -> None:
        return None


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    guard_sockets(monkeypatch)


def _inners() -> dict[Source, ForbiddenInner]:
    return {source: ForbiddenInner() for source in Source}


def built_registry() -> AdapterRegistry:
    return build_registry(load_settings({}), _inners())


def _entries(registry: AdapterRegistry) -> list[tuple[Source, Capability]]:
    return [(s, c) for s in Source for c in Capability if registry.has(s, c)]


def test_the_normal_build_path_registers_the_flashscore_live_state_adapter() -> None:
    registry = built_registry()
    assert registry.has(Source.FLASHSCORE, Capability.LIVE_STATE)
    adapter = registry.adapter(Source.FLASHSCORE, Capability.LIVE_STATE)
    assert type(adapter) is FlashscoreLiveStateAdapter
    assert isinstance(adapter, LiveStateProvider)
    assert adapter.source is Source.FLASHSCORE
    assert isinstance(registry.live_state(Source.FLASHSCORE), FlashscoreLiveStateAdapter)


def test_it_uses_the_one_flashscore_fetcher_of_the_registry() -> None:
    registry = built_registry()
    live: Any = registry.live_state(Source.FLASHSCORE)
    fixtures: Any = registry.fixtures(Source.FLASHSCORE)
    assert live._fetcher is registry.fetcher(Source.FLASHSCORE)
    assert live._fetcher is fixtures._fetcher
    assert live._fetcher is not registry.fetcher(Source.SCORES365)


def test_it_is_registered_for_live_state_only() -> None:
    registry = built_registry()
    adapter = registry.live_state(Source.FLASHSCORE)
    assert registry.capabilities(Source.FLASHSCORE) == {
        Capability.FIXTURES,
        Capability.LIVE_STATE,
        Capability.MATCH_DETAIL,
        Capability.LINEUPS,
    }
    for capability in (Capability.FIXTURES, Capability.MATCH_DETAIL, Capability.LINEUPS):
        assert registry.adapter(Source.FLASHSCORE, capability) is not adapter


def test_building_twice_registers_the_adapter_once_in_each_registry() -> None:
    first, second = built_registry(), built_registry()
    for registry in (first, second):
        assert _entries(registry).count((Source.FLASHSCORE, Capability.LIVE_STATE)) == 1
    one = first.live_state(Source.FLASHSCORE)
    assert one is not second.live_state(Source.FLASHSCORE)


def test_a_second_live_state_adapter_is_the_duplicate_error_and_changes_nothing() -> None:
    registry = built_registry()
    registered = registry.live_state(Source.FLASHSCORE)
    other = FlashscoreLiveStateAdapter(registry.fetcher(Source.FLASHSCORE))
    with pytest.raises(DuplicateAdapterError) as caught:
        registry.register(other, [Capability.LIVE_STATE])
    assert caught.value.source is Source.FLASHSCORE
    assert caught.value.capabilities == (Capability.LIVE_STATE,)
    assert registry.live_state(Source.FLASHSCORE) is registered
    with pytest.raises(DuplicateAdapterError):
        register_default_adapters(registry)
    assert registry.live_state(Source.FLASHSCORE) is registered


def test_the_adapter_cannot_be_registered_for_other_capabilities() -> None:
    registry = AdapterRegistry.from_settings(load_settings({}), _inners())
    adapter = FlashscoreLiveStateAdapter(registry.fetcher(Source.FLASHSCORE))
    for capability in (Capability.FIXTURES, Capability.MATCH_DETAIL, Capability.RATINGS):
        with pytest.raises(RegistryError, match="does not provide"):
            registry.register(adapter, [capability])


def test_building_the_registry_fetches_nothing() -> None:
    inners = _inners()
    build_registry(load_settings({}), inners)
    assert all(inner.calls == 0 for inner in inners.values())


def test_the_other_registrations_are_still_present_and_unchanged() -> None:
    registry = built_registry()
    assert type(registry.fixtures(Source.FLASHSCORE)) is FlashscoreFixturesAdapter
    assert type(registry.match_detail(Source.FLASHSCORE)) is FlashscoreEventsAdapter
    assert type(registry.ratings(Source.RUBISCORE)) is RubiscoreRatingsAdapter
    assert type(registry.fixtures(Source.SCORES365)) is Scores365FixturesAdapter
    assert type(registry.live_state(Source.SCORES365)) is Scores365LiveStateAdapter
    assert type(registry.match_detail(Source.SCORES365)) is Scores365EventsAdapter
    assert type(registry.lineups(Source.SCORES365)) is Scores365LineupsAdapter
    assert registry.capabilities(Source.RUBISCORE) == {Capability.RATINGS}
    assert registry.capabilities(Source.SCORES365) == {
        Capability.FIXTURES,
        Capability.LIVE_STATE,
        Capability.MATCH_DETAIL,
        Capability.LINEUPS,
    }
    assert _entries(registry) == [
        (Source.FLASHSCORE, Capability.FIXTURES),
        (Source.FLASHSCORE, Capability.LIVE_STATE),
        (Source.FLASHSCORE, Capability.MATCH_DETAIL),
        (Source.FLASHSCORE, Capability.LINEUPS),
        (Source.RUBISCORE, Capability.RATINGS),
        (Source.SCORES365, Capability.FIXTURES),
        (Source.SCORES365, Capability.LIVE_STATE),
        (Source.SCORES365, Capability.MATCH_DETAIL),
        (Source.SCORES365, Capability.LINEUPS),
    ]


# ---- the capability query: which sources, and what it does NOT say -------------------------------


def test_the_capability_query_lists_flashscore_and_365scores_for_live_state() -> None:
    registry = built_registry()
    assert registry.sources_with(Capability.LIVE_STATE) == (Source.FLASHSCORE, Source.SCORES365)
    # The registry has no primary or fallback role (see docs/BUILD_LOG.md, A17d step 3 and
    # A10b step 2): the order is the order of `Source`, not a priority.
    assert not any(
        hasattr(registry, name) for name in ("primary", "fallback", "primary_for", "roles")
    )


# ---- the registered adapter works end to end -----------------------------------------------------


async def test_the_registered_adapter_gives_the_direct_adapter_result_on_the_real_feed() -> None:
    if not (SAMPLES / LIVE_SAMPLE).is_file():
        pytest.skip(f"{LIVE_SAMPLE} is not in tests/fixtures/flashscore")
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in SAMPLES.iterdir()}

    def replay() -> ReplayFetcher:
        # The LIVE tab sample serves the request built for day offset 0.
        return ReplayFetcher(
            SAMPLES.parent,
            Source.FLASHSCORE,
            routes={build_live_tab_day_feed_url(): ReplaySelection(file_name=LIVE_SAMPLE)},
        )

    direct_replay = replay()
    direct = await FlashscoreLiveStateAdapter(direct_replay).fetch_live_state()

    served = replay()
    forbidden: dict[Source, Any] = dict(_inners())
    forbidden[Source.FLASHSCORE] = served  # the ReplayFetcher takes the place of the real client
    registry = build_registry(load_settings({}), forbidden)
    try:
        from_registry = await registry.live_state(Source.FLASHSCORE).fetch_live_state()
    finally:
        await registry.aclose()

    assert from_registry == direct
    assert len(from_registry.records) == 9
    assert served.served_files == (LIVE_SAMPLE,)
    assert len(served.requests) == len(direct_replay.requests) == 1
    assert served.requests[0].url == direct_replay.requests[0].url
    assert {n.lower() for n in served.requests[0].headers}.isdisjoint(FORBIDDEN_HEADERS)
    for source, inner in forbidden.items():
        if source is not Source.FLASHSCORE:
            assert inner.calls == 0, source
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in SAMPLES.iterdir()} == before
