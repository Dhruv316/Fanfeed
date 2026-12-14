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


# ---------------------------------------------------------------------------------------------
# A07 step 4: every chosen real sample, and entries checked by hand.
# ---------------------------------------------------------------------------------------------


# `fixtures_*.html` files that are NOT a league fixtures page (A10 step 1): the all-football
# "yesterday" page, labelled `fixtures` when it was saved. It is named one by one on purpose, so
# that any other new page still has to be chosen or listed here.
NOT_LEAGUE_PAGES = {"fixtures_finished_20261213-205659.html"}


def test_the_chosen_samples_are_every_fixtures_page_of_both_leagues() -> None:
    # No chosen sample may be left out: both leagues are listed, and every `fixtures_*.html` page
    # that sits in the samples folder is one of the chosen files.
    if not SAMPLES.is_dir():
        pytest.skip("tests/fixtures/flashscore is absent")
    assert set(CHOSEN) == {PREMIER_LEAGUE_KEY, LA_LIGA_KEY}
    present = {path.name for path in SAMPLES.glob("fixtures_*.html")} - NOT_LEAGUE_PAGES
    if not present:
        pytest.skip("no real fixtures page is present in tests/fixtures/flashscore")
    assert present == {name for name, _count in CHOSEN.values()}


def _expected(
    position: int,
    match_id: str,
    kickoff: str,
    round_label: str,
    home: tuple[str, str, str, str, str],
    away: tuple[str, str, str, str, str],
) -> RawFixtureEntry:
    """The entry as written in the sample. `home` and `away` are (name, team id, code, slug, J id).

    Where the sample shows the same text in several keys (AD and ADE, AB and AC and CR, the name in
    AE and FH and CX, the name in AF and FK) it was read in each key of the record; the shared
    value is only written once here to keep the test short.
    """
    home_name, home_id, home_code, home_slug, home_j = home
    away_name, away_id, away_code, away_slug, away_j = away
    return RawFixtureEntry(
        position=position,
        aa=match_id,
        ad=kickoff,
        ade=kickoff,
        ab="1",
        ac="1",
        cr="1",
        er=round_label,
        ae=home_name,
        fh=home_name,
        cx=home_name,
        px=home_id,
        wm=home_code,
        wu=home_slug,
        ja=home_j,
        af=away_name,
        fk=away_name,
        py=away_id,
        wn=away_code,
        wv=away_slug,
        jb=away_j,
    )


# Every value below was read by eye from the raw text of the real sample, not taken from the
# reader. Where: the sample file named in each comment. The page has the `fixtures` feed on line
# 922 (marker `cjs.initialFeeds['fixtures']` on line 921; the whole feed is one line). "Entry N"
# is the N-th match record of that feed, counted from 0 (records starting `AA÷`, after the two
# records `SA÷1` and `ZA÷...`); "offset" is the character offset of `AA÷` from the first character
# after the opening backtick.
HAND_CHECKED = {
    PREMIER_LEAGUE_KEY: (
        # fixtures_na_20261129-091451.html, entry 0 (first), offset 261: Everton v Liverpool.
        _expected(
            0,
            "U5EV20Ls",
            "1795953600",
            "Round 12",
            ("Everton", "KluSTr9s", "EVE", "everton", "CrwBgL1E"),
            ("Liverpool", "lId4TMwf", "LIV", "liverpool", "K8tJiaWQ"),
        ),
        # Same file, entry 1, offset 1488: Brighton v Newcastle. The away slug is `newcastle-utd`
        # while the name is `Newcastle`.
        _expected(
            1,
            "6TzEpJ5D",
            "1795961100",
            "Round 12",
            ("Brighton", "2XrRecc3", "BHA", "brighton", "lU7xh8Q9"),
            ("Newcastle", "p6ahwuwJ", "NEW", "newcastle-utd", "KGU9ZaAr"),
        ),
        # Same file, entry 55 (middle), offset 42896: Crystal Palace v Arsenal. A two-word name.
        _expected(
            55,
            "GEQx986L",
            "1798398000",
            "Round 17",
            ("Crystal Palace", "AovF1Mia", "CRY", "crystal-palace", "j3sqS9rK"),
            ("Arsenal", "hA1Zm19f", "ARS", "arsenal", "MoYEMm6s"),
        ),
        # Same file, entry 108 (second to last), offset 71629: Newcastle v Brighton.
        _expected(
            108,
            "biuwrlLl",
            "1801321200",
            "Round 23",
            ("Newcastle", "p6ahwuwJ", "NEW", "newcastle-utd", "E9SLwVI5"),
            ("Brighton", "2XrRecc3", "BHA", "brighton", "K6VTy9mI"),
        ),
        # Same file, entry 109 (last), offset 72177: Chelsea v Nottingham. After it the feed holds
        # only the empty records of its end.
        _expected(
            109,
            "Y7dcVAyq",
            "1801330200",
            "Round 23",
            ("Chelsea", "4fGZN2oK", "CHE", "chelsea", "h2n1EEkf"),
            ("Nottingham", "UsushcZr", "NOT", "nottingham", "0Sk9ChK6"),
        ),
    ),
    LA_LIGA_KEY: (
        # fixtures_na_20261130-202219.html, entry 0 (first), offset 259: Real Sociedad v Real
        # Madrid. Round 23 on the first line, a date months before the rest of Round 23.
        _expected(
            0,
            "SYXHE5ln",
            "1796234400",
            "Round 23",
            ("Real Sociedad", "jNvak2f3", "RSO", "real-sociedad", "0AtwzTal"),
            ("Real Madrid", "W8mj7MDD", "RMA", "real-madrid", "8zpoY6U0"),
        ),
        # Same file, entry 1, offset 1501: Barcelona v Atl. Madrid (the name has a full stop).
        _expected(
            1,
            "4v9a9AC6",
            "1796243400",
            "Round 23",
            ("Barcelona", "SKbpVP5K", "BAR", "barcelona", "MPA4YFOq"),
            ("Atl. Madrid", "jaarqpLQ", "ATM", "atl-madrid", "UkECWggd"),
        ),
        # Same file, entry 60 (middle), offset 34136: Rayo Vallecano v Sevilla.
        _expected(
            60,
            "pGggprMt",
            "1800201600",
            "Round 20",
            ("Rayo Vallecano", "8bcjFy6O", "RAY", "rayo-vallecano", "vmdl84hl"),
            ("Sevilla", "h8oAv4Ts", "SEV", "sevilla", "ppad6rN0"),
        ),
        # Same file, entry 119 (last), offset 58509: Real Sociedad v Elche. The same home team
        # (id jNvak2f3) as entry 0, with a different `JA` value.
        _expected(
            119,
            "GWTmfgPh",
            "1803830400",
            "Round 26",
            ("Real Sociedad", "jNvak2f3", "RSO", "real-sociedad", "2gssBep2"),
            ("Elche", "4jl02tPF", "ELC", "elche", "8jUSYbx9"),
        ),
    ),
}
HAND_CHECKED_PARAMS = [pytest.param(key, id=key) for key in sorted(HAND_CHECKED)]


@pytest.mark.parametrize("league_key", HAND_CHECKED_PARAMS)
def test_real_sample_entries_checked_by_hand(league_key: str) -> None:
    _skip_without_sample(league_key)
    result = read_raw_fixture_entries(_response(_sample_path(league_key).read_bytes()))
    expected = HAND_CHECKED[league_key]
    assert len(expected) >= 3
    # At least one from the start and one from the end of the sample.
    assert expected[0].position == 0
    assert expected[-1].position == len(result.entries) - 1
    for entry in expected:
        assert result.entries[entry.position] == entry


@pytest.mark.parametrize("league_key", REAL)
def test_real_sample_hand_checked_entries_sit_at_the_hand_read_offsets(league_key: str) -> None:
    # The hand-read position of each entry in the sample text (not the reader's order): the
    # records before an `AA÷` id, counted with a plain count, give the entry number.
    _skip_without_sample(league_key)
    feed = _real_feed_text(league_key)
    for entry in HAND_CHECKED[league_key]:
        at = feed.index(f"~AA÷{entry.aa}¬")
        assert feed[:at].count("~AA÷") == entry.position
        assert feed.count(f"AA÷{entry.aa}¬") == 1


@pytest.mark.parametrize("league_key", REAL)
def test_real_sample_reading_never_touches_the_network(league_key: str) -> None:
    # The same guard as the made-up test, for the real page of each league.
    _skip_without_sample(league_key)
    body = _sample_path(league_key).read_bytes()
    fetcher = _FailingFetcher()
    with (
        patch.object(socket, "socket", side_effect=AssertionError("network used")),
        patch.object(socket, "getaddrinfo", side_effect=AssertionError("network used")),
        patch.object(socket, "create_connection", side_effect=AssertionError("network used")),
    ):
        result = read_raw_fixture_entries(_response(body))
    assert len(result.entries) == CHOSEN[league_key][1]
    assert fetcher.calls == 0
