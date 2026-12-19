"""Round-robin order and position of the events poll (A14d step 2). PURE: no clock, no I/O.

THE ORDER OF ONE RUN. The matches being played (live and half time) come first, then the finished
matches inside the grace time. Inside each group the matches are in byte order of the internal id
(the order of the read), turned so that the run starts right AFTER the match that was served last
in that group (wrapping around at the end). A group that has no saved position starts at its
first match.

THE POSITION is the id of the last match served in each group, nothing more. It is a cursor, not
a list: the match it names may have left the group since, and the run still starts at the first id
after it, so no match is skipped or served twice by a match that went away. Because it only says
"after this id", a run that is stopped by its cap or its time budget leaves the next run to
continue exactly where it stopped, and over several runs every match of a group is served.

DROPPING. After a run, a group that served no match keeps its cursor only while the match it names
is still in the group. A match that left the read list is dropped from the position (the group
starts again at its first match).

LOST POSITION IS SAFE. If the process restarts, the position is gone and the groups start at their
first match. That only changes the ORDER of the polls: no event is written differently.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from fanfeed.db.events_poll_matches import PollMatch


@dataclass(frozen=True, slots=True)
class RoundRobinPosition:
    """The id of the last match served in each group (None: the group starts at its first)."""

    live: str | None = None
    grace: str | None = None


def _turned(matches: Sequence[PollMatch], after: str | None) -> list[PollMatch]:
    """`matches` (sorted by id) starting with the first id greater than `after`, wrapping."""
    if after is None:
        return list(matches)
    later = [match for match in matches if match.match_id > after]
    earlier = [match for match in matches if match.match_id <= after]
    return later + earlier


def order_matches(matches: Sequence[PollMatch], position: RoundRobinPosition) -> list[PollMatch]:
    """The matches of one run in the order they are served: live group, then grace group."""
    ordered = sorted(matches, key=lambda match: match.match_id)
    live = [match for match in ordered if match.is_live]
    grace = [match for match in ordered if not match.is_live]
    return _turned(live, position.live) + _turned(grace, position.grace)


def _cursor(served: Sequence[PollMatch], group: Sequence[PollMatch], old: str | None) -> str | None:
    if served:
        return served[-1].match_id
    if old is not None and any(match.match_id == old for match in group):
        return old
    return None


def advance_position(
    position: RoundRobinPosition, served: Sequence[PollMatch], matches: Sequence[PollMatch]
) -> RoundRobinPosition:
    """The position after a run that served `served` (in order) out of the read list `matches`."""
    return RoundRobinPosition(
        live=_cursor(
            [match for match in served if match.is_live],
            [match for match in matches if match.is_live],
            position.live,
        ),
        grace=_cursor(
            [match for match in served if not match.is_live],
            [match for match in matches if not match.is_live],
            position.grace,
        ),
    )
