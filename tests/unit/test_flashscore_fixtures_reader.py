"""Flashscore raw entry reader (A07 step 3). Offline: nothing here touches the network.

Two kinds of input:
- the REAL samples in tests/fixtures/flashscore (read only; a test is skipped, with a reason, when
  a sample is absent). The counts are checked against counts made by simple, separate methods
  (`str.count` and regular expressions on the decoded feed text), not by the reader's own logic;
- text that is MADE UP in this file (never saved under tests/fixtures). It proves how the reader
  treats values and markers, and says nothing about the real site.
"""

import re
import socket
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY, build_fixtures_url
from fanfeed.sources.flashscore.fixtures_reader import (
    RawFixtureEntries,
    RawFixtureEntry,
    read_raw_fixture_entries,
)
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
SAMPLES = FIXTURES / "flashscore"
# Chosen sample per league (docs/BUILD_LOG.md, A07 step 1: the HTML fixtures page) and the number
# of fixtures in its `fixtures` feed, as counted in step 1: EPL 110, La Liga 120.
CHOSEN = {
    PREMIER_LEAGUE_KEY: ("fixtures_na_20261129-091451.html", 110),
    LA_LIGA_KEY: ("fixtures_na_20261130-202219.html", 120),
}
REAL = [pytest.param(key, id=key) for key in sorted(CHOSEN)]
FETCHED_AT = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)
SECRET = "SECRET-BODY-TOKEN-4711"


def _sample_path(league_key: str) -> Path:
    return SAMPLES / CHOSEN[league_key][0]


def _skip_without_sample(league_key: str) -> None:
    if not _sample_path(league_key).is_file():
        pytest.skip(f"real sample {CHOSEN[league_key][0]} is absent from tests/fixtures/flashscore")


def _response(body: bytes) -> RawResponse:
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/fixtures/",
        status=200,
        headers={"content-type": "text/html"},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def _real_feed_text(league_key: str) -> str:
    """The text of the `fixtures` feed, cut out with plain string methods (not the reader's way)."""
    page = _sample_path(league_key).read_text(encoding="utf-8")
    after_marker = page.split("cjs.initialFeeds['fixtures']", 1)[1]
    return after_marker.split("`")[1]  # between the opening and the closing backtick


def _made_up_page(fixtures_feed: str) -> bytes:
    """A MADE UP page: other feeds first (different content), then the `fixtures` feed."""
    page = (
        "<html><script>\n"
        'cjs.initialFeeds["summary-fixtures"] = {\n    data: `SA÷1¬~AA÷SUMMARY-ONLY¬~`,\n}\n'
        "cjs.initialFeeds['results'] = {\n    data: `SA÷1¬~AA÷RESULT-ONLY¬~~`,\n}\n"
        "cjs.initialFeeds['fixtures'] = {\n"
        f"            data: `{fixtures_feed}`,\n"
        "            allEventsCount: 3,\n"
        "}\n</script></html>"
    )
    return page.encode("utf-8")


# MADE UP. Odd values on purpose: spaces around a value, upper case, leading zeros, an empty
# value, a second `÷` inside a value, a repeated key, missing keys, two markers and a title record.
MADE_UP_FEED = (
    "SA÷1¬~ZA÷MADE UP: LEAGUE¬ZE÷madeup¬~"
    "AA÷m-001¬AD÷0001700000000¬ADE÷ 1700000000 ¬AB÷1¬AC÷1¬CR÷1¬ER÷Round 1¬"
    "AE÷Home FC¬FH÷ home fc ¬CX÷HOME FC¬PX÷pxA¬WM÷hom¬WU÷home-fc¬JA÷ja1¬"
    "AF÷Away: United¬FK÷Away÷United¬PY÷pyB¬WN÷awa¬WV÷away-united¬JB÷jb2¬ZZ÷ignored¬~"
    "ZA÷MADE UP ROUND TITLE¬~"
    "AA÷m-002¬AD÷1700003600¬ER÷Round 1¬AE÷¬AF÷B¬~"
    "AA÷m-003¬AB÷3¬AB÷9¬AD÷42¬~~"
)


def test_a_made_up_page_keeps_every_value_exactly_and_counts_the_markers() -> None:
    result = read_raw_fixture_entries(_response(_made_up_page(MADE_UP_FEED)))
    assert result.entries == (
        RawFixtureEntry(
            position=0,
            aa="m-001",
            ad="0001700000000",
            ade=" 1700000000 ",
            ab="1",
            ac="1",
            cr="1",
            er="Round 1",
            ae="Home FC",
            fh=" home fc ",
            cx="HOME FC",
            px="pxA",
            wm="hom",
            wu="home-fc",
            ja="ja1",
            af="Away: United",
            fk="Away÷United",
            py="pyB",
            wn="awa",
            wv="away-united",
            jb="jb2",
        ),
        RawFixtureEntry(
            position=1,
            aa="m-002",
            ad="1700003600",
            ade=None,
            ab=None,
            ac=None,
            cr=None,
            er="Round 1",
            ae="",
            fh=None,
            cx=None,
            px=None,
            wm=None,
            wu=None,
            ja=None,
            af="B",
            fk=None,
            py=None,
            wn=None,
            wv=None,
            jb=None,
        ),
        RawFixtureEntry(
            position=2,
            aa="m-003",
            ad="42",
            ade=None,
            ab="3",
            ac=None,
            cr=None,
            er=None,
            ae=None,
            fh=None,
            cx=None,
            px=None,
            wm=None,
            wu=None,
            ja=None,
            af=None,
            fk=None,
            py=None,
            wn=None,
            wv=None,
            jb=None,
        ),
    )
    # SA, the first ZA header and the ZA round title: three markers. The empty records at the
    # end of the feed are nothing and are not counted.
    assert result.skipped_markers == 3


def test_only_the_fixtures_feed_is_read() -> None:
    result = read_raw_fixture_entries(_response(_made_up_page(MADE_UP_FEED)))
    ids = [entry.aa for entry in result.entries]
    assert ids == ["m-001", "m-002", "m-003"]
    assert "SUMMARY-ONLY" not in ids and "RESULT-ONLY" not in ids


def test_a_feed_with_markers_and_no_match_is_a_valid_empty_result() -> None:
    result = read_raw_fixture_entries(_response(_made_up_page("SA÷1¬~ZA÷MADE UP¬~~")))
    assert result == RawFixtureEntries(entries=(), skipped_markers=2)


def test_every_entry_text_stays_text() -> None:
    result = read_raw_fixture_entries(_response(_made_up_page(MADE_UP_FEED)))
    first = result.entries[0]
    assert isinstance(first.ad, str) and first.ad == "0001700000000"
    assert isinstance(first.position, int)


@pytest.mark.parametrize(
    ("what", "body"),
    [
        pytest.param("empty body", b"", id="empty"),
        pytest.param("not text", b"\xff\xfe\x00\x01 " + SECRET.encode(), id="binary"),
        pytest.param("no feed", f"<html>{SECRET} no feeds here</html>".encode(), id="no-feed"),
        pytest.param(
            "other feeds only",
            f'cjs.initialFeeds["summary-fixtures"] = {{ data: `SA÷1¬~AA÷{SECRET}¬~` }}'.encode(),
            id="no-fixtures-feed",
        ),
        pytest.param(
            "marker without data",
            f"cjs.initialFeeds['fixtures'] = {{ {SECRET} }}".encode(),
            id="no-data",
        ),
        pytest.param(
            "data never ends",
            f"cjs.initialFeeds['fixtures'] = {{ data: `SA÷1¬~AA÷{SECRET}¬".encode(),
            id="no-end",
        ),
        pytest.param(
            "invalid UTF-8 in the feed",
            b"cjs.initialFeeds['fixtures'] = { data: `SA\xc3\xb7" + b"1\xff\xfe " + SECRET.encode(),
            id="bad-utf8-no-end",
        ),
        pytest.param(
            "invalid UTF-8 in a closed feed",
            b"cjs.initialFeeds['fixtures'] = { data: `SA\xc3\xb71\xc2\xac~AA\xc3\xb7\xff"
            + SECRET.encode()
            + b"` }",
            id="bad-utf8",
        ),
        pytest.param(
            "no field in the feed",
            f"cjs.initialFeeds['fixtures'] = {{ data: `{SECRET} has no fields` }}".encode(),
            id="no-fields",
        ),
    ],
)
def test_an_unrecognised_structure_raises_the_format_error_without_the_body(
    what: str, body: bytes
) -> None:
    with pytest.raises(SourceFormatError) as info:
        read_raw_fixture_entries(_response(body))
    error = info.value
    assert error.source is Source.FLASHSCORE, what
    assert error.message.strip()
    for shown in (str(error), error.message, repr(error), repr(error.args)):
        assert SECRET not in shown, what
        assert "AA÷" not in shown and "SA÷" not in shown, what
    assert error.__cause__ is None, what


def test_the_result_cannot_be_changed() -> None:
    result = read_raw_fixture_entries(_response(_made_up_page(MADE_UP_FEED)))
    assert isinstance(result.entries, tuple)
    with pytest.raises(FrozenInstanceError):
        result.skipped_markers = 0  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        result.entries[0].aa = "changed"  # type: ignore[misc]


def test_a_large_made_up_feed_is_read_in_order() -> None:
    count = 20_000
    records = "".join(f"AA÷id{n}¬AD÷{n}¬ER÷Round {n % 38}¬~" for n in range(count))
    result = read_raw_fixture_entries(_response(_made_up_page("SA÷1¬~ZA÷MADE UP¬~" + records)))
    assert len(result.entries) == count and result.skipped_markers == 2
    assert [entry.position for entry in result.entries] == list(range(count))
    assert result.entries[0].aa == "id0" and result.entries[-1].aa == f"id{count - 1}"


def test_a_long_feed_without_separators_is_one_marker_and_does_not_hang() -> None:
    feed = "ZA÷" + "¬÷" * 1_000_000
    result = read_raw_fixture_entries(_response(_made_up_page(feed)))
    assert result == RawFixtureEntries(entries=(), skipped_markers=1)


class _FailingFetcher:
    """A fetcher that fails the test if it is ever called."""

    def __init__(self) -> None:
        self.calls = 0

    async def fetch(self, request: FetchRequest) -> RawResponse:
        self.calls += 1
        raise AssertionError("the reader must never fetch anything")

    async def aclose(self) -> None:
        return None


def test_the_reader_never_touches_the_network() -> None:
    # The reader takes no fetcher, so this proves two things: a fetcher that fails if called is
    # never called, and no socket is opened or resolved while the reader runs.
    fetcher = _FailingFetcher()
    body = _made_up_page(MADE_UP_FEED)
    with (
        patch.object(socket, "socket", side_effect=AssertionError("network used")),
        patch.object(socket, "getaddrinfo", side_effect=AssertionError("network used")),
        patch.object(socket, "create_connection", side_effect=AssertionError("network used")),
    ):
        result = read_raw_fixture_entries(_response(body))
    assert len(result.entries) == 3
    assert fetcher.calls == 0


@pytest.mark.parametrize("league_key", REAL)
def test_real_sample_entry_count_equals_an_independent_count(league_key: str) -> None:
    _skip_without_sample(league_key)
    body = _sample_path(league_key).read_bytes()
    result = read_raw_fixture_entries(_response(body))
    feed = _real_feed_text(league_key)
    # Two separate simple counts of the same feed: match-id keys and kickoff keys.
    assert feed.count("~AA÷") == feed.count("¬AD÷") == len(re.findall(r"~AA÷[^¬~]+¬", feed))
    assert len(result.entries) == feed.count("~AA÷")
    # The count made in step 1 and written in docs/BUILD_LOG.md.
    assert len(result.entries) == CHOSEN[league_key][1]


@pytest.mark.parametrize("league_key", REAL)
def test_real_sample_entries_are_in_source_order_with_the_raw_values(league_key: str) -> None:
    _skip_without_sample(league_key)
    result = read_raw_fixture_entries(_response(_sample_path(league_key).read_bytes()))
    feed = _real_feed_text(league_key)
    entries = result.entries
    assert [entry.position for entry in entries] == list(range(len(entries)))
    ids = re.findall(r"~AA÷([^¬~]*)¬", feed)
    assert [entry.aa for entry in entries] == ids
    assert len(set(ids)) == len(ids)
    assert [entry.ad for entry in entries] == re.findall(r"¬AD÷([^¬~]*)¬", feed)
    assert [entry.er for entry in entries] == re.findall(r"¬ER÷([^¬~]*)¬", feed)
    assert [entry.ae for entry in entries] == re.findall(r"¬AE÷([^¬~]*)¬", feed)
    assert [entry.af for entry in entries] == re.findall(r"¬AF÷([^¬~]*)¬", feed)
    assert [entry.px for entry in entries] == re.findall(r"¬PX÷([^¬~]*)¬", feed)
    assert [entry.py for entry in entries] == re.findall(r"¬PY÷([^¬~]*)¬", feed)
    # Observed in the samples: every listed key is present in every record.
    for entry in entries:
        assert None not in (entry.ad, entry.ade, entry.ab, entry.ac, entry.cr, entry.er)
        assert None not in (entry.ae, entry.fh, entry.cx, entry.px, entry.wm, entry.wu, entry.ja)
        assert None not in (entry.af, entry.fk, entry.py, entry.wn, entry.wv, entry.jb)


@pytest.mark.parametrize("league_key", REAL)
def test_real_sample_skips_the_two_header_records(league_key: str) -> None:
    _skip_without_sample(league_key)
    result = read_raw_fixture_entries(_response(_sample_path(league_key).read_bytes()))
    # Observed in the samples: the feed starts with `SA÷1` and the league header `ZA÷`.
    assert _real_feed_text(league_key).startswith("SA÷1¬~ZA÷")
    assert result.skipped_markers == 2


@pytest.mark.parametrize("league_key", REAL)
def test_real_sample_reading_twice_gives_the_same_result(league_key: str) -> None:
    _skip_without_sample(league_key)
    response = _response(_sample_path(league_key).read_bytes())
    assert read_raw_fixture_entries(response) == read_raw_fixture_entries(response)


@pytest.mark.parametrize("league_key", REAL)
async def test_real_sample_through_the_replay_fetcher(league_key: str) -> None:
    _skip_without_sample(league_key)
    file_name, expected = CHOSEN[league_key]
    fetcher = ReplayFetcher(FIXTURES, Source.FLASHSCORE, ReplaySelection(file_name=file_name))
    request = FetchRequest(source=Source.FLASHSCORE, url=build_fixtures_url(league_key))
    response = await fetcher.fetch(request)
    await fetcher.aclose()
    result = read_raw_fixture_entries(response)
    assert len(result.entries) == expected
    assert result.skipped_markers == 2
