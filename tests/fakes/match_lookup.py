"""An in-memory `MatchLookup` for tests (A08a part 1). It lives under tests/, never in src/.

It answers the two questions of the protocol from two dictionaries that a test fills with MADE UP
data, and it records every question it was asked, so a test can check that a held fixture was
never looked up. It writes nothing anywhere.
"""

from datetime import datetime

from fanfeed.domain.enums import Source
from fanfeed.normalize.lookup import MappedMatch, MatchNaturalKey


class InMemoryMatchLookup:
    """Mappings and matches kept in dictionaries. Implements `MatchLookup`."""

    def __init__(self) -> None:
        self._mappings: dict[tuple[Source, str], MappedMatch] = {}
        self._matches: dict[MatchNaturalKey, str] = {}
        self.mapping_questions: list[tuple[Source, str]] = []
        self.natural_key_questions: list[MatchNaturalKey] = []

    def add_mapping(
        self, source: Source, source_match_id: str, match_id: str, kickoff: datetime
    ) -> None:
        self._mappings[(source, source_match_id)] = MappedMatch(match_id, kickoff)

    def add_match(self, key: MatchNaturalKey, match_id: str) -> None:
        self._matches[key] = match_id

    async def find_mapped_match(self, source: Source, source_match_id: str) -> MappedMatch | None:
        self.mapping_questions.append((source, source_match_id))
        return self._mappings.get((source, source_match_id))

    async def find_match_by_natural_key(self, key: MatchNaturalKey) -> str | None:
        self.natural_key_questions.append(key)
        return self._matches.get(key)
