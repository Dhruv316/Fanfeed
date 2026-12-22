"""Shared helpers for the lineup update tests. All players made here are MADE UP."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from fanfeed.config.lineup_update import LineupUpdateSettings
from fanfeed.domain.enums import LineupRole, MatchStatus, Source
from fanfeed.sources.parsing import LineupAvailability, ParseResult
from fanfeed.sources.records import LineupEntryRecord
from fanfeed.validate.lineup_update import decide_lineup_update
from fanfeed.validate.lineup_update_types import (
    LineupAction,
    LineupHoldState,
    LineupMatchContext,
    LineupUpdateResult,
    StoredLineupEntry,
)

NOW = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
CONTEXT = LineupMatchContext(
    "m1",
    MatchStatus.NOT_STARTED,
    NOW + timedelta(hours=2),
    "home",
    "away",
    "Made Up Home",
    "Made Up Away",
)


def player(
    player_id: str | None,
    team: str = "Made Up Home",
    role: LineupRole = LineupRole.STARTER,
    number: int | None = None,
    name: str | None = None,
    source: Source = Source.FLASHSCORE,
) -> LineupEntryRecord:
    return LineupEntryRecord(
        source=source,
        fetched_at=NOW,
        match_id="made-up",
        team_name=team,
        player_name=name or f"Made Up {player_id}",
        role=role,
        shirt_number=number,
        source_player_id=player_id,
    )


def squad(team: str = "Made Up Home", prefix: str = "h") -> list[LineupEntryRecord]:
    """Eleven starters (numbers 1 to 11) and three bench players (12 to 14)."""
    return [
        player(f"{prefix}{n}", team, LineupRole.STARTER if n <= 11 else LineupRole.BENCH, number=n)
        for n in range(1, 15)
    ]


def answer(
    records: Sequence[LineupEntryRecord],
    availability: LineupAvailability | None = LineupAvailability.OFFICIAL,
    source: Source = Source.FLASHSCORE,
) -> ParseResult[LineupEntryRecord]:
    return ParseResult(
        source=source,
        fetched_at=records[0].fetched_at if records else NOW,
        body_sha256="0" * 64,
        records=tuple(records),
        availability=availability,
    )


def apply(
    stored: Sequence[StoredLineupEntry],
    result: LineupUpdateResult,
    source: Source = Source.FLASHSCORE,
) -> list[StoredLineupEntry]:
    """What a repository would do with the decisions of one source."""
    rows = {(e.source, e.team_id, e.key): e for e in stored}
    for decision in result.decisions:
        if decision.entry is not None:
            rows[(decision.entry.source, decision.team_id, decision.key)] = decision.entry
            continue
        if decision.action not in (LineupAction.UPDATE, LineupAction.REMOVE):
            continue
        row = (source, decision.team_id, decision.key)
        if decision.action is LineupAction.REMOVE:
            del rows[row]
        else:
            values: dict[str, Any] = {c.field.value: c.value for c in decision.changes}
            rows[row] = replace(rows[row], **values)
    return list(rows.values())


class Run:
    """Simulated polls with a fake clock."""

    def __init__(self, confirm: int = 2) -> None:
        self.settings = LineupUpdateSettings(lineup_removal_confirm_polls=confirm)
        self.context = CONTEXT
        self.stored: list[StoredLineupEntry] = []
        self.holds = LineupHoldState()
        self.now = NOW

    def poll(
        self,
        records: Sequence[LineupEntryRecord],
        availability: LineupAvailability | None = LineupAvailability.OFFICIAL,
        seconds: float = 60,
    ) -> LineupUpdateResult:
        self.now += timedelta(seconds=seconds)
        source = records[0].source if records else Source.FLASHSCORE
        result = decide_lineup_update(
            self.context,
            self.stored,
            answer(records, availability, source),
            self.holds,
            now=self.now,
            settings=self.settings,
        )
        self.stored = apply(self.stored, result, source)
        self.holds = result.hold_state
        return result

    def ids(self) -> set[str]:
        return {e.source_player_id or e.key for e in self.stored}
