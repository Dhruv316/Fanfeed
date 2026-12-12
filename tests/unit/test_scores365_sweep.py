"""All-sample sweep of both 365Scores parsers (A17a step 4): offline.

`parse_scores365_fixtures` and `parse_scores365_live_state` are run over EVERY real sample the
A17 coverage table assigns to them (docs/BUILD_LOG.md, "A17 step 4 part 2b"):
- fixtures: the two day lists (a day list is the only form `parse_scores365_fixtures` reads);
- live state: the two day lists and the two game data answers (`/web/game/`).
Every other file is listed below as deliberately NOT parsed, with the reason. A file in neither
list fails the inventory test, so a future sample cannot be forgotten.

TRAP (step 1): the `/web/game/stats/` answers give a `startTime` 5 h 30 min earlier than the day
lists and the game data (cause UNVERIFIED). The coverage table gives them no parser, so no parser
is ever run on them here. They are only READ AS JSON (never parsed) to see their status values and
the score of the finished match.

The tests fill gaps: the per-sample counts, the hand-checked games, the made-up cases and the
mutation checks of steps 1 to 3 are in their own test files and are not repeated here.
"""

import hashlib
import json
import re
import socket
import statistics
import time
import tracemalloc
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord, LiveStateRecord
from fanfeed.sources.scores365.fixtures_parser import parse_scores365_fixtures
from fanfeed.sources.scores365.game_detail_reader import read_game_detail
from fanfeed.sources.scores365.games_reader import read_games
from fanfeed.sources.scores365.kickoff import start_time_to_utc
from fanfeed.sources.scores365.live_state_parser import parse_scores365_live_state
from fanfeed.sources.scores365.status_mapping import STATUS_TABLE, map_raw_status
from tests.unit.conftest import SCORES365_SAMPLES, hash_rubiscore_samples

DAY_LIVE = "live_list_na_20261129-092659.json"
DAY_FINISHED = "fixtures_na_20261211-103835.json"
GAME_LIVE = "match_detail_live_20261129-164915.json"
GAME_FINISHED = "match_detail_finished_20261211-103835.json"

Parser = Callable[[RawResponse], ParseResult[Any]]

# Which parsers run on which sample (the A17 coverage table).
FIXTURES_ON = (DAY_LIVE, DAY_FINISHED)
LIVE_STATE_ON = (DAY_LIVE, DAY_FINISHED, GAME_LIVE, GAME_FINISHED)
PARSED = tuple(dict.fromkeys(FIXTURES_ON + LIVE_STATE_ON))

NOT_PARSED: dict[str, str] = {
    ".gitkeep": "keeps the folder in git, not a sample",
    "_notes.md": "sample notes, not a response",
    "fixtures_na_20261211-104139.json": "LaLiga standings, not a day list",
    "unlabeled_unlabeled_20261129-092718.json": "Premier League standings",
    "unlabeled_unlabeled_20261129-092715.json": "catalogue of popular teams",
    "lineups_live_20261129-164927.json": "availability metrics, not a game or a lineup",
    "match_detail_live_20261129-164915-2.json": (
        "match statistics (D18); its startTime is 5 h 30 min early (TRAP)"
    ),
    "match_detail_live_20261129-164952.json": "news articles",
    "match_detail_finished_20261211-103835-2.json": (
        "match statistics (D18); its startTime is 5 h 30 min early (TRAP)"
    ),
    "match_detail_finished_20261211-104132.json": (
        "small statistics (D18); its startTime is 5 h 30 min early (TRAP)"
    ),
    "match_detail_finished_20261211-103836.json": "odds teaser holding two OTHER games",
    "match_detail_finished_20261211-103836-2.json": "play-by-play comments preview",
    "match_detail_finished_20261211-104008.json": "suggested games (other games, not a day list)",
}

# Samples on which a parser is EXPECTED to raise. None: all four assigned samples parse.
EXPECTED_TO_RAISE: frozenset[str] = frozenset()
# Raw (statusGroup, statusText) pairs that are deliberately NOT in the status table. None.
DELIBERATELY_UNKNOWN: frozenset[tuple[int, str]] = frozenset()

# Our two leagues, written here on purpose (not read from the request configuration), so the
# counts below are independent of the code under test.
LEAGUE_OF_COMPETITION = {"7": "premier-league", "11": "la-liga"}

# The finished match (4750769). The 5 and the 6 are in every sample that holds the game.
FINISHED_GAME = "4750769"
LIVE_GAME = "4741992"

# Far below the 512 MB host and far above what was measured, so the test cannot be flaky.
PEAK_LIMIT_BYTES = 64 * 1024 * 1024
TOTAL_SECONDS_LIMIT = 30.0
SINGLE_SECONDS_LIMIT = 10.0

# Raw text of a game head, e.g. `"id":4750769,"sportId":1,"competitionId":11,`. One per game.
GAME_HEAD = re.compile(r'"id":(\d+),"sportId":1,"competitionId":(\d+),')
RAW_STATUS_PAIR = re.compile(r'"statusGroup":(\d+),"statusText":"([^"]*)"')
FILE_STAMP = re.compile(r"_(\d{8})-(\d{6})")


@dataclass(frozen=True)
class Swept:
    """One assigned sample, parsed by every parser that applies to it."""

    name: str
    body: bytes
    raw: RawResponse
    game_count: int
    fixtures: ParseResult[FixtureRecord] | None
    live: ParseResult[LiveStateRecord]


def _path(name: str) -> Path:
    path = SCORES365_SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/scores365")
    return path


def _response(body: bytes, name: str = "sample") -> RawResponse:
    return RawResponse(
        source=Source.SCORES365,
        url=f"https://made-up.invalid/{name}",
        status=200,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=datetime(2026, 12, 12, 9, 0, tzinfo=UTC),
        elapsed_ms=0,
    )


def _all_json_files() -> list[Path]:
    return sorted(SCORES365_SAMPLES.glob("*.json"))


def _dicts(node: object) -> Iterator[dict[str, Any]]:
    """Every dict anywhere inside a decoded JSON value (a plain walk, no reader)."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _dicts(value)
    elif isinstance(node, list):
        for item in node:
            yield from _dicts(item)


def _raw_text_games(body: bytes) -> list[tuple[str, str]]:
    """(game id, competition id) of every game head found in the raw TEXT. No JSON, no reader."""
    return GAME_HEAD.findall(body.decode("utf-8"))


def _reader_game_count(name: str, response: RawResponse) -> int:
    if name in (GAME_LIVE, GAME_FINISHED):
        read_game_detail(response)  # a game data answer holds exactly one game
        return 1
    games = read_games(response)
    return len(games.entries) + games.skipped_markers


def _stamp(name: str) -> datetime:
    """The capture time written in the file name (UTC). `_notes.md` says the same."""
    found = FILE_STAMP.search(name)
    assert found is not None, name
    return datetime.strptime("".join(found.groups()), "%Y%m%d%H%M%S").replace(tzinfo=UTC)


def _fixtures_of(item: Swept) -> ParseResult[FixtureRecord]:
    assert item.fixtures is not None, item.name
    return item.fixtures


def _by_id(result: ParseResult[Any], match_id: str) -> Any:
    found = [record for record in result.records if record.match_id == match_id]
    assert len(found) == 1, (match_id, len(found))
    return found[0]


@pytest.fixture(scope="module")
def swept() -> dict[str, Swept]:
    """Every assigned sample, parsed once (a parse that raises fails the test that uses this)."""
    out: dict[str, Swept] = {}
    for name in PARSED:
        body = _path(name).read_bytes()
        raw = _response(body, name)
        out[name] = Swept(
            name=name,
            body=body,
            raw=raw,
            game_count=_reader_game_count(name, raw),
            fixtures=parse_scores365_fixtures(raw) if name in FIXTURES_ON else None,
            live=parse_scores365_live_state(raw),
        )
    return out


def _every_record(
    swept: dict[str, Swept],
) -> Iterator[tuple[str, str, FixtureRecord | LiveStateRecord, ParseResult[Any]]]:
    for name, item in swept.items():
        if item.fixtures is not None:
            for fixture in item.fixtures.records:
                yield name, "fixtures", fixture, item.fixtures
        for live in item.live.records:
            yield name, "live_state", live, item.live


# --- The inventory: no sample can be forgotten -------------------------------------------------


def test_every_sample_file_is_parsed_or_deliberately_not_parsed() -> None:
    on_disk = {path.name for path in SCORES365_SAMPLES.glob("*") if path.is_file()}
    if not any(name.endswith(".json") for name in on_disk):
        pytest.skip("no real 365Scores samples in tests/fixtures/scores365")
    assert not set(PARSED) & NOT_PARSED.keys()
    assert not on_disk - set(PARSED) - NOT_PARSED.keys(), "a new sample is in neither list"
    assert set(FIXTURES_ON) <= set(LIVE_STATE_ON)
    assert all(reason for reason in NOT_PARSED.values())


def test_the_statistics_samples_are_never_given_to_a_parser() -> None:
    # The TRAP of step 1: their startTime is 5 h 30 min early. They stay in NOT_PARSED.
    stats = {name for name, reason in NOT_PARSED.items() if "TRAP" in reason}
    assert stats == {
        "match_detail_live_20261129-164915-2.json",
        "match_detail_finished_20261211-103835-2.json",
        "match_detail_finished_20261211-104132.json",
    }
    assert not stats & set(PARSED)


def test_no_sample_is_expected_to_raise_and_every_listed_one_does(
    swept: dict[str, Swept],
) -> None:
    assert not EXPECTED_TO_RAISE & set(swept)  # all four assigned samples were parsed above
    for name in EXPECTED_TO_RAISE:
        raw = _response(_path(name).read_bytes(), name)
        with pytest.raises(SourceFormatError):
            parse_scores365_live_state(raw)


# --- Counts ------------------------------------------------------------------------------------


def test_records_plus_skipped_equal_the_reader_game_count_and_both_parsers_agree(
    swept: dict[str, Swept],
) -> None:
    rows = []
    for name, item in swept.items():
        assert item.game_count == len(_raw_text_games(item.body)), name  # independent count
        parsers: list[tuple[str, ParseResult[Any]]] = [("live_state", item.live)]
        if item.fixtures is not None:
            parsers.insert(0, ("fixtures", item.fixtures))
        for kind, result in parsers:
            assert len(result.records) + result.skipped == item.game_count, (name, kind)
            rows.append((name, kind, len(result.records), result.skipped, item.game_count))
        if item.fixtures is not None:
            # Same games, same configured leagues: the same records and the same skipped count.
            assert len(item.live.records) == len(item.fixtures.records), name
            assert item.live.skipped == item.fixtures.skipped, name
            fixture_ids = [record.match_id for record in item.fixtures.records]
            assert [record.match_id for record in item.live.records] == fixture_ids, name
    for row in rows:
        print("sweep row: sample={} parser={} records={} skipped={} games={}".format(*row))
    assert len(rows) == 6  # 2 day lists x 2 parsers + 2 game data x 1 parser


def test_per_league_counts_equal_an_independent_count_of_the_raw_text(
    swept: dict[str, Swept],
) -> None:
    # Counting method: a regular expression over the raw text finds each game head; the heads
    # whose competition id is 7 or 11 are counted per league. No JSON and no reader are used.
    expected = {
        DAY_LIVE: {"premier-league": 6, "la-liga": 4},
        DAY_FINISHED: {"la-liga": 1},
        GAME_LIVE: {"premier-league": 1},
        GAME_FINISHED: {"la-liga": 1},
    }
    for name, item in swept.items():
        heads = _raw_text_games(item.body)
        counted = Counter(
            LEAGUE_OF_COMPETITION[competition]
            for _, competition in heads
            if competition in LEAGUE_OF_COMPETITION
        )
        assert dict(counted) == expected[name], name
        ids = [game_id for game_id, competition in heads if competition in LEAGUE_OF_COMPETITION]
        assert item.live.skipped == len(heads) - len(ids), name
        assert [record.match_id for record in item.live.records] == ids, name
        if item.fixtures is not None:
            assert Counter(r.league_name for r in item.fixtures.records) == counted, name
            assert [r.match_id for r in item.fixtures.records] == ids, name
            assert {r.source_league_id for r in item.fixtures.records} <= set(LEAGUE_OF_COMPETITION)


# --- Invariants on ALL records of ALL samples ---------------------------------------------------


def test_every_record_of_every_sample_is_valid_and_aware_and_ties_back_to_its_body(
    swept: dict[str, Swept],
) -> None:
    total = 0
    for name, kind, record, result in _every_record(swept):
        total += 1
        where = (name, kind, record.match_id)
        assert type(record).model_validate(record.model_dump()) == record, where
        assert record.source is Source.SCORES365, where
        assert record.fetched_at == swept[name].raw.fetched_at, where
        assert record.fetched_at.utcoffset() == timedelta(0), where
        assert result.source is Source.SCORES365, where
        assert result.body_sha256 == hashlib.sha256(swept[name].body).hexdigest(), where
        if isinstance(record, FixtureRecord):
            assert record.kickoff.tzinfo is not None, where
            assert record.kickoff.utcoffset() == timedelta(0), where
    assert total == 10 + 1 + 10 + 1 + 1 + 1  # 2 fixture lists, 2 list live states, 2 games


def test_match_ids_are_non_empty_text_and_unique_within_each_response(
    swept: dict[str, Swept],
) -> None:
    for name, item in swept.items():
        results: list[ParseResult[Any]] = [item.live]
        if item.fixtures is not None:
            results.append(item.fixtures)
        for result in results:
            ids = [record.match_id for record in result.records]
            assert all(isinstance(i, str) and i.strip() and i.isdigit() for i in ids), name
            assert len(ids) == len(set(ids)), name


def test_every_status_is_mapped_and_agrees_with_its_raw_status_text(
    swept: dict[str, Swept],
) -> None:
    table = {(row.status_group, row.status_text): row.status for row in STATUS_TABLE}
    seen: Counter[str] = Counter()
    for name, kind, record, _ in _every_record(swept):
        where = (name, kind, record.match_id)
        assert isinstance(record.status, MatchStatus), where
        assert record.raw_status is not None, where
        group, _, text = record.raw_status.partition(":")
        assert table[(int(group), text)] is record.status, where
        assert map_raw_status(int(group), text).status is record.status, where
        seen[record.raw_status] += 1
    print("record statuses over all samples:", dict(sorted(seen.items())))
    # Only these appear in OUR leagues: the other rows of the table are in other leagues' games.
    assert set(seen) == {"2:Scheduled", "4:Final", "4:Ended", "3:1st Half"}


def test_states_carry_the_right_scores_and_minute_in_every_record(
    swept: dict[str, Swept],
) -> None:
    states: Counter[tuple[str, str]] = Counter()
    for name, kind, record, _ in _every_record(swept):
        where = (name, kind, record.match_id)
        states[(kind, record.status.value)] += 1
        scores = (record.home_score, record.away_score)
        if record.status in (MatchStatus.NOT_STARTED, MatchStatus.CANCELLED):
            assert scores == (None, None), where  # never 0
        else:
            assert all(type(score) is int and score >= 0 for score in scores), where
        if isinstance(record, LiveStateRecord):
            assert record.added_time is None, where  # no sample shows added time
            if record.status is MatchStatus.LIVE:
                assert record.minute is not None and record.minute > 0, where
            else:
                assert record.minute is None, where  # not started, half time, finished
        if record.status is MatchStatus.FINISHED:
            assert None not in scores, where
    # Fixtures: 9 not started (day list 11-29) and 2 finished (4750774 and 4750769).
    assert states[("fixtures", "not_started")] == 9
    assert states[("fixtures", "finished")] == 2
    # Live state: the same 11 from the two lists, plus the finished and the live game data.
    assert states[("live_state", "not_started")] == 9
    assert states[("live_state", "finished")] == 3
    assert states[("live_state", "live")] == 1
    assert sum(states.values()) == 24  # nothing half time, postponed or cancelled of ours


def test_the_live_state_equals_the_fixture_for_every_game_of_a_day_list(
    swept: dict[str, Swept],
) -> None:
    for name in FIXTURES_ON:
        fixtures, live = swept[name].fixtures, swept[name].live
        assert fixtures is not None
        for fixture in fixtures.records:
            state = _by_id(live, fixture.match_id)
            assert (state.status, state.raw_status) == (fixture.status, fixture.raw_status), name
            assert (state.home_score, state.away_score) == (
                fixture.home_score,
                fixture.away_score,
            ), name
            assert state.fetched_at == fixture.fetched_at, name


# --- Cross-sample consistency -----------------------------------------------------------------


def test_the_finished_game_agrees_between_the_day_list_and_the_game_data(
    swept: dict[str, Swept],
) -> None:
    fixture = _by_id(_fixtures_of(swept[DAY_FINISHED]), FINISHED_GAME)
    from_list = _by_id(swept[DAY_FINISHED].live, FINISHED_GAME)
    from_game = _by_id(swept[GAME_FINISHED].live, FINISHED_GAME)
    game = read_game_detail(swept[GAME_FINISHED].raw).game
    # Kickoff: the day list record and the game data's startTime give the same UTC instant.
    assert game.start_time is not None
    assert start_time_to_utc(game.start_time, 0) == fixture.kickoff
    assert fixture.kickoff == datetime(2026, 12, 6, 20, 0, tzinfo=UTC)  # worked out by hand
    # Teams: names and ids.
    assert game.home is not None and game.away is not None
    assert (game.home.name, game.away.name) == (fixture.home_team_name, fixture.away_team_name)
    assert (str(game.home.id), str(game.away.id)) == (
        fixture.home_source_team_id,
        fixture.away_source_team_id,
    )
    assert (fixture.home_team_name, fixture.away_team_name) == ("Atletico Madrid", "Real Betis")
    # State and score: the list and the game data say the same, 5 and 6 (external hint: 5-6).
    for record in (fixture, from_list, from_game):
        assert (record.home_score, record.away_score) == (5, 6)
        assert record.status is MatchStatus.FINISHED
    assert (from_list.status, from_list.raw_status) == (from_game.status, from_game.raw_status)
    assert (from_list.minute, from_game.minute) == (None, None)
    assert fixture.raw_status == "4:Ended"


def test_the_live_game_agrees_on_identity_and_kickoff_and_differs_only_by_capture_time(
    swept: dict[str, Swept],
) -> None:
    fixture = _by_id(_fixtures_of(swept[DAY_LIVE]), LIVE_GAME)
    from_list = _by_id(swept[DAY_LIVE].live, LIVE_GAME)
    from_game = _by_id(swept[GAME_LIVE].live, LIVE_GAME)
    game = read_game_detail(swept[GAME_LIVE].raw).game
    assert game.start_time is not None and game.home is not None and game.away is not None
    kickoff = start_time_to_utc(game.start_time, 0)
    assert kickoff == fixture.kickoff == datetime(2026, 11, 29, 16, 30, tzinfo=UTC)
    assert (game.home.name, game.away.name) == (fixture.home_team_name, fixture.away_team_name)
    assert (fixture.home_team_name, fixture.away_team_name) == ("Arsenal", "Manchester City")
    # The state differs, and the difference is the time between the two captures: the list was
    # taken at 09:26:59 UTC (before kickoff), the game data at 16:49:15 UTC (in play).
    listed_at, game_at = _stamp(DAY_LIVE), _stamp(GAME_LIVE)
    assert listed_at < kickoff < game_at
    assert (from_list.status, from_list.home_score, from_list.away_score, from_list.minute) == (
        MatchStatus.NOT_STARTED,
        None,
        None,
        None,
    )
    assert (from_game.status, from_game.home_score, from_game.away_score) == (
        MatchStatus.LIVE,
        0,
        0,
    )
    # The minute fits the clock: 19 min 15 s after kickoff at capture, minute 19 (rounded up).
    assert from_game.minute is not None
    elapsed_minutes = (game_at - kickoff).total_seconds() / 60
    assert from_game.minute - 1 <= elapsed_minutes <= from_game.minute + 1


def _holders_of(game_id: int) -> dict[str, tuple[object, object, object, object]]:
    """Every sample (read as JSON, never parsed) that holds this game with both teams' scores."""
    found: dict[str, tuple[object, object, object, object]] = {}
    for path in _all_json_files():
        for node in _dicts(json.loads(path.read_bytes())):
            home, away = node.get("homeCompetitor"), node.get("awayCompetitor")
            if node.get("id") == game_id and isinstance(home, dict) and isinstance(away, dict):
                where = (home.get("name"), home.get("score"), away.get("name"), away.get("score"))
                assert found.setdefault(path.name, where) == where, path.name
    return found


def test_the_finished_game_shows_5_and_6_in_every_sample_that_holds_it() -> None:
    holders = _holders_of(int(FINISHED_GAME))
    if not holders:
        pytest.skip("no 365Scores sample holds the finished game")
    # The two parsed samples, the three statistics and suggestions files that carry a one-game
    # list. The statistics are read as JSON only (TRAP: their startTime is not used).
    assert set(holders) >= {
        DAY_FINISHED,
        GAME_FINISHED,
        "match_detail_finished_20261211-103835-2.json",
        "match_detail_finished_20261211-104132.json",
        "match_detail_finished_20261211-104008.json",
    }
    # External hint, used only as a hint: the match ended Atletico Madrid 5, Real Betis 6.
    for name, where in holders.items():
        assert where == ("Atletico Madrid", 5.0, "Real Betis", 6.0), name


def test_the_statistics_start_time_is_the_known_trap_and_is_not_used_by_any_parser() -> None:
    # Found in step 1: the same game, 5 h 30 min earlier in the statistics answers.
    # Pinned here for the sweep: a parser never sees these files, so no record can carry it.
    stats = SCORES365_SAMPLES / "match_detail_finished_20261211-103835-2.json"
    game = _path(stats.name).read_bytes()
    listed = json.loads(_path(DAY_FINISHED).read_bytes())["games"]
    day_start = next(g["startTime"] for g in listed if g["id"] == int(FINISHED_GAME))
    stats_start = next(
        node["startTime"]
        for node in _dicts(json.loads(game))
        if node.get("id") == int(FINISHED_GAME) and "startTime" in node
    )
    gap = start_time_to_utc(day_start, 0) - start_time_to_utc(stats_start, 0)
    assert gap == timedelta(hours=5, minutes=30)
    assert stats.name in NOT_PARSED


# --- Raw statuses and the states no sample shows ---------------------------------------------


def _raw_status_pairs_by_walk() -> Counter[tuple[int, str]]:
    pairs: Counter[tuple[int, str]] = Counter()
    for path in _all_json_files():
        for node in _dicts(json.loads(path.read_bytes())):
            group, text = node.get("statusGroup"), node.get("statusText")
            if isinstance(group, int) and isinstance(text, str):
                pairs[(group, text)] += 1
    return pairs


def _raw_status_pairs_by_text() -> Counter[tuple[int, str]]:
    pairs: Counter[tuple[int, str]] = Counter()
    for path in _all_json_files():
        text = path.read_bytes().decode("utf-8")
        for group, label in RAW_STATUS_PAIR.findall(text):
            pairs[(int(group), label)] += 1
    return pairs


def test_every_raw_status_in_all_samples_is_in_the_table_or_deliberately_unknown() -> None:
    if not _all_json_files():
        pytest.skip("no real 365Scores samples in tests/fixtures/scores365")
    by_walk = _raw_status_pairs_by_walk()
    assert by_walk == _raw_status_pairs_by_text()  # two simple methods, same answer
    in_table = {(row.status_group, row.status_text) for row in STATUS_TABLE}
    assert set(by_walk) <= in_table | DELIBERATELY_UNKNOWN, set(by_walk) - in_table
    assert set(by_walk) == in_table  # and no row of the table is without a sample
    print("distinct raw status pairs over all samples (pair: count):")
    for pair, count in sorted(by_walk.items()):
        print(f"  {pair[0]} {pair[1]!r}: {count}")
    assert sum(by_walk.values()) == 365  # one pair per game object, as step 1 counted


# What no sample shows (observed absence; the meaning of every state is UNVERIFIED).
UNOBSERVED_STATES = (
    "postponed, abandoned, suspended, delayed, interrupted, awarded, walkover",
    "extra time (any period or break) and a penalty shoot-out in progress",
    "added time on the game clock",
    "not started, half time and 2nd half in GAME DATA (the day list shows them)",
    "any statusId other than 3 (Ended) and 6 (1st Half) on a game; 8 only on an event",
    "any statusGroup other than 2, 3 and 4",
    "a live, half-time or cancelled game of Premier League or LaLiga in a day list",
    "a finished Premier League game",
)


def test_the_states_no_sample_shows_are_really_absent() -> None:
    files = _all_json_files()
    if not files:
        pytest.skip("no real 365Scores samples in tests/fixtures/scores365")
    seen = _raw_status_pairs_by_walk()
    texts = " | ".join(text for _, text in seen).lower()
    for word in ("postpone", "abandon", "suspend", "delay", "interrupt", "extra", "award"):
        assert word not in texts, word
    assert [text for _, text in seen if "penalt" in text.lower()] == ["After Penalties"]
    assert {group for group, _ in seen} == {2, 3, 4}
    # MatchStatus members with no row in the table.
    mapped = {row.status for row in STATUS_TABLE}
    assert set(MatchStatus) - mapped == {MatchStatus.POSTPONED, MatchStatus.ABANDONED}
    # Game data (the two answers with a top-level `game`): statuses and statusId seen.
    game_statuses: set[tuple[int, str]] = set()
    status_ids: set[int] = set()
    for name in (GAME_LIVE, GAME_FINISHED):
        game = json.loads(_path(name).read_bytes())["game"]
        game_statuses.add((game["statusGroup"], game["statusText"]))
        status_ids.add(game["statusId"])
    assert game_statuses == {(3, "1st Half"), (4, "Ended")}
    assert status_ids == {3, 6}
    # Games of OUR leagues in the day lists: only Scheduled, Final and Ended, no live game.
    ours: Counter[tuple[int, str]] = Counter()
    for name in FIXTURES_ON:
        for game in json.loads(_path(name).read_bytes())["games"]:
            if str(game["competitionId"]) in LEAGUE_OF_COMPETITION:
                ours[(game["statusGroup"], game["statusText"])] += 1
    assert set(ours) == {(2, "Scheduled"), (4, "Final"), (4, "Ended")}
    print("states no sample shows:")
    for line in UNOBSERVED_STATES:
        print(f"  - {line}")
    assert len(UNOBSERVED_STATES) == 8


# --- Time, memory, network, determinism, samples unchanged ----------------------------------


def _run_all(bodies: dict[str, bytes]) -> list[ParseResult[Any]]:
    results: list[ParseResult[Any]] = []
    for name, body in bodies.items():
        raw = _response(body, name)
        if name in FIXTURES_ON:
            results.append(parse_scores365_fixtures(raw))
        results.append(parse_scores365_live_state(raw))
    return results


def test_parsing_all_assigned_samples_is_small_and_fast() -> None:
    bodies = {name: _path(name).read_bytes() for name in PARSED}
    tracemalloc.start()
    started = time.perf_counter()
    results = _run_all(bodies)
    seconds = time.perf_counter() - started
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert len(results) == 6
    print(f"all samples, both parsers: {seconds * 1000:.1f} ms, peak {peak / 1e6:.2f} MB")
    assert peak < PEAK_LIMIT_BYTES
    assert seconds < TOTAL_SECONDS_LIMIT


def test_the_largest_sample_is_small_and_fast_for_each_parser() -> None:
    sizes = {name: len(_path(name).read_bytes()) for name in PARSED}
    largest = max(sizes, key=lambda name: sizes[name])
    assert largest == DAY_LIVE  # 215,977 bytes
    raw = _response(_path(largest).read_bytes(), largest)
    parsers: dict[str, Parser] = {
        "parse_scores365_fixtures": parse_scores365_fixtures,
        "parse_scores365_live_state": parse_scores365_live_state,
    }
    for label, parse in parsers.items():
        times = []
        for _ in range(5):
            started = time.perf_counter()
            parse(raw)
            times.append(time.perf_counter() - started)
        tracemalloc.start()
        parse(raw)
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        median = statistics.median(times)
        print(
            f"largest sample {largest} ({sizes[largest]} B), {label}: "
            f"median {median * 1000:.2f} ms of 5, peak {peak / 1e6:.2f} MB"
        )
        assert peak < PEAK_LIMIT_BYTES, label
        assert max(times) < SINGLE_SECONDS_LIMIT, label


def test_the_parsers_never_touch_the_network_and_give_equal_output_for_equal_input() -> None:
    bodies = {name: _path(name).read_bytes() for name in PARSED}
    network = AssertionError("a parser tried to use the network")
    with (
        patch.object(socket.socket, "connect", side_effect=network) as connect,
        patch.object(socket, "getaddrinfo", side_effect=network) as lookup,
    ):
        first = _run_all(bodies)
        second = _run_all(dict(bodies))
    assert connect.call_count == 0 and lookup.call_count == 0
    assert first == second
    assert [len(result.records) for result in first] == [10, 10, 1, 1, 1, 1]


def test_the_real_samples_are_unchanged_by_the_sweep() -> None:
    before = hash_rubiscore_samples(SCORES365_SAMPLES)
    if not before:
        pytest.skip("no real 365Scores samples in tests/fixtures/scores365")
    _run_all({name: _path(name).read_bytes() for name in PARSED})
    assert hash_rubiscore_samples(SCORES365_SAMPLES) == before
