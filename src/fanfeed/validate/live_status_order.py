"""The status transition table of the live update rules (A11 step 1): ONE table.

Built on the A02 `MatchStatus` enum (PROVISIONAL set, see `domain/enums.py`). `STATUS_FORWARD`
lists, for every member, the statuses it may move FORWARD to. A move to the same status is no move.
A move that is not listed is BACKWARDS (suspicious). A status the table does not have (a future
enum member, or a stored value from outside) is UNKNOWN (suspicious, never written).

Forward moves:
- not_started -> live; half_time and finished (SKIPPING a state: for example the service was down
  during the match); postponed, cancelled, abandoned.
- live -> half_time, finished, postponed, cancelled, abandoned.
- half_time -> live, finished.
- finished, postponed, cancelled, abandoned are TERMINAL: nothing is listed, so every move out of
  them is backwards (finished -> live, postponed -> not_started, ...).

ASSUMPTIONS (A11 prompt did not list them): the skipping moves from not_started; half_time ->
postponed, cancelled and abandoned are NOT forward (the prompt says "from not_started or live"),
so an abandoned match at half time is held once and confirmed later (step 2). Both are listed in
docs/BUILD_LOG.md.
"""

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from fanfeed.domain.enums import MatchStatus

_S = MatchStatus

_NO_FURTHER: Final = frozenset[MatchStatus]()

STATUS_FORWARD: Final[Mapping[MatchStatus, frozenset[MatchStatus]]] = MappingProxyType(
    {
        _S.NOT_STARTED: frozenset(
            {
                _S.LIVE,
                _S.HALF_TIME,
                _S.FINISHED,
                _S.POSTPONED,
                _S.CANCELLED,
                _S.ABANDONED,
            }
        ),
        _S.LIVE: frozenset({_S.HALF_TIME, _S.FINISHED, _S.POSTPONED, _S.CANCELLED, _S.ABANDONED}),
        _S.HALF_TIME: frozenset({_S.LIVE, _S.FINISHED}),
        _S.FINISHED: _NO_FURTHER,
        _S.POSTPONED: _NO_FURTHER,
        _S.CANCELLED: _NO_FURTHER,
        _S.ABANDONED: _NO_FURTHER,
    }
)

TERMINAL_STATUSES: Final = frozenset(
    status for status, targets in STATUS_FORWARD.items() if not targets
)


class StatusMove(StrEnum):
    """What a change from the stored status to the new status is."""

    SAME = "same"
    FORWARD = "forward"
    BACKWARD = "backward"
    UNKNOWN = "unknown"


def classify_status_move(old: MatchStatus, new: MatchStatus) -> StatusMove:
    """The kind of move from `old` to `new`, by `STATUS_FORWARD`. Pure."""
    if old == new:
        return StatusMove.SAME
    if old not in STATUS_FORWARD or new not in STATUS_FORWARD:
        return StatusMove.UNKNOWN
    if new in STATUS_FORWARD[old]:
        return StatusMove.FORWARD
    return StatusMove.BACKWARD
