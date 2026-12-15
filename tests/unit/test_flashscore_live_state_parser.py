"""Flashscore `parse_live_states` (A10a step 2). Offline: nothing here touches the network.

Two kinds of input:
- the REAL day feed samples in tests/fixtures/flashscore (read only; skipped, with a reason,
  when absent). The hand-checked expected values were read from the raw text with
  `text.split("~")`, NOT from the parser. `rec 187` is the piece with index 187 (from 0) of
  that split; `pos 134` is the index among the `AA` pieces. L is the live tab feed
  (`live_list_live_20261213-153824.txt`), F the finished tab feed
  (`fixtures_finished_20261213-205701.txt`);
- feeds MADE UP in this file (never saved under tests/fixtures).

THE MINUTE. No rule for it is established (docs/BUILD_LOG.md, "A10a step 1"), so every
expected minute here is None, live matches included.
"""

import hashlib
import pickle
import socket
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.config import (
    FLASHSCORE_FIXTURES_CONFIG,
    LA_LIGA_KEY,
    PREMIER_LEAGUE_KEY,
    FlashscoreLeague,
    UnknownLeagueError,
)
from fanfeed.sources.flashscore.day_feed_reader import read_raw_day_feed
from fanfeed.sources.flashscore.live_state_parser import (
    FlashscoreLiveStateError,
    parse_live_states,
)
from fanfeed.sources.records import LiveStateRecord
from tests.unit.day_feed_raw_helpers import (
    FINISHED_TAB,
    LIVE_TAB,
    SAMPLE_SHA256,
    SAMPLES,
    match_records,
    record_of,
    sample_sha256,
    sample_text,
)

needs_samples = pytest.mark.skipif(
    not all((SAMPLES / name).is_file() for name in SAMPLE_SHA256),
    reason="the two real day feed samples are not in tests/fixtures/flashscore",
)
FEEDS = [pytest.param(LIVE_TAB, id="live-tab"), pytest.param(FINISHED_TAB, id="finished-tab")]
# The capture times in the two file names (UTC).
CAPTURED = {
    LIVE_TAB: datetime(2026, 12, 13, 15, 38, 24, tzinfo=UTC),
    FINISHED_TAB: datetime(2026, 12, 13, 20, 57, 1, tzinfo=UTC),
}
FETCHED_AT = datetime(2026, 12, 13, 15, 38, 24, tzinfo=UTC)
SECRET = "SECRET-BODY-TOKEN-4711"

# Section header ids, as the raw `ZA÷` records write them (`ZE`, `ZC`).
LEAGUE_IDS = {
    PREMIER_LEAGUE_KEY: ("SY30SsKF", "CfoA8Dmm"),
    LA_LIGA_KEY: ("QeI1Oeyi", "dWdJXP6U"),
}


def _response(body: bytes, status: int = 200, fetched_at: datetime = FETCHED_AT) -> RawResponse:
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/day-feed",
        status=status,
        headers={"content-type": "text/plain"},
        body=body,
        fetched_at=fetched_at,
        elapsed_ms=0,
    )


def _sample(name: str) -> RawResponse:
    return _response((SAMPLES / name).read_bytes(), fetched_at=CAPTURED[name])


def _expected(
    name: str,
    match_id: str,
    code: str,
    status: MatchStatus,
    score: tuple[int, int] | None,
) -> LiveStateRecord:
    return LiveStateRecord(
        source=Source.FLASHSCORE,
        fetched_at=CAPTURED[name],
        match_id=match_id,
        status=status,
        raw_status=code,
        minute=None,
        added_time=None,
        home_score=None if score is None else score[0],
        away_score=None if score is None else score[1],
    )


def _by_id(name: str) -> dict[str, LiveStateRecord]:
    return {record.match_id: record for record in parse_live_states(_sample(name)).records}


def _independent_ids(name: str, league_key: str) -> list[str]:
    """Match ids of a league, by cutting the raw text at `~ZA÷`; no reader, no parser."""
    tournament_id, stage_id = LEAGUE_IDS[league_key]
    ids: list[str] = []
    for section in sample_text(name).split("~ZA÷")[1:]:
        pieces = section.split("~")
        header = pieces[0].split("¬")
        if f"ZE÷{tournament_id}" in header and f"ZC÷{stage_id}" in header:
            ids.extend(p.split("¬")[0][3:] for p in pieces[1:] if p.startswith("AA÷"))
    return ids


# --- real samples: counts and invariants ------------------------------------------------------


@needs_samples
@pytest.mark.parametrize("name", FEEDS)
def test_records_plus_skipped_equal_the_matches_of_the_feed(name: str) -> None:
    result = parse_live_states(_sample(name))
    assert len(result.records) == 9
    assert result.skipped == 944
    assert len(result.records) + result.skipped == len(read_raw_day_feed(_sample(name)).matches)
    assert len(result.records) + result.skipped == len(match_records(name))
    assert result.warnings == ()


@needs_samples
@pytest.mark.parametrize("name", FEEDS)
@pytest.mark.parametrize(("league_key", "count"), [(PREMIER_LEAGUE_KEY, 5), (LA_LIGA_KEY, 4)])
def test_each_league_has_the_independently_counted_records_in_source_order(
    name: str, league_key: str, count: int
) -> None:
    ids = _independent_ids(name, league_key)
    assert len(ids) == count
    result = parse_live_states(_sample(name), [league_key])
    assert [record.match_id for record in result.records] == ids
    assert result.skipped == 953 - count


@needs_samples
@pytest.mark.parametrize("name", FEEDS)
def test_both_leagues_come_in_source_order_whatever_the_order_of_the_keys(name: str) -> None:
    ids = [r.match_id for r in parse_live_states(_sample(name)).records]
    assert ids == _independent_ids(name, PREMIER_LEAGUE_KEY) + _independent_ids(name, LA_LIGA_KEY)
    swapped = parse_live_states(_sample(name), [LA_LIGA_KEY, PREMIER_LEAGUE_KEY, LA_LIGA_KEY])
    assert [r.match_id for r in swapped.records] == ids


@needs_samples
@pytest.mark.parametrize("name", FEEDS)
def test_every_record_is_valid_and_consistent(name: str) -> None:
    result = parse_live_states(_sample(name))
    for record in result.records:
        assert LiveStateRecord.model_validate(record.model_dump()) == record
        assert record.fetched_at == CAPTURED[name]
        assert record.fetched_at.utcoffset() == timedelta(0)
        # No minute rule is established: no record has a minute, whatever its state.
        assert record.minute is None
        assert record.added_time is None
        if record.status is MatchStatus.NOT_STARTED:
            assert record.home_score is None
            assert record.away_score is None
        else:
            assert record.home_score is not None
            assert record.away_score is not None


@needs_samples
def test_the_statuses_of_our_leagues_in_the_two_feeds() -> None:
    live = [r.status for r in parse_live_states(_sample(LIVE_TAB)).records]
    assert live.count(MatchStatus.LIVE) == 4
    assert live.count(MatchStatus.NOT_STARTED) == 3
    assert live.count(MatchStatus.FINISHED) == 2
    finished = [r.status for r in parse_live_states(_sample(FINISHED_TAB)).records]
    assert finished == [MatchStatus.FINISHED] * 9


# --- real samples: hand-checked records -------------------------------------------------------

LIVE = MatchStatus.LIVE
DONE = MatchStatus.FINISHED
NEW = MatchStatus.NOT_STARTED


@needs_samples
@pytest.mark.parametrize(
    ("name", "match_id", "code", "status", "score"),
    [
        # Minute for every row: None, because no rule is established.
        # L rec 187, pos 134: Arsenal v Bournemouth, AC 13, AG 4, AH 1.
        pytest.param(LIVE_TAB, "Op5wFtYI", "13", LIVE, (4, 1), id="arsenal-live"),
        # L rec 188, pos 135: Brighton v Everton, AC 13, AG 2, AH 1.
        pytest.param(LIVE_TAB, "lOdPxpQP", "13", LIVE, (2, 1), id="brighton-live"),
        # L rec 189, pos 136: Sunderland v Nottingham, AC 13, AG 2, AH 2.
        pytest.param(LIVE_TAB, "jHSjtJWH", "13", LIVE, (2, 2), id="sunderland-live"),
        # L rec 190, pos 137: Coventry v Aston Villa, AC 1, no AG, no AH.
        pytest.param(LIVE_TAB, "pfreXNmm", "1", NEW, None, id="coventry-not-started"),
        # L rec 855, pos 664 (La Liga): Dep. A Coruna v Ath Bilbao, AC 12, AG 0, AH 1.
        pytest.param(LIVE_TAB, "SOQJJNe2", "12", LIVE, (0, 1), id="coruna-first-half"),
        # L rec 856, pos 665 (La Liga, last of our matches): Real Sociedad v Getafe, AC 1.
        pytest.param(LIVE_TAB, "nVrqvDbE", "1", NEW, None, id="sociedad-not-started"),
        # L rec 853, pos 662 (La Liga): Betis v Racing Santander, AC 3, AG 1, AH 1.
        pytest.param(LIVE_TAB, "fBSBLqRk", "3", DONE, (1, 1), id="betis-finished"),
        # F rec 190, pos 137: Coventry v Aston Villa, AC 3, AG 0, AH 6.
        pytest.param(FINISHED_TAB, "pfreXNmm", "3", DONE, (0, 6), id="coventry-finished"),
        # F rec 191, pos 138: Crystal Palace v Manchester Utd, AC 3, AG 2, AH 1 (AF before AE).
        pytest.param(FINISHED_TAB, "hKo3V1Ia", "3", DONE, (2, 1), id="palace-finished"),
        # F rec 856, pos 665: Real Sociedad v Getafe, AC 3, AG 2, AH 0.
        pytest.param(FINISHED_TAB, "nVrqvDbE", "3", DONE, (2, 0), id="sociedad-finished"),
    ],
)
def test_hand_checked_record(
    name: str, match_id: str, code: str, status: MatchStatus, score: tuple[int, int] | None
) -> None:
    raw = record_of(name, match_id)
    assert raw["AC"] == code
    assert (raw.get("AG"), raw.get("AH")) == (
        (None, None) if score is None else (str(score[0]), str(score[1]))
    )
    assert _by_id(name)[match_id] == _expected(name, match_id, code, status, score)


@needs_samples
@pytest.mark.parametrize("name", FEEDS)
def test_hand_checked_records_at_the_start_and_end_of_a_feed(name: str) -> None:
    # Our leagues sit in the middle of a feed, so a test-only configuration selects the first
    # section (rec 1: ZE QRU5HiiU, ZC pzfJi1f3) and the last one (rec 1204: CYyO41LH, IqxCLrT1).
    config = replace(
        FLASHSCORE_FIXTURES_CONFIG,
        leagues=(
            FlashscoreLeague("first-section", "x", "x", "QRU5HiiU", "pzfJi1f3"),
            FlashscoreLeague("last-section", "x", "x", "CYyO41LH", "IqxCLrT1"),
        ),
    )
    records = parse_live_states(_sample(name), ["first-section", "last-section"], config).records
    # rec 2, pos 0: CR Belouizdad v Red Arrows, AC 3, AG 4, AH 0.
    assert records[0] == _expected(name, "juRdztr4", "3", DONE, (4, 0))
    # rec 1205, pos 952: Green Buffaloes v Mutondo Stars, AC 3, AG 2, AH 1.
    assert records[-1] == _expected(name, "noXOS5yK", "3", DONE, (2, 1))


# --- external hints (NOT from the samples) ----------------------------------------------------


@needs_samples
@pytest.mark.parametrize(
    ("match_id", "hint"),
    [
        pytest.param("Op5wFtYI", (4, 1), id="external-hint-arsenal"),
        pytest.param("lOdPxpQP", (2, 1), id="external-hint-brighton"),
        pytest.param("jHSjtJWH", (2, 2), id="external-hint-sunderland"),
    ],
)
def test_external_hint_live_scores(match_id: str, hint: tuple[int, int]) -> None:
    # External hint: scores about 15:38 UTC. Tolerance: at most one goal per team.
    record = _by_id(LIVE_TAB)[match_id]
    assert record.home_score is not None
    assert record.away_score is not None
    assert abs(record.home_score - hint[0]) <= 1
    assert abs(record.away_score - hint[1]) <= 1


def test_external_hint_live_minutes() -> None:
    pytest.skip(
        "external hint (about 79', 78', 77') NOT checked: the minute rule is not established, "
        "so the records have no minute"
    )


@needs_samples
@pytest.mark.parametrize(
    ("home", "away", "final"),
    [
        pytest.param("Fulham", "Brentford", (0, 2), id="external-hint-fulham"),
        pytest.param("Ipswich", "Newcastle", (0, 3), id="external-hint-ipswich"),
        pytest.param("Liverpool", "Leeds", (0, 0), id="external-hint-liverpool"),
    ],
)
def test_external_hint_finals_of_the_12th(home: str, away: str, final: tuple[int, int]) -> None:
    found = [
        raw["AA"]
        for raw in match_records(FINISHED_TAB)
        if raw.get("AE") == home and raw.get("AF", "").startswith(away)
    ]
    if not found:
        pytest.skip(f"external hint NOT checked: {home} v {away} is not in the real feed")
    record = _by_id(FINISHED_TAB)[found[0]]
    assert (record.home_score, record.away_score) == final


# --- real samples: purity ---------------------------------------------------------------------


@needs_samples
@pytest.mark.parametrize("name", FEEDS)
def test_parsing_is_offline_repeatable_and_leaves_the_sample_unchanged(name: str) -> None:
    assert sample_sha256(name) == SAMPLE_SHA256[name]
    raw = _sample(name)
    with patch.object(socket, "socket", side_effect=AssertionError("network used")):
        first = parse_live_states(raw)
        second = parse_live_states(raw)
    assert first == second
    assert first.source is Source.FLASHSCORE
    assert first.fetched_at == CAPTURED[name]
    assert first.fetched_at.utcoffset() == timedelta(0)
    assert first.body_sha256 == hashlib.sha256(raw.body).hexdigest() == SAMPLE_SHA256[name]
    assert sample_sha256(name) == SAMPLE_SHA256[name]


# --- made-up feeds ----------------------------------------------------------------------------
# Everything below is MADE UP in this file. It proves how the parser treats values.


def _header(league_key: str) -> str:
    tournament_id, stage_id = LEAGUE_IDS[league_key]
    return f"ZA÷MADE UP¬ZE÷{tournament_id}¬ZC÷{stage_id}¬"


OTHER_HEADER = "ZA÷MADE UP OTHER¬ZE÷otherZE1¬ZC÷otherZC1¬"


def _entry(match_id: str = "madeUp01", **fields: str | None) -> str:
    """A made-up match record: by default a second-half match, 1-0. None leaves a key out."""
    values: dict[str, str | None] = {"AA": match_id, "AC": "13", "AG": "1", "AH": "0"}
    values.update(fields)
    return "".join(f"{key}÷{value}¬" for key, value in values.items() if value is not None)


def _feed(*records: str) -> RawResponse:
    # A10b: like every real feed, the made-up feed now closes with an end record.
    return _response(("SA÷1¬~" + "~".join(records) + "~~A1÷madeup¬~").encode())


def _fails(*records: str) -> SourceFormatError:
    with pytest.raises(SourceFormatError) as caught:
        parse_live_states(_feed(*records))
    error = caught.value
    assert error.source is Source.FLASHSCORE
    assert SECRET not in str(error)
    assert SECRET not in repr(error)
    assert error.__context__ is None
    return error


@pytest.mark.parametrize(
    ("code", "status", "score"),
    [
        pytest.param("1", MatchStatus.NOT_STARTED, None, id="not-started"),
        pytest.param("38", MatchStatus.HALF_TIME, (1, 0), id="half-time"),
        pytest.param("4", MatchStatus.POSTPONED, None, id="postponed"),
        pytest.param("37", MatchStatus.ABANDONED, (0, 0), id="abandoned"),
        pytest.param("37", MatchStatus.ABANDONED, None, id="abandoned-without-score"),
        pytest.param("11", MatchStatus.FINISHED, (1, 1), id="after-penalties"),
    ],
)
def test_made_up_states(code: str, status: MatchStatus, score: tuple[int, int] | None) -> None:
    home, away = (None, None) if score is None else (str(score[0]), str(score[1]))
    result = parse_live_states(
        _feed(_header(PREMIER_LEAGUE_KEY), _entry(AC=code, AG=home, AH=away))
    )
    (record,) = result.records
    assert record.status is status
    assert record.raw_status == code
    assert record.minute is None
    assert (record.home_score, record.away_score) == ((None, None) if score is None else score)


@pytest.mark.parametrize("stage_start", [None, SECRET, "1797174169"])
def test_made_up_live_match_has_no_minute_whatever_the_stage_start(
    stage_start: str | None,
) -> None:
    result = parse_live_states(_feed(_header(PREMIER_LEAGUE_KEY), _entry(AO=stage_start)))
    assert result.records[0].status is MatchStatus.LIVE
    assert result.records[0].minute is None
    assert result.records[0].added_time is None


def test_made_up_other_league_is_skipped_counted_and_never_read() -> None:
    result = parse_live_states(
        _feed(
            _header(PREMIER_LEAGUE_KEY),
            _entry("ours0001"),
            OTHER_HEADER,
            _entry("other001", AC="999", AG=SECRET, AH=None),
        )
    )
    assert [r.match_id for r in result.records] == ["ours0001"]
    assert result.skipped == 1
    assert result.warnings == ()


def test_made_up_section_needs_both_ids_to_be_ours() -> None:
    tournament_id, _ = LEAGUE_IDS[PREMIER_LEAGUE_KEY]
    result = parse_live_states(_feed(f"ZA÷ENGLAND: EPL¬ZE÷{tournament_id}¬ZC÷otherZC1¬", _entry()))
    assert result.records == ()
    assert result.skipped == 1


def test_made_up_match_before_any_section_is_skipped_not_guessed() -> None:
    result = parse_live_states(_feed(_entry(), _header(LA_LIGA_KEY), _entry("ours0002")))
    assert [r.match_id for r in result.records] == ["ours0002"]
    assert result.skipped == 1


@pytest.mark.parametrize("code", ["46", "2", "999", "013", " 13", SECRET, "", None])
def test_made_up_unknown_or_missing_status_raises_with_the_position(code: str | None) -> None:
    error = _fails(_header(PREMIER_LEAGUE_KEY), _entry("first001"), _entry(AC=code))
    assert isinstance(error, FlashscoreLiveStateError)
    assert (error.position, error.step) == (1, "status")
    assert "entry 1" in str(error)
    copy = pickle.loads(pickle.dumps(error))
    assert (copy.position, copy.step, str(copy)) == (error.position, error.step, str(error))


@pytest.mark.parametrize("code", ["13", "38", "3"])
@pytest.mark.parametrize(
    ("home", "away"),
    [(SECRET, "0"), ("1", "-1"), ("1", ""), ("1", None), (None, "0"), (None, None)],
)
def test_made_up_unreadable_score_of_a_started_match_raises(
    code: str, home: str | None, away: str | None
) -> None:
    error = _fails(_header(PREMIER_LEAGUE_KEY), _entry(AC=code, AG=home, AH=away))
    assert "entry 0" in str(error)
    assert "score" in str(error)


@pytest.mark.parametrize("match_id", ["", "   ", " padded01"])
def test_made_up_missing_or_padded_match_id_raises(match_id: str) -> None:
    error = _fails(_header(PREMIER_LEAGUE_KEY), _entry(match_id, CX=SECRET))
    assert isinstance(error, FlashscoreLiveStateError)
    assert (error.position, error.step) == (0, "fields")


def test_made_up_not_started_match_with_a_score_loses_it_with_a_warning() -> None:
    result = parse_live_states(_feed(_header(PREMIER_LEAGUE_KEY), _entry(AC="1")))
    assert (result.records[0].home_score, result.records[0].away_score) == (None, None)
    assert result.warnings == ("not-started match with a score: entry 0, score left out",)


def test_one_league_returns_only_that_league() -> None:
    feed = _feed(
        _header(PREMIER_LEAGUE_KEY), _entry("epl00001"), _header(LA_LIGA_KEY), _entry("liga0001")
    )
    result = parse_live_states(feed, [LA_LIGA_KEY])
    assert [r.match_id for r in result.records] == ["liga0001"]
    assert result.skipped == 1


@pytest.mark.parametrize("status", [200, 204])
def test_an_unknown_league_key_raises_a_clear_error(status: int) -> None:
    with pytest.raises(UnknownLeagueError, match="serie-a"):
        parse_live_states(_response(b"", status=status), ["serie-a"])


def test_an_empty_list_of_league_keys_is_refused() -> None:
    with pytest.raises(ValueError, match="at least one league key"):
        parse_live_states(_feed(_header(LA_LIGA_KEY), _entry()), [])


def test_http_204_is_a_valid_empty_result() -> None:
    result = parse_live_states(_response(b"", status=204))
    assert result.records == ()
    assert result.skipped == 0
    assert result.fetched_at == FETCHED_AT


@pytest.mark.parametrize("body", [b"", b"  \n", SECRET.encode(), b"\xff\xfe"])
def test_a_body_that_is_not_a_feed_raises_without_the_body(body: bytes) -> None:
    with pytest.raises(SourceFormatError) as caught:
        parse_live_states(_response(body))
    assert SECRET not in str(caught.value)
