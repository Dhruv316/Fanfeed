"""The Rubiscore raw ratings reader on ALL the polling files of the match data (A15 step 2).

The polling files are the real answers of `GET /api/match/10000167312?locale=en-US`, one per
minute (`match_detail_poll_*.json`, 87 of them per `_notes.md`: 75 from 16:52:12 and 12 from
18:19:38, second half to full time). THEY WERE NOT IN THE PROJECT that this build was made from
(the zip held 6 samples and `_notes.md`), so the real-poll tests below are skipped there, with a
reason, and have NEVER RUN against real polls. On a machine that has the files they run.

What is asserted, from plain facts that need no knowledge of the polls:
- every file parses and none raises;
- per file, the entry count equals two plain counts of the raw text (no JSON decoding);
- positions are 0, 1, 2... and every entry has a side;
- the player count per poll is stable, or the files whose count differs are listed in
  `EXPLAINED_COUNT_CHANGES` (empty: nothing is explained yet; a change must be reported);
- the total time and the peak memory of parsing all of them stay far below a generous limit.

The same checking code is run on a MADE UP folder (`tmp_path`, never under tests/fixtures), so
the logic of these tests is proven even while the real files are absent. The printed summary
(`-s`) gives the numbers for docs/BUILD_LOG.md.
"""

import json
import re
import time
import tracemalloc
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.rubiscore.ratings_reader import read_raw_rating_entries

SAMPLES: Final = Path(__file__).resolve().parents[1] / "fixtures" / "rubiscore"
POLL_PATTERN: Final = "match_detail_poll_*.json"
FETCHED_AT: Final = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
ENTRY_START: Final = re.compile(rb'\{"playerId":\d+,"teamId":\d+,"rating":')

# File name -> the player count that the file is known to have, for polls whose count differs
# from the others and whose difference was explained in docs/BUILD_LOG.md. Empty on purpose.
EXPLAINED_COUNT_CHANGES: Final[dict[str, int]] = {}

# Generous limits, far from the measured values and far below the 512 MB host: one 24 KB poll
# parses in a few milliseconds and well under 1 MB, so 87 polls need a fraction of a second.
# A reader that kept every poll in memory, or looped on a poll, would still trip these.
TOTAL_SECONDS_LIMIT: Final = 120.0
PEAK_MEMORY_LIMIT_BYTES: Final = 128 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class PollSummary:
    """What parsing a folder of polls showed. `counts` is file name -> entries read."""

    counts: dict[str, int]
    skipped_markers: int
    seconds: float
    peak_bytes: int


def _response(body: bytes) -> RawResponse:
    return RawResponse(
        source=Source.RUBISCORE,
        url="https://made-up.invalid/api/match/1",
        status=200,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def _plain_counts(body: bytes) -> tuple[int, int]:
    """Two plain counts of the entries in the raw bytes (as in the sample test)."""
    by_pattern = len(ENTRY_START.findall(body))
    start = body.index(b'"playerStats":[') + len(b'"playerStats":[')
    return by_pattern, body[start : body.index(b"]", start)].count(b"{")


def poll_files(folder: Path) -> list[Path]:
    """The polling files of `folder`, oldest first (the time is in the file name)."""
    return sorted(folder.glob(POLL_PATTERN))


def parse_all(files: list[Path]) -> PollSummary:
    """Read, count and parse every file one after the other, checking each one on the way.

    Time and peak memory cover the whole loop (reading each file included); only one poll is
    alive at a time. Any file that raises, or whose count differs from the plain counts, fails.
    """
    counts: dict[str, int] = {}
    skipped = 0
    tracemalloc.start()
    started = time.perf_counter()
    try:
        for path in files:
            body = path.read_bytes()
            result = read_raw_rating_entries(_response(body))
            by_pattern, by_braces = _plain_counts(body)
            assert len(result.entries) == by_pattern == by_braces, path.name
            assert [e.position for e in result.entries] == list(range(len(result.entries)))
            assert all(e.team_side in ("home", "away") for e in result.entries), path.name
            counts[path.name] = len(result.entries)
            skipped += result.skipped_markers
        seconds = time.perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return PollSummary(counts=counts, skipped_markers=skipped, seconds=seconds, peak_bytes=peak)


def unexplained_count_changes(counts: dict[str, int]) -> dict[str, int]:
    """The files whose count is not the count of the first file and not explained."""
    if not counts:
        return {}
    first = next(iter(counts.values()))
    return {
        name: count
        for name, count in counts.items()
        if count != first and EXPLAINED_COUNT_CHANGES.get(name) != count
    }


# ----------------------------------------------------------------------------------------------
# The real polling files.
# ----------------------------------------------------------------------------------------------


def _real_polls() -> list[Path]:
    files = poll_files(SAMPLES)
    if not files:
        pytest.skip(
            "the polling files (match_detail_poll_*.json) are not in tests/fixtures/rubiscore: "
            "they were not in the inputs of A15 step 2 (the project zip held 6 samples)"
        )
    return files


def test_every_real_poll_parses_and_none_raises() -> None:
    files = _real_polls()
    summary = parse_all(files)
    assert len(summary.counts) == len(files)
    assert all(count > 0 for count in summary.counts.values())


def test_the_real_poll_player_count_is_stable_or_explained() -> None:
    summary = parse_all(_real_polls())
    changed = unexplained_count_changes(summary.counts)
    distinct = sorted(set(summary.counts.values()))
    assert not changed, f"the player count changes between polls ({distinct}): report it: {changed}"


def test_parsing_all_real_polls_stays_fast_and_small() -> None:
    files = _real_polls()
    summary = parse_all(files)
    # The numbers for docs/BUILD_LOG.md (run with `pytest -s` to see them).
    print(
        f"\nRubiscore polls: {len(files)} files, {sum(summary.counts.values())} entries, "
        f"{summary.skipped_markers} markers, {summary.seconds:.3f} s, "
        f"peak {summary.peak_bytes / 1024:.0f} KiB, counts {sorted(set(summary.counts.values()))}"
    )
    assert summary.seconds < TOTAL_SECONDS_LIMIT
    assert summary.peak_bytes < PEAK_MEMORY_LIMIT_BYTES


# ----------------------------------------------------------------------------------------------
# The same checks on a MADE UP folder (proves the logic of the tests above).
# ----------------------------------------------------------------------------------------------


def _made_up_poll(player_count: int) -> bytes:
    """MADE UP: an answer in the layout of the sample with `player_count` players."""
    stats = [
        {"playerId": 100 + i, "teamId": 11 if i % 2 else 22, "rating": 6.5, "minutes": i}
        for i in range(player_count)
    ]
    match = {
        "home": {"teamId": 11},
        "away": {"teamId": 22},
        "playerStats": stats,
    }
    return json.dumps({"ok": True, "data": {"match": match}}, separators=(",", ":")).encode()


def _write_made_up_folder(folder: Path, counts: list[int]) -> list[Path]:
    for index, count in enumerate(counts):
        (folder / f"match_detail_poll_made_up_{index:03d}.json").write_bytes(_made_up_poll(count))
    (folder / "live_list_poll_made_up.json").write_bytes(b"MADE UP, not a match poll")
    return poll_files(folder)


def test_made_up_polls_are_found_oldest_first_and_other_files_are_left_out(tmp_path: Path) -> None:
    files = _write_made_up_folder(tmp_path, [4, 4, 4])
    assert [path.name for path in files] == [
        "match_detail_poll_made_up_000.json",
        "match_detail_poll_made_up_001.json",
        "match_detail_poll_made_up_002.json",
    ]


def test_made_up_stable_polls_pass_and_are_measured(tmp_path: Path) -> None:
    summary = parse_all(_write_made_up_folder(tmp_path, [6, 6, 6, 6]))
    assert list(summary.counts.values()) == [6, 6, 6, 6]
    assert unexplained_count_changes(summary.counts) == {}
    assert summary.seconds < TOTAL_SECONDS_LIMIT
    assert 0 < summary.peak_bytes < PEAK_MEMORY_LIMIT_BYTES


def test_made_up_count_change_is_found_unless_explained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    summary = parse_all(_write_made_up_folder(tmp_path, [6, 6, 5, 6]))
    changed = unexplained_count_changes(summary.counts)
    assert changed == {"match_detail_poll_made_up_002.json": 5}
    monkeypatch.setitem(EXPLAINED_COUNT_CHANGES, "match_detail_poll_made_up_002.json", 5)
    assert unexplained_count_changes(summary.counts) == {}


def test_made_up_poll_that_cannot_be_read_fails_the_check(tmp_path: Path) -> None:
    files = _write_made_up_folder(tmp_path, [3, 3])
    files[1].write_bytes(b'{"ok":true,"data":{"match":null}}')
    with pytest.raises(SourceFormatError, match="format changed"):
        parse_all(files)
    assert not tracemalloc.is_tracing()
