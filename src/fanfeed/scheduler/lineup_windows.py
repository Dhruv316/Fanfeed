"""Pure lineup windows (A14b): which matches may be polled for their lineup at `now`.

No I/O, no clock reads, no database. `now` is a parameter and must be timezone-aware. The input is
the A09 match list (`PlanningMatch`: the match and its Flashscore match id or None).

THE RULES, one window per match, in the order of the input:
1. Only a `not_started` match has a lineup window. `live`, `half_time` and `finished` have none
   (`not_watched`): a lineup is not searched once play is known to have begun.
2. `postponed`, `cancelled` and `abandoned` are never open (`not_watched`).
3. A status this module does not know is closed and flagged (`unknown_status`), never an
   exception.
4. A `not_started` match is open from `kickoff - window_before_kickoff` to
   `kickoff + grace_after_kickoff`, BOTH bounds inclusive (`open`). Before: `waiting`. After:
   `passed`.
5. A match that would be open but has no Flashscore match id is closed and flagged
   (`no_source_id`): there is nothing to ask for, so it is not polled.
Whether a lineup is already stored is NOT known here: after kickoff the handler polls only the
matches without one.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING

from fanfeed.db.planning_matches import PlanningMatch
from fanfeed.domain.enums import MatchStatus

if TYPE_CHECKING:
    from fanfeed.config.lineups_poll import LineupsPollSettings


class LineupWindowReason(StrEnum):
    """Why a lineup window is open or closed."""

    OPEN = "open"
    WAITING = "waiting"
    PASSED = "passed"
    NOT_WATCHED = "not_watched"
    UNKNOWN_STATUS = "unknown_status"
    NO_SOURCE_ID = "no_source_id"


_FLAGGED = frozenset({LineupWindowReason.UNKNOWN_STATUS, LineupWindowReason.NO_SOURCE_ID})
_NEVER = frozenset(
    {
        MatchStatus.LIVE,
        MatchStatus.HALF_TIME,
        MatchStatus.FINISHED,
        MatchStatus.POSTPONED,
        MatchStatus.CANCELLED,
        MatchStatus.ABANDONED,
    }
)


@dataclass(frozen=True, slots=True)
class LineupWindow:
    """The lineup window of one match."""

    match_id: str
    reason: LineupWindowReason
    opens_at: datetime
    closes_at: datetime
    source_id: str | None

    @property
    def is_open(self) -> bool:
        return self.reason is LineupWindowReason.OPEN

    @property
    def flagged(self) -> bool:
        return self.reason in _FLAGGED


def plan_lineup_windows(
    matches: Iterable[PlanningMatch], settings: "LineupsPollSettings", *, now: datetime
) -> tuple[LineupWindow, ...]:
    """The lineup window of every match at `now`. See the module text for the rules."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    at = now.astimezone(UTC)
    lead = timedelta(seconds=settings.lineups_window_before_kickoff_seconds)
    grace = timedelta(seconds=settings.lineups_grace_after_kickoff_seconds)
    windows: list[LineupWindow] = []
    for planning in matches:
        match = planning.match
        opens_at = match.kickoff.astimezone(UTC) - lead
        closes_at = match.kickoff.astimezone(UTC) + grace
        status = match.status
        if status in _NEVER:
            reason = LineupWindowReason.NOT_WATCHED
        elif status != MatchStatus.NOT_STARTED:
            reason = LineupWindowReason.UNKNOWN_STATUS
        elif at < opens_at:
            reason = LineupWindowReason.WAITING
        elif at > closes_at:
            reason = LineupWindowReason.PASSED
        elif planning.flashscore_match_id is None:
            reason = LineupWindowReason.NO_SOURCE_ID
        else:
            reason = LineupWindowReason.OPEN
        windows.append(
            LineupWindow(match.id, reason, opens_at, closes_at, planning.flashscore_match_id)
        )
    return tuple(windows)
