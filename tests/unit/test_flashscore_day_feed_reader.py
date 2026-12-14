"""Flashscore raw day feed reader (A10 step 3). Offline: nothing here touches the network.

Two kinds of input:
- the REAL day feed samples in tests/fixtures/flashscore (read only; a test is skipped, with a
  reason, when a sample is absent). Counts are checked against counts made by plain string
  methods on the raw text, not by the reader's logic. The expected values of the hand-checked
  matches were READ FROM THE RAW SAMPLE TEXT by the author (record numbers below count the
  records of `text.split("~")` from 0, so `rec 187` is the 188th piece), not copied from the
  reader's output;
- text that is MADE UP in this file (never saved under tests/fixtures). It proves how the reader
  treats values, sections and markers, and says nothing about the real site.
"""

import socket
import time
import tracemalloc
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.flashscore.config import (
    FLASHSCORE_FIXTURES_CONFIG,
    LA_LIGA_KEY,
    PREMIER_LEAGUE_KEY,
)
from fanfeed.sources.flashscore.day_feed_reader import (
    RawDayFeed,
    RawDayFeedMatch,
    RawDayFeedTournament,
    read_raw_day_feed,
    select_matches_for_league,
)
from fanfeed.sources.flashscore.fixtures_reader import read_raw_fixture_entries
from fanfeed.sources.flashscore.live_status_config import build_live_tab_day_feed_url
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
SAMPLES = FIXTURES / "flashscore"
LIVE_TAB = "live_list_live_20261213-153824.txt"
FINISHED_TAB = "fixtures_finished_20261213-205701.txt"
# BUILD_LOG ("Flashscore day feed: where the fields sit"): both feeds hold 252 sections and 953
# matches, EPL 5 matches and La Liga 4 matches.
SAMPLE_FILES = [
    pytest.param(LIVE_TAB, id="live-tab"),
    pytest.param(FINISHED_TAB, id="finished-tab"),
]
EXPECTED_MATCHES = 953
EXPECTED_SECTIONS = 252
EXPECTED_PER_LEAGUE = {PREMIER_LEAGUE_KEY: 5, LA_LIGA_KEY: 4}
FETCHED_AT = datetime(2026, 12, 13, 16, 0, tzinfo=UTC)
SECRET = "SECRET-BODY-TOKEN-4711"
EPL = ("ENGLAND: EPL", "dYlOSQOD", "SY30SsKF", "CfoA8Dmm", "England", "/football/england/epl/")
LALIGA = ("SPAIN: LaLiga", "QVmLl54o", "QeI1Oeyi", "dWdJXP6U", "Spain", "/football/spain/laliga/")


def _skip_without(name: str) -> None:
    if not (SAMPLES / name).is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/flashscore")


def _response(body: bytes) -> RawResponse:
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/day-feed",
        status=200,
        headers={"content-type": "text/plain"},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def _read_sample(name: str) -> RawDayFeed:
    _skip_without(name)
    return read_raw_day_feed(_response((SAMPLES / name).read_bytes()))


def _text(name: str) -> str:
    return (SAMPLES / name).read_text(encoding="utf-8")


def _tournament_values(tournament: RawDayFeedTournament | None) -> tuple[str | None, ...]:
    assert tournament is not None
    return (
        tournament.za,
        tournament.zee,
        tournament.ze,
        tournament.zc,
        tournament.zy,
        tournament.zl,
    )


def _independent_league_count(text: str, tournament_id: str, stage_id: str) -> int:
    """Matches in the sections with this ZE and ZC, counted by cutting the text at `~ZA÷`."""
    total = 0
    for chunk in text.split("~ZA÷")[1:]:
        header = chunk.split("~", 1)[0]
        if f"¬ZE÷{tournament_id}¬" in header and f"¬ZC÷{stage_id}¬" in header:
            total += chunk.count("~AA÷")
    return total


# ---------------------------------------------------------------------------------------------
# MADE UP input
# ---------------------------------------------------------------------------------------------
# MADE UP. Odd values on purpose: spaces, leading zeros, an empty value, a second `÷` inside a
# value, a repeated key, repeated AS and AZ, keys in another order, a section without matches at
# the end, and three non-match markers (`SA`, `QA`, `A1`).
MADE_UP_FEED = (
    "SA÷1¬~ZA÷MADE UP: ONE¬ZEE÷zee1¬ZE÷zeA¬ZC÷zcA¬ZY÷Land¬ZL÷/made/up/¬~"
    "AA÷m-001¬AD÷0001700000000¬ADE÷ 1700000000 ¬AB÷2¬CR÷2¬AC÷ 13¬AI÷y¬AO÷1700000900¬"
    "AE÷Home FC¬AS÷1¬AZ÷0¬AG÷03¬AT÷3¬BC÷1¬AF÷Away: United¬AH÷ 1¬AU÷1¬BD÷0¬AS÷2¬ZZ÷ignored¬~"
    "AA÷m-002¬AF÷B÷b¬AE÷¬~"
    "QA÷1¬QB÷x¬QC÷1|¬~"
    "ZA÷MADE UP: TWO¬ZE÷zeB¬~"
    "AA÷m-003¬AB÷3¬AB÷9¬AM÷Postponed¬~"
    "ZA÷MADE UP: EMPTY¬~~"
    "A1÷hash¬~"
)


def test_a_made_up_feed_keeps_every_value_exactly() -> None:
    result = read_raw_day_feed(_response(MADE_UP_FEED.encode("utf-8")))
    one = RawDayFeedTournament(
        position=0, za="MADE UP: ONE", zee="zee1", ze="zeA", zc="zcA", zy="Land", zl="/made/up/"
    )
    two = RawDayFeedTournament(
        position=1, za="MADE UP: TWO", zee=None, ze="zeB", zc=None, zy=None, zl=None
    )
    empty = RawDayFeedTournament(
        position=2, za="MADE UP: EMPTY", zee=None, ze=None, zc=None, zy=None, zl=None
    )
    assert result.tournaments == (one, two, empty)
    assert result.matches == (
        RawDayFeedMatch(
            position=0,
            tournament=one,
            aa="m-001",
            ae="Home FC",
            af="Away: United",
            ad="0001700000000",
            ade=" 1700000000 ",
            ab="2",
            ac=" 13",
            cr="2",
            ai="y",
            ao="1700000900",
            am=None,
            ag="03",
            ah=" 1",
            at="3",
            au="1",
            bc="1",
            bd="0",
            as_values=("1", "2"),
            az_values=("0",),
        ),
        RawDayFeedMatch(
            position=1,
            tournament=one,
            aa="m-002",
            ae="",
            af="B÷b",
            ad=None,
            ade=None,
            ab=None,
            ac=None,
            cr=None,
            ai=None,
            ao=None,
            am=None,
            ag=None,
            ah=None,
            at=None,
            au=None,
            bc=None,
            bd=None,
            as_values=(),
            az_values=(),
        ),
        RawDayFeedMatch(
            position=2,
            tournament=two,
            aa="m-003",
            ae=None,
            af=None,
            ad=None,
            ade=None,
            ab="3",
            ac=None,
            cr=None,
            ai=None,
            ao=None,
            am="Postponed",
            ag=None,
            ah=None,
            at=None,
            au=None,
            bc=None,
            bd=None,
            as_values=(),
            az_values=(),
        ),
    )
    # `SA`, `QA` and `A1` are the markers; the empty records (`~~`) are nothing.
    assert result.skipped_markers == 3


def test_a_made_up_match_before_any_section_has_no_tournament() -> None:
    result = read_raw_day_feed(_response("SA÷1¬~AA÷m-9¬AE÷X¬~ZA÷T¬~".encode()))
    assert [match.tournament for match in result.matches] == [None]
    assert len(result.tournaments) == 1


def test_a_feed_with_sections_and_no_match_is_a_valid_empty_result() -> None:
    result = read_raw_day_feed(_response("SA÷1¬~ZA÷T¬ZE÷x¬~~".encode()))
    assert result.matches == ()
    assert len(result.tournaments) == 1
    assert result.skipped_markers == 1


def test_the_result_cannot_be_changed() -> None:
    result = read_raw_day_feed(_response(MADE_UP_FEED.encode()))
    with pytest.raises(FrozenInstanceError):
        result.skipped_markers = 0  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        result.matches[0].aa = "other"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        result.tournaments[0].za = "other"  # type: ignore[misc]
    assert isinstance(result.matches, tuple)
    assert isinstance(result.matches[0].as_values, tuple)


def test_matches_of_one_section_share_the_one_section_object() -> None:
    result = read_raw_day_feed(_response(MADE_UP_FEED.encode()))
    assert result.matches[0].tournament is result.matches[1].tournament
    assert result.matches[0].tournament is result.tournaments[0]


@pytest.mark.parametrize(
    ("what", "body"),
    [
        pytest.param("empty", b"", id="empty"),
        pytest.param("not text", b"\xff\xfe\x00\x01 " + SECRET.encode(), id="binary"),
        pytest.param("html", f"<html>{SECRET} no feed here</html>".encode(), id="html"),
        pytest.param("json", ('{"token": "' + SECRET + '"}').encode(), id="json"),
        pytest.param("markers only", f"SA÷1¬~QA÷{SECRET}¬~A1÷h¬~".encode(), id="markers-only"),
        pytest.param(
            "bad utf-8 after a good start",
            b"SA\xc3\xb71\xc2\xac~ZA\xc3\xb7T\xff\xfe " + SECRET.encode(),
            id="bad-utf8-late",
        ),
    ],
)
def test_an_unrecognised_structure_raises_the_format_error_without_the_body(
    what: str, body: bytes
) -> None:
    with pytest.raises(SourceFormatError) as caught:
        read_raw_day_feed(_response(body))
    error = caught.value
    assert error.source is Source.FLASHSCORE
    shown = f"{error!s} {error!r} {error.args!r}"
    assert SECRET not in shown, what
    assert "format" in str(error)
    # The decode error holds a piece of the body, so it must not hang on our error.
    assert error.__cause__ is None
    assert error.__context__ is None


class _FailingFetcher:
    """A fetcher that fails if it is ever called."""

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
    body = MADE_UP_FEED.encode()
    with (
        patch.object(socket, "socket", side_effect=AssertionError("network used")),
        patch.object(socket, "getaddrinfo", side_effect=AssertionError("network used")),
        patch.object(socket, "create_connection", side_effect=AssertionError("network used")),
    ):
        result = read_raw_day_feed(_response(body))
    assert len(result.matches) == 3
    assert fetcher.calls == 0


def test_a_large_made_up_feed_without_separators_does_not_hang() -> None:
    body = ("÷" * 2_000_000).encode()
    started = time.perf_counter()
    with pytest.raises(SourceFormatError):
        read_raw_day_feed(_response(body))
    assert time.perf_counter() - started < 5.0


def test_a_large_made_up_feed_is_read_in_order() -> None:
    rows = "".join(f"AA÷id{n}¬AE÷h{n}¬AF÷a{n}¬~" for n in range(20_000))
    result = read_raw_day_feed(_response(f"SA÷1¬~ZA÷T¬ZE÷e¬ZC÷c¬~{rows}".encode()))
    assert [match.position for match in result.matches] == list(range(20_000))
    assert result.matches[19_999].aa == "id19999"


def test_the_league_helper_selects_exactly_the_matches_of_the_right_sections() -> None:
    # MADE UP sections that use the real A07 ids, in a mixed order, plus decoys that match only one
    # of the two ids or only the name.
    epl = FLASHSCORE_FIXTURES_CONFIG.league(PREMIER_LEAGUE_KEY)
    feed = (
        "SA÷1¬~ZA÷X: First¬ZE÷SY30SsKF¬ZC÷CfoA8Dmm¬~AA÷e1¬~AA÷e2¬~"
        "ZA÷X: Other¬ZE÷other¬ZC÷CfoA8Dmm¬~AA÷d1¬~"
        "ZA÷ENGLAND: EPL¬ZE÷SY30SsKF¬ZC÷another¬~AA÷d2¬~"
        "ZA÷X: Third¬ZE÷SY30SsKF¬ZC÷CfoA8Dmm¬~AA÷e3¬~"
        "ZA÷X: La Liga¬ZE÷QeI1Oeyi¬ZC÷dWdJXP6U¬~AA÷l1¬~"
    )
    result = read_raw_day_feed(_response(feed.encode()))
    picked = select_matches_for_league(result.matches, epl)
    assert [match.aa for match in picked] == ["e1", "e2", "e3"]
    assert [match.position for match in picked] == [0, 1, 4]
    laliga = FLASHSCORE_FIXTURES_CONFIG.league(LA_LIGA_KEY)
    assert [m.aa for m in select_matches_for_league(result.matches, laliga)] == ["l1"]
    assert select_matches_for_league((), epl) == ()


# ---------------------------------------------------------------------------------------------
# REAL samples
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", SAMPLE_FILES)
def test_real_sample_counts_equal_independent_counts(name: str) -> None:
    result = _read_sample(name)
    text = _text(name)
    # The step 1 study counted `~AA÷` and `~ZA÷` in the raw text; so does this.
    assert text.count("~AA÷") == EXPECTED_MATCHES
    assert text.count("~ZA÷") == EXPECTED_SECTIONS
    assert len(result.matches) == text.count("~AA÷")
    assert len(result.tournaments) == text.count("~ZA÷")
    # The other non-empty records are `SA÷1` (first), `QA÷...` and `A1÷...` (last): three.
    assert text.startswith("SA÷1¬~ZA÷")
    assert text.count("~QA÷") == 1
    assert text.count("~A1÷") == 1
    assert result.skipped_markers == 3
    # Every match id is unique, so no match sits in two sections (BUILD_LOG).
    assert len({match.aa for match in result.matches}) == EXPECTED_MATCHES


@pytest.mark.parametrize("name", SAMPLE_FILES)
@pytest.mark.parametrize("league_key", [PREMIER_LEAGUE_KEY, LA_LIGA_KEY])
def test_real_sample_league_selection_equals_the_independent_count(
    name: str, league_key: str
) -> None:
    result = _read_sample(name)
    league = FLASHSCORE_FIXTURES_CONFIG.league(league_key)
    picked = select_matches_for_league(result.matches, league)
    assert len(picked) == EXPECTED_PER_LEAGUE[league_key]
    assert len(picked) == _independent_league_count(
        _text(name), league.tournament_id, league.stage_id
    )
    assert all(_tournament_values(m.tournament)[2] == league.tournament_id for m in picked)


@pytest.mark.parametrize("name", SAMPLE_FILES)
def test_real_sample_entries_are_in_source_order_with_a_tournament(name: str) -> None:
    result = _read_sample(name)
    assert [match.position for match in result.matches] == list(range(EXPECTED_MATCHES))
    assert [t.position for t in result.tournaments] == list(range(EXPECTED_SECTIONS))
    ids_in_text = [part[3:11] for part in _text(name).split("~") if part.startswith("AA÷")]
    assert [match.aa for match in result.matches] == ids_in_text
    assert all(match.tournament is not None for match in result.matches)
    # Section order: a match never sits in an earlier section than the match before it.
    positions = [m.tournament.position for m in result.matches if m.tournament is not None]
    assert positions == sorted(positions)


@pytest.mark.parametrize("name", SAMPLE_FILES)
def test_real_sample_reading_twice_gives_the_same_result(name: str) -> None:
    _skip_without(name)
    response = _response((SAMPLES / name).read_bytes())
    assert read_raw_day_feed(response) == read_raw_day_feed(response)


@pytest.mark.parametrize("name", SAMPLE_FILES)
async def test_real_sample_through_the_replay_fetcher(name: str) -> None:
    _skip_without(name)
    fetcher = ReplayFetcher(FIXTURES, Source.FLASHSCORE, ReplaySelection(file_name=name))
    request = FetchRequest(source=Source.FLASHSCORE, url=build_live_tab_day_feed_url())
    response = await fetcher.fetch(request)
    await fetcher.aclose()
    assert len(read_raw_day_feed(response).matches) == EXPECTED_MATCHES


# --- matches checked by hand ------------------------------------------------------------------
# Read from the raw sample text (python `split("~")` record numbers, 0-based; match positions are
# the 0-based count of `AA÷` records before). Everything is text, as the sample has it.
# Live tab: live_list_live_20261213-153824.txt, EPL section = record 186 (section 51).
# Finished tab: fixtures_finished_20261213-205701.txt, same layout and record numbers.
def _match(
    position: int,
    tournament: tuple[str, str, str, str, str, str],
    aa: str,
    home: str,
    away: str,
    **raw: object,
) -> tuple[int, tuple[str, str, str, str, str, str], dict[str, object]]:
    expected: dict[str, object] = {
        "aa": aa,
        "ae": home,
        "af": away,
        "ade": raw.get("ad"),
        "ai": None,
        "ao": None,
        "am": None,
        "ag": None,
        "ah": None,
        "at": None,
        "au": None,
        "bc": None,
        "bd": None,
        "as_values": (),
        "az_values": (),
    }
    expected.update(raw)
    return position, tournament, expected


# Arsenal v Bournemouth: rec 187 of the live tab: `AA÷Op5wFtYI¬AD÷1797170400¬ADE÷1797170400¬AB÷2¬
# CR÷2¬AC÷13¬...¬AI÷y¬AO÷1797174169¬...¬AE÷Arsenal¬...¬AG÷4¬AT÷4¬BC÷3¬...¬AF÷Bournemouth¬AH÷1¬
# AU÷1¬BD÷0¬`.
LIVE_ARSENAL = _match(
    134,
    EPL,
    "Op5wFtYI",
    "Arsenal",
    "Bournemouth",
    ad="1797170400",
    ab="2",
    cr="2",
    ac="13",
    ai="y",
    ao="1797174169",
    ag="4",
    ah="1",
    at="4",
    au="1",
    bc="3",
    bd="0",
)
# Brighton v Everton: rec 188 of the live tab.
LIVE_BRIGHTON = _match(
    135,
    EPL,
    "lOdPxpQP",
    "Brighton",
    "Everton",
    ad="1797170400",
    ab="2",
    cr="2",
    ac="13",
    ai="y",
    ao="1797174273",
    ag="2",
    ah="1",
    at="2",
    au="1",
    bc="1",
    bd="1",
)
# Sunderland v Nottingham: rec 189 of the live tab (the feed says "Nottingham", not "Forest").
LIVE_SUNDERLAND = _match(
    136,
    EPL,
    "jHSjtJWH",
    "Sunderland",
    "Nottingham",
    ad="1797170400",
    ab="2",
    cr="2",
    ac="13",
    ai="y",
    ao="1797174296",
    ag="2",
    ah="2",
    at="2",
    au="2",
    bc="1",
    bd="1",
)
# Coventry v Aston Villa, not started: rec 190 of the live tab: only AA, AD, ADE, AB, CR, AC and
# the names. No AO, no scores, no AI.
LIVE_COVENTRY = _match(
    137,
    EPL,
    "pfreXNmm",
    "Coventry",
    "Aston Villa",
    ad="1797179400",
    ab="1",
    cr="1",
    ac="1",
)
# La Liga, first half: rec 855 of the live tab, Dep. A Coruna v Ath Bilbao (AC 12, AI y, no BC/BD).
LIVE_CORUNA = _match(
    664,
    LALIGA,
    "SOQJJNe2",
    "Dep. A Coruna",
    "Ath Bilbao",
    ad="1797174900",
    ab="2",
    cr="2",
    ac="12",
    ai="y",
    ao="1797175031",
    ag="0",
    ah="1",
    at="0",
    au="1",
)
# FIRST match of both feeds: rec 2, CR Belouizdad v Red Arrows, CAF Confederation Cup (section 0).
# Record: `...¬AS÷1¬AZ÷1¬GRA÷0¬AG÷4¬AT÷4¬BC÷2¬...¬AF÷Red Arrows (Zam)¬...¬AH÷0¬AU÷0¬BD÷0¬...`.
CAF = (
    "AFRICA: CAF Confederation Cup",
    "UF0IztbB",
    "QRU5HiiU",
    "pzfJi1f3",
    "Africa",
    "/football/africa/caf-confederation-cup/",
)
FIRST = _match(
    0,
    CAF,
    "juRdztr4",
    "CR Belouizdad (Alg)",
    "Red Arrows (Zam)",
    ad="1797102000",
    ab="3",
    cr="3",
    ac="3",
    ao="1797109157",
    ag="4",
    ah="0",
    at="4",
    au="0",
    bc="2",
    bd="0",
    as_values=("1",),
    az_values=("1",),
)
# LAST match of both feeds: rec 1205, Green Buffaloes v Mutondo Stars, Zambia Super League
# (the last section, number 251).
ZAMBIA = (
    "ZAMBIA: Super League",
    "QcPRi4on",
    "CYyO41LH",
    "IqxCLrT1",
    "Zambia",
    "/football/zambia/super-league/",
)
LAST = _match(
    952,
    ZAMBIA,
    "noXOS5yK",
    "Green Buffaloes",
    "Mutondo Stars",
    ad="1797166800",
    ab="3",
    cr="3",
    ac="3",
    ao="1797173795",
    ag="2",
    ah="1",
    at="2",
    au="1",
    bc="1",
    bd="1",
    as_values=("1",),
    az_values=("1",),
)
# Finished tab: Arsenal v Bournemouth, rec 187: AC 3, AO 1797177180, `AS÷1¬AZ÷1` once, no AI.
FIN_ARSENAL = _match(
    134,
    EPL,
    "Op5wFtYI",
    "Arsenal",
    "Bournemouth",
    ad="1797170400",
    ab="3",
    cr="3",
    ac="3",
    ao="1797177180",
    ag="4",
    ah="1",
    at="4",
    au="1",
    bc="3",
    bd="0",
    as_values=("1",),
    az_values=("1",),
)
# Finished tab: Sunderland v Nottingham, rec 189: `AS÷0¬AZ÷0` appears TWICE (once per team).
FIN_SUNDERLAND = _match(
    136,
    EPL,
    "jHSjtJWH",
    "Sunderland",
    "Nottingham",
    ad="1797170400",
    ab="3",
    cr="3",
    ac="3",
    ao="1797177352",
    ag="2",
    ah="2",
    at="2",
    au="2",
    bc="1",
    bd="1",
    as_values=("0", "0"),
    az_values=("0", "0"),
)
# Finished tab: Coventry v Aston Villa, rec 190, now ended 0-6; `AS÷2¬AZ÷2` once (away group).
FIN_COVENTRY = _match(
    137,
    EPL,
    "pfreXNmm",
    "Coventry",
    "Aston Villa",
    ad="1797179400",
    ab="3",
    cr="3",
    ac="3",
    ao="1797186317",
    ag="0",
    ah="6",
    at="0",
    au="6",
    bc="0",
    bd="4",
    as_values=("2",),
    az_values=("2",),
)
# Finished tab: Crystal Palace v Manchester Utd, rec 191: the key ORDER is odd: `AF÷Manchester Utd`,
# `AH`, `AU`, `BD` come BEFORE `AE÷Crystal Palace`, `AG`, `AT`, `BC`. AE is still the home name.
FIN_PALACE = _match(
    138,
    EPL,
    "hKo3V1Ia",
    "Crystal Palace",
    "Manchester Utd",
    ad="1797188400",
    ab="3",
    cr="3",
    ac="3",
    ao="1797195206",
    ag="2",
    ah="1",
    at="2",
    au="1",
    bc="1",
    bd="1",
    as_values=("1",),
    az_values=("1",),
)
# Finished tab, La Liga: rec 853, Betis v Racing Santander 1-1, `AS÷0¬AZ÷0` twice.
FIN_BETIS = _match(
    662,
    LALIGA,
    "fBSBLqRk",
    "Betis",
    "Racing Santander",
    ad="1797105600",
    ab="3",
    cr="3",
    ac="3",
    ao="1797112526",
    ag="1",
    ah="1",
    at="1",
    au="1",
    bc="1",
    bd="0",
    as_values=("0", "0"),
    az_values=("0", "0"),
)

HAND_CHECKED = [
    pytest.param(LIVE_TAB, LIVE_ARSENAL, id="live-arsenal-bournemouth"),
    pytest.param(LIVE_TAB, LIVE_BRIGHTON, id="live-brighton-everton"),
    pytest.param(LIVE_TAB, LIVE_SUNDERLAND, id="live-sunderland-nottingham"),
    pytest.param(LIVE_TAB, LIVE_COVENTRY, id="live-coventry-villa-not-started"),
    pytest.param(LIVE_TAB, LIVE_CORUNA, id="live-laliga-coruna-bilbao"),
    pytest.param(LIVE_TAB, FIRST, id="live-first-of-feed"),
    pytest.param(LIVE_TAB, LAST, id="live-last-of-feed"),
    pytest.param(FINISHED_TAB, FIRST, id="finished-first-of-feed"),
    pytest.param(FINISHED_TAB, LAST, id="finished-last-of-feed"),
    pytest.param(FINISHED_TAB, FIN_ARSENAL, id="finished-arsenal-bournemouth"),
    pytest.param(FINISHED_TAB, FIN_SUNDERLAND, id="finished-sunderland-nottingham"),
    pytest.param(FINISHED_TAB, FIN_COVENTRY, id="finished-coventry-villa"),
    pytest.param(FINISHED_TAB, FIN_PALACE, id="finished-palace-manutd-odd-key-order"),
    pytest.param(FINISHED_TAB, FIN_BETIS, id="finished-laliga-betis-racing"),
]


@pytest.mark.parametrize(("name", "case"), HAND_CHECKED)
def test_real_sample_hand_checked_match(
    name: str, case: tuple[int, tuple[str, ...], dict[str, object]]
) -> None:
    position, tournament, expected = case
    result = _read_sample(name)
    match = result.matches[position]
    assert match.position == position
    assert _tournament_values(match.tournament) == tournament
    for key, value in expected.items():
        assert getattr(match, key) == value, key


def test_the_hinted_finals_of_the_12th_are_in_neither_day_feed() -> None:
    # The task asked for Liverpool v Leeds and Fulham v Brentford from the finished feed. Neither
    # feed holds them (BUILD_LOG step 1): the only Liverpool, Fulham, Brentford, Leeds and Ipswich
    # entries are women's teams ("... W"). So they cannot be hand-checked; this test pins that.
    for name in (LIVE_TAB, FINISHED_TAB):
        _skip_without(name)
        text = _text(name)
        for team in ("Liverpool", "Leeds", "Fulham", "Brentford", "Ipswich Town", "Newcastle"):
            assert f"AE÷{team}¬" not in text, (name, team)
            assert f"AF÷{team}¬" not in text, (name, team)


def test_one_match_id_is_the_same_in_a_league_page_and_a_day_feed() -> None:
    # Read by hand. League page fixtures_na_20261129-091451.html (EPL fixtures, A07) holds the
    # record `AA÷Op5wFtYI¬AD÷1797170400¬...¬AE÷Arsenal¬...` (Arsenal v Bournemouth); the live tab
    # day feed holds `AA÷Op5wFtYI¬AD÷1797170400¬...¬AE÷Arsenal¬...` (rec 187).
    page_name = "fixtures_na_20261129-091451.html"
    _skip_without(page_name)
    _skip_without(LIVE_TAB)
    page_text = _text(page_name)
    assert "~AA÷Op5wFtYI¬AD÷1797170400¬" in page_text
    page_entries = read_raw_fixture_entries(_response((SAMPLES / page_name).read_bytes()))
    page_entry = next(entry for entry in page_entries.entries if entry.aa == "Op5wFtYI")
    day_match = _read_sample(LIVE_TAB).matches[134]
    assert (page_entry.aa, page_entry.ae, page_entry.af) == ("Op5wFtYI", "Arsenal", "Bournemouth")
    assert day_match.aa == page_entry.aa
    assert day_match.ae == page_entry.ae
    assert day_match.af == page_entry.af
    assert day_match.ad == page_entry.ad == "1797170400"


# --- speed and memory --------------------------------------------------------------------------
@pytest.mark.parametrize("name", SAMPLE_FILES)
def test_real_sample_time_and_memory_stay_far_below_the_host_limit(name: str) -> None:
    _skip_without(name)
    response = _response((SAMPLES / name).read_bytes())
    tracemalloc.start()
    started = time.perf_counter()
    try:
        result = read_raw_day_feed(response)
        seconds = time.perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert len(result.matches) == EXPECTED_MATCHES
    # Measured (BUILD_LOG, A10 step 3): about 2 MB and under 0.1 s. The limits are 100 MB and
    # 10 s: the host has 512 MB, and a slow shared CI machine cannot reach 10 s.
    assert peak < 100 * 1024 * 1024
    assert seconds < 10.0


@pytest.mark.parametrize("name", SAMPLE_FILES)
def test_the_real_sample_is_not_changed_by_reading_it(name: str) -> None:
    _skip_without(name)
    path = SAMPLES / name
    before = path.read_bytes()
    read_raw_day_feed(_response(before))
    assert path.read_bytes() == before
