"""The adapters the service registers at start-up (A07c part 2).

`AdapterRegistry.from_settings` (A06b) builds the fetchers and registers nothing, and its tests
rely on that. This module adds the one place that says WHICH adapters are registered:

- `register_default_adapters(registry)` registers each adapter with the fetcher the registry
  already holds for its source (one `ResilientFetcher` per source, made by the existing factory).
  Today that is the Flashscore fixtures adapter (fixtures capability only) and the Flashscore
  events adapter (match detail capability only), both on the same Flashscore fetcher.
- `build_registry(settings, inner_fetchers)` is `from_settings` followed by that registration.

Rules:
- Registering twice on the same registry is the registry's own `DuplicateAdapterError`.
  Building twice gives two separate registries, each with the adapter once.
- No network access, no clock, no environment variable, no secret: building only creates objects.
- Live, detail, lineups, ratings and the other sources have no adapter yet and get none here.
"""

import random
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import TYPE_CHECKING

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.clock import Clock
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.fetch.resilient import _utc_now
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.events_adapter import FlashscoreEventsAdapter
from fanfeed.sources.parsing import Capability
from fanfeed.sources.registry import AdapterRegistry

if TYPE_CHECKING:
    from fanfeed.config.settings import Settings


def register_default_adapters(registry: AdapterRegistry) -> None:
    """Register the Flashscore fixtures and events adapters, each for its own capability only.

    The registry must have been built with fetchers (`from_settings`): the adapter gets the
    registry's own `ResilientFetcher` for Flashscore, so no second fetcher is created.
    """
    adapter = FlashscoreFixturesAdapter(registry.fetcher(Source.FLASHSCORE))
    registry.register(adapter, [Capability.FIXTURES])
    events = FlashscoreEventsAdapter(registry.fetcher(Source.FLASHSCORE))
    registry.register(events, [Capability.MATCH_DETAIL])


def build_registry(
    settings: "Settings",
    inner_fetchers: Mapping[Source, Fetcher],
    *,
    clock: Clock | None = None,
    random_source: Callable[[], float] = random.random,
    utc_now: Callable[[], datetime] = _utc_now,
) -> AdapterRegistry:
    """A registry with one `ResilientFetcher` per source and the default adapters registered."""
    registry = AdapterRegistry.from_settings(
        settings, inner_fetchers, clock=clock, random_source=random_source, utc_now=utc_now
    )
    register_default_adapters(registry)
    return registry
