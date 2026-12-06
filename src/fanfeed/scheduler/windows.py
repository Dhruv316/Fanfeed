"""Pure watch-window planning (A09 part 1): which matches should be watched right now.

No I/O, no clock reads, no database. `now` is a parameter and must be timezone-aware. The input
matches are never changed. The result has exactly one window per match given, in the same order.

THE RULES (every boundary is INCLUSIVE: a window is open from `opens_at` to `closes_at`, both
moments included; "lead" and "grace" and "cap" are the settings of `SchedulerSettings`):
- not_started: opens at kickoff - lead, closes at kickoff + cap. Open inside that span. Before it:
  closed, "not yet" (reason NOT_STARTED_WAITING). After it: closed and flagged STALE_FIXTURE (the
  source still says not started although the match should long be over).
- live, half_time: open at any time while the source says live, also before the lead time and
  after the cap. After the cap (kickoff + cap) the reason is LIVE_PAST_CAP, not LIVE.
  `closes_at` is the nominal kickoff + cap, only used to tell which of the two it is.
- finished: open until `updated_at` + grace. ASSUMPTION: `matches.updated_at` means "last content
  change" (A04), so for a finished match it is when it became finished; a later correction moves
  `updated_at` and so extends the grace, which is wanted. Closed after.
- postponed, cancelled, abandoned: never open, no `opens_at` and no `closes_at`.
- any other status value (a future one, or garbage): closed, UNKNOWN_STATUS, never an exception.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from fanfeed.config.scheduler import SchedulerSettings
from fanfeed.domain.enums import MatchStatus
from fanfeed.domain.models import Match


class WindowReason(StrEnum):
    """Why a window is open or closed. The first word of the value tells which rule applied."""

    NOT_STARTED_WAITING = "not_started_waiting"  # closed: kickoff is further ahead than the lead
    NOT_STARTED_OPEN = "not_started_open"  # open: inside lead time .. cap after kickoff
    STALE_FIXTURE = "stale_fixture"  # closed: not_started, kickoff older than the cap
    LIVE = "live"  # open: the source says live (or half time), within the cap
    LIVE_PAST_CAP = "live_past_cap"  # open: still live, beyond the cap (flag)
    FINISHED_IN_GRACE = "finished_in_grace"  # open: finished, inside the grace time
    FINISHED_CLOSED = "finished_closed"  # closed: finished, grace time over
    NEVER_WATCHED = "never_watched"  # closed: postponed, cancelled or abandoned
    UNKNOWN_STATUS = "unknown_status"  # closed: a status value this code does not know


_NEVER_WATCHED = frozenset({MatchStatus.POSTPONED, MatchStatus.CANCELLED, MatchStatus.ABANDONED})
_LIVE = frozenset({MatchStatus.LIVE, MatchStatus.HALF_TIME})


@dataclass(frozen=True, slots=True)
class WatchWindow:
    """The watch window of one match at one moment.

    `opens_at` and `closes_at` are None when the match is never watched or its status is unknown.
    For a live match `closes_at` is the nominal end (kickoff + cap), not a promise to stop.
    `status` is the status value as text, so an unknown value can be shown too.
    """

    match_id: str
    league_id: str
    kickoff: datetime
    status: str
    opens_at: datetime | None
    closes_at: datetime | None
    is_open: bool
    reason: WindowReason

    @property
    def past_cap(self) -> bool:
        """True for a match that is still live beyond the hard cap."""
        return self.reason is WindowReason.LIVE_PAST_CAP

    @property
    def stale_fixture(self) -> bool:
        """True for a not_started match whose kickoff is older than the hard cap."""
        return self.reason is WindowReason.STALE_FIXTURE

    @property
    def unknown_status(self) -> bool:
        """True when the status value is not one this code knows."""
        return self.reason is WindowReason.UNKNOWN_STATUS


def _status_text(match: Match) -> str:
    status: object = match.status
    return str(status.value) if isinstance(status, MatchStatus) else str(status)


def _window(
    match: Match,
    *,
    now: datetime,
    lead: timedelta,
    grace: timedelta,
    cap: timedelta,
) -> WatchWindow:
    kickoff = match.kickoff
    status = match.status
    text = _status_text(match)

    def build(
        opens_at: datetime | None, closes_at: datetime | None, is_open: bool, reason: WindowReason
    ) -> WatchWindow:
        return WatchWindow(
            match_id=match.id,
            league_id=match.league_id,
            kickoff=kickoff,
            status=text,
            opens_at=opens_at,
            closes_at=closes_at,
            is_open=is_open,
            reason=reason,
        )

    if status in _NEVER_WATCHED:
        return build(None, None, False, WindowReason.NEVER_WATCHED)
    if status == MatchStatus.NOT_STARTED:
        opens_at = kickoff - lead
        closes_at = kickoff + cap
        if now < opens_at:
            return build(opens_at, closes_at, False, WindowReason.NOT_STARTED_WAITING)
        if now > closes_at:
            return build(opens_at, closes_at, False, WindowReason.STALE_FIXTURE)
        return build(opens_at, closes_at, True, WindowReason.NOT_STARTED_OPEN)
    if status in _LIVE:
        opens_at = kickoff - lead
        closes_at = kickoff + cap
        reason = WindowReason.LIVE_PAST_CAP if now > closes_at else WindowReason.LIVE
        return build(opens_at, closes_at, True, reason)
    if status == MatchStatus.FINISHED:
        closes_at = match.updated_at + grace
        # `min`: a match that is finished before its own lead time still has opens_at <= closes_at.
        opens_at = min(kickoff - lead, match.updated_at)
        is_open = opens_at <= now <= closes_at
        reason = WindowReason.FINISHED_IN_GRACE if is_open else WindowReason.FINISHED_CLOSED
        return build(opens_at, closes_at, is_open, reason)
    return build(None, None, False, WindowReason.UNKNOWN_STATUS)


def plan_watch_windows(
    matches: Sequence[Match], settings: SchedulerSettings, *, now: datetime
) -> list[WatchWindow]:
    """One watch window per match given, in the same order. See the module text for the rules.

    Raises `ValueError` if `now` is not timezone-aware. Nothing else raises, whatever the
    statuses are. `now` is the only moment that is used; the clock is never read.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    lead = timedelta(seconds=settings.window_lead_seconds)
    grace = timedelta(seconds=settings.window_grace_seconds)
    cap = timedelta(seconds=settings.match_max_duration_seconds)
    return [_window(match, now=now, lead=lead, grace=grace, cap=cap) for match in matches]
