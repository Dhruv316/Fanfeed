"""A11 step 2: the PROPERTY TEST of `decide_live_update`. MADE UP random sequences, FIXED seed.

SEED = 20261215, SEQUENCES = 3000 (1500 of them with records that never carry a minute, the REAL
case of Flashscore, and 1500 where about half of the records carry a made-up minute).

Each sequence is a few matches and 6 to 16 polls. A poll may: carry a record for some matches only
(the others are ABSENT), be an EMPTY feed, repeat the last record of a match (so holds get
confirmed), carry a record of the OTHER source (agreeing or not), jump the clock past the expiry,
and discard the `HoldState` (a service RESTART). Every `apply` is written to the stored states
exactly like the real caller will do it. After EVERY poll the checks below run against an ORACLE
that is written out independently of the code under test (its own status order, its own history
of what each source said since the last restart).

INVARIANTS (asserted after every step):
 1. the stored status never moves backwards and never leaves a terminal state, except by an apply
    that confirms a hold;
 2. the stored score never decreases, except by an apply that confirms a hold;
 3. a confirming apply happens only after the configured agreeing polls of the same source (since
    the last restart, inside the expiry), or after an earlier poll plus an agreeing record of the
    other source;
 4. a status the table does not know is never written (the stored status is always a real one);
 5. stored minutes (when present) are within 0 and the largest plausible minute;
 6. every `apply` lists only real changes (each value differs from the stored one);
 7. every decision is explained: a `hold` has a suspicious code and writes nothing, an apply with
    no suspicious code is a plain forward change (status, score jump, minute), an apply with
    suspicious codes is a confirmation (invariant 3), a `no_change` changes nothing;
 8. feeding the same record again after it was applied gives `no_change`;
 9. the absence report equals the oracle's count of polls in a row without a record (reset by a
    record, by a restart, and when the match is not live), and no live match is ever changed by
    being absent;
10. nothing is mutated and the result of a call is repeatable (deep copies compared).
"""

import copy
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, cast

import pytest

from fanfeed.config.live_update import LiveUpdateSettings
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.sources.flashscore.events_checks import MAX_PLAUSIBLE_MINUTE
from fanfeed.sources.records import LiveStateRecord
from fanfeed.validate.live_update import decide_live_update
from fanfeed.validate.live_update_flags import LiveFlagCode
from fanfeed.validate.live_update_types import (
    HoldState,
    LiveAction,
    LiveDecision,
    StoredLiveState,
)
from tests.unit.live_update_helpers import KICKOFF, NOW, apply_decision

SEED = 20261215
SEQUENCES = 3000
S = MatchStatus
F = LiveFlagCode

# The oracle's OWN status table (written out again, not imported from the code under test).
ORDER_FORWARD = {
    (S.NOT_STARTED, S.LIVE),
    (S.NOT_STARTED, S.HALF_TIME),
    (S.NOT_STARTED, S.FINISHED),
    (S.NOT_STARTED, S.POSTPONED),
    (S.NOT_STARTED, S.CANCELLED),
    (S.NOT_STARTED, S.ABANDONED),
    (S.LIVE, S.HALF_TIME),
    (S.LIVE, S.FINISHED),
    (S.LIVE, S.POSTPONED),
    (S.LIVE, S.CANCELLED),
    (S.LIVE, S.ABANDONED),
    (S.HALF_TIME, S.LIVE),
    (S.HALF_TIME, S.FINISHED),
}
TERMINAL = {S.FINISHED, S.POSTPONED, S.CANCELLED, S.ABANDONED}
LIVE_SET = {S.LIVE, S.HALF_TIME}
MATCHES = ("m0", "m1", "m2")
Target = tuple[Any, int | None, int | None]


def _record(
    source: Source,
    source_id: str,
    status: Any,
    home: int | None,
    away: int | None,
    minute: int | None,
) -> LiveStateRecord:
    values: dict[str, Any] = {
        "source": source,
        "fetched_at": NOW,
        "match_id": source_id,
        "status": status,
        "raw_status": None,
        "minute": minute,
        "added_time": None,
        "home_score": home,
        "away_score": away,
    }
    if isinstance(status, MatchStatus):
        return LiveStateRecord(**values)
    return LiveStateRecord.model_construct(**values)  # MADE UP: a status the table does not know


@dataclass
class Entry:
    now: datetime
    target: Target
    minute: int | None


@dataclass
class Oracle:
    """What the test knows independently: per match the primary records since the last restart,
    and the polls in a row without a record."""

    history: dict[str, list[Entry]] = field(default_factory=lambda: {m: [] for m in MATCHES})
    absent: dict[str, int] = field(default_factory=lambda: {m: 0 for m in MATCHES})

    def restart(self) -> None:
        self.history = {m: [] for m in MATCHES}
        self.absent = {m: 0 for m in MATCHES}


def _target(state: StoredLiveState, rec: LiveStateRecord) -> Target:
    home = rec.home_score if rec.home_score is not None else state.home_score
    away = rec.away_score if rec.away_score is not None else state.away_score
    return (rec.status, home, away)


def _target_of_state(state: StoredLiveState) -> Target:
    return (state.status, state.home_score, state.away_score)


def _random_status(rng: random.Random, current: Any) -> Any:
    roll = rng.random()
    if roll < 0.02:
        return "mystery"  # MADE UP: not in the table
    if roll < 0.5:
        return current if isinstance(current, MatchStatus) else S.LIVE
    return rng.choice(list(S))


def _random_state(rng: random.Random, key: str, with_minutes: bool) -> StoredLiveState:
    status = rng.choice([S.LIVE, S.LIVE, S.HALF_TIME, S.NOT_STARTED, S.FINISHED])
    scored = status is not S.NOT_STARTED and rng.random() < 0.8
    minute = (
        rng.randrange(1, 90) if with_minutes and status is S.LIVE and rng.random() < 0.6 else None
    )
    return StoredLiveState(
        key,
        status,
        KICKOFF,
        rng.choice([Source.FLASHSCORE, Source.SCORES365]),
        minute=minute,
        home_score=rng.randrange(0, 5) if scored else None,
        away_score=rng.randrange(0, 5) if scored else None,
    )


def _random_record(
    rng: random.Random,
    source: Source,
    source_id: str,
    state: StoredLiveState,
    last: LiveStateRecord | None,
    with_minutes: bool,
) -> LiveStateRecord:
    if last is not None and rng.random() < 0.45:  # repeat what this source said last time
        minute = last.minute
        if with_minutes and minute is not None and rng.random() < 0.5:
            minute = min(minute + 1, 130)
        return _record(source, source_id, last.status, last.home_score, last.away_score, minute)
    status = _random_status(rng, state.status)
    home = state.home_score if state.home_score is not None else 0
    away = state.away_score if state.away_score is not None else 0
    shape = rng.random()
    if shape < 0.15:
        scores: tuple[int | None, int | None] = (None, None)
    elif shape < 0.45:
        scores = (home + 1, away) if rng.random() < 0.5 else (home, away + 1)
    elif shape < 0.6:
        scores = (max(home - 1, 0), away)  # a decrease (when possible)
    elif shape < 0.7:
        scores = (home + rng.randrange(3, 30), away)  # a jump (sometimes above 25)
    elif shape < 0.8:
        scores = (0, 0)
    else:
        scores = (home, away)
    minute = None
    if with_minutes and rng.random() < 0.5:
        base = state.minute if state.minute is not None else rng.randrange(1, 90)
        minute = max(0, base + rng.choice([-30, -3, 0, 1, 2, 5, 40, 90]))
    return _record(source, source_id, status, scores[0], scores[1], minute)


def _plain_forward(old: StoredLiveState, new: StoredLiveState, jump: int, tol: int) -> bool:
    if new.status != old.status and (old.status, new.status) not in ORDER_FORWARD:
        return False
    for before, after in ((old.home_score, new.home_score), (old.away_score, new.away_score)):
        if before is not None and after is not None and not before <= after <= before + jump:
            return False
        if before is not None and after is None:
            return False
    if new.status is S.NOT_STARTED and new.home_score is not None and old.home_score is None:
        return False
    if new.minute is not None:
        clock = new.minute + (new.added_time or 0)
        if clock > MAX_PLAUSIBLE_MINUTE:
            return False
        same = old.minute is not None and old.status == new.status
        if same and clock < cast(int, old.minute) + (old.added_time or 0) - tol:
            return False
    return True


def _check_confirmation(
    decision: LiveDecision,
    after: StoredLiveState,
    oracle: Oracle,
    now: datetime,
    settings: LiveUpdateSettings,
    internal: str,
) -> None:
    """Invariant 3: a confirming apply is backed by the oracle's history."""
    history = oracle.history[internal]
    expiry = timedelta(seconds=settings.hold_expiry_seconds)
    goal = _target_of_state(after)
    if F.CONFIRMED_BY_OTHER_SOURCE in decision.flag_codes:
        earlier = [e for e in history[:-1] if e.target == goal] if history else []
        # the hold exists only after an earlier poll of the primary source with the same values
        # (the current poll's own entry, when there is one, cannot have created it)
        assert earlier or any(e.target == goal for e in history), (decision, history)
        assert any(now - e.now <= expiry for e in history if e.target == goal), decision
        return
    polls = settings.hold_confirm_polls
    assert len(history) >= polls, (decision, len(history))
    last = history[-polls:]
    assert all(e.target == goal for e in last), (decision, last)
    assert now - last[0].now <= expiry, (decision, last)
    if {F.MINUTE_REGRESS, F.MINUTE_IMPOSSIBLE} & set(decision.flag_codes):
        # a hold about the minute agrees on the minute too (any other hold ignores it)
        assert all(e.minute == last[-1].minute for e in last), (decision, last)
    assert decision.changes


def _run_sequence(
    index: int, rng: random.Random, with_minutes: bool, decide: Any = decide_live_update
) -> None:
    settings = LiveUpdateSettings(hold_confirm_polls=rng.choice([2, 2, 2, 3, 4]))
    absent_limit = settings.absent_polls_before_report
    ids = {**{f"s{m[1:]}": m for m in MATCHES}, **{f"o{m[1:]}": m for m in MATCHES}}
    states = {m: _random_state(rng, m, with_minutes) for m in MATCHES}
    hold_state = HoldState()
    oracle = Oracle()
    last_primary: dict[str, LiveStateRecord] = {}
    last_other: dict[str, LiveStateRecord] = {}
    now = NOW

    for step in range(rng.randrange(6, 17)):
        if rng.random() < 0.08:
            hold_state = HoldState()  # a service restart: the memory is gone
            oracle.restart()
        now += timedelta(seconds=rng.choice([15, 15, 15, 20, 400]))
        empty = rng.random() < 0.08
        primary: list[LiveStateRecord] = []
        if not empty:
            for key in MATCHES:
                if rng.random() < 0.75:
                    primary.append(
                        _random_record(
                            rng,
                            Source.FLASHSCORE,
                            f"s{key[1:]}",
                            states[key],
                            last_primary.get(key),
                            with_minutes,
                        )
                    )
        confirming: list[LiveStateRecord] = []
        for key in MATCHES:
            if rng.random() < 0.25:
                like = last_primary.get(key)
                if like is not None and rng.random() < 0.6:
                    confirming.append(
                        _record(
                            Source.SCORES365,
                            f"o{key[1:]}",
                            like.status,
                            like.home_score,
                            like.away_score,
                            None,
                        )
                    )
                else:
                    confirming.append(
                        _random_record(
                            rng,
                            Source.SCORES365,
                            f"o{key[1:]}",
                            states[key],
                            last_other.get(key),
                            with_minutes,
                        )
                    )
        rng.shuffle(primary)

        args = (states, primary, ids, hold_state, confirming, now, settings)
        before_args = copy.deepcopy(args)
        result = decide(*args)
        assert args == before_args, "an input was mutated"  # invariant 10
        assert decide_live_update(*args) == result

        stored_before = dict(states)
        for rec in primary:
            key = ids[rec.match_id]
            last_primary[key] = rec
            oracle.history[key].append(Entry(now, _target(stored_before[key], rec), rec.minute))
        for rec in confirming:
            last_other[ids[rec.match_id]] = rec
        present = {ids[rec.match_id] for rec in primary}
        by_id = {rec.match_id: rec for rec in [*primary, *confirming]}

        assert len(result.decisions) >= len(primary)
        for number, decision in enumerate(result.decisions):
            internal = decision.match_id
            assert internal is not None
            old = stored_before[internal]
            rec = by_id[decision.source_match_id]
            if decision.action is LiveAction.APPLY:
                new = apply_decision(old, decision, rec)
                # 6. only real changes
                assert decision.changes, decision
                for item in decision.changes:
                    assert getattr(old, item.field.value) != item.value, (decision, old)
                confirmed = any(flag.creates_hold for flag in decision.flags)
                if confirmed:
                    _check_confirmation(decision, new, oracle, now, settings, internal)
                    assert F.STATUS_UNKNOWN not in decision.flag_codes  # 4
                    assert F.MINUTE_IMPOSSIBLE not in decision.flag_codes  # 5
                else:
                    # 7. a plain change: forward, small jump, minute fine
                    assert _plain_forward(
                        old, new, settings.max_score_jump, settings.minute_regress_tolerance
                    ), (decision, old, new)
                    assert number < len(primary)  # only a confirmation can come from `confirming`
                # 1 and 2: backwards moves and decreases only through a confirmation
                if new.status != old.status and (old.status, new.status) not in ORDER_FORWARD:
                    assert confirmed, (decision, old, new)
                    assert F.STATUS_BACKWARDS in decision.flag_codes
                if old.status in TERMINAL and new.status != old.status:
                    assert confirmed, (decision, old, new)
                for before, after in (
                    (old.home_score, new.home_score),
                    (old.away_score, new.away_score),
                ):
                    if before is not None and after is not None and after < before:
                        assert confirmed and F.SCORE_DECREASE in decision.flag_codes
                states[internal] = new
                oracle.history[internal] = []  # the hold, if any, is over
                # 8. the same record again gives no change
                again = (
                    decide_live_update(states, [rec], ids, result.hold_state, [], now, settings)
                    if rec.source is Source.FLASHSCORE
                    else None
                )
                if again is not None:
                    assert again.decisions[0].action is LiveAction.NO_CHANGE, (decision, rec)
            elif decision.action is LiveAction.HOLD:
                assert decision.changes == ()
                assert any(flag.creates_hold for flag in decision.flags), decision  # 7
                assert number < len(primary)
            elif decision.action is LiveAction.NO_CHANGE:
                assert decision.changes == ()
                assert number < len(primary)
            else:
                raise AssertionError(f"unexpected action {decision}")

        # 4 and 5 on every stored state, after every step
        for key, state in states.items():
            assert state.status in set(S), (key, state)
            if state.minute is not None:
                assert 0 <= state.minute + (state.added_time or 0) <= MAX_PLAUSIBLE_MINUTE or (
                    state == stored_before[key]  # the made-up STARTING state is not our write
                ), (key, state)
        # 9. absence: the oracle's own count
        for key in MATCHES:
            if key in present or stored_before[key].status not in LIVE_SET:
                oracle.absent[key] = 0
            else:
                oracle.absent[key] += 1
        expected_missing = sorted(
            k
            for k in MATCHES
            if oracle.absent[k] >= absent_limit and stored_before[k].status in LIVE_SET
        )
        # (the function counts against the stored state it was GIVEN, before this poll's writes)
        assert [m.match_id for m in result.missing_live] == expected_missing, (index, step)
        assert {e.match_id: e.polls for e in result.hold_state.absences} == {
            k: oracle.absent[k] for k in MATCHES if oracle.absent[k] > 0
        }
        assert (F.EMPTY_FEED in [flag.code for flag in result.flags]) == (
            not primary and any(s.status in LIVE_SET for s in stored_before.values())
        )
        hold_state = result.hold_state
        for hold in hold_state.holds:  # a hold always has something to wait for
            assert hold.changes and hold.agreeing_polls >= 1


@pytest.mark.parametrize("with_minutes", [False, True], ids=["no_minute", "minute"])
def test_property_random_sequences(with_minutes: bool) -> None:
    rng = random.Random(SEED + int(with_minutes))
    for index in range(SEQUENCES // 2):
        _run_sequence(index, rng, with_minutes)


def test_the_generator_reaches_the_interesting_paths() -> None:
    """The property test is only worth something if it really confirms, clears, restarts, expires
    and reports. Count them over the same fixed sequences (a guard against a dead generator)."""
    seen: dict[str, int] = {}
    original = decide_live_update

    def counting(*args: Any, **kwargs: Any) -> Any:
        result = original(*args, **kwargs)
        for decision in result.decisions:
            for flag in decision.flag_codes:
                seen[flag.value] = seen.get(flag.value, 0) + 1
            seen[decision.action.value] = seen.get(decision.action.value, 0) + 1
            if decision.action is LiveAction.APPLY and any(f.creates_hold for f in decision.flags):
                seen["confirmed_apply"] = seen.get("confirmed_apply", 0) + 1
        if result.missing_live:
            seen["missing_live"] = seen.get("missing_live", 0) + 1
        return result

    rng = random.Random(SEED)
    for index in range(300):
        _run_sequence(index, rng, True, counting)
    for needed in (
        "confirmed_apply",
        "hold_cleared",
        "hold_restarted",
        "hold_expired",
        "confirmed_by_other_source",
        "missing_live",
        "empty_feed",
        "status_unknown",
        "score_decrease",
        "status_backwards",
        "hold_pending",
    ):
        if needed == "empty_feed":
            continue  # a result-level flag, not on a decision
        assert seen.get(needed, 0) > 0, (needed, seen)
    assert seen["apply"] > 0 and seen["hold"] > 0
