"""Pure lineup-window planning (A14b step 1): which matches need a lineup poll right now.

No I/O, no clock reads, no database. `now` is a parameter and must be timezone-aware. The input
is never changed. The result has exactly one window per match given, in the same order.

THE RULES (both boundaries INCLUSIVE):
- not_started: opens at kickoff - lead, closes at kickoff + grace. Before: WAITING. After:
  WINDOW_OVER. Inside: OPEN, or NO_SOURCE_ID (closed, flagged) without a Flashscore match id.
- live, half_time, finished: no lineup window (NOT_PRE_MATCH).
- postponed, cancelled, abandoned: never (NEVER_POLLED).
- any other status value: closed, UNKNOWN_STATUS, never an exception.

Whether a match already has a stored lineup is NOT decided here: the handler throttles per
match, and after kickoff (`after_kickoff`) it skips matches that have one. `lineups_enabled` is
not read here either: the planner decides whether the job exists.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from fanfeed.config.lineups_poll import LineupsPollSettings
from fanfeed.db.planning_matches import PlanningMatch
from fanfeed.domain.enums import MatchStatus


class LineupWindowReason(StrEnum):
    """Why a lineup window is open or closed."""

    WAITING = "waiting"
    OPEN = "open"
    WINDOW_OVER = "window_over"
    NO_SOURCE_ID = "no_source_id"
    NOT_PRE_MATCH = "not_pre_match"
    NEVER_POLLED = "never_polled"
    UNKNOWN_STATUS = "unknown_status"


_NEVER_POLLED = frozenset({MatchStatus.POSTPONED, MatchStatus.CANCELLED, MatchStatus.ABANDONED})
_NOT_PRE_MATCH = frozenset({MatchStatus.LIVE, MatchStatus.HALF_TIME, MatchStatus.FINISHED})


@dataclass(frozen=True, slots=True)
class LineupWindow:
    """The lineup window of one match at one moment.

    `opens_at` and `closes_at` are None unless the status is not_started.
    """

    match_id: str
    league_id: str
    kickoff: datetime
    status: str
    source_match_id: str | None
    opens_at: datetime | None
    closes_at: datetime | None
    is_open: bool
    after_kickoff: bool
    reason: LineupWindowReason

    @property
    def no_source_id(self) -> bool:
        """True for a match that would be polled but has no Flashscore match id."""
        return self.reason is LineupWindowReason.NO_SOURCE_ID

    @property
    def unknown_status(self) -> bool:
        """True when the status value is not one this code knows."""
        return self.reason is LineupWindowReason.UNKNOWN_STATUS


def _window(
    item: PlanningMatch, *, now: datetime, lead: timedelta, grace: timedelta
) -> LineupWindow:
    match = item.match
    status: object = match.status
    opens_at: datetime | None = None
    closes_at: datetime | None = None
    if status in _NEVER_POLLED:
        reason = LineupWindowReason.NEVER_POLLED
    elif status in _NOT_PRE_MATCH:
        reason = LineupWindowReason.NOT_PRE_MATCH
    elif status == MatchStatus.NOT_STARTED:
        opens_at = match.kickoff - lead
        closes_at = match.kickoff + grace
        if now < opens_at:
            reason = LineupWindowReason.WAITING
        elif now > closes_at:
            reason = LineupWindowReason.WINDOW_OVER
        elif not item.flashscore_match_id:
            reason = LineupWindowReason.NO_SOURCE_ID
        else:
            reason = LineupWindowReason.OPEN
    else:
        reason = LineupWindowReason.UNKNOWN_STATUS
    is_open = reason is LineupWindowReason.OPEN
    return LineupWindow(
        match_id=match.id,
        league_id=match.league_id,
        kickoff=match.kickoff,
        status=str(status.value) if isinstance(status, MatchStatus) else str(status),
        source_match_id=item.flashscore_match_id,
        opens_at=opens_at,
        closes_at=closes_at,
        is_open=is_open,
        after_kickoff=is_open and now > match.kickoff,
        reason=reason,
    )


def plan_lineup_windows(
    matches: Sequence[PlanningMatch], settings: LineupsPollSettings, *, now: datetime
) -> list[LineupWindow]:
    """One lineup window per match given, in the same order. See the module text for the rules.

    Raises `ValueError` if `now` is not timezone-aware.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    lead = timedelta(seconds=settings.lineups_window_lead_seconds)
    grace = timedelta(seconds=settings.lineups_grace_seconds)
    return [_window(item, now=now, lead=lead, grace=grace) for item in matches]
