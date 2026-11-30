"""Per-source resilience policy (A06a-1): rate limit and retry numbers, built from `Settings`.

The default numbers are PROPOSALS (docs/BUILD_LOG.md, build 14 prompt A06a-1). The owner decides
the final poll intervals at A09 and A12. The values are plain numbers, never secrets.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.rate_limiter import RateLimitPolicy
from fanfeed.sources.fetch.retry import RetryPolicy

if TYPE_CHECKING:
    from fanfeed.config.settings import Settings


@dataclass(frozen=True)
class SourcePolicy:
    """Everything the limiter and the retry layer need to know about one source."""

    rate_limit: RateLimitPolicy
    retry: RetryPolicy


def source_policy_from_settings(settings: "Settings", source: Source) -> SourcePolicy:
    """The policy of one source. Settings fields are named `<source>_<setting>`."""
    prefix = source.value
    return SourcePolicy(
        rate_limit=RateLimitPolicy(
            min_interval_seconds=float(getattr(settings, f"{prefix}_min_interval_seconds")),
            max_concurrent=int(getattr(settings, f"{prefix}_max_concurrent")),
        ),
        retry=RetryPolicy(
            max_attempts=int(getattr(settings, f"{prefix}_max_attempts")),
            backoff_base_seconds=float(getattr(settings, f"{prefix}_backoff_base_seconds")),
            backoff_cap_seconds=float(getattr(settings, f"{prefix}_backoff_cap_seconds")),
            deadline_seconds=float(getattr(settings, f"{prefix}_deadline_seconds")),
        ),
    )


def source_policies_from_settings(settings: "Settings") -> Mapping[Source, SourcePolicy]:
    """The policy of every source."""
    return {source: source_policy_from_settings(settings, source) for source in Source}
