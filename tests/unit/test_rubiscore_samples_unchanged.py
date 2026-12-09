"""The REAL Rubiscore samples are never changed by the tests (A15 step 1).

The session guard `rubiscore_sample_guard` (tests/unit/conftest.py) hashes every file in
tests/fixtures/rubiscore, polling files and `_notes.md` included, before the session and again
after it. If any hash differs, the session ends with an error. Files made in `tmp_path` are
MADE UP.
"""

from pathlib import Path

import pytest

from tests.unit.conftest import hash_rubiscore_samples

SHA256_HEX_LENGTH = 64


def test_the_guard_holds_a_hash_for_every_real_sample(
    rubiscore_sample_guard: dict[str, str],
) -> None:
    if not rubiscore_sample_guard:
        pytest.skip("no real samples in tests/fixtures/rubiscore: nothing to protect")
    assert "_notes.md" in rubiscore_sample_guard
    assert any(name.startswith("match_detail_") for name in rubiscore_sample_guard)
    for digest in rubiscore_sample_guard.values():
        assert len(digest) == SHA256_HEX_LENGTH


def test_the_guard_covers_the_polling_files(rubiscore_sample_guard: dict[str, str]) -> None:
    polls = [name for name in rubiscore_sample_guard if "_poll_" in name]
    if not polls:
        pytest.skip(
            "the polling files (match_detail_poll_*, live_list_poll_*, _poll_*.jsonl) are not "
            "in tests/fixtures/rubiscore: they were not in the inputs of A15 step 1"
        )
    assert any(name.startswith("match_detail_poll_") for name in polls)
    assert any(name.endswith(".jsonl") for name in polls)


def test_the_hasher_sees_every_kind_of_file(tmp_path: Path) -> None:
    for name in ("_notes.md", "match_detail_poll_made_up.json", "_poll_made_up.jsonl", "a.html"):
        (tmp_path / name).write_text("MADE UP", encoding="utf-8")
    assert set(hash_rubiscore_samples(tmp_path)) == {
        "_notes.md",
        "match_detail_poll_made_up.json",
        "_poll_made_up.jsonl",
        "a.html",
    }


def test_the_hash_changes_when_a_made_up_sample_changes(tmp_path: Path) -> None:
    sample = tmp_path / "live_list_poll_made_up.json"
    sample.write_text("MADE UP one", encoding="utf-8")
    before = hash_rubiscore_samples(tmp_path)
    assert hash_rubiscore_samples(tmp_path) == before
    sample.write_text("MADE UP two", encoding="utf-8")
    assert hash_rubiscore_samples(tmp_path) != before


def test_a_missing_folder_gives_no_hashes(tmp_path: Path) -> None:
    assert hash_rubiscore_samples(tmp_path / "does_not_exist") == {}
