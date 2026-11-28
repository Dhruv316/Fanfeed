"""Remove secrets from text before it reaches a log line, an error message or the screen."""

import re
from collections.abc import Iterable
from urllib.parse import unquote, urlsplit

REDACTED = "***"
# Any "scheme://..." chunk is replaced as a whole: a URL in a message may hold a password.
_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*://[^\s'\"<>]+")
_MIN_PART_LENGTH = 3


def secret_parts(url: str) -> list[str]:
    """The pieces of a connection URL that must never be shown: the URL, user, password, host."""
    parts = [url]
    try:
        split = urlsplit(url)
        candidates = [split.password, split.username, split.hostname]
    except ValueError:
        return parts
    for candidate in candidates:
        if candidate:
            parts.append(candidate)
            parts.append(unquote(candidate))
    return [part for part in parts if len(part) >= _MIN_PART_LENGTH]


def redact(text: str, secrets: Iterable[str] = ()) -> str:
    """Replace every secret (longest first) and every URL in `text` with asterisks."""
    for secret in sorted({s for s in secrets if s}, key=len, reverse=True):
        text = text.replace(secret, REDACTED)
    return _URL.sub(REDACTED, text)
