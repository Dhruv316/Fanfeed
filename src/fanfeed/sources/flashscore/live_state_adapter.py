"""Flashscore live state adapter (A10b step 2): the A06b live state capability for Flashscore.

One call makes ONE request for the day feed (all football matches of one day, every status) and
parses it with `parse_live_states` through `fetch_and_parse`. One request gives the live state of
ALL matches of our leagues. The request is built only from the A10 configuration
(`FLASHSCORE_DAY_FEED_CONFIG`: URL from `build_day_feed_url`, headers from `request_headers`, so
never a cookie or authorization header). It expects text, the kind of the day feed sample.

Rules:
- An unknown league key (`UnknownLeagueError`), an empty list of keys (`ValueError`) and a day
  offset the A10 study does not show (`InvalidDayOffsetError`) raise BEFORE anything is fetched.
- Fetch errors and parse errors pass through unchanged. Nothing is caught here.
- The accepted content types are read from the configuration value
  (`FlashscoreDayFeedConfig.accepted_content_types`, UNVERIFIED) and handed to the parser;
  `fetch_and_parse` has no content type argument, so the parser is where the check is made.
- No I/O of its own, no clock, no environment variable, no state between calls. The instance
  holds only the fetcher and the immutable configurations.
- No per-match request: no live sample proves one (docs/BUILD_LOG.md, A10 "Option B").
- No minute: A10a builds none (open question for A11). No matching, no database.
"""

from collections.abc import Sequence
from functools import partial

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.models import FetchRequest
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.fetch_and_parse import fetch_and_parse
from fanfeed.sources.flashscore.config import FLASHSCORE_FIXTURES_CONFIG, FlashscoreFixturesConfig
from fanfeed.sources.flashscore.live_state_parser import DEFAULT_LEAGUE_KEYS, parse_live_states
from fanfeed.sources.flashscore.live_status_config import (
    FLASHSCORE_DAY_FEED_CONFIG,
    LIVE_TAB_DAY_OFFSET,
    FlashscoreDayFeedConfig,
    build_day_feed_url,
)
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import LiveStateRecord

# The one sport of this adapter (the only sport the A10 samples prove).
_SPORT = "football"


class FlashscoreLiveStateAdapter:
    """Fetches and parses the day feed of one day for our leagues per call."""

    def __init__(
        self,
        fetcher: Fetcher,
        config: FlashscoreDayFeedConfig = FLASHSCORE_DAY_FEED_CONFIG,
        leagues: FlashscoreFixturesConfig = FLASHSCORE_FIXTURES_CONFIG,
    ) -> None:
        self._fetcher = fetcher
        self._config = config
        self._leagues = leagues

    @property
    def source(self) -> Source:
        return Source.FLASHSCORE

    async def fetch_live_state(
        self,
        day_offset: int | str = LIVE_TAB_DAY_OFFSET,
        league_keys: Sequence[str] = DEFAULT_LEAGUE_KEYS,
    ) -> ParseResult[LiveStateRecord]:
        """The live state of every match of `league_keys` in the day feed of `day_offset`.

        Both arguments have defaults (today, both leagues), so the method fits the A06b protocol,
        which takes none. Bad values raise before the fetcher is called.
        """
        if not league_keys:
            raise ValueError("at least one league key is needed")
        for key in league_keys:
            self._leagues.league(key)
        request = FetchRequest(
            source=self.source,
            url=build_day_feed_url(_SPORT, day_offset, self._config),
            headers=self._config.request_headers(),
            expect="text",
        )
        parse = partial(
            parse_live_states,
            league_keys=list(league_keys),
            config=self._leagues,
            accepted_content_types=self._config.accepted_content_types,
        )
        return await fetch_and_parse(self._fetcher, request, parse)
