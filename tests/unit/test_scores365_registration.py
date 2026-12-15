"""Registration of the four 365Scores adapters in the registry (A17d step 3). Offline.

Fakes are MADE UP. The inner fetchers fail the test if they are ever asked to fetch, except the
`ReplayFetcher` that serves one real sample in the end-to-end tests. A socket guard blocks any
real connection. The real samples are only read.
"""

from datetime import datetime
from typing import Any, Final

import pytest

from fanfeed.config.settings import load_settings
from fanfeed.domain.enums import Source
from fanfeed.sources.capabilities import (
    FixturesProvider,
    LineupsProvider,
    LiveStateProvider,
    MatchDetailProvider,
    RatingsProvider,
)
from fanfeed.sources.default_adapters import build_registry, register_default_adapters
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.events_adapter import FlashscoreEventsAdapter
from fanfeed.sources.parsing import Capability
from fanfeed.sources.records import SourceMatchRef
from fanfeed.sources.registry import (
    AdapterNotRegisteredError,
    AdapterRegistry,
    DuplicateAdapterError,
    RegistryError,
)
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.rubiscore.ratings_adapter import RubiscoreRatingsAdapter
from fanfeed.sources.scores365.events_adapter import Scores365EventsAdapter
from fanfeed.sources.scores365.fixtures_adapter import Scores365FixturesAdapter
from fanfeed.sources.scores365.lineups_adapter import Scores365LineupsAdapter
from fanfeed.sources.scores365.live_state_adapter import Scores365LiveStateAdapter
from fanfeed.sources.scores365.request_config import LA_LIGA_KEY
from tests.fakes.scores365_adapter import (
    FORBIDDEN_HEADERS,
    SAMPLES,
    guard_sockets,
    notes_parameter,
    real_bytes,
    sample_hashes,
)

DAY_SAMPLE: Final = "fixtures_na_20261211-103835.json"
FINISHED: Final = "match_detail_finished_20261211-103835.json"

# The four capabilities 365Scores provides, with the adapter class and protocol of each.
PROVIDED: Final = (
    (Capability.FIXTURES, Scores365FixturesAdapter, FixturesProvider),
    (Capability.LIVE_STATE, Scores365LiveStateAdapter, LiveStateProvider),
    (Capability.MATCH_DETAIL, Scores365EventsAdapter, MatchDetailProvider),
    (Capability.LINEUPS, Scores365LineupsAdapter, LineupsProvider),
)
FOUR: Final = frozenset(capability for capability, _, _ in PROVIDED)

# What the capability query (`AdapterRegistry.sources_with`) answers, in `Source` order.
# Flashscore has no live state or lineups adapter yet, so 365Scores is the only source of both.
SOURCES_WITH: Final = {
    Capability.FIXTURES: (Source.FLASHSCORE, Source.SCORES365),
    Capability.LIVE_STATE: (Source.FLASHSCORE, Source.SCORES365),
    Capability.MATCH_DETAIL: (Source.FLASHSCORE, Source.SCORES365),
    Capability.LINEUPS: (Source.SCORES365,),
    Capability.RATINGS: (Source.RUBISCORE,),
}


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


def inners() -> dict[Source, ForbiddenInner]:
    return {source: ForbiddenInner() for source in Source}


def built_registry() -> AdapterRegistry:
    return build_registry(load_settings({}), inners())


def _entries(registry: AdapterRegistry) -> list[tuple[Source, Capability]]:
    return [(s, c) for s in Source for c in Capability if registry.has(s, c)]


def _ref(game_id: str) -> SourceMatchRef:
    return SourceMatchRef(source=Source.SCORES365, match_id=game_id)


# ---- what the build registers -------------------------------------------------------------------


@pytest.mark.parametrize(("capability", "adapter_class", "protocol"), PROVIDED)
def test_the_normal_build_path_registers_each_365scores_adapter(
    capability: Capability, adapter_class: type, protocol: type
) -> None:
    registry = built_registry()
    assert registry.has(Source.SCORES365, capability)
    adapter = registry.adapter(Source.SCORES365, capability)
    assert type(adapter) is adapter_class
    assert isinstance(adapter, protocol)
    assert adapter.source is Source.SCORES365


def test_the_typed_lookups_return_the_registered_adapters() -> None:
    registry = built_registry()
    assert isinstance(registry.fixtures(Source.SCORES365), Scores365FixturesAdapter)
    assert isinstance(registry.live_state(Source.SCORES365), Scores365LiveStateAdapter)
    assert isinstance(registry.match_detail(Source.SCORES365), Scores365EventsAdapter)
    assert isinstance(registry.lineups(Source.SCORES365), Scores365LineupsAdapter)


def test_each_adapter_is_registered_for_its_own_capability_only() -> None:
    registry = built_registry()
    assert registry.capabilities(Source.SCORES365) == FOUR
    adapters = [registry.adapter(Source.SCORES365, capability) for capability in FOUR]
    assert len({id(adapter) for adapter in adapters}) == 4
    for capability, adapter_class, _ in PROVIDED:
        for other in FOUR - {capability}:
            assert type(registry.adapter(Source.SCORES365, other)) is not adapter_class


def test_all_four_adapters_use_the_one_365scores_fetcher_of_the_registry() -> None:
    registry = built_registry()
    for capability in FOUR:
        adapter: Any = registry.adapter(Source.SCORES365, capability)
        assert adapter._fetcher is registry.fetcher(Source.SCORES365), capability
        assert adapter._fetcher is not registry.fetcher(Source.FLASHSCORE), capability
        assert adapter._fetcher is not registry.fetcher(Source.RUBISCORE), capability


# ---- ratings are not registered for 365Scores ---------------------------------------------------


def test_ratings_is_not_registered_for_365scores() -> None:
    registry = built_registry()
    assert not registry.has(Source.SCORES365, Capability.RATINGS)
    assert Capability.RATINGS not in registry.capabilities(Source.SCORES365)
    with pytest.raises(AdapterNotRegisteredError) as caught:
        registry.ratings(Source.SCORES365)
    assert caught.value.source is Source.SCORES365
    assert caught.value.capability is Capability.RATINGS
    with pytest.raises(AdapterNotRegisteredError):
        registry.adapter(Source.SCORES365, Capability.RATINGS)


def test_rubiscore_is_still_the_only_ratings_source() -> None:
    registry = built_registry()
    assert registry.sources_with(Capability.RATINGS) == (Source.RUBISCORE,)
    adapter = registry.ratings(Source.RUBISCORE)
    assert isinstance(adapter, RubiscoreRatingsAdapter)
    assert isinstance(adapter, RatingsProvider)
    assert registry.capabilities(Source.RUBISCORE) == {Capability.RATINGS}


def test_no_365scores_adapter_can_be_registered_for_ratings() -> None:
    registry = AdapterRegistry.from_settings(load_settings({}), inners())
    fetcher = registry.fetcher(Source.SCORES365)
    adapters = (
        Scores365FixturesAdapter(fetcher),
        Scores365LiveStateAdapter(fetcher),
        Scores365EventsAdapter(fetcher),
        Scores365LineupsAdapter(fetcher),
    )
    for adapter in adapters:
        with pytest.raises(RegistryError, match="does not provide"):
            registry.register(adapter, [Capability.RATINGS])
    assert registry.capabilities(Source.SCORES365) == frozenset()


# ---- building twice, duplicates -----------------------------------------------------------------


def test_building_twice_gives_two_registries_with_each_adapter_once() -> None:
    first, second = built_registry(), built_registry()
    assert first is not second
    for registry in (first, second):
        entries = _entries(registry)
        for capability in FOUR:
            assert entries.count((Source.SCORES365, capability)) == 1, capability
    for capability in FOUR:
        one = first.adapter(Source.SCORES365, capability)
        two = second.adapter(Source.SCORES365, capability)
        assert one is not two, capability


def test_registering_the_defaults_again_raises_the_registry_error_and_changes_nothing() -> None:
    registry = built_registry()
    before = {
        (source, capability): registry.adapter(source, capability)
        for source, capability in _entries(registry)
    }
    with pytest.raises(DuplicateAdapterError):
        register_default_adapters(registry)
    after = {
        (source, capability): registry.adapter(source, capability)
        for source, capability in _entries(registry)
    }
    assert after == before
    assert all(after[key] is adapter for key, adapter in before.items())


@pytest.mark.parametrize(("capability", "adapter_class", "protocol"), PROVIDED)
def test_a_second_365scores_adapter_is_the_duplicate_error(
    capability: Capability, adapter_class: type, protocol: type
) -> None:
    registry = built_registry()
    registered = registry.adapter(Source.SCORES365, capability)
    other = adapter_class(registry.fetcher(Source.SCORES365))
    with pytest.raises(DuplicateAdapterError) as caught:
        registry.register(other, [capability])
    assert caught.value.source is Source.SCORES365
    assert caught.value.capabilities == (capability,)
    assert registry.adapter(Source.SCORES365, capability) is registered


def test_from_settings_alone_still_registers_nothing() -> None:
    registry = AdapterRegistry.from_settings(load_settings({}), inners())
    assert all(registry.capabilities(source) == frozenset() for source in Source)


def test_building_the_registry_fetches_nothing() -> None:
    all_inners = inners()
    build_registry(load_settings({}), all_inners)
    assert all(inner.calls == 0 for inner in all_inners.values())


# ---- Flashscore and Rubiscore are unchanged -----------------------------------------------------


def test_the_flashscore_and_rubiscore_registrations_are_still_present_and_unchanged() -> None:
    registry = built_registry()
    assert type(registry.fixtures(Source.FLASHSCORE)) is FlashscoreFixturesAdapter
    assert type(registry.match_detail(Source.FLASHSCORE)) is FlashscoreEventsAdapter
    assert type(registry.ratings(Source.RUBISCORE)) is RubiscoreRatingsAdapter
    # A10b step 2: the Flashscore live state adapter (live state only) is the third entry.
    assert registry.capabilities(Source.FLASHSCORE) == {
        Capability.FIXTURES,
        Capability.LIVE_STATE,
        Capability.MATCH_DETAIL,
    }
    assert registry.capabilities(Source.RUBISCORE) == {Capability.RATINGS}
    flashscore: Any = registry.fixtures(Source.FLASHSCORE)
    flashscore_events: Any = registry.match_detail(Source.FLASHSCORE)
    rubiscore: Any = registry.ratings(Source.RUBISCORE)
    assert flashscore._fetcher is registry.fetcher(Source.FLASHSCORE)
    assert flashscore_events._fetcher is registry.fetcher(Source.FLASHSCORE)
    assert rubiscore._fetcher is registry.fetcher(Source.RUBISCORE)


# ---- the capability query -----------------------------------------------------------------------


@pytest.mark.parametrize("capability", list(Capability))
def test_the_capability_query_lists_the_sources_that_provide_it(capability: Capability) -> None:
    registry = built_registry()
    assert registry.sources_with(capability) == SOURCES_WITH[capability]
    for source in Source:
        assert registry.has(source, capability) == (source in SOURCES_WITH[capability])


def test_the_capability_query_lists_flashscore_and_365scores_for_the_shared_capabilities() -> None:
    registry = built_registry()
    for capability in (Capability.FIXTURES, Capability.LIVE_STATE, Capability.MATCH_DETAIL):
        assert registry.sources_with(capability) == (Source.FLASHSCORE, Source.SCORES365)
    assert Source.FLASHSCORE not in registry.sources_with(Capability.LINEUPS)
    assert Source.SCORES365 in registry.sources_with(Capability.LINEUPS)


# ---- each registered adapter works end to end with a ReplayFetcher ------------------------------


def _replay(sample: str) -> ReplayFetcher:
    return ReplayFetcher(SAMPLES.parent, Source.SCORES365, ReplaySelection(file_name=sample))


def _registry_with(replay: ReplayFetcher) -> tuple[AdapterRegistry, dict[Source, ForbiddenInner]]:
    forbidden = inners()
    inner: dict[Source, Any] = dict(forbidden)
    inner[Source.SCORES365] = replay  # the ReplayFetcher takes the place of the real client
    return build_registry(load_settings({}), inner), forbidden


def _check_one_request(
    replay: ReplayFetcher, direct: ReplayFetcher, sample: str, forbidden: dict[Source, Any]
) -> None:
    assert replay.served_files == (sample,)
    assert len(replay.requests) == 1
    assert len(direct.requests) == 1
    assert replay.requests[0].url == direct.requests[0].url
    assert {name.lower() for name in replay.requests[0].headers}.isdisjoint(FORBIDDEN_HEADERS)
    # No other source's fetcher was ever asked for anything.
    for source, fetcher in forbidden.items():
        if source is not Source.SCORES365:
            assert fetcher.calls == 0, source


async def test_the_registered_fixtures_adapter_gives_the_direct_adapter_result() -> None:
    real_bytes(DAY_SAMPLE)
    day = datetime.strptime(notes_parameter(DAY_SAMPLE, "startDate"), "%d/%m/%Y").date()
    before = sample_hashes()
    direct_replay = _replay(DAY_SAMPLE)
    direct = await Scores365FixturesAdapter(direct_replay).fetch_fixtures(LA_LIGA_KEY, day)

    replay = _replay(DAY_SAMPLE)
    registry, forbidden = _registry_with(replay)
    try:
        adapter = registry.fixtures(Source.SCORES365)
        assert isinstance(adapter, Scores365FixturesAdapter)
        from_registry = await adapter.fetch_fixtures(LA_LIGA_KEY, day)
    finally:
        await registry.aclose()

    assert from_registry == direct
    assert len(from_registry.records) > 0
    _check_one_request(replay, direct_replay, DAY_SAMPLE, forbidden)
    assert sample_hashes() == before


async def test_the_registered_live_state_adapter_gives_the_direct_adapter_result() -> None:
    real_bytes(FINISHED)
    game_id = notes_parameter(FINISHED, "gameId")
    before = sample_hashes()
    direct_replay = _replay(FINISHED)
    direct = await Scores365LiveStateAdapter(direct_replay).fetch_live_state(game_id)

    replay = _replay(FINISHED)
    registry, forbidden = _registry_with(replay)
    try:
        adapter = registry.live_state(Source.SCORES365)
        assert isinstance(adapter, Scores365LiveStateAdapter)
        from_registry = await adapter.fetch_live_state(game_id)
    finally:
        await registry.aclose()

    assert from_registry == direct
    assert [record.match_id for record in from_registry.records] == [game_id]
    _check_one_request(replay, direct_replay, FINISHED, forbidden)
    assert sample_hashes() == before


async def test_the_registered_events_adapter_gives_the_direct_adapter_result() -> None:
    real_bytes(FINISHED)
    game_id = notes_parameter(FINISHED, "gameId")
    before = sample_hashes()
    direct_replay = _replay(FINISHED)
    direct = await Scores365EventsAdapter(direct_replay).fetch_events(_ref(game_id))

    replay = _replay(FINISHED)
    registry, forbidden = _registry_with(replay)
    try:
        adapter = registry.match_detail(Source.SCORES365)
        assert isinstance(adapter, Scores365EventsAdapter)
        from_registry = await adapter.fetch_events(_ref(game_id))
    finally:
        await registry.aclose()

    assert from_registry == direct
    assert len(from_registry.records) > 0
    _check_one_request(replay, direct_replay, FINISHED, forbidden)
    assert sample_hashes() == before


async def test_the_registered_lineups_adapter_gives_the_direct_adapter_result() -> None:
    real_bytes(FINISHED)
    game_id = notes_parameter(FINISHED, "gameId")
    before = sample_hashes()
    direct_replay = _replay(FINISHED)
    direct = await Scores365LineupsAdapter(direct_replay).fetch_lineups(_ref(game_id))

    replay = _replay(FINISHED)
    registry, forbidden = _registry_with(replay)
    try:
        adapter = registry.lineups(Source.SCORES365)
        assert isinstance(adapter, Scores365LineupsAdapter)
        from_registry = await adapter.fetch_lineups(_ref(game_id))
    finally:
        await registry.aclose()

    assert from_registry == direct
    assert len(from_registry.records) > 0
    _check_one_request(replay, direct_replay, FINISHED, forbidden)
    assert sample_hashes() == before


# ---- the real samples are unchanged -------------------------------------------------------------


def test_the_real_samples_are_unchanged_by_building_the_registry() -> None:
    if not SAMPLES.is_dir():
        pytest.skip("no real samples in tests/fixtures/scores365: nothing to compare")
    before = sample_hashes()
    assert before
    built_registry()
    assert sample_hashes() == before
