"""A14 step 3: the goal consistency report. Offline.

REAL data: the finished match Atletico Madrid v Betis, parsed by the real parsers from the real
Flashscore and 365Scores samples. The final score of that match is an EXTERNAL HINT (Atletico
Madrid 5, Real Betis 6, given by the owner); the 365Scores sample also holds its own score, which
is read from the raw file here. The internal ids are MADE UP. Everything labeled MADE UP (a wrong
score, an unknown score, a voided goal, a removed goal, a goal by a player of the other club) is
built from real records or real shapes and proves nothing about a real site.
"""

import hashlib
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from fanfeed.domain.enums import EventStatus, EventType, Source
from fanfeed.sources.records import EventRecord, GoalRecord
from fanfeed.validate.event_update_types import (
    GOAL_CONSISTENCY_MESSAGES,
    EventAction,
    GoalConsistencyFlag,
    GoalConsistencyReport,
    MatchContext,
)
from fanfeed.validate.goal_consistency import check_goal_consistency, goals_after_decisions
from tests.unit.conftest import FIXTURES, SCORES365_SAMPLES
from tests.unit.event_update_helpers import Sim, card, goal, stored_from
from tests.unit.test_event_update_real_samples import (
    FS_FINISHED,
    S365_FINISHED,
    _flashscore,
    _read,
    _scores365,
)

A = EventAction
HINT = (5, 6)  # EXTERNAL HINT: the finished match ended Atletico Madrid 5, Real Betis 6.
SOURCES = {
    "flashscore": (_flashscore, FS_FINISHED, Source.FLASHSCORE),
    "365scores": (_scores365, S365_FINISHED, Source.SCORES365),
}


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


def _real(name: str) -> tuple[MatchContext, list[EventRecord], Source]:
    reader, sample, source = SOURCES[name]
    context, records = reader(sample)
    return context, records, source


def _with_score(context: MatchContext, home: int | None, away: int | None) -> MatchContext:
    return replace(context, home_score=home, away_score=away)


def _by_team_name(records: list[EventRecord]) -> Counter[str]:
    """An independent count of the goal records per team NAME (no ids, no helper of the rules)."""
    return Counter(r.team_name for r in records if r.type is EventType.GOAL)


# --- REAL data ---------------------------------------------------------------------------------


@pytest.mark.parametrize("name", SOURCES)
def test_real_finished_match_goals_equal_the_final_score_hint(name: str) -> None:
    context, records, source = _real(name)
    context = _with_score(context, *HINT)  # the score is the external hint
    store = stored_from(context, records)
    report = check_goal_consistency(context, store, source=source)
    names = _by_team_name(records)
    assert (names[context.home_team_name], names[context.away_team_name]) == HINT
    assert (report.home_goals, report.away_goals) == HINT
    assert (report.home_score, report.away_score) == HINT
    assert report.consistent is True and report.flag is None and report.message is None
    assert report.other_goals == 0
    assert sum(1 for r in records if r.type is EventType.GOAL) == 11


def test_the_365scores_sample_holds_the_same_score_in_its_raw_file() -> None:
    game = json.loads(_read(SCORES365_SAMPLES, S365_FINISHED))["game"]
    raw = (game["homeCompetitor"]["score"], game["awayCompetitor"]["score"])
    assert raw == (5.0, 6.0)
    context, records, source = _real("365scores")
    context = _with_score(context, int(raw[0]), int(raw[1]))
    report = check_goal_consistency(context, stored_from(context, records), source=source)
    assert report.consistent is True


@pytest.mark.parametrize("name", SOURCES)
def test_the_penalty_goal_is_an_ordinary_goal_and_counts(name: str) -> None:
    # A13: a penalty is an ordinary goal record (no marker). The real match has one penalty goal;
    # all 11 goal records count, so the 5 and 6 already include it.
    context, records, source = _real(name)
    context = _with_score(context, *HINT)
    without = [r for r in records if not (r.type is EventType.GOAL and r.minute == 81)]
    removed = [r for r in records if r.type is EventType.GOAL and r.minute == 81]
    if name == "365scores":
        assert len(removed) == 1, "the real penalty goal is the goal of the 81st minute"
    full = check_goal_consistency(context, stored_from(context, records), source=source)
    shorter = check_goal_consistency(context, stored_from(context, without), source=source)
    assert full.consistent is True
    if removed:
        assert full.home_goals + full.away_goals == shorter.home_goals + shorter.away_goals + 1


@pytest.mark.parametrize("name", SOURCES)
def test_real_goals_with_a_wrong_score_give_the_mismatch_flag_with_the_right_counts(
    name: str,
) -> None:
    context, records, source = _real(name)
    wrong = _with_score(context, 5, 5)  # MADE UP score
    report = check_goal_consistency(wrong, stored_from(wrong, records), source=source)
    assert (report.home_goals, report.away_goals) == HINT
    assert (report.home_score, report.away_score) == (5, 5)
    assert report.consistent is False
    assert report.flag is GoalConsistencyFlag.GOALS_VS_SCORE_MISMATCH
    assert report.message == GOAL_CONSISTENCY_MESSAGES[report.flag]


@pytest.mark.parametrize("name", SOURCES)
def test_real_goals_with_an_unknown_score_give_score_unknown(name: str) -> None:
    context, records, source = _real(name)
    report = check_goal_consistency(context, stored_from(context, records), source=source)
    assert context.home_score is None
    assert (report.home_goals, report.away_goals) == HINT
    assert report.consistent is None
    assert report.flag is GoalConsistencyFlag.SCORE_UNKNOWN


@pytest.mark.parametrize("name", SOURCES)
def test_a_made_up_skipped_own_goal_explains_a_mismatch(name: str) -> None:
    # MADE UP: A13b skips an own goal (no record is built, no team is credited), so the goal
    # events can be fewer than the score. Here one real away goal is left out of the list.
    context, records, source = _real(name)
    context = _with_score(context, *HINT)
    index = next(
        i
        for i, r in enumerate(records)
        if r.type is EventType.GOAL and r.team_name == context.away_team_name
    )
    without = [r for i, r in enumerate(records) if i != index]
    report = check_goal_consistency(context, stored_from(context, without), source=source)
    assert (report.home_goals, report.away_goals) == (5, 5)
    assert (report.home_score, report.away_score) == (5, 6)
    assert report.flag is GoalConsistencyFlag.GOALS_VS_SCORE_MISMATCH


@pytest.mark.parametrize("name", SOURCES)
def test_the_other_source_and_other_kinds_are_not_counted(name: str) -> None:
    context, records, source = _real(name)
    context = _with_score(context, *HINT)
    mine = stored_from(context, records)
    other_source = Source.SCORES365 if source is Source.FLASHSCORE else Source.FLASHSCORE
    foreign = [replace(event, source=other_source) for event in mine]
    report = check_goal_consistency(context, [*mine, *foreign], source=source)
    assert (report.home_goals, report.away_goals) == HINT
    assert check_goal_consistency(context, foreign, source=source).home_goals == 0
    cards = [e for e in mine if e.type is not EventType.GOAL]
    assert len(cards) == 11
    assert check_goal_consistency(context, cards, source=source).home_goals == 0


# --- MADE UP: voided goals, own-goal shape, foreign teams --------------------------------------


def test_a_made_up_voided_goal_does_not_count() -> None:
    home, away = "Home FC", "Away United"
    context = MatchContext("m", "t-h", "t-a", home, away, 1, 0)
    records = [
        goal(team=home, minute=10, player="A One"),
        goal(team=home, minute=50, player="B Two"),
    ]
    both = stored_from(context, records)
    voided = [replace(both[1], status=EventStatus.VOIDED), both[0]]
    one = check_goal_consistency(context, voided, source=Source.SCORES365)
    assert (one.home_goals, one.away_goals) == (1, 0) and one.consistent is True
    two = check_goal_consistency(context, both, source=Source.SCORES365)
    assert (two.home_goals, two.away_goals) == (2, 0) and two.consistent is False


def test_made_up_goal_by_a_player_of_the_other_club_counts_for_the_team_on_the_event() -> None:
    # MADE UP: the record shape has no own goal marker; a goal counts for the team on the event.
    home, away = "Home FC", "Away United"
    context = MatchContext("m", "t-h", "t-a", home, away, 1, 0)
    record = goal(team=home, minute=33, player="Away Defender")
    report = check_goal_consistency(
        context, stored_from(context, [record]), source=Source.SCORES365
    )
    assert (report.home_goals, report.away_goals, report.consistent) == (1, 0, True)


def test_a_goal_of_a_team_that_is_neither_side_is_counted_apart_and_never_hidden() -> None:
    home, away = "Home FC", "Away United"
    context = MatchContext("m", "t-h", "t-a", home, away, 1, 0)
    (event,) = stored_from(context, [goal(team=home, minute=5)])
    stranger = replace(event, team_id="t-other")
    report = check_goal_consistency(context, [event, stranger], source=Source.SCORES365)
    assert (report.home_goals, report.away_goals, report.other_goals) == (1, 0, 1)
    assert report.consistent is False


def test_the_report_type_rules() -> None:
    with pytest.raises(ValueError):
        GoalConsistencyReport(0, 0, None, None, other_goals=-1)
    with pytest.raises(ValueError):
        GoalConsistencyReport(0, 0, 1, None)
    assert GoalConsistencyReport(2, 1, 2, 1).flag is None
    for text in GOAL_CONSISTENCY_MESSAGES.values():
        assert text and text == text.strip()
    mismatch = GOAL_CONSISTENCY_MESSAGES[GoalConsistencyFlag.GOALS_VS_SCORE_MISMATCH]
    assert "live" in mismatch and "few polls" in mismatch and "different requests" in mismatch


# --- the result container of decide_event_updates ---------------------------------------------


@pytest.mark.parametrize("name", SOURCES)
def test_the_result_carries_the_report_of_the_events_after_the_decisions(name: str) -> None:
    context, records, source = _real(name)
    context = _with_score(context, *HINT)
    sim = Sim(context=context, source=source)
    first = sim.poll(records)  # 22 inserts: the report already counts them
    assert first.consistency == GoalConsistencyReport(5, 6, 5, 6)
    assert first.consistency == check_goal_consistency(context, sim.store, source=source)
    again = sim.poll(records)
    assert again.consistency == first.consistency


@pytest.mark.parametrize("name", SOURCES)
def test_a_made_up_confirmed_void_counts_at_once_and_a_held_one_does_not(name: str) -> None:
    context, records, source = _real(name)
    context = _with_score(context, *HINT)
    sim = Sim(context=context, source=source)
    sim.poll(records)
    index = next(
        i
        for i, r in enumerate(records)
        if r.type is EventType.GOAL and r.team_name == context.home_team_name
    )
    without = [r for i, r in enumerate(records) if i != index]  # MADE UP removal of a home goal
    held = sim.poll(without)
    assert held.counts.held == 1 and held.counts.voided == 0
    assert held.consistency == GoalConsistencyReport(5, 6, 5, 6), "a held void does not count"
    voided = sim.poll(without)
    assert voided.counts.voided == 1
    assert voided.consistency == GoalConsistencyReport(4, 6, 5, 6), "a confirmed void counts"
    assert voided.consistency.flag is GoalConsistencyFlag.GOALS_VS_SCORE_MISMATCH
    assert voided.consistency == check_goal_consistency(context, sim.store, source=source)
    sim.poll(records)  # the goal is back: held, not counted yet
    back = sim.poll(records)
    assert back.counts.reinstated == 1
    assert back.consistency == GoalConsistencyReport(5, 6, 5, 6)


def test_the_report_changes_no_decision() -> None:
    context, records, source = _real("flashscore")
    results = []
    for score in [(None, None), (5, 6), (0, 0), (9, 9)]:  # the last three are MADE UP too
        sim = Sim(context=_with_score(context, *score), source=source)
        sim.poll(records)
        sim.poll(records[2:])
        results.append(sim.poll(records[2:]))
    first = results[0]
    for other in results[1:]:
        assert other.decisions == first.decisions
        assert other.hold_state == first.hold_state
        assert other.counts == first.counts and other.flags == first.flags
    assert first.counts.voided == 2
    assert [r.consistency.flag for r in results if r.consistency] == [
        GoalConsistencyFlag.SCORE_UNKNOWN,
        GoalConsistencyFlag.GOALS_VS_SCORE_MISMATCH,
        GoalConsistencyFlag.GOALS_VS_SCORE_MISMATCH,
        GoalConsistencyFlag.GOALS_VS_SCORE_MISMATCH,
    ]


def test_goals_after_decisions_follows_every_action_kind() -> None:
    # MADE UP: a kind change that is confirmed turns a goal into a card and the goal goes away.
    home, away = "Home FC", "Away United"
    context = MatchContext("m", "t-h", "t-a", home, away, 1, 0)
    record = goal(source=Source.FLASHSCORE, team=home, minute=7, incident_id="g1")
    sim = Sim(context=context, source=Source.FLASHSCORE)
    sim.poll([record])
    changed = card(source=Source.FLASHSCORE, team=home, minute=7, incident_id="g1")
    held = sim.poll([changed])
    assert [d.action for d in held.decisions] == [A.HOLD]
    assert held.consistency == GoalConsistencyReport(1, 0, 1, 0)
    done = sim.poll([changed])
    assert [d.action for d in done.decisions] == [A.UPDATE]
    assert done.consistency == GoalConsistencyReport(0, 0, 1, 0)
    assert goals_after_decisions(context, [], ()) == GoalConsistencyReport(0, 0, 1, 0)
    assert isinstance(record, GoalRecord)
