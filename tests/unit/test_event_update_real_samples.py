"""A14 step 2: `decide_event_updates` on the REAL events of both sources. Offline.

The finished match Atletico Madrid v Betis (5-6, 22 events: 11 goals, 2 cards, 9 substitutions) and
the live matches, parsed by the real parsers from the real samples, for Flashscore and 365Scores.
The internal ids are MADE UP. The only made up parts are labeled: the REMOVAL of a real goal from
a list (no real sample holds a disallowed goal or a list that changes over time).

The sample files are only read; the whole `tests/fixtures` folder is hashed before and after.
"""

import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import pytest

from fanfeed.domain.enums import EventStatus, EventType, Source
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.events_parser import parse_match_events
from fanfeed.sources.records import EventRecord
from fanfeed.sources.scores365.events_parser import parse_scores365_match_events
from fanfeed.validate.event_identity import event_dedupe_keys
from fanfeed.validate.event_update_flags import EventFlagCode as F
from fanfeed.validate.event_update_types import EventAction, EventField, MatchContext
from tests.unit.conftest import FIXTURES, FLASHSCORE_SAMPLES, SCORES365_SAMPLES
from tests.unit.event_update_helpers import Sim, actions

A = EventAction
FETCHED_AT = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
FS_FINISHED = "lineups_finished_20261207-105333.json"
FS_LIVE = "match_detail_live_20261129-164504.json"
S365_FINISHED = "match_detail_finished_20261211-103835.json"
S365_LIVE = "match_detail_live_20261129-164915.json"
FLASHSCORE = {
    FS_FINISHED: ("tUkaf7Sj", "Atl. Madrid", "Betis", 22),
    FS_LIVE: ("Y1N6nuy1", "Arsenal", "Manchester City", 1),
}
SCORES365 = {S365_FINISHED: 22, S365_LIVE: 2}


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


def _flashscore(name: str, match_id: str = "m-real") -> tuple[MatchContext, list[EventRecord]]:
    source_match, home, away, _ = FLASHSCORE[name]
    body = _read(FLASHSCORE_SAMPLES, name)
    result = parse_match_events(
        _response(Source.FLASHSCORE, body),
        match_id=source_match,
        home_team_name=home,
        away_team_name=away,
    )
    return MatchContext(match_id, "t-home", "t-away", home, away), list(result.records)


def _scores365(name: str, match_id: str = "m-real") -> tuple[MatchContext, list[EventRecord]]:
    body = _read(SCORES365_SAMPLES, name)
    game = json.loads(body)["game"]
    context = MatchContext(
        match_id,
        "t-home",
        "t-away",
        game["homeCompetitor"]["name"],
        game["awayCompetitor"]["name"],
    )
    result = parse_scores365_match_events(_response(Source.SCORES365, body))
    return context, list(result.records)


CASES = {
    "flashscore finished": lambda: _flashscore(FS_FINISHED),
    "flashscore live": lambda: _flashscore(FS_LIVE),
    "365scores finished": lambda: _scores365(S365_FINISHED),
    "365scores live": lambda: _scores365(S365_LIVE),
}
FINISHED = ["flashscore finished", "365scores finished"]


def _tree(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture(autouse=True)
def _samples_stay_unchanged():  # type: ignore[no-untyped-def]
    before = _tree(FIXTURES)
    yield
    assert _tree(FIXTURES) == before, "a real sample file changed"


def _sim(case: str) -> tuple[Sim, list[EventRecord]]:
    context, records = CASES[case]()
    return Sim(context=context, source=records[0].source), records


@pytest.mark.parametrize("case", CASES)
def test_real_events_into_an_empty_store_give_one_insert_each_in_source_order(case: str) -> None:
    sim, records = _sim(case)
    result = sim.poll(records)
    assert len(records) >= 1
    assert actions(result) == [A.INSERT] * len(records)
    assert [d.dedupe_key for d in result.decisions] == list(event_dedupe_keys(sim.context, records))
    assert {e.status for e in sim.store} == {EventStatus.VALID}
    assert {e.source for e in sim.store} == {records[0].source}
    assert result.counts.inserted == len(records)
    assert result.hold_state.holds == ()
    kinds = Counter(
        next(c.value for c in d.changes if c.field is EventField.TYPE) for d in result.decisions
    )
    assert kinds == Counter(record.type for record in records)
    assert [f.code for f in result.flags] == []
    assert not [f for d in result.decisions for f in d.flags]


@pytest.mark.parametrize("case", FINISHED)
def test_the_finished_match_has_the_real_counts_per_kind(case: str) -> None:
    sim, records = _sim(case)
    sim.poll(records)
    by_kind = Counter(event.type for event in sim.store)
    assert by_kind == {EventType.GOAL: 11, EventType.CARD: 2, EventType.SUBSTITUTION: 9}
    assert len(sim.store) == 22


@pytest.mark.parametrize("case", CASES)
def test_the_same_real_list_again_gives_no_change_and_no_duplicate(case: str) -> None:
    sim, records = _sim(case)
    sim.poll(records)
    stored = list(sim.store)
    for _ in range(3):
        again = sim.poll(records)
        assert actions(again) == [A.NO_CHANGE] * len(records)
        assert again.counts.no_change == len(records)
        assert again.hold_state.holds == ()
    assert sim.store == stored
    assert len({e.dedupe_key for e in sim.store}) == len(records)


@pytest.mark.parametrize("case", FINISHED)
def test_made_up_removal_of_one_real_goal_is_held_then_voided_and_kept(case: str) -> None:
    sim, records = _sim(case)
    sim.poll(records)
    goal_index = next(i for i, r in enumerate(records) if r.type is EventType.GOAL)
    missing_key = sim.store[goal_index].dedupe_key
    without = [r for i, r in enumerate(records) if i != goal_index]  # MADE UP removal
    first = sim.poll(without)
    assert first.counts.held == 1 and first.counts.voided == 0
    assert first.counts.no_change == 21
    (held,) = (d for d in first.decisions if d.action is A.HOLD)
    assert held.dedupe_key == missing_key and held.flag_codes == (F.EVENT_VANISHED,)
    assert sim.status_of(missing_key) is EventStatus.VALID
    second = sim.poll(without)
    assert second.counts.voided == 1 and second.counts.no_change == 21
    assert sim.status_of(missing_key) is EventStatus.VOIDED
    assert len(sim.store) == 22, "never deleted"
    assert {e.status for e in sim.store if e.dedupe_key != missing_key} == {EventStatus.VALID}
    # The goal comes back (made up): held, then reinstated.
    assert actions(sim.poll(records)).count(A.HOLD) == 1
    third = sim.poll(records)
    assert third.counts.reinstated == 1
    assert {e.status for e in sim.store} == {EventStatus.VALID}


@pytest.mark.parametrize("case", ["flashscore finished", "365scores finished"])
def test_made_up_glitch_of_a_real_list_is_cleared_and_never_voided(case: str) -> None:
    sim, records = _sim(case)
    sim.poll(records)
    sim.poll(records[1:])  # MADE UP: the first event is missing for one poll
    back = sim.poll(records)
    assert back.counts.cleared == 1 and back.counts.voided == 0
    assert {e.status for e in sim.store} == {EventStatus.VALID}


@pytest.mark.parametrize("case", ["flashscore live", "365scores live"])
def test_a_made_up_removal_from_a_real_live_list(case: str) -> None:
    sim, records = _sim(case)
    sim.poll(records)
    without = records[1:]  # MADE UP removal of the first real event
    first = sim.poll(without)
    if without:
        assert first.counts.held == 1 and first.flags == ()
        assert sim.poll(without).counts.voided == 1
    else:
        # The only event gone means an EMPTY list: held, flagged, never voided.
        assert [f.code for f in first.flags] == [F.EMPTY_EVENT_LIST]
        for _ in range(3):
            assert sim.poll(without).counts.voided == 0
    assert len(sim.store) == len(records)


@pytest.mark.parametrize("case", CASES)
def test_a_real_list_after_a_restart_is_simply_unchanged(case: str) -> None:
    sim, records = _sim(case)
    sim.poll(records)
    sim.restart()
    assert actions(sim.poll(records)) == [A.NO_CHANGE] * len(records)


def test_both_sources_in_one_store_never_touch_each_other() -> None:
    fs_context, fs_records = _flashscore(FS_FINISHED, "m-shared")
    s_context, s_records = _scores365(S365_FINISHED, "m-shared")
    fs = Sim(context=fs_context, source=Source.FLASHSCORE)
    s365 = Sim(context=s_context, source=Source.SCORES365)

    def poll(sim: Sim, other: Sim, records: list[EventRecord]):  # type: ignore[no-untyped-def]
        sim.store = other.store
        result = sim.poll(records)
        other.store = sim.store
        return result

    assert poll(fs, s365, fs_records).counts.inserted == 22
    assert poll(s365, fs, s_records).counts.inserted == 22
    assert len(fs.store) == len(s365.store) == 44
    assert poll(fs, s365, fs_records).counts.no_change == 22
    flashscore_before = [e for e in fs.store if e.source is Source.FLASHSCORE]
    goal_index = next(i for i, r in enumerate(s_records) if r.type is EventType.GOAL)
    without = [r for i, r in enumerate(s_records) if i != goal_index]  # MADE UP removal
    poll(s365, fs, without)
    result = poll(s365, fs, without)
    assert result.counts.voided == 1
    assert [e for e in fs.store if e.source is Source.FLASHSCORE] == flashscore_before
    assert Counter(e.status for e in fs.store) == {EventStatus.VALID: 43, EventStatus.VOIDED: 1}
    # An empty list of one source never holds the other source's events.
    empty = poll(fs, s365, [])
    assert {d.dedupe_key for d in empty.decisions} == {e.dedupe_key for e in flashscore_before}
    assert empty.counts.voided == 0


def test_the_real_samples_were_not_modified_by_these_tests() -> None:
    # The autouse fixture hashes the whole `tests/fixtures` folder around every test; this test
    # states the contract once on its own and proves the folder has the real samples.
    tree = _tree(FIXTURES)
    if not tree:
        pytest.skip("tests/fixtures is empty or absent")
    assert any(name.startswith("flashscore") for name in tree)
