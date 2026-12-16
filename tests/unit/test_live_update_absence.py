"""A11 step 2: absence from the feed and empty feeds. MADE UP polls, real record shape.

ABSENCE IS NEVER EVIDENCE: a live match missing from the feed gets no decision about its state,
only a count in `HoldState` and, after the configured polls in a row, a report.
"""

from dataclasses import replace
from datetime import timedelta

import pytest

from fanfeed.config.live_update import LiveUpdateSettings
from fanfeed.domain.enums import MatchStatus
from fanfeed.validate.live_update import decide_live_update
from fanfeed.validate.live_update_flags import LiveFlagCode
from fanfeed.validate.live_update_types import AbsenceCount, HoldState, LiveAction
from tests.unit.live_update_helpers import NOW, SETTINGS, record, stored
from tests.unit.live_update_sim import Sim

S = MatchStatus
F = LiveFlagCode


def _two_matches() -> Sim:
    """`a` is live and is never in the feed; `b` is live and always is."""
    return Sim(
        {"a": stored(match_id="a", home_score=1, away_score=0), "b": stored(match_id="b")},
        id_map={"sa": "a", "sb": "b"},
    )


def test_a_live_match_missing_for_fewer_polls_than_the_setting_is_not_reported() -> None:
    sim = _two_matches()
    for polls in (1, 2):
        result = sim.poll([record(match_id="sb")])
        assert result.missing_live == ()
        assert result.hold_state.absences == (AbsenceCount("a", polls),)
        assert result.counts.missing_live == 0
    assert sim.states["a"].status is S.LIVE


def test_a_live_match_missing_for_the_configured_polls_is_reported_and_flagged() -> None:
    sim = _two_matches()
    for _ in range(2):
        sim.poll([record(match_id="sb")])
    third = sim.poll([record(match_id="sb")])
    assert [(item.match_id, item.polls) for item in third.missing_live] == [("a", 3)]
    assert [flag.code for flag in third.missing_live[0].flags] == [F.MISSING_FROM_FEED]
    assert third.counts.missing_live == 1
    # still absent: still reported, the count goes on.
    fourth = sim.poll([record(match_id="sb")])
    assert [(item.match_id, item.polls) for item in fourth.missing_live] == [("a", 4)]


def test_absence_gives_no_decision_about_the_state_of_the_match() -> None:
    sim = _two_matches()
    before = dict(sim.states)
    for _ in range(8):
        result = sim.poll([record(match_id="sb")])
        assert [d.source_match_id for d in result.decisions] == ["sb"]  # none for `a`
    assert sim.states["a"] == before["a"] and sim.writes == []  # never finished, never changed


def test_the_absence_count_resets_when_the_match_reappears() -> None:
    sim = _two_matches()
    for _ in range(3):
        sim.poll([record(match_id="sb")])
    back = sim.poll([record(match_id="sb"), record(match_id="sa", home_score=1, away_score=0)])
    assert back.missing_live == () and back.hold_state.absences == ()
    assert back.decisions[1].action is LiveAction.NO_CHANGE
    again = sim.poll([record(match_id="sb")])
    assert again.hold_state.absences == (AbsenceCount("a", 1),)  # counted from one again
    assert again.missing_live == ()


def test_the_absence_threshold_follows_the_setting() -> None:
    sim = _two_matches()
    sim.settings = LiveUpdateSettings(absent_polls_before_report=1)
    assert [m.match_id for m in sim.poll([record(match_id="sb")]).missing_live] == ["a"]
    sim = _two_matches()
    sim.settings = LiveUpdateSettings(absent_polls_before_report=5)
    for _ in range(4):
        assert sim.poll([record(match_id="sb")]).missing_live == ()
    assert [m.polls for m in sim.poll([record(match_id="sb")]).missing_live] == [5]


@pytest.mark.parametrize(
    "status",
    [S.NOT_STARTED, S.FINISHED, S.POSTPONED, S.CANCELLED, S.ABANDONED],
)
def test_a_match_that_is_not_live_is_not_tracked(status: MatchStatus) -> None:
    sim = Sim({"a": stored(match_id="a", status=status), "b": stored(match_id="b")})
    sim.id_map = {"sa": "a", "sb": "b"}
    for _ in range(5):
        result = sim.poll([record(match_id="sb")])
        assert result.hold_state.absences == () and result.missing_live == ()


def test_a_half_time_match_is_tracked_like_a_live_match() -> None:
    sim = Sim({"a": stored(match_id="a", status=S.HALF_TIME), "b": stored(match_id="b")})
    sim.id_map = {"sa": "a", "sb": "b"}
    result = [sim.poll([record(match_id="sb")]) for _ in range(3)][-1]
    assert [m.match_id for m in result.missing_live] == ["a"]


def test_a_match_that_stops_being_live_is_no_longer_tracked() -> None:
    sim = _two_matches()
    sim.poll([record(match_id="sb")])
    sim.states["a"] = stored(match_id="a", status=S.FINISHED)  # the database moved it on
    assert sim.poll([record(match_id="sb")]).hold_state.absences == ()


def test_several_absent_matches_are_listed_sorted_by_id() -> None:
    states = {key: stored(match_id=key) for key in ("c", "a", "b")}
    sim = Sim(states, id_map={})
    result = None
    for _ in range(3):
        result = sim.poll([])
    assert result is not None
    assert [m.match_id for m in result.missing_live] == ["a", "b", "c"]
    assert [e.match_id for e in result.hold_state.absences] == ["a", "b", "c"]


def test_an_unmapped_record_does_not_count_as_the_match_being_present() -> None:
    sim = _two_matches()
    for _ in range(3):
        result = sim.poll([record(match_id="sb"), record(match_id="unknown")])
    assert [m.match_id for m in result.missing_live] == ["a"]


# ---- empty feeds -----------------------------------------------------------------------------


def test_an_empty_feed_with_stored_live_matches_changes_nothing_and_is_flagged() -> None:
    sim = _two_matches()
    result = sim.poll([])
    assert result.decisions == ()
    assert [flag.code for flag in result.flags] == [F.EMPTY_FEED]
    assert sim.writes == []
    counts = result.counts
    assert (counts.applied, counts.no_change, counts.held, counts.skipped) == (0, 0, 0, 0)
    assert result.hold_state.holds == ()


def test_an_empty_feed_without_stored_live_matches_is_quiet() -> None:
    sim = Sim(
        {
            "a": stored(match_id="a", status=S.NOT_STARTED),
            "f": stored(match_id="f", status=S.FINISHED),
        }
    )
    result = sim.poll([])
    assert result.flags == () and result.decisions == () and result.hold_state == HoldState()
    assert Sim({}, id_map={}).poll([]).flags == ()


def test_an_empty_feed_advances_each_absence_count_by_one_only() -> None:
    sim = _two_matches()
    first = sim.poll([])
    assert first.hold_state.absences == (AbsenceCount("a", 1), AbsenceCount("b", 1))
    second = sim.poll([])
    assert second.hold_state.absences == (AbsenceCount("a", 2), AbsenceCount("b", 2))
    third = sim.poll([])
    assert [m.match_id for m in third.missing_live] == ["a", "b"]
    assert third.counts.missing_live == 2


def test_a_non_empty_feed_never_has_the_empty_feed_flag() -> None:
    assert _two_matches().poll([record(match_id="sb")]).flags == ()
    assert _two_matches().poll([record(match_id="nobody")]).flags == ()  # unmapped, not empty


def test_an_empty_feed_leaves_a_hold_alone_until_it_expires() -> None:
    sim = Sim({"a": stored(match_id="a", home_score=4, away_score=1)}, id_map={"sa": "a"})
    sim.poll([record(match_id="sa", home_score=3, away_score=1)])
    kept = sim.poll([])
    assert len(kept.hold_state.holds) == 1 and kept.counts.expired == 0
    late = sim.poll([], advance=1)
    assert len(late.hold_state.holds) == 1
    sim.poll([], advance=400)
    gone = sim.poll([])
    assert gone.hold_state.holds == () and gone.counts.expired == 1


def test_a_restart_loses_the_absence_counts_and_only_delays_the_report() -> None:
    sim = _two_matches()
    sim.poll([record(match_id="sb")])
    sim.poll([record(match_id="sb")])
    sim.restart()
    assert sim.poll([record(match_id="sb")]).hold_state.absences == (AbsenceCount("a", 1),)


def test_the_counts_of_one_busy_poll() -> None:
    settings = LiveUpdateSettings()
    states = {
        "apply": stored(match_id="apply", home_score=0, away_score=0),
        "same": stored(match_id="same", home_score=1, away_score=1),
        "hold": stored(match_id="hold", home_score=2, away_score=0),
        "clear": stored(match_id="clear", home_score=2, away_score=0),
        "confirm": stored(match_id="confirm", home_score=2, away_score=0),
        "expire": stored(match_id="expire", home_score=2, away_score=0),
        "gone": stored(match_id="gone"),
    }
    ids = {f"s-{key}": key for key in states}
    pending = {}
    for key in ("clear", "confirm", "expire"):
        first = decide_live_update(
            {key: states[key]},
            [record(match_id=f"s-{key}", home_score=1, away_score=0)],
            ids,
            HoldState(),
            [],
            NOW,
            settings,
        )
        pending[key] = first.hold_state.holds[0]
    old = replace(pending["expire"], since=NOW - timedelta(seconds=999))
    hold_state = HoldState(holds=(pending["clear"], pending["confirm"], old))
    records = [
        record(match_id="s-apply", home_score=1, away_score=0),
        record(match_id="s-same", home_score=1, away_score=1),
        record(match_id="s-hold", home_score=0, away_score=0),
        record(match_id="s-clear", home_score=2, away_score=0),
        record(match_id="s-confirm", home_score=1, away_score=0),
        record(match_id="s-expire", home_score=2, away_score=0),
        record(match_id="s-unmapped"),
    ]
    result = decide_live_update(states, records, ids, hold_state, [], NOW, settings)
    counts = result.counts
    assert (counts.applied, counts.no_change, counts.held, counts.rejected) == (2, 3, 1, 0)
    assert (counts.skipped, counts.unmapped) == (1, 1)
    assert (counts.confirmed, counts.cleared, counts.expired) == (1, 1, 1)
    absent = decide_live_update(states, [], ids, HoldState(), [], NOW, SETTINGS)
    assert absent.counts.missing_live == 0  # one poll is below the threshold
