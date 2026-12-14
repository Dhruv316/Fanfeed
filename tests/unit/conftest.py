"""Fixtures for the sample tool tests. Test data is MADE UP (hosts end in .invalid).

The one exception is `real_sample_guard`, which only READS the real Flashscore samples.
"""

import hashlib
import json
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
HANDMADE_HAR = FIXTURES / "tool_tests" / "HANDMADE_small.har"
FLASHSCORE_SAMPLES = FIXTURES / "flashscore"
RUBISCORE_SAMPLES = FIXTURES / "rubiscore"
SCORES365_SAMPLES = FIXTURES / "scores365"
MIGRATIONS = Path(__file__).resolve().parents[2] / "supabase" / "migrations"

HarFactory = Callable[[list[dict[str, Any]]], Path]
EntryFactory = Callable[..., dict[str, Any]]
SampleHasher = Callable[[Path], dict[str, str]]


def hash_real_samples(folder: Path) -> dict[str, str]:
    """File name -> SHA-256 of every `fixtures_*` file and `_notes.md` in `folder`.

    A folder that does not exist gives an empty result. The files are only read.
    """
    if not folder.is_dir():
        return {}
    paths = [path for path in folder.glob("fixtures_*") if path.is_file()]
    notes = folder / "_notes.md"
    if notes.is_file():
        paths.append(notes)
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(paths)}


@pytest.fixture(scope="session", autouse=True)
def real_sample_guard() -> Iterator[dict[str, str]]:
    """Hash the real Flashscore fixtures samples before the session, check them after it.

    Yields the hashes taken before. No tests in this project may change a real sample.
    """
    before = hash_real_samples(FLASHSCORE_SAMPLES)
    yield before
    after = hash_real_samples(FLASHSCORE_SAMPLES)
    if after != before:
        every_name = before.keys() | after.keys()
        names = sorted(name for name in every_name if before.get(name) != after.get(name))
        message = "a test changed the real samples in tests/fixtures/flashscore: "
        pytest.fail(message + ", ".join(names))


def hash_match_detail_samples(folder: Path) -> dict[str, str]:
    """File name -> SHA-256 of every `match_detail_*` and `lineups_*` file in `folder` (A13).

    `fixtures_*` and `_notes.md` are guarded by `hash_real_samples`. A missing folder gives an
    empty result. The files are only read.
    """
    if not folder.is_dir():
        return {}
    paths = [
        path
        for pattern in ("match_detail_*", "lineups_*")
        for path in folder.glob(pattern)
        if path.is_file()
    ]
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(paths)}


@pytest.fixture(scope="session", autouse=True)
def match_detail_sample_guard() -> Iterator[dict[str, str]]:
    """Hash the real match detail and lineups samples before the session, check them after it.

    Yields the hashes taken before. No test may change a real sample (A13).
    """
    before = hash_match_detail_samples(FLASHSCORE_SAMPLES)
    yield before
    after = hash_match_detail_samples(FLASHSCORE_SAMPLES)
    if after != before:
        every_name = before.keys() | after.keys()
        names = sorted(name for name in every_name if before.get(name) != after.get(name))
        message = "a test changed the real match detail samples in tests/fixtures/flashscore: "
        pytest.fail(message + ", ".join(names))


def hash_other_flashscore_samples(folder: Path) -> dict[str, str]:
    """File name -> SHA-256 of every file that the two hashers above leave out (A10 step 1).

    That is `live_list_*` and any other or later kind, so the three guards together cover the
    whole Flashscore folder and no file is guarded twice. A missing folder gives an empty result.
    """
    if not folder.is_dir():
        return {}
    covered = hash_real_samples(folder).keys() | hash_match_detail_samples(folder).keys()
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.iterdir())
        if path.is_file() and path.name not in covered
    }


@pytest.fixture(scope="session", autouse=True)
def other_flashscore_sample_guard() -> Iterator[dict[str, str]]:
    """Hash the remaining Flashscore samples before the session, check them after it (A10)."""
    before = hash_other_flashscore_samples(FLASHSCORE_SAMPLES)
    yield before
    after = hash_other_flashscore_samples(FLASHSCORE_SAMPLES)
    if after != before:
        every_name = before.keys() | after.keys()
        names = sorted(name for name in every_name if before.get(name) != after.get(name))
        message = "a test changed the real samples in tests/fixtures/flashscore: "
        pytest.fail(message + ", ".join(names))


def hash_rubiscore_samples(folder: Path) -> dict[str, str]:
    """File name -> SHA-256 of EVERY file in the Rubiscore samples folder (A15).

    That is the samples, the polling files and `_notes.md`. A missing folder gives an empty
    result. The files are only read.
    """
    if not folder.is_dir():
        return {}
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.iterdir())
        if path.is_file()
    }


@pytest.fixture(scope="session", autouse=True)
def rubiscore_sample_guard() -> Iterator[dict[str, str]]:
    """Hash the real Rubiscore samples before the session, check them after it (A15).

    Yields the hashes taken before. No test may change a real sample.
    """
    before = hash_rubiscore_samples(RUBISCORE_SAMPLES)
    yield before
    after = hash_rubiscore_samples(RUBISCORE_SAMPLES)
    if after != before:
        every_name = before.keys() | after.keys()
        names = sorted(name for name in every_name if before.get(name) != after.get(name))
        message = "a test changed the real samples in tests/fixtures/rubiscore: "
        pytest.fail(message + ", ".join(names))


@pytest.fixture(scope="session", autouse=True)
def scores365_sample_guard() -> Iterator[dict[str, str]]:
    """Hash the real 365Scores samples before the session, check them after it (A17).

    Every file in tests/fixtures/scores365 is hashed, `_notes.md` and any polling files
    included. The folder-wide hasher of A15 (`hash_rubiscore_samples`) is reused: it does not
    depend on the source. Yields the hashes taken before. No test may change a real sample.
    """
    before = hash_rubiscore_samples(SCORES365_SAMPLES)
    yield before
    after = hash_rubiscore_samples(SCORES365_SAMPLES)
    if after != before:
        every_name = before.keys() | after.keys()
        names = sorted(name for name in every_name if before.get(name) != after.get(name))
        message = "a test changed the real samples in tests/fixtures/scores365: "
        pytest.fail(message + ", ".join(names))


def hash_migrations(folder: Path) -> dict[str, str]:
    """File name -> SHA-256 of every file in the migrations folder (empty if it is missing)."""
    if not folder.is_dir():
        return {}
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.iterdir())
        if path.is_file()
    }


@pytest.fixture(scope="session", autouse=True)
def migration_guard() -> Iterator[dict[str, str]]:
    """Hash the migration files before the session, check them after it (added in A08-4.1).

    Yields the hashes taken before. No unit test may change a migration file.
    """
    before = hash_migrations(MIGRATIONS)
    yield before
    after = hash_migrations(MIGRATIONS)
    if after != before:
        every_name = before.keys() | after.keys()
        names = sorted(name for name in every_name if before.get(name) != after.get(name))
        pytest.fail(
            "a test changed the migration files in supabase/migrations: " + ", ".join(names)
        )


@pytest.fixture
def sample_hasher() -> SampleHasher:
    """The hashing function, for tests that check it with MADE UP files."""
    return hash_real_samples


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
