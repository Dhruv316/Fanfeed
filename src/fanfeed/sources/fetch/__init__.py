"""The shared fetch client (A06): one place that gets bytes from a source over HTTP.

Adapters (A07 and later) use a `Fetcher`. They never talk to curl_cffi themselves.
Rate limit and retry (A06a-1) are in `rate_limiter.py` and `retry.py`. Block detection, the
cool-down breaker and the health snapshot (A06a-2 part 1) are in `block_detection.py`,
`circuit_breaker.py` and `health.py`. `resilient.py` (`ResilientFetcher`) puts them together for
one source and `factory.py` builds one per source (A06a-2 part 2). The adapter contract is A06b.
"""

from fanfeed.sources.fetch.block_detection import check_response
from fanfeed.sources.fetch.circuit_breaker import (
    BreakerState,
    BreakerStatus,
    CircuitBreaker,
    CoolDownPolicy,
    Permit,
)
from fanfeed.sources.fetch.clock import Clock, SystemClock, TimeLimitReached, run_within
from fanfeed.sources.fetch.config import FetchConfig
from fanfeed.sources.fetch.curl_fetcher import CurlFetcher
from fanfeed.sources.fetch.factory import build_resilient_fetchers
from fanfeed.sources.fetch.health import HealthSnapshot, SourceHealth
from fanfeed.sources.fetch.impersonation import (
    ImpersonationError,
    installed_impersonation_names,
    pick_impersonation_target,
)
from fanfeed.sources.fetch.models import (
    ALLOWED_RESPONSE_HEADERS,
    Expect,
    FetchRequest,
    RawResponse,
)
from fanfeed.sources.fetch.policy import (
    SourcePolicy,
    source_policies_from_settings,
    source_policy_from_settings,
)
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.fetch.rate_limiter import RateLimiter, RateLimitPolicy
from fanfeed.sources.fetch.request_headers import ForbiddenHeaderError, clean_request_headers
from fanfeed.sources.fetch.resilient import ResilientFetcher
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
    "BreakerState",
    "BreakerStatus",
    "CircuitBreaker",
    "Clock",
    "CoolDownPolicy",
    "CurlFetcher",
    "Expect",
    "FetchConfig",
    "FetchRequest",
    "Fetcher",
    "ForbiddenHeaderError",
    "HealthSnapshot",
    "ImpersonationError",
    "Permit",
    "RateLimitPolicy",
    "RateLimiter",
    "RawResponse",
    "ResilientFetcher",
    "RetryPolicy",
    "RetryingFetcher",
    "SourceHealth",
    "SourcePolicy",
    "SystemClock",
    "TimeLimitReached",
    "backoff_ceiling",
    "backoff_delay",
    "build_resilient_fetchers",
    "check_response",
    "clean_request_headers",
    "installed_impersonation_names",
    "pick_impersonation_target",
    "retry_reason",
    "run_within",
    "source_policies_from_settings",
    "source_policy_from_settings",
]
