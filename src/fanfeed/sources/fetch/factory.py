"""Build the three `ResilientFetcher`s, one per source (A06a-2 part 2).

`build_resilient_fetchers` takes the settings and ONE inner fetcher per source (the real
`CurlFetcher` later, a replay fetcher in tests) and returns one `ResilientFetcher` per source.
All three share ONE `RateLimiter` built from the settings; each has its own breaker and health,
built from its own source's settings. Nothing is started and nothing is wired into the service
or the scheduler (that is A09). The caller closes each fetcher; closing closes its inner fetcher.
"""

import random
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import TYPE_CHECKING

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.clock import Clock
from fanfeed.sources.fetch.policy import source_policies_from_settings
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.fetch.rate_limiter import RateLimiter
from fanfeed.sources.fetch.resilient import ResilientFetcher, _utc_now

if TYPE_CHECKING:
    from fanfeed.config.settings import Settings


def build_resilient_fetchers(
    settings: "Settings",
    inner_fetchers: Mapping[Source, Fetcher],
    *,
    clock: Clock | None = None,
    random_source: Callable[[], float] = random.random,
    utc_now: Callable[[], datetime] = _utc_now,
) -> dict[Source, ResilientFetcher]:
    """One `ResilientFetcher` per source. `inner_fetchers` needs exactly one per source."""
    missing = [source.value for source in Source if source not in inner_fetchers]
    unknown = [str(key) for key in inner_fetchers if key not in set(Source)]
    if missing or unknown:
        raise ValueError(
            "needs exactly one inner fetcher per source"
            + (f"; missing: {', '.join(missing)}" if missing else "")
            + (f"; unknown: {', '.join(unknown)}" if unknown else "")
        )
    policies = source_policies_from_settings(settings)
    limiter = RateLimiter({source: policy.rate_limit for source, policy in policies.items()}, clock)
    return {
        source: ResilientFetcher(
            source,
            inner_fetchers[source],
            policies[source],
            limiter=limiter,
            clock=clock,
            random_source=random_source,
            utc_now=utc_now,
        )
        for source in Source
    }
