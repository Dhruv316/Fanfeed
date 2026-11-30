"""The shape every fetcher has. The replay test double (A06b) will have it too."""

from typing import Protocol

from fanfeed.sources.fetch.models import FetchRequest, RawResponse


class Fetcher(Protocol):
    """Get one URL. Raises a `SourceError` subclass on failure. One fetcher per source."""

    async def fetch(self, request: FetchRequest) -> RawResponse: ...

    async def aclose(self) -> None: ...
