"""A11 step 2 on the REAL day feeds (read only): the full function, holds, absence.

REAL: the records of the live-tab feed (2026-12-13 15:38 UTC) and the finished-tab feed, through
`parse_live_states`, and the kickoff times. MADE UP and labeled so: internal ids, the mapping,
the stored states (the shape the fixtures load gives) and every poll after the first. The real
feeds are two snapshots, not a time series: NO real transition over time is shown here.
"""

import hashlib
from datetime import UTC, datetime

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.live_state_parser import parse_live_states
from fanfeed.sources.records import LiveStateRecord
from fanfeed.validate.live_update_flags import LiveFlagCode
from fanfeed.validate.live_update_types import LiveAction, StoredLiveState
from tests.unit.day_feed_raw_helpers import (
    FINISHED_TAB,
    LIVE_TAB,
    SAMPLE_SHA256,
    SAMPLES,
    record_of,
)
from tests.unit.live_update_sim import Sim

pytestmark = pytest.mark.skipif(
    not all((SAMPLES / name).is_file() for name in SAMPLE_SHA256),
    reason="the two real day feed samples are not in tests/fixtures/flashscore",
)

S = MatchStatus
CAPTURED = {
    LIVE_TAB: datetime(2026, 12, 13, 15, 38, 24, tzinfo=UTC),
    FINISHED_TAB: datetime(2026, 12, 13, 20, 57, 1, tzinfo=UTC),
}


def _hashes() -> dict[str, str]:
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
    return parse_live_states(raw).records


def _sim_from_live_tab() -> tuple[Sim, tuple[LiveStateRecord, ...]]:
    records = _records(LIVE_TAB)
    states: dict[str, StoredLiveState] = {}
    for rec in records:  # MADE UP stored state in the fixtures-load shape, REAL kickoff
        kickoff = datetime.fromtimestamp(int(record_of(LIVE_TAB, rec.match_id)["AD"]), UTC)
        internal = f"made-up-{rec.match_id}"
        states[internal] = StoredLiveState(internal, S.NOT_STARTED, kickoff, Source.FLASHSCORE)
    ids = {rec.match_id: f"made-up-{rec.match_id}" for rec in records}
    return Sim(states, ids, now=CAPTURED[LIVE_TAB]), records


def test_the_real_live_tab_creates_no_hold_and_the_same_feed_again_changes_nothing() -> None:
    before = _hashes()
    sim, records = _sim_from_live_tab()
    first = sim.poll(records)
    assert len(first.decisions) == 9
    assert first.hold_state.holds == ()  # NO hold is created by real data
    assert (first.counts.applied, first.counts.no_change, first.counts.held) == (6, 3, 0)
    assert (first.counts.confirmed, first.counts.cleared, first.counts.expired) == (0, 0, 0)
    assert first.missing_live == () and first.flags == ()
    second = sim.poll(records)
    assert all(d.action is LiveAction.NO_CHANGE for d in second.decisions)
    assert second.counts.no_change == 9 and second.counts.applied == 0
    assert second.hold_state.holds == ()
    third = sim.poll(records)  # and again
    assert third.counts.no_change == 9
    assert _hashes() == before


def test_the_real_finished_feed_after_the_live_feed_creates_no_hold_either() -> None:
    sim, live = _sim_from_live_tab()
    sim.poll(live)
    finished = _records(FINISHED_TAB)
    sim.now = CAPTURED[FINISHED_TAB]
    result = sim.poll(finished)
    assert result.hold_state.holds == ()
    assert (result.counts.applied, result.counts.no_change, result.counts.held) == (7, 2, 0)
    assert not any(flag.creates_hold for d in result.decisions for flag in d.flags)
    again = sim.poll(finished)
    assert all(d.action is LiveAction.NO_CHANGE for d in again.decisions)
    # Finished matches are not live: nothing is tracked as absent.
    assert again.hold_state.absences == ()


def test_the_real_live_tab_then_the_finished_tab_twice_through_a_restart() -> None:
    sim, live = _sim_from_live_tab()
    sim.poll(live)
    sim.restart()  # a restart in the middle changes nothing for clean real data
    sim.now = CAPTURED[FINISHED_TAB]
    assert sim.poll(_records(FINISHED_TAB)).counts.applied == 7


def test_real_records_with_one_match_left_out_count_an_absence_and_nothing_else() -> None:
    # MADE UP: the real live feed without Arsenal v Bournemouth (`Op5wFtYI`, live 4-1 once read).
    sim, live = _sim_from_live_tab()
    sim.poll(live)
    partial = tuple(rec for rec in live if rec.match_id != "Op5wFtYI")
    stored_before = sim.states["made-up-Op5wFtYI"]
    for _ in range(3):
        result = sim.poll(partial)
        assert all(d.action is LiveAction.NO_CHANGE for d in result.decisions)
    assert [m.match_id for m in result.missing_live] == ["made-up-Op5wFtYI"]
    assert sim.states["made-up-Op5wFtYI"] == stored_before  # absence is never evidence
    assert sim.states["made-up-Op5wFtYI"].status is S.LIVE


def test_real_samples_are_unchanged_by_these_tests() -> None:
    before = _hashes()
    _records(LIVE_TAB)
    _records(FINISHED_TAB)
    assert _hashes() == before
    for name, expected in SAMPLE_SHA256.items():
        assert hashlib.sha256((SAMPLES / name).read_bytes()).hexdigest() == expected


def test_the_one_real_style_correction_made_up_from_a_real_record() -> None:
    # MADE UP sequence from the REAL Arsenal v Bournemouth record (4-1, live): a VAR-style
    # correction (3-1) reported twice. The real feeds hold no such time series.
    sim, live = _sim_from_live_tab()
    sim.poll(live)
    real = {rec.match_id: rec for rec in live}["Op5wFtYI"]
    corrected = real.model_copy(update={"home_score": 3})
    first = sim.poll([corrected])
    assert first.decisions[0].action is LiveAction.HOLD
    assert LiveFlagCode.SCORE_DECREASE in first.decisions[0].flag_codes
    second = sim.poll([corrected])
    assert second.decisions[0].action is LiveAction.APPLY
    assert sim.states["made-up-Op5wFtYI"].home_score == 3
