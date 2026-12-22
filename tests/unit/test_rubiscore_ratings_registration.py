"""Registration of the Rubiscore ratings adapter in the registry (A15b step 2). Offline.

Fakes are MADE UP. The inner fetchers fail the test if they are ever asked to fetch, and a socket
guard blocks any real connection.
"""

import hashlib
import socket
from pathlib import Path
from typing import Any, Final

import pytest

from fanfeed.config.settings import load_settings
from fanfeed.domain.enums import Source
from fanfeed.sources.capabilities import (
    FixturesProvider,
    MatchDetailProvider,
    RatingsProvider,
)
from fanfeed.sources.default_adapters import build_registry, register_default_adapters
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.events_adapter import FlashscoreEventsAdapter
from fanfeed.sources.parsing import Capability
from fanfeed.sources.registry import AdapterRegistry, DuplicateAdapterError, RegistryError
from fanfeed.sources.rubiscore.ratings_adapter import RubiscoreRatingsAdapter

SAMPLES: Final = Path(__file__).resolve().parents[1] / "fixtures" / "rubiscore"


class ForbiddenInner:
    """MADE UP inner fetcher. Fails the test when asked to fetch, and counts the attempts."""

    def __init__(self) -> None:
        self.calls = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        raise AssertionError("the registry build reached for the network through a fetcher")

    async def aclose(self) -> None:
        return None


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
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


def inners() -> dict[Source, ForbiddenInner]:
    return {source: ForbiddenInner() for source in Source}


def built_registry() -> AdapterRegistry:
    return build_registry(load_settings({}), inners())


def _entries(registry: AdapterRegistry) -> list[tuple[Source, Capability]]:
    return [(s, c) for s in Source for c in Capability if registry.has(s, c)]


def test_the_normal_build_path_registers_the_ratings_adapter_for_ratings() -> None:
    registry = built_registry()
    assert registry.has(Source.RUBISCORE, Capability.RATINGS)
    adapter = registry.ratings(Source.RUBISCORE)
    assert isinstance(adapter, RubiscoreRatingsAdapter)
    assert isinstance(adapter, RatingsProvider)
    assert adapter.source is Source.RUBISCORE
    assert registry.sources_with(Capability.RATINGS) == (Source.RUBISCORE,)


def test_the_ratings_adapter_is_registered_for_ratings_only() -> None:
    registry = built_registry()
    adapter = registry.adapter(Source.RUBISCORE, Capability.RATINGS)
    assert registry.capabilities(Source.RUBISCORE) == {Capability.RATINGS}
    for capability in Capability:
        if capability is not Capability.RATINGS:
            assert not registry.has(Source.RUBISCORE, capability), capability
            assert registry.sources_with(capability) != (Source.RUBISCORE,), capability
    assert adapter is registry.ratings(Source.RUBISCORE)


def test_the_adapter_uses_the_rubiscore_fetcher_of_the_registry_and_no_other() -> None:
    registry = built_registry()
    adapter = registry.ratings(Source.RUBISCORE)
    assert isinstance(adapter, RubiscoreRatingsAdapter)
    assert adapter._fetcher is registry.fetcher(Source.RUBISCORE)
    assert adapter._fetcher is not registry.fetcher(Source.FLASHSCORE)
    assert adapter._fetcher is not registry.fetcher(Source.SCORES365)


def test_the_flashscore_adapters_are_still_registered_and_unchanged() -> None:
    registry = built_registry()
    fixtures = registry.fixtures(Source.FLASHSCORE)
    events = registry.match_detail(Source.FLASHSCORE)
    assert isinstance(fixtures, FlashscoreFixturesAdapter)
    assert isinstance(fixtures, FixturesProvider)
    assert isinstance(events, FlashscoreEventsAdapter)
    assert isinstance(events, MatchDetailProvider)
    assert not isinstance(fixtures, RubiscoreRatingsAdapter)
    assert not isinstance(events, RubiscoreRatingsAdapter)
    # A10b step 2: the Flashscore live state adapter (live state only) is the third entry.
    assert registry.capabilities(Source.FLASHSCORE) == {
        Capability.FIXTURES,
        Capability.LIVE_STATE,
        Capability.MATCH_DETAIL,
        Capability.LINEUPS,
    }
    # A17d step 3: 365Scores is the second source of both.
    both = (Source.FLASHSCORE, Source.SCORES365)
    assert registry.sources_with(Capability.FIXTURES) == both
    assert registry.sources_with(Capability.MATCH_DETAIL) == both
    assert registry.sources_with(Capability.LINEUPS) == both
    assert events._fetcher is registry.fetcher(Source.FLASHSCORE)
    assert fixtures._fetcher is registry.fetcher(Source.FLASHSCORE)


def test_nothing_else_is_registered() -> None:
    registry = built_registry()
    # A17d step 3: the only other entries are the four 365Scores adapters (never ratings).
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


def test_building_twice_gives_two_registries_with_the_adapter_once_each() -> None:
    first, second = built_registry(), built_registry()
    assert first is not second
    for registry in (first, second):
        assert _entries(registry).count((Source.RUBISCORE, Capability.RATINGS)) == 1
    assert first.ratings(Source.RUBISCORE) is not second.ratings(Source.RUBISCORE)


def test_registering_the_defaults_again_raises_the_registry_error_and_changes_nothing() -> None:
    registry = built_registry()
    fixtures = registry.fixtures(Source.FLASHSCORE)
    events = registry.match_detail(Source.FLASHSCORE)
    ratings = registry.ratings(Source.RUBISCORE)
    with pytest.raises(DuplicateAdapterError):
        register_default_adapters(registry)
    assert registry.fixtures(Source.FLASHSCORE) is fixtures
    assert registry.match_detail(Source.FLASHSCORE) is events
    assert registry.ratings(Source.RUBISCORE) is ratings
    assert len(_entries(registry)) == 9


def test_a_second_ratings_adapter_is_the_duplicate_error_for_ratings() -> None:
    registry = built_registry()
    ratings = registry.ratings(Source.RUBISCORE)
    other = RubiscoreRatingsAdapter(registry.fetcher(Source.RUBISCORE))
    with pytest.raises(DuplicateAdapterError) as caught:
        registry.register(other, [Capability.RATINGS])
    assert caught.value.source is Source.RUBISCORE
    assert caught.value.capabilities == (Capability.RATINGS,)
    assert registry.ratings(Source.RUBISCORE) is ratings


def test_the_ratings_adapter_cannot_be_registered_for_another_capability() -> None:
    registry = AdapterRegistry.from_settings(load_settings({}), inners())
    adapter = RubiscoreRatingsAdapter(registry.fetcher(Source.RUBISCORE))
    for capability in (Capability.FIXTURES, Capability.MATCH_DETAIL, Capability.LINEUPS):
        with pytest.raises(RegistryError, match="does not provide"):
            registry.register(adapter, [capability])
    assert registry.capabilities(Source.RUBISCORE) == frozenset()


def test_from_settings_alone_still_registers_nothing() -> None:
    registry = AdapterRegistry.from_settings(load_settings({}), inners())
    assert all(registry.capabilities(source) == frozenset() for source in Source)


def test_building_the_registry_fetches_nothing() -> None:
    all_inners = inners()
    build_registry(load_settings({}), all_inners)
    assert all(inner.calls == 0 for inner in all_inners.values())


def test_the_real_samples_are_unchanged_by_these_tests() -> None:
    if not SAMPLES.is_dir():
        pytest.skip("no real samples in tests/fixtures/rubiscore: nothing to compare")

    def snapshot() -> dict[str, str]:
        return {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(SAMPLES.iterdir())
            if path.is_file()
        }

    before = snapshot()
    built_registry()
    assert snapshot() == before
