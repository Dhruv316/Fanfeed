"""Flashscore `parse_fixtures`, A07b part 2: missing fields, sanity checks and garbage input.

Offline. The real samples (tests/fixtures/flashscore, read only) are used where a test says so;
each such test skips with a reason when the sample is absent. Mutated copies exist ONLY in memory:
a real file is never written. Everything marked MADE UP is invented test data and proves nothing
about the site.
"""

import hashlib
import random
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY
from fanfeed.sources.flashscore.fields import FieldValueError
from fanfeed.sources.flashscore.fixtures_parser import (
    MAX_KICKOFF_DISTANCE,
    FixtureEntryError,
    parse_fixtures,
)
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord

SAMPLES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "flashscore"
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
LEAGUES = list(PAGES)
ENTRY_COUNT = {PREMIER_LEAGUE_KEY: 110, LA_LIGA_KEY: 120}
# Observed in samples: the capture time of each page, from tests/fixtures/flashscore/_notes.md.
OWN_FETCHED_AT = {
    PREMIER_LEAGUE_KEY: datetime(2026, 11, 29, 9, 14, 51, tzinfo=UTC),
    LA_LIGA_KEY: datetime(2026, 11, 30, 20, 22, 19, tzinfo=UTC),
}
# Same digests as the A07b part 1 test: SHA-256 of the records' JSON that the unchanged build_17_4
# code gave for each real page with fetched_at 2031-05-06 07:08:09 UTC (MADE UP time).
BEFORE_RECORDS_SHA256 = {
    PREMIER_LEAGUE_KEY: "c6123a4aa37aa924f8df990eba9b3b843d96614d3c5599f526e6bc7acfe2cbb0",
    LA_LIGA_KEY: "a1cd461d5d146e813d1472f0df582126b0a4c91ab86bcc0450b35cda5757129f",
}
DIGEST_FETCHED_AT = datetime(2031, 5, 6, 7, 8, 9, tzinfo=UTC)
MARKER = b"cjs.initialFeeds['fixtures']"
FETCHED_AT = datetime(2026, 12, 1, 8, 0, 0, tzinfo=UTC)  # MADE UP
DAY = 86400
TIME_LIMIT_SECONDS = 10.0

# Required field of the entry -> what the parser raises when it is missing (A07a field mapping).
# A field name is a `FieldValueError.field`; a step is a `FixtureEntryError.step`.
FIELD_ERRORS = {
    "AE": ("field", "home_team_name"),
    "AF": ("field", "away_team_name"),
    "PX": ("field", "home_source_team_id"),
    "PY": ("field", "away_source_team_id"),
    "AB": ("step", "status"),
    "AD": ("step", "kickoff"),
}


def _raw(
    body: bytes,
    fetched_at: datetime = FETCHED_AT,
    headers: dict[str, str] | None = None,
) -> RawResponse:
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://example.invalid/fixtures/",
        status=200,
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
    return [index for index, record in enumerate(records) if record.startswith("AA÷")]


def _without_key(record: str, key: str) -> str:
    parts = record.split("¬")
    kept = [part for part in parts if not part.startswith(f"{key}÷")]
    assert len(kept) == len(parts) - 1  # exactly one field was removed
    return "¬".join(kept)


def _value_of(record: str, key: str) -> str:
    for part in record.split("¬"):
        if part.startswith(f"{key}÷"):
            return part.removeprefix(f"{key}÷")
    raise AssertionError(f"{key} not in the record")


def _epoch(moment: datetime) -> int:
    return int(moment.timestamp())


def _entry_text(
    match_id: str,
    kickoff: int,
    home: str = "Home FC",
    away: str = "Away FC",
    home_id: str = "HOMEID01",
    away_id: str = "AWAYID01",
) -> str:
    return f"AA÷{match_id}¬AD÷{kickoff}¬AB÷1¬AE÷{home}¬AF÷{away}¬PX÷{home_id}¬PY÷{away_id}¬"


def _page(*entries: str, fetched_at: datetime = FETCHED_AT) -> RawResponse:
    """MADE UP page in the shape of the samples."""
    feed = "SA÷1¬~ZA÷MADE UP¬~" + "~".join(entries) + "~~"
    html = f"<script>cjs.initialFeeds['fixtures'] = {{\n data: `{feed}`,\n }}</script>"
    return _raw(html.encode(), fetched_at)


def _parse(raw: RawResponse, league_key: str = PREMIER_LEAGUE_KEY) -> ParseResult[FixtureRecord]:
    return parse_fixtures(raw, league_key)


# ---- missing required field: real samples (copies in memory) -----------------------------------


def _positions(count: int) -> list[int]:
    return [0, count // 2, count - 1]  # first, a middle one, the last


@pytest.mark.parametrize("league_key", LEAGUES)
@pytest.mark.parametrize("key", list(FIELD_ERRORS))
@pytest.mark.parametrize("which", ["first", "middle", "last"])
def test_real_entry_missing_a_required_field_names_its_position(
    league_key: str, key: str, which: str
) -> None:
    body = _sample_body(league_key)
    records = _feed_records(body)
    indexes = _entry_indexes(records)
    count = ENTRY_COUNT[league_key]
    assert len(indexes) == count
    position = dict(zip(["first", "middle", "last"], _positions(count), strict=True))[which]
    original = records[indexes[position]]
    probes = [_value_of(original, name) for name in ("AA", "AE", "AF", "PX", "PY")]
    mutated = list(records)
    mutated[indexes[position]] = _without_key(original, key)
    with pytest.raises(SourceFormatError) as raised:
        _parse(_raw(_with_records(body, mutated)), league_key)
    error = raised.value
    kind, expected = FIELD_ERRORS[key]
    if kind == "field":
        assert type(error) is FieldValueError
        assert error.field == expected
        assert error.reason == "missing"
    else:
        assert type(error) is FixtureEntryError
        assert error.step == expected
    assert error.position == position
    message = str(error)
    assert f"entry {position}" in message
    for probe in probes:
        assert probe not in message  # no body text
    assert "÷" not in message
    assert "¬" not in message


@pytest.mark.parametrize("league_key", LEAGUES)
def test_real_missing_match_id_is_counted_as_skipped_not_raised(league_key: str) -> None:
    # A record without AA does not start with `AA÷`, so the reader counts it as a skipped marker
    # (A07b part 1 rule 5). Documented as an open question; this test pins the behavior.
    body = _sample_body(league_key)
    records = _feed_records(body)
    indexes = _entry_indexes(records)
    mutated = list(records)
    mutated[indexes[3]] = _without_key(mutated[indexes[3]], "AA")
    result = _parse(_raw(_with_records(body, mutated)), league_key)
    assert len(result.records) == ENTRY_COUNT[league_key] - 1
    assert result.skipped == 3


@pytest.mark.parametrize("league_key", LEAGUES)
def test_real_every_other_key_is_not_required(league_key: str) -> None:
    # The keys the parser never reads can be missing without any error: one removed at a time
    # from the first entry. The records stay equal to the unmutated parse.
    body = _sample_body(league_key)
    original = _parse(_raw(body), league_key)
    records = _feed_records(body)
    first = _entry_indexes(records)[0]
    for key in ("ADE", "AC", "CR", "ER", "FH", "CX", "FK", "WM", "WN", "WU", "WV", "JA", "JB"):
        if f"¬{key}÷" not in "¬" + records[first]:
            continue
        mutated = list(records)
        mutated[first] = _without_key(records[first], key)
        result = _parse(_raw(_with_records(body, mutated)), league_key)
        assert result.records == original.records, key


# ---- sanity: kickoff distance (MADE UP entries) ------------------------------------------------


def _warning(position: int, days: int, side: str) -> str:
    return (
        f"kickoff far from fetch time: entry {position} is {days} days {side} fetched_at "
        "(limit 365 days)"
    )


def test_the_limit_is_one_year() -> None:
    assert timedelta(days=365) == MAX_KICKOFF_DISTANCE


def test_made_up_kickoff_far_in_the_past_is_flagged_and_kept() -> None:
    now = _epoch(FETCHED_AT)
    page = _page(
        _entry_text("MADEUP01", now + DAY),
        _entry_text("MADEUP02", now + 2 * DAY),
        _entry_text("MADEUP03", now - 3 * 365 * DAY),
        _entry_text("MADEUP04", now + 3 * DAY),
    )
    result = _parse(page)
    assert result.warnings == (_warning(2, 1095, "before"),)
    assert [record.match_id for record in result.records] == [f"MADEUP0{n}" for n in (1, 2, 3, 4)]


def test_made_up_kickoff_far_in_the_future_is_flagged_and_kept() -> None:
    now = _epoch(FETCHED_AT)
    page = _page(
        _entry_text("MADEUP01", now + DAY),
        _entry_text("MADEUP02", now + 2000 * DAY),
        _entry_text("MADEUP03", now + 3 * DAY),
    )
    result = _parse(page)
    assert result.warnings == (_warning(1, 2000, "after"),)
    assert len(result.records) == 3


def test_made_up_exactly_at_the_limit_is_inside_both_ways() -> None:
    now = _epoch(FETCHED_AT)
    page = _page(
        _entry_text("MADEUP01", now + 365 * DAY),
        _entry_text("MADEUP02", now - 365 * DAY),
    )
    result = _parse(page)
    assert result.warnings == ()
    assert len(result.records) == 2


def test_made_up_one_second_outside_the_limit_is_flagged_both_ways() -> None:
    now = _epoch(FETCHED_AT)
    page = _page(
        _entry_text("MADEUP01", now + 365 * DAY + 1),
        _entry_text("MADEUP02", now - 365 * DAY - 1),
    )
    result = _parse(page)
    assert result.warnings == (_warning(0, 366, "after"), _warning(1, 366, "before"))
    assert len(result.records) == 2


def test_made_up_one_second_inside_the_limit_is_not_flagged() -> None:
    now = _epoch(FETCHED_AT)
    page = _page(
        _entry_text("MADEUP01", now + 365 * DAY - 1),
        _entry_text("MADEUP02", now - 365 * DAY + 1),
    )
    assert _parse(page).warnings == ()


def test_the_distance_uses_the_fetched_at_of_the_response_not_the_clock() -> None:
    kickoff = _epoch(FETCHED_AT)
    near = _parse(_page(_entry_text("MADEUP01", kickoff)))
    assert near.warnings == ()
    later = FETCHED_AT + timedelta(days=400)
    far = _parse(_page(_entry_text("MADEUP01", kickoff), fetched_at=later))
    assert far.warnings == (_warning(0, 400, "before"),)


def test_a_far_dropped_duplicate_is_flagged_too_with_its_own_position() -> None:
    now = _epoch(FETCHED_AT)
    page = _page(
        _entry_text("MADEUP01", now + DAY),
        _entry_text("MADEUP01", now + 1000 * DAY),
    )
    result = _parse(page)
    assert len(result.records) == 1
    assert result.warnings == (
        _warning(1, 1000, "after"),
        "duplicate match id 'MADEUP01': kept the entry at position 0, "
        "dropped the entry at position 1",
    )


def test_warnings_hold_only_positions_and_counts() -> None:
    now = _epoch(FETCHED_AT)
    page = _page(_entry_text("SECRETID", now + 1000 * DAY, home="Secret Home", away="Secret Away"))
    (warning,) = _parse(page).warnings
    for text in ("SECRETID", "Secret", "HOMEID01", "AWAYID01"):
        assert text not in warning


# ---- sanity: home equal to away (MADE UP entries) ----------------------------------------------


@pytest.mark.parametrize(
    ("home", "away", "home_id", "away_id"),
    [
        ("Same FC", "Same FC", "HOMEID01", "AWAYID01"),
        ("Same FC", "same fc", "HOMEID01", "AWAYID01"),
        ("Same FC", " Same FC ", "HOMEID01", "AWAYID01"),
        ("Home FC", "Away FC", "SAMEID01", "SAMEID01"),
    ],
)
def test_made_up_home_equal_to_away_is_an_error_naming_the_position(
    home: str, away: str, home_id: str, away_id: str
) -> None:
    now = _epoch(FETCHED_AT)
    page = _page(
        _entry_text("MADEUP01", now + DAY),
        _entry_text("MADEUP02", now + DAY),
        _entry_text("MADEUP03", now + DAY, home, away, home_id, away_id),
    )
    with pytest.raises(FixtureEntryError) as raised:
        _parse(page)
    error = raised.value
    assert type(error) is FixtureEntryError
    assert error.step == "record"
    assert error.position == 2
    message = str(error)
    assert "entry 2" in message
    for text in ("Same FC", "same fc", "SAMEID01", "MADEUP03"):
        assert text not in message


def test_made_up_different_teams_are_accepted() -> None:
    now = _epoch(FETCHED_AT)
    assert len(_parse(_page(_entry_text("MADEUP01", now + DAY))).records) == 1


@pytest.mark.parametrize("league_key", LEAGUES)
def test_real_samples_trip_no_sanity_check_with_their_own_fetched_at(league_key: str) -> None:
    body = _sample_body(league_key)
    result = _parse(_raw(body, OWN_FETCHED_AT[league_key]), league_key)
    assert len(result.records) == ENTRY_COUNT[league_key]
    assert result.warnings == ()


# ---- garbage input -----------------------------------------------------------------------------


def _garbage_cases() -> dict[str, bytes]:
    rng = random.Random(20261203)  # fixed seed: the same bytes on every run
    cases: dict[str, bytes] = {
        "json_null": b"null",
        "empty_list": b"[]",
        "empty_object": b"{}",
        "json_text_with_a_list": b'{"events": [], "ok": true}',
        "nested_limited": b"[" * 500 + b"]" * 500,
        "nested_objects_limited": b'{"a":' * 500 + b"1" + b"}" * 500,
        "deeply_nested_safe_size": b"[" * 100_000 + b"]" * 100_000,
        "deeply_nested_never_closed": b"[" * 200_000,
        "non_utf8_only": b"\xff\xfe\xfd\x80\x81",
        "non_utf8_lone_continuation": b"\x80" * 1000,
        "non_utf8_after_marker": (
            MARKER + b" = {\n data: `AA\xc3\x28\xa0\xa1\xe2\x28\xa1\xf0\x28\x8c\xbc\xc2\xff"
            b"\xff\xff\xc3\xc2 \xc3\xb1\xc3`"
        ),
        "marker_without_data": MARKER + b" = {",
        "marker_with_open_data_never_closed": MARKER + b" = {\n data: `AA\xc3\xb7x",
    }
    for index in range(40):
        cases[f"random_{index:02d}"] = rng.randbytes(rng.choice([0, 1, 2, 10, 100, 1000, 4096]))
    for index in range(10):
        tail = rng.randbytes(rng.choice([1, 50, 2000]))
        cases[f"marker_then_random_{index:02d}"] = MARKER + b" = {\n data: `" + tail
    return cases


GARBAGE = _garbage_cases()


@pytest.mark.parametrize("name", list(GARBAGE))
@pytest.mark.parametrize("headers", [None, {"content-type": "text/html; charset=utf-8"}])
def test_garbage_always_gives_the_typed_error_and_finishes(
    name: str, headers: dict[str, str] | None
) -> None:
    body = GARBAGE[name]
    started = time.perf_counter()
    with pytest.raises(SourceFormatError) as raised:
        _parse(_raw(body, headers=headers))
    assert time.perf_counter() - started < TIME_LIMIT_SECONDS
    message = str(raised.value)
    assert len(message) < 300
    assert "\x00" not in message
    printable = body[:24].decode("latin-1").strip()
    if len(printable) >= 4 and name != "json_text_with_a_list":
        assert printable not in message


@pytest.mark.parametrize("name", ["json_null", "empty_list", "empty_object", "nested_limited"])
def test_garbage_with_a_json_content_type_is_the_typed_error(name: str) -> None:
    with pytest.raises(SourceFormatError) as raised:
        _parse(_raw(GARBAGE[name], headers={"content-type": "application/json"}))
    assert type(raised.value) is SourceFormatError


@pytest.mark.parametrize("name", ["json_null", "empty_list", "empty_object", "random_05"])
def test_plain_garbage_is_exactly_the_changed_format_error(name: str) -> None:
    with pytest.raises(SourceFormatError) as raised:
        _parse(_raw(GARBAGE[name]))
    assert type(raised.value) is SourceFormatError


def test_non_utf8_bytes_outside_the_feed_do_not_matter() -> None:
    # MADE UP: bytes that are not UTF-8 before and after the feed; the feed itself is fine.
    now = _epoch(FETCHED_AT)
    feed = "SA÷1¬~ZA÷MADE UP¬~" + _entry_text("MADEUP01", now + DAY) + "~~"
    body = b"\xff\xfe<script>" + MARKER + b" = {\n data: `" + feed.encode() + b"`}</script>\x80"
    assert len(_parse(_raw(body)).records) == 1


@pytest.mark.parametrize("league_key", LEAGUES)
def test_real_sample_with_garbage_added_around_the_feed_is_still_understood(
    league_key: str,
) -> None:
    body = _sample_body(league_key)
    wrapped = b"\x00\xff" * 1000 + body + b"\xfe" * 1000
    result = _parse(_raw(wrapped, OWN_FETCHED_AT[league_key]), league_key)
    assert len(result.records) == ENTRY_COUNT[league_key]


@pytest.mark.parametrize("league_key", LEAGUES)
def test_real_sample_cut_inside_the_feed_data_is_the_typed_error(league_key: str) -> None:
    # Not a truncation rule (part 3): only that a cut page never gives another exception type.
    body = _sample_body(league_key)
    start, _ = _feed_span(body)
    with pytest.raises(SourceFormatError):
        _parse(_raw(body[: start + 500]), league_key)


# ---- earlier behavior unchanged ----------------------------------------------------------------


@pytest.mark.parametrize("league_key", LEAGUES)
def test_real_records_are_the_same_as_before_this_build(league_key: str) -> None:
    body = _sample_body(league_key)
    result = _parse(_raw(body, DIGEST_FETCHED_AT), league_key)
    digest = hashlib.sha256(
        "\n".join(record.model_dump_json() for record in result.records).encode()
    ).hexdigest()
    assert digest == BEFORE_RECORDS_SHA256[league_key]
    assert result.skipped == 2
    # Only the new far-kickoff warning is added: this made-up fetch time is years after the
    # kickoffs, so there is one per entry and nothing else.
    assert len(result.warnings) == ENTRY_COUNT[league_key]
    assert all(line.startswith("kickoff far from fetch time: entry ") for line in result.warnings)


# ---- real samples unchanged --------------------------------------------------------------------


def test_real_samples_are_unchanged_by_these_tests() -> None:
    files = sorted(path for path in SAMPLES.glob("*") if path.is_file()) if SAMPLES.is_dir() else []
    if not files:
        pytest.skip("no real samples in tests/fixtures/flashscore")
    before = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
    for league_key in LEAGUES:
        body = _sample_body(league_key)
        records = _feed_records(body)
        mutated = list(records)
        first = _entry_indexes(records)[0]
        mutated[first] = _without_key(mutated[first], "AD")
        with pytest.raises(SourceFormatError):
            _parse(_raw(_with_records(body, mutated)), league_key)
        for name in list(GARBAGE)[:5]:
            with pytest.raises(SourceFormatError):
                _parse(_raw(GARBAGE[name]), league_key)
    after = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
    assert after == before
