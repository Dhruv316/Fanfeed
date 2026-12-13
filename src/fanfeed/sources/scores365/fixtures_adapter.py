"""365Scores fixtures adapter (A17d step 1): the A06b fixtures capability for 365Scores.

365Scores has no sampled request for the games of one competition (A17 step 2), so the request is
the configured DAY LIST, which holds every competition of one day. The league asked for is picked
out by `parse_scores365_fixtures`, which is given a configuration that holds that league only:
games of every other competition (the other configured league too) are counted in `skipped`.

Rules:
- An unknown or missing league key raises `UnknownLeagueError`, a missing or invalid day raises
  `InvalidDayError`, both before anything is fetched. There is no clock here, so the caller
  always says which day (in the configured time zone).
- One request per call. Fetch errors and parse errors pass through unchanged.
- No URL, header or field is written in this module: the configuration is the only source.
- Not registered in the registry yet. No matching, no database.
"""

from dataclasses import replace
from datetime import date, datetime
from functools import partial

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.scores365.adapter_shared import fetch_scores365
from fanfeed.sources.scores365.fixtures_parser import parse_scores365_fixtures
from fanfeed.sources.scores365.request_config import (
    SCORES365_REQUEST_CONFIG,
    InvalidDayError,
    Scores365RequestConfig,
    UnknownLeagueError,
    build_day_url,
)


class Scores365FixturesAdapter:
    """Fetches one day list per call and returns the fixtures of one league."""

    def __init__(
        self, fetcher: Fetcher, config: Scores365RequestConfig = SCORES365_REQUEST_CONFIG
    ) -> None:
        self._fetcher = fetcher
        self._config = config

    @property
    def source(self) -> Source:
        return Source.SCORES365

    async def fetch_fixtures(
        self, league_key: str | None = None, day: date | str | None = None
    ) -> ParseResult[FixtureRecord]:
        """Fixtures of `league_key` on `day` (a `date` or `YYYY-MM-DD`).

        The arguments have defaults only so that the method fits the A06b protocol, which takes
        none. Without both, nothing is fetched.
        """
        if league_key is None:
            known = ", ".join(sorted(league.league_key for league in self._config.leagues))
            raise UnknownLeagueError(f"a league key is required; configured: {known}")
        league = self._config.league(league_key)
        if not isinstance(day, (date, str)) or isinstance(day, datetime):
            raise InvalidDayError("a day is required: a date or text YYYY-MM-DD")
        url = build_day_url(day, self._config)
        one_league = replace(
            self._config,
            leagues=(league,),
            season_bound=(self._config.season_for(league_key),),
        )
        parse = partial(parse_scores365_fixtures, config=one_league)
        return await fetch_scores365(self._fetcher, url, self._config, parse)
