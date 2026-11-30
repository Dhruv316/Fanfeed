"""URL helpers: what may be logged, and the same-host redirect rule. Pure functions."""

from dataclasses import dataclass
from urllib.parse import parse_qsl, urljoin, urlsplit

REDIRECT_STATUSES: frozenset[int] = frozenset({301, 302, 303, 307, 308})


@dataclass(frozen=True)
class SafeUrl:
    """The parts of a URL that may appear in a log line: no query VALUES, no user info."""

    host: str
    path: str
    query_keys: tuple[str, ...]


def safe_url_parts(url: str) -> SafeUrl:
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        pairs = parse_qsl(parts.query, keep_blank_values=True)
        keys = tuple(dict.fromkeys(key for key, _ in pairs))
    except ValueError:
        return SafeUrl(host="", path="", query_keys=())
    return SafeUrl(host=host, path=parts.path or "/", query_keys=keys)


def redirect_target(current_url: str, location: str | None) -> str | None:
    """The absolute URL a Location header points to, or None when it is missing or unusable."""
    if not location or not location.strip():
        return None
    try:
        target = urljoin(current_url, location.strip())
        parts = urlsplit(target)
        _ = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return target


def same_host(first_url: str, second_url: str) -> bool:
    """True when both URLs have the same host name (any letter case). Port and scheme may differ."""
    return safe_url_parts(first_url).host == safe_url_parts(second_url).host != ""
