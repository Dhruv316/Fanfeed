"""Helpers for the A11 live update tests. Everything here is MADE UP unless a test says it is not.

The records have the real shape (`LiveStateRecord` as `parse_live_states` builds it: no minute for
Flashscore); the stored states have the shape the fixtures load gives a match.
"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from fanfeed.config.live_update import LiveUpdateSettings
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.sources.records import LiveStateRecord
from fanfeed.validate.live_update import decide_live_update
from fanfeed.validate.live_update_types import (
    FieldChange,
    HoldState,
    LiveDecision,
    LiveField,
    LiveUpdateResult,
    StoredLiveState,
)

# MADE UP: the capture time of the real live-tab feed, reused as "now".
NOW = datetime(2026, 12, 13, 15, 38, 24, tzinfo=UTC)
KICKOFF = NOW - timedelta(hours=1)
SETTINGS = LiveUpdateSettings()
INTERNAL = "match-1"
SOURCE_ID = "src-1"


def stored(**values: Any) -> StoredLiveState:
    base: dict[str, Any] = {
        "match_id": INTERNAL,
        "status": MatchStatus.LIVE,
        "kickoff_utc": KICKOFF,
        "source": Source.FLASHSCORE,
    }
    return StoredLiveState(**{**base, **values})


def record(**values: Any) -> LiveStateRecord:
    base: dict[str, Any] = {
        "source": Source.FLASHSCORE,
        "fetched_at": NOW,
        "match_id": SOURCE_ID,
        "status": MatchStatus.LIVE,
    }
    return LiveStateRecord(**{**base, **values})


def decide(
    state: StoredLiveState,
    new: LiveStateRecord,
    hold_state: HoldState | None = None,
    settings: LiveUpdateSettings = SETTINGS,
    now: datetime = NOW,
) -> LiveUpdateResult:
    return decide_live_update(
        {state.match_id: state},
        [new],
        {new.match_id: state.match_id},
        HoldState() if hold_state is None else hold_state,
        [],
        now,
        settings,
    )


def only(result: LiveUpdateResult) -> LiveDecision:
    assert len(result.decisions) == 1
    return result.decisions[0]


def apply_decision(
    state: StoredLiveState, decision: LiveDecision, new: LiveStateRecord
) -> StoredLiveState:
    """What the caller would write on `apply`: the changed fields and the record's source."""
    values: dict[str, Any] = {change.field.value: change.value for change in decision.changes}
    return replace(state, source=new.source, **values)


def change(field: LiveField, value: MatchStatus | int | None) -> FieldChange:
    return FieldChange(field, value)
