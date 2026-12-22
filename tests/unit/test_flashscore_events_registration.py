"""Registration of the Flashscore events adapter in the registry (A13c step 2). Offline.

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
from fanfeed.sources.capabilities import FixturesProvider, MatchDetailProvider
from fanfeed.sources.default_adapters import build_registry, register_default_adapters
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.events_adapter import FlashscoreEventsAdapter
from fanfeed.sources.parsing import Capability
from fanfeed.sources.registry import AdapterRegistry, DuplicateAdapterError, RegistryError

SAMPLES: Final = Path(__file__).resolve().parents[1] / "fixtures" / "flashscore"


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


def test_the_normal_build_path_registers_the_events_adapter_for_match_detail() -> None:
    registry = built_registry()
    assert registry.has(Source.FLASHSCORE, Capability.MATCH_DETAIL)
    adapter = registry.match_detail(Source.FLASHSCORE)
    assert isinstance(adapter, FlashscoreEventsAdapter)
    assert isinstance(adapter, MatchDetailProvider)
    assert adapter.source is Source.FLASHSCORE
    # A17d step 3: 365Scores is the second match detail source.
    both = (Source.FLASHSCORE, Source.SCORES365)
    assert registry.sources_with(Capability.MATCH_DETAIL) == both


def test_the_events_adapter_is_registered_for_match_detail_only() -> None:
    registry = built_registry()
    adapter = registry.adapter(Source.FLASHSCORE, Capability.MATCH_DETAIL)
    for capability in Capability:
        if capability is not Capability.MATCH_DETAIL and registry.has(
            Source.FLASHSCORE, capability
        ):
            assert registry.adapter(Source.FLASHSCORE, capability) is not adapter
    # A10b step 2: the Flashscore live state adapter (live state only) is the third entry.
    assert registry.capabilities(Source.FLASHSCORE) == {
        Capability.FIXTURES,
        Capability.LIVE_STATE,
        Capability.MATCH_DETAIL,
        Capability.LINEUPS,
    }


def test_the_fixtures_adapter_is_still_registered_and_unchanged() -> None:
    registry = built_registry()
    fixtures = registry.fixtures(Source.FLASHSCORE)
    assert isinstance(fixtures, FlashscoreFixturesAdapter)
    assert isinstance(fixtures, FixturesProvider)
    assert not isinstance(fixtures, FlashscoreEventsAdapter)
    # A17d step 3: 365Scores is the second fixtures source.
    assert registry.sources_with(Capability.FIXTURES) == (Source.FLASHSCORE, Source.SCORES365)
    # The two adapters are two objects, and both use the registry's one Flashscore fetcher.
    events = registry.match_detail(Source.FLASHSCORE)
    assert isinstance(events, FlashscoreEventsAdapter)
    assert id(events) != id(fixtures)
    assert events._fetcher is registry.fetcher(Source.FLASHSCORE)
    assert fixtures._fetcher is registry.fetcher(Source.FLASHSCORE)


def test_nothing_else_is_registered() -> None:
    registry = built_registry()
    # A15b step 2: the Rubiscore ratings adapter (ratings only). A17d step 3: the four 365Scores
    # adapters (fixtures, live state, match detail, lineups; never ratings).
    assert registry.capabilities(Source.RUBISCORE) == {Capability.RATINGS}
    assert registry.capabilities(Source.SCORES365) == {
        Capability.FIXTURES,
        Capability.LIVE_STATE,
        Capability.MATCH_DETAIL,
        Capability.LINEUPS,
    }
    entries = [(s, c) for s in Source for c in Capability if registry.has(s, c)]
    assert entries == [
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
        entries = [(s, c) for s in Source for c in Capability if registry.has(s, c)]
        assert entries.count((Source.FLASHSCORE, Capability.MATCH_DETAIL)) == 1
    assert first.match_detail(Source.FLASHSCORE) is not second.match_detail(Source.FLASHSCORE)


def test_registering_the_defaults_again_raises_the_registry_error_and_changes_nothing() -> None:
    registry = built_registry()
    fixtures = registry.fixtures(Source.FLASHSCORE)
    events = registry.match_detail(Source.FLASHSCORE)
    with pytest.raises(DuplicateAdapterError):
        register_default_adapters(registry)
    assert registry.fixtures(Source.FLASHSCORE) is fixtures
    assert registry.match_detail(Source.FLASHSCORE) is events


def test_a_second_events_adapter_is_the_duplicate_error_for_match_detail() -> None:
    registry = built_registry()
    events = registry.match_detail(Source.FLASHSCORE)
    other = FlashscoreEventsAdapter(registry.fetcher(Source.FLASHSCORE))
    with pytest.raises(DuplicateAdapterError) as caught:
        registry.register(other, [Capability.MATCH_DETAIL])
    assert caught.value.source is Source.FLASHSCORE
    assert caught.value.capabilities == (Capability.MATCH_DETAIL,)
    assert registry.match_detail(Source.FLASHSCORE) is events


def test_the_events_adapter_cannot_be_registered_for_fixtures() -> None:
    registry = AdapterRegistry.from_settings(load_settings({}), inners())
    events = FlashscoreEventsAdapter(registry.fetcher(Source.FLASHSCORE))
    with pytest.raises(RegistryError, match="does not provide"):
        registry.register(events, [Capability.FIXTURES])
    assert registry.capabilities(Source.FLASHSCORE) == frozenset()


def test_from_settings_alone_still_registers_nothing() -> None:
    registry = AdapterRegistry.from_settings(load_settings({}), inners())
    assert all(registry.capabilities(source) == frozenset() for source in Source)


def test_building_the_registry_fetches_nothing() -> None:
    all_inners = inners()
    build_registry(load_settings({}), all_inners)
    assert all(inner.calls == 0 for inner in all_inners.values())


def test_the_real_samples_are_unchanged_by_these_tests() -> None:
    if not SAMPLES.is_dir():
        pytest.skip("no real samples in tests/fixtures/flashscore: nothing to compare")

    def snapshot() -> dict[str, str]:
        return {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(SAMPLES.iterdir())
            if path.is_file()
        }

    before = snapshot()
    built_registry()
    assert snapshot() == before
