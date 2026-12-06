"""The matches the scheduler plans over (A09 part 3.1): ONE read-only query.

`list_matches_for_planning` gives the planners (`fanfeed/scheduler/windows.py` and
`due_jobs.py`) their input: every match that could matter at `now`, each with its Flashscore
match id. It only reads: the statement is one SELECT, there is no write of any kind.

RANGE RULE (both bounds INCLUSIVE, all in UTC):
    now - hard_cap - grace - slack  <=  kickoff  <=  now + lookahead
PLUS every match whose status is `live` or `half_time`, whatever its kickoff (a match the
source still calls live long after the cap must stay visible, the planner flags it).
The lower bound reaches back far enough that a match that kicked off a hard cap ago and then
finished is still seen during its grace time. The slack is a safety margin for the clock and
for a late update; see `DEFAULT_PLANNING_SLACK`.

SOURCE ID. Each row carries the Flashscore match id of the `match` mapping of that match, or
None when the match has no Flashscore mapping (part 3.2 flags those). It is read by a
correlated sub-select in the SAME statement, so the whole list costs exactly ONE query for any
number of matches, also for none. A match with several Flashscore mappings (the table allows
it) gets the smallest source id in byte order, so the answer is always the same one.

ORDER: kickoff, then internal match id in byte order (`COLLATE "C"`, the same on every
database whatever its locale). The id is the primary key, so the order is total.

Every value is a bound parameter. The SQL text is one constant of this file.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final, LiteralString

from psycopg.rows import DictRow, dict_row

from fanfeed.db.errors import translating_errors
from fanfeed.db.repositories import Connection, MappingKind
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.models import Match

# PROPOSAL (not an owner decision): 5 minutes of margin on the lower bound.
DEFAULT_PLANNING_SLACK: Final = timedelta(minutes=5)

# The number of statements one call sends. A test counts them on a real database.
PLANNING_QUERY_COUNT: Final = 1

_LIST_MATCHES_FOR_PLANNING: LiteralString = """
SELECT m.id, m.league_id, m.kickoff, m.home_team_id, m.away_team_id, m.status, m.minute,
       m.added_time, m.home_score, m.away_score, m.source, m.updated_at,
       (
           SELECT s.source_id
           FROM public.source_mappings AS s
           WHERE s.match_id = m.id AND s.source = %(source)s AND s.kind = %(kind)s
           ORDER BY s.source_id COLLATE "C"
           LIMIT 1
       ) AS flashscore_match_id
FROM public.matches AS m
WHERE (m.kickoff >= %(range_start)s AND m.kickoff <= %(range_end)s)
   OR m.status IN (%(live)s, %(half_time)s)
ORDER BY m.kickoff, m.id COLLATE "C"
"""


@dataclass(frozen=True, slots=True)
class PlanningMatch:
    """One match for planning and its Flashscore match id (None: no Flashscore mapping)."""

    match: Match
    flashscore_match_id: str | None


def _require_aware(moment: datetime) -> None:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("now must be timezone-aware")


def planning_range(
    now: datetime,
    *,
    hard_cap: timedelta,
    grace: timedelta,
    lookahead: timedelta,
    slack: timedelta = DEFAULT_PLANNING_SLACK,
) -> tuple[datetime, datetime]:
    """The (start, end) kickoff range in UTC, both bounds inclusive. Pure.

    Raises `ValueError` for a naive `now`, a negative duration, or a result outside the range
    of dates Python can hold.
    """
    _require_aware(now)
    for name, value in (
        ("hard_cap", hard_cap),
        ("grace", grace),
        ("lookahead", lookahead),
        ("slack", slack),
    ):
        if value < timedelta(0):
            raise ValueError(f"{name} must not be negative")
    utc_now = now.astimezone(UTC)
    try:
        return utc_now - hard_cap - grace - slack, utc_now + lookahead
    except OverflowError:
        raise ValueError("the planning range is outside the dates that can be stored") from None


def _planning_match(row: DictRow) -> PlanningMatch:
    kickoff: datetime = row["kickoff"]
    updated_at: datetime = row["updated_at"]
    match = Match(
        id=row["id"],
        league_id=row["league_id"],
        kickoff=kickoff.astimezone(UTC),
        home_team_id=row["home_team_id"],
        away_team_id=row["away_team_id"],
        status=MatchStatus(row["status"]),
        minute=row["minute"],
        added_time=row["added_time"],
        home_score=row["home_score"],
        away_score=row["away_score"],
        source=Source(row["source"]),
        updated_at=updated_at.astimezone(UTC),
    )
    source_id = row["flashscore_match_id"]
    return PlanningMatch(match=match, flashscore_match_id=None if source_id is None else source_id)


async def list_matches_for_planning(
    conn: Connection,
    *,
    now: datetime,
    hard_cap: timedelta,
    grace: timedelta,
    lookahead: timedelta,
    slack: timedelta = DEFAULT_PLANNING_SLACK,
) -> tuple[PlanningMatch, ...]:
    """The matches to plan over at `now` (see the module text for the rule). A read only.

    Exactly ONE query (`PLANNING_QUERY_COUNT`) for any number of matches, also none. `now` must
    be timezone-aware. The hard cap, grace and lookahead come from `SchedulerSettings`
    (`match_max_duration_seconds`, `window_grace_seconds`, `planning_lookahead_seconds`).
    Errors leave as typed `DatabaseError`s.
    """
    range_start, range_end = planning_range(
        now, hard_cap=hard_cap, grace=grace, lookahead=lookahead, slack=slack
    )
    params = {
        "source": Source.FLASHSCORE.value,
        "kind": MappingKind.MATCH.value,
        "range_start": range_start,
        "range_end": range_end,
        "live": MatchStatus.LIVE.value,
        "half_time": MatchStatus.HALF_TIME.value,
    }
    with translating_errors():
        async with conn.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(_LIST_MATCHES_FOR_PLANNING, params)
            rows = await cursor.fetchall()
    return tuple(_planning_match(row) for row in rows)
