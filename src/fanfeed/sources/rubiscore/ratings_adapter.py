"""Rubiscore player ratings adapter (A15b step 2): the A06b ratings capability.

Input: the source match reference (`SourceMatchRef`, whose `match_id` is the Rubiscore match id,
the `eventId` of the match, as the A15 configuration says). No team name is needed: the parser
reads the match id and both team names from the answer itself. The request comes from the A15
configuration only (URL from `build_match_url`, headers from
`RubiscoreMatchConfig.request_headers()`; never a cookie, an authorization header or a referer)
and expects JSON. `fetch_and_parse` fetches and parses with `parse_player_ratings`.

Rules:
- A blank or malformed match id raises `InvalidMatchIdError` before anything is fetched. (A
  reference cannot hold a blank id at all: `SourceMatchRef` refuses it.)
- A reference of another source is a `ValueError` (a wiring mistake), also before any fetch.
- Fetch errors and parse errors pass through unchanged. Nothing is caught here.
- No I/O of its own, no clock, no environment variable, no result kept between calls.
- No URL, header or field is written in this module: the configuration is the only source.
- The adapter does not check that the match id in the answer is the one asked for, and it does
  not link players or matches to our own (A16, A18).
"""

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.models import FetchRequest
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.fetch_and_parse import fetch_and_parse
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import PlayerRatingRecord, SourceMatchRef
from fanfeed.sources.rubiscore.match_config import (
    RUBISCORE_MATCH_CONFIG,
    InvalidMatchIdError,
    RubiscoreMatchConfig,
    build_match_url,
)
from fanfeed.sources.rubiscore.ratings_parser import parse_player_ratings


class RubiscoreRatingsAdapter:
    """Fetches and parses the player ratings of one match per call."""

    def __init__(
        self,
        fetcher: Fetcher,
        config: RubiscoreMatchConfig = RUBISCORE_MATCH_CONFIG,
    ) -> None:
        self._fetcher = fetcher
        self._config = config

    @property
    def source(self) -> Source:
        return Source.RUBISCORE

    async def fetch_ratings(self, match: SourceMatchRef) -> ParseResult[PlayerRatingRecord]:
        """The ratings of `match`. Nothing is fetched when the reference is not valid."""
        match.ensure_source(self.source)
        url = build_match_url(match.match_id, self._config)
        request = FetchRequest(
            source=self.source, url=url, headers=self._config.request_headers(), expect="json"
        )
        return await fetch_and_parse(self._fetcher, request, parse_player_ratings)


__all__ = ["InvalidMatchIdError", "RubiscoreRatingsAdapter"]
