"""Registration of the Flashscore lineups adapter in the registry (A13e). Offline.

Fakes are MADE UP. The inner fetchers fail the test if they are ever asked to fetch, and a socket
guard blocks any real connection.
"""

import socket
from typing import Any

import pytest

from fanfeed.config.settings import load_settings
from fanfeed.domain.enums import Source
from fanfeed.sources.capabilities import LineupsProvider
from fanfeed.sources.default_adapters import build_registry, register_default_adapters
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.flashscore.lineups_adapter import FlashscoreLineupsAdapter
from fanfeed.sources.parsing import Capability
from fanfeed.sources.registry import AdapterRegistry, DuplicateAdapterError
from fanfeed.sources.scores365.lineups_adapter import Scores365LineupsAdapter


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


def test_the_normal_build_path_registers_the_lineups_adapter_for_lineups() -> None:
    registry = built_registry()
    assert registry.has(Source.FLASHSCORE, Capability.LINEUPS)
    adapter = registry.lineups(Source.FLASHSCORE)
    assert type(adapter) is FlashscoreLineupsAdapter
    assert isinstance(adapter, LineupsProvider)
    assert adapter.source is Source.FLASHSCORE


def test_the_adapter_uses_the_one_flashscore_fetcher_of_the_registry() -> None:
    registry = built_registry()
    adapter: Any = registry.lineups(Source.FLASHSCORE)
    assert adapter._fetcher is registry.fetcher(Source.FLASHSCORE)


def test_the_lineups_capability_has_two_sources_flashscore_first_365scores_second() -> None:
    """The registry has no primary or fallback role (open item for A19, docs/09). What the
    capability query answers is the `Source` order: Flashscore, then 365Scores. D-numbers of A13e
    record Flashscore as the primary and 365Scores as the fallback; each source's adapter is its
    own class, so the two cannot be mixed up."""
    registry = built_registry()
    assert registry.sources_with(Capability.LINEUPS) == (Source.FLASHSCORE, Source.SCORES365)
    assert type(registry.lineups(Source.FLASHSCORE)) is FlashscoreLineupsAdapter
    assert type(registry.lineups(Source.SCORES365)) is Scores365LineupsAdapter
    assert registry.lineups(Source.FLASHSCORE) is not registry.lineups(Source.SCORES365)


def test_the_lineups_adapter_is_registered_for_lineups_only() -> None:
    registry = built_registry()
    adapter = registry.lineups(Source.FLASHSCORE)
    for capability in Capability:
        if capability is not Capability.LINEUPS and registry.has(Source.FLASHSCORE, capability):
            assert registry.adapter(Source.FLASHSCORE, capability) is not adapter
    assert registry.capabilities(Source.FLASHSCORE) == {
        Capability.FIXTURES,
        Capability.LIVE_STATE,
        Capability.MATCH_DETAIL,
        Capability.LINEUPS,
    }


def test_building_twice_gives_two_registries_with_the_adapter_once_each() -> None:
    first, second = built_registry(), built_registry()
    for registry in (first, second):
        entries = [(s, c) for s in Source for c in Capability if registry.has(s, c)]
        assert entries.count((Source.FLASHSCORE, Capability.LINEUPS)) == 1
    assert first.lineups(Source.FLASHSCORE) is not second.lineups(Source.FLASHSCORE)


def test_registering_the_defaults_again_is_the_typed_duplicate_error() -> None:
    registry = built_registry()
    adapter = registry.lineups(Source.FLASHSCORE)
    with pytest.raises(DuplicateAdapterError):
        register_default_adapters(registry)
    with pytest.raises(DuplicateAdapterError):
        registry.register(FlashscoreLineupsAdapter(registry.fetcher(Source.FLASHSCORE)))
    assert registry.lineups(Source.FLASHSCORE) is adapter


def test_building_reaches_for_no_network() -> None:
    inner = inners()
    build_registry(load_settings({}), inner)
    assert all(fetcher.calls == 0 for fetcher in inner.values())
