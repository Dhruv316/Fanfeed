"""Adapter capabilities (A06b-1): one async protocol per thing a source can provide.

A source implements ONLY the capabilities it has (365Scores has no assists, Rubiscore has only
ratings). Code that needs one capability asks for that protocol; they are `runtime_checkable`, so
`isinstance(adapter, RatingsProvider)` tells whether an adapter has it (only the method and the
`source` name are checked, not the signature).

Every method returns a `ParseResult` or raises a `SourceError` subclass: fetch errors (blocked,
cool-down, timeout, unavailable, HTTP status) and parse errors (format changed, empty answer where
data is needed) are all typed. An adapter builds the request, then lets `fetch_and_parse` fetch,
parse and handle errors. An adapter fetches and parses only: no database, no matching.

Methods take no league or date arguments on purpose. Which leagues a source covers, and which
URLs it uses, is the adapter's own configuration (never known to the scheduler). This is a
proposal made without real samples; a later step may add arguments with defaults.
"""

from typing import Protocol, runtime_checkable

from fanfeed.domain.enums import Source
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import (
    EventRecord,
    FixtureRecord,
    LineupEntryRecord,
    LiveStateRecord,
    PlayerRatingRecord,
    SourceMatchRef,
)


@runtime_checkable
class SourceAdapter(Protocol):
    """What every adapter has: the source it reads."""

    @property
    def source(self) -> Source: ...


@runtime_checkable
class FixturesProvider(SourceAdapter, Protocol):
    """Fixtures of the leagues the adapter is configured for."""

    async def fetch_fixtures(self) -> ParseResult[FixtureRecord]: ...


@runtime_checkable
class LiveStateProvider(SourceAdapter, Protocol):
    """The live state (status, minute, score) of the matches the source lists as live or
    changed. A match missing from the answer is not reported as anything."""

    async def fetch_live_state(self) -> ParseResult[LiveStateRecord]: ...


@runtime_checkable
class MatchDetailProvider(SourceAdapter, Protocol):
    """The events of one match: goals, assists, cards, substitutions."""

    async def fetch_events(self, match: SourceMatchRef) -> ParseResult[EventRecord]: ...


@runtime_checkable
class LineupsProvider(SourceAdapter, Protocol):
    """The lineups of one match: starting 11 and bench per team. A lineup that is not published
    yet is an empty result, not an error."""

    async def fetch_lineups(self, match: SourceMatchRef) -> ParseResult[LineupEntryRecord]: ...


@runtime_checkable
class RatingsProvider(SourceAdapter, Protocol):
    """The player ratings of one match."""

    async def fetch_ratings(self, match: SourceMatchRef) -> ParseResult[PlayerRatingRecord]: ...
