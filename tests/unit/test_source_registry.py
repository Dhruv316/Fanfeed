"""The source registry (A06b-2a). Made-up adapters and made-up sample files only; no real adapter
exists yet and nothing touches the network."""

import copy
import pickle
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from fanfeed.config.settings import load_settings
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import FanFeedError
from fanfeed.sources.capabilities import (
    FixturesProvider,
    LiveStateProvider,
    RatingsProvider,
    SourceAdapter,
)
from fanfeed.sources.fetch.models import Expect, FetchRequest, RawResponse
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.fetch.resilient import ResilientFetcher
from fanfeed.sources.parsing import Capability, ParseResult
from fanfeed.sources.records import FixtureRecord, LiveStateRecord, PlayerRatingRecord, SourceRecord
from fanfeed.sources.registry import (
    CAPABILITY_PROTOCOLS,
    AdapterNotRegisteredError,
    AdapterRegistry,
    DuplicateAdapterError,
    RegistryError,
)
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


def empty_result[R: SourceRecord](source: Source) -> ParseResult[R]:
    return ParseResult(source=source, fetched_at=NOW, body_sha256="0" * 64, records=())


# ---- made-up adapters ---------------------------------------------------------------------------


class MadeUpAdapter:
    """Has only a `source`: it provides no capability."""

    def __init__(self, source: Source) -> None:
        self._source = source

    @property
    def source(self) -> Source:
        return self._source


class FixturesOnly(MadeUpAdapter):
    async def fetch_fixtures(self) -> ParseResult[FixtureRecord]:
        return empty_result(self.source)


class LiveOnly(MadeUpAdapter):
    async def fetch_live_state(self) -> ParseResult[LiveStateRecord]:
        return empty_result(self.source)


class RatingsOnly(MadeUpAdapter):
    async def fetch_ratings(self, match: Any) -> ParseResult[PlayerRatingRecord]:
        return empty_result(self.source)


class FixturesAndLive(FixturesOnly):
    async def fetch_live_state(self) -> ParseResult[LiveStateRecord]:
        return empty_result(self.source)


class WrongSource:
    """Its `source` is a plain string, not a `Source`."""

    source = "flashscore"

    async def fetch_fixtures(self) -> ParseResult[FixtureRecord]:
        return empty_result(Source.FLASHSCORE)


def adapter_as_source(adapter: object) -> SourceAdapter:
    """Hand a made-up object over as an adapter (the registry checks it at run time)."""
    assert isinstance(adapter, SourceAdapter)
    return adapter


# ---- registering and looking up -----------------------------------------------------------------


def test_a_new_registry_has_nothing_registered() -> None:
    registry = AdapterRegistry()
    for source in Source:
        assert registry.capabilities(source) == frozenset()
        for capability in Capability:
            assert not registry.has(source, capability)
    for capability in Capability:
        assert registry.sources_with(capability) == ()


def test_every_capability_has_a_protocol() -> None:
    assert set(CAPABILITY_PROTOCOLS) == set(Capability)
    assert CAPABILITY_PROTOCOLS[Capability.FIXTURES] is FixturesProvider


def test_an_adapter_is_registered_for_every_capability_it_provides() -> None:
    registry = AdapterRegistry()
    adapter = FixturesAndLive(Source.FLASHSCORE)
    registry.register(adapter)
    assert registry.capabilities(Source.FLASHSCORE) == {Capability.FIXTURES, Capability.LIVE_STATE}
    assert registry.has(Source.FLASHSCORE, Capability.LIVE_STATE)
    assert registry.adapter(Source.FLASHSCORE, Capability.FIXTURES) is adapter
    assert registry.adapter(Source.FLASHSCORE, Capability.LIVE_STATE) is adapter
    assert registry.fixtures(Source.FLASHSCORE) is adapter
    assert registry.live_state(Source.FLASHSCORE) is adapter
    # nothing leaks to the other sources or capabilities
    assert registry.capabilities(Source.RUBISCORE) == frozenset()
    assert not registry.has(Source.FLASHSCORE, Capability.RATINGS)


def test_a_source_can_have_only_some_capabilities_from_several_adapters() -> None:
    registry = AdapterRegistry()
    fixtures, live, ratings = (
        FixturesOnly(Source.FLASHSCORE),
        LiveOnly(Source.FLASHSCORE),
        RatingsOnly(Source.RUBISCORE),
    )
    registry.register(fixtures)
    registry.register(live)
    registry.register(ratings)
    assert registry.capabilities(Source.FLASHSCORE) == {Capability.FIXTURES, Capability.LIVE_STATE}
    assert registry.fixtures(Source.FLASHSCORE) is fixtures
    assert registry.live_state(Source.FLASHSCORE) is live
    assert registry.ratings(Source.RUBISCORE) is ratings
    assert registry.capabilities(Source.RUBISCORE) == {Capability.RATINGS}
    assert registry.capabilities(Source.SCORES365) == frozenset()


def test_the_same_capability_for_different_sources_is_fine() -> None:
    registry = AdapterRegistry()
    for source in Source:
        registry.register(FixturesOnly(source))
    assert registry.sources_with(Capability.FIXTURES) == tuple(Source)  # in Source order


def test_sources_with_follows_the_source_order_not_the_registration_order() -> None:
    registry = AdapterRegistry()
    registry.register(FixturesOnly(Source.SCORES365))
    registry.register(FixturesOnly(Source.FLASHSCORE))
    assert registry.sources_with(Capability.FIXTURES) == (Source.FLASHSCORE, Source.SCORES365)


def test_only_the_asked_capabilities_are_registered() -> None:
    registry = AdapterRegistry()
    adapter = FixturesAndLive(Source.FLASHSCORE)
    registry.register(adapter, [Capability.LIVE_STATE])
    assert registry.capabilities(Source.FLASHSCORE) == {Capability.LIVE_STATE}
    # the other capability is still free for another adapter
    other = FixturesOnly(Source.FLASHSCORE)
    registry.register(other)
    assert registry.fixtures(Source.FLASHSCORE) is other
    assert registry.live_state(Source.FLASHSCORE) is adapter


def test_a_capability_the_adapter_does_not_have_is_refused_and_nothing_is_registered() -> None:
    registry = AdapterRegistry()
    adapter = FixturesOnly(Source.FLASHSCORE)
    with pytest.raises(RegistryError, match="does not provide ratings"):
        registry.register(adapter, [Capability.FIXTURES, Capability.RATINGS])
    assert registry.capabilities(Source.FLASHSCORE) == frozenset()


def test_an_adapter_with_no_capability_is_refused() -> None:
    registry = AdapterRegistry()
    with pytest.raises(RegistryError, match="none of the capabilities"):
        registry.register(adapter_as_source(MadeUpAdapter(Source.FLASHSCORE)))
    with pytest.raises(RegistryError, match="no capability was given"):
        registry.register(FixturesOnly(Source.FLASHSCORE), [])
    assert registry.capabilities(Source.FLASHSCORE) == frozenset()


def test_a_capability_that_does_not_exist_is_refused() -> None:
    registry = AdapterRegistry()
    bogus: Any = "standings"
    with pytest.raises(RegistryError, match="must be a Capability"):
        registry.register(FixturesOnly(Source.FLASHSCORE), [bogus])
    assert registry.capabilities(Source.FLASHSCORE) == frozenset()


def test_an_adapter_whose_source_is_not_a_source_is_refused() -> None:
    registry = AdapterRegistry()
    with pytest.raises(RegistryError, match="must be a Source"):
        registry.register(adapter_as_source(WrongSource()))


def test_two_adapters_for_the_same_source_and_capability_is_an_error() -> None:
    registry = AdapterRegistry()
    first = FixturesOnly(Source.FLASHSCORE)
    registry.register(first)
    with pytest.raises(DuplicateAdapterError) as caught:
        registry.register(FixturesOnly(Source.FLASHSCORE))
    assert caught.value.source is Source.FLASHSCORE
    assert caught.value.capabilities == (Capability.FIXTURES,)
    assert str(caught.value) == "flashscore: an adapter is already registered for fixtures"
    assert isinstance(caught.value, RegistryError) and isinstance(caught.value, FanFeedError)
    assert registry.fixtures(Source.FLASHSCORE) is first  # the first one stays


def test_the_same_adapter_registered_twice_is_a_duplicate_too() -> None:
    registry = AdapterRegistry()
    adapter = FixturesOnly(Source.FLASHSCORE)
    registry.register(adapter)
    with pytest.raises(DuplicateAdapterError):
        registry.register(adapter)


def test_a_duplicate_registers_nothing_of_that_call() -> None:
    registry = AdapterRegistry()
    live = LiveOnly(Source.FLASHSCORE)
    registry.register(live)
    with pytest.raises(DuplicateAdapterError) as caught:
        registry.register(FixturesAndLive(Source.FLASHSCORE))  # fixtures is free, live is taken
    assert caught.value.capabilities == (Capability.LIVE_STATE,)
    assert registry.capabilities(Source.FLASHSCORE) == {Capability.LIVE_STATE}  # no fixtures
    assert registry.live_state(Source.FLASHSCORE) is live


def test_the_duplicate_error_lists_every_taken_capability_and_can_be_copied() -> None:
    registry = AdapterRegistry()
    registry.register(FixturesAndLive(Source.RUBISCORE))
    with pytest.raises(DuplicateAdapterError) as caught:
        registry.register(FixturesAndLive(Source.RUBISCORE))
    assert caught.value.capabilities == (Capability.FIXTURES, Capability.LIVE_STATE)
    assert str(caught.value).endswith("fixtures, live_state")
    for copied in (copy.copy(caught.value), pickle.loads(pickle.dumps(caught.value))):
        assert isinstance(copied, DuplicateAdapterError)
        assert (copied.source, copied.capabilities) == (Source.RUBISCORE, caught.value.capabilities)


def test_looking_up_what_is_not_registered_is_an_error_never_none() -> None:
    registry = AdapterRegistry()
    registry.register(FixturesOnly(Source.FLASHSCORE))
    with pytest.raises(AdapterNotRegisteredError) as caught:
        registry.adapter(Source.FLASHSCORE, Capability.RATINGS)
    assert (caught.value.source, caught.value.capability) == (Source.FLASHSCORE, Capability.RATINGS)
    assert str(caught.value) == "flashscore: no adapter is registered for ratings"
    with pytest.raises(AdapterNotRegisteredError):
        registry.fixtures(Source.RUBISCORE)
    with pytest.raises(AdapterNotRegisteredError):
        registry.live_state(Source.FLASHSCORE)
    with pytest.raises(AdapterNotRegisteredError):
        registry.match_detail(Source.FLASHSCORE)
    with pytest.raises(AdapterNotRegisteredError):
        registry.lineups(Source.FLASHSCORE)
    with pytest.raises(AdapterNotRegisteredError):
        registry.ratings(Source.FLASHSCORE)


def test_a_registered_adapter_really_has_the_protocol_it_is_registered_for() -> None:
    registry = AdapterRegistry()
    registry.register(RatingsOnly(Source.RUBISCORE))
    assert isinstance(registry.ratings(Source.RUBISCORE), RatingsProvider)
    registry.register(LiveOnly(Source.RUBISCORE))
    assert isinstance(registry.live_state(Source.RUBISCORE), LiveStateProvider)


# ---- built from the settings --------------------------------------------------------------------


def write_samples(fixtures: Path) -> None:
    """One made-up JSON sample and one made-up HTML sample per source."""
    for source in Source:
        folder = fixtures / source.value
        folder.mkdir(parents=True)
        (folder / "fixtures_na_20261130-100000.json").write_bytes(b'{"made": "up"}')
        (folder / "live_list_na_20261130-100000.html").write_bytes(
            b"<!DOCTYPE html><html><body>made up</body></html>"
        )


def replay_fetchers(fixtures: Path) -> dict[Source, ReplayFetcher]:
    write_samples(fixtures)
    return {
        source: ReplayFetcher(
            fixtures,
            source,
            ReplaySelection(what="fixtures"),
            routes={"https://example.invalid/page": ReplaySelection(what="live_list")},
        )
        for source in Source
    }


def test_a_registry_built_from_settings_has_one_resilient_fetcher_per_source(
    tmp_path: Path,
) -> None:
    registry = AdapterRegistry.from_settings(load_settings({}), replay_fetchers(tmp_path))
    assert set(registry.fetchers) == set(Source) and len(registry.fetchers) == 3
    for source in Source:
        fetcher = registry.fetcher(source)
        assert isinstance(fetcher, ResilientFetcher) and fetcher.source is source
        assert fetcher.snapshot().breaker_state == "closed"
    assert len({id(f) for f in registry.fetchers.values()}) == 3
    # no adapter is registered by building it
    assert all(registry.capabilities(source) == frozenset() for source in Source)


def test_the_fetchers_view_cannot_be_changed(tmp_path: Path) -> None:
    registry = AdapterRegistry.from_settings(load_settings({}), replay_fetchers(tmp_path))
    view: Any = registry.fetchers
    with pytest.raises(TypeError):
        view[Source.FLASHSCORE] = None
    assert set(registry.fetchers) == set(Source)


def test_a_registry_built_from_settings_accepts_adapters(tmp_path: Path) -> None:
    registry = AdapterRegistry.from_settings(load_settings({}), replay_fetchers(tmp_path))
    registry.register(FixturesOnly(Source.FLASHSCORE))
    with pytest.raises(DuplicateAdapterError):
        registry.register(FixturesOnly(Source.FLASHSCORE))
    assert registry.sources_with(Capability.FIXTURES) == (Source.FLASHSCORE,)


async def test_a_fetch_through_the_registry_serves_the_saved_sample(tmp_path: Path) -> None:
    registry = AdapterRegistry.from_settings(load_settings({}), replay_fetchers(tmp_path))
    # One request per source (the limiter spaces requests of ONE source, so a second one would
    # really wait). The block detection of the fetcher accepts both the JSON and the HTML answer.
    asked: list[tuple[Source, str, Expect]] = [
        (Source.FLASHSCORE, "https://example.invalid/data", "json"),
        (Source.RUBISCORE, "https://example.invalid/page", "html"),
        (Source.SCORES365, "https://example.invalid/data", "json"),
    ]
    for source, url, expect in asked:
        answer = await registry.fetcher(source).fetch(
            FetchRequest(source=source, url=url, expect=expect)
        )
        assert answer.source is source
        if expect == "json":
            assert answer.body == b'{"made": "up"}'
        else:
            assert answer.body.startswith(b"<!DOCTYPE html>")
        assert registry.fetcher(source).snapshot().breaker_state == "closed"
    await registry.aclose()


def test_a_missing_or_unknown_inner_fetcher_is_refused(tmp_path: Path) -> None:
    inners = replay_fetchers(tmp_path)
    del inners[Source.RUBISCORE]
    with pytest.raises(ValueError, match="missing: rubiscore"):
        AdapterRegistry.from_settings(load_settings({}), inners)


def test_a_registry_without_fetchers_says_so() -> None:
    registry = AdapterRegistry()
    assert dict(registry.fetchers) == {}
    with pytest.raises(RegistryError, match="no fetchers"):
        registry.fetcher(Source.FLASHSCORE)


def test_fetchers_are_given_for_every_source_or_for_none(tmp_path: Path) -> None:
    built = AdapterRegistry.from_settings(load_settings({}), replay_fetchers(tmp_path)).fetchers
    partial = {Source.FLASHSCORE: built[Source.FLASHSCORE]}
    with pytest.raises(RegistryError, match="every source, or for none"):
        AdapterRegistry(partial)
    assert dict(AdapterRegistry(None).fetchers) == {}
    assert dict(AdapterRegistry({}).fetchers) == {}


class RecordingInner:
    """A made-up inner fetcher that only records that it was closed."""

    def __init__(self, fail_on_close: bool = False) -> None:
        self.closed = 0
        self._fail = fail_on_close

    async def fetch(self, request: FetchRequest) -> RawResponse:
        raise AssertionError("not used")

    async def aclose(self) -> None:
        self.closed += 1
        if self._fail:
            raise RuntimeError("made-up close failure")


async def test_closing_the_registry_closes_every_inner_fetcher() -> None:
    inners = {source: RecordingInner() for source in Source}
    typed: dict[Source, Fetcher] = dict(inners)
    registry = AdapterRegistry.from_settings(load_settings({}), typed)
    await registry.aclose()
    assert [inners[source].closed for source in Source] == [1, 1, 1]


async def test_every_fetcher_is_closed_even_when_one_fails_and_the_first_error_is_raised() -> None:
    inners = {
        Source.FLASHSCORE: RecordingInner(),
        Source.RUBISCORE: RecordingInner(fail_on_close=True),
        Source.SCORES365: RecordingInner(),
    }
    typed: dict[Source, Fetcher] = dict(inners)
    registry = AdapterRegistry.from_settings(load_settings({}), typed)
    with pytest.raises(RuntimeError, match="made-up close failure"):
        await registry.aclose()
    assert [inners[source].closed for source in Source] == [1, 1, 1]


async def test_closing_a_registry_without_fetchers_does_nothing() -> None:
    await AdapterRegistry().aclose()
