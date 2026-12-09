"""Flashscore match events adapter (A13c step 2): the A06b match detail capability.

Input: the source match reference (`SourceMatchRef`, whose `match_id` is the Flashscore event id,
the same as the A07 fixture source match id: proved in A13) plus the home and away team names as
Flashscore writes them. The request comes from the A13 configuration only (URL from
`build_incidents_url`, headers from `FlashscoreIncidentsConfig.request_headers`; never a cookie
or an authorization header) and expects JSON. `fetch_and_parse` fetches and parses with
`parse_match_events`.

Rules:
- A blank or malformed event id raises `InvalidEventIdError` before anything is fetched.
- A reference of another source is a `ValueError` (a wiring mistake), also before any fetch.
- Fetch errors and parse errors pass through unchanged. Nothing is caught here.
- No I/O of its own, no clock, no environment variable, no result kept between calls.
- No URL, header or field is written in this module: the configuration is the only source.
- No matching, no ids of our own, no database (A14).
"""

from functools import partial

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.models import FetchRequest
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.fetch_and_parse import fetch_and_parse
from fanfeed.sources.flashscore.events_parser import parse_match_events
from fanfeed.sources.flashscore.incidents_config import (
    FLASHSCORE_INCIDENTS_CONFIG,
    FlashscoreIncidentsConfig,
    InvalidEventIdError,
    build_incidents_url,
)
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import EventRecord, SourceMatchRef


class FlashscoreEventsAdapter:
    """Fetches and parses the incidents of one match per call."""

    def __init__(
        self,
        fetcher: Fetcher,
        config: FlashscoreIncidentsConfig = FLASHSCORE_INCIDENTS_CONFIG,
    ) -> None:
        self._fetcher = fetcher
        self._config = config

    @property
    def source(self) -> Source:
        return Source.FLASHSCORE

    async def fetch_events(
        self,
        match: SourceMatchRef,
        home_team_name: str | None = None,
        away_team_name: str | None = None,
    ) -> ParseResult[EventRecord]:
        """Events of `match`. The team names have a default only so that the method fits the
        A06b protocol, which takes none (A06b says a later step may add arguments with
        defaults). Without both names nothing is fetched: `ValueError`.
        """
        match.ensure_source(self.source)
        if home_team_name is None or away_team_name is None:
            raise ValueError("the home and away team names are required to read the events")
        if not home_team_name.strip() or not away_team_name.strip():
            raise ValueError("the home and away team names must not be blank")
        url = build_incidents_url(match.match_id, self._config)
        request = FetchRequest(
            source=self.source, url=url, headers=self._config.request_headers(), expect="json"
        )
        parse = partial(
            parse_match_events,
            match_id=match.match_id,
            home_team_name=home_team_name,
            away_team_name=away_team_name,
        )
        return await fetch_and_parse(self._fetcher, request, parse)


__all__ = ["FlashscoreEventsAdapter", "InvalidEventIdError"]
