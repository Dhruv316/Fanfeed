"""The source registry (A06b-2a): which adapter provides what for each source.

It holds two things:
- ADAPTERS: for each `Source`, the adapter that provides each `Capability` (fixtures, live state,
  match detail, lineups, ratings). A source has only the capabilities it has (365Scores has no
  assists, Rubiscore has only ratings), so most sources fill only some of the five places.
  Adapters are registered by later steps (A07 and after); this build has no real adapter.
- FETCHERS (optional): one `ResilientFetcher` per source, built from the settings by
  `AdapterRegistry.from_settings`. An adapter's builder takes `registry.fetcher(source)`.

RULES
- A capability of a source has at most ONE adapter. Registering a second adapter for the same
  source and capability is a `DuplicateAdapterError`, and then NOTHING of that call is registered.
- An adapter can only be registered for a capability it really has: `isinstance` against the
  capability protocol must hold (only the method name and the `source` are checked, as
  `capabilities.py` says), so a mistake shows at start-up and not at the first poll.
- Lookups of something that is not registered raise `AdapterNotRegisteredError`; the registry
  never returns None and never guesses a fallback source (the fallback decision is A12/A17).

The registry keeps its state in memory only. It is built once at start-up (A09) from code and
settings, so there is nothing to persist. Nothing here starts a task, opens a connection or reads
the environment.
"""

import random
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Self, cast

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import FanFeedError
from fanfeed.sources.capabilities import (
    FixturesProvider,
    LineupsProvider,
    LiveStateProvider,
    MatchDetailProvider,
    RatingsProvider,
    SourceAdapter,
)
from fanfeed.sources.fetch.clock import Clock
from fanfeed.sources.fetch.factory import build_resilient_fetchers
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.fetch.resilient import ResilientFetcher, _utc_now
from fanfeed.sources.parsing import Capability

if TYPE_CHECKING:
    from fanfeed.config.settings import Settings

# The protocol an adapter must satisfy to provide each capability.
CAPABILITY_PROTOCOLS: Final[Mapping[Capability, type]] = MappingProxyType(
    {
        Capability.FIXTURES: FixturesProvider,
        Capability.LIVE_STATE: LiveStateProvider,
        Capability.MATCH_DETAIL: MatchDetailProvider,
        Capability.LINEUPS: LineupsProvider,
        Capability.RATINGS: RatingsProvider,
    }
)


class RegistryError(FanFeedError):
    """A wrong use of the registry (a setup mistake, never a problem of a source)."""


class DuplicateAdapterError(RegistryError):
    """An adapter is already registered for this source and capability."""

    def __init__(self, source: Source, capabilities: tuple[Capability, ...]) -> None:
        super().__init__(source, capabilities)
        self.source = source
        self.capabilities = capabilities

    def __str__(self) -> str:
        names = ", ".join(capability.value for capability in self.capabilities)
        return f"{self.source.value}: an adapter is already registered for {names}"


class AdapterNotRegisteredError(RegistryError):
    """No adapter is registered for this source and capability."""

    def __init__(self, source: Source, capability: Capability) -> None:
        super().__init__(source, capability)
        self.source = source
        self.capability = capability

    def __str__(self) -> str:
        return f"{self.source.value}: no adapter is registered for {self.capability.value}"


def _provided_capabilities(
    adapter: SourceAdapter, requested: Iterable[Capability] | None
) -> tuple[Capability, ...]:
    """The capabilities to register, in `Capability` order, each checked against its protocol."""
    if requested is None:
        found = tuple(
            capability
            for capability in Capability
            if isinstance(adapter, CAPABILITY_PROTOCOLS[capability])
        )
        if not found:
            raise RegistryError("the adapter provides none of the capabilities")
        return found
    wanted = set(requested)
    if not wanted:
        raise RegistryError("no capability was given to register")
    chosen = tuple(capability for capability in Capability if capability in wanted)
    if len(chosen) != len(wanted):
        raise RegistryError("every capability must be a Capability")
    for capability in chosen:
        if not isinstance(adapter, CAPABILITY_PROTOCOLS[capability]):
            raise RegistryError(f"the adapter does not provide {capability.value}")
    return chosen


class AdapterRegistry:
    """Source -> capability -> adapter, plus optionally one `ResilientFetcher` per source."""

    def __init__(self, fetchers: Mapping[Source, ResilientFetcher] | None = None) -> None:
        given = dict(fetchers) if fetchers else {}
        if given and set(given) != set(Source):
            raise RegistryError("fetchers must be given for every source, or for none")
        self._fetchers: dict[Source, ResilientFetcher] = given
        self._adapters: dict[Source, dict[Capability, SourceAdapter]] = {
            source: {} for source in Source
        }

    @classmethod
    def from_settings(
        cls,
        settings: "Settings",
        inner_fetchers: Mapping[Source, Fetcher],
        *,
        clock: Clock | None = None,
        random_source: Callable[[], float] = random.random,
        utc_now: Callable[[], datetime] = _utc_now,
    ) -> Self:
        """A registry with one `ResilientFetcher` per source (see `build_resilient_fetchers`).

        `inner_fetchers` needs exactly one fetcher per source: the real one later, a
        `ReplayFetcher` in tests. No adapter is registered yet.
        """
        fetchers = build_resilient_fetchers(
            settings, inner_fetchers, clock=clock, random_source=random_source, utc_now=utc_now
        )
        return cls(fetchers)

    # ---- registering --------------------------------------------------------------------------

    def register(
        self, adapter: SourceAdapter, capabilities: Iterable[Capability] | None = None
    ) -> None:
        """Register `adapter` under its own `source`.

        With no `capabilities` it is registered for every capability it provides. With
        `capabilities` only for those (each must be provided). All or nothing: a duplicate raises
        `DuplicateAdapterError` and leaves the registry as it was.
        """
        source: object = adapter.source
        if not isinstance(source, Source):
            raise RegistryError("the adapter's source must be a Source")
        provided = _provided_capabilities(adapter, capabilities)
        taken = tuple(c for c in provided if c in self._adapters[source])
        if taken:
            raise DuplicateAdapterError(source, taken)
        for capability in provided:
            self._adapters[source][capability] = adapter

    # ---- looking up ---------------------------------------------------------------------------

    def capabilities(self, source: Source) -> frozenset[Capability]:
        """The capabilities registered for `source` (empty when none)."""
        return frozenset(self._adapters[source])

    def has(self, source: Source, capability: Capability) -> bool:
        return capability in self._adapters[source]

    def sources_with(self, capability: Capability) -> tuple[Source, ...]:
        """The sources that have `capability`, in `Source` order."""
        return tuple(source for source in Source if capability in self._adapters[source])

    def adapter(self, source: Source, capability: Capability) -> SourceAdapter:
        try:
            return self._adapters[source][capability]
        except KeyError:
            raise AdapterNotRegisteredError(source, capability) from None

    def fixtures(self, source: Source) -> FixturesProvider:
        return cast(FixturesProvider, self.adapter(source, Capability.FIXTURES))

    def live_state(self, source: Source) -> LiveStateProvider:
        return cast(LiveStateProvider, self.adapter(source, Capability.LIVE_STATE))

    def match_detail(self, source: Source) -> MatchDetailProvider:
        return cast(MatchDetailProvider, self.adapter(source, Capability.MATCH_DETAIL))

    def lineups(self, source: Source) -> LineupsProvider:
        return cast(LineupsProvider, self.adapter(source, Capability.LINEUPS))

    def ratings(self, source: Source) -> RatingsProvider:
        return cast(RatingsProvider, self.adapter(source, Capability.RATINGS))

    # ---- fetchers -----------------------------------------------------------------------------

    @property
    def fetchers(self) -> Mapping[Source, ResilientFetcher]:
        """A read-only view of the fetchers (empty when built without them)."""
        return MappingProxyType(self._fetchers)

    def fetcher(self, source: Source) -> ResilientFetcher:
        if not self._fetchers:
            raise RegistryError("this registry has no fetchers (build it with from_settings)")
        return self._fetchers[source]

    async def aclose(self) -> None:
        """Close every fetcher (each closes its inner one). All are tried, then the first error
        (if any) is raised."""
        errors: list[Exception] = []
        for fetcher in self._fetchers.values():
            try:
                await fetcher.aclose()
            except Exception as exc:  # every fetcher must get its turn to close
                errors.append(exc)
        if errors:
            raise errors[0]
