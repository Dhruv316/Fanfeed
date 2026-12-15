"""A11 step 1 on the REAL day feeds (read only), through `parse_live_states`.

REAL: the records (status, score, source match id) and the kickoff (`AD`) of the two samples.
MADE UP and labeled so: the internal match ids (`made-up-<source id>`), the mapping, the stored
states (they are what the fixtures load would have produced: not_started, no score, no minute, the
kickoff of the record) and the one transition marked MADE UP at the end. There is no real time
series of day feeds, so no test claims to show a real transition over time.

What the two feeds hold for our leagues (hand-read, see docs/BUILD_LOG.md A10a): 9 matches each.
Live tab (2026-12-13 15:38 UTC): 4 live (three Premier League games and one La Liga first half),
2 finished, 3 not started (Coventry v Aston Villa among them).
"""

from datetime import UTC, datetime

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.live_state_parser import parse_live_states
from fanfeed.sources.records import LiveStateRecord
from fanfeed.validate.live_update import decide_live_update
from fanfeed.validate.live_update_flags import LiveFlagCode
from fanfeed.validate.live_update_types import (
    HoldState,
    LiveAction,
    LiveDecision,
    LiveField,
    LiveUpdateResult,
    StoredLiveState,
)
from tests.unit.day_feed_raw_helpers import (
    FINISHED_TAB,
    LIVE_TAB,
    SAMPLE_SHA256,
    SAMPLES,
    record_of,
    sample_sha256,
)
from tests.unit.live_update_helpers import SETTINGS, apply_decision

pytestmark = pytest.mark.skipif(
    not all((SAMPLES / name).is_file() for name in SAMPLE_SHA256),
    reason="the two real day feed samples are not in tests/fixtures/flashscore",
)

CAPTURED = {
    LIVE_TAB: datetime(2026, 12, 13, 15, 38, 24, tzinfo=UTC),
    FINISHED_TAB: datetime(2026, 12, 13, 20, 57, 1, tzinfo=UTC),
}
S = MatchStatus
# Expected per match id in the LIVE tab: (status, score), read from the raw text by hand.
LIVE_EXPECTED = {
    "Op5wFtYI": (S.LIVE, (4, 1)),
    "lOdPxpQP": (S.LIVE, (2, 1)),
    "jHSjtJWH": (S.LIVE, (2, 2)),
    "pfreXNmm": (S.NOT_STARTED, None),  # Coventry v Aston Villa
    "hKo3V1Ia": (S.NOT_STARTED, None),
    "fBSBLqRk": (S.FINISHED, (1, 1)),
    "QextR53S": (S.FINISHED, (2, 2)),
    "SOQJJNe2": (S.LIVE, (0, 1)),
    "nVrqvDbE": (S.NOT_STARTED, None),
}
FINISHED_EXPECTED = {
    "Op5wFtYI": (4, 1),
    "lOdPxpQP": (2, 1),
    "jHSjtJWH": (2, 2),
    "pfreXNmm": (0, 6),
    "hKo3V1Ia": (2, 1),
    "fBSBLqRk": (1, 1),
    "QextR53S": (2, 2),
    "SOQJJNe2": (1, 1),
    "nVrqvDbE": (2, 0),
}


def _folder_hashes() -> dict[str, str]:
    import hashlib

    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(SAMPLES.iterdir())
        if path.is_file()
    }


def _records(name: str) -> tuple[LiveStateRecord, ...]:
    raw = RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/day-feed",
        status=200,
        headers={"content-type": "text/plain"},
        body=(SAMPLES / name).read_bytes(),
        fetched_at=CAPTURED[name],
        elapsed_ms=0,
    )
    parsed = parse_live_states(raw)
    assert parsed.warnings == ()
    return parsed.records


def _internal(source_id: str) -> str:
    return f"made-up-{source_id}"  # MADE UP


def _fixtures_load_state(name: str, rec: LiveStateRecord) -> StoredLiveState:
    # MADE UP shape, REAL kickoff: what the fixtures load would have stored.
    kickoff = datetime.fromtimestamp(int(record_of(name, rec.match_id)["AD"]), UTC)
    return StoredLiveState(_internal(rec.match_id), S.NOT_STARTED, kickoff, Source.FLASHSCORE)


def _run(
    states: dict[str, StoredLiveState],
    records: tuple[LiveStateRecord, ...],
    now: datetime,
    skip: frozenset[str] = frozenset(),
) -> LiveUpdateResult:
    id_map = {
        r.match_id: _internal(r.match_id) for r in records if r.match_id not in skip
    }  # MADE UP
    return decide_live_update(states, records, id_map, HoldState(), [], now, SETTINGS)


def _write(
    states: dict[str, StoredLiveState],
    records: tuple[LiveStateRecord, ...],
    result: LiveUpdateResult,
) -> dict[str, StoredLiveState]:
    out = dict(states)
    for rec, decision in zip(records, result.decisions, strict=True):
        if decision.action is LiveAction.APPLY and decision.match_id is not None:
            out[decision.match_id] = apply_decision(out[decision.match_id], decision, rec)
    return out


def _by_source_id(result: LiveUpdateResult) -> dict[str, LiveDecision]:
    return {d.source_match_id: d for d in result.decisions}


def test_real_live_tab_from_the_fixtures_load_state() -> None:
    before = _folder_hashes()
    records = _records(LIVE_TAB)
    assert {r.match_id for r in records} == set(LIVE_EXPECTED)
    assert all(r.minute is None for r in records)  # real records carry no minute
    states = {_internal(r.match_id): _fixtures_load_state(LIVE_TAB, r) for r in records}
    result = _run(states, records, CAPTURED[LIVE_TAB])
    decisions = _by_source_id(result)

    for match_id, (status, score) in LIVE_EXPECTED.items():
        decision = decisions[match_id]
        assert decision.match_id == _internal(match_id)
        if status is S.NOT_STARTED:
            # Coventry v Aston Villa (pfreXNmm) and the two others stay not started.
            assert decision.action is LiveAction.NO_CHANGE, match_id
            assert decision.changes == ()
            continue
        assert score is not None
        assert decision.action is LiveAction.APPLY, match_id
        fields = {item.field: item.value for item in decision.changes}
        assert fields == {
            LiveField.STATUS: status,
            LiveField.HOME_SCORE: score[0],
            LiveField.AWAY_SCORE: score[1],
        }, match_id
        expected_info = [LiveFlagCode.MINUTE_UNAVAILABLE] if status is S.LIVE else []
        assert list(decision.flag_codes) == expected_info, match_id
    assert (result.counts.applied, result.counts.no_change) == (6, 3)
    assert (result.counts.held, result.counts.skipped, result.counts.unmapped) == (0, 0, 0)
    assert result.hold_state == HoldState()
    assert _folder_hashes() == before


def test_the_same_live_feed_again_gives_no_change_everywhere() -> None:
    records = _records(LIVE_TAB)
    now = CAPTURED[LIVE_TAB]
    states = {_internal(r.match_id): _fixtures_load_state(LIVE_TAB, r) for r in records}
    states = _write(states, records, _run(states, records, now))
    second = _run(states, records, now)
    assert all(d.action is LiveAction.NO_CHANGE for d in second.decisions)
    assert second.counts.no_change == len(records) == 9
    assert second.counts.applied == 0


def test_the_finished_feed_moves_live_matches_forward_and_is_idempotent() -> None:
    live = _records(LIVE_TAB)
    finished = _records(FINISHED_TAB)
    assert {r.match_id for r in finished} == set(FINISHED_EXPECTED)
    assert all(r.status is S.FINISHED for r in finished)
    states = {_internal(r.match_id): _fixtures_load_state(LIVE_TAB, r) for r in live}
    states = _write(states, live, _run(states, live, CAPTURED[LIVE_TAB]))
    now = CAPTURED[FINISHED_TAB]
    result = _run(states, finished, now)
    decisions = _by_source_id(result)
    for match_id, score in FINISHED_EXPECTED.items():
        decision = decisions[match_id]
        assert decision.action in (LiveAction.APPLY, LiveAction.NO_CHANGE), match_id
        fields = {item.field: item.value for item in decision.changes}
        if decision.action is LiveAction.APPLY:
            assert fields[LiveField.STATUS] is S.FINISHED
        merged = {
            LiveField.HOME_SCORE: states[_internal(match_id)].home_score,
            LiveField.AWAY_SCORE: states[_internal(match_id)].away_score,
            **{k: v for k, v in fields.items() if k is not LiveField.STATUS},
        }
        assert (merged[LiveField.HOME_SCORE], merged[LiveField.AWAY_SCORE]) == score
    # Already finished in the live tab: nothing changes. The other seven move forward.
    assert decisions["fBSBLqRk"].action is LiveAction.NO_CHANGE
    assert decisions["QextR53S"].action is LiveAction.NO_CHANGE
    assert (result.counts.applied, result.counts.no_change, result.counts.held) == (7, 2, 0)
    # Live 4-1 to finished 4-1: only the status changes.
    assert [item.field for item in decisions["Op5wFtYI"].changes] == [LiveField.STATUS]
    # Live 0-1 to finished 1-1: status and one score.
    assert [item.field for item in decisions["SOQJJNe2"].changes] == [
        LiveField.STATUS,
        LiveField.HOME_SCORE,
    ]
    states = _write(states, finished, result)
    again = _run(states, finished, now)
    assert all(d.action is LiveAction.NO_CHANGE for d in again.decisions)


def test_unmapped_real_ids_are_skipped_and_counted() -> None:
    records = _records(LIVE_TAB)
    states = {_internal(r.match_id): _fixtures_load_state(LIVE_TAB, r) for r in records}
    # MADE UP: one real id is left out of the mapping, so exactly one is unmapped.
    result = _run(states, records, CAPTURED[LIVE_TAB], skip=frozenset({"Op5wFtYI"}))
    skipped = _by_source_id(result)["Op5wFtYI"]
    assert skipped.action is LiveAction.SKIP
    assert skipped.flag_codes == (LiveFlagCode.UNMAPPED_MATCH,)
    assert (result.counts.unmapped, result.counts.skipped, result.counts.applied) == (1, 1, 5)


def test_made_up_transitions_from_real_starting_points() -> None:
    # MADE UP: the real live state of Arsenal v Bournemouth (live, 4-1) is stored; then made-up
    # records follow. The real feeds hold no such sequence.
    records = {r.match_id: r for r in _records(LIVE_TAB)}
    real = records["Op5wFtYI"]
    state = apply_decision(
        _fixtures_load_state(LIVE_TAB, real),
        _only(_run_one(_fixtures_load_state(LIVE_TAB, real), real)),
        real,
    )
    assert (state.status, state.home_score, state.away_score) == (S.LIVE, 4, 1)
    var = real.model_copy(update={"home_score": 3})  # MADE UP: a goal disallowed
    held = _only(_run_one(state, var))
    assert held.action is LiveAction.HOLD
    assert LiveFlagCode.SCORE_DECREASE in held.flag_codes
    back = real.model_copy(
        update={"status": S.NOT_STARTED, "home_score": None, "away_score": None}
    )  # MADE UP
    assert _only(_run_one(state, back)).flag_codes[0] is LiveFlagCode.STATUS_BACKWARDS


def _run_one(state: StoredLiveState, rec: LiveStateRecord) -> LiveUpdateResult:
    return decide_live_update(
        {state.match_id: state},
        [rec],
        {rec.match_id: state.match_id},
        HoldState(),
        [],
        CAPTURED[LIVE_TAB],
        SETTINGS,
    )


def _only(result: LiveUpdateResult) -> LiveDecision:
    assert len(result.decisions) == 1
    return result.decisions[0]


def test_the_real_samples_are_unchanged_by_these_tests() -> None:
    before = _folder_hashes()
    _records(LIVE_TAB)
    _records(FINISHED_TAB)
    assert _folder_hashes() == before
    for name, expected in SAMPLE_SHA256.items():
        assert sample_sha256(name) == expected
