"""Header and URL hygiene: remove secrets, drop browser-managed headers, mask suspicious values.

Only names and counts are ever reported for removed headers. Their values are never kept.
"""

from dataclasses import dataclass
from urllib.parse import unquote, urlsplit, urlunsplit

from fanfeed.tools.samples.constants import (
    BROWSER_MANAGED_HEADERS,
    BROWSER_MANAGED_PREFIXES,
    MASKED_VALUE,
    SECRET_HEADER_NAMES,
    SUSPICIOUS_NAME_RE,
)

Header = tuple[str, str]

PSEUDO_REASON = "HTTP/2 pseudo-header"
SECRET_REASON = "secret: cookie, token or login data"


@dataclass(frozen=True)
class FilteredHeaders:
    kept: list[Header]
    removed: list[tuple[str, str]]  # (name, reason). Values are never stored.

    @property
    def removed_names(self) -> list[str]:
        """Removed header names, each once, in first-seen order (lower case)."""
        seen: list[str] = []
        for name, _reason in self.removed:
            lowered = name.lower()
            if lowered not in seen:
                seen.append(lowered)
        return seen


def removal_reason(name: str, *, request_file: bool) -> str | None:
    """Why a request header must be removed, or None to keep it."""
    lowered = name.lower()
    if lowered.startswith(":"):
        return PSEUDO_REASON
    if lowered in SECRET_HEADER_NAMES:
        return SECRET_REASON
    if request_file:
        if lowered in BROWSER_MANAGED_HEADERS:
            return BROWSER_MANAGED_HEADERS[lowered]
        for prefix, reason in BROWSER_MANAGED_PREFIXES.items():
            if lowered.startswith(prefix):
                return reason
    return None


def filter_headers(headers: list[Header], *, request_file: bool = False) -> FilteredHeaders:
    kept: list[Header] = []
    removed: list[tuple[str, str]] = []
    for name, value in headers:
        reason = removal_reason(name, request_file=request_file)
        if reason is None:
            kept.append((name, value))
        else:
            removed.append((name, reason))
    return FilteredHeaders(kept=kept, removed=removed)


def is_suspicious_name(name: str) -> bool:
    return SUSPICIOUS_NAME_RE.search(name) is not None


def suspicious_header_names(headers: list[Header]) -> list[str]:
    names: list[str] = []
    for name, _value in headers:
        if is_suspicious_name(name) and name not in names:
            names.append(name)
    return names


def mask_for_notes(headers: list[Header]) -> list[Header]:
    """Headers as they may be written to a notes file: suspicious values are withheld."""
    return [(n, MASKED_VALUE if is_suspicious_name(n) else v) for n, v in headers]


def mask_url(url: str) -> str:
    """The URL with secret-looking parts withheld (for notes and the console listing).

    Masks user:password@ and the value of any query parameter whose name looks like a secret.
    Everything else is left exactly as it is. If nothing needs masking the URL is returned as is.
    """
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    changed = False
    netloc = parts.netloc
    if "@" in netloc:
        netloc = "<userinfo withheld>@" + netloc.rsplit("@", 1)[1]
        changed = True
    query_parts: list[str] = []
    for piece in parts.query.split("&") if parts.query else []:
        name, sep, _value = piece.partition("=")
        if sep and is_suspicious_name(unquote(name)):
            query_parts.append(f"{name}={MASKED_VALUE}")
            changed = True
        else:
            query_parts.append(piece)
    if not changed:
        return url
    return urlunsplit((parts.scheme, netloc, parts.path, "&".join(query_parts), parts.fragment))


def url_has_masked_parts(url: str) -> bool:
    return mask_url(url) != url
