"""Typed errors of the team matcher (A08 part 2.2) and of the team seed file (A08 part 3.1).

The matcher is built from alias rows. A row set that cannot be used as it is makes the build fail
with one of these errors, because the matcher never guesses, drops or merges a row. Both errors
derive from `FanFeedError` (the base of every error FanFeed raises on purpose). No existing type
fits: `SourceError` is for getting data from a source and `DatabaseError` is for the database,
and neither is about the content of an alias table.

The seed file reader (`team_seed_reader.py`) has its own errors, at the end of this file, for the
same reason: the file is not a source response and not the database. They name the entry
position and a field name and never echo any text from the file.

All errors keep their values as attributes and as `args`, so they can be pickled and copied.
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


class TeamSeedError(FanFeedError):
    """The team seed file cannot be used as it is (A08 part 3.1)."""


class TeamSeedFormatError(TeamSeedError):
    """The file as a whole is unusable: not UTF-8, not JSON, or not the expected top level.

    `problem` is a fixed sentence written in the code. Nothing from the file is in it.
    """

    def __init__(self, problem: str) -> None:
        message = f"team seed: {problem}"
        super().__init__(message)
        # Passing every value keeps the error picklable and copyable.
        self.args = (problem,)
        self.message = message
        self.problem = problem

    def __str__(self) -> str:
        return self.message


class TeamSeedEntryError(TeamSeedError):
    """Base of the errors about ONE entry of the file.

    `position` counts the entries of the file from 0. `problem` is a fixed sentence written in the
    code. `field` is one of our own field names, or None when the entry as a whole is meant. No
    text from the file is ever in the message.
    """

    def __init__(self, position: int, problem: str, field: str | None = None) -> None:
        where = f"entry at position {position} (the first entry is position 0)"
        message = f"team seed: the {where} {problem}"
        super().__init__(message)
        # Passing every value keeps the error picklable and copyable.
        self.args = (position, problem, field)
        self.message = message
        self.position = position
        self.problem = problem
        self.field = field

    def __str__(self) -> str:
        return self.message


class MissingSeedFieldError(TeamSeedEntryError):
    """An entry has no value for a field that every entry needs (league key or name)."""

    def __init__(self, position: int, field: str) -> None:
        super().__init__(position, f"has no field {field!r}", field)
        self.args = (position, field)


class EmptySeedFieldError(TeamSeedEntryError):
    """An entry has a field that is empty or only spaces."""

    def __init__(self, position: int, field: str) -> None:
        super().__init__(position, f"has an empty field {field!r}", field)
        self.args = (position, field)


class MalformedSeedEntryError(TeamSeedEntryError):
    """An entry is not shaped as the file format says (not an object, a field that is not text,
    or a field the format does not have)."""

    def __init__(self, position: int, problem: str, field: str | None = None) -> None:
        super().__init__(position, f"is malformed: {problem}", field)
        self.args = (position, problem, field)


class DuplicateSeedEntryError(TeamSeedEntryError):
    """An entry repeats an earlier one. `first_position` is where the earlier one is.

    `field` is "name" when the league key and the name repeat, and "flashscore_team_id" when only
    the Flashscore team id repeats inside one league.
    """

    def __init__(self, position: int, first_position: int, field: str) -> None:
        problem = f"repeats the entry at position {first_position} (same {field})"
        super().__init__(position, problem, field)
        self.args = (position, first_position, field)
        self.first_position = first_position


class AliasSeedError(FanFeedError):
    """The 365Scores alias seed file cannot be used as it is (A18 step 2)."""


class AliasSeedFormatError(AliasSeedError):
    """The file as a whole is unusable. `problem` is a fixed sentence written in the code."""

    def __init__(self, problem: str) -> None:
        message = f"alias seed: {problem}"
        super().__init__(message)
        # Passing every value keeps the error picklable and copyable.
        self.args = (problem,)
        self.message = message
        self.problem = problem

    def __str__(self) -> str:
        return self.message


class AliasSeedEntryError(AliasSeedError):
    """ONE entry is unusable. `position` counts from 0, `field` is one of our field names or None.

    `problem` is written in the code. No text of the file is ever in the message.
    """

    def __init__(self, position: int, problem: str, field: str | None = None) -> None:
        where = f"entry at position {position} (the first entry is position 0)"
        message = f"alias seed: the {where} {problem}"
        super().__init__(message)
        # Passing every value keeps the error picklable and copyable.
        self.args = (position, problem, field)
        self.message = message
        self.position = position
        self.problem = problem
        self.field = field

    def __str__(self) -> str:
        return self.message
