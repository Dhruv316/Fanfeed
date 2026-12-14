"""The REAL Flashscore fixtures samples are never changed by the tests (A07 step 1).

The session guard `real_sample_guard` (tests/unit/conftest.py) hashes every `fixtures_*` file and
`_notes.md` in tests/fixtures/flashscore before the session and again after it. If any hash
differs, the session ends with an error. The tests here check the guard itself. Files made in
`tmp_path` are MADE UP.
"""

from collections.abc import Callable
from pathlib import Path

import pytest

from tests.unit.conftest import FLASHSCORE_SAMPLES, hash_other_flashscore_samples

SampleHasher = Callable[[Path], dict[str, str]]
SHA256_HEX_LENGTH = 64


def test_the_guard_holds_a_hash_for_every_real_sample(real_sample_guard: dict[str, str]) -> None:
    if not real_sample_guard:
        pytest.skip(
            "no real fixtures_* samples in tests/fixtures/flashscore yet: nothing to protect. "
            "The guard starts working by itself once the owner's samples are in the folder."
        )
    names = set(real_sample_guard)
    assert "_notes.md" in names
    assert any(name.startswith("fixtures_") for name in names)
    for digest in real_sample_guard.values():
        assert len(digest) == SHA256_HEX_LENGTH


def test_other_sample_kinds_are_not_guarded_by_name(
    tmp_path: Path, sample_hasher: SampleHasher
) -> None:
    (tmp_path / "fixtures_na_made_up.html").write_text("MADE UP", encoding="utf-8")
    (tmp_path / "_notes.md").write_text("MADE UP", encoding="utf-8")
    (tmp_path / "match_detail_live_made_up.json").write_text("MADE UP", encoding="utf-8")
    assert set(sample_hasher(tmp_path)) == {"fixtures_na_made_up.html", "_notes.md"}


def test_the_hash_changes_when_a_made_up_sample_changes(
    tmp_path: Path, sample_hasher: SampleHasher
) -> None:
    sample = tmp_path / "fixtures_na_made_up.json"
    sample.write_text("MADE UP one", encoding="utf-8")
    before = sample_hasher(tmp_path)
    assert sample_hasher(tmp_path) == before
    sample.write_text("MADE UP two", encoding="utf-8")
    assert sample_hasher(tmp_path) != before


def test_a_missing_folder_gives_no_hashes(tmp_path: Path, sample_hasher: SampleHasher) -> None:
    assert sample_hasher(tmp_path / "does_not_exist") == {}


def test_the_guards_together_cover_every_flashscore_file(
    real_sample_guard: dict[str, str],
    match_detail_sample_guard: dict[str, str],
    other_flashscore_sample_guard: dict[str, str],
) -> None:
    if not real_sample_guard:
        pytest.skip("no real samples in tests/fixtures/flashscore: nothing to protect")
    on_disk = {path.name for path in FLASHSCORE_SAMPLES.iterdir() if path.is_file()}
    guards = (real_sample_guard, match_detail_sample_guard, other_flashscore_sample_guard)
    assert {name for guard in guards for name in guard} == on_disk
    assert sum(len(guard) for guard in guards) == len(on_disk)


def test_a_change_to_a_made_up_live_list_is_seen(tmp_path: Path) -> None:
    sample = tmp_path / "live_list_made_up.txt"
    sample.write_text("MADE UP one", encoding="utf-8")
    before = hash_other_flashscore_samples(tmp_path)
    assert set(before) == {sample.name}
    sample.write_text("MADE UP two", encoding="utf-8")
    assert hash_other_flashscore_samples(tmp_path) != before
