"""A14 step 1: event keys of the REAL events of both sources. Offline, samples are only read.

Flashscore: the finished match Atletico Madrid v Betis (22 events) and the live match Arsenal v
Manchester City (1 event). 365Scores: the same finished match (game 4750769, 22 events) and the
live game 4741992 (2 events kept, 2 skipped by the parser). The internal match ids and team ids
below are MADE UP; the parsers and the samples are real.

The independent counts use plain `json.loads` and never the parsers: the number of incidents that
carry an incident id (Flashscore) and the number of raw events with any id-like key (365Scores).
"""

import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from fanfeed.domain.enums import EventType, Source
from fanfeed.matching.name_key import name_key
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.events_parser import parse_match_events
from fanfeed.sources.records import CardRecord, EventRecord, GoalRecord, SubstitutionRecord
from fanfeed.sources.scores365.events_parser import parse_scores365_match_events
from fanfeed.validate.event_identity import (
    event_dedupe_keys,
    uses_incident_id,
)
from fanfeed.validate.event_update_types import MatchContext
from tests.unit.conftest import FIXTURES, FLASHSCORE_SAMPLES, SCORES365_SAMPLES

FETCHED_AT = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
FS_FINISHED = "lineups_finished_20261207-105333.json"
FS_LIVE = "match_detail_live_20261129-164504.json"
S365_FINISHED = "match_detail_finished_20261211-103835.json"
S365_LIVE = "match_detail_live_20261129-164915.json"

# name -> (source match id, home name, away name, expected events kept)
FLASHSCORE = {
    FS_FINISHED: ("tUkaf7Sj", "Atl. Madrid", "Betis", 22),
    FS_LIVE: ("Y1N6nuy1", "Arsenal", "Manchester City", 1),
}
SCORES365 = {S365_FINISHED: 22, S365_LIVE: 2}
FLASHSCORE_KINDS = {"EventIncidentGoal", "EventIncidentYellowCard", "EventIncidentSubstitutionIn"}


def _read(folder: Path, name: str) -> bytes:
    path = folder / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from {folder.relative_to(FIXTURES.parent)}")
    return path.read_bytes()


def _response(source: Source, body: bytes) -> RawResponse:
    return RawResponse(
        source=source,
        url="https://made-up.invalid/sample",
        status=200,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def _flashscore(name: str) -> tuple[MatchContext, list[EventRecord]]:
    source_match, home, away, _ = FLASHSCORE[name]
    result = parse_match_events(
        _response(Source.FLASHSCORE, _read(FLASHSCORE_SAMPLES, name)),
        match_id=source_match,
        home_team_name=home,
        away_team_name=away,
    )
    context = MatchContext(f"internal-{name}", "t-home", "t-away", home, away)
    return context, list(result.records)


def _scores365(name: str) -> tuple[MatchContext, list[EventRecord]]:
    body = _read(SCORES365_SAMPLES, name)
    game = json.loads(body)["game"]
    context = MatchContext(
        f"internal-{name}",
        "t-home",
        "t-away",
        game["homeCompetitor"]["name"],
        game["awayCompetitor"]["name"],
    )
    result = parse_scores365_match_events(_response(Source.SCORES365, body))
    return context, list(result.records)


def _all_real() -> list[tuple[str, MatchContext, list[EventRecord]]]:
    found = [(name, *_flashscore(name)) for name in FLASHSCORE]
    return found + [(name, *_scores365(name)) for name in SCORES365]


def _canon(parts: list[str]) -> str:
    return "".join(f"{len(part)}:{part}" for part in parts)


def _expected_key(context: MatchContext, record: EventRecord, ordinal: int) -> str:
    """The key rebuilt here from the documented rules, with its own code path."""
    if record.source is Source.FLASHSCORE:
        parts = ["I", context.match_id, "flashscore", str(record.source_event_id)]
    else:
        if isinstance(record, GoalRecord):
            first = record.player_name
            second = record.assist_player_name or ""
        elif isinstance(record, CardRecord):
            first, second = record.player_name, ""
        else:
            assert isinstance(record, SubstitutionRecord)
            first, second = record.player_on_name, record.player_off_name
        side = "home" if record.team_name == context.home_team_name else "away"
        parts = [
            "N",
            context.match_id,
            record.source.value,
            record.type.value,
            side,
            str(record.minute),
            "" if record.added_time is None else str(record.added_time),
            name_key(first),
            name_key(second),
            str(ordinal),
        ]
    return "v1:" + hashlib.sha256(_canon(parts).encode("utf-8")).hexdigest()


def _hash_tree(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


# ------------------------------------------------------------------ the keys


@pytest.mark.parametrize("name", [*FLASHSCORE, *SCORES365])
def test_every_real_event_gets_a_unique_key_and_a_second_run_gives_the_same_keys(name: str) -> None:
    load = _flashscore if name in FLASHSCORE else _scores365
    context, records = load(name)
    expected = FLASHSCORE[name][3] if name in FLASHSCORE else SCORES365[name]
    assert len(records) == expected
    keys = event_dedupe_keys(context, records)
    assert len(keys) == len(records)
    assert len(set(keys)) == len(keys)
    assert all(key.startswith("v1:") and len(key) == 67 for key in keys)
    again_context, again_records = load(name)
    assert event_dedupe_keys(again_context, again_records) == keys


def test_the_keys_follow_the_documented_form_per_source_and_kind() -> None:
    for name, context, records in _all_real():
        keys = event_dedupe_keys(context, records)
        seen: Counter[tuple[object, ...]] = Counter()
        for key, record in zip(keys, records, strict=True):
            identical = (
                record.type,
                record.team_name,
                record.minute,
                record.added_time,
                getattr(record, "player_name", None),
                getattr(record, "player_on_name", None),
            )
            seen[identical] += 1
            assert key == _expected_key(context, record, seen[identical]), name
            assert uses_incident_id(record.source, record.type) == (
                record.source is Source.FLASHSCORE
            )


def test_the_same_real_match_under_two_sources_has_no_key_in_common() -> None:
    fs_context, fs_records = _flashscore(FS_FINISHED)
    _, s_records = _scores365(S365_FINISHED)
    # The SAME internal match id for both sources; only the names are each source's own.
    s_context = MatchContext(
        fs_context.match_id, "t-home", "t-away", "Atletico Madrid", "Real Betis"
    )
    fs_keys = set(event_dedupe_keys(fs_context, fs_records))
    s_keys = set(event_dedupe_keys(s_context, s_records))
    assert len(fs_keys) == len(s_keys) == 22
    assert fs_keys.isdisjoint(s_keys)


# ------------------------------------------------------------------ incident id evidence


def _flashscore_raw_incidents(name: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []

    def walk(node: object) -> None:
        if isinstance(node, dict):
            kind = node.get("__typename")
            incident = node.get("incident")
            if isinstance(kind, str) and kind in FLASHSCORE_KINDS and isinstance(incident, dict):
                found.append(incident)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(json.loads(_read(FLASHSCORE_SAMPLES, name)))
    return found


@pytest.mark.parametrize("name", list(FLASHSCORE))
def test_flashscore_events_carrying_an_incident_id_equal_the_independent_count(name: str) -> None:
    _, records = _flashscore(name)
    raw = _flashscore_raw_incidents(name)
    with_id = [item for item in raw if isinstance(item.get("id"), str) and item["id"]]
    assert len(with_id) == len(raw) == len(records)
    assert sum(1 for record in records if record.source_event_id is not None) == len(with_id)
    assert {record.source_event_id for record in records} == {item["id"] for item in with_id}
    assert {record.type for record in records} <= set(EventType)


def test_the_finished_flashscore_match_has_22_events_all_with_an_incident_id() -> None:
    _, records = _flashscore(FS_FINISHED)
    counts = Counter(record.type for record in records)
    assert counts == {EventType.GOAL: 11, EventType.CARD: 2, EventType.SUBSTITUTION: 9}
    assert all(record.source_event_id for record in records)


@pytest.mark.parametrize("name", list(SCORES365))
def test_365scores_events_carry_no_incident_id_by_an_independent_count(name: str) -> None:
    _, records = _scores365(name)
    raw_events = json.loads(_read(SCORES365_SAMPLES, name))["game"]["events"]
    id_like = {"id", "eventId", "incidentId", "incident_id", "uid", "guid"}
    with_id = [event for event in raw_events if id_like & set(event)]
    assert len(raw_events) == (22 if name == S365_FINISHED else 4)
    assert with_id == []
    assert [record for record in records if record.source_event_id is not None] == []


# ------------------------------------------------------------------ samples stay unchanged


def test_the_real_sample_files_are_unchanged_by_these_tests() -> None:
    if not FIXTURES.is_dir():
        pytest.skip("tests/fixtures is absent")
    before = _hash_tree(FIXTURES)
    for _name, context, records in _all_real():
        event_dedupe_keys(context, records)
    assert _hash_tree(FIXTURES) == before
