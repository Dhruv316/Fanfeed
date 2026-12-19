"""A recording fake connection that also records its transaction (A14c step 2). Under tests/.

It is the `RecordingConnection` of A08b plus `transaction()`: an async context manager that notes
"begin", then "commit" when the block ends normally and "rollback" when an error leaves it. It
knows no SQL and proves nothing about PostgreSQL: it only shows what the repository asked.
"""

from types import TracebackType
from typing import Any, Self

from tests.fakes.recording_connection import RecordingConnection


class _Transaction:
    def __init__(self, owner: "TransactionConnection") -> None:
        self._owner = owner

    async def __aenter__(self) -> Self:
        self._owner.transaction_log.append("begin")
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._owner.transaction_log.append("commit" if exc is None else "rollback")


class TransactionConnection(RecordingConnection):
    """Records `begin`, `commit` and `rollback` in `transaction_log`."""

    def __init__(self, *answers: list[dict[str, Any]]) -> None:
        super().__init__(*answers)
        self.transaction_log: list[str] = []

    def transaction(self) -> _Transaction:
        return _Transaction(self)
