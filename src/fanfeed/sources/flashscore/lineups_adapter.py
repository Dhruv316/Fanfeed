"""Flashscore lineups adapter (A13e): the A06b lineups capability.

Input: the source match reference (`SourceMatchRef`, whose `match_id` is the Flashscore event id,
the same as the A07 fixture source match id) plus the home and away team names as Flashscore
writes them. The lineups sit in the SAME `dlie2` answer as the incidents (A13a, docs/BUILD_LOG.md),
so the request comes from the A13 incidents configuration only (URL from `build_incidents_url`,
headers from `FlashscoreIncidentsConfig.request_headers`; never a cookie or an authorization
header) and expects JSON. `fetch_and_parse` fetches and parses with `parse_lineups`. The
version-bound values (the query hash, the project id) live in that one configuration place.

The result carries the availability outcome (`official`, `predicted` or `absent`). The PREDICTED
lineup has its own query in the samples; its request is in no `_notes.md` entry, so this adapter
does NOT fetch it (A13a). A match whose lineup is not published gives whatever this query answers:
see docs/BUILD_LOG.md, "A13e", for what is and is not known.

Rules:
- A blank or malformed event id raises `InvalidEventIdError` before anything is fetched.
- A reference of another source is a `ValueError` (a wiring mistake), also before any fetch.
- Both team names are required (`ValueError` before any fetch); the A06b protocol takes none, so
  they have a default only to fit it (A06b: a later step may add arguments with defaults).
- ONE request per call. Fetch errors and parse errors pass through unchanged. Nothing is caught.
- No I/O of its own, no clock, no environment variable, no result kept between calls.
- No URL, header or field is written in this module: the configuration is the only source.
- No matching, no ids of our own, no storage (A14a), no polling (A14b).
"""

from functools import partial

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.models import FetchRequest
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.fetch_and_parse import fetch_and_parse
from fanfeed.sources.flashscore.incidents_config import (
    FLASHSCORE_INCIDENTS_CONFIG,
    FlashscoreIncidentsConfig,
    InvalidEventIdError,
    build_incidents_url,
)
from fanfeed.sources.flashscore.lineups_parser import parse_lineups
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import LineupEntryRecord, SourceMatchRef


class FlashscoreLineupsAdapter:
    """Fetches and parses the lineups of one match per call."""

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

    async def fetch_lineups(
        self,
        match: SourceMatchRef,
        home_team_name: str | None = None,
        away_team_name: str | None = None,
    ) -> ParseResult[LineupEntryRecord]:
        """The lineups of `match`, with the availability outcome. Without both team names
        nothing is fetched: `ValueError`.
        """
        match.ensure_source(self.source)
        if home_team_name is None or away_team_name is None:
            raise ValueError("the home and away team names are required to read the lineups")
        if not home_team_name.strip() or not away_team_name.strip():
            raise ValueError("the home and away team names must not be blank")
        url = build_incidents_url(match.match_id, self._config)
        request = FetchRequest(
            source=self.source, url=url, headers=self._config.request_headers(), expect="json"
        )
        parse = partial(
            parse_lineups,
            match_id=match.match_id,
            home_team_name=home_team_name,
            away_team_name=away_team_name,
        )
        return await fetch_and_parse(self._fetcher, request, parse)


__all__ = ["FlashscoreLineupsAdapter", "InvalidEventIdError"]
