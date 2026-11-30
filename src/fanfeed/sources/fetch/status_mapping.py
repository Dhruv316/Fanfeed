"""Turn an HTTP status and a Retry-After header into a typed error. Pure functions."""

from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    SourceBlockedError,
    SourceError,
    SourceHttpStatusError,
    SourceUnavailableError,
)

BLOCK_STATUSES: frozenset[int] = frozenset({403, 429})
# A Retry-After longer than a day is treated as "unusable" rather than trusted.
MAX_RETRY_AFTER_SECONDS = 86_400.0


def parse_retry_after(value: str | None, now: datetime) -> float | None:
    """Seconds to wait from a Retry-After value (whole seconds or an HTTP date), else None."""
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if text.isascii() and text.isdigit():
        seconds = float(int(text))
    else:
        try:
            moment = parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        seconds = max(0.0, (moment - now).total_seconds())
    if seconds > MAX_RETRY_AFTER_SECONDS:
        return None
    return seconds


def error_for_status(
    source: Source, status: int, retry_after: str | None, now: datetime
) -> SourceError | None:
    """None for 2xx. Otherwise the error for this status. The message never holds headers or body.

    3xx is handled by the redirect logic before this is called; a 3xx that gets here was not
    followed (304, 300, 305 ... or a missing Location), so it is a plain status error.
    """
    if 200 <= status <= 299:
        return None
    if status in BLOCK_STATUSES:
        wait = parse_retry_after(retry_after, now)
        return SourceBlockedError(
            source,
            f"the source blocked the request (HTTP {status})",
            status=status,
            retry_after_seconds=wait,
        )
    if status >= 500:
        return SourceUnavailableError(
            source, f"the source answered with a server error (HTTP {status})", True, status
        )
    return SourceHttpStatusError(source, f"unexpected HTTP status {status}", status)
