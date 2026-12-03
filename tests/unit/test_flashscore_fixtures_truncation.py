"""Flashscore `parse_fixtures`, A07b part 3: truncation detection. Offline.

A cut copy of a real page must never come back as a complete result. Real samples
(tests/fixtures/flashscore, read only) are cut IN MEMORY: a real file is never written. A test
that needs a real sample skips with a reason when it is absent. Everything marked MADE UP is
invented test data and proves nothing about the site.

Where each cut sits, and why, is worked out from the real structure (see docs/BUILD_LOG.md,
"A07b part 3"): the `fixtures` feed is the text between two backticks at about 53% to 69% of the
page, the page ends with `</html>` and a line break.
"""

import hashlib
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord

SAMPLES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "flashscore"
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
LEAGUES = list(PAGES)
# Entry count of each `fixtures` feed (the same independent count as A07a part 4).
ENTRY_COUNT = {PREMIER_LEAGUE_KEY: 110, LA_LIGA_KEY: 120}
# The capture time of each sample, from tests/fixtures/flashscore/_notes.md.
CAPTURED_AT = {
    PREMIER_LEAGUE_KEY: datetime(2026, 11, 29, 9, 14, 51, tzinfo=UTC),
    LA_LIGA_KEY: datetime(2026, 11, 30, 20, 22, 19, tzinfo=UTC),
}
# MADE UP: the fetch time used when the digests below were taken (as in A07b parts 1 and 2).
DIGEST_FETCHED_AT = datetime(2031, 5, 6, 7, 8, 9, tzinfo=UTC)
MADE_UP_FETCHED_AT = datetime(2026, 12, 1, 8, 0, 0, tzinfo=UTC)
MARKER = b"cjs.initialFeeds['fixtures']"
CLOSE = b"</html>"
CUT_PERCENTS = (10, 25, 50, 75, 90, 99)
SAME_LABEL = "full length minus 1 byte"

# SHA-256 of the real files, as recorded in docs/BUILD_LOG.md (build 20) and unchanged since.
EPL_PAGE_SHA256 = "4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076"
LA_LIGA_PAGE_SHA256 = "a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74"
SAMPLE_SHA256 = {
    PAGES[PREMIER_LEAGUE_KEY]: EPL_PAGE_SHA256,
    PAGES[LA_LIGA_KEY]: LA_LIGA_PAGE_SHA256,
}
# "Before this build" evidence: SHA-256 of the records' JSON (one per line, page order) that
# `parse_fixtures` gave for each real page with `fetched_at` = DIGEST_FETCHED_AT (the same values
# as in test_flashscore_fixtures_hardening.py, taken with the unchanged build_17_4 code).
BEFORE_RECORDS_SHA256 = {
    PREMIER_LEAGUE_KEY: "c6123a4aa37aa924f8df990eba9b3b843d96614d3c5599f526e6bc7acfe2cbb0",
    LA_LIGA_KEY: "a1cd461d5d146e813d1472f0df582126b0a4c91ab86bcc0450b35cda5757129f",
}


def _raw(body: bytes, fetched_at: datetime = MADE_UP_FETCHED_AT) -> RawResponse:
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://example.invalid/fixtures/",
        status=200,
        headers={},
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


def _parse(body: bytes, league_key: str) -> ParseResult[FixtureRecord]:
    return parse_fixtures(_raw(body, CAPTURED_AT[league_key]), league_key)


def _standard_cuts(length: int) -> list[tuple[str, int]]:
    """The cut points of the task: 1 byte, 10%, 25%, 50%, 75%, 90%, 99%, full length minus 1."""
    cuts = [("1 byte", 1)]
    cuts += [(f"{percent}%", length * percent // 100) for percent in CUT_PERCENTS]
    cuts.append((SAME_LABEL, length - 1))
    return cuts


def _awkward_cuts(body: bytes) -> list[tuple[str, int]]:
    """Cuts at awkward places, each worked out from the real structure of THIS page.

    How each position is chosen:
    - entry 50 is the 51st match record of the feed (both pages have 110 or more, so it sits in
      the middle of the feed, not at an edge); `first` is the index of its `A` in the feed and
      `following` the same for entry 51;
    - `name_key` is the index of the `¬` in front of `AE÷` (the home team name) in entry 50;
      `¬` is 2 bytes, `AE` is 2 bytes and `÷` is 2 bytes, so the name starts 6 bytes later;
    - the closing parts are found by search: the closing backtick of the feed and the last
      `</html>`.
    """
    start, end = _feed_span(body)
    feed = body[start:end]
    starts: list[int] = []
    cursor = feed.find(b"~AA\xc3\xb7")
    while cursor >= 0:
        starts.append(cursor)
        cursor = feed.find(b"~AA\xc3\xb7", cursor + 1)
    first = starts[50] + 1
    following = starts[51] + 1
    name_key = feed.index(b"\xc2\xacAE\xc3\xb7", first)
    name_start = name_key + 6
    name_end = feed.index(b"\xc2\xac", name_start)
    html_close = body.rindex(CLOSE)
    return [
        ("middle of an entry", start + first + (following - first) // 2),
        ("middle of a string", start + (name_start + name_end) // 2),
        ("middle of a character", start + name_key + 5),
        ("right after a record separator", start + first),
        ("right after a field separator", start + name_key + 2),
        ("right before the closing backtick", end),
        ("right after the closing backtick", end + 1),
        ("right before the closing tag", html_close),
        ("inside the closing tag", html_close + 3),
    ]


def _all_cuts(body: bytes) -> list[tuple[str, int]]:
    return _standard_cuts(len(body)) + _awkward_cuts(body)


Outcome = tuple[str, ParseResult[FixtureRecord] | None]


def _outcome(body: bytes, cut: int, league_key: str) -> Outcome:
    """Gives "typed-error" or "parsed". Any other exception type fails the test right here."""
    try:
        result = _parse(body[:cut], league_key)
    except SourceFormatError as error:
        if type(error) is not SourceFormatError:
            pytest.fail(f"cut at {cut}: raised the subtype {type(error).__name__}")
        return "typed-error", None
    except Exception as error:
        pytest.fail(f"cut at {cut}: raised {type(error).__name__}, not the changed-format error")
    return "parsed", result


def _tally(league_key: str) -> dict[str, list[str]]:
    """Label lists of the cuts of one page, by outcome. Parsed cuts must equal the full parse."""
    body = _sample_body(league_key)
    full = _parse(body, league_key)
    tally: dict[str, list[str]] = {"typed-error": [], "parsed": []}
    for label, cut in _all_cuts(body):
        kind, result = _outcome(body, cut, league_key)
        tally[kind].append(label)
        if result is not None:
            # A cut that parses must have lost nothing that is a fixture: same records, same
            # counts, and what is missing is only the final line break.
            assert result.records == full.records
            assert result.skipped == full.skipped
            assert result.warnings == full.warnings
            assert not body[cut:].strip()
    return tally


def _hashes() -> dict[str, str]:
    paths = [SAMPLES / name for name in SAMPLE_SHA256 if (SAMPLES / name).is_file()]
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


@pytest.fixture(scope="module", autouse=True)
def _samples_unchanged() -> Iterator[None]:
    """Hash the real pages before and after this module: no test here may change a sample."""
    before = _hashes()
    yield
    assert _hashes() == before


# ---- real samples: the cuts of the task ---------------------------------------------------------


@pytest.mark.parametrize("league_key", LEAGUES)
def test_the_real_pages_are_the_ones_the_log_describes(league_key: str) -> None:
    body = _sample_body(league_key)
    assert hashlib.sha256(body).hexdigest() == SAMPLE_SHA256[PAGES[league_key]]
    start, end = _feed_span(body)
    # The structure the cut positions are worked out from (BUILD_LOG, "A07b part 3").
    assert 0.53 < start / len(body) < 0.54
    assert 0.67 < end / len(body) < 0.69
    assert body.count(CLOSE) == 1
    assert body.endswith(CLOSE + b"\n")


@pytest.mark.parametrize("league_key", LEAGUES)
def test_every_standard_cut_is_the_typed_error_or_the_complete_page(league_key: str) -> None:
    body = _sample_body(league_key)
    full = _parse(body, league_key)
    for label, cut in _standard_cuts(len(body)):
        kind, result = _outcome(body, cut, league_key)
        if label == SAME_LABEL:
            # Only the final line break is gone: nothing is lost, the page is still complete.
            assert kind == "parsed"
            assert result is not None
            assert result.records == full.records
            assert len(result.records) == ENTRY_COUNT[league_key]
        else:
            assert kind == "typed-error", label


@pytest.mark.parametrize("league_key", LEAGUES)
def test_every_awkward_cut_is_the_typed_error(league_key: str) -> None:
    body = _sample_body(league_key)
    for label, cut in _awkward_cuts(body):
        kind, _ = _outcome(body, cut, league_key)
        assert kind == "typed-error", label


@pytest.mark.parametrize("league_key", LEAGUES)
def test_the_awkward_cuts_really_sit_where_the_labels_say(league_key: str) -> None:
    body = _sample_body(league_key)
    start, end = _feed_span(body)
    cuts = dict(_awkward_cuts(body))
    assert len(cuts) == 9
    # Five are inside the feed; the other four name the closing parts.
    assert len([cut for cut in cuts.values() if start < cut < end]) == 5
    assert body[: cuts["right after a record separator"]].endswith(b"~")
    assert body[: cuts["right after a field separator"]].endswith(b"\xc2\xac")
    assert body[: cuts["right before the closing backtick"]].endswith(b"~")
    assert body[cuts["right before the closing backtick"] :].startswith(b"`")
    assert body[: cuts["right after the closing backtick"]].endswith(b"`")
    assert body[cuts["right before the closing tag"] :].startswith(CLOSE)
    assert body[: cuts["inside the closing tag"]].endswith(b"</h")
    # The cut "in the middle of a string" has some of the team name on both sides of it.
    name_cut = cuts["middle of a string"]
    before = body[:name_cut].rsplit(b"\xc2\xac", 1)[1]
    after = body[name_cut : name_cut + 30].split(b"\xc2\xac")[0]
    assert before.startswith(b"AE\xc3\xb7")
    assert len(before) > 3
    assert after
    # The cut "in the middle of a character" splits the two bytes of one character.
    with pytest.raises(UnicodeDecodeError):
        body[: cuts["middle of a character"]].decode("utf-8")


@pytest.mark.parametrize("league_key", LEAGUES)
def test_minus_one_byte_is_the_cut_right_after_the_closing_tag(league_key: str) -> None:
    # Why the list of awkward cuts has no "right after `</html>`": it is the same cut as the
    # standard "full length minus 1 byte" (the one byte left out is the final line break).
    body = _sample_body(league_key)
    assert body.rindex(CLOSE) + len(CLOSE) == len(body) - 1
    assert body[-1:] == b"\n"


def test_the_tally_of_all_cuts_of_both_pages() -> None:
    expected_parsed = [SAME_LABEL]
    totals = {"cuts": 0, "typed-error": 0, "parsed": 0}
    for league_key in LEAGUES:
        tally = _tally(league_key)
        assert tally["parsed"] == expected_parsed
        assert len(tally["typed-error"]) == 16
        totals["cuts"] += len(tally["typed-error"]) + len(tally["parsed"])
        totals["typed-error"] += len(tally["typed-error"])
        totals["parsed"] += len(tally["parsed"])
    # 17 cuts per page (8 standard + 9 awkward), 34 in all.
    assert totals == {"cuts": 34, "typed-error": 32, "parsed": 2}


@pytest.mark.parametrize("league_key", LEAGUES)
def test_a_cut_at_every_record_boundary_of_the_feed_is_the_typed_error(league_key: str) -> None:
    # EXTRA sweep (not one of the task's cut points): right before and right after every `~`
    # of the feed. 2 cuts per separator: 226 for the EPL page, 244 for La Liga.
    body = _sample_body(league_key)
    start, end = _feed_span(body)
    positions = [start + i for i, byte in enumerate(body[start:end]) if byte == ord("~")]
    assert len(positions) * 2 == {PREMIER_LEAGUE_KEY: 226, LA_LIGA_KEY: 244}[league_key]
    for position in positions:
        for cut in (position, position + 1):
            kind, _ = _outcome(body, cut, league_key)
            assert kind == "typed-error", cut


@pytest.mark.parametrize("league_key", LEAGUES)
def test_every_cut_up_to_the_closing_tag_is_the_typed_error_in_steps(league_key: str) -> None:
    # EXTRA sweep: a cut every 997 bytes (a prime, so it falls on no pattern of the page),
    # from the first byte up to the last byte before `</html>`.
    body = _sample_body(league_key)
    last = body.rindex(CLOSE)
    cuts = list(range(1, last + 1, 997))
    assert len(cuts) > 400
    for cut in cuts:
        kind, _ = _outcome(body, cut, league_key)
        assert kind == "typed-error", cut


# ---- real samples: messages, and the full page as before ----------------------------------------


@pytest.mark.parametrize("league_key", LEAGUES)
def test_messages_of_cuts_hold_no_body_text(league_key: str) -> None:
    body = _sample_body(league_key)
    start, end = _feed_span(body)
    first = body[start:end].decode("utf-8").split("~")[2]
    parts = first.split("¬")
    # Pieces of the page that must never be in a message: the first entry's own id and team
    # names, the markers and separators, and the text just before each cut.
    secrets = [parts[0].removeprefix("AA÷")]
    secrets += [part.split("÷", 1)[1] for part in parts if part.startswith(("AE÷", "AF÷"))]
    secrets += ["÷", "¬", "cjs.initialFeeds", "<script", "allEventsCount", "~AA"]
    raised = 0
    for _, cut in _all_cuts(body):
        try:
            _parse(body[:cut], league_key)
        except SourceFormatError as error:
            raised += 1
            texts = [str(error), repr(error), *(str(arg) for arg in error.args)]
            before_cut = body[max(0, cut - 24) : cut].decode("utf-8", errors="ignore").strip()
            checked = [*secrets, before_cut] if len(before_cut) >= 8 else secrets
            for text in texts:
                assert len(text) < 250
                assert text.isascii()
                assert not any(secret in text for secret in checked)
    assert raised == 16


@pytest.mark.parametrize("league_key", LEAGUES)
def test_a_cut_message_names_what_is_missing(league_key: str) -> None:
    body = _sample_body(league_key)
    start, end = _feed_span(body)
    inside = str(_error_of(body[: start + 500], league_key))
    assert "the fixtures feed has no end" in inside
    after = str(_error_of(body[: body.rindex(CLOSE)], league_key))
    assert "no closing HTML tag after the feed" in after
    before = str(_error_of(body[: body.index(MARKER) + 5], league_key))
    assert "marker was not found" in before


def _error_of(body: bytes, league_key: str) -> SourceFormatError:
    try:
        _parse(body, league_key)
    except SourceFormatError as error:
        return error
    pytest.fail("the cut page was parsed without an error")


@pytest.mark.parametrize("league_key", LEAGUES)
def test_the_full_real_page_is_parsed_exactly_as_before(league_key: str) -> None:
    body = _sample_body(league_key)
    result = _parse(body, league_key)
    assert len(result.records) == ENTRY_COUNT[league_key]
    assert result.skipped == 2
    assert result.warnings == ()
    dated = parse_fixtures(_raw(body, DIGEST_FETCHED_AT), league_key)
    digest = hashlib.sha256(
        "\n".join(record.model_dump_json() for record in dated.records).encode()
    ).hexdigest()
    assert digest == BEFORE_RECORDS_SHA256[league_key]
    assert dated.skipped == 2


@pytest.mark.parametrize("league_key", LEAGUES)
def test_a_complete_page_with_bytes_after_the_closing_tag_still_parses(league_key: str) -> None:
    # Pins the rule's limit: what comes after the closing tag is not judged.
    body = _sample_body(league_key)
    result = _parse(body + b"\xfe" * 100, league_key)
    assert len(result.records) == ENTRY_COUNT[league_key]


# ---- MADE UP pages: the page-end rule on its own -----------------------------------------------

SECRET = "TOPSECRET-BODY-TEXT"


def _entry(match_id: str) -> str:
    return (
        f"AA÷{match_id}¬AD÷1795953600¬AB÷1¬AE÷{SECRET} Home¬AF÷{SECRET} Away¬"
        "PX÷HOMEID01¬PY÷AWAYID01¬"
    )


def _made_up(head: str, tail: str, entries: tuple[str, ...] = ("MADEUP01",)) -> bytes:
    feed = "SA÷1¬~ZA÷MADE UP¬~" + "~".join(_entry(item) for item in entries) + "~~"
    script = f"<script>cjs.initialFeeds['fixtures'] = {{\n data: `{feed}`,\n }}</script>"
    return (head + script + tail).encode()


def _count(body: bytes) -> int:
    return len(parse_fixtures(_raw(body), PREMIER_LEAGUE_KEY).records)


def test_made_up_complete_document_is_parsed() -> None:
    assert _count(_made_up("<!DOCTYPE html><html lang='en'><body>", "</body></html>\n")) == 1


def test_made_up_closing_tag_in_other_case_or_with_a_space_is_accepted() -> None:
    assert _count(_made_up("<HTML><body>", "</BODY></HTML>")) == 1
    assert _count(_made_up("<html>", "</html >")) == 1
    assert _count(_made_up("<html\n lang='en'>", "</Html\n>")) == 1


def test_made_up_document_that_is_never_closed_is_the_typed_error() -> None:
    body = _made_up("<html><body>", "<div>more page</div>")
    with pytest.raises(SourceFormatError) as caught:
        _count(body)
    assert type(caught.value) is SourceFormatError
    assert "no closing HTML tag after the feed" in str(caught.value)
    assert SECRET not in str(caught.value)


def test_made_up_closing_tag_in_front_of_the_feed_does_not_count() -> None:
    body = _made_up("<html></html><body>", "</body>")
    with pytest.raises(SourceFormatError):
        _count(body)


def test_made_up_cut_inside_the_closing_tag_is_the_typed_error() -> None:
    for tail in ("</ht", "</html", "</html "):
        with pytest.raises(SourceFormatError):
            _count(_made_up("<html>", tail))


def test_made_up_page_with_zero_fixtures_that_is_cut_is_still_the_typed_error() -> None:
    body = _made_up("<html>", "", entries=())
    with pytest.raises(SourceFormatError):
        _count(body)
    assert _count(_made_up("<html>", "</html>", entries=())) == 0


def test_made_up_text_that_only_looks_like_an_opening_tag_is_not_a_document() -> None:
    # `<htmlx>` is not `<html>`: no document is opened, so nothing is compared (the limit).
    assert _count(_made_up("<htmlx>", "")) == 1
    assert _count(_made_up("", "")) == 1


def test_made_up_bytes_after_the_closing_tag_are_not_judged() -> None:
    assert _count(_made_up("<html>", "</html>\n\xfe garbage")) == 1
