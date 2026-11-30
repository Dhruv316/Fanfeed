"""The shared fetch client (A06): one place that gets bytes from a source over HTTP.

Adapters (A07 and later) use a `Fetcher`. They never talk to curl_cffi themselves.
Rate limit, retry, block detection and cool-down are A06a. The adapter contract is A06b.
"""

from fanfeed.sources.fetch.config import FetchConfig
from fanfeed.sources.fetch.curl_fetcher import CurlFetcher
from fanfeed.sources.fetch.impersonation import (
    ImpersonationError,
    installed_impersonation_names,
    pick_impersonation_target,
)
from fanfeed.sources.fetch.models import ALLOWED_RESPONSE_HEADERS, FetchRequest, RawResponse
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.fetch.request_headers import ForbiddenHeaderError, clean_request_headers

__all__ = [
    "ALLOWED_RESPONSE_HEADERS",
    "CurlFetcher",
    "FetchConfig",
    "FetchRequest",
    "Fetcher",
    "ForbiddenHeaderError",
    "ImpersonationError",
    "RawResponse",
    "clean_request_headers",
    "installed_impersonation_names",
    "pick_impersonation_target",
]
