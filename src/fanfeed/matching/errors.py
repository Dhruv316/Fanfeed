"""Typed errors of the team matcher (A08 part 2.2).

The matcher is built from alias rows. A row set that cannot be used as it is makes the build fail
with one of these errors, because the matcher never guesses, drops or merges a row. Both errors
derive from `FanFeedError` (the base of every error FanFeed raises on purpose). No existing type
fits: `SourceError` is for getting data from a source and `DatabaseError` is for the database,
and neither is about the content of an alias table.

Both errors keep their values as attributes and as `args`, so they can be pickled and copied.
"""

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import FanFeedError


class AliasTableError(FanFeedError):
    """The alias rows given to the matcher cannot be used as they are."""


class EmptyAliasKeyError(AliasTableError):
    """An alias row whose name key is empty (the text holds no letter and no digit).

    `position` counts the rows given to the matcher from 0. `alias` is the text exactly as given.
    """

    def __init__(self, source: Source, position: int, alias: str) -> None:
        where = f"alias row at position {position} (the first row is position 0)"
        message = f"{source}: the {where} has an empty name key: {alias!r}"
        super().__init__(message)
        # Passing every value keeps the error picklable and copyable.
        self.args = (source, position, alias)
        self.message = message
        self.source = source
        self.position = position
        self.alias = alias

    def __str__(self) -> str:
        return self.message


class AmbiguousAliasError(AliasTableError):
    """Two alias rows of one source have the same name key and DIFFERENT team ids.

    `first_team_id` and `second_team_id` are the two ids in plain text order, so the error is the
    same whatever the order of the rows.
    """

    def __init__(self, source: Source, key: str, first_team_id: str, second_team_id: str) -> None:
        pair = f"{first_team_id!r} and {second_team_id!r}"
        message = f"{source}: the name key {key!r} belongs to two different teams, {pair}"
        super().__init__(message)
        # Passing every value keeps the error picklable and copyable.
        self.args = (source, key, first_team_id, second_team_id)
        self.message = message
        self.source = source
        self.key = key
        self.first_team_id = first_team_id
        self.second_team_id = second_team_id

    def __str__(self) -> str:
        return self.message
