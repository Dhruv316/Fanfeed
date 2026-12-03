"""Flashscore `parse_fixtures` (A07a part 4). Offline.

Real samples (tests/fixtures/flashscore, read only) are used where a test says so; each test that
needs one skips with a reason when it is absent. Everything marked MADE UP is invented test data
and proves nothing about the site. Expected values for the hand-checked records were read from
the raw `AA`, `AD`, `AB`, `AE`, `AF`, `PX`, `PY` fields of the sample with plain string methods
(not with the reader), and the UTC time was worked out with `date -u -d @<AD>`; the evidence that
`AD` is a UTC epoch is in docs/BUILD_LOG.md, "A07a part 2.1".
"""

import hashlib
import pickle
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.config import (
    FLASHSCORE_FIXTURES_CONFIG,
    LA_LIGA_KEY,
    PREMIER_LEAGUE_KEY,
    UnknownLeagueError,
)
from fanfeed.sources.flashscore.fields import FieldValueError, map_entry_fields
from fanfeed.sources.flashscore.fixtures_parser import FixtureEntryError, parse_fixtures
from fanfeed.sources.flashscore.fixtures_reader import read_raw_fixture_entries
from fanfeed.sources.flashscore.kickoff import kickoff_to_utc
from fanfeed.sources.flashscore.status_mapping import FIXTURE_STATUS_TABLE, map_raw_status
from fanfeed.sources.parsing import Parser, ParseResult, body_sha256
from fanfeed.sources.records import FixtureRecord

SAMPLES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "flashscore"
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
# Entry count of each `fixtures` feed, counted with `str.count("~AA÷")` on the text between the
# backticks after `cjs.initialFeeds['fixtures']` (a throwaway script, not the reader).
ENTRY_COUNT = {PREMIER_LEAGUE_KEY: 110, LA_LIGA_KEY: 120}
FETCHED_AT = datetime(2031, 5, 6, 7, 8, 9, tzinfo=UTC)  # MADE UP: proves no clock is read
LEAGUES = list(PAGES)

# Hand-checked records: (league, position, match id, home, home id, away, away id, kickoff UTC).
HAND_CHECKED = [
    # EPL page: raw values read from the sample; 1795953600 = 2026-11-29 12:00:00 UTC.
    (PREMIER_LEAGUE_KEY, 0, "U5EV20Ls", "Everton", "KluSTr9s", "Liverpool", "lId4TMwf", 1795953600),
    # 1795961100 = 2026-11-29 14:05:00 UTC.
    (
        PREMIER_LEAGUE_KEY,
        1,
        "6TzEpJ5D",
        "Brighton",
        "2XrRecc3",
        "Newcastle",
        "p6ahwuwJ",
        1795961100,
    ),
    # 1801330200 = 2027-01-30 17:30:00 UTC (last EPL entry).
    (
        PREMIER_LEAGUE_KEY,
        109,
        "Y7dcVAyq",
        "Chelsea",
        "4fGZN2oK",
        "Nottingham",
        "UsushcZr",
        1801330200,
    ),
    # La Liga page: 1796234400 = 2026-12-02 18:00:00 UTC.
    (
        LA_LIGA_KEY,
        0,
        "SYXHE5ln",
        "Real Sociedad",
        "jNvak2f3",
        "Real Madrid",
        "W8mj7MDD",
        1796234400,
    ),
    # 1796243400 = 2026-12-02 20:30:00 UTC.
    (LA_LIGA_KEY, 1, "4v9a9AC6", "Barcelona", "SKbpVP5K", "Atl. Madrid", "jaarqpLQ", 1796243400),
    # 1803830400 = 2027-02-28 16:00:00 UTC (last La Liga entry).
    (LA_LIGA_KEY, 119, "GWTmfgPh", "Real Sociedad", "jNvak2f3", "Elche", "4jl02tPF", 1803830400),
]
EXPECTED_UTC = {
    1795953600: datetime(2026, 11, 29, 12, 0, tzinfo=UTC),
    1795961100: datetime(2026, 11, 29, 14, 5, tzinfo=UTC),
    1801330200: datetime(2027, 1, 30, 17, 30, tzinfo=UTC),
    1796234400: datetime(2026, 12, 2, 18, 0, tzinfo=UTC),
    1796243400: datetime(2026, 12, 2, 20, 30, tzinfo=UTC),
    1803830400: datetime(2027, 2, 28, 16, 0, tzinfo=UTC),
}
# Raw status texts seen in the reader's entries of both pages: only `1` (BUILD_LOG, part 1).
DELIBERATELY_UNKNOWN_SEEN: frozenset[str] = frozenset()


def _raw(body: bytes, fetched_at: datetime = FETCHED_AT) -> RawResponse:
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://example.invalid/fixtures/",
        status=200,
        headers={},
        body=body,
        fetched_at=fetched_at,
        elapsed_ms=1,
    )


def _sample(league_key: str, fetched_at: datetime = FETCHED_AT) -> RawResponse:
    path = SAMPLES / PAGES[league_key]
    if not path.is_file():
        pytest.skip(f"real sample {path.name} is not in tests/fixtures/flashscore")
    return _raw(path.read_bytes(), fetched_at)


def _entry_text(
    match_id: str = "MADEUP01",
    kickoff: str | None = "1795953600",
    status: str | None = "1",
    home: str | None = "Home FC",
    away: str | None = "Away FC",
    home_id: str = "HOMEID01",
    away_id: str = "AWAYID01",
) -> str:
    parts = [f"AA÷{match_id}"]
    for key, value in (("AD", kickoff), ("AB", status), ("AE", home), ("AF", away)):
        if value is not None:
            parts.append(f"{key}÷{value}")
    parts += [f"PX÷{home_id}", f"PY÷{away_id}"]
    return "¬".join(parts) + "¬"


def _page(*entries: str) -> RawResponse:
    """MADE UP page in the shape of the samples (see the reader's module text)."""
    feed = "SA÷1¬~ZA÷MADE UP¬~" + "~".join(entries) + "~~"
    html = f"<script>cjs.initialFeeds['fixtures'] = {{\n data: `{feed}`,\n }}</script>"
    return _raw(html.encode())


def _parse(raw: RawResponse, league_key: str = PREMIER_LEAGUE_KEY) -> ParseResult[FixtureRecord]:
    return parse_fixtures(raw, league_key)


# ---- real samples: counts, invariants, hand-checked records -----------------------------------


@pytest.mark.parametrize("league_key", LEAGUES)
def test_record_count_equals_the_independent_count(league_key: str) -> None:
    raw = _sample(league_key)
    result = _parse(raw, league_key)
    assert len(result.records) == ENTRY_COUNT[league_key]
    text = raw.body.decode("utf-8")
    start = text.index("cjs.initialFeeds['fixtures']")
    feed = text[text.index("`", start) + 1 : text.index("`", text.index("`", start) + 1)]
    assert feed.count("~AA÷") == ENTRY_COUNT[league_key]


@pytest.mark.parametrize(
    ("league_key", "position", "match_id", "home", "home_id", "away", "away_id", "epoch"),
    HAND_CHECKED,
)
def test_records_checked_by_hand(
    league_key: str,
    position: int,
    match_id: str,
    home: str,
    home_id: str,
    away: str,
    away_id: str,
    epoch: int,
) -> None:
    record = _parse(_sample(league_key), league_key).records[position]
    assert record.match_id == match_id
    assert record.home_team_name == home
    assert record.home_source_team_id == home_id
    assert record.away_team_name == away
    assert record.away_source_team_id == away_id
    assert record.kickoff == EXPECTED_UTC[epoch]
    assert record.kickoff.utcoffset() is not None
    assert record.kickoff.utcoffset() == timedelta(0)
    assert record.status is MatchStatus.NOT_STARTED
    assert record.raw_status == "1"
    assert record.source is Source.FLASHSCORE
    assert record.fetched_at == FETCHED_AT
    assert record.home_score is None
    assert record.away_score is None
    league = FLASHSCORE_FIXTURES_CONFIG.league(league_key)
    assert record.league_name == league_key
    assert record.source_league_id == league.tournament_id


@pytest.mark.parametrize("league_key", LEAGUES)
def test_invariants_on_the_real_samples(league_key: str) -> None:
    raw = _sample(league_key)
    result = _parse(raw, league_key)
    entries = read_raw_fixture_entries(raw).entries
    assert [r.match_id for r in result.records] == [e.aa for e in entries]
    league = FLASHSCORE_FIXTURES_CONFIG.league(league_key)
    seen_raw = {e.ab for e in entries}
    unknown = {value for value in seen_raw if value not in FIXTURE_STATUS_TABLE}
    assert unknown == DELIBERATELY_UNKNOWN_SEEN
    for record in result.records:
        assert FixtureRecord.model_validate(record.model_dump()) == record
        assert record.kickoff.tzinfo is not None
        assert record.kickoff.utcoffset() is not None
        assert record.fetched_at.tzinfo is not None
        assert record.league_name == league_key
        assert record.source_league_id == league.tournament_id
    assert result.source is raw.source
    assert result.fetched_at == raw.fetched_at
    assert result.body_sha256 == hashlib.sha256(raw.body).hexdigest()


@pytest.mark.parametrize("league_key", LEAGUES)
def test_each_record_equals_the_pieces_called_directly(league_key: str) -> None:
    raw = _sample(league_key)
    result = _parse(raw, league_key)
    for record, entry in zip(result.records, read_raw_fixture_entries(raw).entries, strict=True):
        fields = map_entry_fields(entry, league_key)
        status = map_raw_status(entry.ab)
        assert record.match_id == fields.match_id
        assert record.home_team_name == fields.home_team_name
        assert record.away_team_name == fields.away_team_name
        assert record.home_source_team_id == fields.home_source_team_id
        assert record.away_source_team_id == fields.away_source_team_id
        assert record.league_name == fields.league_key
        assert record.status is status.status
        assert record.raw_status == status.raw_status
        assert record.kickoff == kickoff_to_utc(entry.ad)


# ---- purity -----------------------------------------------------------------------------------


@pytest.mark.parametrize("league_key", LEAGUES)
def test_same_response_gives_an_equal_result_and_is_not_changed(league_key: str) -> None:
    raw = _sample(league_key)
    body_before = bytes(raw.body)
    first = _parse(raw, league_key)
    second = _parse(raw, league_key)
    assert first == second
    assert raw.body == body_before
    assert raw.fetched_at == FETCHED_AT


def test_fetched_at_comes_from_the_response_not_the_clock() -> None:
    other = datetime(1999, 1, 2, 3, 4, 5, tzinfo=UTC)  # MADE UP
    result = _parse(_page(_entry_text()), PREMIER_LEAGUE_KEY)
    assert result.fetched_at == FETCHED_AT
    changed = parse_fixtures(_raw(_page(_entry_text()).body, other), PREMIER_LEAGUE_KEY)
    assert changed.fetched_at == other
    assert changed.records[0].fetched_at == other


def test_it_can_be_bound_as_an_a06b_parser() -> None:
    parser: Parser[FixtureRecord] = partial(parse_fixtures, league_key=LA_LIGA_KEY)
    result = parser(_page(_entry_text()))
    assert result.records[0].league_name == LA_LIGA_KEY
    assert result.records[0].source_league_id == "QeI1Oeyi"


# ---- made up pages: order, unknown status, failures -------------------------------------------


def test_made_up_order_is_the_order_of_the_page() -> None:
    page = _page(
        _entry_text(match_id="MADEUP0C"),
        _entry_text(match_id="MADEUP0A"),
        _entry_text(match_id="MADEUP0B"),
    )
    assert [r.match_id for r in _parse(page).records] == ["MADEUP0C", "MADEUP0A", "MADEUP0B"]


def test_a_page_with_no_entries_is_an_empty_result() -> None:
    result = _parse(_page())
    assert result.is_empty
    assert result.body_sha256 == body_sha256(_page().body)


@pytest.mark.parametrize("status", ["3", "99", None, "", " 1"])
def test_made_up_unknown_status_is_a_typed_error_not_a_crash(status: str | None) -> None:
    # The record cannot express "unknown" (no MatchStatus member), so no record is made: the
    # parse raises a typed error that names the entry and the step. Open question in BUILD_LOG.
    page = _page(_entry_text(), _entry_text(match_id="MADEUP02", status=status))
    with pytest.raises(FixtureEntryError) as caught:
        _parse(page)
    assert caught.value.position == 1
    assert caught.value.step == "status"
    assert "entry 1" in str(caught.value)
    assert isinstance(caught.value, SourceFormatError)


@pytest.mark.parametrize("kickoff", ["abc", "17959536", "", "-1795953600", "9999999999"])
def test_made_up_bad_kickoff_names_position_and_step(kickoff: str) -> None:
    page = _page(_entry_text(), _entry_text(), _entry_text(kickoff=kickoff))
    with pytest.raises(FixtureEntryError) as caught:
        _parse(page)
    assert caught.value.position == 2
    assert caught.value.step == "kickoff"
    assert "entry 2" in str(caught.value)
    assert "kickoff" in str(caught.value)


def test_made_up_missing_kickoff_names_position_and_step() -> None:
    with pytest.raises(FixtureEntryError) as caught:
        _parse(_page(_entry_text(kickoff=None)))
    assert (caught.value.position, caught.value.step) == (0, "kickoff")


@pytest.mark.parametrize(
    ("home", "away", "field"),
    [
        (None, "Away FC", "home_team_name"),
        ("Home FC", None, "away_team_name"),
        ("   ", "Away FC", "home_team_name"),
    ],
)
def test_made_up_missing_field_names_position_and_field(
    home: str | None, away: str | None, field: str
) -> None:
    page = _page(_entry_text(), _entry_text(home=home, away=away))
    with pytest.raises(FieldValueError) as caught:
        _parse(page)
    assert caught.value.position == 1
    assert caught.value.field == field
    assert f"entry 1, field {field}" in str(caught.value)


def test_made_up_record_the_model_refuses_names_position_and_step() -> None:
    page = _page(_entry_text(home="Same FC", away="Same FC"))
    with pytest.raises(FixtureEntryError) as caught:
        _parse(page)
    assert (caught.value.position, caught.value.step) == (0, "record")


def test_no_partial_result_is_returned_on_failure() -> None:
    page = _page(_entry_text(), _entry_text(), _entry_text(kickoff="bad"))
    with pytest.raises(SourceFormatError):
        _parse(page)
    # An exception leaves nothing to use; and the good entries alone still parse fine.
    assert len(_parse(_page(_entry_text(), _entry_text(match_id="MADEUP02"))).records) == 2


def test_reader_failures_keep_their_own_error() -> None:
    with pytest.raises(SourceFormatError) as caught:
        _parse(_raw(b"<html>no feed here</html>"))
    assert not isinstance(caught.value, (FixtureEntryError, FieldValueError))


def test_an_unknown_league_is_a_wiring_error() -> None:
    with pytest.raises(UnknownLeagueError):
        parse_fixtures(_page(), "no-such-league")


def test_error_text_holds_no_body() -> None:
    secret = "SECRETBODYTEXT"  # MADE UP marker
    page = _page(_entry_text(match_id=secret, kickoff="bad"))
    with pytest.raises(FixtureEntryError) as caught:
        _parse(page)
    assert secret not in str(caught.value)


def test_entry_error_can_be_pickled() -> None:
    error = FixtureEntryError(Source.FLASHSCORE, "entry 3, step status: made up", 3, "status")
    copy = pickle.loads(pickle.dumps(error))  # noqa: S301
    assert (copy.position, copy.step, str(copy)) == (3, "status", str(error))


# ---- samples unchanged ------------------------------------------------------------------------


def test_real_samples_are_unchanged_by_parsing() -> None:
    files = sorted(SAMPLES.glob("fixtures_*")) if SAMPLES.is_dir() else []
    if not files:
        pytest.skip("no real fixtures_* samples in tests/fixtures/flashscore")
    before = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
    for league_key in LEAGUES:
        _parse(_sample(league_key), league_key)
    after = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
    assert after == before
