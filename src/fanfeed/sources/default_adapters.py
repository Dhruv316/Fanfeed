"""The adapters the service registers at start-up (A07c part 2).

`AdapterRegistry.from_settings` (A06b) builds the fetchers and registers nothing, and its tests
rely on that. This module adds the one place that says WHICH adapters are registered:

- `register_default_adapters(registry)` registers each adapter with the fetcher the registry
  already holds for its source (one `ResilientFetcher` per source, made by the existing factory).
  Today that is the Flashscore fixtures adapter (fixtures capability only), the Flashscore
  events adapter (match detail capability only) and, since A10b step 2, the Flashscore live state
  adapter (live state capability only), all on the same Flashscore fetcher, and the
  Rubiscore ratings adapter (ratings capability only, A15b step 2) on the Rubiscore fetcher.
  Since A13e it also registers the Flashscore lineups adapter (lineups capability only) on the
  same Flashscore fetcher, the primary lineups source (365Scores is the fallback).
  Since A17d step 3 it also registers the four 365Scores adapters (fixtures, live state, match
  detail and lineups, each for its own capability only) on the 365Scores fetcher. 365Scores has
  no ratings, so it is not registered for ratings.
- `build_registry(settings, inner_fetchers)` is `from_settings` followed by that registration.

Rules:
- Registering twice on the same registry is the registry's own `DuplicateAdapterError`.
  Building twice gives two separate registries, each with the adapter once.
- No network access, no clock, no environment variable, no secret: building only creates objects.
- Flashscore has no ratings adapter, so it gets none here (ratings are Rubiscore's).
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
from fanfeed.sources.flashscore.lineups_adapter import FlashscoreLineupsAdapter
from fanfeed.sources.flashscore.live_state_adapter import FlashscoreLiveStateAdapter
from fanfeed.sources.parsing import Capability
from fanfeed.sources.registry import AdapterRegistry
from fanfeed.sources.rubiscore.ratings_adapter import RubiscoreRatingsAdapter
from fanfeed.sources.scores365.events_adapter import Scores365EventsAdapter
from fanfeed.sources.scores365.fixtures_adapter import Scores365FixturesAdapter
from fanfeed.sources.scores365.lineups_adapter import Scores365LineupsAdapter
from fanfeed.sources.scores365.live_state_adapter import Scores365LiveStateAdapter

if TYPE_CHECKING:
    from fanfeed.config.settings import Settings


def register_default_adapters(registry: AdapterRegistry) -> None:
    """Register the four Flashscore adapters (fixtures, events, live state, lineups), the
    Rubiscore ratings adapter and the four 365Scores adapters, each for its own capability only.

    The registry must have been built with fetchers (`from_settings`): each adapter gets the
    registry's own `ResilientFetcher` for its source, so no second fetcher is created.
    """
    adapter = FlashscoreFixturesAdapter(registry.fetcher(Source.FLASHSCORE))
    registry.register(adapter, [Capability.FIXTURES])
    events = FlashscoreEventsAdapter(registry.fetcher(Source.FLASHSCORE))
    registry.register(events, [Capability.MATCH_DETAIL])
    live_state = FlashscoreLiveStateAdapter(registry.fetcher(Source.FLASHSCORE))
    registry.register(live_state, [Capability.LIVE_STATE])
    lineups = FlashscoreLineupsAdapter(registry.fetcher(Source.FLASHSCORE))
    registry.register(lineups, [Capability.LINEUPS])
    ratings = RubiscoreRatingsAdapter(registry.fetcher(Source.RUBISCORE))
    registry.register(ratings, [Capability.RATINGS])
    scores365_fetcher = registry.fetcher(Source.SCORES365)
    registry.register(Scores365FixturesAdapter(scores365_fetcher), [Capability.FIXTURES])
    registry.register(Scores365LiveStateAdapter(scores365_fetcher), [Capability.LIVE_STATE])
    registry.register(Scores365EventsAdapter(scores365_fetcher), [Capability.MATCH_DETAIL])
    registry.register(Scores365LineupsAdapter(scores365_fetcher), [Capability.LINEUPS])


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
