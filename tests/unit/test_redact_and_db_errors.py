"""Secret redaction and the translation of driver errors into typed errors.

The URL and the password are MADE UP for a test.
"""

import pickle

import psycopg
import psycopg.errors
import pytest
from psycopg_pool import PoolClosed, PoolTimeout

from fanfeed.db.errors import translate_error, translating_errors
from fanfeed.domain.errors import (
    DatabaseConstraintError,
    DatabaseError,
    DatabaseQueryError,
    DatabaseTimeoutError,
    DatabaseUnavailableError,
    FanFeedError,
)
from fanfeed.shared.redact import redact, secret_parts

PASSWORD = "pw-made-up-1234"
URL = f"postgresql://postgres.proj:{PASSWORD}@aws-0-made-up.pooler.example.invalid:5432/postgres"


def test_secret_parts_cover_url_user_password_and_host() -> None:
    parts = secret_parts(URL)
    assert URL in parts
    assert PASSWORD in parts
    assert "postgres.proj" in parts
    assert "aws-0-made-up.pooler.example.invalid" in parts


def test_secret_parts_of_garbage_does_not_raise() -> None:
    assert secret_parts("not a url") == ["not a url"]


def test_redact_removes_secrets_and_any_url() -> None:
    text = f"failed for {URL} with {PASSWORD} on other://x:y@z/w"
    cleaned = redact(text, secret_parts(URL))
    assert PASSWORD not in cleaned
    assert "postgres.proj" not in cleaned
    assert "://" not in cleaned


def test_redact_percent_encoded_password() -> None:
    url = "postgresql://u123:p%40ss-made-up@host.example.invalid/db"
    assert "p@ss-made-up" not in redact("bad password p@ss-made-up", secret_parts(url))


def test_errors_are_fanfeed_errors_with_message_and_str() -> None:
    error = DatabaseConstraintError("rejected", sqlstate="23505", constraint="matches_natural_key")
    assert isinstance(error, DatabaseError)
    assert isinstance(error, FanFeedError)
    assert str(error) == "rejected"
    assert error.sqlstate == "23505"
    assert error.constraint == "matches_natural_key"


def test_empty_message_is_rejected() -> None:
    with pytest.raises(ValueError, match="non-empty"):
        DatabaseError("  ")


def test_errors_survive_pickle() -> None:
    copy = pickle.loads(pickle.dumps(DatabaseTimeoutError("slow", sqlstate="57014")))
    assert isinstance(copy, DatabaseTimeoutError)
    assert str(copy) == "slow"
    assert copy.sqlstate == "57014"


def test_operational_error_becomes_unavailable_and_is_redacted() -> None:
    raw = psycopg.OperationalError(
        f'connection failed: could not connect to "{URL}": password {PASSWORD} rejected'
    )
    error = translate_error(raw, secret_parts(URL))
    assert isinstance(error, DatabaseUnavailableError)
    assert PASSWORD not in str(error)
    assert "postgres.proj" not in str(error)
    assert "pooler.example.invalid" not in str(error)


def test_long_driver_text_is_cut() -> None:
    error = translate_error(psycopg.OperationalError("x" * 5000))
    assert len(str(error)) < 400


def test_integrity_errors_become_constraint_errors_without_driver_text() -> None:
    raw = psycopg.errors.UniqueViolation("Key (alias)=(Made Up FC) already exists")
    error = translate_error(raw)
    assert isinstance(error, DatabaseConstraintError)
    assert "Made Up FC" not in str(error)
    assert "unique" in str(error)


@pytest.mark.parametrize(
    "raw",
    [
        psycopg.errors.ForeignKeyViolation("x"),
        psycopg.errors.CheckViolation("x"),
        psycopg.errors.NotNullViolation("x"),
    ],
)
def test_other_constraint_kinds(raw: psycopg.Error) -> None:
    assert isinstance(translate_error(raw), DatabaseConstraintError)


def test_query_canceled_becomes_timeout() -> None:
    assert isinstance(translate_error(psycopg.errors.QueryCanceled("x")), DatabaseTimeoutError)


def test_asyncio_timeout_becomes_timeout() -> None:
    assert isinstance(translate_error(TimeoutError()), DatabaseTimeoutError)


def test_pool_errors_become_unavailable() -> None:
    assert isinstance(translate_error(PoolTimeout("x")), DatabaseUnavailableError)
    assert isinstance(translate_error(PoolClosed("x")), DatabaseUnavailableError)


def test_other_driver_error_becomes_query_error_without_driver_text() -> None:
    error = translate_error(psycopg.errors.UndefinedTable('relation "secret_name" missing'))
    assert isinstance(error, DatabaseQueryError)
    assert "secret_name" not in str(error)


def test_unknown_exception_becomes_query_error() -> None:
    assert isinstance(translate_error(RuntimeError("boom")), DatabaseQueryError)


def test_translating_errors_converts_and_does_not_chain() -> None:
    with pytest.raises(DatabaseUnavailableError) as info, translating_errors(secret_parts(URL)):
        raise psycopg.OperationalError(f"cannot connect to {URL}")
    assert PASSWORD not in str(info.value)
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__ is True


def test_translating_errors_lets_our_own_errors_through_and_other_errors_too() -> None:
    own = DatabaseConstraintError("mine")
    with pytest.raises(DatabaseConstraintError) as info, translating_errors():
        raise own
    assert info.value is own
    with pytest.raises(KeyError), translating_errors():
        raise KeyError("not a database problem")
