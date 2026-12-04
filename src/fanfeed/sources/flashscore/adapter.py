"""Flashscore fixtures adapter (A07c part 1): the A06b fixtures capability for Flashscore.

For a league key it builds the request from the A07 configuration only (URL from
`build_fixtures_url`, headers from `FlashscoreFixturesConfig.request_headers`), fetches it with
the injected `Fetcher` and parses the answer with `parse_fixtures` through `fetch_and_parse`.
The request expects an HTML page, because the chosen sample kind is the HTML fixtures page.

Rules:
- An unknown league key raises `UnknownLeagueError` (the configuration's own typed error) before
  anything is fetched. See docs/BUILD_LOG.md for why no `SourceError` fits.
- Fetch errors and parse errors pass through unchanged. Nothing is caught here.
- No I/O of its own, no clock, no environment variable, and no result is kept between calls.
  The instance holds only the fetcher and the (immutable) configuration it was given.
- No URL, header or field is written in this module: the configuration is the only source.
- Not registered in the registry (a later build does that). No matching, no database.
"""

from functools import partial

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.models import FetchRequest
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.fetch_and_parse import fetch_and_parse
from fanfeed.sources.flashscore.config import (
    FLASHSCORE_FIXTURES_CONFIG,
    FlashscoreFixturesConfig,
    UnknownLeagueError,
    build_fixtures_url,
)
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord


class FlashscoreFixturesAdapter:
    """Fetches and parses the fixtures page of one configured league per call."""

    def __init__(
        self,
        fetcher: Fetcher,
        config: FlashscoreFixturesConfig = FLASHSCORE_FIXTURES_CONFIG,
    ) -> None:
        self._fetcher = fetcher
        self._config = config

    @property
    def source(self) -> Source:
        return Source.FLASHSCORE

    async def fetch_fixtures(self, league_key: str | None = None) -> ParseResult[FixtureRecord]:
        """Fixtures of `league_key`. The argument has a default only so that the method fits the
        A06b protocol, which takes none (A06b says a later step may add arguments with defaults).
        Without a key nothing can be fetched: `UnknownLeagueError`, and the fetcher is not called.
        """
        if league_key is None:
            known = ", ".join(sorted(league.league_key for league in self._config.leagues))
            raise UnknownLeagueError(f"a league key is required; configured: {known}")
        request = FetchRequest(
            source=self.source,
            url=build_fixtures_url(league_key, self._config),
            headers=self._config.request_headers(),
            expect="html",
        )
        parse = partial(parse_fixtures, league_key=league_key, config=self._config)
        return await fetch_and_parse(self._fetcher, request, parse)
