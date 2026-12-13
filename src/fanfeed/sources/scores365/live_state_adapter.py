"""365Scores live state adapter (A17d step 1): the A06b live state capability for 365Scores.

One call asks for the full data of ONE game (the form chosen in A17: no `lastUpdateId`) and
parses it with `parse_scores365_live_state`, which reads it in its game data form.

Rules:
- A missing, blank or malformed game id raises `InvalidGameIdError` before anything is fetched.
- One request per call. Fetch errors and parse errors pass through unchanged.
- No URL, header or field is written in this module: the configuration is the only source.
- A game of a competition that is not configured gives no record (counted in `skipped`).
- The adapter does not compare the id in the answer with the id asked for.
- Not registered in the registry yet. No matching, no database.
"""

from functools import partial

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import LiveStateRecord
from fanfeed.sources.scores365.adapter_shared import check_game_id, fetch_scores365
from fanfeed.sources.scores365.live_state_parser import parse_scores365_live_state
from fanfeed.sources.scores365.request_config import (
    SCORES365_REQUEST_CONFIG,
    Scores365RequestConfig,
    build_game_url,
)


class Scores365LiveStateAdapter:
    """Fetches and parses the live state of one game per call."""

    def __init__(
        self, fetcher: Fetcher, config: Scores365RequestConfig = SCORES365_REQUEST_CONFIG
    ) -> None:
        self._fetcher = fetcher
        self._config = config

    @property
    def source(self) -> Source:
        return Source.SCORES365

    async def fetch_live_state(
        self, game_id: str | int | None = None
    ) -> ParseResult[LiveStateRecord]:
        """The live state of the game `game_id`.

        The argument has a default only so that the method fits the A06b protocol, which takes
        none. Without an id nothing is fetched.
        """
        url = build_game_url(check_game_id(game_id), self._config)
        parse = partial(parse_scores365_live_state, config=self._config)
        return await fetch_scores365(self._fetcher, url, self._config, parse)
