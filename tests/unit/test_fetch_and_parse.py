"""`parse_response`, `fetch_and_parse` and the capability protocols (A06b-1).
Fake fetchers and a made-up parser only. All data is MADE UP; nothing touches the network."""

import json
from datetime import UTC, datetime
from functools import partial

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import (
    SourceBlockedError,
    SourceCoolDownError,
    SourceEmptyResultError,
    SourceFormatError,
    SourceHttpStatusError,
    SourceTimeoutError,
)
from fanfeed.sources.capabilities import (
    FixturesProvider,
    LineupsProvider,
    LiveStateProvider,
    MatchDetailProvider,
    RatingsProvider,
    SourceAdapter,
)
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.fetch_and_parse import fetch_and_parse, parse_response
from fanfeed.sources.parsing import (
    Capability,
    ParseResult,
    answer_is_empty,
    body_sha256,
    build_result,
    empty_result,
)
from fanfeed.sources.records import LiveStateRecord, SourceMatchRef

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
SOURCE = Source.FLASHSCORE
REQUEST = FetchRequest(source=SOURCE, url="https://example.invalid/live", expect="json")


def make_raw(body: bytes, status: int = 200, source: Source = SOURCE) -> RawResponse:
    return RawResponse(
        source=source, url="https://example.invalid/live", status=status, headers={}, body=body,
        fetched_at=NOW, elapsed_ms=3,
    )  # fmt: skip


def parse_live(raw: RawResponse) -> ParseResult[LiveStateRecord]:
    """A MADE-UP parser: body is JSON {"matches": [{"id": "1", "minute": 12}, ...]}."""
    if answer_is_empty(raw, Capability.LIVE_STATE):
        return empty_result(raw)
    data = json.loads(raw.body)
    return build_result(
        raw,
        (
            LiveStateRecord(
                source=raw.source,
                fetched_at=raw.fetched_at,
                match_id=item["id"],
                status=MatchStatus.LIVE,
                minute=item["minute"],
            )
            for item in data["matches"]
        ),
    )


class FakeFetcher:
    def __init__(self, answer: RawResponse | Exception) -> None:
        self.answer = answer
        self.requests: list[FetchRequest] = []
        self.closed = False

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.requests.append(request)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    async def aclose(self) -> None:
        self.closed = True


GOOD = json.dumps({"matches": [{"id": "1", "minute": 12}, {"id": "2", "minute": 40}]}).encode()


def test_parse_response_returns_the_records_and_the_body_hash() -> None:
    result = parse_response(make_raw(GOOD), parse_live)
    assert [r.match_id for r in result.records] == ["1", "2"]
    assert result.body_sha256 == body_sha256(GOOD)
    assert result.fetched_at == NOW
    assert result.source is SOURCE


def test_parsing_twice_gives_the_same_result() -> None:
    assert parse_response(make_raw(GOOD), parse_live) == parse_response(make_raw(GOOD), parse_live)


@pytest.mark.parametrize("status", [200, 204])
def test_an_empty_body_or_a_204_is_an_empty_result_for_live_state(status: int) -> None:
    result = parse_response(make_raw(b"", status), parse_live)
    assert result.is_empty
    assert result.body_sha256 == body_sha256(b"")


def test_a_well_formed_empty_list_is_an_empty_result() -> None:
    assert parse_response(make_raw(b'{"matches": []}'), parse_live).is_empty


def test_an_empty_answer_where_it_is_not_valid_is_a_typed_error() -> None:
    def parse_fixtures(raw: RawResponse) -> ParseResult[LiveStateRecord]:
        if answer_is_empty(raw, Capability.FIXTURES):
            return empty_result(raw)
        raise AssertionError("not reached")

    for status in (200, 204):
        with pytest.raises(SourceEmptyResultError):
            parse_response(make_raw(b"", status), parse_fixtures)


@pytest.mark.parametrize(
    ("body", "kind"),
    [
        (b"<html>not json</html>", "JSONDecodeError at line 1 column 1"),
        (b'{"other": []}', "KeyError"),
        (b'{"matches": [null]}', "TypeError"),
        (b'{"matches": 5}', "TypeError"),
        (b"{\xc3(}", "UnicodeDecodeError"),
    ],
)
def test_a_changed_format_becomes_a_source_format_error(body: bytes, kind: str) -> None:
    with pytest.raises(SourceFormatError) as caught:
        parse_response(make_raw(body), parse_live)
    assert caught.value.source is SOURCE
    assert kind in str(caught.value)
    assert caught.value.__cause__ is None


def test_a_record_that_fails_validation_names_fields_but_never_values() -> None:
    secret = "SECRET-BODY-TEXT"
    body = json.dumps({"matches": [{"id": secret, "minute": "not-a-number-xyz"}]}).encode()
    with pytest.raises(SourceFormatError) as caught:
        parse_response(make_raw(body), parse_live)
    text = str(caught.value)
    assert "ValidationError" in text
    assert "minute" in text
    assert secret not in text
    assert "not-a-number-xyz" not in text
    assert len(caught.value.message) < 300


def test_many_validation_errors_are_counted_and_the_message_stays_short() -> None:
    def parse_bad(raw: RawResponse) -> ParseResult[LiveStateRecord]:
        LiveStateRecord.model_validate({"x1": 1, "x2": 2, "x3": 3, "x4": 4, "x5": 5})
        raise AssertionError("not reached")

    with pytest.raises(SourceFormatError) as caught:
        parse_response(make_raw(b"{}"), parse_bad)
    assert "more" in str(caught.value)
    assert len(caught.value.message) < 400


def test_an_error_the_parser_raises_itself_passes_through_unchanged() -> None:
    mine = SourceFormatError(SOURCE, "my own message")

    def parse_fail(raw: RawResponse) -> ParseResult[LiveStateRecord]:
        raise mine

    with pytest.raises(SourceFormatError) as caught:
        parse_response(make_raw(b"{}"), parse_fail)
    assert caught.value is mine


def test_a_real_bug_is_not_hidden() -> None:
    def parse_bug(raw: RawResponse) -> ParseResult[LiveStateRecord]:
        raise RuntimeError("bug")

    with pytest.raises(RuntimeError):
        parse_response(make_raw(b"{}"), parse_bug)


@pytest.mark.parametrize("status", [301, 304, 404, 500])
def test_a_parser_is_never_given_a_non_success_answer(status: int) -> None:
    called: list[int] = []

    def parse_never(raw: RawResponse) -> ParseResult[LiveStateRecord]:
        called.append(1)
        return empty_result(raw)

    with pytest.raises(SourceHttpStatusError) as caught:
        parse_response(make_raw(b"x", status), parse_never)
    assert caught.value.status == status
    assert called == []


def test_a_result_that_does_not_belong_to_the_response_is_a_bug() -> None:
    other = make_raw(b"other body")

    def parse_wrong(raw: RawResponse) -> ParseResult[LiveStateRecord]:
        return empty_result(other)

    with pytest.raises(ValueError, match="does not belong"):
        parse_response(make_raw(GOOD), parse_wrong)

    def parse_other_source(raw: RawResponse) -> ParseResult[LiveStateRecord]:
        return empty_result(make_raw(raw.body, source=Source.RUBISCORE))

    with pytest.raises(ValueError, match="does not belong"):
        parse_response(make_raw(GOOD), parse_other_source)


# ---- fetch_and_parse ---------------------------------------------------------------------------


async def test_fetch_and_parse_success() -> None:
    fetcher = FakeFetcher(make_raw(GOOD))
    result = await fetch_and_parse(fetcher, REQUEST, parse_live)
    assert [r.minute for r in result.records] == [12, 40]
    assert fetcher.requests == [REQUEST]


async def test_fetch_and_parse_empty_204() -> None:
    result = await fetch_and_parse(FakeFetcher(make_raw(b"", 204)), REQUEST, parse_live)
    assert result.is_empty


@pytest.mark.parametrize(
    "error",
    [
        SourceTimeoutError(SOURCE, "made-up timeout"),
        SourceBlockedError(SOURCE, "made-up block", status=403),
        SourceCoolDownError(SOURCE, "made-up cool-down", NOW, 30.0),
        SourceHttpStatusError(SOURCE, "made-up 404", 404),
    ],
)
async def test_a_fetch_error_passes_through_typed_and_the_parser_is_not_called(
    error: Exception,
) -> None:
    called: list[int] = []

    def parse_spy(raw: RawResponse) -> ParseResult[LiveStateRecord]:
        called.append(1)
        return empty_result(raw)

    with pytest.raises(type(error)) as caught:
        await fetch_and_parse(FakeFetcher(error), REQUEST, parse_spy)
    assert caught.value is error
    assert called == []


async def test_a_parse_error_is_typed() -> None:
    with pytest.raises(SourceFormatError) as caught:
        await fetch_and_parse(FakeFetcher(make_raw(b"<html>")), REQUEST, parse_live)
    assert caught.value.source is SOURCE


async def test_an_answer_for_another_source_is_refused() -> None:
    fetcher = FakeFetcher(make_raw(GOOD, source=Source.RUBISCORE))
    with pytest.raises(ValueError, match="another source"):
        await fetch_and_parse(fetcher, REQUEST, parse_live)


async def test_a_parser_can_be_bound_to_a_match_with_partial() -> None:
    ref = SourceMatchRef(source=SOURCE, match_id="77")

    def parse_for(raw: RawResponse, match: SourceMatchRef) -> ParseResult[LiveStateRecord]:
        return build_result(
            raw,
            [LiveStateRecord(source=raw.source, fetched_at=raw.fetched_at,
                             match_id=match.match_id, status=MatchStatus.LIVE)],
        )  # fmt: skip

    result = await fetch_and_parse(
        FakeFetcher(make_raw(b"{}")), REQUEST, partial(parse_for, match=ref)
    )
    assert result.records[0].match_ref == ref


# ---- capabilities ------------------------------------------------------------------------------


class OnlyFixtures:
    """A made-up adapter that provides fixtures only."""

    source = SOURCE

    async def fetch_fixtures(self) -> ParseResult[LiveStateRecord]:  # wrong record on purpose
        return empty_result(make_raw(b""))


class LiveAndEvents:
    def __init__(self, fetcher: FakeFetcher) -> None:
        self._fetcher = fetcher

    @property
    def source(self) -> Source:
        return SOURCE

    async def fetch_live_state(self) -> ParseResult[LiveStateRecord]:
        return await fetch_and_parse(self._fetcher, REQUEST, parse_live)


def test_an_adapter_is_only_what_it_implements() -> None:
    only = OnlyFixtures()
    assert isinstance(only, SourceAdapter)
    assert isinstance(only, FixturesProvider)
    for protocol in (LiveStateProvider, MatchDetailProvider, LineupsProvider, RatingsProvider):
        assert not isinstance(only, protocol)
    live_adapter = LiveAndEvents(FakeFetcher(make_raw(GOOD)))
    assert isinstance(live_adapter, LiveStateProvider)
    assert not isinstance(live_adapter, FixturesProvider)


async def test_an_adapter_method_uses_fetch_and_parse() -> None:
    adapter = LiveAndEvents(FakeFetcher(make_raw(GOOD)))
    result = await adapter.fetch_live_state()
    assert len(result.records) == 2
