"""The REAL 365Scores samples are never changed by the tests (A17 step 1).

The session guard `scores365_sample_guard` (tests/unit/conftest.py) hashes every file in
tests/fixtures/scores365, `_notes.md` and any polling files included, before the session and
again after it. If any hash differs, the session ends with an error. These tests check that the
guard sees the real files. No test here touches the network or writes to the samples folder.
"""

import pytest

from tests.unit.conftest import SCORES365_SAMPLES

SHA256_HEX_LENGTH = 64


def test_the_guard_holds_a_hash_for_every_real_sample(
    scores365_sample_guard: dict[str, str],
) -> None:
    if not any(name.endswith(".json") for name in scores365_sample_guard):
        pytest.skip(
            "no real 365Scores samples in tests/fixtures/scores365: nothing to protect. "
            "The guard starts working by itself once the owner's samples are in the folder."
        )
    assert "_notes.md" in scores365_sample_guard
    on_disk = {path.name for path in SCORES365_SAMPLES.iterdir() if path.is_file()}
    assert set(scores365_sample_guard) == on_disk
    for digest in scores365_sample_guard.values():
        assert len(digest) == SHA256_HEX_LENGTH


def test_the_guard_covers_the_game_data_samples(scores365_sample_guard: dict[str, str]) -> None:
    detail = [name for name in scores365_sample_guard if name.startswith("match_detail_")]
    if not detail:
        pytest.skip("no match_detail_* samples in tests/fixtures/scores365 yet")
    assert any(name.startswith("match_detail_live_") for name in detail)
    assert any(name.startswith("match_detail_finished_") for name in detail)
