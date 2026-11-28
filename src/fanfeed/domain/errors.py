"""Typed errors. Source errors carry which source failed and a clear message."""

from fanfeed.domain.enums import Source


class FanFeedError(Exception):
    """Base class for every error FanFeed raises on purpose."""


class SourceError(FanFeedError):
    """A problem while getting data from one source."""

    def __init__(self, source: Source, message: str) -> None:
        if not message.strip():
            raise ValueError("a source error needs a non-empty message")
        # Passing both values keeps the error picklable and copyable.
        super().__init__(source, message)
        self.source = source
        self.message = message

    def __str__(self) -> str:
        return f"{self.source.value}: {self.message}"


class SourceTimeoutError(SourceError):
    """The request to the source timed out."""


class SourceBlockedError(SourceError):
    """The source blocked the request: HTTP 403, HTTP 429 or a CAPTCHA page."""


class SourceFormatError(SourceError):
    """The response format changed or cannot be parsed."""


class SourceEmptyResultError(SourceError):
    """The source returned nothing when data was expected."""


class DatabaseError(FanFeedError):
    """A problem while talking to the database. The message never contains a secret.

    `sqlstate` is the five-character PostgreSQL error code when the server gave one.
    `constraint` is the name of the violated constraint, when there was one.
    """

    def __init__(
        self, message: str, sqlstate: str | None = None, constraint: str | None = None
    ) -> None:
        if not message.strip():
            raise ValueError("a database error needs a non-empty message")
        # Passing every value keeps the error picklable and copyable.
        super().__init__(message, sqlstate, constraint)
        self.message = message
        self.sqlstate = sqlstate
        self.constraint = constraint

    def __str__(self) -> str:
        return self.message


class DatabaseUnavailableError(DatabaseError):
    """The database cannot be reached: refused, lost, no free pooled connection, pool closed."""


class DatabaseTimeoutError(DatabaseError):
    """A database call took longer than its time limit."""


class DatabaseConstraintError(DatabaseError):
    """The database rejected the data (unique, foreign key, check or not-null constraint)."""


class DatabaseQueryError(DatabaseError):
    """Any other database failure, for example a bad query or a missing table."""


class MigrationError(DatabaseError):
    """A migration problem: edited file, wrong order, missing file or a failed script."""
