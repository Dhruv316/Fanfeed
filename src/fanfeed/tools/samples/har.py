"""Read a HAR file: HAR 1.2 plus the underscore fields Chrome DevTools adds.

Memory: the file is parsed once with `json.load`. Entries are thin views onto that one parsed
structure (no copies), and a body is decoded only when asked for and never cached.
"""

import base64
import binascii
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Chrome's `_resourceType` values that carry data, and ones that never do for our purpose.
DATA_RESOURCE_TYPES = frozenset({"xhr", "fetch", "document", "websocket", "eventsource"})
HIDDEN_RESOURCE_TYPES = frozenset(
    {
        "image",
        "font",
        "stylesheet",
        "script",
        "media",
        "texttrack",
        "manifest",
        "preflight",
        "ping",
        "cspviolationreport",
        "prefetch",
        "signedexchange",
    }
)

NO_BODIES_MESSAGE = """\
This HAR file has no response bodies, so there is nothing to save from it.
Export it again from Chrome (the exact steps are in README.md, section "Sample tools"):
  1. Open DevTools (F12), Network tab, tick "Preserve log" and "Disable cache".
  2. Reload the page, then click the download arrow "Export HAR" and choose the sanitized
     export (the default). Bodies are part of the export; cached or redirect responses have none.
If a body is still missing, use DevTools: right-click the request, Copy, Copy response."""


class HarError(Exception):
    """The file is not a usable HAR."""


@dataclass(frozen=True)
class Body:
    data: bytes | None
    problem: str | None = None


@dataclass(frozen=True, eq=False)
class HarEntry:
    index: int  # 1-based position in the HAR: stable, shown by `inspect`
    raw: dict[str, Any]

    @property
    def _request(self) -> dict[str, Any]:
        value = self.raw.get("request")
        return value if isinstance(value, dict) else {}

    @property
    def _response(self) -> dict[str, Any]:
        value = self.raw.get("response")
        return value if isinstance(value, dict) else {}

    @property
    def _content(self) -> dict[str, Any]:
        value = self._response.get("content")
        return value if isinstance(value, dict) else {}

    @property
    def method(self) -> str:
        return str(self._request.get("method", "?")).upper()

    @property
    def url(self) -> str:
        return str(self._request.get("url", ""))

    @property
    def status(self) -> int:
        value = self._response.get("status", 0)
        return value if isinstance(value, int) else 0

    @property
    def resource_type(self) -> str | None:
        value = self.raw.get("_resourceType")
        return value.lower() if isinstance(value, str) and value else None

    @property
    def content_type(self) -> str:
        value = self._content.get("mimeType", "")
        return value if isinstance(value, str) else ""

    @property
    def mime(self) -> str:
        """The media type without parameters, lower case (`application/json`)."""
        return self.content_type.split(";", 1)[0].strip().lower()

    @property
    def started_utc(self) -> datetime | None:
        return parse_har_time(self.raw.get("startedDateTime"))

    @property
    def request_headers(self) -> list[tuple[str, str]]:
        found: list[tuple[str, str]] = []
        headers = self._request.get("headers")
        if isinstance(headers, list):
            for item in headers:
                if isinstance(item, dict) and isinstance(item.get("name"), str):
                    found.append((item["name"], str(item.get("value", ""))))
        return found

    @property
    def has_request_body(self) -> bool:
        post = self._request.get("postData")
        if not isinstance(post, dict):
            return False
        return bool(post.get("text")) or bool(post.get("params"))

    @property
    def is_websocket(self) -> bool:
        return self.resource_type == "websocket" or "_webSocketMessages" in self.raw

    @property
    def websocket_messages(self) -> list[dict[str, Any]]:
        messages = self.raw.get("_webSocketMessages")
        if not isinstance(messages, list):
            return []
        return [m for m in messages if isinstance(m, dict)]

    @property
    def type_label(self) -> str:
        if self.is_websocket:
            return "ws"
        return self.resource_type or "?"

    def declared_size(self) -> int | None:
        value = self._content.get("size")
        return value if isinstance(value, int) and value >= 0 else None

    def body(self) -> Body:
        """The response body bytes, decoded from base64 when the HAR says so."""
        if self.is_websocket:
            return Body(None, "WebSocket entry: messages are not a response body")
        text = self._content.get("text")
        if text is None:
            if self.declared_size() == 0:
                return Body(b"", None)
            return Body(None, "the HAR has no body for this entry")
        if not isinstance(text, str):
            return Body(None, "the HAR body is not text")
        if self._content.get("encoding") == "base64":
            try:
                return Body(base64.b64decode("".join(text.split()), validate=True))
            except (binascii.Error, ValueError):
                return Body(None, "the body is marked base64 but is not valid base64")
        # HAR is JSON and holds text as a string. UTF-8 is the faithful encoding of that string.
        return Body(text.encode("utf-8"))

    def search_text(self) -> str:
        """Body text for `--contains` (decoded one entry at a time, not kept)."""
        if self.is_websocket:
            return "\n".join(str(m.get("data", "")) for m in self.websocket_messages)
        data = self.body().data
        return data.decode("utf-8", errors="replace") if data else ""

    def body_size(self) -> int | None:
        """Size in bytes of the decoded body, or None when the HAR holds no body."""
        if self.is_websocket:
            return sum(len(str(m.get("data", ""))) for m in self.websocket_messages)
        return len(data) if (data := self.body().data) is not None else None


def parse_har_time(value: object) -> datetime | None:
    """HAR `startedDateTime` (ISO 8601 with an offset) as an aware UTC datetime, else None.

    A time without an offset is refused (None) rather than guessed.
    """
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    if moment.tzinfo is None:
        return None
    return moment.astimezone(UTC)


def _is_data_mime(mime: str) -> bool:
    return "json" in mime or mime in {"text/html", "application/xhtml+xml", "text/plain"}


def is_data_entry(entry: HarEntry) -> bool:
    """True when the entry can carry data (shown by default, taken by `--all-data`)."""
    if entry.is_websocket:
        return True
    kind = entry.resource_type
    if kind in DATA_RESOURCE_TYPES:
        return True
    if kind in HIDDEN_RESOURCE_TYPES:
        return False
    return _is_data_mime(entry.mime)


def load_har(path: Path) -> list[HarEntry]:
    """Parse a HAR file once and return its entries as views (1-based index)."""
    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            root = json.load(handle)
    except FileNotFoundError:
        raise HarError(f"file not found: {path}") from None
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HarError(f"{path.name} is not a HAR (not valid UTF-8 JSON): {exc}") from None
    except OSError as exc:
        raise HarError(f"cannot read {path}: {exc}") from None
    log = root.get("log") if isinstance(root, dict) else None
    entries = log.get("entries") if isinstance(log, dict) else None
    if not isinstance(entries, list):
        raise HarError(f"{path.name} is not a HAR: no log.entries list")
    return [
        HarEntry(index=i, raw=item)
        for i, item in enumerate(entries, start=1)
        if isinstance(item, dict)
    ]
