"""The goal consistency report (A14 step 3): valid goals per side against the match score. PURE.

`check_goal_consistency` counts the VALID goal events of ONE source per team and sets the counts
next to the match score of the `MatchContext`. It is INFORMATION: it never blocks and never
changes anything. No network, no database, no clock, no randomness, and the inputs are never
changed.

HOW GOALS COUNT (the A13b decisions). A goal counts for the team that is on the event. A penalty
goal is an ordinary goal and counts. An own goal is UNOBSERVED in every sample: the parsers skip
and count an own goal (or any goal with an unknown reason) and build no record, so it is NOT
counted for any team and the count can then be lower than the score. A VOIDED goal never counts.
Only events of the given source are read.

THE FLAGS (`GoalConsistencyFlag`). `goals_vs_score_mismatch`: the counts differ from the score
(the report holds both counts and both score values). `score_unknown`: the match score is not
known. A mismatch while a match is LIVE is normal for a few polls, because the score (the live
state request) and the events (the match detail request) come from different requests. The
pipeline (A14d) must report a mismatch as a problem only when it lasts longer than a few polls.

`goals_after_decisions` gives the valid goals of one source as they will be AFTER the decisions of
one round are applied: an insert adds an event, an update changes its fields, a void and a
reinstate change its status, and a hold changes nothing (a held change is not yet true).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from fanfeed.domain.enums import EventStatus, EventType, Source
from fanfeed.validate.event_update_types import (
    EventAction,
    EventDecision,
    EventField,
    GoalConsistencyReport,
    MatchContext,
    StoredEvent,
)


@dataclass(frozen=True, slots=True)
class _Standing:
    """What the consistency report needs of one event: its kind, team and status."""

    type: EventType
    team_id: str
    status: EventStatus


def _report(context: MatchContext, team_ids: Iterable[str]) -> GoalConsistencyReport:
    home = away = other = 0
    for team_id in team_ids:
        if team_id == context.home_team_id:
            home += 1
        elif team_id == context.away_team_id:
            away += 1
        else:
            other += 1
    return GoalConsistencyReport(home, away, context.home_score, context.away_score, other)


def _valid_goal_teams(standings: Iterable[_Standing]) -> list[str]:
    return [
        item.team_id
        for item in standings
        if item.type is EventType.GOAL and item.status is EventStatus.VALID
    ]


def check_goal_consistency(
    context: MatchContext, events: Sequence[StoredEvent], *, source: Source
) -> GoalConsistencyReport:
    """The report for the VALID goals of `source` in `events` (other sources are ignored)."""
    standings = [
        _Standing(event.type, event.team_id, event.status)
        for event in events
        if event.source is source
    ]
    return _report(context, _valid_goal_teams(standings))


def goals_after_decisions(
    context: MatchContext, mine: Sequence[StoredEvent], decisions: Sequence[EventDecision]
) -> GoalConsistencyReport:
    """The report for the events `mine` (one source) after `decisions` are applied.

    Never raises for a decision that `decide_event_updates` produced: an update or a hold of a key
    that is not in `mine` cannot happen there, and such a decision is simply ignored here.
    """
    after = {event.dedupe_key: _Standing(event.type, event.team_id, event.status) for event in mine}
    for decision in decisions:
        key = decision.dedupe_key
        if decision.action is EventAction.INSERT:
            values = {change.field: change.value for change in decision.changes}
            kind, team_id = values[EventField.TYPE], values[EventField.TEAM_ID]
            if isinstance(kind, EventType) and isinstance(team_id, str):
                after[key] = _Standing(kind, team_id, EventStatus.VALID)
        elif key in after:
            now = after[key]
            if decision.action is EventAction.UPDATE:
                values = {change.field: change.value for change in decision.changes}
                kind = values.get(EventField.TYPE, now.type)
                team_id = values.get(EventField.TEAM_ID, now.team_id)
                if isinstance(kind, EventType) and isinstance(team_id, str):
                    after[key] = _Standing(kind, team_id, now.status)
            elif decision.action is EventAction.VOID:
                after[key] = _Standing(now.type, now.team_id, EventStatus.VOIDED)
            elif decision.action is EventAction.REINSTATE:
                after[key] = _Standing(now.type, now.team_id, EventStatus.VALID)
    return _report(context, _valid_goal_teams(after.values()))
