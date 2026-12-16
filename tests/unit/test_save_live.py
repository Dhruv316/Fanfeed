"""The live save step (A12 step 1): repository functions, the pipeline step and the fake store.

All data is MADE UP and labeled so. The record SHAPES are the real ones (`LiveStateRecord` as
`parse_live_states` builds it: status and score, no minute; the stored state has the shape the
fixtures load gives a match). The decisions come from the real A11 `decide_live_update`, so the
save step is tested on what it will really be given. The fake store follows the SQL but proves
nothing about PostgreSQL: `tests/integration/test_live_save_integration.py` does that.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import psycopg.errors
import pytest
from psycopg.types.json import Jsonb

from fanfeed.db import live_matches
from fanfeed.db.live_matches import LiveRowUpdate, get_live_states, update_live_fields
from fanfeed.db.live_store import DatabaseLiveStore
from fanfeed.db.repositories import StoredMatchState
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import DatabaseConstraintError, DatabaseQueryError
from fanfeed.pipeline.save_live import (
    QUERIES_PER_LIVE_POLL,
    read_live_inputs,
    save_live_decisions,
)
from fanfeed.validate.live_update import decide_live_update
from fanfeed.validate.live_update_types import (
    FieldChange,
    HoldState,
    LiveAction,
    LiveDecision,
    LiveField,
)
from tests.fakes.live_store import Extras, InMemoryLiveStore
from tests.fakes.recording_connection import RecordingConnection, as_connection
from tests.unit.live_update_helpers import NOW, SETTINGS, record
from tests.unit.test_repository_batches import SECRET_TEXT

S = MatchStatus
KICKOFF = NOW - timedelta(hours=1)
SAVE_AT = datetime(2026, 12, 13, 15, 38, 30, tzinfo=UTC)
OLD = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
LEAGUE = "made-up-league-id"


def match_state(
    match_id: str,
    *,
    status: MatchStatus = S.NOT_STARTED,
    home: int | None = None,
    away: int | None = None,
) -> StoredMatchState:
    return StoredMatchState(
        id=match_id,
        league_id=LEAGUE,
        home_team_id=f"{match_id}-home",
        away_team_id=f"{match_id}-away",
        kickoff=KICKOFF,
        status=status,
        home_score=home,
        away_score=away,
    )


def make_store(count: int = 3, **kwargs: Any) -> InMemoryLiveStore:
    """`count` made-up not-started matches `made-up-m<i>` mapped from `src-<i>`."""
    store = InMemoryLiveStore()
    for index in range(count):
        store.put_match(match_state(f"made-up-m{index}", **kwargs), OLD, f"src-{index}")
        store.put_live(match_state(f"made-up-m{index}"))
    return store


async def one_poll(store: InMemoryLiveStore, *records: Any, at: datetime = SAVE_AT) -> Any:
    """read inputs, decide (A11), save: what the step 2 handler will do."""
    async with store.transaction():
        inputs = await read_live_inputs(store, Source.FLASHSCORE, [r.match_id for r in records])
        result = decide_live_update(
            dict(inputs.stored), records, dict(inputs.id_map), HoldState(), [], NOW, SETTINGS
        )
        report = await save_live_decisions(
            store, result.decisions, source=Source.FLASHSCORE, now=at
        )
    return result, report


def apply_of(match_id: str | None, *changes: FieldChange) -> LiveDecision:
    return LiveDecision("src-x", match_id, LiveAction.APPLY, changes)


# ---- the pipeline step on the fake ----------------------------------------------------------


async def test_made_up_an_apply_changes_exactly_the_listed_fields() -> None:
    store = make_store(2)
    before = store.full_snapshot()
    result, report = await one_poll(
        store, record(match_id="src-0", status=S.LIVE, home_score=1, away_score=0)
    )
    assert [d.action for d in result.decisions] == [LiveAction.APPLY]
    assert (report.updated, report.unchanged, report.ignored) == (1, 0, 0)
    changed = store.live_view("made-up-m0")
    assert (changed.status, changed.home_score, changed.away_score) == (S.LIVE, 1, 0)
    assert changed.minute is None and changed.added_time is None  # the record has no minute
    assert changed.source is Source.FLASHSCORE
    assert store.updated_at["made-up-m0"] == SAVE_AT
    # The other match is exactly as before.
    other_before = before[0]
    assert isinstance(other_before, dict)
    assert store.matches["made-up-m1"] == other_before["made-up-m1"]
    assert store.updated_at["made-up-m1"] == OLD


async def test_made_up_a_repeated_identical_apply_writes_nothing() -> None:
    store = make_store(2)
    first_record = record(match_id="src-0", status=S.LIVE, home_score=2, away_score=1)
    await one_poll(store, first_record)
    after_first = store.full_snapshot()
    writes = store.write_rows
    # The SAME decisions handed over again (a repeated update, or a race): nothing is written.
    decisions = [
        apply_of(
            "made-up-m0",
            FieldChange(LiveField.STATUS, S.LIVE),
            FieldChange(LiveField.HOME_SCORE, 2),
            FieldChange(LiveField.AWAY_SCORE, 1),
        )
    ]
    report = await save_live_decisions(
        store, decisions, source=Source.FLASHSCORE, now=SAVE_AT + timedelta(minutes=5)
    )
    assert (report.updated, report.unchanged) == (0, 1)
    assert store.write_rows == writes
    assert store.full_snapshot() == after_first
    assert store.updated_at["made-up-m0"] == SAVE_AT  # updated_at did not move


async def test_made_up_a_second_poll_with_the_same_feed_decides_no_change_and_makes_no_write() -> (
    None
):
    store = make_store(2)
    feed = [
        record(match_id="src-0", status=S.LIVE, home_score=1, away_score=0),
        record(match_id="src-1", status=S.NOT_STARTED),
    ]
    await one_poll(store, *feed)
    queries = store.queries
    result, report = await one_poll(store, *feed, at=SAVE_AT + timedelta(seconds=17))
    assert [d.action for d in result.decisions] == [LiveAction.NO_CHANGE] * 2
    assert (report.received, report.ignored, report.updated) == (2, 2, 0)
    assert store.queries - queries == 2  # the two reads only: no update query at all


async def test_made_up_a_decision_without_a_minute_leaves_the_minute_untouched() -> None:
    store = make_store(1)
    store.matches["made-up-m0"] = match_state("made-up-m0", status=S.LIVE, home=0, away=0)
    store.extras["made-up-m0"] = Extras(minute=40, added_time=None, source=Source.FLASHSCORE)
    await one_poll(store, record(match_id="src-0", status=S.LIVE, home_score=1, away_score=0))
    view = store.live_view("made-up-m0")
    assert (view.home_score, view.away_score) == (1, 0)
    assert (view.minute, view.added_time) == (40, None)  # untouched, not erased, not invented


async def test_made_up_a_decision_with_a_minute_and_an_added_time_writes_them() -> None:
    store = make_store(1)
    store.matches["made-up-m0"] = match_state("made-up-m0", status=S.LIVE, home=1, away=0)
    store.extras["made-up-m0"] = Extras(minute=44, added_time=None)
    decision = apply_of(
        "made-up-m0",  # MADE UP: no real feed carries a minute (A12 minute decision)
        FieldChange(LiveField.MINUTE, 45),
        FieldChange(LiveField.ADDED_TIME, 2),
    )
    report = await save_live_decisions(store, [decision], source=Source.SCORES365, now=SAVE_AT)
    assert report.updated == 1
    view = store.live_view("made-up-m0")
    assert (view.minute, view.added_time) == (45, 2)
    assert (view.status, view.home_score, view.away_score) == (S.LIVE, 1, 0)  # not listed: kept
    assert view.source is Source.SCORES365
    # None is a real value: the added time can be cleared when the minute goes on.
    clear = apply_of(
        "made-up-m0", FieldChange(LiveField.MINUTE, 46), FieldChange(LiveField.ADDED_TIME, None)
    )
    await save_live_decisions(store, [clear], source=Source.SCORES365, now=SAVE_AT)
    assert (store.live_view("made-up-m0").minute, store.live_view("made-up-m0").added_time) == (
        46,
        None,
    )


@pytest.mark.parametrize(
    "action", [LiveAction.HOLD, LiveAction.REJECT, LiveAction.SKIP, LiveAction.NO_CHANGE]
)
async def test_made_up_a_non_apply_decision_is_ignored_with_a_count_and_never_written(
    action: LiveAction,
) -> None:
    store = make_store(1)
    before = store.full_snapshot()
    sneaky = LiveDecision(
        "src-0",
        "made-up-m0",
        action,
        changes=(FieldChange(LiveField.STATUS, S.FINISHED),),  # even a decision that lists changes
        pending=(FieldChange(LiveField.STATUS, S.FINISHED),),
    )
    report = await save_live_decisions(store, [sneaky], source=Source.FLASHSCORE, now=SAVE_AT)
    assert (report.received, report.ignored, report.applied, report.updated) == (1, 1, 0, 0)
    assert store.full_snapshot() == before
    assert store.transactions == 0 and store.queries == 0  # not even a transaction


async def test_made_up_a_mixed_list_writes_only_the_apply_decisions() -> None:
    store = make_store(3)
    decisions = [
        apply_of("made-up-m0", FieldChange(LiveField.STATUS, S.LIVE)),
        LiveDecision("src-1", "made-up-m1", LiveAction.HOLD),
        LiveDecision("src-9", None, LiveAction.SKIP),
        LiveDecision("src-2", "made-up-m2", LiveAction.NO_CHANGE),
    ]
    report = await save_live_decisions(store, decisions, source=Source.FLASHSCORE, now=SAVE_AT)
    assert (report.received, report.ignored, report.applied, report.updated) == (4, 3, 1, 1)
    assert store.matches["made-up-m1"].status is S.NOT_STARTED
    assert store.matches["made-up-m0"].status is S.LIVE


async def test_made_up_an_apply_without_changes_counts_as_unchanged_and_writes_nothing() -> None:
    store = make_store(1)
    report = await save_live_decisions(
        store, [apply_of("made-up-m0")], source=Source.FLASHSCORE, now=SAVE_AT
    )
    assert (report.applied, report.updated, report.unchanged) == (1, 0, 1)
    assert store.queries == 0


async def test_made_up_a_wrong_apply_is_an_error_before_any_query() -> None:
    store = make_store(2)
    change = FieldChange(LiveField.STATUS, S.LIVE)
    with pytest.raises(ValueError, match="no internal match id"):
        await save_live_decisions(
            store,
            [apply_of("made-up-m0", change), apply_of(None, change)],
            source=Source.FLASHSCORE,
            now=SAVE_AT,
        )
    with pytest.raises(ValueError, match="same match"):
        await save_live_decisions(
            store,
            [apply_of("made-up-m0", change), apply_of("made-up-m0", change)],
            source=Source.FLASHSCORE,
            now=SAVE_AT,
        )
    with pytest.raises(ValueError, match="timezone-aware"):
        await save_live_decisions(
            store,
            [apply_of("made-up-m0", change)],
            source=Source.FLASHSCORE,
            now=NOW.replace(tzinfo=None),
        )
    assert store.queries == 0 and store.write_rows == 0


async def test_made_up_kickoff_teams_and_league_are_never_touched() -> None:
    store = make_store(1)
    before = store.matches["made-up-m0"]
    await one_poll(store, record(match_id="src-0", status=S.FINISHED, home_score=3, away_score=3))
    after = store.matches["made-up-m0"]
    assert (after.kickoff, after.league_id, after.home_team_id, after.away_team_id) == (
        before.kickoff,
        before.league_id,
        before.home_team_id,
        before.away_team_id,
    )
    assert set(store.matches) == {"made-up-m0"}  # nothing inserted, nothing deleted
    assert set(store.mappings) == {"src-0"}


@pytest.mark.parametrize("size", [1, 10, 100])
async def test_made_up_the_number_of_queries_per_poll_is_constant(size: int) -> None:
    store = make_store(size)
    feed = [
        record(match_id=f"src-{index}", status=S.LIVE, home_score=1, away_score=0)
        for index in range(size)
    ]
    await one_poll(store, *feed)
    assert store.queries == QUERIES_PER_LIVE_POLL == 3
    assert store.write_rows == size


async def test_made_up_an_empty_feed_makes_no_query() -> None:
    store = make_store(2)
    inputs = await read_live_inputs(store, Source.FLASHSCORE, [])
    assert (dict(inputs.id_map), dict(inputs.stored)) == ({}, {})
    report = await save_live_decisions(store, [], source=Source.FLASHSCORE, now=SAVE_AT)
    assert report.received == 0
    assert store.queries == 0


async def test_made_up_unmapped_source_ids_are_absent_and_cost_no_extra_query() -> None:
    store = make_store(1)
    inputs = await read_live_inputs(store, Source.FLASHSCORE, ["src-0", "src-unknown", "src-0"])
    assert dict(inputs.id_map) == {"src-0": "made-up-m0"}
    assert set(inputs.stored) == {"made-up-m0"}
    assert store.queries == 2
    nothing = await read_live_inputs(store, Source.FLASHSCORE, ["src-unknown"])
    assert (dict(nothing.id_map), dict(nothing.stored)) == ({}, {})
    assert store.queries == 3  # only the mapping read: no live read for no match


# ---- LiveRowUpdate ---------------------------------------------------------------------------


def test_a_live_row_update_is_checked_when_it_is_made() -> None:
    ok = FieldChange(LiveField.STATUS, S.LIVE)
    for bad in (
        dict(match_id="", changes=(ok,)),
        dict(match_id="m", changes=()),
        dict(match_id="m", changes=(ok, ok)),
        dict(match_id="m", changes=(FieldChange(LiveField.STATUS, 3),)),
        dict(match_id="m", changes=(FieldChange(LiveField.STATUS, None),)),
        dict(match_id="m", changes=(FieldChange(LiveField.MINUTE, S.LIVE),)),
        dict(match_id="m", changes=(FieldChange(LiveField.HOME_SCORE, True),)),
    ):
        with pytest.raises(ValueError):
            LiveRowUpdate(source=Source.FLASHSCORE, updated_at=SAVE_AT, **bad)
    with pytest.raises(ValueError, match="timezone-aware"):
        LiveRowUpdate("m", (ok,), Source.FLASHSCORE, NOW.replace(tzinfo=None))


# ---- the repository functions (recording connection) ------------------------------------------


def row(match_id: str = "made-up-m0", **values: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": match_id,
        "kickoff": KICKOFF,
        "status": "live",
        "minute": None,
        "added_time": None,
        "home_score": 2,
        "away_score": 1,
        "source": "flashscore",
    }
    return {**base, **values}


async def test_the_live_read_is_one_query_and_gives_stored_live_states() -> None:
    fake = RecordingConnection([row(), row("made-up-m1", status="half_time", minute=45)])
    states = await get_live_states(
        as_connection(fake), ["made-up-m0", "made-up-m1", "made-up-gone"]
    )
    assert len(fake.calls) == 1
    assert fake.calls[0].query == live_matches._GET_LIVE_STATES
    assert fake.calls[0].params == (["made-up-m0", "made-up-m1", "made-up-gone"],)
    assert set(states) == {"made-up-m0", "made-up-m1"}  # the id that does not exist is absent
    first = states["made-up-m0"]
    assert (first.status, first.home_score, first.away_score) == (S.LIVE, 2, 1)
    assert first.kickoff_utc == KICKOFF and first.source is Source.FLASHSCORE
    assert states["made-up-m1"].minute == 45


async def test_an_empty_read_or_update_makes_no_query() -> None:
    fake = RecordingConnection()
    assert await get_live_states(as_connection(fake), []) == {}
    assert await update_live_fields(as_connection(fake), []) == 0
    assert fake.calls == []


async def test_the_update_is_one_statement_with_a_flag_per_listed_column() -> None:
    fake = RecordingConnection([{"id": "a"}])
    updates = [
        LiveRowUpdate(
            "a",
            (FieldChange(LiveField.STATUS, S.LIVE), FieldChange(LiveField.HOME_SCORE, 1)),
            Source.FLASHSCORE,
            SAVE_AT,
        ),
        LiveRowUpdate(
            "b",
            (FieldChange(LiveField.MINUTE, 45), FieldChange(LiveField.ADDED_TIME, None)),
            Source.FLASHSCORE,
            SAVE_AT,
        ),
    ]
    written = await update_live_fields(as_connection(fake), updates)
    assert written == 1  # the database says one row really changed
    assert len(fake.calls) == 1
    assert fake.calls[0].query == live_matches._UPDATE_LIVE_FIELDS
    params = fake.calls[0].params
    assert isinstance(params, tuple)
    (params,) = params
    assert isinstance(params, Jsonb)
    first, second = params.obj
    assert (first["set_status"], first["status"]) == (True, "live")
    assert (first["set_home_score"], first["home_score"]) == (True, 1)
    assert (first["set_minute"], first["set_added_time"], first["set_away_score"]) == (False,) * 3
    assert (second["set_minute"], second["minute"]) == (True, 45)
    assert (second["set_added_time"], second["added_time"]) == (True, None)  # None is a value
    assert second["set_status"] is False
    assert first["updated_at"] == "2026-12-13T15:38:30+00:00"


def test_the_update_statement_cannot_touch_kickoff_teams_league_or_delete() -> None:
    text = live_matches._UPDATE_LIVE_FIELDS
    lowered = text.lower()
    for banned in ("kickoff", "home_team", "away_team", "league", "delete", "insert", "created_at"):
        assert banned not in lowered
    assert "IS DISTINCT FROM" in text
    assert text.count("UPDATE ") == 1
    # The row only changes when a SET column differs, and updated_at moves with it only.
    assert "WHERE m.id = u.id" in text


async def test_a_match_id_twice_in_one_update_is_refused_before_the_query() -> None:
    fake = RecordingConnection()
    change = (FieldChange(LiveField.STATUS, S.LIVE),)
    update = LiveRowUpdate("a", change, Source.FLASHSCORE, SAVE_AT)
    with pytest.raises(ValueError, match="twice"):
        await update_live_fields(as_connection(fake), [update, update])
    assert fake.calls == []


async def test_driver_errors_are_typed_without_driver_text() -> None:
    update = LiveRowUpdate("a", (FieldChange(LiveField.MINUTE, 1),), Source.FLASHSCORE, SAVE_AT)
    fake = RecordingConnection()
    fake.fail_with = psycopg.errors.CheckViolation(f"detail {SECRET_TEXT}")
    with pytest.raises(DatabaseConstraintError) as raised:
        await update_live_fields(as_connection(fake), [update])
    assert SECRET_TEXT not in str(raised.value)
    read = RecordingConnection()
    read.fail_with = psycopg.errors.SyntaxError(f"near {SECRET_TEXT}")
    with pytest.raises(DatabaseQueryError) as read_error:
        await get_live_states(as_connection(read), ["a"])
    assert SECRET_TEXT not in str(read_error.value)


async def test_the_database_live_store_reuses_the_existing_batch_mapping_lookup() -> None:
    mapping_row = {
        "source_id": "src-0",
        "id": "made-up-m0",
        "league_id": LEAGUE,
        "home_team_id": "h",
        "away_team_id": "a",
        "kickoff": KICKOFF,
        "status": "not_started",
        "home_score": None,
        "away_score": None,
    }
    fake = RecordingConnection([mapping_row])
    store = DatabaseLiveStore(as_connection(fake))
    mapped = await store.read_id_map(Source.FLASHSCORE, ["src-0", "src-1"])
    assert mapped == {"src-0": "made-up-m0"}
    assert len(fake.calls) == 1
    from fanfeed.db import repositories

    assert fake.calls[0].query == repositories._GET_STATES_BY_MAPPING  # the existing statement
