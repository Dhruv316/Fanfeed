"""Shared helpers of the 365Scores adapter tests (A17d). The fetchers are MADE UP and prove
nothing about the site. The real samples and `_notes.md` are only read."""

import hashlib
import re
import socket
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final
from urllib.parse import parse_qs, urlsplit

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    SourceBlockedError,
    SourceCoolDownError,
    SourceError,
    SourceTimeoutError,
)
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.sample_listing import parse_sample_name

SAMPLES: Final = Path(__file__).resolve().parents[1] / "fixtures" / "scores365"
FORBIDDEN_HEADERS: Final = {"cookie", "set-cookie", "authorization", "proxy-authorization"}
# MADE UP.
FETCHED_AT: Final = datetime(2026, 12, 12, 10, 0, 0, tzinfo=UTC)
SECRET: Final = "MADE-UP-SECRET-BODY-TEXT-4711"


def real_bytes(name: str) -> bytes:
    path = SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is not in tests/fixtures/scores365")
    return path.read_bytes()


def sample_response(name: str, url: str = "https://made-up.invalid/") -> RawResponse:
    """A sample as a response, with the capture time of its file name (as `ReplayFetcher`)."""
    body = real_bytes(name)
    parsed = parse_sample_name(name)
    assert parsed is not None
    return RawResponse(
        source=Source.SCORES365,
        url=url,
        status=200,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=parsed.taken_at,
        elapsed_ms=0,
    )


def _notes_entry(name: str) -> str:
    notes = SAMPLES / "_notes.md"
    if not notes.is_file():
        pytest.skip("_notes.md is not in tests/fixtures/scores365")
    for section in notes.read_text(encoding="utf-8").split("\n## ")[1:]:
        if section.split("\n", 1)[0].strip() == name:
            return section
    pytest.skip(f"_notes.md has no entry for {name}")


def notes_url(name: str) -> str:
    found = re.search(r"^- URL: (\S+)$", _notes_entry(name), re.MULTILINE)
    assert found is not None
    return found.group(1)


def notes_headers(name: str) -> dict[str, str]:
    return dict(re.findall(r"^  - ([a-z-]+): (.+)$", _notes_entry(name), re.MULTILINE))


def notes_parameter(name: str, parameter: str) -> str:
    return parse_qs(urlsplit(notes_url(name)).query)[parameter][0]


def sample_hashes() -> dict[str, str]:
    if not SAMPLES.is_dir():
        return {}
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(SAMPLES.iterdir())
        if path.is_file()
    }


def fetch_errors() -> list[SourceError]:
    """MADE UP fetch errors."""
    return [
        SourceBlockedError(Source.SCORES365, "MADE UP block", status=403),
        SourceTimeoutError(Source.SCORES365, "MADE UP timeout"),
        SourceCoolDownError(
            Source.SCORES365,
            "MADE UP cool-down",
            retry_at=datetime(2026, 12, 12, 11, 0, tzinfo=UTC),
            retry_after_seconds=60.0,
        ),
    ]


class FakeFetcher:
    """MADE UP. Records every request, answers with a fixed body or raises a fixed error."""

    def __init__(self, body: bytes = b"{}", error: Exception | None = None) -> None:
        self.body = body
        self.error = error
        self.requests: list[FetchRequest] = []
        self.closed = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return RawResponse(
            source=request.source,
            url=request.url,
            status=200,
            headers={"content-type": "application/json"},
            body=self.body,
            fetched_at=FETCHED_AT,
            elapsed_ms=1,
        )

    async def aclose(self) -> None:
        self.closed += 1


class NetworkForbiddenFetcher:
    """MADE UP. Fails the test if the adapter reaches for the network through its fetcher."""

    def __init__(self) -> None:
        self.calls = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        raise AssertionError("the adapter called the fetcher, which would reach the network")

    async def aclose(self) -> None:
        raise AssertionError("the adapter must not close the fetcher it was given")


def guard_sockets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any socket connection to the outside world fails at once (loopback is let through,
    because the event loop needs it on Windows)."""
    real_connect = socket.socket.connect

    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a test reached for the network")

    def guarded_connect(self: socket.socket, address: Any) -> Any:
        host = address[0] if isinstance(address, tuple) else address
        if host in ("127.0.0.1", "::1", "localhost"):
            return real_connect(self, address)
        return refuse()

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
