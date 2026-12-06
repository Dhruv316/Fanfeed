"""The fixtures save step (A08b part 1): DECIDE and APPLY on the in-memory fake store.

All data is MADE UP (`tests/fakes/made_up_fixtures.py`). The fake store
(`tests/fakes/fixture_store.py`) is at the same time the match lookup of the normalizer, so every
test normalizes and saves against one consistent made-up database. Nothing here proves that
PostgreSQL accepts the SQL: that is `tests/integration/test_save_fixtures_integration.py`.
"""

import copy
import dataclasses
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from fanfeed.db.repositories import MatchKeyConflictError, StoredMatchState
from fanfeed.domain.enums import MatchStatus
from fanfeed.domain.errors import DatabaseConstraintError, DatabaseQueryError
from fanfeed.normalize.fixtures import NormalizedFixtures, normalize_fixtures
from fanfeed.pipeline.save_fixtures import (
    HoldReason,
    SavePlan,
    SaveReport,
    StoredState,
    apply_plan,
    batch_keys,
    decide_save,
    save_fixtures,
)
from fanfeed.sources.records import FixtureRecord
from tests.fakes.fixture_store import InMemoryFixtureStore
from tests.fakes.made_up_fixtures import (
    ALPHA,
    ALPHA_ID,
    BETA,
    BETA_ID,
    GAMMA,
    GAMMA_ID,
    KICKOFF,
    LATER,
    LEAGUE_ID,
    LEAGUE_IDS,
    LEAGUE_KEY,
    NOW,
    UNKNOWN,
    made_up_matcher,
    made_up_record,
    made_up_result,
)

SAVE_AT = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
LATER_SAVE_AT = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)
OLD_UPDATED_AT = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
NEW_KICKOFF = KICKOFF + timedelta(days=1)


def ids() -> Callable[[], str]:
    counter = iter(range(1, 10_000))
    return lambda: f"made-up-match-{next(counter)}"


async def normalized_for(
    store: InMemoryFixtureStore, *records: FixtureRecord
) -> NormalizedFixtures:
    return await normalize_fixtures(
        made_up_result(*records),
        league_key=LEAGUE_KEY,
        league_ids=LEAGUE_IDS,
        matcher=made_up_matcher(),
        lookup=store,
        now=NOW,
    )


def stored(
    match_id: str,
    home: str = ALPHA_ID,
    away: str = BETA_ID,
    kickoff: datetime = KICKOFF,
    status: MatchStatus = MatchStatus.NOT_STARTED,
    home_score: int | None = None,
    away_score: int | None = None,
) -> StoredMatchState:
    return StoredMatchState(
        id=match_id,
        league_id=LEAGUE_ID,
        home_team_id=home,
        away_team_id=away,
        kickoff=kickoff,
        status=status,
        home_score=home_score,
        away_score=away_score,
    )


def counts(report: SaveReport) -> tuple[int, int, int, int]:
    """(inserted, updated, unchanged, mappings added)"""
    return (report.inserted, report.updated, report.unchanged, report.mappings_added)


async def save(
    store: InMemoryFixtureStore, *records: FixtureRecord, at: datetime = SAVE_AT
) -> SaveReport:
    normalized = await normalized_for(store, *records)
    return await save_fixtures(store, normalized, now=at, new_id=ids())


async def test_made_up_a_new_fixture_is_inserted_with_its_mapping_in_one_transaction() -> None:
    store = InMemoryFixtureStore()
    report = await save(store, made_up_record("src-1", ALPHA, BETA))
    assert report.inserted == 1
    assert report.updated == 0
    assert report.unchanged == 0
    assert report.mappings_added == 1
    assert report.held == ()
    assert store.transactions == 1
    assert store.mappings == {"src-1": "made-up-match-1"}
    row = store.matches["made-up-match-1"]
    assert row.natural_key == (LEAGUE_ID, ALPHA_ID, BETA_ID, KICKOFF)
    assert row.status is MatchStatus.NOT_STARTED
    assert store.updated_at["made-up-match-1"] == SAVE_AT


async def test_made_up_a_changed_status_and_score_update_the_mapped_match() -> None:
    store = InMemoryFixtureStore()
    store.put_match(stored("made-up-m1"), OLD_UPDATED_AT, "src-1")
    record = made_up_record(
        "src-1", ALPHA, BETA, status=MatchStatus.FINISHED, home_score=2, away_score=1
    )
    report = await save(store, record)
    assert counts(report) == (0, 1, 0, 0)
    row = store.matches["made-up-m1"]
    assert row.status is MatchStatus.FINISHED
    assert (row.home_score, row.away_score) == (2, 1)
    assert store.updated_at["made-up-m1"] == SAVE_AT


async def test_made_up_an_unchanged_fixture_writes_nothing_and_keeps_updated_at() -> None:
    store = InMemoryFixtureStore()
    store.put_match(stored("made-up-m1"), OLD_UPDATED_AT, "src-1")
    before = store.snapshot()
    report = await save(store, made_up_record("src-1", ALPHA, BETA))
    assert counts(report) == (0, 0, 1, 0)
    assert store.write_rows == 0
    assert store.snapshot() == before
    assert store.updated_at["made-up-m1"] == OLD_UPDATED_AT
    assert report.written is False


async def test_made_up_a_natural_key_match_gets_a_mapping_and_no_update_if_equal() -> None:
    store = InMemoryFixtureStore()
    store.put_match(stored("made-up-m1"), OLD_UPDATED_AT)
    report = await save(store, made_up_record("src-1", ALPHA, BETA))
    assert counts(report) == (0, 0, 1, 1)
    assert store.mappings == {"src-1": "made-up-m1"}
    assert store.updated_at["made-up-m1"] == OLD_UPDATED_AT
    assert store.write_rows == 1


async def test_made_up_a_natural_key_match_with_new_content_gets_mapping_and_update() -> None:
    store = InMemoryFixtureStore()
    store.put_match(stored("made-up-m1"), OLD_UPDATED_AT)
    record = made_up_record(
        "src-1", ALPHA, BETA, status=MatchStatus.FINISHED, home_score=0, away_score=0
    )
    report = await save(store, record)
    assert counts(report) == (0, 1, 0, 1)
    assert store.mappings == {"src-1": "made-up-m1"}
    assert store.matches["made-up-m1"].status is MatchStatus.FINISHED
    assert store.updated_at["made-up-m1"] == SAVE_AT


async def test_made_up_a_kickoff_change_on_a_mapped_match_updates_the_same_match() -> None:
    store = InMemoryFixtureStore()
    store.put_match(stored("made-up-m1"), OLD_UPDATED_AT, "src-1")
    normalized = await normalized_for(store, made_up_record("src-1", ALPHA, BETA, NEW_KICKOFF))
    assert normalized.to_save[0].kickoff_changed is True
    report = await save_fixtures(store, normalized, now=SAVE_AT, new_id=ids())
    assert (report.inserted, report.updated, report.mappings_added) == (0, 1, 0)
    assert list(store.matches) == ["made-up-m1"]
    assert store.matches["made-up-m1"].kickoff == NEW_KICKOFF
    assert store.mappings == {"src-1": "made-up-m1"}
    assert store.updated_at["made-up-m1"] == SAVE_AT


async def test_made_up_a_collision_holds_that_fixture_only_and_overwrites_nothing() -> None:
    store = InMemoryFixtureStore()
    store.put_match(stored("made-up-m1"), OLD_UPDATED_AT, "src-1")
    store.put_match(stored("made-up-m2", kickoff=NEW_KICKOFF), OLD_UPDATED_AT, "src-2")
    records = (
        made_up_record("src-1", ALPHA, BETA, NEW_KICKOFF),  # would take the key of made-up-m2
        made_up_record("src-3", ALPHA, GAMMA),  # an ordinary new fixture
    )
    normalized = await normalized_for(store, *records)
    before = store.snapshot()
    report = await save_fixtures(store, normalized, now=SAVE_AT, new_id=ids())
    assert (report.inserted, report.updated, report.mappings_added) == (1, 0, 1)
    assert len(report.held) == 1
    held = report.held[0]
    assert held.source_match_id == "src-1"
    assert held.reason is HoldReason.KEY_CONFLICT
    assert "made-up-m1" in held.detail
    assert "made-up-m2" in held.detail
    assert ALPHA not in held.detail
    assert store.matches["made-up-m1"].kickoff == KICKOFF
    assert store.matches["made-up-m2"].kickoff == NEW_KICKOFF
    assert store.updated_at["made-up-m1"] == OLD_UPDATED_AT
    assert store.snapshot() != before  # only the new fixture was written
    assert "src-3" in store.mappings


def test_the_key_conflict_error_is_a_typed_constraint_error_with_ids_only() -> None:
    error = MatchKeyConflictError("made-up-a", "made-up-b")
    assert isinstance(error, DatabaseConstraintError)
    assert error.constraint == "matches_natural_key"
    assert (error.match_id, error.other_match_id) == ("made-up-a", "made-up-b")
    copied = copy.copy(error)
    assert str(copied) == str(error)


async def test_made_up_a_mapped_match_with_other_teams_is_held_and_not_overwritten() -> None:
    store = InMemoryFixtureStore()
    store.put_match(stored("made-up-m1", home=ALPHA_ID, away=GAMMA_ID), OLD_UPDATED_AT, "src-1")
    before = store.snapshot()
    report = await save(store, made_up_record("src-1", ALPHA, BETA))
    assert [item.reason for item in report.held] == [HoldReason.IDENTITY_MISMATCH]
    assert store.snapshot() == before


async def test_made_up_two_fixtures_for_one_stored_match_hold_the_second() -> None:
    store = InMemoryFixtureStore()
    store.put_match(stored("made-up-m1"), OLD_UPDATED_AT, "src-1")
    # src-2 has no mapping but the same natural key as the match that src-1 already points to.
    normalized = await normalized_for(store, made_up_record("src-1", ALPHA, BETA))
    second = dataclasses.replace(normalized.to_save[0], source_match_id="src-2")
    both = dataclasses.replace(normalized, to_save=(normalized.to_save[0], second))
    report = await save_fixtures(store, both, now=SAVE_AT, new_id=ids())
    assert [item.reason for item in report.held] == [HoldReason.MATCH_TARGETED_TWICE]
    assert store.mappings == {"src-1": "made-up-m1"}


async def test_made_up_a_held_fixture_is_never_written_and_is_reported_with_safe_text() -> None:
    store = InMemoryFixtureStore()
    records = (made_up_record("src-1", ALPHA, BETA), made_up_record("src-2", UNKNOWN, BETA))
    report = await save(store, *records)
    assert report.inserted == 1
    assert len(report.held) == 1
    held = report.held[0]
    assert held.source_match_id == "src-2"
    assert held.reason is HoldReason.FLAGS
    assert held.flag_codes == ("unknown_team",)
    assert (held.home_team, held.away_team) == (UNKNOWN, BETA)
    assert "src-2" not in store.mappings
    assert len(store.matches) == 1


async def test_made_up_a_failing_write_leaves_nothing_of_the_league_behind() -> None:
    store = InMemoryFixtureStore()
    store.put_match(stored("made-up-m0", home=GAMMA_ID, away=ALPHA_ID), OLD_UPDATED_AT, "src-0")
    store.fail_on = "add_mappings"
    before = store.snapshot()
    records = (made_up_record("src-1", ALPHA, BETA), made_up_record("src-2", BETA, GAMMA))
    normalized = await normalized_for(store, *records)
    with pytest.raises(DatabaseQueryError):
        await save_fixtures(store, normalized, now=SAVE_AT, new_id=ids())
    assert store.snapshot() == before


async def test_made_up_decide_writes_nothing_even_for_a_store_that_fails_on_any_write() -> None:
    store = InMemoryFixtureStore()
    store.put_match(stored("made-up-m1"), OLD_UPDATED_AT, "src-1")
    store.reject_all_writes = True
    normalized = await normalized_for(
        store,
        made_up_record("src-1", ALPHA, BETA, NEW_KICKOFF),
        made_up_record("src-2", BETA, GAMMA),
    )
    source_ids, keys = batch_keys(normalized)
    state = await store.read_state(normalized.source, source_ids, keys)
    before = store.snapshot()
    plan = decide_save(normalized, state, now=SAVE_AT, new_id=ids())
    assert (len(plan.inserts), len(plan.updates), len(plan.mappings)) == (1, 1, 1)
    assert store.snapshot() == before
    assert store.write_rows == 0
    assert store.calls == ["read_state"]
    with pytest.raises(DatabaseQueryError):
        await apply_plan(store, plan)


async def test_made_up_decide_never_calls_new_id_without_a_new_match() -> None:
    store = InMemoryFixtureStore()
    store.put_match(stored("made-up-m1"), OLD_UPDATED_AT, "src-1")
    normalized = await normalized_for(store, made_up_record("src-1", ALPHA, BETA))
    state = StoredState(
        by_mapping={"src-1": store.matches["made-up-m1"]},
        by_key={store.matches["made-up-m1"].natural_key: store.matches["made-up-m1"]},
    )

    def fail() -> str:
        raise AssertionError("an id was asked for without a new match")

    plan = decide_save(normalized, state, now=SAVE_AT, new_id=fail)
    assert isinstance(plan, SavePlan)
    assert plan.unchanged == 1


async def test_made_up_the_report_counts_a_mixed_batch() -> None:
    store = InMemoryFixtureStore()
    store.put_match(stored("made-up-m1"), OLD_UPDATED_AT, "src-1")  # unchanged
    store.put_match(stored("made-up-m2", home=BETA_ID, away=GAMMA_ID), OLD_UPDATED_AT, "src-2")
    store.put_match(stored("made-up-m3", home=GAMMA_ID, away=ALPHA_ID), OLD_UPDATED_AT)
    records = (
        made_up_record("src-1", ALPHA, BETA),
        made_up_record("src-2", BETA, GAMMA, status=MatchStatus.POSTPONED),  # updated
        made_up_record("src-3", GAMMA, ALPHA),  # natural key: mapping only
        made_up_record("src-4", BETA, ALPHA),  # new
        made_up_record("src-5", UNKNOWN, ALPHA),  # held
    )
    report = await save(store, *records)
    assert report.inserted == 1
    assert report.updated == 1
    assert report.unchanged == 2
    assert report.mappings_added == 2
    assert len(report.held) == 1
    assert report.elapsed_seconds >= 0


async def test_made_up_the_elapsed_time_comes_from_the_injected_timer() -> None:
    store = InMemoryFixtureStore()
    readings = iter([10.0, 12.5])
    normalized = await normalized_for(store, made_up_record("src-1", ALPHA, BETA))
    report = await save_fixtures(
        store, normalized, now=SAVE_AT, new_id=ids(), timer=lambda: next(readings)
    )
    assert report.elapsed_seconds == 2.5


async def test_made_up_the_report_holds_no_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    secret_url = "postgresql://made-up-user:made-up-password@made-up-host.invalid:5432/made_up"
    monkeypatch.setenv("DATABASE_URL", secret_url)
    store = InMemoryFixtureStore()
    report = await save(store, made_up_record("src-1", ALPHA, BETA))
    names = {field.name for field in dataclasses.fields(report)}
    assert not names & {"database_url", "url", "dsn", "password", "secret"}
    text = repr(report)
    for part in ("made-up-user", "made-up-password", "made-up-host", "postgresql://"):
        assert part not in text


@pytest.mark.parametrize("count", [1, 10, 100])
async def test_made_up_the_number_of_store_calls_does_not_depend_on_the_batch_size(
    count: int,
) -> None:
    store = InMemoryFixtureStore()
    records = [
        made_up_record(f"src-{n}", ALPHA, BETA, KICKOFF + timedelta(days=n)) for n in range(count)
    ]
    await save(store, *records)
    assert store.calls == ["read_state", "insert_matches", "update_matches", "add_mappings"]
    assert store.queries == 4  # two reads (ids, keys), one insert, one mapping insert
    assert len(store.matches) == count
    second = await save(store, *records, at=LATER_SAVE_AT)
    assert second.written is False
    assert store.calls[4:] == ["read_state", "insert_matches", "update_matches", "add_mappings"]
    assert store.queries == 6  # a second run only reads


async def test_made_up_the_input_is_not_changed() -> None:
    store = InMemoryFixtureStore()
    store.put_match(stored("made-up-m1"), OLD_UPDATED_AT, "src-1")
    normalized = await normalized_for(
        store,
        made_up_record("src-1", ALPHA, BETA, NEW_KICKOFF),
        made_up_record("src-2", UNKNOWN, BETA),
    )
    before = copy.deepcopy(normalized)
    source_ids, keys = batch_keys(normalized)
    state = await store.read_state(normalized.source, source_ids, keys)
    state_before = copy.deepcopy(state)
    decide_save(normalized, state, now=SAVE_AT, new_id=ids())
    assert normalized == before
    assert state == state_before


async def test_made_up_saving_the_same_input_twice_writes_nothing_the_second_time() -> None:
    store = InMemoryFixtureStore()
    records = (
        made_up_record("src-1", ALPHA, BETA),
        made_up_record(
            "src-2", BETA, GAMMA, status=MatchStatus.FINISHED, home_score=1, away_score=1
        ),
    )
    first = await save(store, *records)
    assert (first.inserted, first.mappings_added) == (2, 2)
    rows_after_first = store.write_rows
    snapshot = store.snapshot()
    second = await save(store, *records, at=LATER_SAVE_AT)
    assert (second.inserted, second.updated, second.mappings_added) == (0, 0, 0)
    assert second.unchanged == 2
    assert store.write_rows == rows_after_first
    assert store.snapshot() == snapshot
    # The very same (now out of date) normalization result: the stored rows decide, not it.
    stale = await normalized_for(InMemoryFixtureStore(), *records)
    third = await save_fixtures(store, stale, now=LATER_SAVE_AT, new_id=ids())
    assert (third.inserted, third.updated, third.mappings_added) == (0, 0, 0)
    assert store.snapshot() == snapshot


async def test_made_up_a_fixture_without_a_score_never_erases_a_stored_score() -> None:
    store = InMemoryFixtureStore()
    finished = stored("made-up-m1", status=MatchStatus.LIVE, home_score=1, away_score=0)
    store.put_match(finished, OLD_UPDATED_AT, "src-1")
    record = made_up_record("src-1", ALPHA, BETA, status=MatchStatus.LIVE)
    report = await save(store, record)
    assert report.updated == 0
    row = store.matches["made-up-m1"]
    assert (row.home_score, row.away_score) == (1, 0)


async def test_made_up_a_missing_fixture_is_not_deleted_or_changed() -> None:
    store = InMemoryFixtureStore()
    store.put_match(stored("made-up-m1"), OLD_UPDATED_AT, "src-1")
    store.put_match(stored("made-up-m2", home=BETA_ID, away=GAMMA_ID), OLD_UPDATED_AT, "src-2")
    before = copy.deepcopy(store.matches["made-up-m2"])
    await save(store, made_up_record("src-1", ALPHA, BETA))
    assert store.matches["made-up-m2"] == before
    assert store.updated_at["made-up-m2"] == OLD_UPDATED_AT
    assert store.mappings["src-2"] == "made-up-m2"


async def test_made_up_a_naive_now_is_refused_before_anything_is_read() -> None:
    store = InMemoryFixtureStore()
    normalized = await normalized_for(store, made_up_record("src-1", ALPHA, BETA))
    with pytest.raises(ValueError, match="timezone-aware"):
        await save_fixtures(store, normalized, now=datetime(2026, 12, 7, 9, 0))
    assert store.calls == []
    assert store.transactions == 0


async def test_made_up_a_later_kickoff_far_away_is_an_ordinary_update() -> None:
    store = InMemoryFixtureStore()
    store.put_match(stored("made-up-m1"), OLD_UPDATED_AT, "src-1")
    report = await save(store, made_up_record("src-1", ALPHA, BETA, LATER))
    assert report.updated == 1
    assert store.matches["made-up-m1"].kickoff == LATER
