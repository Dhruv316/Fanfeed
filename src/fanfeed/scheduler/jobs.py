"""Job handlers (A09a): the input, the result and the registry of handlers by job kind.

A handler is an async callable. It gets a `JobContext` and returns a `JobResult`. The result
holds an outcome and a SAFE summary: counts and short identifiers only, never a body, a header
or a secret. A handler may raise; the runner catches everything and the loop goes on.

A job kind with NO registered handler is ignored by the runner (it is never planned, so it does
not use up its schedule). Today only `fixtures_refresh` has a handler.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import FanFeedError
from fanfeed.scheduler.due_jobs import JobKey, JobKind

MAX_SUMMARY_ITEMS = 40
MAX_SUMMARY_TEXT = 120
_SUMMARY_KEY = re.compile(r"[A-Za-z0-9_.:\-]{1,64}")


class JobRegistryError(FanFeedError):
    """A wrong use of the handler registry (a setup mistake)."""


class JobOutcome(StrEnum):
    """How one run of a job ended, as the handler says it."""

    OK = "ok"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass(frozen=True, slots=True)
class JobContext:
    """What a handler is told about the run. `now` is the runner's clock (aware, UTC)."""

    key: JobKey
    kind: JobKind
    match_id: str | None
    source: Source
    now: datetime

    @classmethod
    def from_key(cls, key: JobKey, now: datetime) -> "JobContext":
        """Build the context of a planned key (the planner uses "" for no match)."""
        return cls(
            key=key,
            kind=JobKind(key.kind),
            match_id=key.match_id or None,
            source=Source(key.source),
            now=now,
        )


@dataclass(frozen=True, slots=True)
class JobResult:
    """The result of one run.

    `summary` holds counts (int) and short identifiers (str). `errors` holds short, already
    redacted error lines (for a failed result). The checks below keep the data small and plain.
    """

    outcome: JobOutcome
    summary: Mapping[str, int | str] = field(default_factory=dict)
    errors: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if len(self.summary) > MAX_SUMMARY_ITEMS:
            raise ValueError("a job summary has too many items")
        for name, value in self.summary.items():
            if _SUMMARY_KEY.fullmatch(name) is None:
                raise ValueError("a job summary key must be a short plain identifier")
            if isinstance(value, str) and len(value) > MAX_SUMMARY_TEXT:
                raise ValueError("a job summary text is too long")


class JobHandler(Protocol):
    """An async handler: one run of one job."""

    async def __call__(self, context: JobContext) -> JobResult: ...


class HandlerRegistry:
    """Job kind to handler. A kind has at most one handler."""

    def __init__(self) -> None:
        self._handlers: dict[JobKind, JobHandler] = {}

    def register(self, kind: JobKind, handler: JobHandler) -> None:
        if kind in self._handlers:
            raise JobRegistryError(f"a handler is already registered for {kind.value}")
        self._handlers[kind] = handler

    def get(self, kind: JobKind) -> JobHandler | None:
        return self._handlers.get(kind)

    def kinds(self) -> frozenset[JobKind]:
        """The kinds that have a handler: the only kinds the runner plans."""
        return frozenset(self._handlers)
