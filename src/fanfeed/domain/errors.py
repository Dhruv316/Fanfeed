"""Typed errors. Source errors carry which source failed and a clear message."""

from datetime import datetime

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


class SourceDeadlineError(SourceTimeoutError):
    """The overall deadline of one fetch ran out (added in A06a-1).

    It is raised when the deadline passes while waiting for the rate limiter, before an attempt
    could start, or during an attempt. It is a `SourceTimeoutError`, so code that handles timeouts
    still works, but the retry layer never retries it: there is no time left by definition.
    """


class SourceBlockedError(SourceError):
    """The source blocked the request: HTTP 403, HTTP 429 or a CAPTCHA page.

    `status` is the HTTP status when there was one. `retry_after_seconds` is the wait the source
    asked for in its Retry-After header, when it sent a usable one. Both are optional, so the
    two-argument form `SourceBlockedError(source, message)` keeps working (added in A06).
    """

    def __init__(
        self,
        source: Source,
        message: str,
        status: int | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(source, message)
        if retry_after_seconds is not None and retry_after_seconds < 0:
            raise ValueError("retry_after_seconds cannot be negative")
        # Passing every value keeps the error picklable and copyable.
        self.args = (source, message, status, retry_after_seconds)
        self.status = status
        self.retry_after_seconds = retry_after_seconds


class SourceCoolDownError(SourceBlockedError):
    """The source is cooling down after repeated blocks, so NO request was sent (A06a-2 part 1).

    `retry_at` is the UTC moment the source will be tried again. `retry_after_seconds` is the wait
    that is left. `probe_in_flight` is True when the cool-down is over but a single test request
    is already running: the wait is then 0 and the answer comes when that test request ends.
    It is a `SourceBlockedError` (so "blocked" handling still applies) with no HTTP status, and
    the retry layer never retries it because it has no 429 status.
    """

    def __init__(
        self,
        source: Source,
        message: str,
        retry_at: datetime,
        retry_after_seconds: float,
        probe_in_flight: bool = False,
    ) -> None:
        if retry_at.tzinfo is None or retry_at.utcoffset() is None:
            raise ValueError("retry_at must be timezone-aware (UTC)")
        super().__init__(source, message, status=None, retry_after_seconds=retry_after_seconds)
        # Passing every value keeps the error picklable and copyable.
        self.args = (source, message, retry_at, retry_after_seconds, probe_in_flight)
        self.retry_at = retry_at
        self.probe_in_flight = probe_in_flight


class SourceUnavailableError(SourceError):
    """The source could not be reached or answered with a server error (connect, DNS, TLS, 5xx).

    `retryable` tells the caller whether trying again later can help. `status` is the HTTP status
    when the source answered, None when there was no answer.
    """

    def __init__(
        self,
        source: Source,
        message: str,
        retryable: bool = True,
        status: int | None = None,
    ) -> None:
        super().__init__(source, message)
        # Passing every value keeps the error picklable and copyable.
        self.args = (source, message, retryable, status)
        self.retryable = retryable
        self.status = status


class SourceHttpStatusError(SourceError):
    """The source answered with an HTTP status that is not a success and not a block.

    Examples: 404, another 4xx, a redirect that was not followed or not allowed. `status` is the
    HTTP status code.
    """

    def __init__(self, source: Source, message: str, status: int) -> None:
        super().__init__(source, message)
        # Passing every value keeps the error picklable and copyable.
        self.args = (source, message, status)
        self.status = status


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
