"""One HTTP GET for the sampler, and the choice of the curl_cffi impersonation target.

The sampler loop only knows the `Fetcher` shape, so tests hand it fakes. The real fetcher
(`curl_fetch`) uses curl_cffi with browser impersonation and never follows redirects.

curl_cffi is loaded with `importlib` on purpose: this tool reads the installed library at run
time (which targets it lists), and no target name is written into the code. What was checked
about curl_cffi, and what was not, is in docs/BUILD_LOG.md (build 12).
"""

import difflib
import importlib
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

from fanfeed.tools.samples.headers import mask_url

REQUEST_TIMEOUT_SECONDS = 20.0

# The generic names the curl_cffi documentation lists ("always the latest version"). They are
# accepted when a request file names one. They are never chosen by this tool.
DOCUMENTED_ALIASES: frozenset[str] = frozenset(
    {"chrome", "firefox", "safari", "chrome_android", "safari_ios"}
)
_CHROME_VERSION_RE = re.compile(r"^chrome(\d+)$")

FailureKind = Literal["timeout", "connection", "target", "other"]


@dataclass(frozen=True)
class FetchRequest:
    url: str
    headers: Mapping[str, str]
    impersonate: str
    timeout_seconds: float


@dataclass(frozen=True)
class FetchResponse:
    status: int
    content_type: str  # the Content-Type the server sent, "" if none
    body: bytes  # after the library's normal decoding of the transfer encoding
    location: str | None = None  # the Location header of a redirect (never followed)
    retry_after: str | None = None


class FetchError(Exception):
    """No HTTP response was received (timeout, connection problem) or the client refused."""

    def __init__(self, kind: FailureKind, message: str) -> None:
        super().__init__(message)
        self.kind: FailureKind = kind
        self.message = message


Fetcher = Callable[[FetchRequest], FetchResponse]
TargetLister = Callable[[], frozenset[str] | None]


class TargetError(Exception):
    """The impersonation target is not usable. The message says what to do."""


@dataclass(frozen=True)
class ResolvedTarget:
    name: str
    how: str  # one line for the console and the notes


def _load_curl_requests() -> Any:
    return importlib.import_module("curl_cffi.requests")


def installed_targets() -> frozenset[str] | None:
    """The impersonation targets the installed curl_cffi lists, or None when it cannot say.

    Read from the library's `BrowserType` enum. Whether that enum exists and is complete in the
    locked version (0.17.0) is NOT verified (docs/BUILD_LOG.md); None is a normal answer.
    """
    try:
        browser_type = getattr(_load_curl_requests(), "BrowserType", None)
        if browser_type is None:
            return None
        names = {str(member.value) for member in browser_type}
    except Exception:
        # Any failure (no library, no enum, a different shape) means "cannot list".
        return None
    return frozenset(names) or None


def newest_chrome(targets: frozenset[str]) -> str | None:
    """The `chrome<number>` target with the highest number (no android, no `a` variants)."""
    best: tuple[int, str] | None = None
    for name in targets:
        match = _CHROME_VERSION_RE.match(name)
        if match is not None and (best is None or int(match.group(1)) > best[0]):
            best = (int(match.group(1)), name)
    return best[1] if best else None


def resolve_target(named: str | None, supported: frozenset[str] | None) -> ResolvedTarget:
    """Decide the target for a run, or raise `TargetError` with a clear message.

    `named` is the `impersonate` value of the request file. `supported` is what the installed
    curl_cffi lists, or None when it could not be read.
    """
    if named is not None:
        if supported is None:
            return ResolvedTarget(
                named,
                "named in the request file; NOT checked, the installed curl_cffi did not list "
                "its targets",
            )
        if named in supported:
            return ResolvedTarget(
                named, "named in the request file; checked against the installed curl_cffi"
            )
        if named in DOCUMENTED_ALIASES:
            return ResolvedTarget(
                named,
                "named in the request file; a generic name from the curl_cffi docs, not in "
                "the installed target list",
            )
        close = difflib.get_close_matches(named, sorted(supported), n=5)
        hint = f" Close names: {', '.join(close)}." if close else ""
        shown = ", ".join(sorted(supported)[:12])
        raise TargetError(
            f"the impersonation target {named!r} in the request file is not supported by the "
            f"installed curl_cffi.{hint} Some of the supported targets: {shown}. "
            "Fix the 'impersonate' field in the request file."
        )
    if supported is None:
        raise TargetError(
            "cannot choose an impersonation target: the installed curl_cffi did not list its "
            "targets (is it installed? run `uv sync --locked`). Add the field "
            '"impersonate" with a target name from the curl_cffi documentation to the request '
            "file."
        )
    chosen = newest_chrome(supported)
    if chosen is None:
        raise TargetError(
            "no chrome target found in the installed curl_cffi's list. Add the field "
            '"impersonate" with a target name from the curl_cffi documentation to the request '
            "file."
        )
    return ResolvedTarget(
        chosen, "chosen automatically: the newest chrome target of the installed curl_cffi"
    )


def _origin(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    return parts.hostname or ""


def _classify(exc: Exception) -> FailureKind:
    name = type(exc).__name__.lower()
    text = str(exc).lower()
    if "impersonat" in text:
        return "target"
    if "timeout" in name or "timed out" in text or "timeout" in text:
        return "timeout"
    if "connect" in name or "connect" in text or "resolve" in text or "ssl" in text:
        return "connection"
    return "other"


def curl_fetch(request: FetchRequest) -> FetchResponse:
    """GET one URL with browser impersonation. Redirects are NOT followed.

    Raises `FetchError`. Error text never holds the URL (it may hold a secret-looking query).
    """
    try:
        module = _load_curl_requests()
    except ImportError as exc:
        raise FetchError("target", "curl_cffi is not installed. Run `uv sync --locked`.") from exc
    try:
        response = module.get(
            request.url,
            headers=dict(request.headers),
            impersonate=request.impersonate,
            timeout=request.timeout_seconds,
            allow_redirects=False,
        )
        status = int(response.status_code)
        body = bytes(response.content)
        header_get = response.headers.get
        content_type = str(header_get("content-type", "") or "")
        location = header_get("location")
        retry_after = header_get("retry-after")
    except Exception as exc:
        message = str(exc).replace(request.url, mask_url(request.url))
        raise FetchError(_classify(exc), f"{type(exc).__name__}: {message}"[:300]) from exc
    return FetchResponse(
        status=status,
        content_type=content_type,
        body=body,
        location=str(location) if location else None,
        retry_after=str(retry_after) if retry_after else None,
    )


def location_host(location: str | None) -> str | None:
    """Only the host of a redirect target (a path or query could hold a secret)."""
    if not location:
        return None
    return _origin(location) or "(same host, relative)"
