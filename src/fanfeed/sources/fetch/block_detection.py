"""Block detection beyond status codes (A06a-2 part 1): a pure check of a `RawResponse`.

`check_response(response, expect)` compares a successful answer with what the caller expected
(`FetchRequest.expect`). It looks only at the content type, the first bytes of the body and one
response header. It never parses the whole body and NEVER logs, stores or puts the body (or the
URL) into an error message.

Scope: only a 2xx answer other than 204 is checked. A 204 is a valid "nothing changed" answer
(D20) and passes. Any other status is handled by `status_mapping.error_for_status`, not here.
`expect="any"` always passes.

The rule that picks the typed error (also in docs/BUILD_LOG.md):
- `SourceBlockedError` (a SUSPECTED block): the source answered with a web page (HTML) where the
  caller expected JSON or plain text, or it sent the documented Cloudflare challenge header. A
  data feed that suddenly answers with a page is the usual look of a challenge or interstitial
  page. It stays a suspicion: the caller counts it for the cool-down but cannot be sure.
- `SourceFormatError` (the format changed): the answer is clearly not what was expected and does
  not look like a page: wrong media type, JSON where a page was expected, or an empty body where
  JSON or HTML was expected.
- No error: anything that does not clearly contradict the expectation. Doubt means pass: the
  parser fails loudly later if the body is bad.

Markers (all generic, all in THIS file; no site-specific text, no block-page wording):
- CHALLENGE_HEADER ("cf-mitigated" with the value "challenge"): VERIFIED in Cloudflare's docs
  (developers.cloudflare.com/cloudflare-challenges/challenge-types/challenge-pages/detect-response/,
  read in build 15): the header is on responses of all challenge page types and "challenge" is
  its only valid value. NOTE: the A06 client keeps only the headers in ALLOWED_RESPONSE_HEADERS
  and this one is not among them, so today the marker never fires. It is ready for the day the
  allowlist is extended (a decision for part 2 or later; see docs/BUILD_LOG.md).
- HTML_START_MARKERS (`<!doctype html`, `<html`): the generic start of an HTML page. This is
  the HTML syntax, not a block marker, and it is the only body marker. UNVERIFIED as a signal of
  a block: whether any real source answers a block with HTML is NOT known (no real sample).
No other marker exists on purpose: words such as "captcha" or "just a moment" are UNVERIFIED
guesses and are NOT used.
"""

from collections.abc import Mapping

from fanfeed.domain.errors import SourceBlockedError, SourceError, SourceFormatError
from fanfeed.sources.fetch.models import Expect, RawResponse

# --- the ONLY place with markers -----------------------------------------------------------------
CHALLENGE_HEADER = "cf-mitigated"  # VERIFIED (Cloudflare docs), but not kept by the A06 allowlist
CHALLENGE_HEADER_VALUE = "challenge"
HTML_START_MARKERS: tuple[bytes, ...] = (b"<!doctype html", b"<html")  # generic HTML syntax
JSON_START_BYTES: tuple[int, ...] = (ord("{"), ord("["))
# -------------------------------------------------------------------------------------------------

SNIFF_BYTES = 512  # how much of the beginning of the body is ever looked at
_BOM = b"\xef\xbb\xbf"
_HTML_TYPES = frozenset({"text/html", "application/xhtml+xml"})
_BINARY_MAJOR_TYPES = ("image/", "audio/", "video/", "font/")


def _media_type(headers: Mapping[str, str]) -> str | None:
    value = headers.get("content-type")
    if value is None:
        return None
    media = value.split(";", 1)[0].strip().lower()
    return media or None


def _is_json_type(media: str) -> bool:
    return media == "application/json" or media.endswith("+json")


def _start(body: bytes) -> bytes:
    """The first bytes of the body, without a BOM and leading spaces, in lower case."""
    head = body[:SNIFF_BYTES]
    if head.startswith(_BOM):
        head = head[len(_BOM) :]
    return head.lstrip().lower()


def _looks_like_html(start: bytes) -> bool:
    return start.startswith(HTML_START_MARKERS)


def _looks_like_json(start: bytes) -> bool:
    return bool(start) and start[0] in JSON_START_BYTES


def _suspected_block(response: RawResponse, why: str) -> SourceBlockedError:
    return SourceBlockedError(
        response.source,
        f"suspected block: the source answered HTTP {response.status} but {why}",
    )


def _format_changed(response: RawResponse, why: str) -> SourceFormatError:
    return SourceFormatError(response.source, f"unexpected answer format: {why}")


def check_response(response: RawResponse, expect: Expect) -> SourceError | None:
    """None when the answer is acceptable, else the typed error to raise (never raised here)."""
    if expect == "any" or not 200 <= response.status <= 299 or response.status == 204:
        return None
    media = _media_type(response.headers)
    start = _start(response.body)
    html_type = media in _HTML_TYPES
    html_body = _looks_like_html(start)

    if response.headers.get(CHALLENGE_HEADER, "").strip().lower() == CHALLENGE_HEADER_VALUE:
        return _suspected_block(response, "it carries the documented challenge header")

    if expect in ("json", "text"):
        if html_type or html_body:
            return _suspected_block(response, f"it is a web page where {expect} was expected")
        if expect == "json":
            if not response.body:
                return _format_changed(response, "empty body where JSON was expected")
            if media is None or _is_json_type(media) or _looks_like_json(start):
                return None
            return _format_changed(response, "neither the content type nor the body is JSON")
        # expect == "text"
        if media is not None and media.startswith(_BINARY_MAJOR_TYPES):
            return _format_changed(response, "binary content type where text was expected")
        return None

    # expect == "html"
    if not response.body:
        return _format_changed(response, "empty body where an HTML page was expected")
    if html_type or html_body:
        return None
    if media is not None and _is_json_type(media):
        return _format_changed(response, "JSON where an HTML page was expected")
    if media is None:
        if _looks_like_json(start):
            return _format_changed(response, "JSON where an HTML page was expected")
        return None
    return _format_changed(response, "content type is not HTML where an HTML page was expected")
