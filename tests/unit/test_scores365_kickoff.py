"""365Scores kickoff conversion (A17a step 1). Offline: nothing here touches the network.

Raw kickoff values are copied from the samples in tests/fixtures/scores365 (the comment of each
says where). The expected UTC time of each is worked out by hand in the comment: local time minus
the offset written in the value. The evidence that the offset is right is checked against two
things the conversion does not use: the true-UTC kickoff of the same game on Flashscore, and the
game clock of the live sample. Values that are MADE UP are labeled made up.
"""

import ast
import json
import re
import socket
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.fixtures_reader import read_raw_fixture_entries
from fanfeed.sources.flashscore.kickoff import kickoff_to_utc as flashscore_kickoff_to_utc
from fanfeed.sources.scores365 import kickoff as kickoff_module
from fanfeed.sources.scores365.games_reader import read_games
from fanfeed.sources.scores365.kickoff import start_time_to_utc
from tests.unit.conftest import SCORES365_SAMPLES, hash_rubiscore_samples

FLASHSCORE_SAMPLES = SCORES365_SAMPLES.parent / "flashscore"
FETCHED_AT = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
SECRET = "SECRET-BODY-TOKEN-4711"

DAY_29_NOV = "live_list_na_20261129-092659.json"
DAY_07_DEC = "fixtures_na_20261211-103835.json"
GAME_LIVE = "match_detail_live_20261129-164915.json"
GAME_FINISHED = "match_detail_finished_20261211-103835.json"
STATS_FINISHED = "match_detail_finished_20261211-103835-2.json"
FLASHSCORE_EPL = "fixtures_na_20261129-091451.html"


def _skip_without(folder: Path, name: str) -> Path:
    path = folder / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from {folder.name}")
    return path


def _response(source: Source, body: bytes) -> RawResponse:
    return RawResponse(
        source=source,
        url="https://made-up.invalid/",
        status=200,
        headers={},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def _utc(
    year: int, month: int, day: int, hour: int = 0, minute: int = 0, second: int = 0
) -> datetime:
    return datetime(year, month, day, hour, minute, second, tzinfo=UTC)


# ---------------------------------------------------------------------------------------------
# Real raw values, with the UTC time worked out by hand.
# ---------------------------------------------------------------------------------------------

# (file, where the raw value is, the raw value, expected UTC)
REAL_VALUES = [
    # match_detail_finished_20261211-103835.json, game.startTime of Atletico Madrid v Real Betis
    # (4750769, ended 5-6). 01:30 on 12-07 minus 5:30 = 20:00 on 12-06 (the day the match was
    # played: external hint, 2026-12-06).
    pytest.param(
        GAME_FINISHED,
        None,
        "2026-12-07T01:30:00+05:30",
        _utc(2026, 12, 6, 20, 0),
        id="finished_game_data",
    ),
    # match_detail_live_20261129-164915.json, game.startTime of Arsenal v Manchester City
    # (4741992, live). 22:00 minus 5:30 = 16:30 UTC (the A17 study gives 16:30 UTC).
    pytest.param(
        GAME_LIVE,
        None,
        "2026-11-29T22:00:00+05:30",
        _utc(2026, 11, 29, 16, 30),
        id="live_game_data",
    ),
    # live_list_na_20261129-092659.json, games[27] Everton v Liverpool. 17:30 - 5:30 = 12:00.
    pytest.param(
        DAY_29_NOV,
        27,
        "2026-11-29T17:30:00+05:30",
        _utc(2026, 11, 29, 12, 0),
        id="everton_v_liverpool",
    ),
    # live_list_na_20261129-092659.json, games[38] Sunderland v Tottenham. 19:35 - 5:30 = 14:05.
    pytest.param(
        DAY_29_NOV,
        38,
        "2026-11-29T19:35:00+05:30",
        _utc(2026, 11, 29, 14, 5),
        id="sunderland_v_spurs",
    ),
    # live_list_na_20261129-092659.json, games[28] Valencia v Osasuna. 18:30 - 5:30 = 13:00.
    pytest.param(
        DAY_29_NOV,
        28,
        "2026-11-29T18:30:00+05:30",
        _utc(2026, 11, 29, 13, 0),
        id="valencia_v_osasuna",
    ),
    # live_list_na_20261129-092659.json, games[46] Deportivo A Coruna v FC Barcelona.
    # 20:45 - 5:30 = 15:15.
    pytest.param(
        DAY_29_NOV,
        46,
        "2026-11-29T20:45:00+05:30",
        _utc(2026, 11, 29, 15, 15),
        id="deportivo_v_barca",
    ),
    # live_list_na_20261129-092659.json, games[0], the first game of the list, at midnight local
    # time. 00:00 on 11-29 minus 5:30 = 18:30 on 11-28 (the UTC date is the day before).
    pytest.param(
        DAY_29_NOV, 0, "2026-11-29T00:00:00+05:30", _utc(2026, 11, 28, 18, 30), id="local_midnight"
    ),
    # live_list_na_20261129-092659.json, games[10] Real Madrid v Alaves. 01:30 on 11-29 minus
    # 5:30 = 20:00 on 11-28.
    pytest.param(
        DAY_29_NOV,
        10,
        "2026-11-29T01:30:00+05:30",
        _utc(2026, 11, 28, 20, 0),
        id="real_madrid_v_alaves",
    ),
    # fixtures_na_20261211-103835.json, games[50] Al Sadd v Quwa Al Jawiya, the last game of the
    # list. 23:45 - 5:30 = 18:15.
    pytest.param(
        DAY_07_DEC,
        50,
        "2026-12-07T23:45:00+05:30",
        _utc(2026, 12, 7, 18, 15),
        id="last_game_of_list",
    ),
]


def _raw_value_at(name: str, position: int | None) -> str:
    body = _skip_without(SCORES365_SAMPLES, name).read_bytes()
    if position is None:  # game data: the game object itself
        value = json.loads(body)["game"]["startTime"]
    else:
        value = read_games(_response(Source.SCORES365, body)).entries[position].start_time
    assert isinstance(value, str)
    return value


@pytest.mark.parametrize(("name", "position", "raw", "expected"), REAL_VALUES)
def test_a_real_raw_kickoff_converts_to_the_utc_time_worked_out_by_hand(
    name: str, position: int | None, raw: str, expected: datetime
) -> None:
    # The sample really holds the copied text, so the literal is not a made-up stand-in.
    assert _raw_value_at(name, position) == raw
    assert start_time_to_utc(raw, 0) == expected


@pytest.mark.parametrize(("name", "position", "raw", "expected"), REAL_VALUES)
def test_the_same_values_convert_without_the_samples(
    name: str, position: int | None, raw: str, expected: datetime
) -> None:
    result = start_time_to_utc(raw, 3)
    assert result == expected
    assert result.tzinfo is UTC


# ---------------------------------------------------------------------------------------------
# The evidence for the offset (not used by the conversion).
# ---------------------------------------------------------------------------------------------

# Games that are in a 365Scores day list AND in a Flashscore fixtures page. Flashscore gives a
# true UTC epoch (A07a evidence), so the two sources must give the same instant.
SHARED_GAMES = [
    pytest.param(FLASHSCORE_EPL, "Everton", "Liverpool", DAY_29_NOV, 27, id="everton_v_liverpool"),
    pytest.param(
        FLASHSCORE_EPL, "Sunderland", "Tottenham", DAY_29_NOV, 38, id="sunderland_v_spurs"
    ),
    pytest.param(FLASHSCORE_EPL, "Arsenal", "Manchester City", DAY_29_NOV, 53, id="arsenal_v_city"),
]


@pytest.mark.parametrize(("flash_file", "home", "away", "list_file", "position"), SHARED_GAMES)
def test_365scores_and_flashscore_give_the_same_instant_for_the_same_game(
    flash_file: str, home: str, away: str, list_file: str, position: int
) -> None:
    flash_body = _skip_without(FLASHSCORE_SAMPLES, flash_file).read_bytes()
    entries = read_raw_fixture_entries(_response(Source.FLASHSCORE, flash_body)).entries
    matches = [e for e in entries if e.ae == home and e.af == away]
    assert matches, f"{home} v {away} is not on the Flashscore page"
    flash_times = {flashscore_kickoff_to_utc(e.ad) for e in matches}
    assert len(flash_times) == 1

    games = read_games(
        _response(Source.SCORES365, _skip_without(SCORES365_SAMPLES, list_file).read_bytes())
    )
    entry = games.entries[position]
    assert entry.home is not None and entry.away is not None
    assert (entry.home.name, entry.away.name) == (home, away)
    assert start_time_to_utc(entry.start_time, entry.position) == flash_times.pop()


def test_the_game_clock_of_the_live_sample_agrees_with_the_converted_kickoff() -> None:
    # match_detail_live_20261129-164915.json was captured at 16:49:15 UTC (the sampler's
    # "Captured (UTC)" line in _notes.md). Its game clock then read 18 min 46 s. So the game
    # started about 16:49:15 - 0:18:46 = 16:30:29 UTC. This uses no time zone at all.
    captured = _utc(2026, 11, 29, 16, 49, 15)
    game = json.loads(_skip_without(SCORES365_SAMPLES, GAME_LIVE).read_bytes())["game"]
    clock = game["preciseGameTime"]
    assert (clock["minutes"], clock["seconds"]) == (18, 46)
    started = captured - timedelta(minutes=18, seconds=46)
    assert started == _utc(2026, 11, 29, 16, 30, 29)
    converted = start_time_to_utc(game["startTime"], 0)
    assert abs(started - converted) < timedelta(minutes=1)


def test_every_game_of_a_day_list_is_on_the_request_day_of_the_value_offset() -> None:
    # The lists were requested with startDate = endDate and timezoneName=Asia/Calcutta, and the
    # date written in each value is that day. An independent check that the written offset is the
    # request zone's (a plain string comparison, no conversion).
    for name, day in ((DAY_29_NOV, "2026-11-29"), (DAY_07_DEC, "2026-12-07")):
        body = _skip_without(SCORES365_SAMPLES, name).read_bytes()
        entries = read_games(_response(Source.SCORES365, body)).entries
        assert entries
        for entry in entries:
            assert entry.start_time is not None
            assert entry.start_time.startswith(day)
            assert entry.start_time.endswith("+05:30")


def test_the_statistics_answer_gives_a_different_label_for_the_same_game() -> None:
    # TRAP found in the samples: /web/game/stats/ (match_detail_finished_20261211-103835-2.json)
    # writes the kickoff of game 4750769 as 2026-12-06T20:00:00+05:30, the day list and the game
    # data write 2026-12-07T01:30:00+05:30. Converted, the two are exactly 5 h 30 min apart.
    # Only the second agrees with Flashscore, the game clock and the request day, so only
    # day lists and game data may be converted (see the module text of kickoff.py).
    stats = json.loads(_skip_without(SCORES365_SAMPLES, STATS_FINISHED).read_bytes())
    stats_value = stats["games"][0]["startTime"]
    game_value = json.loads(_skip_without(SCORES365_SAMPLES, GAME_FINISHED).read_bytes())["game"][
        "startTime"
    ]
    assert (stats_value, game_value) == ("2026-12-06T20:00:00+05:30", "2026-12-07T01:30:00+05:30")
    gap = start_time_to_utc(stats_value, 0) - start_time_to_utc(game_value, 0)
    assert gap == -timedelta(hours=5, minutes=30)


# ---------------------------------------------------------------------------------------------
# The result is always timezone-aware UTC.
# ---------------------------------------------------------------------------------------------


def test_every_game_of_both_day_lists_converts_to_aware_utc() -> None:
    total = 0
    for name in (DAY_29_NOV, DAY_07_DEC):
        body = _skip_without(SCORES365_SAMPLES, name).read_bytes()
        for entry in read_games(_response(Source.SCORES365, body)).entries:
            result = start_time_to_utc(entry.start_time, entry.position)
            assert result.tzinfo is UTC
            assert result.utcoffset() == timedelta(0)
            total += 1
    assert total == 109  # 58 + 51, counted in A17 step 3


MADE_UP_VALID = [
    # MADE UP. Midnight, no offset change.
    pytest.param("2026-01-01T00:00:00+00:00", _utc(2026, 1, 1, 0, 0), id="midnight_utc"),
    # MADE UP. Midnight at +05:30 is 18:30 the day before; across a new year.
    pytest.param("2026-01-01T00:00:00+05:30", _utc(2025, 12, 31, 18, 30), id="midnight_new_year"),
    # MADE UP. One second before midnight, a negative offset: 23:59:59 + 5:00 = 04:59:59 next day.
    pytest.param("2026-12-31T23:59:59-05:00", _utc(2027, 1, 1, 4, 59, 59), id="negative_offset"),
    # MADE UP. 29 February of a leap year.
    pytest.param("2028-02-29T12:00:00+01:00", _utc(2028, 2, 29, 11, 0), id="leap_day"),
    # MADE UP. The offset is read from the value: this is NOT 16:30 as with +05:30.
    pytest.param("2026-11-29T22:00:00+01:00", _utc(2026, 11, 29, 21, 0), id="offset_is_read"),
    # MADE UP. A zero offset written with a minus sign.
    pytest.param("2026-06-01T12:00:00-00:00", _utc(2026, 6, 1, 12, 0), id="minus_zero"),
]

# MADE UP clock-change dates of the two leagues' countries in 2026. The United Kingdom (Premier
# League): clocks go forward on Sunday 2026-03-29 (01:00 UTC) and back on Sunday 2026-10-25. Spain
# (La Liga) changes on the same two days. The source writes the offset in force, so the value says
# which side of the change a game is on.
MADE_UP_CLOCK_CHANGES = [
    # UK, day before spring change (GMT, +00:00) and day after (BST, +01:00).
    pytest.param("2026-03-28T15:00:00+00:00", _utc(2026, 3, 28, 15, 0), id="uk_before_spring"),
    pytest.param("2026-03-29T15:00:00+01:00", _utc(2026, 3, 29, 14, 0), id="uk_after_spring"),
    # UK, day before autumn change (BST) and day after (GMT).
    pytest.param("2026-10-24T15:00:00+01:00", _utc(2026, 10, 24, 14, 0), id="uk_before_autumn"),
    pytest.param("2026-10-26T15:00:00+00:00", _utc(2026, 10, 26, 15, 0), id="uk_after_autumn"),
    # UK, the repeated hour of 2026-10-25: the same local 01:30 twice, an hour apart in UTC.
    pytest.param("2026-10-25T01:30:00+01:00", _utc(2026, 10, 25, 0, 30), id="uk_first_0130"),
    pytest.param("2026-10-25T01:30:00+00:00", _utc(2026, 10, 25, 1, 30), id="uk_second_0130"),
    # Spain, spring: CET (+01:00) the day before, CEST (+02:00) the day after.
    pytest.param("2026-03-28T21:00:00+01:00", _utc(2026, 3, 28, 20, 0), id="es_before_spring"),
    pytest.param("2026-03-29T21:00:00+02:00", _utc(2026, 3, 29, 19, 0), id="es_after_spring"),
    # Spain, autumn: the repeated hour 02:30 on 2026-10-25, CEST then CET.
    pytest.param("2026-10-25T02:30:00+02:00", _utc(2026, 10, 25, 0, 30), id="es_first_0230"),
    pytest.param("2026-10-25T02:30:00+01:00", _utc(2026, 10, 25, 1, 30), id="es_second_0230"),
]


@pytest.mark.parametrize(("raw", "expected"), [*MADE_UP_VALID, *MADE_UP_CLOCK_CHANGES])
def test_made_up_values_convert_by_their_own_offset(raw: str, expected: datetime) -> None:
    result = start_time_to_utc(raw, 0)
    assert result == expected
    assert result.tzinfo is UTC
    assert result.utcoffset() == timedelta(0)


def test_two_values_that_differ_only_by_offset_are_different_instants() -> None:
    # MADE UP. The local time alone would not tell them apart; the offset does.
    first = start_time_to_utc("2026-10-25T01:30:00+01:00", 0)
    second = start_time_to_utc("2026-10-25T01:30:00+00:00", 0)
    assert second - first == timedelta(hours=1)


def test_the_module_does_not_know_a_zone() -> None:
    tree = ast.parse(Path(kickoff_module.__file__).read_text(encoding="utf-8"))
    imported = {
        name.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for name in (node.names if isinstance(node, ast.Import) else [ast.alias(node.module or "")])
    }
    assert "zoneinfo" not in imported
    assert "pytz" not in imported
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.FunctionDef | ast.ClassDef)
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    texts = [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    ]
    assert not [text for text in texts if "05:30" in text or "Calcutta" in text]


# ---------------------------------------------------------------------------------------------
# Values that cannot be read.
# ---------------------------------------------------------------------------------------------

UNREADABLE = [
    # MADE UP. Not a date at all.
    pytest.param("", id="empty"),
    pytest.param("   ", id="blank"),
    pytest.param("not a date", id="words"),
    pytest.param(SECRET, id="secret_marker"),
    # MADE UP. Real-looking, but not exactly the observed form.
    pytest.param("2026-12-07", id="date_only"),
    pytest.param("2026-12-07T01:30:00", id="no_offset"),
    pytest.param("2026-12-07T01:30:00Z", id="z_suffix"),
    pytest.param("2026-12-07 01:30:00+05:30", id="space_instead_of_t"),
    pytest.param("2026-12-07T01:30+05:30", id="no_seconds"),
    pytest.param("2026-12-07T01:30:00.000+05:30", id="fraction"),
    pytest.param("2026-12-07T01:30:00+0530", id="offset_without_colon"),
    pytest.param("2026-12-07T01:30:00+05", id="offset_hours_only"),
    pytest.param("2026-12-07T01:30:00 +05:30", id="space_before_offset"),
    pytest.param(" 2026-12-07T01:30:00+05:30", id="leading_space"),
    pytest.param("2026-12-07T01:30:00+05:30 ", id="trailing_space"),
    pytest.param("2026-12-07T01:30:00+05:30\n", id="trailing_newline"),
    pytest.param("2026-12-07t01:30:00+05:30", id="lower_case_t"),
    pytest.param("1795953600", id="epoch_text"),
    pytest.param("２０２６-12-07T01:30:00+05:30", id="full_width_digits"),
    pytest.param("2026-12-07T01:30:00+05:30" + SECRET, id="secret_after_valid"),
    # MADE UP. The right form, but the date or time does not exist.
    pytest.param("2026-13-07T01:30:00+05:30", id="month_13"),
    pytest.param("2026-00-07T01:30:00+05:30", id="month_0"),
    pytest.param("2026-02-30T01:30:00+05:30", id="30_february"),
    pytest.param("2027-02-29T01:30:00+05:30", id="29_february_not_leap"),
    pytest.param("2026-12-32T01:30:00+05:30", id="day_32"),
    pytest.param("2026-12-07T24:00:00+05:30", id="hour_24"),
    pytest.param("2026-12-07T01:60:00+05:30", id="minute_60"),
    pytest.param("2026-12-07T01:30:60+05:30", id="second_60"),
    pytest.param("0000-01-01T00:00:00+00:00", id="year_0"),
    # MADE UP. The right form, but not a real offset or out of the datetime range.
    pytest.param("2026-12-07T01:30:00+24:00", id="offset_24_hours"),
    pytest.param("2026-12-07T01:30:00+05:60", id="offset_60_minutes"),
    pytest.param("2026-12-07T01:30:00-99:99", id="offset_99_99"),
    pytest.param("0001-01-01T00:00:00+05:30", id="before_year_1_in_utc"),
    pytest.param("9999-12-31T23:59:59-23:59", id="after_year_9999_in_utc"),
]


@pytest.mark.parametrize("raw", UNREADABLE)
def test_an_unreadable_value_raises_with_the_position_and_without_the_text(raw: str) -> None:
    with pytest.raises(SourceFormatError) as caught:
        start_time_to_utc(raw, 17)
    error = caught.value
    assert type(error) is SourceFormatError
    assert error.source is Source.SCORES365
    assert "entry 17" in str(error)
    assert "the response format changed or is not understood" in str(error)
    shown = raw.strip()
    if shown:
        assert shown not in str(error)
    assert SECRET not in str(error)
    assert error.__cause__ is None
    assert error.__context__ is None


@pytest.mark.parametrize("position", [0, 1, 57, 5000])
def test_the_error_names_the_position_it_was_given(position: int) -> None:
    with pytest.raises(SourceFormatError, match=f"entry {position} "):
        start_time_to_utc("made up", position)


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param(None, id="none"),
        pytest.param(cast(Any, 1795953600), id="int"),
        pytest.param(cast(Any, 1795953600.0), id="float"),
        pytest.param(cast(Any, b"2026-12-07T01:30:00+05:30"), id="bytes"),
        pytest.param(cast(Any, ["2026-12-07T01:30:00+05:30"]), id="list"),
        pytest.param(cast(Any, True), id="bool"),
    ],
)
def test_a_missing_or_non_text_value_raises(raw: Any) -> None:
    # MADE UP. The readers give text or None; the function must still refuse the rest.
    with pytest.raises(SourceFormatError, match="entry 4 "):
        start_time_to_utc(raw, 4)


def test_the_conversion_is_pure_and_does_not_use_the_network() -> None:
    network = AssertionError("the kickoff conversion tried to use the network")
    with (
        patch.object(socket.socket, "connect", side_effect=network) as connect,
        patch.object(socket, "getaddrinfo", side_effect=network) as lookup,
    ):
        first = start_time_to_utc("2026-12-07T01:30:00+05:30", 0)
        second = start_time_to_utc("2026-12-07T01:30:00+05:30", 0)
    assert first == second
    assert connect.call_count == 0
    assert lookup.call_count == 0


def test_converting_every_real_value_leaves_the_real_samples_unchanged() -> None:
    before = hash_rubiscore_samples(SCORES365_SAMPLES)
    if not any(name.endswith(".json") for name in before):
        pytest.skip("no real 365Scores samples in tests/fixtures/scores365")
    for name in (DAY_29_NOV, DAY_07_DEC):
        body = _skip_without(SCORES365_SAMPLES, name).read_bytes()
        for entry in read_games(_response(Source.SCORES365, body)).entries:
            start_time_to_utc(entry.start_time, entry.position)
    assert hash_rubiscore_samples(SCORES365_SAMPLES) == before


def test_every_start_time_text_in_every_real_sample_converts_to_aware_utc() -> None:
    # An independent method to find the values: a regular expression over the raw text of EVERY
    # json file in the folder (day lists, game data, standings, suggestions, teaser, statistics).
    # Their LABEL is only checked for the form here; only day lists and game data are trusted.
    pattern = re.compile(r'"startTime":\s*"([^"]*)"')
    files = sorted(SCORES365_SAMPLES.glob("*.json"))
    if len(files) != 15:
        pytest.skip("the folder does not hold the 15 json samples these counts were made on")
    values = [
        value for path in files for value in pattern.findall(path.read_text(encoding="utf-8"))
    ]
    assert len(values) == 365  # counted over the raw text in 11 of the 15 files
    assert {value[-6:] for value in values} == {"+05:30"}
    for position, value in enumerate(values):
        result = start_time_to_utc(value, position)
        assert result.tzinfo is UTC
        assert result.utcoffset() == timedelta(0)
