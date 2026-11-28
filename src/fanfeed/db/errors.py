"""Turn psycopg and pool errors into the typed database errors of the domain layer.

Rules: the message is built from the error class, the SQLSTATE code and the constraint name.
Connection failures also carry a short, redacted piece of the driver's text (it helps to tell
"wrong password" from "host not found"). Query failures never carry driver text, because it can
repeat row values. A secret (the connection URL, user, password, host) never gets through.
"""

from collections.abc import Iterable, Iterator
from contextlib import contextmanager

import psycopg
from psycopg_pool import PoolClosed, PoolTimeout, TooManyRequests

from fanfeed.domain.errors import (
    DatabaseConstraintError,
    DatabaseError,
    DatabaseQueryError,
    DatabaseTimeoutError,
    DatabaseUnavailableError,
    FanFeedError,
)
from fanfeed.shared.redact import redact

MAX_DETAIL_LENGTH = 200


def _constraint_reason(exc: psycopg.IntegrityError) -> str:
    """A fixed sentence for the kind of constraint. Never the driver's text (it shows values)."""
    if isinstance(exc, psycopg.errors.UniqueViolation):
        return "a row with the same unique key already exists"
    if isinstance(exc, psycopg.errors.ForeignKeyViolation):
        return "a referenced row does not exist"
    if isinstance(exc, psycopg.errors.CheckViolation):
        return "a value breaks a check rule"
    if isinstance(exc, psycopg.errors.NotNullViolation):
        return "a required value is missing"
    return "a constraint was violated"


def _first_line(text: str) -> str:
    lines = text.strip().splitlines()
    return lines[0].strip() if lines else ""


def _detail(exc: BaseException, secrets: Iterable[str]) -> str:
    text = redact(_first_line(str(exc)), secrets)
    return text[:MAX_DETAIL_LENGTH]


def translate_error(exc: BaseException, secrets: Iterable[str] = ()) -> DatabaseError:
    """Map one low-level exception to a typed `DatabaseError` (never returns a secret)."""
    if isinstance(exc, DatabaseError):
        return exc
    if isinstance(exc, PoolTimeout | TooManyRequests):
        return DatabaseUnavailableError("no database connection became available in time")
    if isinstance(exc, PoolClosed):
        return DatabaseUnavailableError("the database connection pool is closed")
    if isinstance(exc, TimeoutError):
        return DatabaseTimeoutError("the database call took too long")
    if isinstance(exc, psycopg.Error):
        sqlstate = exc.sqlstate
        if isinstance(exc, psycopg.errors.QueryCanceled):
            return DatabaseTimeoutError("the database call took too long", sqlstate=sqlstate)
        if isinstance(exc, psycopg.IntegrityError):
            constraint = exc.diag.constraint_name
            reason = _constraint_reason(exc)
            name = f" ({constraint})" if constraint else ""
            return DatabaseConstraintError(
                f"the database rejected the data: {reason}{name}",
                sqlstate=sqlstate,
                constraint=constraint,
            )
        if isinstance(exc, psycopg.OperationalError):
            return DatabaseUnavailableError(
                f"could not use the database connection ({type(exc).__name__}): "
                f"{_detail(exc, secrets)}",
                sqlstate=sqlstate,
            )
        code = f" (SQLSTATE {sqlstate})" if sqlstate else ""
        return DatabaseQueryError(f"database call failed: {type(exc).__name__}{code}", sqlstate)
    return DatabaseQueryError(f"unexpected database failure: {type(exc).__name__}")


@contextmanager
def translating_errors(secrets: Iterable[str] = ()) -> Iterator[None]:
    """Inside this block, driver and timeout errors leave as typed `DatabaseError`s.

    Our own `FanFeedError`s pass through unchanged. The original exception is not chained
    (`from None`), so a traceback cannot show driver text that holds a secret.
    """
    secret_list = list(secrets)
    try:
        yield
    except FanFeedError:
        raise
    except (psycopg.Error, PoolTimeout, PoolClosed, TooManyRequests, TimeoutError) as exc:
        raise translate_error(exc, secret_list) from None
