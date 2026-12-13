"""Shared pieces of the 365Scores adapters (A17d step 1): the game id check and the request.

Used by the fixtures and live state adapters now; the events and lineups adapters reuse them.
Stateless: no I/O of their own (the injected `Fetcher` does it), no clock, nothing kept.
"""

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.models import FetchRequest
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.fetch.request_headers import clean_request_headers
from fanfeed.sources.fetch_and_parse import fetch_and_parse
from fanfeed.sources.parsing import Parser, ParseResult
from fanfeed.sources.records import SourceRecord
from fanfeed.sources.scores365.request_config import (
    SCORES365_REQUEST_CONFIG,
    InvalidGameIdError,
    Scores365RequestConfig,
    build_game_url,
)


def check_game_id(game_id: object) -> str:
    """A 365Scores game id as text. Raises `InvalidGameIdError`.

    Accepts a whole number or text made of ASCII digits (the only forms in the samples). The
    digit rule itself is the one of `build_game_url`, so it is written in one place only.
    """
    if isinstance(game_id, bool) or not isinstance(game_id, (int, str)):
        raise InvalidGameIdError("the game id must be text or a whole number")
    text = str(game_id)
    build_game_url(text, SCORES365_REQUEST_CONFIG)
    return text


async def fetch_scores365[R: SourceRecord](
    fetcher: Fetcher, url: str, config: Scores365RequestConfig, parse: Parser[R]
) -> ParseResult[R]:
    """One `GET` of `url` with the configured headers (cleaned by the A06 rules, which refuse
    cookie and authorization), expecting JSON, then `parse`. Errors pass through unchanged."""
    request = FetchRequest(
        source=Source.SCORES365,
        url=url,
        headers=clean_request_headers(config.request_headers()),
        expect="json",
    )
    return await fetch_and_parse(fetcher, request, parse)
