"""Random MADE UP sequences with a fixed seed, and the speed of the rules."""

import random
import time
from dataclasses import replace
from datetime import timedelta

from fanfeed.domain.enums import LineupRole, MatchStatus, Source
from fanfeed.sources.parsing import LineupAvailability
from fanfeed.sources.records import LineupEntryRecord
from fanfeed.validate.lineup_update import decide_lineup_update
from fanfeed.validate.lineup_update_types import (
    LineupAction,
    LineupHoldState,
    StoredLineupEntry,
)
from tests.unit.lineup_update_helpers import CONTEXT, NOW, Run, answer, apply, player, squad

SEED = 20261222
SEQUENCES = 2500
STEPS = 8
WRITES = {LineupAction.INSERT, LineupAction.UPDATE, LineupAction.REMOVE}
TEAMS = {"home": "Made Up Home", "away": "Made Up Away"}


def mutate(rng: random.Random, base: list[LineupEntryRecord]) -> list[LineupEntryRecord]:
    """One answer: the base lineup with a few random differences."""
    records = list(base)
    if rng.random() < 0.3:
        index = rng.randrange(len(records))
        other = LineupRole.BENCH if records[index].role is LineupRole.STARTER else None
        records[index] = records[index].model_copy(update={"role": other or LineupRole.STARTER})
    if rng.random() < 0.2:
        index = rng.randrange(len(records))
        records[index] = records[index].model_copy(update={"shirt_number": rng.randint(1, 20)})
    if rng.random() < 0.45:
        for _ in range(rng.choice((1, 1, 1, 5))):
            gone = records.pop(rng.randrange(len(records)))
            if rng.random() < 0.5:
                new_id = f"{gone.source_player_id}x"
                records.append(
                    gone.model_copy(update={"source_player_id": new_id, "player_name": new_id})
                )
    return records


def test_random_sequences_keep_every_invariant() -> None:
    rng = random.Random(SEED)
    base = [*squad(), *squad("Made Up Away", "a")]
    foreign = StoredLineupEntry(
        "v1:id:h1", "home", LineupRole.BENCH, 1, None, "Other", "h1", Source.SCORES365
    )
    removed_total = held_total = 0
    for _ in range(SEQUENCES):
        run = Run(rng.choice((2, 2, 3)))
        run.stored = [foreign]
        run.poll(base)
        streak: dict[tuple[str, str], int] = {}
        records = base
        for _ in range(STEPS):
            if rng.random() < 0.1:
                run.holds = LineupHoldState()
                streak.clear()
            status = run.context.status
            if rng.random() < 0.08:
                status = rng.choice(list(MatchStatus))
                run.context = replace(run.context, status=status)
            availability = rng.choice(
                [LineupAvailability.OFFICIAL] * 6
                + [LineupAvailability.PREDICTED, LineupAvailability.ABSENT]
            )
            if rng.random() < 0.45:
                records = mutate(rng, base)
            sent = records if availability is LineupAvailability.OFFICIAL else []
            run.now += timedelta(seconds=rng.choice((60, 60, 60, 700)))
            before = list(run.stored)
            args = (run.context, before, answer(sent, availability))
            result = decide_lineup_update(*args, run.holds, now=run.now, settings=run.settings)
            run.holds = result.hold_state
            run.stored = apply(before, result)

            present = {
                (team_id, f"v1:id:{r.source_player_id}")
                for r in sent
                for team_id, name in TEAMS.items()
                if r.team_name == name
            }
            removed = [d for d in result.decisions if d.action is LineupAction.REMOVE]
            if not sent:
                assert not any(d.action in WRITES for d in result.decisions)
            else:
                for entry in before:
                    ident = (entry.team_id, entry.key)
                    if entry.source is not Source.FLASHSCORE:
                        continue
                    if ident in present or status is not MatchStatus.NOT_STARTED:
                        streak[ident] = 0
                    else:
                        streak[ident] = streak.get(ident, 0) + 1
            for decision in removed:
                assert status is MatchStatus.NOT_STARTED
                gone = sum(d.team_id == decision.team_id for d in removed)
                starters = sum(
                    r.team_name == TEAMS[decision.team_id] and r.role is LineupRole.STARTER
                    for r in sent
                )
                mass = gone > 3 or starters < 11
                needed = run.settings.lineup_removal_confirm_polls + int(mass)
                assert streak[(decision.team_id, decision.key)] >= needed

            ours = [e for e in run.stored if e.source is Source.FLASHSCORE]
            assert [e for e in run.stored if e.source is Source.SCORES365] == [foreign]
            assert len({(e.team_id, e.key) for e in ours}) == len(ours)
            numbers = [(e.team_id, e.shirt_number) for e in ours if e.shirt_number]
            assert len(set(numbers)) == len(numbers)
            for decision in result.decisions:
                if decision.action in (LineupAction.HOLD, LineupAction.REMOVE):
                    assert any(flag.creates_hold for flag in decision.flags)

            again = decide_lineup_update(
                run.context,
                run.stored,
                answer(sent, availability),
                run.holds,
                now=run.now,
                settings=run.settings,
            )
            assert not any(d.action in WRITES for d in again.decisions)
            if not run.holds.pending:
                assert all(d.action is LineupAction.NO_CHANGE for d in again.decisions)
            removed_total += len(removed)
            held_total += result.counts.held
    assert removed_total > 100 and held_total > 1000


def test_speed_is_small() -> None:
    records = [
        player(f"{side}{n}", name, LineupRole.STARTER if n <= 11 else LineupRole.BENCH, number=n)
        for side, name in TEAMS.items()
        for n in range(1, 21)
    ]
    run = Run()
    run.poll(records)
    parsed = answer(records)

    def cpu(matches: int) -> float:
        start = time.process_time()
        for _ in range(20 * matches):
            decide_lineup_update(
                CONTEXT, run.stored, parsed, LineupHoldState(), now=NOW, settings=run.settings
            )
        return (time.process_time() - start) / 20

    one, twelve = cpu(1), cpu(12)
    print(f"CPU one match of 40: {one * 1000:.3f} ms; 12 matches: {twelve * 1000:.3f} ms")
    assert one < 0.25 and twelve < 2.0
