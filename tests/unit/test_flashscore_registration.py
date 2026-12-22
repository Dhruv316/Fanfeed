"""Registration of the Flashscore fixtures adapter in the registry (A07c part 2). Offline.

Fakes are MADE UP. The inner fetchers fail the test if they are ever asked to fetch, and a socket
guard blocks any real connection. The real samples (tests/fixtures/flashscore) are only read, as
the body of a made-up inner fetcher; a test that needs one skips with a reason when it is absent.
"""

import hashlib
import socket
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from fanfeed.config.settings import load_settings
from fanfeed.domain.enums import Source
from fanfeed.sources import default_adapters
from fanfeed.sources.capabilities import FixturesProvider
from fanfeed.sources.default_adapters import build_registry, register_default_adapters
from fanfeed.sources.fetch import factory
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.fetch.resilient import ResilientFetcher
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.config import PREMIER_LEAGUE_KEY
from fanfeed.sources.parsing import Capability
from fanfeed.sources.registry import AdapterRegistry, DuplicateAdapterError, RegistryError

SAMPLES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "flashscore"
PAGE = SAMPLES / "fixtures_na_20261129-091451.html"
# MADE UP: near the 2026/27 kickoffs, so the parser raises no far-kickoff warning.
FETCHED_AT = datetime(2026, 12, 1, 8, 0, 0, tzinfo=UTC)
# A13c step 2: the fixtures adapter and the events adapter. A13e: and the lineups adapter.
FLASHSCORE_CAPABILITIES = {
    Capability.FIXTURES,
    Capability.LIVE_STATE,
    Capability.MATCH_DETAIL,
    Capability.LINEUPS,
}


class ForbiddenInner:
    """MADE UP inner fetcher. Fails the test when asked to fetch, and counts the attempts."""

    def __init__(self) -> None:
        self.calls = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        raise AssertionError("the registry build reached for the network through a fetcher")

    async def aclose(self) -> None:
        return None


class BodyInner:
    """MADE UP inner fetcher. Answers every request with one fixed body (status 200)."""

    def __init__(self, body: bytes) -> None:
        self.body = body
        self.requests: list[FetchRequest] = []

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.requests.append(request)
        return RawResponse(
            source=request.source,
            url=request.url,
            status=200,
            headers={},
            body=self.body,
            fetched_at=FETCHED_AT,
            elapsed_ms=1,
        )

    async def aclose(self) -> None:
        return None


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any socket connection to the outside world fails at once (loopback is let through)."""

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


def forbidden_inners() -> dict[Source, ForbiddenInner]:
    return {source: ForbiddenInner() for source in Source}


def built_registry() -> AdapterRegistry:
    return build_registry(load_settings({}), forbidden_inners())


# ---- what the build registers -------------------------------------------------------------------


def test_the_build_registers_the_flashscore_fixtures_adapter() -> None:
    registry = built_registry()
    assert registry.has(Source.FLASHSCORE, Capability.FIXTURES)
    adapter = registry.fixtures(Source.FLASHSCORE)
    assert isinstance(adapter, FlashscoreFixturesAdapter)
    assert isinstance(adapter, FixturesProvider)
    assert adapter.source is Source.FLASHSCORE
    # A17d step 3: 365Scores is the second fixtures source.
    assert registry.sources_with(Capability.FIXTURES) == (Source.FLASHSCORE, Source.SCORES365)


def test_the_fixtures_adapter_is_registered_for_the_fixtures_capability_only() -> None:
    registry = built_registry()
    assert registry.capabilities(Source.FLASHSCORE) == FLASHSCORE_CAPABILITIES
    fixtures = registry.adapter(Source.FLASHSCORE, Capability.FIXTURES)
    # A13c step 2: match detail belongs to the events adapter, never to the fixtures adapter.
    assert registry.adapter(Source.FLASHSCORE, Capability.MATCH_DETAIL) is not fixtures
    # A10b step 2: live state belongs to the live state adapter, never to the fixtures adapter.
    assert registry.adapter(Source.FLASHSCORE, Capability.LIVE_STATE) is not fixtures
    assert registry.sources_with(Capability.LIVE_STATE) == (Source.FLASHSCORE, Source.SCORES365)
    # A13e: lineups belong to the lineups adapter, and Flashscore is the first of two sources.
    assert registry.adapter(Source.FLASHSCORE, Capability.LINEUPS) is not fixtures
    assert registry.sources_with(Capability.LINEUPS) == (Source.FLASHSCORE, Source.SCORES365)
    # A15b step 2: ratings belong to the Rubiscore adapter only, never to Flashscore.
    assert not registry.has(Source.FLASHSCORE, Capability.RATINGS)
    assert registry.sources_with(Capability.RATINGS) == (Source.RUBISCORE,)


def test_no_other_source_and_no_other_entry_is_registered() -> None:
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


def test_from_settings_alone_still_registers_nothing() -> None:
    registry = AdapterRegistry.from_settings(load_settings({}), forbidden_inners())
    assert all(registry.capabilities(source) == frozenset() for source in Source)


# ---- twice --------------------------------------------------------------------------------------


def test_building_twice_gives_two_registries_with_the_adapter_once_each() -> None:
    first, second = built_registry(), built_registry()
    assert first is not second
    for registry in (first, second):
        assert registry.capabilities(Source.FLASHSCORE) == FLASHSCORE_CAPABILITIES
    assert first.fixtures(Source.FLASHSCORE) is not second.fixtures(Source.FLASHSCORE)


def test_registering_the_defaults_again_on_one_registry_is_the_typed_error() -> None:
    registry = built_registry()
    original = registry.fixtures(Source.FLASHSCORE)
    with pytest.raises(DuplicateAdapterError) as caught:
        register_default_adapters(registry)
    assert caught.value.source is Source.FLASHSCORE
    # The fixtures adapter is registered first; the registry stops at the first duplicate.
    assert caught.value.capabilities == (Capability.FIXTURES,)
    assert registry.fixtures(Source.FLASHSCORE) is original
    assert registry.capabilities(Source.FLASHSCORE) == FLASHSCORE_CAPABILITIES


def test_an_explicit_second_registration_raises_the_typed_error() -> None:
    registry = built_registry()
    original = registry.fixtures(Source.FLASHSCORE)
    other = FlashscoreFixturesAdapter(registry.fetcher(Source.FLASHSCORE))
    with pytest.raises(DuplicateAdapterError):
        registry.register(other, [Capability.FIXTURES])
    with pytest.raises(DuplicateAdapterError):
        registry.register(other)
    assert registry.fixtures(Source.FLASHSCORE) is original


def test_the_defaults_need_a_registry_with_fetchers() -> None:
    with pytest.raises(RegistryError, match="no fetchers"):
        register_default_adapters(AdapterRegistry())
    assert AdapterRegistry().capabilities(Source.FLASHSCORE) == frozenset()


# ---- one ResilientFetcher per source ---------------------------------------------------------


def test_exactly_one_resilient_fetcher_is_created_for_flashscore(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created: list[ResilientFetcher] = []

    class CountingFetcher(ResilientFetcher):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            created.append(self)

    monkeypatch.setattr(factory, "ResilientFetcher", CountingFetcher)
    registry = built_registry()
    assert [fetcher.source for fetcher in created].count(Source.FLASHSCORE) == 1
    assert len(created) == 3
    flashscore = registry.fetcher(Source.FLASHSCORE)
    assert flashscore in created
    # the registered adapter works through that one fetcher (its private attribute, read once)
    adapter = registry.fixtures(Source.FLASHSCORE)
    assert isinstance(adapter, FlashscoreFixturesAdapter)
    assert adapter._fetcher is flashscore


def test_the_default_registration_creates_no_fetcher_of_its_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = AdapterRegistry.from_settings(load_settings({}), forbidden_inners())
    created: list[object] = []

    class Spy(ResilientFetcher):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            created.append(self)

    monkeypatch.setattr(factory, "ResilientFetcher", Spy)
    register_default_adapters(registry)
    assert created == []


# ---- the adapter from the registry works -----------------------------------------------------


async def test_the_registered_adapter_returns_what_a_directly_built_adapter_returns() -> None:
    if not PAGE.is_file():
        pytest.skip(f"real sample {PAGE.name} is not in tests/fixtures/flashscore")
    body = PAGE.read_bytes()
    inner = BodyInner(body)  # MADE UP: hands back the real page as the answer
    inners: dict[Source, Any] = {source: ForbiddenInner() for source in Source}
    inners[Source.FLASHSCORE] = inner
    registry = build_registry(load_settings({}), inners, utc_now=lambda: FETCHED_AT)
    registered = registry.fixtures(Source.FLASHSCORE)
    assert isinstance(registered, FlashscoreFixturesAdapter)
    from_registry = await registered.fetch_fixtures(PREMIER_LEAGUE_KEY)

    direct_inner = BodyInner(body)
    direct = await FlashscoreFixturesAdapter(direct_inner).fetch_fixtures(PREMIER_LEAGUE_KEY)

    assert len(inner.requests) == 1 and len(direct_inner.requests) == 1
    assert inner.requests[0].url == direct_inner.requests[0].url
    assert from_registry.source is direct.source
    assert from_registry.body_sha256 == direct.body_sha256
    assert from_registry.records == direct.records
    assert from_registry.skipped == direct.skipped
    assert from_registry.warnings == direct.warnings
    assert len(from_registry.records) > 0
    await registry.aclose()


# ---- no network, no secrets ---------------------------------------------------------------------


def test_building_the_registry_fetches_nothing() -> None:
    inners = forbidden_inners()
    registry = build_registry(load_settings({}), inners)
    assert all(inner.calls == 0 for inner in inners.values())
    assert registry.has(Source.FLASHSCORE, Capability.FIXTURES)


def test_the_new_module_reads_no_environment_clock_file_or_socket() -> None:
    text = Path(default_adapters.__file__).read_text(encoding="utf-8")
    code = text.split('"""', 2)[2]
    for forbidden in ("os.environ", "getenv", "open(", "socket", "curl_cffi", "cookie", "token"):
        assert forbidden not in code, forbidden


# ---- real samples -------------------------------------------------------------------------------


def test_the_real_samples_are_unchanged_by_these_tests(real_sample_guard: dict[str, str]) -> None:
    if not real_sample_guard:
        pytest.skip("no real samples in tests/fixtures/flashscore: nothing to compare")
    built_registry()
    present = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in SAMPLES.iterdir()
        if path.name in real_sample_guard
    }
    assert present == real_sample_guard
