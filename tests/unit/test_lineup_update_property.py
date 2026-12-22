"""Deterministic property test of the lineup rules (A14a).

FIXED SEED and a fixed number of sequences (both stated in docs/BUILD_LOG.md). Every sequence is
MADE UP: it starts from the REAL lineups of the Flashscore official sample (Arsenal v Manchester
Utd) and of the 365Scores live sample, then changes them at random (players leave, arrive, change
number, role or name), answers with a random availability (official, predicted, absent, or none
with records as 365Scores does) and a random match status and clock, and plays two sources into
one table. After EVERY step the invariants below are checked against a model of the table that
REFUSES a clashing shirt number.
"""

import copy
import random
from datetime import timedelta

from fanfeed.config.lineup_update import LineupUpdateSettings
from fanfeed.domain.enums import LineupRole, MatchStatus, Source
from fanfeed.sources.parsing import LineupAvailability
from fanfeed.sources.records import LineupEntryRecord
from fanfeed.validate.lineup_update_flags import LineupFlagCode
from fanfeed.validate.lineup_update_types import LineupAction, LineupHoldState, StoredLineupEntry
from tests.unit.lineup_update_helpers import (
    SCORES365_LIVE,
    T0,
    apply_decisions,
    context,
    decide,
    edited,
    official,
    real_scores365,
    result_of,
)

SEED = 20261221
SEQUENCES = 2000
STEPS = 8
SETTINGS = LineupUpdateSettings()
STATUSES = [
    (MatchStatus.NOT_STARTED, 8),
    (MatchStatus.LIVE, 2),
    (MatchStatus.HALF_TIME, 1),
    (MatchStatus.FINISHED, 1),
    (MatchStatus.POSTPONED, 1),
]
AVAILABILITIES = [
    ("official", 6),
    ("predicted", 1),
    ("absent", 1),
    ("none_with_records", 2),
]
NAMES = {
    Source.FLASHSCORE: ("Arsenal", "Manchester Utd"),
    Source.SCORES365: ("Arsenal", "Manchester City"),
}


def pick[T](rng: random.Random, table: list[tuple[T, int]]) -> T:
    return rng.choices([v for v, _ in table], [w for _, w in table])[0]


def mutate(
    rng: random.Random, records: tuple[LineupEntryRecord, ...], counter: list[int]
) -> tuple[LineupEntryRecord, ...]:
    items = list(records)
    for _ in range(rng.choice([0, 0, 1, 1, 2, 3])):
        kind = rng.choice(["drop", "drop", "add", "shirt", "role", "name", "dropmany"])
        if not items:
            kind = "add"
        if kind == "drop":
            items.pop(rng.randrange(len(items)))
        elif kind == "dropmany":
            for _ in range(rng.randint(2, 5)):
                if items:
                    items.pop(rng.randrange(len(items)))
        elif kind == "add":
            counter[0] += 1
            base = rng.choice(list(records))
            role = rng.choice(list(LineupRole))
            shirt = rng.choice([None, rng.randint(1, 99), 100])
            items.append(
                edited(
                    base,
                    source_player_id=f"made-up-{counter[0]}",
                    player_name=f"Made Up {counter[0]}",
                    role=role,
                    shirt_number=shirt,
                    position=None,
                )
            )
        else:
            index = rng.randrange(len(items))
            item = items[index]
            if kind == "shirt":
                items[index] = edited(item, shirt_number=rng.randint(1, 60))
            elif kind == "role":
                other = LineupRole.BENCH if item.role is LineupRole.STARTER else LineupRole.STARTER
                items[index] = edited(item, role=other)
            else:
                items[index] = edited(item, player_name=item.player_name + " X")
    return tuple(items)


def of_source(stored: list[StoredLineupEntry], source: Source) -> list[StoredLineupEntry]:
    return [e for e in stored if e.source is source]


def run_sequence(rng: random.Random, tally: dict[str, int]) -> None:
    truth = {
        Source.FLASHSCORE: official().records,
        Source.SCORES365: tuple(
            edited(r, match_id="made-up") for r in real_scores365(SCORES365_LIVE).records
        ),
    }
    # Both sources describe the same two teams; only the team NAMES differ per source.
    stored: list[StoredLineupEntry] = []
    holds = {Source.FLASHSCORE: LineupHoldState(), Source.SCORES365: LineupHoldState()}
    streak: dict[tuple[Source, str, str], int] = {}
    counter = [0]
    kickoff = T0 + timedelta(minutes=rng.randint(0, 10))
    now = T0
    for _ in range(STEPS):
        now += timedelta(seconds=rng.choice([60, 60, 60, 90, 700]))
        source = rng.choice(list(truth))
        truth[source] = mutate(rng, truth[source], counter)
        status = pick(rng, STATUSES)
        kind = pick(rng, AVAILABILITIES)
        if kind == "predicted":
            parsed = result_of((), LineupAvailability.PREDICTED, source)
        elif kind == "absent":
            parsed = result_of((), LineupAvailability.ABSENT, source)
        elif kind == "none_with_records":
            parsed = result_of(truth[source], None, source)
        else:
            parsed = result_of(truth[source], LineupAvailability.OFFICIAL, source)
        home, away = NAMES[source]
        ctx = context(status, home, away, kickoff)
        before = copy.deepcopy((stored, holds[source], parsed))
        result = decide(parsed, stored, ctx=ctx, state=holds[source], when=now)
        assert (stored, holds[source], parsed) == before  # inputs are never mutated
        started = status is not MatchStatus.NOT_STARTED or now >= kickoff
        not_official = not parsed.records
        others_before = of_source(
            stored, Source.SCORES365 if source is Source.FLASHSCORE else Source.FLASHSCORE
        )
        mine_before = of_source(stored, source)

        for d in result.decisions:
            if d.action is LineupAction.REMOVE:
                assert not started, "a row of a started match was removed"
                key = (source, d.team_id, d.lineup_key)
                assert streak.get(key, 0) + 1 >= SETTINGS.lineup_removal_confirm_polls
                tally["removed"] += 1
        if not_official:
            assert all(d.action is LineupAction.NO_CHANGE for d in result.decisions)
            assert result.hold_state == holds[source]
            tally["not_official_steps"] += 1
        stored = apply_decisions(stored, result.decisions, source)  # raises on a shirt clash
        if not_official:
            assert of_source(stored, source) == mine_before  # predicted/absent wrote nothing
        assert (
            of_source(
                stored, Source.SCORES365 if source is Source.FLASHSCORE else Source.FLASHSCORE
            )
            == others_before
        )
        teams = [(e.team_id, e.lineup_key) for e in of_source(stored, source)]
        assert len(teams) == len(set(teams))  # keys unique per team
        if not not_official:
            for e in mine_before:
                gone = (e.team_id, e.lineup_key) in {
                    (d.team_id, d.lineup_key)
                    for d in result.decisions
                    if d.action in (LineupAction.HOLD, LineupAction.REMOVE)
                }
                k = (source, e.team_id, e.lineup_key)
                streak[k] = streak.get(k, 0) + 1 if gone else 0
        holds[source] = result.hold_state
        pending = any(d.action is LineupAction.HOLD for d in result.decisions) or any(
            LineupFlagCode.LINEUP_SHIRT_NUMBER_DEFERRED in d.flag_codes for d in result.decisions
        )
        if not not_official and not pending and not result.hold_state.holds:
            again = decide(
                parsed, stored, ctx=ctx, state=holds[source], when=now + timedelta(seconds=1)
            )
            assert all(d.action is LineupAction.NO_CHANGE for d in again.decisions), (
                "not idempotent"
            )
            tally["idempotent_checks"] += 1
        tally["steps"] += 1


def test_property_lineup_invariants_hold_for_thousands_of_made_up_sequences() -> None:
    rng = random.Random(SEED)
    tally = {"steps": 0, "removed": 0, "not_official_steps": 0, "idempotent_checks": 0}
    for _ in range(SEQUENCES):
        run_sequence(rng, tally)
    assert tally["steps"] == SEQUENCES * STEPS
    # The test must really exercise the interesting paths, not pass by never reaching them.
    assert tally["removed"] > 50
    assert tally["not_official_steps"] > 1000
    assert tally["idempotent_checks"] > 500
