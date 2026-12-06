"""A recording fake connection for the batch repository tests (A08b part 1). Under tests/.

It follows the repository's own interface (`conn.cursor(row_factory=...)` as an async context
manager, `cursor.execute(query, params)`, `fetchall()`), records every statement with its
parameters, and answers each statement with the next list of MADE UP rows that the test queued.
It may be told to raise on `execute`. It knows no SQL and proves nothing about PostgreSQL.
"""

import re
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Self, cast

from fanfeed.db.repositories import Connection


@dataclass(frozen=True)
class RecordedCall:
    query: str
    params: object


class _Cursor:
    def __init__(self, owner: "RecordingConnection") -> None:
        self._owner = owner
        self._rows: list[dict[str, Any]] = []

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None

    async def execute(self, query: str, params: object = None) -> None:
        self._rows = self._owner.run(query, params)

    async def fetchall(self) -> list[dict[str, Any]]:
        return list(self._rows)


class RecordingConnection:
    def __init__(self, *answers: list[dict[str, Any]]) -> None:
        self.calls: list[RecordedCall] = []
        self.answers = list(answers)
        self.fail_with: BaseException | None = None

    def cursor(self, *, row_factory: object = None) -> _Cursor:
        return _Cursor(self)

    def run(self, query: str, params: object) -> list[dict[str, Any]]:
        self.calls.append(RecordedCall(query, params))
        if self.fail_with is not None:
            raise self.fail_with
        assert isinstance(params, tuple | dict), "parameters must be bound"
        placeholders = query.count("%s") + len(re.findall(r"%\(\w+\)s", query))
        assert placeholders == len(params), "placeholders != parameters"
        return self.answers.pop(0) if self.answers else []


def as_connection(fake: RecordingConnection) -> Connection:
    return cast(Connection, fake)
