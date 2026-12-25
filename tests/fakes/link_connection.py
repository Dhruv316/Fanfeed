"""A fake connection for the link storage tests (A18a step 3). Under tests/. All data is MADE UP.

The statements of `fanfeed.db.match_links` use one named parameter in several places, so the
`RecordingConnection` of A08b (which counts placeholders) does not fit. This one checks that the
named parameters of the text are exactly the ones bound, records every statement and every
transaction, and answers each statement with `answer(query, params)`. It proves nothing about
PostgreSQL.
"""

import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any, cast

from fanfeed.db.repositories import Connection
from tests.fakes.recording_connection import RecordedCall

Answer = Callable[[str, dict[str, Any]], list[dict[str, Any]]]


class _Cursor:
    def __init__(self, owner: "LinkConnection") -> None:
        self._owner = owner
        self._rows: list[dict[str, Any]] = []

    async def execute(self, query: str, params: object = None) -> None:
        self._owner.calls.append(RecordedCall(query, params))
        names = set(re.findall(r"%\((\w+)\)s", query))
        bound = params if isinstance(params, dict) else {}
        assert set(bound) == names, "the bound parameters are not the ones of the text"
        self._rows = self._owner.answer(query, bound)

    async def fetchall(self) -> list[dict[str, Any]]:
        return self._rows


class LinkConnection:
    def __init__(self, answer: Answer | None = None) -> None:
        self.answer: Answer = answer if answer is not None else lambda query, params: []
        self.calls: list[RecordedCall] = []
        self.transaction_log: list[str] = []

    @asynccontextmanager
    async def cursor(self, *, row_factory: object = None) -> AsyncIterator[_Cursor]:
        yield _Cursor(self)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        self.transaction_log.append("begin")
        try:
            yield
        except BaseException:
            self.transaction_log.append("rollback")
            raise
        self.transaction_log.append("commit")


def as_link_connection(fake: LinkConnection) -> Connection:
    return cast(Connection, fake)
