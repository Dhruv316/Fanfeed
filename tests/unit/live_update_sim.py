"""A small simulator of the caller of `decide_live_update` for the A11 step 2 tests.

It keeps what the real caller (A12) will keep: the stored states (the database) and the `HoldState`
(memory). Every poll is MADE UP (labeled by the tests that use it); the record shape is real.
It writes exactly what an `apply` decision says, and logs every write, so a test can prove that a
held change was never written.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, cast

from fanfeed.config.live_update import LiveUpdateSettings
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.sources.records import LiveStateRecord
from fanfeed.validate.live_update import decide_live_update
from fanfeed.validate.live_update_types import (
    FieldChange,
    HoldState,
    LiveAction,
    LiveUpdateResult,
    StoredLiveState,
)
from tests.unit.live_update_helpers import (
    INTERNAL,
    NOW,
    SETTINGS,
    SOURCE_ID,
    apply_decision,
    stored,
)

OTHER_ID = "365-1"  # MADE UP: the id of the same match at the other source


def other(**values: Any) -> LiveStateRecord:
    """A record of the OTHER source (365Scores) for the one test match. MADE UP."""
    base: dict[str, Any] = {
        "source": Source.SCORES365,
        "fetched_at": NOW,
        "match_id": OTHER_ID,
        "status": MatchStatus.LIVE,
    }
    return LiveStateRecord(**{**base, **values})


def mystery_record(
    source_id: str = SOURCE_ID, source: Source = Source.FLASHSCORE
) -> LiveStateRecord:
    """MADE UP: a record whose status is not in the table (model_construct skips the enum check)."""
    return LiveStateRecord.model_construct(
        source=source,
        fetched_at=NOW,
        match_id=source_id,
        status=cast(MatchStatus, "mystery"),
        raw_status=None,
        minute=None,
        added_time=None,
        home_score=None,
        away_score=None,
    )


@dataclass
class Sim:
    states: dict[str, StoredLiveState] = field(default_factory=lambda: {INTERNAL: stored()})
    id_map: dict[str, str] = field(
        default_factory=lambda: {SOURCE_ID: INTERNAL, OTHER_ID: INTERNAL}
    )
    settings: LiveUpdateSettings = SETTINGS
    hold_state: HoldState = field(default_factory=HoldState)
    now: datetime = NOW
    writes: list[tuple[str, tuple[FieldChange, ...]]] = field(default_factory=list)

    def poll(
        self,
        records: Sequence[LiveStateRecord],
        confirming: Sequence[LiveStateRecord] = (),
        advance: float = 15.0,
    ) -> LiveUpdateResult:
        result = decide_live_update(
            self.states, records, self.id_map, self.hold_state, confirming, self.now, self.settings
        )
        by_id = {r.match_id: r for r in [*records, *confirming]}
        for decision in result.decisions:
            if decision.action is LiveAction.APPLY and decision.match_id is not None:
                record = by_id[decision.source_match_id]
                self.states[decision.match_id] = apply_decision(
                    self.states[decision.match_id], decision, record
                )
                self.writes.append((decision.match_id, decision.changes))
        self.hold_state = result.hold_state
        self.now += timedelta(seconds=advance)
        return result

    def restart(self) -> None:
        """The service restarts: the memory is gone, the database stays."""
        self.hold_state = HoldState()

    @property
    def state(self) -> StoredLiveState:
        return self.states[INTERNAL]
