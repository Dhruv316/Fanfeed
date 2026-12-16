"""The fixtures refresh must not undo live data (A12 step 1). Offline, all data MADE UP.

Rule: the fixtures save changes the status or the scores of an existing match ONLY while its
stored status is `not_started`. Once the match has left `not_started` the live pipeline owns
status, minute and scores. The kickoff can still change, and a not-started match can still be
marked postponed or cancelled. Every other A08b behavior is covered by `test_save_fixtures.py`.
The fake store follows the SQL guard; the integration test proves it on PostgreSQL.
"""

from datetime import datetime, timedelta

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import DatabaseQueryError
from fanfeed.pipeline.save_fixtures import SaveReport, apply_plan, decide_save, save_fixtures
from fanfeed.pipeline.save_live import save_live_decisions
from fanfeed.validate.live_update_types import FieldChange, LiveAction, LiveDecision, LiveField
from tests.fakes.live_store import InMemoryLiveStore
from tests.fakes.made_up_fixtures import ALPHA, BETA, KICKOFF, made_up_record
from tests.unit.test_save_fixtures import (
    OLD_UPDATED_AT,
    SAVE_AT,
    ids,
    normalized_for,
    stored,
)

S = MatchStatus
LIVE_AT = SAVE_AT + timedelta(hours=1)
REFRESH_AT = SAVE_AT + timedelta(hours=2)


def live_decision(*changes: FieldChange) -> LiveDecision:
    return LiveDecision("src-1", "made-up-m1", LiveAction.APPLY, changes)


async def store_with_live_match() -> InMemoryLiveStore:
    """One made-up match, moved to live 2-1 with a minute by the live save step."""
    store = InMemoryLiveStore()
    store.put_match(stored("made-up-m1"), OLD_UPDATED_AT, "src-1")
    store.put_live(stored("made-up-m1"))
    changes = (
        FieldChange(LiveField.STATUS, S.LIVE),
        FieldChange(LiveField.HOME_SCORE, 2),
        FieldChange(LiveField.AWAY_SCORE, 1),
        FieldChange(LiveField.MINUTE, 67),  # MADE UP: no real feed carries a minute
    )
    report = await save_live_decisions(
        store, [live_decision(*changes)], source=Source.FLASHSCORE, now=LIVE_AT
    )
    assert report.updated == 1
    return store


async def refresh(
    store: InMemoryLiveStore,
    *,
    status: S = S.NOT_STARTED,
    kickoff: datetime = KICKOFF,
    home: int | None = None,
    away: int | None = None,
) -> SaveReport:
    league = await normalized_for(
        store,
        made_up_record(
            "src-1", ALPHA, BETA, kickoff, status=status, home_score=home, away_score=away
        ),
    )
    return await save_fixtures(store, league, now=REFRESH_AT, new_id=ids())


async def test_made_up_a_stale_not_started_refresh_leaves_a_live_match_alone() -> None:
    store = await store_with_live_match()
    before = store.full_snapshot()
    report = await refresh(store)  # the stale league page: not_started, no score
    assert (report.updated, report.unchanged, report.inserted) == (0, 1, 0)
    assert store.full_snapshot() == before
    view = store.live_view("made-up-m1")
    assert (view.status, view.home_score, view.away_score, view.minute) == (S.LIVE, 2, 1, 67)
    assert store.updated_at["made-up-m1"] == LIVE_AT  # updated_at did not move


@pytest.mark.parametrize(
    ("status", "home", "away"),
    [(S.NOT_STARTED, 0, 0), (S.FINISHED, 0, 0), (S.FINISHED, 5, 5), (S.POSTPONED, None, None)],
)
async def test_made_up_no_version_of_the_page_changes_status_or_scores_of_a_live_match(
    status: S, home: int | None, away: int | None
) -> None:
    store = await store_with_live_match()
    before = store.full_snapshot()
    await refresh(store, status=status, home=home, away=away)
    assert store.full_snapshot() == before


async def test_made_up_a_kickoff_change_still_reaches_a_live_match_but_nothing_else_does() -> None:
    store = await store_with_live_match()
    new_kickoff = KICKOFF + timedelta(minutes=30)
    report = await refresh(store, kickoff=new_kickoff, status=S.NOT_STARTED)
    assert report.updated == 1
    view = store.live_view("made-up-m1")
    assert view.kickoff_utc == new_kickoff
    assert (view.status, view.home_score, view.away_score, view.minute) == (S.LIVE, 2, 1, 67)
    assert store.updated_at["made-up-m1"] == REFRESH_AT  # a real (kickoff) change


async def test_made_up_a_finished_match_keeps_its_result_too() -> None:
    store = await store_with_live_match()
    await save_live_decisions(
        store,
        [live_decision(FieldChange(LiveField.STATUS, S.FINISHED))],
        source=Source.FLASHSCORE,
        now=LIVE_AT,
    )
    before = store.full_snapshot()
    await refresh(store, status=S.NOT_STARTED)
    assert store.full_snapshot() == before


async def test_made_up_a_not_started_match_still_follows_the_page() -> None:
    store = InMemoryLiveStore()
    store.put_match(stored("made-up-m1"), OLD_UPDATED_AT, "src-1")
    new_kickoff = KICKOFF + timedelta(days=1)
    await refresh(store, kickoff=new_kickoff)
    assert store.matches["made-up-m1"].kickoff == new_kickoff  # kickoff still updated
    await refresh(store, kickoff=new_kickoff, status=S.POSTPONED)
    assert store.matches["made-up-m1"].status is S.POSTPONED  # postponed still accepted
    other = InMemoryLiveStore()
    other.put_match(stored("made-up-m1"), OLD_UPDATED_AT, "src-1")
    await refresh(other, status=S.CANCELLED)
    assert other.matches["made-up-m1"].status is S.CANCELLED  # cancelled still accepted
    third = InMemoryLiveStore()
    third.put_match(stored("made-up-m1"), OLD_UPDATED_AT, "src-1")
    await refresh(third, status=S.LIVE, home=1, away=0)  # the page may start a not-started match
    assert (third.matches["made-up-m1"].status, third.matches["made-up-m1"].home_score) == (
        S.LIVE,
        1,
    )


async def test_made_up_the_pure_decision_keeps_the_stored_status_and_scores_when_started() -> None:
    store = InMemoryLiveStore()
    started = stored("made-up-m1", status=S.LIVE, home_score=1, away_score=0)
    store.put_match(started, OLD_UPDATED_AT, "src-1")
    league = await normalized_for(
        store,
        made_up_record(
            "src-1",
            ALPHA,
            BETA,
            KICKOFF + timedelta(hours=1),
            status=S.FINISHED,
            home_score=9,
            away_score=9,
        ),
    )
    state = await store.read_state(
        Source.FLASHSCORE,
        ["src-1"],
        [(f.league_id, f.home_team_id, f.away_team_id, f.kickoff) for f in league.to_save],
    )
    plan = decide_save(league, state, now=REFRESH_AT, new_id=ids())
    (update,) = plan.updates
    assert (update.status, update.home_score, update.away_score) == (S.LIVE, 1, 0)
    assert update.kickoff == KICKOFF + timedelta(hours=1)


async def test_made_up_a_race_with_the_live_pipeline_cannot_undo_live_data() -> None:
    """The refresh read a not-started row; the live step wrote before the refresh did.

    The refresh then changes nothing (the SQL guard) and, because its plan expected a row to
    change, reports the race as a retryable error and rolls back.
    """
    store = InMemoryLiveStore()
    store.put_match(stored("made-up-m1"), OLD_UPDATED_AT, "src-1")
    store.put_live(stored("made-up-m1"))
    league = await normalized_for(
        store, made_up_record("src-1", ALPHA, BETA, status=S.POSTPONED)
    )  # a real change for a not-started match: the plan will contain an update
    state = await store.read_state(
        Source.FLASHSCORE,
        ["src-1"],
        [(f.league_id, f.home_team_id, f.away_team_id, f.kickoff) for f in league.to_save],
    )
    plan = decide_save(league, state, now=REFRESH_AT, new_id=ids())
    assert len(plan.updates) == 1
    await save_live_decisions(
        store,
        [
            live_decision(
                FieldChange(LiveField.STATUS, S.LIVE),
                FieldChange(LiveField.HOME_SCORE, 1),
                FieldChange(LiveField.AWAY_SCORE, 0),
            )
        ],
        source=Source.FLASHSCORE,
        now=LIVE_AT,
    )
    before = store.full_snapshot()
    with pytest.raises(DatabaseQueryError):
        async with store.transaction():
            await apply_plan(store, plan)
    assert store.matches["made-up-m1"].status is S.LIVE
    assert store.full_snapshot()[:3] == before[:3]


async def test_made_up_a_postponed_match_stays_postponed_even_when_the_page_reschedules_it() -> (
    None
):
    """DOCUMENTED CONSEQUENCE of the rule (open problem in BUILD_LOG): `postponed` has left
    `not_started`, so a reschedule only moves the kickoff and the status stays postponed."""
    store = InMemoryLiveStore()
    store.put_match(stored("made-up-m1", status=S.POSTPONED), OLD_UPDATED_AT, "src-1")
    new_kickoff = KICKOFF + timedelta(days=7)
    await refresh(store, kickoff=new_kickoff, status=S.NOT_STARTED)
    assert store.matches["made-up-m1"].kickoff == new_kickoff
    assert store.matches["made-up-m1"].status is S.POSTPONED
