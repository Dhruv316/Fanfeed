"""A14 step 3: the PROPERTY TEST of `decide_event_updates`. MADE UP random sequences, FIXED seed.

SEED = 20261218, SEQUENCES = 3000. Every record is MADE UP (built from the real record shapes);
there is no real example of a disallowed goal or of an event list that changes over time.

Each sequence is one match with the events of TWO sources in one store (Flashscore with incident
ids, 365Scores with natural keys). The caller keeps one `EventHoldState` per source, like the real
pipeline will. A poll belongs to one source and may: repeat the last list (so holds get
confirmed), make events appear, vanish and reappear, repeat an identical event (a natural key
ordinal), correct an event (another assist, another minute), give an EMPTY list, give a PARTIAL
list (`complete=False`), drop several events at once (a bulk), jump the clock past the hold
expiry, and RESTART (the `EventHoldState` of both sources is discarded). The settings of the
sequence are drawn at random too (confirm polls, reinstate polls, bulk limit, empty tolerance).

After EVERY call the invariants below are asserted. The oracle is written out here, independent of
the code under test: for every stored event it keeps the times of the polls in a row that said
"absent" (valid event) or "present" (voided event) since the last restart, and a void or a
reinstate needs the configured number of them inside the expiry window.

INVARIANTS
 1. no event is ever deleted (every stored key stays, the store only grows by inserts);
 2. the keys are unique per source;
 3. nothing of another source ever changes;
 4. a `void` needs the configured number of agreeing polls (oracle), a COMPLETE and NON-EMPTY list
    in which the event is missing, and the flag `event_vanished` (never `empty_event_list`);
 5. a `reinstate` needs the configured number of polls with the event present (oracle);
 6. a PARTIAL list never voids, holds or confirms anything by absence;
 7. an EMPTY list never voids anything and writes nothing (no insert, no update);
 8. after a restart nothing is applied earlier than the configured polls AFTER the restart (the
    first poll after a restart never voids or reinstates, and the oracle restarts its counts);
 9. every decision is explained: an insert is a new key, an update lists only real differences and
    carries `event_corrected`, a hold carries a hold code and fits the stored status, a void and a
    reinstate carry the code of the hold they confirm, and a plain no_change has only information
    flags;
10. the same input again (after the decisions are applied, with the new hold state) gives no
    insert and no update, and gives only `no_change` when nothing was held;
11. the consistency report equals an independent count of the valid goals of the source in the
    store AFTER the decisions, never raises, and a different match score changes no decision,
    hold state, count or flag;
12. the inputs are never changed (deep copies compared on every tenth call).
"""

import copy
import random
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

from fanfeed.config.event_update import EventUpdateSettings
from fanfeed.domain.enums import CardColour, EventStatus, EventType, Source
from fanfeed.sources.records import EventRecord
from fanfeed.validate.event_identity import event_dedupe_keys
from fanfeed.validate.event_update import decide_event_updates
from fanfeed.validate.event_update_flags import EVENT_FLAG_RULES
from fanfeed.validate.event_update_flags import EventFlagCode as F
from fanfeed.validate.event_update_types import (
    EventAction,
    EventHoldState,
    EventUpdateResult,
    MatchContext,
    StoredEvent,
)
from tests.unit.event_identity_helpers import AWAY, HOME, card, goal, substitution
from tests.unit.event_update_helpers import apply_decisions

SEED = 20261218
SEQUENCES = 3000
A = EventAction
START = datetime(2026, 12, 18, 15, 0, tzinfo=UTC)
SOURCES = (Source.FLASHSCORE, Source.SCORES365)
INFO_ONLY = {F.HOLD_CLEARED, F.HOLD_EXPIRED, F.EMPTY_LIST_TOLERATED, F.MINUTE_IMPOSSIBLE}
Entry = tuple[int, int]  # (slot, variant)


def _make_record(source: Source, slot: int, variant: int, kind: int) -> EventRecord:
    """MADE UP record of a slot. Variant 1 is the corrected version of the same event."""
    minute = 3 + slot * 9
    team = HOME if slot % 2 == 0 else AWAY
    incident = f"fs-{slot}" if source is Source.FLASHSCORE else None
    if kind == 0:
        corrected = variant == 1 and source is Source.FLASHSCORE
        assist = f"Assist {slot}" if corrected or slot % 3 == 0 else None
        shown = minute + 1 if variant == 1 and source is Source.SCORES365 else minute
        return goal(
            source=source,
            team=team,
            minute=shown,
            player=f"Scorer {slot}",
            assist=assist,
            incident_id=incident,
        )
    if kind == 1:
        shown = minute + 1 if variant == 1 and source is Source.SCORES365 else minute
        colour = (
            CardColour.RED if variant == 1 and source is Source.FLASHSCORE else CardColour.YELLOW
        )
        return card(
            source=source,
            team=team,
            minute=shown,
            player=f"Carded {slot}",
            colour=colour,
            incident_id=incident,
        )
    shown = minute + 1 if variant == 1 and source is Source.SCORES365 else minute
    return substitution(
        source=source,
        team=team,
        minute=shown,
        player_on=f"On {slot}",
        player_off=f"Off {slot}",
        incident_id=incident,
    )


@dataclass
class Oracle:
    """What the property test knows about one source, independent of the code under test."""

    vanish: dict[str, list[datetime]] = field(default_factory=dict)
    present: dict[str, list[datetime]] = field(default_factory=dict)
    empty_polls: int = 0
    polls_since_restart: int = 0


@dataclass
class Stats:
    """What the generator reached (a guard test asserts the interesting paths are hit)."""

    sequences: int = 0
    calls: int = 0
    actions: Counter[str] = field(default_factory=Counter)
    flags: Counter[str] = field(default_factory=Counter)
    events: Counter[str] = field(default_factory=Counter)


@dataclass
class World:
    rng: random.Random
    settings: EventUpdateSettings
    context: MatchContext
    kinds: dict[int, int]
    current: dict[Source, list[Entry]]
    store: list[StoredEvent] = field(default_factory=list)
    holds: dict[Source, EventHoldState] = field(
        default_factory=lambda: {s: EventHoldState() for s in SOURCES}
    )
    oracle: dict[Source, Oracle] = field(default_factory=lambda: {s: Oracle() for s in SOURCES})
    now: datetime = START
    slots: int = 7
    calm: bool = False
    comeback: tuple[Source, int] | None = None  # (source, polls left): a voided event returns

    def records(self, source: Source, entries: list[Entry]) -> list[EventRecord]:
        return [_make_record(source, s, v, self.kinds[s]) for s, v in entries]

    def restart(self) -> None:
        self.holds = {s: EventHoldState() for s in SOURCES}
        self.oracle = {s: Oracle() for s in SOURCES}

    def next_list(self, source: Source, stats: Stats) -> tuple[list[Entry], bool]:
        """The next list of `source` and whether it is complete. Updates the source's truth."""
        rng = self.rng
        current = self.current[source]
        draw = rng.random()
        if self.comeback is not None and self.comeback[0] is source:
            polls_left = self.comeback[1]
            self.comeback = (source, polls_left - 1) if polls_left > 1 else None
            # First poll: the missing events come back. The next ones repeat, so the reinstate
            # can be confirmed.
            draw = 0.99 if polls_left == 3 else 0.0
        if self.calm and 0.38 <= draw < 0.87 and rng.random() < 0.75:
            draw = 0.0  # a calm sequence repeats its list more often, so holds get confirmed
        complete = True
        if draw < 0.38:
            pass
        elif draw < 0.58:
            for slot in rng.sample(range(self.slots), rng.randint(1, 2)):
                if any(s == slot for s, _ in current):
                    current = [e for e in current if e[0] != slot]
                else:
                    current = sorted([*current, (slot, 0)])
        elif draw < 0.62:
            current = []
        elif draw < 0.72:
            complete = False
            shown = [e for e in current if rng.random() < 0.6]
            return shown, complete
        elif draw < 0.77:
            drop = {e[0] for e in current}
            keep = rng.sample(
                sorted(drop), max(0, len(drop) - self.settings.event_max_voided_per_round - 1)
            )
            current = [e for e in current if e[0] in keep]
        elif draw < 0.82 and source is Source.SCORES365 and current:
            current = sorted([*current, rng.choice(current)])
        elif draw < 0.87 and current:
            index = rng.randrange(len(current))
            slot, variant = current[index]
            current = [*current[:index], (slot, 1 - variant), *current[index + 1 :]]
        elif draw >= 0.87:
            # Events reappear: every slot that is missing comes back (as its first version).
            have = {slot for slot, _ in current}
            current = sorted([*current, *((s, 0) for s in range(self.slots) if s not in have)])
        self.current[source] = current
        return current, complete


def _oracle_update(
    world: World,
    source: Source,
    before: list[StoredEvent],
    keys: list[str],
    complete: bool,
    now: datetime,
) -> tuple[dict[str, int], dict[str, int]]:
    """Move the oracle past this poll. Returns the agreeing polls inside the expiry window per
    stored key (vanish run, present run) as they are AT this poll."""
    oracle = world.oracle[source]
    settings = world.settings
    expiry = timedelta(seconds=settings.event_hold_expiry_seconds)
    mine = [e for e in before if e.source is source]
    seen = set(keys)
    oracle.polls_since_restart += 1
    valid = [e for e in mine if e.status is EventStatus.VALID]
    tolerated = False
    if complete and not keys and valid:
        oracle.empty_polls += 1
        tolerated = oracle.empty_polls <= settings.event_empty_polls_tolerated
    elif not complete and not keys:
        pass
    else:
        oracle.empty_polls = 0
    for event in mine:
        key = event.dedupe_key
        if event.status is EventStatus.VALID:
            oracle.present.pop(key, None)
            if key in seen:
                oracle.vanish.pop(key, None)
            elif complete and keys:
                oracle.vanish.setdefault(key, []).append(now)
            elif complete and not tolerated:
                oracle.vanish.pop(key, None)
        else:
            oracle.vanish.pop(key, None)
            if key in seen:
                oracle.present.setdefault(key, []).append(now)
            elif complete:
                oracle.present.pop(key, None)
    window = {
        key: sum(1 for t in times if now - t <= expiry) for key, times in oracle.vanish.items()
    }
    window_present = {
        key: sum(1 for t in times if now - t <= expiry) for key, times in oracle.present.items()
    }
    return window, window_present


def _check_call(
    world: World,
    source: Source,
    records: list[EventRecord],
    complete: bool,
    before: list[StoredEvent],
    result: EventUpdateResult,
    now: datetime,
    stats: Stats,
) -> list[StoredEvent]:
    settings = world.settings
    context = world.context
    keys = list(event_dedupe_keys(context, records))
    vanish_window, present_window = _oracle_update(world, source, before, keys, complete, now)
    first_after_restart = world.oracle[source].polls_since_restart == 1
    mine = {e.dedupe_key: e for e in before if e.source is source}
    present = set(keys)
    decisions = result.decisions
    assert len({d.dedupe_key for d in decisions}) == len(decisions), "one decision per key"

    for decision in decisions:
        key, action = decision.dedupe_key, decision.action
        codes = set(decision.flag_codes)
        assert codes <= set(EVENT_FLAG_RULES)
        old = mine.get(key)
        stats.actions[action.value] += 1
        for code in codes:
            stats.flags[code.value] += 1
        if action is A.INSERT:
            assert old is None and key in present, "an insert is a new key of the list"
            assert codes <= INFO_ONLY
        elif action is A.NO_CHANGE:
            assert codes <= INFO_ONLY, f"a plain no_change with {codes}"
        elif action is A.UPDATE:
            assert old is not None and old.status is EventStatus.VALID and key in present
            assert F.EVENT_CORRECTED in codes
            assert decision.changes
            for change in decision.changes:
                assert getattr(old, change.field.value) != change.value, "a real difference only"
        elif action is A.HOLD:
            assert any(EVENT_FLAG_RULES[c].creates_hold for c in codes)
            if decision.held_action is A.VOID:
                assert old is not None and old.status is EventStatus.VALID
                assert key not in present and complete, "only a complete list holds a vanish"
                assert F.EVENT_VANISHED in codes
            elif decision.held_action is A.REINSTATE:
                assert old is not None and old.status is EventStatus.VOIDED and key in present
                assert F.EVENT_REINSTATED_PENDING in codes
            else:
                raise AssertionError(f"unexpected held action {decision.held_action}")
        elif action is A.VOID:
            assert old is not None and old.status is EventStatus.VALID
            assert key not in present and complete and keys, "a void needs a complete full list"
            assert F.EVENT_VANISHED in codes and F.EMPTY_EVENT_LIST not in codes
            assert vanish_window.get(key, 0) >= settings.event_vanish_confirm_polls, "too early"
            assert not first_after_restart, "a restart only delays"
        elif action is A.REINSTATE:
            assert old is not None and old.status is EventStatus.VOIDED and key in present
            assert F.EVENT_REINSTATED_PENDING in codes
            assert present_window.get(key, 0) >= settings.event_reinstate_confirm_polls, "too early"
            assert not first_after_restart, "a restart only delays"
    if not complete:
        for decision in decisions:
            assert decision.action is not A.VOID
            assert not set(decision.flag_codes) & {
                F.EVENT_VANISHED,
                F.MASS_VANISH,
                F.EMPTY_EVENT_LIST,
            } or (decision.action is A.NO_CHANGE), "a partial list never holds by absence"
    if not records and complete:
        assert all(d.action is not A.VOID for d in decisions), "an empty list never voids"
        assert all(d.action not in (A.INSERT, A.UPDATE) for d in decisions)

    after = apply_decisions(world.store, decisions, records)
    # 1, 2, 3: never deleted, unique keys per source, other sources untouched.
    old_keys = {(e.source, e.dedupe_key) for e in before}
    new_keys = [(e.source, e.dedupe_key) for e in after]
    assert old_keys <= set(new_keys), "an event was deleted"
    assert len(new_keys) == len(set(new_keys)), "a key is stored twice"
    assert len(after) == len(before) + sum(1 for d in decisions if d.action is A.INSERT)
    assert [e for e in after if e.source is not source] == [
        e for e in before if e.source is not source
    ], "an event of the other source changed"
    # 11: the report equals an independent count over the store after the decisions.
    report = result.consistency
    assert report is not None
    goals = [
        e
        for e in after
        if e.source is source and e.type is EventType.GOAL and e.status is EventStatus.VALID
    ]
    assert report.home_goals == sum(1 for e in goals if e.team_id == context.home_team_id)
    assert report.away_goals == sum(1 for e in goals if e.team_id == context.away_team_id)
    assert (report.home_score, report.away_score) == (context.home_score, context.away_score)
    assert report.other_goals == 0
    stats.events["consistent" if report.consistent else "inconsistent"] += 1
    return after


def _check_side_calls(
    world: World,
    source: Source,
    records: list[EventRecord],
    complete: bool,
    result: EventUpdateResult,
    after: list[StoredEvent],
    now: datetime,
    check_context: bool,
) -> None:
    """Invariant 10 (the same input again) and 11 (another score changes no decision)."""
    settings = world.settings
    context = world.context
    again = decide_event_updates(
        context,
        after,
        records,
        source=source,
        complete=complete,
        hold_state=result.hold_state,
        now=now,
        settings=settings,
    )
    # The ONE allowed repeat is the documented step 2 case: a `reinstate` writes no field
    # changes, so the same poll finds them again as an ordinary `update` of that key.
    reinstated = {d.dedupe_key for d in result.decisions if d.action is A.REINSTATE}
    assert all(d.action is not A.INSERT for d in again.decisions), "inserted twice"
    assert all(d.action is not A.UPDATE or d.dedupe_key in reinstated for d in again.decisions), (
        "written twice"
    )
    plain = all(d.action in (A.INSERT, A.UPDATE, A.NO_CHANGE) for d in result.decisions)
    if plain and not result.hold_state.holds and not result.hold_state.empty_lists:
        assert all(d.action is A.NO_CHANGE for d in again.decisions), "not idempotent"
    if check_context:
        score = world.rng.choice([(None, None), (0, 0), (3, 2), (11, 11)])
        other = replace(context, home_score=score[0], away_score=score[1])
        changed = decide_event_updates(
            other,
            world.store,
            records,
            source=source,
            complete=complete,
            hold_state=world.holds[source],
            now=now,
            settings=settings,
        )
        assert replace(changed, consistency=None) == replace(result, consistency=None)


def run_sequence(rng: random.Random, stats: Stats) -> None:
    settings = EventUpdateSettings(
        event_vanish_confirm_polls=rng.choice([2, 2, 3, 4]),
        event_reinstate_confirm_polls=rng.choice([2, 2, 3]),
        event_max_voided_per_round=rng.choice([1, 2, 3]),
        event_empty_polls_tolerated=rng.choice([0, 0, 1, 2]),
    )
    score = rng.choice([(None, None), (None, None), (2, 1), (4, 4)])
    context = MatchContext("m-prop", "t-h", "t-a", HOME, AWAY, score[0], score[1])
    slots = 7
    world = World(
        rng=rng,
        settings=settings,
        context=context,
        kinds={slot: rng.randrange(3) for slot in range(slots)},
        current={
            s: sorted((slot, 0) for slot in rng.sample(range(slots), rng.randint(3, 6)))
            for s in SOURCES
        },
        slots=slots,
        calm=rng.random() < 0.5,
    )
    stats.sequences += 1
    for step in range(rng.randint(6, 12)):
        if step and rng.random() < 0.08:
            world.restart()
            stats.events["restart"] += 1
        world.now += timedelta(seconds=400) if rng.random() < 0.05 else timedelta(seconds=60)
        if world.now - START > timedelta(days=1):
            break
        source = SOURCES[0] if rng.random() < 0.55 else SOURCES[1]
        if world.comeback is not None:
            source = world.comeback[0]
        entries, complete = world.next_list(source, stats)
        records = world.records(source, entries)
        stats.events["partial" if not complete else "complete"] += 1
        if not records:
            stats.events["empty"] += 1
        before = list(world.store)
        checking = (stats.calls + 1) % 10 == 0
        snapshot = (
            copy.deepcopy((before, records, world.holds[source], settings, context))
            if checking
            else None
        )
        result = decide_event_updates(
            context,
            before,
            records,
            source=source,
            complete=complete,
            hold_state=world.holds[source],
            now=world.now,
            settings=settings,
        )
        stats.calls += 1
        if checking:
            assert snapshot == (before, records, world.holds[source], settings, context)
        after = _check_call(world, source, records, complete, before, result, world.now, stats)
        if stats.calls % 2 == 0:
            _check_side_calls(
                world, source, records, complete, result, after, world.now, stats.calls % 3 == 0
            )
        if any(d.action is A.VOID for d in result.decisions) and rng.random() < 0.8:
            world.comeback = (source, 3)
        world.store = after
        world.holds[source] = result.hold_state


def run_all(sequences: int, seed: int = SEED) -> Stats:
    rng = random.Random(seed)
    stats = Stats()
    for _ in range(sequences):
        run_sequence(rng, stats)
    return stats


def test_property_sequences_keep_every_invariant() -> None:
    stats = run_all(SEQUENCES)
    assert stats.sequences == SEQUENCES
    assert stats.calls > SEQUENCES * 4


def test_the_generator_reaches_the_interesting_paths() -> None:
    stats = run_all(400)
    for action in ("insert", "update", "no_change", "hold", "void", "reinstate"):
        assert stats.actions[action] > 20, (action, stats.actions)
    for code in (
        "event_vanished",
        "event_reinstated_pending",
        "mass_vanish",
        "empty_event_list",
        "empty_list_tolerated",
        "hold_pending",
        "hold_restarted",
        "hold_cleared",
        "hold_expired",
        "event_corrected",
    ):
        assert stats.flags[code] > 0, (code, stats.flags)
    for name in ("restart", "partial", "complete", "empty", "consistent", "inconsistent"):
        assert stats.events[name] > 20, (name, stats.events)


def test_the_run_is_repeatable_with_the_same_seed() -> None:
    first = run_all(50)
    second = run_all(50)
    assert (first.actions, first.flags, first.events) == (
        second.actions,
        second.flags,
        second.events,
    )
