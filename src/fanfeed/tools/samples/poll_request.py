"""Read and check the request file for `poll` (the file `make-request` writes, format version 1).

Every problem is reported with a clear message. Nothing here touches the network.

Besides the fields documented in `request_cmd`, the sampler reads one optional field that
`make-request` does not write: `impersonate`, the curl_cffi impersonation target (a name).
When it is missing the sampler picks the newest Chrome target of the installed curl_cffi
(see `poll_fetch`).
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fanfeed.tools.samples.constants import (
    DEFAULT_DURATION_MINUTES,
    DEFAULT_INTERVAL_SECONDS,
    REQUEST_FILE_FORMAT,
    REQUEST_FILE_VERSION,
    SOURCES,
    UNLABELED,
    WHATS,
)
from fanfeed.tools.samples.headers import filter_headers

# D12: never poll faster than once per 30 seconds. There is no way around this check.
MIN_INTERVAL_SECONDS = 30
MAX_DURATION_MINUTES = 240

_HEADER_NAME_RE = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
_TARGET_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,60}$")


class RequestFileError(Exception):
    """The request file cannot be used. The message says what to fix."""


@dataclass(frozen=True)
class PollRequest:
    source: str
    what: str
    url: str
    headers: dict[str, str]  # as they will be sent: removals already applied
    removed_header_names: list[str]  # names only, never values
    interval_seconds: int
    duration_minutes: int
    impersonate: str | None  # the target named in the file, if any


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _text_field(document: dict[str, Any], name: str) -> str:
    value = document.get(name)
    if not isinstance(value, str) or not value.strip():
        raise RequestFileError(f"field {name!r} is missing or is not text")
    return value


def check_effective_duration(minutes: int) -> None:
    """The duration the run will use (from the file or from --duration-min)."""
    if minutes < 1:
        raise RequestFileError("the duration must be at least 1 minute")
    if minutes > MAX_DURATION_MINUTES:
        raise RequestFileError(
            f"the duration is {minutes} minutes, above the maximum of {MAX_DURATION_MINUTES}. "
            "Start a second run later instead."
        )


def load_request_file(path: Path) -> PollRequest:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        reason = exc.strerror or str(exc)
        raise RequestFileError(f"cannot read the request file {path}: {reason}") from exc
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise RequestFileError(f"{path.name} is not valid UTF-8 JSON") from exc
    if not isinstance(document, dict):
        raise RequestFileError(f"{path.name} is not a request file (not a JSON object)")
    if document.get("format") != REQUEST_FILE_FORMAT:
        raise RequestFileError(
            f"{path.name} is not a request file: field 'format' must be {REQUEST_FILE_FORMAT!r}. "
            "Make one with `make-request`."
        )
    version = document.get("version")
    if version != REQUEST_FILE_VERSION or not _is_int(version):
        raise RequestFileError(
            f"unsupported request file version {version!r}; this tool reads version "
            f"{REQUEST_FILE_VERSION}. Make the file again with `make-request`."
        )
    source = _text_field(document, "source")
    if source not in SOURCES:
        raise RequestFileError(f"field 'source' must be one of: {', '.join(SOURCES)}")
    what = _text_field(document, "what")
    if what == UNLABELED or what not in WHATS:
        raise RequestFileError(
            f"field 'what' must be one of: {', '.join(WHATS)} (the samples are named with it)"
        )
    url = _text_field(document, "url").strip()
    try:
        parts = urlsplit(url)
        hostname = parts.hostname
    except ValueError as exc:
        raise RequestFileError("field 'url' is not a valid URL") from exc
    if parts.scheme not in {"http", "https"} or not hostname:
        raise RequestFileError("field 'url' must be an http or https URL with a host")
    method = document.get("method")
    if not isinstance(method, str) or method.upper() != "GET":
        raise RequestFileError(f"only GET is supported, the file says {method!r}")
    raw_headers = document.get("headers", {})
    if not isinstance(raw_headers, dict):
        raise RequestFileError("field 'headers' must be an object (name: value)")
    pairs: list[tuple[str, str]] = []
    for name, value in raw_headers.items():
        if not isinstance(name, str) or not _HEADER_NAME_RE.match(name):
            raise RequestFileError(f"header name {name!r} is not a valid header name")
        if not isinstance(value, str) or "\r" in value or "\n" in value:
            raise RequestFileError(f"the value of header {name!r} must be one line of text")
        pairs.append((name, value))
    # A05's removals: secrets (cookie, authorization...), pseudo-headers and the headers the
    # HTTP client or the impersonation sets itself. make-request already did this; doing it
    # again keeps a hand-edited file from sending a cookie.
    filtered = filter_headers(pairs, request_file=True)
    interval = document.get("interval_seconds", DEFAULT_INTERVAL_SECONDS)
    if not _is_int(interval):
        raise RequestFileError("field 'interval_seconds' must be a whole number")
    if interval < MIN_INTERVAL_SECONDS:
        raise RequestFileError(
            f"interval_seconds is {interval}, below the minimum of {MIN_INTERVAL_SECONDS} "
            "seconds. The sampler never polls faster than once per 30 seconds."
        )
    duration = document.get("duration_minutes", DEFAULT_DURATION_MINUTES)
    if not _is_int(duration) or duration < 1:
        raise RequestFileError("field 'duration_minutes' must be a whole number of at least 1")
    target = document.get("impersonate")
    if target is not None and (not isinstance(target, str) or not _TARGET_NAME_RE.match(target)):
        raise RequestFileError("field 'impersonate' must be a target name such as chrome146")
    return PollRequest(
        source=source,
        what=what,
        url=url,
        headers=dict(filtered.kept),
        removed_header_names=filtered.removed_names,
        interval_seconds=interval,
        duration_minutes=duration,
        impersonate=target,
    )
