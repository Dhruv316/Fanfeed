"""The REAL samples in tests/fixtures/<source>/ can be listed and replayed without changing them
(A06b-2a). This file only reads them. It never writes in tests/fixtures.

A source with no real sample yet is SKIPPED with a reason; that is not a pass. The test starts
checking on its own as soon as the owner's samples are in the folder.
"""

import hashlib
from pathlib import Path

import pytest

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.models import FetchRequest
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.sample_listing import latest_sample, list_samples

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def snapshot(folder: Path) -> dict[str, tuple[str, int, int]]:
    """Path -> (sha256, size, modification time in ns) of EVERY file under `folder`: the real
    samples, the notes, the made-up tool files, everything."""
    result: dict[str, tuple[str, int, int]] = {}
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            stat = path.stat()
            with path.open("rb") as handle:
                digest = hashlib.file_digest(handle, "sha256").hexdigest()
            result[path.relative_to(folder).as_posix()] = (digest, stat.st_size, stat.st_mtime_ns)
    return result


def test_the_fixtures_folder_and_the_three_source_folders_exist() -> None:
    assert FIXTURES.is_dir()
    for source in Source:
        assert (FIXTURES / source.value).is_dir(), f"missing folder tests/fixtures/{source.value}"


def test_listing_the_real_samples_changes_nothing() -> None:
    before = snapshot(FIXTURES)
    for source in Source:
        samples = list_samples(FIXTURES, source)
        everything = list_samples(FIXTURES, source, include_polling=True)
        assert set(samples) <= set(everything)
        for sample in everything:
            assert sample.source is source and sample.path.parent == FIXTURES / source.value
            assert not sample.name.startswith(("HANDMADE_", "_"))
        latest = latest_sample(FIXTURES, source)
        assert (latest is None) == (samples == ())
    assert snapshot(FIXTURES) == before


@pytest.mark.parametrize("source", list(Source), ids=lambda source: source.value)
async def test_one_real_sample_of_each_source_is_replayed_unchanged(source: Source) -> None:
    latest = latest_sample(FIXTURES, source)
    if latest is None:
        pytest.skip(
            f"no real sample in tests/fixtures/{source.value} yet (polling samples do not count): "
            "nothing to replay. The check runs by itself once the owner's samples are there."
        )
    before = snapshot(FIXTURES)
    fetcher = ReplayFetcher(FIXTURES, source, ReplaySelection(file_name=latest.name))
    response = await fetcher.fetch(
        FetchRequest(source=source, url="https://example.invalid/replayed-sample")
    )
    await fetcher.aclose()
    assert response.source is source and response.status == 200
    assert response.body == latest.path.read_bytes()
    assert hashlib.sha256(response.body).hexdigest() == before[f"{source.value}/{latest.name}"][0]
    assert response.fetched_at == latest.taken_at and response.fetched_at.utcoffset() is not None
    assert response.headers == {"content-type": latest.content_type}
    assert snapshot(FIXTURES) == before
