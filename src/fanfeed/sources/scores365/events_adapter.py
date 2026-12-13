"""365Scores match events adapter (A17d step 2): the A06b match detail capability.

Input: the source match reference (`SourceMatchRef`, whose `match_id` is the 365Scores game id).
One call asks for the full data of that game (the form chosen in A17: no `lastUpdateId`) and
parses it with `parse_scores365_match_events`.

No team names are taken: the game data holds both team ids and names (the A17b team side form),
so the records carry the payload names.

Rules:
- A blank or malformed game id raises before anything is fetched (`SourceMatchRef` refuses a
  blank one, `InvalidGameIdError` covers the rest).
- A reference of another source is a `ValueError` (a wiring mistake), also before any fetch.
- One request per call. Fetch errors and parse errors pass through unchanged.
- No URL, header or field is written in this module: the configuration is the only source.
- The adapter does not compare the id in the answer with the id asked for.
- Not registered in the registry yet. No matching, no database.
"""

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import EventRecord, SourceMatchRef
from fanfeed.sources.scores365.adapter_shared import check_game_id, fetch_scores365
from fanfeed.sources.scores365.events_parser import parse_scores365_match_events
from fanfeed.sources.scores365.request_config import (
    SCORES365_REQUEST_CONFIG,
    Scores365RequestConfig,
    build_game_url,
)


class Scores365EventsAdapter:
    """Fetches and parses the events of one game per call."""

    def __init__(
        self, fetcher: Fetcher, config: Scores365RequestConfig = SCORES365_REQUEST_CONFIG
    ) -> None:
        self._fetcher = fetcher
        self._config = config

    @property
    def source(self) -> Source:
        return Source.SCORES365

    async def fetch_events(self, match: SourceMatchRef) -> ParseResult[EventRecord]:
        """The events of `match`."""
        match.ensure_source(self.source)
        url = build_game_url(check_game_id(match.match_id), self._config)
        return await fetch_scores365(self._fetcher, url, self._config, parse_scores365_match_events)
