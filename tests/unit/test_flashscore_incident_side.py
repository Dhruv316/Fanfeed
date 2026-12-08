"""Flashscore incident team side (A13b step 1). Offline: nothing here touches the network.

Two kinds of input:
- the REAL samples in tests/fixtures/flashscore (read only; skipped with a reason when absent).
  The side of each incident is found by walking the JSON with plain Python (the participant that
  holds the player), NOT with the A13 reader. The two team names are the Flashscore names of the
  fixtures samples (the `AE` and `AF` fields of the A07 entries), copied below;
- values MADE UP in this file. They prove how the function treats a value and say nothing about
  the real site.
"""

import hashlib
import json
import socket
from collections import Counter
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.flashscore.incident_side import (
    AWAY_SIDE,
    HOME_SIDE,
    resolve_team_name,
)

SAMPLES = Path(__file__).resolve().parents[1] / "fixtures" / "flashscore"
FINISHED = "lineups_finished_20261207-105333.json"
LIVE = "match_detail_live_20261129-164504.json"
# From fixtures_na_20261130-202219.html, entry `AA÷tUkaf7Sj`: `AE÷Atl. Madrid` and `AF÷Betis`.
FINISHED_HOME = "Atl. Madrid"
FINISHED_AWAY = "Betis"
# From fixtures_na_20261129-091451.html, entry `AA÷Y1N6nuy1`: `AE÷Arsenal`, `AF÷Manchester City`.
LIVE_HOME = "Arsenal"
LIVE_AWAY = "Manchester City"
# (sample, home name, away name) of the two matches.
MATCHES = ((FINISHED, FINISHED_HOME, FINISHED_AWAY), (LIVE, LIVE_HOME, LIVE_AWAY))
POSITION = 31337


def _sample_text(name: str) -> str:
    path = SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/flashscore")
    return path.read_text(encoding="utf-8")


def _sides_and_kinds(name: str) -> list[tuple[str, str]]:
    """(side of the holding participant, wrapper kind) of every incident, by walking the JSON."""
    answer = json.loads(_sample_text(name))
    found: list[tuple[str, str]] = []
    participants: list[dict[str, Any]] = answer["data"]["findEventById"]["eventParticipants"]
    for participant in participants:
        for player in participant["lineup"]["players"]:
            for wrapper in player["incidents"]:
                found.append((participant["type"]["side"], wrapper["__typename"]))
    return found


def _hash_folder() -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(SAMPLES.glob("*"))
        if path.is_file()
    }


# ----------------------------------------------------------------------------------------------
# Real samples.
# ----------------------------------------------------------------------------------------------


def test_the_two_side_markers_of_the_real_samples_are_home_and_away() -> None:
    # `"side":"HOME"` and `"side":"AWAY"`, once each per sample, in the raw text.
    for name in (FINISHED, LIVE):
        text = _sample_text(name)
        assert text.count('"side":"HOME"') == 1
        assert text.count('"side":"AWAY"') == 1
    assert HOME_SIDE == "HOME"
    assert AWAY_SIDE == "AWAY"


def test_the_goals_of_the_finished_sample_count_five_for_home_and_six_for_away() -> None:
    # The score in the sample is 5-6 (the page title "Atletico Madrid - Betis 5-6" of
    # match_detail_finished_20261207-105303.html), so the team names must count 5 and 6.
    teams = Counter(
        resolve_team_name(side, position, FINISHED_HOME, FINISHED_AWAY)
        for position, (side, kind) in enumerate(_sides_and_kinds(FINISHED))
        if kind == "EventIncidentGoal"
    )
    assert teams == {FINISHED_HOME: 5, FINISHED_AWAY: 6}


def test_every_incident_of_the_real_samples_has_a_side_that_is_resolved() -> None:
    for name, home, away in MATCHES:
        sides = _sides_and_kinds(name)
        assert sides
        for position, (side, _kind) in enumerate(sides):
            assert resolve_team_name(side, position, home, away) in {home, away}


def test_the_yellow_card_of_the_live_sample_belongs_to_the_home_team() -> None:
    # The only incident of match B: position 0, a yellow card of Calafiori R. under HOME.
    sides = _sides_and_kinds(LIVE)
    assert sides == [("HOME", "EventIncidentYellowCard")]
    assert resolve_team_name(sides[0][0], 0, LIVE_HOME, LIVE_AWAY) == LIVE_HOME


# ----------------------------------------------------------------------------------------------
# Made-up names and markers.
# ----------------------------------------------------------------------------------------------


def test_home_gives_the_home_name_and_away_gives_the_away_name() -> None:
    assert resolve_team_name("HOME", 0, "Made Up Home", "Made Up Away") == "Made Up Home"
    assert resolve_team_name("AWAY", 0, "Made Up Home", "Made Up Away") == "Made Up Away"


def test_swapped_names_give_swapped_results() -> None:
    # Proves that the two names are really used: the same marker gives the other name.
    assert resolve_team_name("HOME", 0, "One", "Two") == "One"
    assert resolve_team_name("HOME", 0, "Two", "One") == "Two"
    assert resolve_team_name("AWAY", 0, "One", "Two") == "Two"
    assert resolve_team_name("AWAY", 0, "Two", "One") == "One"


def test_the_names_are_returned_exactly_as_given() -> None:
    assert resolve_team_name("HOME", 0, " Spaced  Name ", "Other") == " Spaced  Name "
    assert resolve_team_name("AWAY", 0, "Other", "St. Made-Up \u00c9") == "St. Made-Up \u00c9"


def test_the_same_name_for_both_sides_is_not_judged_here() -> None:
    assert resolve_team_name("HOME", 0, "Same", "Same") == "Same"
    assert resolve_team_name("AWAY", 0, "Same", "Same") == "Same"


@pytest.mark.parametrize(
    "side",
    [
        pytest.param(None, id="no-marker"),
        pytest.param("", id="made-up-empty"),
        pytest.param("home", id="made-up-lower-case-home"),
        pytest.param("Away", id="made-up-capitalised-away"),
        pytest.param(" HOME", id="made-up-leading-space"),
        pytest.param("AWAY ", id="made-up-trailing-space"),
        pytest.param("HOME\n", id="made-up-newline"),
        pytest.param("NEUTRAL", id="made-up-other-word"),
        pytest.param("1", id="made-up-number-text"),
        pytest.param("Kl4IpL2n", id="made-up-a-participant-id"),
    ],
)
def test_a_side_that_is_not_home_or_away_raises_with_the_position(side: str | None) -> None:
    with pytest.raises(SourceFormatError) as caught:
        resolve_team_name(side, POSITION, "Home Team", "Away Team")
    error = caught.value
    assert error.source is Source.FLASHSCORE
    assert "format changed" in str(error)
    assert f"position {POSITION}" in str(error)


def test_the_error_never_holds_the_marker_or_the_team_names() -> None:
    marker = "SECRET-MARKER-4711"
    with pytest.raises(SourceFormatError) as caught:
        resolve_team_name(marker, POSITION, "Home Team", "Away Team")
    message = str(caught.value)
    assert "SECRET" not in message
    assert "4711" not in message
    assert "Home Team" not in message
    assert "Away Team" not in message


def test_the_position_in_the_error_is_the_one_passed() -> None:
    with pytest.raises(SourceFormatError) as first:
        resolve_team_name("bad", 3, "A", "B")
    with pytest.raises(SourceFormatError) as second:
        resolve_team_name("bad", 12, "A", "B")
    assert "position 3:" in str(first.value)
    assert "position 12:" in str(second.value)


@pytest.mark.parametrize(
    ("side", "home", "away"),
    [
        pytest.param("HOME", "", "Away", id="made-up-empty-home-name"),
        pytest.param("HOME", "   ", "Away", id="made-up-blank-home-name"),
        pytest.param("AWAY", "Home", "", id="made-up-empty-away-name"),
    ],
)
def test_an_empty_name_for_the_chosen_side_is_a_caller_error(
    side: str, home: str, away: str
) -> None:
    with pytest.raises(ValueError, match="empty"):
        resolve_team_name(side, 0, home, away)


def test_an_empty_name_for_the_other_side_is_not_used_and_not_judged() -> None:
    assert resolve_team_name("HOME", 0, "Home", "") == "Home"
    assert resolve_team_name("AWAY", 0, "", "Away") == "Away"


# ----------------------------------------------------------------------------------------------
# No network, and the real samples stay as they are.
# ----------------------------------------------------------------------------------------------


def test_side_resolution_never_touches_the_network() -> None:
    with (
        patch.object(socket, "socket", side_effect=AssertionError("network used")),
        patch.object(socket, "getaddrinfo", side_effect=AssertionError("network used")),
        patch.object(socket, "create_connection", side_effect=AssertionError("network used")),
    ):
        assert resolve_team_name("HOME", 0, "A", "B") == "A"
        with pytest.raises(SourceFormatError):
            resolve_team_name("bad", 0, "A", "B")


def test_the_real_samples_are_unchanged_by_these_tests() -> None:
    if not (SAMPLES / FINISHED).is_file():
        pytest.skip(f"real sample {FINISHED} is absent from tests/fixtures/flashscore")
    before = _hash_folder()
    for name, home, away in MATCHES:
        for position, (side, _kind) in enumerate(_sides_and_kinds(name)):
            resolve_team_name(side, position, home, away)
    assert _hash_folder() == before
