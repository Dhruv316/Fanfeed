"""The A14c step 4 flows, OFFLINE: read, decide, save in a loop on the in-memory repository.

The events are the REAL ones of the finished match Atletico Madrid v Real Betis (both sources),
parsed by the real parsers. Every change over time is MADE UP and labeled where it happens: no real
disallowed goal and no real changing event list exists. The final score 5-6 is an EXTERNAL HINT.

The fake repository follows the SQL of the real one but proves nothing about PostgreSQL; the same
flows run on a real PostgreSQL in `tests/integration/test_event_flows_integration.py`. Here the
focus is the decision loop: what is held, what is written at each poll, the restart rule and the
goal consistency report. Tests that need a real sample skip with a reason when it is absent.
"""

import dataclasses
from collections.abc import Sequence
from datetime import datetime

import pytest

from fanfeed.config.event_update import EventUpdateSettings
from fanfeed.db.match_events import StoredEventRow
from fanfeed.domain.enums import CardColour, EventStatus, EventType, Source
from fanfeed.pipeline.save_events import read_stored_events
from fanfeed.sources.records import EventRecord
from fanfeed.validate.event_identity import event_dedupe_keys
from fanfeed.validate.event_update import decide_event_updates
from fanfeed.validate.event_update_flags import EventFlagCode
from fanfeed.validate.event_update_types import (
    EventAction,
    EventHoldState,
    GoalConsistencyFlag,
    MatchContext,
)
from tests.fakes.event_store import InMemoryEventStore, Table
from tests.flows.kit import (
    DEFAULT_SETTINGS,
    HINT_SCORE,
    SOURCES,
    LoopResult,
    RealEvents,
    context_for,
    corrected,
    goals_of,
    parse_real_events,
    poll_time,
    run_loop,
    samples_missing,
    with_score,
    without,
)

_REASON = samples_missing()
pytestmark = pytest.mark.skipif(_REASON is not None, reason=_REASON or "")

MATCH, HOME_ID, AWAY_ID = "made-up-match", "made-up-home", "made-up-away"


class Loop:
    """Keeps the repository, the hold state and the clock between polls of ONE source."""

    def __init__(self, source: Source, settings: EventUpdateSettings = DEFAULT_SETTINGS) -> None:
        self.source = source
        self.settings = settings
        self.events: RealEvents = parse_real_events(source)
        self.store = InMemoryEventStore()
        self.hold_state = EventHoldState()
        self.polls = 0
        self.most_rows = 0

    def context(self, score: tuple[int, int] | None = HINT_SCORE) -> MatchContext:
        return context_for(
            self.events, match_id=MATCH, home_team_id=HOME_ID, away_team_id=AWAY_ID, score=score
        )

    def key_of(self, record: EventRecord) -> str:
        records = self.events.records
        return event_dedupe_keys(self.context(), records)[records.index(record)]

    async def poll(
        self,
        records: Sequence[EventRecord],
        score: tuple[int, int] | None = HINT_SCORE,
    ) -> LoopResult:
        self.polls += 1
        done = await run_loop(
            self.store,
            self.context(score),
            self.source,
            records,
            poll_time(self.polls),
            self.hold_state,
            self.settings,
        )
        self.hold_state = done.hold_state
        # Events are never deleted: the row count never goes down.
        assert len(self.store.rows) >= self.most_rows
        self.most_rows = len(self.store.rows)
        return done

    def restart(self) -> None:
        """A service restart: the in-memory hold state is gone, the database is not."""
        self.hold_state = EventHoldState()

    def snapshot(self) -> tuple[Table, dict[tuple[str, str], datetime]]:
        rows, stamps = self.store.snapshot()
        return rows, dict(stamps)

    def valid_goals(self) -> tuple[int, int]:
        home = away = 0
        for row in self.store.rows.values():
            if row.type is EventType.GOAL and row.status is EventStatus.VALID:
                home += row.team_id == HOME_ID
                away += row.team_id == AWAY_ID
        return home, away

    def row(self, record: EventRecord) -> StoredEventRow:
        return self.store.rows[(MATCH, self.key_of(record))]


def _score_after_void(side: str) -> tuple[int, int]:
    """MADE UP: the score the test passes once one real goal of `side` is voided."""
    return (
        (HINT_SCORE[0] - 1, HINT_SCORE[1])
        if side == "home"
        else (
            HINT_SCORE[0],
            HINT_SCORE[1] - 1,
        )
    )


def _agree(done: LoopResult, score: tuple[int, int]) -> None:
    report = done.result.consistency
    assert report is not None
    assert (report.home_score, report.away_score) == score
    assert report.consistent is True and report.flag is None


# ---- VAR flow ---------------------------------------------------------------------------------


@pytest.mark.parametrize("source", SOURCES)
@pytest.mark.parametrize("side", ["home", "away"])
async def test_var_flow_hold_void_quiet_hold_reinstate_quiet(source: Source, side: str) -> None:
    loop = Loop(source)
    everything = loop.events.records
    name = loop.events.home_name if side == "home" else loop.events.away_name
    gone = goals_of(everything, name)[0]  # MADE UP: this real goal is "disallowed by VAR"
    key = loop.key_of(gone)
    short = without(everything, gone)
    after_void = _score_after_void(side)

    first = await loop.poll(everything)
    assert first.report.inserted == 22 and first.report.written == 22
    assert loop.valid_goals() == HINT_SCORE
    _agree(first, HINT_SCORE)

    before = loop.snapshot()
    held = await loop.poll(short)  # poll 2: the goal is missing, HELD
    assert (held.report.held, held.report.written) == (1, 0)
    assert held.report.held_flags == ((EventFlagCode.EVENT_VANISHED, 1),)
    assert loop.snapshot() == before and len(loop.store.apply_calls) == 1
    _agree(held, HINT_SCORE)  # a held void is not applied yet

    voided = await loop.poll(short, after_void)  # poll 3: the confirming poll, VOID
    assert (voided.report.voided, voided.report.written) == (1, 1)
    row = loop.row(gone)
    assert row.status is EventStatus.VOIDED and row.voided_at == poll_time(3)
    assert loop.store.updated_at[(MATCH, key)] == poll_time(3)
    for other, value in before[0].items():
        if other != (MATCH, key):
            assert loop.store.rows[other] == value  # the other rows are untouched
            assert loop.store.updated_at[other] == before[1][other]
    assert len(loop.store.rows) == 22 and loop.valid_goals() == after_void
    _agree(voided, after_void)

    after_poll_3 = loop.snapshot()
    quiet = await loop.poll(short, after_void)  # poll 4: identical, nothing to say
    assert quiet.report.written == 0 and len(loop.store.apply_calls) == 2
    assert {d.action for d in quiet.decisions} == {EventAction.NO_CHANGE}
    assert loop.snapshot() == after_poll_3
    _agree(quiet, after_void)

    back = await loop.poll(everything, after_void)  # poll 5: the goal is back, HELD
    assert (back.report.held, back.report.written) == (1, 0)
    assert back.report.held_flags == ((EventFlagCode.EVENT_REINSTATED_PENDING, 1),)
    assert loop.snapshot() == after_poll_3
    _agree(back, after_void)

    reinstated = await loop.poll(everything)  # poll 6: the confirming poll, REINSTATE
    assert (reinstated.report.reinstated, reinstated.report.written) == (1, 1)
    row = loop.row(gone)
    assert row.status is EventStatus.VALID and row.voided_at is None
    assert loop.store.updated_at[(MATCH, key)] == poll_time(6)
    assert loop.valid_goals() == HINT_SCORE
    _agree(reinstated, HINT_SCORE)

    final = loop.snapshot()
    again = await loop.poll(everything)  # poll 7: identical, nothing
    assert again.report.written == 0 and loop.snapshot() == final
    assert len(loop.store.apply_calls) == 3  # inserts, void, reinstate: no other batch was sent
    assert not loop.hold_state.holds


# ---- glitch, empty list -----------------------------------------------------------------------


@pytest.mark.parametrize("source", SOURCES)
async def test_a_goal_that_vanishes_for_one_poll_is_held_then_cleared_and_nothing_is_written(
    source: Source,
) -> None:
    loop = Loop(source)
    everything = loop.events.records
    gone = goals_of(everything, loop.events.home_name)[2]  # MADE UP: one poll without it
    await loop.poll(everything)
    before = loop.snapshot()

    held = await loop.poll(without(everything, gone))
    assert held.report.held == 1 and loop.hold_state.holds
    cleared = await loop.poll(everything)
    assert cleared.report.written == 0 and cleared.report.held == 0
    assert any(
        EventFlagCode.HOLD_CLEARED in d.flag_codes
        for d in cleared.decisions
        if d.dedupe_key == loop.key_of(gone)
    )
    assert not loop.hold_state.holds and loop.snapshot() == before
    assert len(loop.store.apply_calls) == 1  # only the first insert batch ever left the step

    # A cleared hold leaves nothing behind: the next vanishing starts again at one agreeing poll.
    again = await loop.poll(without(everything, gone))
    assert (again.report.held, again.report.voided, again.report.written) == (1, 0, 0)
    assert loop.snapshot() == before


@pytest.mark.parametrize("source", SOURCES)
async def test_an_empty_list_is_held_never_voids_and_a_normal_list_clears_the_hold(
    source: Source,
) -> None:
    loop = Loop(source)
    everything = loop.events.records
    await loop.poll(everything)
    before = loop.snapshot()

    first_empty = await loop.poll([])
    assert (first_empty.report.held, first_empty.report.written) == (22, 0)
    assert first_empty.report.held_flags == (
        (EventFlagCode.EMPTY_EVENT_LIST, 22),
        (EventFlagCode.EVENT_VANISHED, 22),
    )
    for _ in range(6):  # repeated empty lists never confirm anything
        repeat = await loop.poll([])
        assert (repeat.report.voided, repeat.report.written) == (0, 0)
        assert loop.snapshot() == before
    # Even after the holds are older than the expiry (MADE UP: a poll 20 minutes later).
    loop.polls += 40
    late = await loop.poll([])
    assert late.report.voided == 0 and late.report.written == 0
    assert loop.snapshot() == before

    normal = await loop.poll(everything)
    assert normal.report.written == 0 and normal.report.held == 0
    assert not loop.hold_state.holds and loop.snapshot() == before
    assert len(loop.store.apply_calls) == 1


# ---- update flow ------------------------------------------------------------------------------


def _differing_columns(before: StoredEventRow, after: StoredEventRow) -> set[str]:
    left, right = dataclasses.asdict(before), dataclasses.asdict(after)
    return {name for name in left if left[name] != right[name]}


async def test_flashscore_update_flow_keeps_the_incident_key() -> None:
    loop = Loop(Source.FLASHSCORE)
    everything = list(loop.events.records)
    penalty = everything[5]  # the real 81' goal that has no assist
    assert penalty.type is EventType.GOAL and penalty.assist_player_name is None
    key = loop.key_of(penalty)
    await loop.poll(everything)

    def update_one(index: int, **changes: object) -> list[EventRecord]:
        changed = list(everything)
        changed[index] = corrected(everything[index], **changes)
        return changed

    # MADE UP: an assist appears (a real team-mate name from the same sample).
    before = loop.snapshot()
    done = await loop.poll(update_one(5, assist_player_name="Baena A."))
    assert (done.report.updated, done.report.written) == (1, 1)
    row = loop.row(penalty)
    assert row.assist_player_name == "Baena A." and row.dedupe_key == key
    assert _differing_columns(before[0][(MATCH, key)], row) == {"assist_player_name"}
    assert loop.store.updated_at[(MATCH, key)] == poll_time(2)
    for other, value in before[0].items():
        if other != (MATCH, key):
            assert loop.store.rows[other] == value
            assert loop.store.updated_at[other] == before[1][other]

    steady = loop.snapshot()
    same = await loop.poll(update_one(5, assist_player_name="Baena A."))
    assert same.report.written == 0 and loop.snapshot() == steady

    # MADE UP: a player name is corrected under the same incident id; the key stays.
    scorer = everything[3]
    before = loop.snapshot()
    corrected_name = update_one(5, assist_player_name="Baena A.")
    corrected_name[3] = corrected(scorer, player_name="David Jonathan")
    done = await loop.poll(corrected_name)
    assert (done.report.updated, done.report.written) == (1, 1)
    changed = loop.store.rows[(MATCH, loop.key_of(scorer))]
    assert changed.player_name == "David Jonathan"
    assert changed.source_event_id == scorer.source_event_id
    assert _differing_columns(before[0][(MATCH, loop.key_of(scorer))], changed) == {"player_name"}
    steady = loop.snapshot()
    assert (await loop.poll(corrected_name)).report.written == 0
    assert loop.snapshot() == steady

    # MADE UP: the assist is withdrawn again (None is a real value).
    withdrawn = list(corrected_name)
    withdrawn[5] = everything[5]
    done = await loop.poll(withdrawn)
    assert (done.report.updated, done.report.written) == (1, 1)
    assert loop.row(penalty).assist_player_name is None
    assert len(loop.store.rows) == 22


@pytest.mark.parametrize("source", SOURCES)
async def test_a_card_colour_correction_updates_the_row_and_keeps_the_key_in_both_sources(
    source: Source,
) -> None:
    loop = Loop(source)
    everything = list(loop.events.records)
    index = next(i for i, r in enumerate(everything) if r.type is EventType.CARD)
    card = everything[index]
    await loop.poll(everything)
    before = loop.snapshot()
    changed = list(everything)
    changed[index] = corrected(card, colour=CardColour.RED)  # MADE UP
    assert loop.key_of(card) == event_dedupe_keys(loop.context(), changed)[index]
    done = await loop.poll(changed)
    assert (done.report.updated, done.report.written) == (1, 1)
    row = loop.store.rows[(MATCH, loop.key_of(card))]
    assert row.colour is CardColour.RED
    assert _differing_columns(before[0][(MATCH, loop.key_of(card))], row) == {"colour"}
    steady = loop.snapshot()
    assert (await loop.poll(changed)).report.written == 0 and loop.snapshot() == steady


async def test_scores365_assist_that_appears_doubles_the_goal_for_one_confirming_poll() -> None:
    """OBSERVATION (made up change): 365Scores keys goals by their players, the assist included.

    So when an assist appears, the old event vanishes and a new one is inserted. For one
    confirming poll the goal exists twice as valid, and the consistency report says so.
    """
    loop = Loop(Source.SCORES365)
    everything = list(loop.events.records)
    plain = everything[17]  # the real 81' Grimaldo goal, no assist in this source
    assert plain.type is EventType.GOAL and plain.assist_player_name is None
    await loop.poll(everything)
    changed = list(everything)
    changed[17] = corrected(plain, assist_player_name="Giuliano Simeone")  # MADE UP

    doubled = await loop.poll(changed)
    assert (doubled.report.inserted, doubled.report.held, doubled.report.voided) == (1, 1, 0)
    assert len(loop.store.rows) == 23 and loop.valid_goals() == (HINT_SCORE[0] + 1, HINT_SCORE[1])
    report = doubled.result.consistency
    assert report is not None and report.flag is GoalConsistencyFlag.GOALS_VS_SCORE_MISMATCH

    settled = await loop.poll(changed)
    assert (settled.report.voided, settled.report.written) == (1, 1)
    assert len(loop.store.rows) == 23 and loop.valid_goals() == HINT_SCORE
    _agree(settled, HINT_SCORE)


# ---- restart ----------------------------------------------------------------------------------


@pytest.mark.parametrize("source", SOURCES)
@pytest.mark.parametrize("confirm", [2, 3, 4])
async def test_a_restart_in_the_middle_of_a_hold_voids_only_after_the_configured_polls_after_it(
    source: Source, confirm: int
) -> None:
    loop = Loop(source, EventUpdateSettings(event_vanish_confirm_polls=confirm))
    everything = loop.events.records
    gone = goals_of(everything, loop.events.away_name)[1]  # MADE UP
    short = without(everything, gone)
    await loop.poll(everything)
    before = loop.snapshot()

    for _ in range(confirm - 1):  # one poll short of the void
        assert (await loop.poll(short)).report.written == 0
    assert loop.hold_state.holds
    loop.restart()  # the hold state is lost

    for _ in range(confirm - 1):  # after the restart the count starts again
        done = await loop.poll(short)
        assert done.report.written == 0 and done.report.voided == 0
        assert loop.snapshot() == before  # no wrong value is ever written
    final = await loop.poll(short)
    assert (final.report.voided, final.report.written) == (1, 1)
    assert loop.row(gone).status is EventStatus.VOIDED
    assert len(loop.store.rows) == 22


@pytest.mark.parametrize("source", SOURCES)
async def test_a_restart_in_the_middle_of_a_reinstate_hold_reinstates_only_after_the_full_count(
    source: Source,
) -> None:
    loop = Loop(source)
    everything = loop.events.records
    gone = goals_of(everything, loop.events.home_name)[0]  # MADE UP
    short = without(everything, gone)
    await loop.poll(everything)
    await loop.poll(short)
    await loop.poll(short)
    assert loop.row(gone).status is EventStatus.VOIDED
    voided = loop.snapshot()

    assert (await loop.poll(everything)).report.held == 1  # reinstate pending
    loop.restart()
    again = await loop.poll(everything)  # held again, from the start
    assert (again.report.held, again.report.written) == (1, 0)
    assert loop.snapshot() == voided
    done = await loop.poll(everything)
    assert (done.report.reinstated, done.report.written) == (1, 1)
    assert loop.row(gone).status is EventStatus.VALID


# ---- goal consistency -------------------------------------------------------------------------


@pytest.mark.parametrize("source", SOURCES)
async def test_the_report_of_the_deciding_poll_follows_the_score_it_was_given(
    source: Source,
) -> None:
    """The void poll agrees with the NEW score and would disagree with the OLD one (pure call)."""
    loop = Loop(source)
    everything = loop.events.records
    gone = goals_of(everything, loop.events.home_name)[0]  # MADE UP
    short = without(everything, gone)
    await loop.poll(everything)
    await loop.poll(short)
    stored = await read_stored_events(loop.store, source, loop.context())

    def decide(score: tuple[int, int]) -> GoalConsistencyFlag | None:
        result = decide_event_updates(
            with_score(loop.context(), score),
            stored,
            short,
            source=source,
            complete=True,
            hold_state=loop.hold_state,
            now=poll_time(3),
            settings=DEFAULT_SETTINGS,
        )
        assert result.consistency is not None
        return result.consistency.flag

    assert decide((4, 6)) is None  # the void is confirmed by this poll: 4 home goals remain
    assert decide(HINT_SCORE) is GoalConsistencyFlag.GOALS_VS_SCORE_MISMATCH
