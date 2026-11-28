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
