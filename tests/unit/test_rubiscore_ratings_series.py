"""The Rubiscore ratings parser over the WHOLE series of polls (A15a step 3).

The real data: the 87 polls of `GET /api/match/10000167312?locale=en-US` (Arsenal v Manchester
City, one per minute: run 20261129-165211 with 75 polls and run 20261129-181937 with 12), and the
two `_poll_match_detail_*.jsonl` manifests that hold the time, the HTTP status and the outcome of
each poll. Order and success come from the MANIFESTS, never from the file names.

What these tests add to `test_rubiscore_ratings_polls.py` (per file counts, time, memory) and
`test_rubiscore_ratings_parser.py` (single samples): the series as a whole. Counts and ratings
are read a second way, with a plain regular expression over the raw bytes, and compared with the
parser. Every number that is written into a test was read from the raw files by hand (the
comment says which file). The bounds are the observed values, not guesses.

The same helper functions are also run on a MADE UP folder (`tmp_path`, never under
tests/fixtures), so they are proven even where the real files are absent. Tests that need the
real polls skip, with a reason, when the manifests or the polls are not there. No test touches
the network. Nothing here writes to tests/fixtures.
"""

import hashlib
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
from fanfeed.domain.models import RATING_RANGE
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import PlayerRatingRecord
from fanfeed.sources.rubiscore.ratings_parser import parse_player_ratings

SAMPLES: Final = Path(__file__).resolve().parents[1] / "fixtures" / "rubiscore"
MANIFEST_PATTERN: Final = "_poll_match_detail_*.jsonl"
POLL_PATTERN: Final = "match_detail_poll_*.json"
FETCHED_AT: Final = datetime(2026, 12, 10, 10, 0, tzinfo=UTC)

# `{"playerId":900168,"teamId":66,"rating":6.54,"minutes":21,...`: the start of every
# `playerStats` entry in the polls (read by hand in the first poll). Group 3 is the rating text.
ENTRY: Final = re.compile(rb'\{"playerId":(\d+),"teamId":(\d+),"rating":([0-9.]+),"minutes":(\d+)')

# Read by hand from the raw polls (see the comments at each test); not computed by the tests.
POLLS_IN_SERIES: Final = 87
PLAYERS_PER_POLL: Final = 40
RATED_AT_START: Final = 22  # first poll, 16:52:12: 22 players with a rating other than 0
RATED_AT_MIDDLE: Final = 22  # the 44th poll, 17:35:12
RATED_AT_END: Final = 30  # the last poll, 18:30:37
OBSERVED_MINIMUM: Final = 5.57  # Bruno Guimaraes in match_detail_poll_20261129-174912.json
OBSERVED_MAXIMUM: Final = 8.2  # Erling Haaland in match_detail_poll_20261129-183037.json
# The range of the two earlier samples (A15a step 1 recorded these over two files, about ten
# minutes into the match). The whole series must contain it.
STEP_1_MINIMUM: Final = 5.89
STEP_1_MAXIMUM: Final = 6.95
# Between neighbouring polls the rated count never fell (observed over the 86 pairs: the largest
# fall is 0). A player who has played is not un-rated. The largest rise was 3 (at 17:50:12).
LARGEST_ALLOWED_FALL: Final = 0
LARGEST_OBSERVED_RISE: Final = 3

# Generous limits, far from the measured values (about 0.3 s and 2 MB for 87 polls) and far
# below the 512 MB host. They only catch a loop or a reader that keeps every poll alive.
TOTAL_SECONDS_LIMIT: Final = 120.0
PEAK_MEMORY_LIMIT_BYTES: Final = 128 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class ManifestPoll:
    """One `"type":"poll"` line of a manifest."""

    run: str
    n: int
    time_utc: str
    http_status: int
    outcome: str
    file: str
    size: int


@dataclass(frozen=True, slots=True)
class RawPlayer:
    """One `playerStats` entry read with the regular expression (no JSON decoding)."""

    player_id: int
    team_id: int
    rating: float
    minutes: int


@dataclass(frozen=True, slots=True)
class Poll:
    """A poll of the series: its manifest line, its bytes, the plain reading and the parse."""

    manifest: ManifestPoll
    body: bytes
    raw: tuple[RawPlayer, ...]
    result: ParseResult[PlayerRatingRecord]

    @property
    def rated(self) -> int:
        return sum(1 for player in self.raw if player.rating != 0)


def manifest_polls(folder: Path) -> list[ManifestPoll]:
    """Every poll line of every match data manifest, in TIME order (not file name order)."""
    polls: list[ManifestPoll] = []
    for manifest in sorted(folder.glob(MANIFEST_PATTERN)):
        for line in manifest.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row.get("type") != "poll":
                continue
            polls.append(
                ManifestPoll(
                    run=manifest.name,
                    n=int(row["n"]),
                    time_utc=str(row["time_utc"]),
                    http_status=int(row["http_status"]),
                    outcome=str(row["outcome"]),
                    file=str(row["file"]),
                    size=int(row["bytes"]),
                )
            )
    return sorted(polls, key=lambda poll: poll.time_utc)


def is_success(poll: ManifestPoll) -> bool:
    return poll.http_status == 200 and poll.outcome == "ok"


def raw_players(body: bytes) -> tuple[RawPlayer, ...]:
    """The `playerStats` entries of a poll by regular expression (a second way to read them)."""
    return tuple(
        RawPlayer(int(match[0]), int(match[1]), float(match[2]), int(match[3]))
        for match in ENTRY.findall(body)
    )


def response(body: bytes) -> RawResponse:
    return RawResponse(
        source=Source.RUBISCORE,
        url="https://made-up.invalid/api/match/1",
        status=200,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def load_series(folder: Path) -> list[Poll]:
    """Parse every SUCCESSFUL poll of the manifests, in time order. A failed poll is not parsed."""
    series: list[Poll] = []
    for entry in manifest_polls(folder):
        if not is_success(entry):
            continue
        body = (folder / entry.file).read_bytes()
        result = parse_player_ratings(response(body))
        series.append(Poll(entry, body, raw_players(body), result))
    return series


def hash_folder(folder: Path) -> dict[str, str]:
    """File name -> SHA-256 of every file in the folder (polls and manifests included)."""
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.iterdir())
        if path.is_file()
    }


def lineup_names(body: bytes) -> dict[int, str]:
    """`playerId` -> name for every player of `data.match.lineups` (JSON decoding)."""
    match = json.loads(body)["data"]["match"]
    names: dict[int, str] = {}
    for side in ("home", "away"):
        for group in ("starting", "subs"):
            for item in match["lineups"][side][group]:
                names[int(item["playerId"])] = str(item["name"])
    return names


def match_status(body: bytes) -> str:
    return str(json.loads(body)["data"]["match"]["status"])


# ----------------------------------------------------------------------------------------------
# The real series.
# ----------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def series() -> list[Poll]:
    entries = manifest_polls(SAMPLES)
    if not entries:
        pytest.skip(
            "the polling manifests (_poll_match_detail_*.jsonl) are not in tests/fixtures/rubiscore"
        )
    missing = [entry.file for entry in entries if not (SAMPLES / entry.file).is_file()]
    if missing:
        pytest.skip(f"{len(missing)} polling files named by the manifests are not in the folder")
    return load_series(SAMPLES)


def raw_by_id(poll: Poll) -> dict[int, RawPlayer]:
    return {player.player_id: player for player in poll.raw}


def test_the_manifests_show_87_successful_polls_in_two_runs(series: list[Poll]) -> None:
    # Read by hand: the two manifests have one run_start, 75 and 12 poll lines, one run_end each;
    # every poll line says http_status 200 and outcome "ok"; run_end says 0 blocked, 0 failed.
    entries = manifest_polls(SAMPLES)
    assert len(entries) == POLLS_IN_SERIES
    assert sorted({entry.run for entry in entries}) == [
        "_poll_match_detail_20261129-165211.jsonl",
        "_poll_match_detail_20261129-181937.jsonl",
    ]
    assert sorted({entry.http_status for entry in entries}) == [200]
    assert sorted({entry.outcome for entry in entries}) == ["ok"]
    assert all(is_success(entry) for entry in entries)
    assert len(series) == POLLS_IN_SERIES


def test_the_manifests_agree_with_the_polling_files(series: list[Poll]) -> None:
    on_disk = sorted(path.name for path in SAMPLES.glob(POLL_PATTERN))
    assert on_disk == sorted(poll.manifest.file for poll in series)
    for poll in series:
        assert len(poll.body) == poll.manifest.size, poll.manifest.file
    times = [poll.manifest.time_utc for poll in series]
    assert times == sorted(times)
    assert len(set(times)) == len(times)


def test_every_poll_parses_and_the_plain_counts_agree(series: list[Poll]) -> None:
    for poll in series:
        name = poll.manifest.file
        result = poll.result
        assert len(poll.raw) == PLAYERS_PER_POLL, name
        # Every entry is a record or a counted skip, and a rated entry is a record unless it has
        # no name (the open step 1 question): those are the "not in the lineups" warnings.
        assert len(result.records) + result.skipped == PLAYERS_PER_POLL, name
        nameless = sum(1 for line in result.warnings if "is not in the lineups" in line)
        assert len(result.records) + nameless == poll.rated, name
        assert len(result.warnings) == result.skipped, name


def test_the_rated_players_never_exceed_the_players_and_never_shrink(series: list[Poll]) -> None:
    rated = [poll.rated for poll in series]
    assert all(count <= PLAYERS_PER_POLL for count in rated)
    assert all(len(poll.result.records) <= poll.rated for poll in series)
    falls = [before - after for before, after in zip(rated, rated[1:], strict=False)]
    assert max(falls) <= LARGEST_ALLOWED_FALL
    assert -min(falls) == LARGEST_OBSERVED_RISE  # the largest rise, 23 to 26 at 17:50:12
    middle = rated[len(rated) // 2]
    assert (rated[0], middle, rated[-1]) == (RATED_AT_START, RATED_AT_MIDDLE, RATED_AT_END)
    assert sorted(set(rated)) == [22, 23, 26, 28, 30]


def test_the_records_follow_the_rated_count_with_the_nameless_players_left_out(
    series: list[Poll],
) -> None:
    # Hand-read: 17 records of 22 rated at the start (5 rated players have no name anywhere),
    # 24 records of 30 rated at the end (6 rated players have no name).
    counts = [len(poll.result.records) for poll in series]
    assert (counts[0], counts[len(counts) // 2], counts[-1]) == (17, 17, 24)
    assert all(after >= before for before, after in zip(counts, counts[1:], strict=False))


def test_the_series_minimum_and_maximum_are_the_observed_numbers(series: list[Poll]) -> None:
    ratings = [player.rating for poll in series for player in poll.raw if player.rating != 0]
    assert (min(ratings), max(ratings)) == (OBSERVED_MINIMUM, OBSERVED_MAXIMUM)
    records = [record.rating for poll in series for record in poll.result.records]
    assert (min(records), max(records)) == (OBSERVED_MINIMUM, OBSERVED_MAXIMUM)
    low, high = RATING_RANGE
    assert low <= OBSERVED_MINIMUM <= OBSERVED_MAXIMUM <= high
    # The whole match is wider than the two samples of step 1, which it contains.
    assert OBSERVED_MINIMUM < STEP_1_MINIMUM < STEP_1_MAXIMUM < OBSERVED_MAXIMUM


def test_the_minimum_and_the_maximum_were_read_by_hand_in_the_raw_text(series: list[Poll]) -> None:
    # match_detail_poll_20261129-174912.json (17:49:12): the lowest rating of the series,
    #   {"playerId":706081,"teamId":44,"rating":5.57,"minutes":59,"passes":28,"passesAccurate":23}
    low_poll = next(
        p for p in series if p.manifest.file == "match_detail_poll_20261129-174912.json"
    )
    assert raw_by_id(low_poll)[706081].rating == 5.57
    assert b'"playerId":706081,"teamId":44,"rating":5.57,"minutes":59' in low_poll.body
    # match_detail_poll_20261129-183037.json (the last poll): the highest rating,
    #   {"playerId":900168,"teamId":66,"rating":8.2,"minutes":90,"shots":4,"passes":20,...}
    last = series[-1]
    assert last.manifest.file == "match_detail_poll_20261129-183037.json"
    assert b'"playerId":900168,"teamId":66,"rating":8.2,"minutes":90' in last.body


# Hand-read: (player id, name, first poll rating, last poll rating), all from
# match_detail_poll_20261129-165212.json (first poll, 16:52:12) and
# match_detail_poll_20261129-183037.json (last poll, 18:30:37):
#   Haaland   first {"playerId":900168,"teamId":66,"rating":6.54,"minutes":21,...}
#             last  {"playerId":900168,"teamId":66,"rating":8.2,"minutes":90,...}
#   Havertz   first {"playerId":612372,"teamId":44,"rating":6.41,"minutes":21,...}
#             last  {"playerId":612372,"teamId":44,"rating":7.71,"minutes":90,...}
#   Raya      first {"playerId":774583,"teamId":44,"rating":7,"minutes":21,...}   (a WHOLE number)
#             last  {"playerId":774583,"teamId":44,"rating":6.73,"minutes":90,...}
#   Eze       first {"playerId":914645,"teamId":44,"rating":0,"minutes":0}        (not rated yet)
#             last  {"playerId":914645,"teamId":44,"rating":5.99,"minutes":32,...}
CHANGED_BY_HAND: Final = (
    (900168, "Erling Haaland", 6.54, 8.2),
    (612372, "Kai Havertz", 6.41, 7.71),
    (774583, "David Raya", 7.0, 6.73),
    (914645, "Eberechi Eze", 0.0, 5.99),
)


def test_players_whose_rating_changed_between_the_first_and_the_last_poll(
    series: list[Poll],
) -> None:
    first, last = series[0], series[-1]
    assert first.manifest.file == "match_detail_poll_20261129-165212.json"
    assert last.manifest.file == "match_detail_poll_20261129-183037.json"
    before, after = raw_by_id(first), raw_by_id(last)
    assert before.keys() == after.keys()
    changed = [pid for pid in before if before[pid].rating != after[pid].rating]
    assert len(changed) == 30  # by hand: 30 of 40 differ, the other 10 are 0 in both
    for player_id, name, early, late in CHANGED_BY_HAND:
        assert before[player_id].rating == early, name
        assert after[player_id].rating == late, name
        assert player_id in changed
    by_name_first = {r.player_name: r.rating for r in first.result.records}
    by_name_last = {r.player_name: r.rating for r in last.result.records}
    for _, name, early, late in CHANGED_BY_HAND:
        assert by_name_last[name] == late
        if early == 0:
            assert name not in by_name_first  # not rated: no record, not a record of 0
        else:
            assert by_name_first[name] == early


def test_a_whole_number_rating_becomes_a_float_record(series: list[Poll]) -> None:
    # The first poll has `"rating":7` (no decimal point) for Raya; step 1 had not seen one.
    first = series[0]
    assert b'"playerId":774583,"teamId":44,"rating":7,"minutes":21' in first.body
    raya = next(r for r in first.result.records if r.player_name == "David Raya")
    assert raya.rating == 7.0
    assert isinstance(raya.rating, float)


def test_a_player_who_never_played_keeps_rating_0_in_every_poll(series: list[Poll]) -> None:
    # Hand-read: Ben White (id 201898) is {"rating":0,"minutes":0} in the first and in the last
    # poll, and in every poll between.
    ben_white = 201898
    assert all(raw_by_id(poll)[ben_white].rating == 0 for poll in series)
    assert all(raw_by_id(poll)[ben_white].minutes == 0 for poll in series)
    assert all(
        record.source_player_id != str(ben_white)
        for poll in series
        for record in poll.result.records
    )
    assert all("Ben White" not in {r.player_name for r in p.result.records} for p in series)


def test_only_unrated_players_keep_one_rating_through_the_series(series: list[Poll]) -> None:
    kept = [
        player_id
        for player_id in raw_by_id(series[0])
        if len({raw_by_id(poll)[player_id].rating for poll in series}) == 1
    ]
    assert len(kept) == 10  # by hand: the 10 substitutes who never played
    assert all(raw_by_id(series[0])[player_id].rating == 0 for player_id in kept)
    # Every rated player's rating moved at least once: none stayed the same.
    assert 40 - len(kept) == 30


def test_a_zero_rating_with_minutes_above_zero_is_not_a_record(series: list[Poll]) -> None:
    # Hand-read, match_detail_poll_20261129-174912.json (17:49:12): three substitutes have just
    # come on and are {"rating":0,"minutes":1}: ids 659967, 914645, 7191903. Step 1 had never
    # seen a 0 with minutes above 0. One minute later (...-175012.json) they have 6.52, 6.3 and
    # 6.07 with "minutes":1.
    by_file = {poll.manifest.file: poll for poll in series}
    at_zero = by_file["match_detail_poll_20261129-174912.json"]
    for player_id in (659967, 914645, 7191903):
        assert (raw_by_id(at_zero)[player_id].rating, raw_by_id(at_zero)[player_id].minutes) == (
            0,
            1,
        )
    assert at_zero.rated == 23
    assert len(at_zero.result.records) == 17
    rated_next = by_file["match_detail_poll_20261129-175012.json"]
    assert [raw_by_id(rated_next)[pid].rating for pid in (659967, 914645, 7191903)] == [
        6.52,
        6.3,
        6.07,
    ]
    assert rated_next.rated == 26
    assert len(rated_next.result.records) == 20
    rated_names = {r.player_name for r in rated_next.result.records}
    assert {"Viktor Gyökeres", "Eberechi Eze", "Myles Lewis-Skelly"} <= rated_names


def test_the_player_list_does_not_change_so_the_parser_output_follows_the_ratings(
    series: list[Poll],
) -> None:
    # Observed: the same 40 `playerStats` ids in the same order in all 87 polls, and the same
    # lineups. So no player appears or goes; only the ratings (and the minutes) move.
    first_ids = [player.player_id for player in series[0].raw]
    assert len(first_ids) == len(set(first_ids)) == PLAYERS_PER_POLL
    assert all([p.player_id for p in poll.raw] == first_ids for poll in series)
    names = lineup_names(series[0].body)
    assert all(lineup_names(poll.body) == names for poll in series)
    assert len(names) == PLAYERS_PER_POLL  # 40 names, but 9 of them are not `playerStats` ids
    previous: set[str] = set()
    for poll in series:
        expected = {
            names[player.player_id]
            for player in poll.raw
            if player.rating != 0 and player.player_id in names
        }
        found = {record.player_name for record in poll.result.records}
        assert found == expected, poll.manifest.file
        assert len(found) == len(poll.result.records)
        assert previous <= found  # nobody drops out: the set only grows as substitutes get rated
        previous = found


def test_the_match_goes_from_live_to_full_time_at_the_last_four_polls(series: list[Poll]) -> None:
    statuses = [match_status(poll.body) for poll in series]
    assert statuses == ["live"] * 83 + ["ft"] * 4
    assert series[83].manifest.file == "match_detail_poll_20261129-182737.json"
    # Observed: ratings still moved after full time. Players whose rating differs between the
    # 83rd (last live) and 84th poll: 9; 84th and 85th: 0; 85th and 86th: 3; 86th and 87th: 0.
    ratings = [[player.rating for player in poll.raw] for poll in series]
    moved = [
        sum(a != b for a, b in zip(ratings[i], ratings[i + 1], strict=True)) for i in range(82, 86)
    ]
    assert moved == [9, 0, 3, 0]


def test_parsing_all_polls_in_one_go_stays_fast_and_small(series: list[Poll]) -> None:
    files = [SAMPLES / poll.manifest.file for poll in series]
    tracemalloc.start()
    started = time.perf_counter()
    try:
        records = 0
        for path in files:
            records += len(parse_player_ratings(response(path.read_bytes())).records)
        seconds = time.perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    # The numbers for docs/BUILD_LOG.md (run with `pytest -s` to see them).
    print(
        f"\nRubiscore series: {len(files)} polls, {records} records, {seconds:.3f} s, "
        f"peak {peak / 1024:.0f} KiB"
    )
    assert records == sum(len(poll.result.records) for poll in series)
    assert seconds < TOTAL_SECONDS_LIMIT
    assert peak < PEAK_MEMORY_LIMIT_BYTES


def test_reading_the_series_does_not_change_a_single_sample_file(series: list[Poll]) -> None:
    before = hash_folder(SAMPLES)
    load_series(SAMPLES)
    assert hash_folder(SAMPLES) == before
    assert any(name.endswith(".jsonl") for name in before)
    assert sum(1 for name in before if name.startswith("match_detail_poll_")) == POLLS_IN_SERIES


# ----------------------------------------------------------------------------------------------
# The same helpers on a MADE UP folder (proves the logic where the real files are absent).
# ----------------------------------------------------------------------------------------------


def _made_up_poll(ratings: list[float | int]) -> bytes:
    """MADE UP: an answer in the layout of the real polls, one player per rating."""
    stats = [
        {"playerId": 100 + i, "teamId": 11 if i % 2 else 22, "rating": r, "minutes": i}
        for i, r in enumerate(ratings)
    ]
    lineups: dict[str, dict[str, list[dict[str, object]]]] = {
        "home": {"starting": [], "subs": []},
        "away": {"starting": [], "subs": []},
    }
    for i in range(len(ratings)):
        side = "home" if i % 2 else "away"
        lineups[side]["starting"].append(
            {"playerId": 100 + i, "name": f"Made Up {i}", "num": i + 1, "pos": "M"}
        )
    match = {
        "eventId": 1,
        "home": {"teamId": 11, "name": "Made Up Home"},
        "away": {"teamId": 22, "name": "Made Up Away"},
        "lineups": lineups,
        "playerStats": stats,
        "status": "live",
    }
    return json.dumps({"ok": True, "data": {"match": match}}, separators=(",", ":")).encode()


def _write_manifest(folder: Path, rows: list[tuple[str, int, str, str]]) -> None:
    """MADE UP manifest: (time_utc, http_status, outcome, file name) per poll."""
    lines = [json.dumps({"type": "run_start", "time_utc": rows[0][0]})]
    for number, (time_utc, status, outcome, file) in enumerate(rows, start=1):
        size = len((folder / file).read_bytes()) if (folder / file).exists() else 0
        row = {
            "type": "poll",
            "n": number,
            "time_utc": time_utc,
            "http_status": status,
            "bytes": size,
            "file": file,
            "outcome": outcome,
        }
        lines.append(json.dumps(row))
    (folder / "_poll_match_detail_made_up.jsonl").write_text("\n".join(lines), encoding="utf-8")


def test_made_up_order_comes_from_the_manifest_and_a_failed_poll_is_not_parsed(
    tmp_path: Path,
) -> None:
    # File names are in the opposite order of the poll times, and one poll got a 403 (no file).
    (tmp_path / "match_detail_poll_b.json").write_bytes(_made_up_poll([6.0, 0, 6.5]))
    (tmp_path / "match_detail_poll_a.json").write_bytes(_made_up_poll([6.1, 6.2, 6.5]))
    _write_manifest(
        tmp_path,
        [
            ("2026-01-01T10:00:00.000Z", 200, "ok", "match_detail_poll_b.json"),
            ("2026-01-01T10:01:00.000Z", 403, "blocked", "match_detail_poll_gone.json"),
            ("2026-01-01T10:02:00.000Z", 200, "ok", "match_detail_poll_a.json"),
        ],
    )
    assert [p.file for p in manifest_polls(tmp_path)] == [
        "match_detail_poll_b.json",
        "match_detail_poll_gone.json",
        "match_detail_poll_a.json",
    ]
    loaded = load_series(tmp_path)
    assert [p.manifest.file for p in loaded] == [
        "match_detail_poll_b.json",
        "match_detail_poll_a.json",
    ]
    assert [p.rated for p in loaded] == [2, 3]
    assert [len(p.result.records) for p in loaded] == [2, 3]


def test_made_up_plain_reading_and_the_whole_number_rating(tmp_path: Path) -> None:
    body = _made_up_poll([7, 0, 6.25])
    players = raw_players(body)
    assert [(p.player_id, p.rating, p.minutes) for p in players] == [
        (100, 7.0, 0),
        (101, 0.0, 1),
        (102, 6.25, 2),
    ]
    records = parse_player_ratings(response(body)).records
    assert [r.rating for r in records] == [7.0, 6.25]
    assert [r.player_name for r in records] == ["Made Up 0", "Made Up 2"]
    (tmp_path / "a.json").write_bytes(body)
    before = hash_folder(tmp_path)
    (tmp_path / "a.json").read_bytes()
    assert hash_folder(tmp_path) == before
    assert lineup_names(body) == {100: "Made Up 0", 101: "Made Up 1", 102: "Made Up 2"}
