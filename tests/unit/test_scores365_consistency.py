"""365Scores consistency checks between events, lineups and the A17a parsers (A17b step 4).

Offline. Every sample the A17 coverage table (docs/BUILD_LOG.md, "A17 step 4 part 2b") assigns to
`parse_scores365_match_events` and `parse_scores365_lineups` is run through both: the two game
data answers, the FINISHED game 4750769 (Atletico Madrid v Real Betis) and the LIVE game 4741992
(Arsenal v Manchester City). Every other file is listed below as deliberately NOT parsed, with the
reason. A file in neither list fails the inventory test, so a future sample cannot be forgotten.

The tests fill gaps that steps 1 to 3 left: the per-sample counts, hand-checked records and
made-up cases are in `test_scores365_events_parser.py` and `test_scores365_lineups_parser.py`.

Independent evidence used here (plain `json.loads`, never the readers or parsers):
- the lineup member's own `substitution` object (`playerId` is the player who WENT OFF, `time` the
  minute): it is read only here, the lineup record does not carry it;
- `eventType` ids and `extraPlayers` of the raw events, to tell if the source gave an assist.
"""

import hashlib
import json
import socket
import time
import tracemalloc
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import LineupRole, Source
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import (
    CardRecord,
    EventRecord,
    FixtureRecord,
    GoalRecord,
    LineupEntryRecord,
    SubstitutionRecord,
)
from fanfeed.sources.scores365.events_parser import parse_scores365_match_events
from fanfeed.sources.scores365.fixtures_parser import parse_scores365_fixtures
from fanfeed.sources.scores365.lineups_parser import parse_scores365_lineups
from fanfeed.sources.scores365.live_state_parser import parse_scores365_live_state
from tests.unit.conftest import SCORES365_SAMPLES, hash_rubiscore_samples

FINISHED = "match_detail_finished_20261211-103835.json"
LIVE = "match_detail_live_20261129-164915.json"
DAY_FINISHED = "fixtures_na_20261211-103835.json"
DAY_LIVE = "live_list_na_20261129-092659.json"

# The A17 coverage table: both parsers apply to the two game data answers, and to nothing else.
EVENTS_ON = (FINISHED, LIVE)
LINEUPS_ON = (FINISHED, LIVE)
PARSED = tuple(dict.fromkeys(EVENTS_ON + LINEUPS_ON))

# Day lists hold games only: used here as the A17a side of the cross-parser check (never parsed
# for events or lineups).
DAY_LIST_OF = {FINISHED: DAY_FINISHED, LIVE: DAY_LIVE}

NOT_PARSED: dict[str, str] = {
    ".gitkeep": "keeps the folder in git, not a sample",
    "_notes.md": "sample notes, not a response",
    DAY_LIVE: "a day list: games only, no events or lineups (A17 coverage table)",
    DAY_FINISHED: "a day list: games only, no events or lineups (A17 coverage table)",
    "fixtures_na_20261211-104139.json": "LaLiga standings, not a game",
    "unlabeled_unlabeled_20261129-092718.json": "Premier League standings",
    "unlabeled_unlabeled_20261129-092715.json": "catalogue of popular teams",
    "lineups_live_20261129-164927.json": "availability metrics, not a game or a lineup",
    "match_detail_live_20261129-164915-2.json": "match statistics (D18), no events or lineups",
    "match_detail_live_20261129-164952.json": "news articles",
    "match_detail_finished_20261211-103835-2.json": "match statistics (D18)",
    "match_detail_finished_20261211-104132.json": "small statistics (D18)",
    "match_detail_finished_20261211-103836.json": "odds teaser holding two OTHER games",
    "match_detail_finished_20261211-103836-2.json": "play-by-play comments preview",
    "match_detail_finished_20261211-104008.json": "suggested games (other games)",
}

# Mismatches between events and lineups that were looked at and EXPLAINED, keyed by the text the
# test builds. None: the sweep found no mismatch. A new one fails the test until it is explained
# (a source quirk, an own goal, a name written differently) or the parser bug is fixed.
EXPLAINED_MISMATCHES: dict[str, str] = {}

# The bound on an event minute used by these tests. It is a sanity bound, NOT a rule of the
# source: A17c will document the bound it hardens with (90 + 30 extra time + added time).
MINUTE_BOUND = 130

# Far below the 512 MB host and far above what was measured, so the tests cannot be flaky.
PEAK_LIMIT_BYTES = 64 * 1024 * 1024
TOTAL_SECONDS_LIMIT = 30.0
SINGLE_SECONDS_LIMIT = 10.0

SIDES = ("homeCompetitor", "awayCompetitor")


@dataclass(frozen=True)
class Swept:
    """One assigned sample: the raw body, both parser results and the raw JSON."""

    name: str
    body: bytes
    raw: RawResponse
    top: dict[str, Any]
    events: ParseResult[EventRecord]
    lineups: ParseResult[LineupEntryRecord]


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


def _load(name: str) -> tuple[bytes, RawResponse]:
    body = _path(name).read_bytes()
    return body, _response(body, name)


@pytest.fixture(scope="module")
def swept() -> dict[str, Swept]:
    out: dict[str, Swept] = {}
    for name in PARSED:
        body, raw = _load(name)
        top = json.loads(body)
        out[name] = Swept(
            name=name,
            body=body,
            raw=raw,
            top=top,
            events=parse_scores365_match_events(raw),
            lineups=parse_scores365_lineups(raw),
        )
    return out


def _game(item: Swept) -> dict[str, Any]:
    game = item.top["game"]
    assert isinstance(game, dict)
    return game


def _match_id(item: Swept) -> str:
    return str(_game(item)["id"])


def _results(item: Swept) -> Iterator[tuple[str, ParseResult[Any]]]:
    yield "events", item.events
    yield "lineups", item.lineups


def _name_of(item: Swept, side: str) -> str:
    name = _game(item)[side]["name"]
    assert isinstance(name, str)
    return name


def _find_in_lineup(
    lineups: tuple[LineupEntryRecord, ...], team: str, source_id: str | None, name: str
) -> LineupEntryRecord | None:
    """The lineup entry of `team` for a player: by source player id when both sides have one,
    otherwise by exact name."""
    for entry in lineups:
        if entry.team_name != team:
            continue
        if source_id is not None and entry.source_player_id is not None:
            if entry.source_player_id == source_id:
                return entry
        elif entry.player_name == name:
            return entry
    return None


def _came_on_in_raw(item: Swept) -> set[tuple[str, str, str, int]]:
    """(team name, player on id, player off id, minute) for every lineup member that carries a
    `substitution` object, read from the raw JSON. `substitution.playerId` is the player off."""
    out: set[tuple[str, str, str, int]] = set()
    for side in SIDES:
        competitor = _game(item)[side]
        for member in competitor.get("lineups", {}).get("members", []):
            sub = member.get("substitution")
            if sub is not None:
                out.add(
                    (competitor["name"], str(member["id"]), str(sub["playerId"]), int(sub["time"]))
                )
    return out


def _sub_events(item: Swept) -> list[SubstitutionRecord]:
    return [r for r in item.events.records if isinstance(r, SubstitutionRecord)]


# --- The inventory: no sample can be forgotten -------------------------------------------------


def test_every_sample_file_is_parsed_or_deliberately_not_parsed() -> None:
    on_disk = {path.name for path in SCORES365_SAMPLES.glob("*") if path.is_file()}
    if not any(name.endswith(".json") for name in on_disk):
        pytest.skip("no real 365Scores samples in tests/fixtures/scores365")
    assert not set(PARSED) & NOT_PARSED.keys()
    assert not on_disk - set(PARSED) - NOT_PARSED.keys(), "a new sample is in neither list"
    assert set(EVENTS_ON) == set(LINEUPS_ON)
    assert all(reason for reason in NOT_PARSED.values())


def test_sweep_rows_records_plus_skipped_equal_the_raw_entries(swept: dict[str, Swept]) -> None:
    for name, item in swept.items():
        game = _game(item)
        raw_events = len(game["events"])
        raw_members = sum(len(game[side]["lineups"]["members"]) for side in SIDES)
        assert len(item.events.records) + item.events.skipped == raw_events, name
        assert len(item.lineups.records) + item.lineups.skipped == raw_members, name
        for parser, result in _results(item):
            print(
                f"sweep row: sample={name} parser={parser} records={len(result.records)} "
                f"skipped={result.skipped}"
            )
    for name in NOT_PARSED:
        print(f"sweep row: sample={name} parser=none: not parsed: {NOT_PARSED[name]}")
    assert len(swept) == 2


# --- Events versus lineups ---------------------------------------------------------------------


def test_events_versus_lineups_report_every_mismatch(swept: dict[str, Swept]) -> None:
    mismatches: dict[str, str] = {}
    checked = Counter[str]()
    for name, item in swept.items():
        lineups = item.lineups.records

        def check(
            position: int,
            kind: str,
            team: str,
            source_id: str | None,
            player: str,
            *,
            name: str = name,
            lineups: tuple[LineupEntryRecord, ...] = lineups,
        ) -> LineupEntryRecord | None:
            checked[kind] += 1
            found = _find_in_lineup(lineups, team, source_id, player)
            where = f"{name} event {position} ({kind}, {team})"
            if found is None:
                mismatches[where] = "the player is not in the lineup of the same team"
            elif found.player_name != player:
                mismatches[where] = "same source id, but the name differs between event and lineup"
            return found

        for position, event in enumerate(item.events.records):
            if isinstance(event, GoalRecord):
                check(position, "goal", event.team_name, event.source_player_id, event.player_name)
                if event.assist_player_name is not None:
                    check(
                        position,
                        "assist",
                        event.team_name,
                        event.assist_source_player_id,
                        event.assist_player_name,
                    )
            elif isinstance(event, CardRecord):
                check(position, "card", event.team_name, event.source_player_id, event.player_name)
            elif isinstance(event, SubstitutionRecord):
                on = check(
                    position,
                    "player on",
                    event.team_name,
                    event.player_on_source_id,
                    event.player_on_name,
                )
                check(
                    position,
                    "player off",
                    event.team_name,
                    event.player_off_source_id,
                    event.player_off_name,
                )
                where = f"{name} event {position} (substitution, {event.team_name})"
                if on is not None and on.role is not LineupRole.BENCH:
                    mismatches[where + " on"] = "the player coming on is not a bench player"
    for where, why in sorted(mismatches.items()):
        print(f"events vs lineups mismatch: {where}: {why}")
    print(f"events vs lineups checked: {dict(checked)}; mismatches: {len(mismatches)}")
    assert {
        key: value for key, value in mismatches.items() if key not in EXPLAINED_MISMATCHES
    } == {}
    assert checked["goal"] == 11 and checked["card"] == 4  # goals 11 (finished); cards 2 + 2
    assert checked["player on"] == checked["player off"] == 9


def test_substitutions_match_the_lineup_members_that_came_on(swept: dict[str, Swept]) -> None:
    # Every bench player who came on (the raw lineup `substitution` object) is the "player on"
    # of exactly one substitution event with the same player off and the same minute, and every
    # substitution event is explained by one such member.
    for name, item in swept.items():
        from_lineups = _came_on_in_raw(item)
        from_events = {
            (e.team_name, e.player_on_source_id, e.player_off_source_id, e.minute)
            for e in _sub_events(item)
        }
        assert len(from_events) == len(_sub_events(item)), name  # no event counted twice
        assert from_events == from_lineups, name
    assert len(_came_on_in_raw(swept[FINISHED])) == 9  # 5 + 4, counted from the raw JSON
    assert _came_on_in_raw(swept[LIVE]) == set()


def test_every_substituted_off_player_started_or_came_on(swept: dict[str, Swept]) -> None:
    for name, item in swept.items():
        came_on = {(team, on) for team, on, _, _ in _came_on_in_raw(item)}
        for event in _sub_events(item):
            off = _find_in_lineup(
                item.lineups.records, event.team_name, event.player_off_source_id, "?"
            )
            assert off is not None, (name, event.player_off_name)
            starter = off.role is LineupRole.STARTER
            assert starter or (event.team_name, off.source_player_id) in came_on, (
                name,
                event.player_off_name,
            )


def test_a_player_comes_on_only_once_and_never_goes_off_before_coming_on(
    swept: dict[str, Swept],
) -> None:
    for name, item in swept.items():
        subs = _sub_events(item)
        ons = [(e.team_name, e.player_on_source_id) for e in subs]
        offs = [(e.team_name, e.player_off_source_id) for e in subs]
        assert len(set(ons)) == len(ons), name
        assert len(set(offs)) == len(offs), name
        assert not set(ons) & set(offs) or all(
            # a bench player may come on and later go off only AFTER his own minute
            _minute_on(subs, key) <= _minute_off(subs, key)
            for key in set(ons) & set(offs)
        ), name


def _minute_on(subs: list[SubstitutionRecord], key: tuple[str, str | None]) -> int:
    return next(e.minute for e in subs if (e.team_name, e.player_on_source_id) == key)


def _minute_off(subs: list[SubstitutionRecord], key: tuple[str, str | None]) -> int:
    return next(e.minute for e in subs if (e.team_name, e.player_off_source_id) == key)


# --- Cross-parser agreement with A17a ----------------------------------------------------------


def _fixture_of(item: Swept) -> FixtureRecord:
    day_list = DAY_LIST_OF[item.name]
    _, raw = _load(day_list)
    found = [r for r in parse_scores365_fixtures(raw).records if r.match_id == _match_id(item)]
    assert len(found) == 1, (item.name, day_list)
    return found[0]


def test_team_names_equal_the_fixture_record_of_the_same_game(swept: dict[str, Swept]) -> None:
    for name, item in swept.items():
        fixture = _fixture_of(item)
        assert fixture.match_id == _match_id(item)
        teams = {fixture.home_team_name, fixture.away_team_name}
        assert {r.team_name for r in item.lineups.records} == teams, name
        assert {r.team_name for r in item.events.records} <= teams, name
        assert {_name_of(item, "homeCompetitor"), _name_of(item, "awayCompetitor")} == teams
        # The fixture names are accepted as the caller names (they must equal the payload ones).
        again_events = parse_scores365_match_events(
            item.raw,
            home_team_name=fixture.home_team_name,
            away_team_name=fixture.away_team_name,
        )
        again_lineups = parse_scores365_lineups(
            item.raw,
            home_team_name=fixture.home_team_name,
            away_team_name=fixture.away_team_name,
        )
        assert again_events == item.events, name
        assert again_lineups == item.lineups, name
        # Home and away stay the right way round: the home lineup is the first block of records.
        home_count = sum(r.team_name == fixture.home_team_name for r in item.lineups.records)
        assert [r.team_name for r in item.lineups.records[:home_count]] == [
            fixture.home_team_name
        ] * home_count, name


def test_goal_events_per_team_equal_the_live_state_score(swept: dict[str, Swept]) -> None:
    # No own goal is in the samples, so a goal event counts for the team named on the event.
    for name, item in swept.items():
        fixture = _fixture_of(item)
        live = parse_scores365_live_state(item.raw)
        assert len(live.records) == 1, name
        state = live.records[0]
        goals = Counter(r.team_name for r in item.events.records if isinstance(r, GoalRecord))
        assert state.home_score is not None and state.away_score is not None, name
        assert goals[fixture.home_team_name] == state.home_score, name
        assert goals[fixture.away_team_name] == state.away_score, name
    finished = parse_scores365_live_state(swept[FINISHED].raw).records[0]
    # 5 and 6 are the sample's own score; the owner's hint (Atletico Madrid 5, Real Betis 6)
    # is an EXTERNAL HINT only, and agrees.
    assert (finished.home_score, finished.away_score) == (5, 6)


# --- Invariants on all records -----------------------------------------------------------------


def test_every_record_validates_and_is_timezone_aware(swept: dict[str, Swept]) -> None:
    total = 0
    for name, item in swept.items():
        for parser, result in _results(item):
            assert result.fetched_at.utcoffset() is not None
            assert result.fetched_at.utcoffset() == UTC.utcoffset(None), (name, parser)
            assert len(result.body_sha256) == 64
            assert result.body_sha256 == hashlib.sha256(item.body).hexdigest(), (name, parser)
            for record in result.records:
                again = type(record).model_validate(record.model_dump())
                assert again == record, (name, parser)
                assert record.source is Source.SCORES365
                assert record.fetched_at == item.raw.fetched_at
                assert record.fetched_at.tzinfo is not None
                assert record.fetched_at.utcoffset() == UTC.utcoffset(None)
                for value in record.model_dump().values():
                    if isinstance(value, datetime):
                        assert value.tzinfo is not None and value.utcoffset() is not None
                assert record.match_id == _match_id(item)
                total += 1
    assert total == 22 + 46 + 2 + 40


def _ids(record: EventRecord | LineupEntryRecord) -> list[str | None]:
    if isinstance(record, GoalRecord):
        return [record.source_player_id, record.assist_source_player_id]
    if isinstance(record, CardRecord | LineupEntryRecord):
        return [record.source_player_id]
    return [record.player_on_source_id, record.player_off_source_id]


def test_source_player_ids_are_non_empty_text(swept: dict[str, Swept]) -> None:
    seen = 0
    for item in swept.values():
        for record in (*item.events.records, *item.lineups.records):
            for source_id in _ids(record):
                if source_id is not None:
                    assert isinstance(source_id, str)
                    assert source_id.strip() == source_id != ""
                    seen += 1
    assert seen > 0
    # Every lineup entry and every event record of the real samples has its player id.
    for item in swept.values():
        assert all(r.source_player_id for r in item.lineups.records)
        for event in item.events.records:
            if isinstance(event, SubstitutionRecord):
                assert event.player_on_source_id and event.player_off_source_id
            else:
                assert event.source_player_id


def test_no_lineup_player_appears_twice_for_a_team(swept: dict[str, Swept]) -> None:
    for name, item in swept.items():
        by_id = Counter((r.team_name, r.source_player_id) for r in item.lineups.records)
        by_name = Counter((r.team_name, r.player_name) for r in item.lineups.records)
        assert max(by_id.values()) == 1, name
        assert max(by_name.values()) == 1, name


def test_event_minutes_are_within_the_bound_and_the_largest_is_reported(
    swept: dict[str, Swept],
) -> None:
    largest = 0
    for item in swept.values():
        for record in item.events.records:
            assert 0 <= record.minute <= MINUTE_BOUND
            largest = max(largest, record.minute)
    print(f"largest event minute seen: {largest} (test bound {MINUTE_BOUND}, A17c documents it)")
    assert largest == 90  # finished sample: 90+5 and 90+9 (added time is separate)
    assert (
        max((r.added_time or 0) for r in swept[FINISHED].events.records) == 9
    )  # 90+9, the last goal


def test_an_assist_exists_only_when_the_source_gave_one(swept: dict[str, Swept]) -> None:
    for name, item in swept.items():
        # Raw goal entries in file order: type 1 with sub type 1 (field goal) or 3 (penalty).
        raw_goals = [
            e
            for e in _game(item)["events"]
            if e["eventType"]["id"] == 1 and e["eventType"].get("subTypeId") in (1, 3)
        ]
        goals = [r for r in item.events.records if isinstance(r, GoalRecord)]
        assert len(goals) == len(raw_goals), name
        for record, raw in zip(goals, raw_goals, strict=True):
            extra = raw.get("extraPlayers")
            gave = bool(extra)
            assert (record.assist_player_name is not None) == gave, (name, raw.get("order"))
            assert (record.assist_source_player_id is not None) == gave, (name, raw.get("order"))
            if gave:
                assert record.assist_source_player_id == str(extra[0])


# --- Network, determinism, samples unchanged ----------------------------------------------------


def test_both_parsers_never_touch_the_network_and_are_deterministic(
    swept: dict[str, Swept],
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("a parser reached for the network")

    with (
        patch.object(socket.socket, "connect", side_effect=refuse) as connect,
        patch.object(socket, "getaddrinfo", side_effect=refuse) as lookup,
    ):
        for item in swept.values():
            assert parse_scores365_match_events(item.raw) == item.events
            assert parse_scores365_lineups(item.raw) == item.lineups
    assert connect.call_count == 0
    assert lookup.call_count == 0


def test_the_real_samples_are_unchanged_by_the_parsers() -> None:
    if not any(SCORES365_SAMPLES.glob("*.json")):
        pytest.skip("no real 365Scores samples in tests/fixtures/scores365")
    before = hash_rubiscore_samples(SCORES365_SAMPLES)
    for name in PARSED:
        _, raw = _load(name)
        parse_scores365_match_events(raw)
        parse_scores365_lineups(raw)
    assert hash_rubiscore_samples(SCORES365_SAMPLES) == before


# --- Time and memory ---------------------------------------------------------------------------


def test_time_and_memory_of_all_samples_and_of_the_largest(swept: dict[str, Swept]) -> None:
    raws = [(item.name, item.raw, len(item.body)) for item in swept.values()]  # loaded before
    for _, raw, _ in raws:  # warm-up: imports and caches are not what is measured
        parse_scores365_match_events(raw)
        parse_scores365_lineups(raw)

    tracemalloc.start()
    started = time.perf_counter()
    kept: list[ParseResult[Any]] = []
    for _, raw, _ in raws:
        kept.append(parse_scores365_match_events(raw))
        kept.append(parse_scores365_lineups(raw))
    total_seconds = time.perf_counter() - started
    _, total_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert sum(len(result.records) for result in kept) == 22 + 46 + 2 + 40

    largest_name, largest_raw, largest_bytes = max(raws, key=lambda row: row[2])
    tracemalloc.start()
    started = time.perf_counter()
    parse_scores365_match_events(largest_raw)
    parse_scores365_lineups(largest_raw)
    single_seconds = time.perf_counter() - started
    _, single_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    print(
        f"time and memory: all {len(raws)} samples, both parsers: {total_seconds * 1000:.2f} ms, "
        f"peak {total_peak / 1024:.0f} KiB (tracemalloc)"
    )
    print(
        f"time and memory: largest sample {largest_name} ({largest_bytes} bytes), both parsers: "
        f"{single_seconds * 1000:.2f} ms, peak {single_peak / 1024:.0f} KiB (tracemalloc)"
    )
    assert total_seconds < TOTAL_SECONDS_LIMIT
    assert single_seconds < SINGLE_SECONDS_LIMIT
    assert total_peak < PEAK_LIMIT_BYTES
    assert single_peak < PEAK_LIMIT_BYTES
    assert largest_name == FINISHED
