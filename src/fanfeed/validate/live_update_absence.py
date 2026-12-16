"""Absence from the feed (A11 step 2): ABSENCE IS NEVER EVIDENCE. PURE.

A stored match that is live or half time and has no record in this poll gets NO decision about
its state: it is not finished, not cancelled, nothing. Only a count is kept, in `HoldState`:
- the count is the number of polls IN A ROW without a record for the match, and it resets (the
  entry disappears) as soon as the match is in a feed again;
- after `absent_polls_before_report` polls in a row the match is listed in `missing_live` with the
  information flag `missing_from_feed` (and stays listed while it stays absent);
- matches that are not live or half time are not tracked (no entry);
- an EMPTY feed is one poll like any other: it adds one to the count of each stored live match,
  never more, and it changes nothing else. It also gets the flag `empty_feed` when live matches
  are stored.
"""

from collections.abc import Collection, Mapping
from typing import Final

from fanfeed.config.live_update import LiveUpdateSettings
from fanfeed.domain.enums import MatchStatus
from fanfeed.validate.live_update_flags import LiveFlag, LiveFlagCode
from fanfeed.validate.live_update_types import AbsenceCount, MissingLiveMatch, StoredLiveState

LIVE_STATUSES: Final = frozenset({MatchStatus.LIVE, MatchStatus.HALF_TIME})


def track_absence(
    stored: Mapping[str, StoredLiveState],
    present: Collection[str],
    previous: Mapping[str, int],
    settings: LiveUpdateSettings,
) -> tuple[tuple[AbsenceCount, ...], tuple[MissingLiveMatch, ...]]:
    """The new absence counts and the matches to report, both sorted by internal match id.

    `present` holds the internal ids that have a record in this poll. `previous` maps an internal
    id to its count before this poll.
    """
    counts: list[AbsenceCount] = []
    missing: list[MissingLiveMatch] = []
    for match_id in sorted(stored):
        if stored[match_id].status not in LIVE_STATUSES or match_id in present:
            continue
        polls = previous.get(match_id, 0) + 1
        counts.append(AbsenceCount(match_id, polls))
        if polls >= settings.absent_polls_before_report:
            missing.append(MissingLiveMatch(match_id, polls))
    return tuple(counts), tuple(missing)


def empty_feed_flags(
    stored: Mapping[str, StoredLiveState], record_count: int
) -> tuple[LiveFlag, ...]:
    """`empty_feed` when the feed has no record at all and a live match is stored."""
    if record_count:
        return ()
    if any(state.status in LIVE_STATUSES for state in stored.values()):
        return (LiveFlag(LiveFlagCode.EMPTY_FEED),)
    return ()
