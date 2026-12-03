"""Flashscore `parse_fixtures`, A07b part 1: duplicates, skipped entries, zero fixtures, empty
answers and content type. Offline.

Real samples (tests/fixtures/flashscore, read only) are used where a test says so; each such test
skips with a reason when the sample is absent. Mutated copies exist ONLY in memory: a real file is
never written. Everything marked MADE UP is invented test data and proves nothing about the site.
"""

import asyncio
import hashlib
import re
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceEmptyResultError, SourceFormatError
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.fetch_and_parse import parse_response
from fanfeed.sources.flashscore.config import (
    LA_LIGA_KEY,
    PREMIER_LEAGUE_KEY,
    build_fixtures_url,
)
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

SAMPLES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "flashscore"
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
LEAGUES = list(PAGES)
# Entry count of each `fixtures` feed: `str.count("~AA÷")` on the text between the backticks that
# follow `cjs.initialFeeds['fixtures']` (the same independent count as A07a part 4).
ENTRY_COUNT = {PREMIER_LEAGUE_KEY: 110, LA_LIGA_KEY: 120}
# MADE UP. Since A07b part 2 a kickoff more than a year from fetched_at gets a warning, so the
# fetch time used with the made-up pages and real samples must be near the 2026/27 kickoffs.
FETCHED_AT = datetime(2026, 12, 1, 8, 0, 0, tzinfo=UTC)
# MADE UP: the fetch time used when the "before this build" digests below were taken.
DIGEST_FETCHED_AT = datetime(2031, 5, 6, 7, 8, 9, tzinfo=UTC)
MARKER = b"cjs.initialFeeds['fixtures']"

# "Before this build" evidence: SHA-256 of the records' JSON (one per line, page order) that the
# UNCHANGED build_17_4 `parse_fixtures` gave for each real page, with `fetched_at` =
# DIGEST_FETCHED_AT
# and league as keyed here. Taken by running the build_17_4 code before any change in A07b.
BEFORE_RECORDS_SHA256 = {
    PREMIER_LEAGUE_KEY: "c6123a4aa37aa924f8df990eba9b3b843d96614d3c5599f526e6bc7acfe2cbb0",
    LA_LIGA_KEY: "a1cd461d5d146e813d1472f0df582126b0a4c91ab86bcc0450b35cda5757129f",
}


def _raw(
    body: bytes,
    status: int = 200,
    headers: dict[str, str] | None = None,
    fetched_at: datetime = FETCHED_AT,
) -> RawResponse:
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://example.invalid/fixtures/",
        status=status,
        headers={} if headers is None else headers,
        body=body,
        fetched_at=fetched_at,
        elapsed_ms=1,
    )


def _sample_body(league_key: str) -> bytes:
    path = SAMPLES / PAGES[league_key]
    if not path.is_file():
        pytest.skip(f"real sample {path.name} is not in tests/fixtures/flashscore")
    return path.read_bytes()


def _feed_span(body: bytes) -> tuple[int, int]:
    """Where the text of the `fixtures` feed sits in the body: between the backticks."""
    start = body.index(b"`", body.index(MARKER)) + 1
    return start, body.index(b"`", start)


def _feed_records(body: bytes) -> list[str]:
    start, end = _feed_span(body)
    return body[start:end].decode("utf-8").split("~")


def _with_records(body: bytes, records: list[str]) -> bytes:
    """A COPY of the body with the feed rebuilt from `records` (the original is untouched)."""
    start, end = _feed_span(body)
    return body[:start] + "~".join(records).encode("utf-8") + body[end:]


def _entry_indexes(records: list[str]) -> list[int]:
    """Indexes in `records` of the match records: entry position p sits at indexes[p]."""
    return [index for index, record in enumerate(records) if record.startswith("AA÷")]


def _match_id(record: str) -> str:
    return record.removeprefix("AA÷").split("¬", 1)[0]


def _feed_text(body: bytes) -> str:
    start, end = _feed_span(body)
    return body[start:end].decode("utf-8")


def _entry_text(match_id: str, home: str = "Home FC", away: str = "Away FC") -> str:
    return f"AA÷{match_id}¬AD÷1795953600¬AB÷1¬AE÷{home}¬AF÷{away}¬PX÷HOMEID01¬PY÷AWAYID01¬"


def _page(*entries: str, extra_markers: tuple[str, ...] = ()) -> RawResponse:
    """MADE UP page in the shape of the samples."""
    markers = "".join(f"~{marker}" for marker in extra_markers)
    feed = "SA÷1¬~ZA÷MADE UP¬" + markers + "~" + "~".join(entries) + "~~"
    html = f"<script>cjs.initialFeeds['fixtures'] = {{\n data: `{feed}`,\n }}</script>"
    return _raw(html.encode())


def _parse(raw: RawResponse, league_key: str = PREMIER_LEAGUE_KEY) -> ParseResult[FixtureRecord]:
    return parse_fixtures(raw, league_key)


# ---- duplicates: real samples (copies in memory) ------------------------------------------------


@pytest.mark.parametrize("league_key", LEAGUES)
def test_real_one_duplicate_keeps_the_first_and_drops_the_later(league_key: str) -> None:
    body = _sample_body(league_key)
    original = _parse(_raw(body), league_key)
    records = _feed_records(body)
    indexes = _entry_indexes(records)
    n = ENTRY_COUNT[league_key]
    assert len(indexes) == n
    chosen = 7
    # The copy goes right after the last entry, so it is the LAST entry (position n).
    mutated = records[: indexes[-1] + 1] + [records[indexes[chosen]]] + records[indexes[-1] + 1 :]
    mutated_body = _with_records(body, mutated)
    assert _feed_text(mutated_body).count("~AA÷") == n + 1  # independent count of the copy

    result = _parse(_raw(mutated_body), league_key)

    assert len(result.records) == n + 1 - 1
    assert result.records == original.records  # the first is kept, the later one is gone
    match_id = _match_id(records[indexes[chosen]])
    assert result.records[chosen].match_id == match_id
    assert result.warnings == (
        f"duplicate match id '{match_id}': kept the entry at position {chosen}, "
        f"dropped the entry at position {n}",
    )
    assert result.skipped == original.skipped


@pytest.mark.parametrize("league_key", LEAGUES)
def test_real_the_first_copy_wins_even_when_it_comes_first_on_the_page(league_key: str) -> None:
    body = _sample_body(league_key)
    original = _parse(_raw(body), league_key)
    records = _feed_records(body)
    indexes = _entry_indexes(records)
    chosen = 5
    # The copy goes BEFORE entry 0, so the copy is position 0 and the original (now 6) is dropped.
    mutated = records[: indexes[0]] + [records[indexes[chosen]]] + records[indexes[0] :]
    result = _parse(_raw(_with_records(body, mutated)), league_key)

    match_id = _match_id(records[indexes[chosen]])
    assert len(result.records) == ENTRY_COUNT[league_key]
    assert result.records[0] == original.records[chosen]
    assert result.warnings == (
        f"duplicate match id '{match_id}': kept the entry at position 0, "
        f"dropped the entry at position {chosen + 1}",
    )
    # The other records keep the page order, with the original of the id missing.
    assert [r.match_id for r in result.records[1 : chosen + 1]] == [
        r.match_id for r in original.records[:chosen]
    ]


@pytest.mark.parametrize("league_key", LEAGUES)
def test_real_the_same_entry_twice_gives_two_warnings(league_key: str) -> None:
    body = _sample_body(league_key)
    original = _parse(_raw(body), league_key)
    records = _feed_records(body)
    indexes = _entry_indexes(records)
    n = ENTRY_COUNT[league_key]
    chosen = 20
    after = indexes[-1] + 1
    copy = records[indexes[chosen]]
    mutated_body = _with_records(body, records[:after] + [copy, copy] + records[after:])
    assert _feed_text(mutated_body).count("~AA÷") == n + 2

    result = _parse(_raw(mutated_body), league_key)

    match_id = _match_id(copy)
    assert len(result.records) == n + 2 - 2
    assert result.records == original.records
    assert result.warnings == (
        f"duplicate match id '{match_id}': kept the entry at position {chosen}, "
        f"dropped the entry at position {n}",
        f"duplicate match id '{match_id}': kept the entry at position {chosen}, "
        f"dropped the entry at position {n + 1}",
    )


@pytest.mark.parametrize("league_key", LEAGUES)
def test_real_two_different_entries_once_each_give_two_warnings(league_key: str) -> None:
    body = _sample_body(league_key)
    original = _parse(_raw(body), league_key)
    records = _feed_records(body)
    indexes = _entry_indexes(records)
    n = ENTRY_COUNT[league_key]
    first, second = 3, 50
    after = indexes[-1] + 1
    copies = [records[indexes[first]], records[indexes[second]]]
    mutated_body = _with_records(body, records[:after] + copies + records[after:])
    assert _feed_text(mutated_body).count("~AA÷") == n + 2

    result = _parse(_raw(mutated_body), league_key)

    assert len(result.records) == n + 2 - 2
    assert result.records == original.records
    assert result.warnings == (
        f"duplicate match id '{_match_id(copies[0])}': kept the entry at position {first}, "
        f"dropped the entry at position {n}",
        f"duplicate match id '{_match_id(copies[1])}': kept the entry at position {second}, "
        f"dropped the entry at position {n + 1}",
    )


@pytest.mark.parametrize("league_key", LEAGUES)
def test_real_samples_have_no_duplicates_and_no_warnings(league_key: str) -> None:
    body = _sample_body(league_key)
    ids = [_match_id(r) for r in _feed_records(body) if r.startswith("AA÷")]
    assert len(ids) == len(set(ids)) == ENTRY_COUNT[league_key]  # observed: no duplicate id
    assert _parse(_raw(body), league_key).warnings == ()


def test_made_up_duplicate_keeps_the_content_of_the_first_copy() -> None:
    page = _page(
        _entry_text("MADEUP01", home="First Home"),
        _entry_text("MADEUP02"),
        _entry_text("MADEUP01", home="Later Home"),
    )
    result = _parse(page)
    assert [r.match_id for r in result.records] == ["MADEUP01", "MADEUP02"]
    assert result.records[0].home_team_name == "First Home"
    assert result.warnings == (
        "duplicate match id 'MADEUP01': kept the entry at position 0, "
        "dropped the entry at position 2",
    )


def test_made_up_a_broken_later_copy_of_an_id_is_still_an_error() -> None:
    # Every entry is checked before the duplicate test (documented rule 4): no silent drop.
    broken = "AA÷MADEUP01¬AB÷1¬AE÷X¬AF÷Y¬PX÷A¬PY÷B¬"  # no kickoff
    with pytest.raises(SourceFormatError) as caught:
        _parse(_page(_entry_text("MADEUP01"), broken))
    assert "entry 1" in str(caught.value)


def test_made_up_warning_names_the_id_and_positions_but_no_other_body_text() -> None:
    secret = "SECRETHOMENAME"
    page = _page(_entry_text("MADEUP01", home=secret), _entry_text("MADEUP01", home=secret))
    (warning,) = _parse(page).warnings
    assert "MADEUP01" in warning
    assert "position 0" in warning
    assert "position 1" in warning
    assert secret not in warning
    assert "Away FC" not in warning


def test_made_up_a_very_long_id_is_cut_in_the_warning() -> None:
    long_id = "X" * 500
    page = _page(_entry_text(long_id), _entry_text(long_id))
    (warning,) = _parse(page).warnings
    assert len(warning) < 150
    assert "..." in warning


# ---- skipped entries ----------------------------------------------------------------------------


@pytest.mark.parametrize("league_key", LEAGUES)
def test_real_skipped_count_equals_the_independent_count(league_key: str) -> None:
    body = _sample_body(league_key)
    feed = _feed_text(body)
    # Independent count: a record is where the feed starts or follows a `~`. Count the records
    # whose first character is neither `~` nor the end and that do not start with `AA÷`.
    # (A regex over the raw feed text, not the reader's split.)
    expected = len(re.findall(r"(?:^|~)(?!AA÷)[^~]", feed))
    assert expected == 2  # observed in both samples: `SA÷1` and the `ZA÷` league header
    result = _parse(_raw(body), league_key)
    assert result.skipped == expected
    assert len(result.records) == ENTRY_COUNT[league_key]
    assert result.warnings == ()


def test_made_up_skipped_entries_are_counted_and_empty_records_are_not() -> None:
    # Two header records plus two made-up round titles; the doubled `~` makes empty records.
    page = _page(
        _entry_text("MADEUP01"),
        "~RT÷MADE UP round title¬",
        _entry_text("MADEUP02"),
        "",
        extra_markers=("ZZ÷MADE UP another marker¬",),
    )
    result = _parse(page)
    assert [r.match_id for r in result.records] == ["MADEUP01", "MADEUP02"]
    assert result.skipped == 4  # SA, ZA, ZZ and the round title
    assert result.warnings == ()


def test_made_up_duplicates_are_not_counted_as_skipped() -> None:
    result = _parse(_page(_entry_text("MADEUP01"), _entry_text("MADEUP01")))
    assert result.skipped == 2  # only SA and ZA
    assert len(result.warnings) == 1


# ---- zero fixtures ------------------------------------------------------------------------------


def test_made_up_well_formed_feed_with_no_match_is_a_valid_empty_result() -> None:
    # MADE UP. The real samples have 110 and 120 entries: they do NOT show this state, so the
    # rule follows the A06b contract (a well-formed body listing zero matches is understood).
    page = _page()
    result = _parse(page)
    assert result.is_empty
    assert result.records == ()
    assert result.skipped == 2
    assert result.warnings == ()
    assert result.fetched_at == FETCHED_AT
    assert result.source is Source.FLASHSCORE


def test_no_real_sample_shows_zero_fixtures() -> None:
    for league_key in LEAGUES:
        assert ENTRY_COUNT[league_key] > 0
        assert not _parse(_raw(_sample_body(league_key)), league_key).is_empty


def test_made_up_feed_with_no_field_at_all_is_not_an_empty_result() -> None:
    html = b"<script>cjs.initialFeeds['fixtures'] = {\n data: ``,\n }</script>"
    with pytest.raises(SourceFormatError):
        _parse(_raw(html))


# ---- empty body, HTTP 204, wrong content type ---------------------------------------------------


def test_http_204_raises_the_empty_result_error() -> None:
    with pytest.raises(SourceEmptyResultError) as caught:
        _parse(_raw(b"", status=204))
    assert type(caught.value) is SourceEmptyResultError
    assert caught.value.source is Source.FLASHSCORE
    assert "204" in str(caught.value)


def test_http_204_with_a_body_still_raises_the_empty_result_error_without_the_body() -> None:
    secret = "SECRETBODYTEXT"  # MADE UP marker
    with pytest.raises(SourceEmptyResultError) as caught:
        _parse(_raw(secret.encode(), status=204))
    assert type(caught.value) is SourceEmptyResultError
    assert secret not in str(caught.value)


@pytest.mark.parametrize("body", [b"", b" ", b" \r\n\t "])
def test_empty_body_on_200_raises_the_changed_format_error(body: bytes) -> None:
    with pytest.raises(SourceFormatError) as caught:
        _parse(_raw(body))
    assert type(caught.value) is SourceFormatError
    assert "empty" in str(caught.value)


@pytest.mark.parametrize(
    "content_type",
    [
        "image/png",
        "application/json",
        "application/json; charset=utf-8",
        "text/plain",
        "text/xml",
        "application/octet-stream",
    ],
)
def test_wrong_content_type_raises_the_changed_format_error_without_body_or_header_text(
    content_type: str,
) -> None:
    secret = "SECRETBODYTEXT"  # MADE UP marker
    raw = replace(_page(_entry_text(secret)), headers={"content-type": content_type})
    with pytest.raises(SourceFormatError) as caught:
        _parse(raw)
    error = caught.value
    assert type(error) is SourceFormatError
    assert secret not in str(error)
    assert content_type not in str(error)
    assert "content type" in str(error)


@pytest.mark.parametrize("league_key", LEAGUES)
def test_real_sample_with_a_wrong_content_type_raises_the_changed_format_error(
    league_key: str,
) -> None:
    raw = _raw(_sample_body(league_key), headers={"content-type": "image/png"})
    with pytest.raises(SourceFormatError) as caught:
        _parse(raw, league_key)
    assert type(caught.value) is SourceFormatError


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"content-type": "text/html"},
        {"content-type": "text/html; charset=utf-8"},
        {"content-type": "TEXT/HTML;Charset=UTF-8"},
        {"Content-Type": "text/html"},
        {"content-type": "application/xhtml+xml"},
        {"content-type": ""},  # no media type: treated as missing, like the fetcher's check
        {"content-type": " ;charset=utf-8"},
    ],
)
def test_an_html_or_missing_content_type_is_accepted(headers: dict[str, str]) -> None:
    result = _parse(replace(_page(_entry_text("MADEUP01")), headers=headers))
    assert len(result.records) == 1


@pytest.mark.parametrize("league_key", LEAGUES)
def test_real_sample_is_accepted_with_the_header_the_sample_tool_saved(league_key: str) -> None:
    # `fixtures_na_*.html` was saved with the content type `text/html` (see `_notes.md`).
    raw = _raw(_sample_body(league_key), headers={"content-type": "text/html"})
    assert len(_parse(raw, league_key).records) == ENTRY_COUNT[league_key]


@pytest.mark.parametrize("league_key", LEAGUES)
def test_real_sample_served_by_the_replay_fetcher_passes_the_content_type_rule(
    league_key: str,
) -> None:
    _sample_body(league_key)  # skips when the sample is absent
    fetcher = ReplayFetcher(
        SAMPLES.parent, Source.FLASHSCORE, ReplaySelection(file_name=PAGES[league_key])
    )
    request = FetchRequest(source=Source.FLASHSCORE, url=build_fixtures_url(league_key))
    raw = asyncio.run(fetcher.fetch(request))
    asyncio.run(fetcher.aclose())
    assert raw.headers["content-type"] == "text/html"
    assert len(parse_fixtures(raw, league_key).records) == ENTRY_COUNT[league_key]


def test_the_empty_and_content_type_errors_pass_through_the_a06b_parse_response() -> None:
    parser = partial(parse_fixtures, league_key=PREMIER_LEAGUE_KEY)
    with pytest.raises(SourceEmptyResultError):
        parse_response(_raw(b"", status=204), parser)
    with pytest.raises(SourceFormatError) as empty:
        parse_response(_raw(b""), parser)
    assert type(empty.value) is SourceFormatError
    with pytest.raises(SourceFormatError) as wrong:
        parse_response(_raw(b"<html></html>", headers={"content-type": "image/png"}), parser)
    assert type(wrong.value) is SourceFormatError


# ---- A07a behavior unchanged --------------------------------------------------------------------


@pytest.mark.parametrize("league_key", LEAGUES)
def test_real_records_are_the_same_as_before_this_build(league_key: str) -> None:
    body = _sample_body(league_key)
    result = _parse(_raw(body, fetched_at=DIGEST_FETCHED_AT), league_key)
    digest = hashlib.sha256(
        "\n".join(record.model_dump_json() for record in result.records).encode()
    ).hexdigest()
    assert digest == BEFORE_RECORDS_SHA256[league_key]
    # Apart from the two new fields (nothing to warn about, 2 header records skipped), the result
    # is the one A07a gave: the records are the same bytes of JSON as before.
    assert result.skipped == 2
    # With a fetch time near the kickoffs there is nothing to warn about.
    near = _parse(_raw(body), league_key)
    assert near.warnings == ()
    assert near.skipped == 2


# ---- real samples unchanged ---------------------------------------------------------------------


def test_real_samples_are_unchanged_by_these_tests() -> None:
    files = sorted(path for path in SAMPLES.glob("*") if path.is_file()) if SAMPLES.is_dir() else []
    if not files:
        pytest.skip("no files in tests/fixtures/flashscore")
    before = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
    for league_key in LEAGUES:
        body = _sample_body(league_key)
        records = _feed_records(body)
        indexes = _entry_indexes(records)
        mutated = _with_records(body, [*records, records[indexes[0]]])
        _parse(_raw(mutated), league_key)
        _parse(_raw(body), league_key)
    after = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
    assert after == before
