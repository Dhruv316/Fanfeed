"""Helpers for the lineup rules tests (A14a). Under tests/.

REAL data: the lineup samples of `tests/fixtures`, parsed by the real parsers (read only). Only
the INTERNAL match and team ids are made up. MADE UP data: every other value (the hand-built
lineups, the sequences, the times); sequences are built from real records by changing them.
`apply_decisions` plays the repository on a list of stored entries: removals, then updates, then
inserts, and it REFUSES a shirt number that another row of the team holds at that moment, as the
table's unique index does (the strictest reading of one statement).
"""

import functools
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fanfeed.config.lineup_update import LineupUpdateSettings
from fanfeed.domain.enums import LineupRole, MatchStatus, Source
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.lineups_parser import parse_lineups
from fanfeed.sources.parsing import LineupAvailability, ParseResult
from fanfeed.sources.records import LineupEntryRecord
from fanfeed.sources.scores365.lineups_parser import parse_scores365_lineups
from fanfeed.validate.lineup_update import decide_lineup_update
from fanfeed.validate.lineup_update_types import (
    LineupAction,
    LineupDecision,
    LineupField,
    LineupHoldState,
    LineupMatchContext,
    LineupUpdateResult,
    StoredLineupEntry,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
FLASHSCORE = FIXTURES / "flashscore"
SCORES365 = FIXTURES / "scores365"
OFFICIAL_SAMPLE = "lineups_not_started_20261220-153544.json"  # Arsenal v Manchester Utd, official
PREDICTED_SAMPLE = "lineups_lineup_unpublished_20261219-151852.json"  # Liverpool v Tottenham
FINISHED_SAMPLE = "lineups_finished_20261207-105333.json"  # Atl. Madrid v Betis, finished
LIVE_SAMPLE = "match_detail_live_20261129-164504.json"  # Arsenal v Manchester City, in play
SCORES365_FINISHED = "match_detail_finished_20261211-103835.json"  # Atletico Madrid v Real Betis
SCORES365_LIVE = "match_detail_live_20261129-164915.json"  # Arsenal v Manchester City

T0 = datetime(2030, 1, 1, 10, 0, tzinfo=UTC)  # MADE UP
KICKOFF = T0 + timedelta(hours=3)  # MADE UP
FETCHED_AT = datetime(2026, 12, 20, 21, 0, tzinfo=UTC)
HOME, AWAY = "t-home", "t-away"  # MADE UP internal team ids
SETTINGS = LineupUpdateSettings()


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def context(
    status: MatchStatus = MatchStatus.NOT_STARTED,
    home_name: str = "Arsenal",
    away_name: str = "Manchester Utd",
    kickoff: datetime = KICKOFF,
) -> LineupMatchContext:
    """MADE UP internal ids around the real source team names."""
    return LineupMatchContext("m-1", status, kickoff, HOME, AWAY, home_name, away_name)


def raw(source: Source, path: Path) -> RawResponse:
    return RawResponse(
        source=source,
        url="https://made-up.invalid/",
        status=200,
        headers={"content-type": "application/json"},
        body=path.read_bytes(),
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


@functools.cache
def real_flashscore(name: str, home: str, away: str) -> ParseResult[LineupEntryRecord]:
    return parse_lineups(
        raw(Source.FLASHSCORE, FLASHSCORE / name),
        match_id="made-up-flashscore-match",
        home_team_name=home,
        away_team_name=away,
    )


@functools.cache
def real_scores365(name: str) -> ParseResult[LineupEntryRecord]:
    return parse_scores365_lineups(raw(Source.SCORES365, SCORES365 / name))


def official() -> ParseResult[LineupEntryRecord]:
    """The REAL official Flashscore lineup of Arsenal v Manchester Utd (40 players)."""
    return real_flashscore(OFFICIAL_SAMPLE, "Arsenal", "Manchester Utd")


def result_of(
    records: tuple[LineupEntryRecord, ...],
    availability: LineupAvailability | None = LineupAvailability.OFFICIAL,
    source: Source = Source.FLASHSCORE,
) -> ParseResult[LineupEntryRecord]:
    return ParseResult(
        source=source,
        fetched_at=FETCHED_AT,
        body_sha256="0" * 64,
        records=records,
        availability=availability,
    )


def edited(record: LineupEntryRecord, **changes: object) -> LineupEntryRecord:
    """A MADE UP variation of a real record."""
    data = {name: getattr(record, name) for name in LineupEntryRecord.model_fields}
    data.update(changes)
    return LineupEntryRecord(**data)


def find(
    records: tuple[LineupEntryRecord, ...], team: str, role: LineupRole, nth: int = 0
) -> LineupEntryRecord:
    return [r for r in records if r.team_name == team and r.role is role][nth]


def without(
    records: tuple[LineupEntryRecord, ...], *gone: LineupEntryRecord
) -> tuple[LineupEntryRecord, ...]:
    return tuple(r for r in records if r not in gone)


def replace_one(
    records: tuple[LineupEntryRecord, ...], old: LineupEntryRecord, new: LineupEntryRecord
) -> tuple[LineupEntryRecord, ...]:
    return tuple(new if r is old else r for r in records)


def decide(
    records_or_result: ParseResult[LineupEntryRecord] | tuple[LineupEntryRecord, ...],
    stored: list[StoredLineupEntry],
    *,
    ctx: LineupMatchContext | None = None,
    state: LineupHoldState | None = None,
    when: datetime = T0,
    settings: LineupUpdateSettings = SETTINGS,
) -> LineupUpdateResult:
    parsed = (
        records_or_result
        if isinstance(records_or_result, ParseResult)
        else result_of(records_or_result)
    )
    return decide_lineup_update(
        ctx or context(),
        stored,
        parsed,
        hold_state=state or LineupHoldState(),
        now=when,
        settings=settings,
    )


class RefusedByTable(AssertionError):
    """The made-up table would have refused this write (a unique shirt number)."""


def apply_decisions(
    stored: list[StoredLineupEntry], decisions: tuple[LineupDecision, ...], source: Source
) -> list[StoredLineupEntry]:
    """Play the repository: removals, then updates, then inserts (each as one statement)."""
    rows = {(e.team_id, e.lineup_key): e for e in stored if e.source is source}
    others = [e for e in stored if e.source is not source]

    def shirts(team: str) -> dict[int, str]:
        return {
            e.shirt_number: k[1]
            for k, e in rows.items()
            if k[0] == team and e.shirt_number is not None
        }

    for d in decisions:
        if d.action is LineupAction.REMOVE:
            del rows[(d.team_id, d.lineup_key)]
    start = {team: shirts(team) for team in (HOME, AWAY)}
    new_rows = dict(rows)
    for d in decisions:
        if d.action is not LineupAction.UPDATE:
            continue
        row = rows[(d.team_id, d.lineup_key)]
        values = {c.field.value: c.value for c in d.changes}
        if LineupField.SHIRT_NUMBER.value in values:
            number = values[LineupField.SHIRT_NUMBER.value]
            if number is not None and number in start[d.team_id]:
                raise RefusedByTable("a shirt number is held at the start of the statement")
        new_rows[(d.team_id, d.lineup_key)] = replace(row, **values)  # type: ignore[arg-type]
    rows = new_rows
    for d in decisions:
        if d.action is not LineupAction.INSERT:
            continue
        values = {c.field.value: c.value for c in d.changes}
        number = values["shirt_number"]
        if number is not None and number in shirts(d.team_id):
            raise RefusedByTable("a shirt number is held by another row")
        rows[(d.team_id, d.lineup_key)] = StoredLineupEntry(
            team_id=d.team_id,
            lineup_key=d.lineup_key,
            source=source,
            **values,  # type: ignore[arg-type]
        )
    return [*others, *rows.values()]


def stored_after(
    records: tuple[LineupEntryRecord, ...], source: Source = Source.FLASHSCORE
) -> list[StoredLineupEntry]:
    """The stored entries after a first official poll of `records` into an empty table."""
    first = decide(result_of(records, source=source), [])
    return apply_decisions([], first.decisions, source)


def actions(result: LineupUpdateResult) -> list[str]:
    return [d.action.value for d in result.decisions]


def only(result: LineupUpdateResult, action: LineupAction) -> list[LineupDecision]:
    return [d for d in result.decisions if d.action is action]
