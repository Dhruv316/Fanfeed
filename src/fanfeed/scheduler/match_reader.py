"""The match list read of the runner (A09a): the A09 read function on the shared pool.

It joins `list_matches_for_planning` (ONE SELECT) to the settings. Nothing else is read.
"""

from contextlib import AbstractAsyncContextManager
from datetime import datetime, timedelta
from typing import Protocol

from fanfeed.config.scheduler import SchedulerSettings
from fanfeed.db.planning_matches import PlanningMatch, list_matches_for_planning
from fanfeed.db.repositories import Connection


class ConnectionSource(Protocol):
    """The part of the pool used here (the real `Database` fits)."""

    def connection(self) -> AbstractAsyncContextManager[Connection]: ...


class DatabaseMatchReader:
    """Reads the matches to plan over at a given moment. One query per call."""

    def __init__(self, database: ConnectionSource, settings: SchedulerSettings) -> None:
        self._database = database
        self._settings = settings

    async def __call__(self, now: datetime) -> tuple[PlanningMatch, ...]:
        settings = self._settings
        async with self._database.connection() as conn:
            return await list_matches_for_planning(
                conn,
                now=now,
                hard_cap=timedelta(seconds=settings.match_max_duration_seconds),
                grace=timedelta(seconds=settings.window_grace_seconds),
                lookahead=timedelta(seconds=settings.planning_lookahead_seconds),
            )
