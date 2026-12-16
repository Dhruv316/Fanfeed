"""Flags of the live update rules (A11 step 1): ONE table for codes, severity and message.

Same conventions as `fixture_flags` (A08a): the codes, their severity and their fixed message live
in `LIVE_FLAG_RULES` and nowhere else. A message never holds body text, a name, an id or a value.

SEVERITY (the A08a `FlagSeverity`).
- `ERROR`: the record is NOT used. Either the change is HELD (the SUSPICIOUS codes, `creates_hold`
  is True) or the record is skipped (`unmapped_match`).
- `WARNING`: information only. It never creates a hold and never blocks a write.

THE CODES.
- `unmapped_match` (ERROR, skip): the source match id has no internal match (or the internal match
  has no stored state). A match is never created or guessed.
- `status_backwards` (ERROR, hold): the status moves backwards, or out of a terminal state.
- `status_unknown` (ERROR, hold): a status the transition table does not know. Never written.
- `score_jump` (ERROR, hold): a team's score rises by more than the configured jump, or a score is
  above the largest score the parsers accept (`MAX_GOALS_PER_SIDE`).
- `score_decrease` (ERROR, hold): a team's score goes down.
- `score_before_start` (ERROR, hold): a score appears for a match that has not started.
- `minute_regress` (ERROR, hold): the minute goes back by more than the tolerance in the same
  status. Only checked when the record carries a minute.
- `minute_impossible` (ERROR, hold): the minute is above the largest plausible minute.
- `minute_unavailable` (WARNING): a live record carries no minute (Flashscore never does).
- `kickoff_suspect` (WARNING): a live or half-time status for a kickoff too long ago or too far in
  the future.
- `hold_pending` (WARNING): the hold of this match goes on (a poll agrees but more agreeing polls
  are needed, or the held status is unknown and can never be written). Still `hold`.

STEP 2 CODES (all WARNING, information only, never a hold).
- `hold_cleared`: the poll went back to the stored values (or reports a change that is fine on its
  own): the held change is dropped, nothing is written for it.
- `hold_restarted`: the poll carries another suspicious value than the pending one: the hold starts
  again with the latest value (agreeing polls back to one).
- `hold_expired`: a hold was not confirmed within the expiry and was dropped; the record of the same
  poll is then judged as a fresh record against the stored state.
- `confirmed_by_other_source`: a record of the other source carries the same new values: the held
  change is accepted at once (`apply`).
- `missing_from_feed`: a stored live match was absent from the feed for the configured number of
  polls in a row. Listed in `missing_live`; no decision about its state (absence is no evidence).
- `empty_feed`: the feed holds no record while live matches are stored. Changes nothing.

A held `status_unknown` or `minute_impossible` is never confirmed and never written (the hold
stays, `hold_pending`, until it expires). Every other held change is written once confirmed, a
score decrease and a backwards status move included.

On an `apply` that CONFIRMS a hold, the decision carries the suspicious codes that were confirmed
(so the caller can log what was accepted), next to the codes above. The ACTION is what counts: only
`hold` and `skip` mean "not written".
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from fanfeed.validate.fixture_flags import FlagSeverity


class LiveFlagCode(StrEnum):
    """Every flag a live update decision can carry."""

    UNMAPPED_MATCH = "unmapped_match"
    STATUS_BACKWARDS = "status_backwards"
    STATUS_UNKNOWN = "status_unknown"
    SCORE_JUMP = "score_jump"
    SCORE_DECREASE = "score_decrease"
    SCORE_BEFORE_START = "score_before_start"
    MINUTE_REGRESS = "minute_regress"
    MINUTE_IMPOSSIBLE = "minute_impossible"
    MINUTE_UNAVAILABLE = "minute_unavailable"
    KICKOFF_SUSPECT = "kickoff_suspect"
    HOLD_PENDING = "hold_pending"
    HOLD_CLEARED = "hold_cleared"
    HOLD_RESTARTED = "hold_restarted"
    HOLD_EXPIRED = "hold_expired"
    CONFIRMED_BY_OTHER_SOURCE = "confirmed_by_other_source"
    MISSING_FROM_FEED = "missing_from_feed"
    EMPTY_FEED = "empty_feed"


@dataclass(frozen=True, slots=True)
class LiveFlagRule:
    """Severity, fixed message, and whether the code makes a change suspicious (a hold)."""

    severity: FlagSeverity
    creates_hold: bool
    message: str


def _hold(message: str) -> LiveFlagRule:
    return LiveFlagRule(FlagSeverity.ERROR, True, message)


def _info(message: str) -> LiveFlagRule:
    return LiveFlagRule(FlagSeverity.WARNING, False, message)


LIVE_FLAG_RULES: Final[Mapping[LiveFlagCode, LiveFlagRule]] = MappingProxyType(
    {
        LiveFlagCode.UNMAPPED_MATCH: LiveFlagRule(
            FlagSeverity.ERROR, False, "the source match has no internal match, record skipped"
        ),
        LiveFlagCode.STATUS_BACKWARDS: _hold("the status moves backwards or out of a final state"),
        LiveFlagCode.STATUS_UNKNOWN: _hold("the status is not in the status transition table"),
        LiveFlagCode.SCORE_JUMP: _hold("a score rises by more than the allowed jump"),
        LiveFlagCode.SCORE_DECREASE: _hold("a score goes down"),
        LiveFlagCode.SCORE_BEFORE_START: _hold("a score appears for a match that has not started"),
        LiveFlagCode.MINUTE_REGRESS: _hold("the minute goes back by more than the tolerance"),
        LiveFlagCode.MINUTE_IMPOSSIBLE: _hold("the minute is above the largest plausible minute"),
        LiveFlagCode.MINUTE_UNAVAILABLE: _info("the live record carries no minute"),
        LiveFlagCode.KICKOFF_SUSPECT: _info("a live status does not fit the kickoff time"),
        LiveFlagCode.HOLD_PENDING: _info("a change of this match is already held"),
        LiveFlagCode.HOLD_CLEARED: _info(
            "the held change is dropped, the source is back to normal"
        ),
        LiveFlagCode.HOLD_RESTARTED: _info(
            "the source reported another value, the hold starts again"
        ),
        LiveFlagCode.HOLD_EXPIRED: _info("a held change was not confirmed in time and is dropped"),
        LiveFlagCode.CONFIRMED_BY_OTHER_SOURCE: _info(
            "the other source reported the same change, the held change is accepted"
        ),
        LiveFlagCode.MISSING_FROM_FEED: _info(
            "a live match is missing from the feed for several polls"
        ),
        LiveFlagCode.EMPTY_FEED: _info("the feed holds no match while live matches are stored"),
    }
)


@dataclass(frozen=True, slots=True)
class LiveFlag:
    """One flag on one decision."""

    code: LiveFlagCode

    @property
    def severity(self) -> FlagSeverity:
        return LIVE_FLAG_RULES[self.code].severity

    @property
    def message(self) -> str:
        return LIVE_FLAG_RULES[self.code].message

    @property
    def creates_hold(self) -> bool:
        """True when this flag makes a change suspicious (so it is held, never written)."""
        return LIVE_FLAG_RULES[self.code].creates_hold
