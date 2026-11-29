"""Fixtures for the sample tool tests. Everything here is MADE UP (hosts end in .invalid)."""

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
HANDMADE_HAR = FIXTURES / "tool_tests" / "HANDMADE_small.har"

HarFactory = Callable[[list[dict[str, Any]]], Path]
EntryFactory = Callable[..., dict[str, Any]]


@pytest.fixture
def handmade_har(tmp_path: Path) -> Path:
    """A temporary copy of the made-up HAR (tests never touch the real fixtures folders)."""
    target = tmp_path / "HANDMADE_small.har"
    shutil.copyfile(HANDMADE_HAR, target)
    return target


@pytest.fixture
def fixtures_dir(tmp_path: Path) -> Path:
    """An empty temporary stand-in for tests/fixtures."""
    folder = tmp_path / "fixtures"
    folder.mkdir()
    return folder


@pytest.fixture
def make_entry() -> EntryFactory:
    def build(
        *,
        start: str = "2026-11-28T15:30:00.000Z",
        method: str = "GET",
        url: str = "https://api.example.invalid/v1/demo",
        resource_type: str | None = "xhr",
        status: int = 200,
        mime: str = "application/json",
        text: str | None = '{"made": "up"}',
        encoding: str | None = None,
        headers: list[tuple[str, str]] | None = None,
        post_text: str | None = None,
    ) -> dict[str, Any]:
        content: dict[str, Any] = {"mimeType": mime, "size": len(text) if text else 0}
        if text is not None:
            content["text"] = text
        if encoding:
            content["encoding"] = encoding
        request: dict[str, Any] = {
            "method": method,
            "url": url,
            "headers": [{"name": n, "value": v} for n, v in (headers or [])],
        }
        if post_text is not None:
            request["postData"] = {"mimeType": "application/json", "text": post_text}
        entry: dict[str, Any] = {
            "startedDateTime": start,
            "request": request,
            "response": {"status": status, "content": content},
        }
        if resource_type:
            entry["_resourceType"] = resource_type
        return entry

    return build


@pytest.fixture
def write_har(tmp_path: Path) -> HarFactory:
    """Write a small made-up HAR with the given entries and return its path."""
    counter = {"n": 0}

    def write(entries: list[dict[str, Any]]) -> Path:
        counter["n"] += 1
        path = tmp_path / f"made_up_{counter['n']}.har"
        document = {"log": {"version": "1.2", "comment": "MADE UP for tests", "entries": entries}}
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    return write
