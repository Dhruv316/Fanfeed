"""The matches the lineups poll visits (A14b): ONE read-only query.

`list_matches_for_lineups` gives the lineups handler its work list: every `not_started` match
whose kickoff lies in `now - grace <= kickoff <= now + window_before_kickoff` (both bounds
inclusive, the same rule as `scheduler/lineup_windows.py`). Each row carries what one lineups
request and one decision need: the internal match id, the kickoff, the Flashscore source match id
(None without a mapping, so the handler can flag it), the internal team ids and the two team
names. Nothing is written.

TEAM NAMES. `teams.name`, the OFFICIAL name, which is Flashscore's own spelling (decision D28),
as the events poll does. The alias table is not read.

MAPPING. Several Flashscore mappings: the smallest source id in byte order (the planner's rule).

ORDER: internal match id in byte order (`COLLATE "C"`). Every value is a bound parameter.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final, LiteralString

from psycopg.rows import DictRow, dict_row

from fanfeed.db.errors import translating_errors
from fanfeed.db.repositories import Connection, MappingKind
from fanfeed.domain.enums import MatchStatus, Source

# The number of statements one call sends. A test counts them.
LINEUP_MATCHES_QUERY_COUNT: Final = 1

_LIST_MATCHES_FOR_LINEUPS: LiteralString = """
SELECT m.id, m.status, m.kickoff, m.home_team_id, m.away_team_id,
       s.source_id AS flashscore_match_id,
       home.name AS home_team_name, away.name AS away_team_name
FROM public.matches AS m
JOIN public.teams AS home ON home.id = m.home_team_id
JOIN public.teams AS away ON away.id = m.away_team_id
LEFT JOIN LATERAL (
    SELECT x.source_id
    FROM public.source_mappings AS x
    WHERE x.match_id = m.id AND x.source = %(source)s AND x.kind = %(kind)s
    ORDER BY x.source_id COLLATE "C"
    LIMIT 1
) AS s ON TRUE
WHERE m.status = %(not_started)s
  AND m.kickoff >= %(range_start)s AND m.kickoff <= %(range_end)s
ORDER BY m.id COLLATE "C"
"""


@dataclass(frozen=True, slots=True)
class LineupPollMatch:
    """One match in window. Ids are internal, except `flashscore_match_id` (the source's own)."""

    match_id: str
    status: MatchStatus
    kickoff: datetime
    flashscore_match_id: str | None
    home_team_id: str
    away_team_id: str
    home_team_name: str
    away_team_name: str


def _poll_match(row: DictRow) -> LineupPollMatch:
    kickoff: datetime = row["kickoff"]
    return LineupPollMatch(
        match_id=row["id"],
        status=MatchStatus(row["status"]),
        kickoff=kickoff.astimezone(UTC),
        flashscore_match_id=row["flashscore_match_id"],
        home_team_id=row["home_team_id"],
        away_team_id=row["away_team_id"],
        home_team_name=row["home_team_name"],
        away_team_name=row["away_team_name"],
    )


async def list_matches_for_lineups(
    conn: Connection, *, now: datetime, lead: timedelta, grace: timedelta
) -> tuple[LineupPollMatch, ...]:
    """The matches in the lineup window at `now`. A read only, exactly ONE query.

    `now` must be timezone-aware, `lead` and `grace` must not be negative. Errors leave as typed
    `DatabaseError`s.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if lead < timedelta(0) or grace < timedelta(0):
        raise ValueError("lead and grace must not be negative")
    params = {
        "source": Source.FLASHSCORE.value,
        "kind": MappingKind.MATCH.value,
        "not_started": MatchStatus.NOT_STARTED.value,
        "range_start": now.astimezone(UTC) - grace,
        "range_end": now.astimezone(UTC) + lead,
    }
    with translating_errors():
        async with conn.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(_LIST_MATCHES_FOR_LINEUPS, params)
            rows = await cursor.fetchall()
    return tuple(_poll_match(row) for row in rows)
