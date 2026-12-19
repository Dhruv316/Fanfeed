"""The matches the events poll visits (A14d step 2): ONE read-only query.

`list_matches_to_poll` gives the events handler its work list: every match that is being played
(`live` or `half_time`) or is `finished` and still inside the grace time, that has a Flashscore
`match` mapping. Each row carries what one events request and one decision need: the internal
match id, the Flashscore source match id, the internal home and away team ids, the two team names
and the stored score. Nothing is written.

GRACE RULE. The same as the planner's finished window (`scheduler/windows.py`): a finished match
is open while `now <= updated_at + grace` (both bounds inclusive). A live or half-time match is
always included, whatever its kickoff. The grace time is the A09 setting `window_grace_seconds`.

TEAM NAMES. `home_team_name` and `away_team_name` are `teams.name`, the OFFICIAL name, which is
Flashscore's own spelling (decision D28). They are read in the same statement, so the query count
does not change. The alias table is NOT read (see docs/BUILD_LOG.md, "A14d step 2").

MAPPING. A match without a Flashscore `match` mapping is not in the answer. A match with several
of them gets the smallest source id in byte order (the planner's rule), so the answer is always
the same one. The join is a LATERAL sub-select, so the cost is one statement for any number of
matches, also none.

ORDER: internal match id in byte order (`COLLATE "C"`): total and the same on every database.
Every value is a bound parameter. The SQL text is one constant of this file.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final, LiteralString

from psycopg.rows import DictRow, dict_row

from fanfeed.db.errors import translating_errors
from fanfeed.db.repositories import Connection, MappingKind
from fanfeed.domain.enums import MatchStatus, Source

# The number of statements one call sends. A test counts them.
POLL_MATCHES_QUERY_COUNT: Final = 1

_LIST_MATCHES_TO_POLL: LiteralString = """
SELECT m.id, m.status, m.home_team_id, m.away_team_id, m.home_score, m.away_score,
       s.source_id AS flashscore_match_id,
       home.name AS home_team_name, away.name AS away_team_name
FROM public.matches AS m
JOIN public.teams AS home ON home.id = m.home_team_id
JOIN public.teams AS away ON away.id = m.away_team_id
JOIN LATERAL (
    SELECT x.source_id
    FROM public.source_mappings AS x
    WHERE x.match_id = m.id AND x.source = %(source)s AND x.kind = %(kind)s
    ORDER BY x.source_id COLLATE "C"
    LIMIT 1
) AS s ON TRUE
WHERE m.status IN (%(live)s, %(half_time)s)
   OR (m.status = %(finished)s AND m.updated_at >= %(grace_start)s)
ORDER BY m.id COLLATE "C"
"""


@dataclass(frozen=True, slots=True)
class PollMatch:
    """One match to poll. Ids are internal, except `flashscore_match_id` (the source's own)."""

    match_id: str
    status: MatchStatus
    flashscore_match_id: str
    home_team_id: str
    away_team_id: str
    home_team_name: str
    away_team_name: str
    home_score: int | None
    away_score: int | None

    @property
    def is_live(self) -> bool:
        """True for a match being played (live or half time), False for one in its grace time."""
        return self.status in (MatchStatus.LIVE, MatchStatus.HALF_TIME)


def _poll_match(row: DictRow) -> PollMatch:
    return PollMatch(
        match_id=row["id"],
        status=MatchStatus(row["status"]),
        flashscore_match_id=row["flashscore_match_id"],
        home_team_id=row["home_team_id"],
        away_team_id=row["away_team_id"],
        home_team_name=row["home_team_name"],
        away_team_name=row["away_team_name"],
        home_score=row["home_score"],
        away_score=row["away_score"],
    )


async def list_matches_to_poll(
    conn: Connection, *, now: datetime, grace: timedelta
) -> tuple[PollMatch, ...]:
    """The matches to poll at `now` (see the module text). A read only, exactly ONE query.

    `now` must be timezone-aware and `grace` must not be negative. Errors leave as typed
    `DatabaseError`s.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if grace < timedelta(0):
        raise ValueError("grace must not be negative")
    try:
        grace_start = now.astimezone(UTC) - grace
    except OverflowError:
        raise ValueError("the grace time is outside the dates that can be stored") from None
    params = {
        "source": Source.FLASHSCORE.value,
        "kind": MappingKind.MATCH.value,
        "live": MatchStatus.LIVE.value,
        "half_time": MatchStatus.HALF_TIME.value,
        "finished": MatchStatus.FINISHED.value,
        "grace_start": grace_start,
    }
    with translating_errors():
        async with conn.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(_LIST_MATCHES_TO_POLL, params)
            rows = await cursor.fetchall()
    return tuple(_poll_match(row) for row in rows)
