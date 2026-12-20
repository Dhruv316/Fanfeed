"""A fixed word for a source error (A12a, moved here in A14d step 3 so two modules can share it).

The word never holds text of the error. The words are the ones of `/health`: `cooldown`,
`blocked`, `timeout`, `changed_format`, `empty`, `other`. A cool-down error is a kind of blocked
error (A06a), so it is tested first. Only the existing typed errors are used.
"""

from typing import Final

from fanfeed.domain.errors import (
    SourceBlockedError,
    SourceCoolDownError,
    SourceEmptyResultError,
    SourceFormatError,
    SourceTimeoutError,
)

ERROR_CODES: Final = ("blocked", "timeout", "changed_format", "empty", "cooldown", "other")
# After one of these the source will not answer again in the same run (D12: never bypass).
STOPPING_CODES: Final = frozenset({"blocked", "cooldown"})


def error_code(error: BaseException) -> str:
    """A fixed word for an error. It never holds text of the error."""
    if isinstance(error, SourceCoolDownError):
        return "cooldown"
    if isinstance(error, SourceBlockedError):
        return "blocked"
    if isinstance(error, SourceTimeoutError):
        return "timeout"
    if isinstance(error, SourceFormatError):
        return "changed_format"
    if isinstance(error, SourceEmptyResultError):
        return "empty"
    return "other"
