"""ParseResult and the parser contract helpers (A06b-1). All data is MADE UP."""

import hashlib
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import SourceEmptyResultError, SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import (
    EMPTY_ANSWER_VALID,
    MAX_DESCRIPTION_CHARS,
    Capability,
    ParseResult,
    answer_is_empty,
    body_sha256,
    build_result,
    changed_format,
    empty_result,
    is_empty_answer,
    safe_description,
)
from fanfeed.sources.records import LiveStateRecord

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


def raw(body: bytes = b"{}", status: int = 200, source: Source = Source.FLASHSCORE) -> RawResponse:
    return RawResponse(
        source=source, url="https://example.invalid/x", status=status, headers={}, body=body,
        fetched_at=NOW, elapsed_ms=5,
    )  # fmt: skip


def record(source: Source = Source.FLASHSCORE, fetched_at: datetime = NOW) -> LiveStateRecord:
    return LiveStateRecord(
        source=source, fetched_at=fetched_at, match_id="1", status=MatchStatus.LIVE
    )


def test_the_body_hash_is_sha256_hex_and_follows_the_bytes() -> None:
    assert body_sha256(b"abc") == hashlib.sha256(b"abc").hexdigest()
    assert body_sha256(b"abc") == body_sha256(b"abc")
    assert body_sha256(b"abc") != body_sha256(b"abd")
    assert len(body_sha256(b"")) == 64


def test_build_result_carries_source_time_hash_and_records() -> None:
    result = build_result(raw(b"payload"), [record(), record()])
    assert result.source is Source.FLASHSCORE
    assert result.fetched_at == NOW
    assert result.body_sha256 == body_sha256(b"payload")
    assert len(result.records) == 2
    assert isinstance(result.records, tuple)
    assert not result.is_empty


def test_the_same_body_gives_the_same_result_hash() -> None:
    assert build_result(raw(b"x"), [record()]).body_sha256 == (
        build_result(raw(b"x"), [record()]).body_sha256
    )


def test_an_empty_result_and_it_is_immutable() -> None:
    result: ParseResult[LiveStateRecord] = empty_result(raw(b""))
    assert result.is_empty
    assert result.body_sha256 == body_sha256(b"")
    with pytest.raises(FrozenInstanceError):
        result.source = Source.RUBISCORE  # type: ignore[misc]


def test_a_result_checks_itself() -> None:
    good = body_sha256(b"")
    with pytest.raises(ValueError, match="timezone"):
        ParseResult(Source.FLASHSCORE, datetime(2026, 1, 1), good, ())
    for bad_hash in ("", "abc", good.upper(), "g" * 64):
        with pytest.raises(ValueError, match="64"):
            ParseResult(Source.FLASHSCORE, NOW, bad_hash, ())
    with pytest.raises(TypeError):
        ParseResult(Source.FLASHSCORE, NOW, good, [record()])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="source"):
        ParseResult(Source.FLASHSCORE, NOW, good, (record(Source.RUBISCORE),))
    with pytest.raises(ValueError, match="fetched_at"):
        ParseResult(
            Source.FLASHSCORE, NOW, good, (record(fetched_at=datetime(2026, 1, 1, tzinfo=UTC)),)
        )  # noqa: E501


@pytest.mark.parametrize(
    ("response", "empty"),
    [
        (raw(b"", 200), True),
        (raw(b"", 204), True),
        (raw(b"data", 204), True),
        (raw(b" \r\n\t ", 200), True),
        (raw(b"[]", 200), False),
        (raw(b"{}", 200), False),
        (raw(b"x", 200), False),
    ],
)
def test_what_counts_as_an_empty_answer(response: RawResponse, empty: bool) -> None:
    assert is_empty_answer(response) is empty


def test_the_empty_table_covers_every_capability() -> None:
    assert set(EMPTY_ANSWER_VALID) == set(Capability)
    assert EMPTY_ANSWER_VALID[Capability.FIXTURES] is False
    assert all(v for k, v in EMPTY_ANSWER_VALID.items() if k is not Capability.FIXTURES)


@pytest.mark.parametrize("status", [200, 204])
@pytest.mark.parametrize("body", [b"", b"  "])
def test_an_empty_answer_is_a_valid_empty_result_where_the_contract_says_so(
    status: int, body: bytes
) -> None:
    for capability in Capability:
        if capability is not Capability.FIXTURES:
            assert answer_is_empty(raw(body, status), capability) is True


@pytest.mark.parametrize("status", [200, 204])
def test_an_empty_answer_for_fixtures_is_a_typed_error(status: int) -> None:
    with pytest.raises(SourceEmptyResultError) as caught:
        answer_is_empty(raw(b"", status), Capability.FIXTURES)
    assert caught.value.source is Source.FLASHSCORE
    assert "fixtures" in str(caught.value)


def test_an_answer_with_data_is_never_empty() -> None:
    for capability in Capability:
        assert answer_is_empty(raw(b"[]"), capability) is False


def test_changed_format_names_the_source_and_keeps_the_text_short_and_on_one_line() -> None:
    error = changed_format(Source.RUBISCORE, "no 'events' list\nfound\x00 here")
    assert isinstance(error, SourceFormatError)
    assert error.source is Source.RUBISCORE
    assert "\n" not in str(error)
    assert "\x00" not in str(error)
    assert "no 'events' list found here" in str(error)


def test_a_long_description_is_cut_and_an_empty_one_gets_a_default() -> None:
    assert len(safe_description("x" * 5000)) == MAX_DESCRIPTION_CHARS
    assert safe_description("x" * 5000).endswith("...")
    assert "not understood" in str(changed_format(Source.FLASHSCORE, "  \n "))
