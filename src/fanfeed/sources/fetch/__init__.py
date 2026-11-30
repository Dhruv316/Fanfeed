"""The shared fetch client (A06): one place that gets bytes from a source over HTTP.

Adapters (A07 and later) use a `Fetcher`. They never talk to curl_cffi themselves.
Rate limit and retry (A06a-1) are in `rate_limiter.py` and `retry.py`. Block detection, cool-down
and the health snapshot (A06a-2) come next. The adapter contract is A06b.
"""

from fanfeed.sources.fetch.clock import Clock, SystemClock, TimeLimitReached, run_within
from fanfeed.sources.fetch.config import FetchConfig
from fanfeed.sources.fetch.curl_fetcher import CurlFetcher
from fanfeed.sources.fetch.impersonation import (
    ImpersonationError,
    installed_impersonation_names,
    pick_impersonation_target,
)
from fanfeed.sources.fetch.models import ALLOWED_RESPONSE_HEADERS, FetchRequest, RawResponse
from fanfeed.sources.fetch.policy import (
    SourcePolicy,
    source_policies_from_settings,
    source_policy_from_settings,
)
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.fetch.rate_limiter import RateLimiter, RateLimitPolicy
from fanfeed.sources.fetch.request_headers import ForbiddenHeaderError, clean_request_headers
from fanfeed.sources.fetch.retry import (
    AttemptGate,
    RetryingFetcher,
    RetryPolicy,
    backoff_ceiling,
    backoff_delay,
    retry_reason,
)

__all__ = [
    "ALLOWED_RESPONSE_HEADERS",
    "AttemptGate",
    "Clock",
    "CurlFetcher",
    "FetchConfig",
    "FetchRequest",
    "Fetcher",
    "ForbiddenHeaderError",
    "ImpersonationError",
    "RateLimitPolicy",
    "RateLimiter",
    "RawResponse",
    "RetryPolicy",
    "RetryingFetcher",
    "SourcePolicy",
    "SystemClock",
    "TimeLimitReached",
    "backoff_ceiling",
    "backoff_delay",
    "clean_request_headers",
    "installed_impersonation_names",
    "pick_impersonation_target",
    "retry_reason",
    "run_within",
    "source_policies_from_settings",
    "source_policy_from_settings",
]
