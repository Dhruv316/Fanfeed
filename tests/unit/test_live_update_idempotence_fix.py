"""A11 step 2: a bug found in step 1 and its fix (see docs/BUILD_LOG.md, A11 step 2).

Step 1 judged `score_before_start` and a score above the parser bound on the RECORD alone, even
when the record equals the stored state. After such a change was written (confirmed in step 2),
the SAME record created a new hold with an EMPTY change: a repeated record must give `no_change`.
"""

from fanfeed.domain.enums import MatchStatus
from fanfeed.validate.live_update_types import LiveAction
from tests.unit.live_update_helpers import record, stored
from tests.unit.live_update_sim import Sim

S = MatchStatus


def test_a_confirmed_score_before_start_is_not_held_again_when_repeated() -> None:
    sim = Sim({"match-1": stored(status=S.NOT_STARTED)})
    new = record(status=S.NOT_STARTED, home_score=1, away_score=0)  # MADE UP
    assert sim.poll([new]).decisions[0].action is LiveAction.HOLD
    assert sim.poll([new]).decisions[0].action is LiveAction.APPLY
    again = sim.poll([new])
    assert again.decisions[0].action is LiveAction.NO_CHANGE
    assert again.hold_state.holds == ()


def test_a_confirmed_score_above_the_parser_bound_is_not_held_again_when_repeated() -> None:
    sim = Sim({"match-1": stored(home_score=0, away_score=0)})
    new = record(home_score=26, away_score=0)  # MADE UP: above 25
    assert sim.poll([new]).decisions[0].action is LiveAction.HOLD
    assert sim.poll([new]).decisions[0].action is LiveAction.APPLY
    again = sim.poll([new])
    assert again.decisions[0].action is LiveAction.NO_CHANGE
    assert again.hold_state.holds == ()
