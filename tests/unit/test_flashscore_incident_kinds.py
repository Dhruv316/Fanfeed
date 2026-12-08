"""Flashscore incident kind mapping (A13b step 1). Offline: nothing here touches the network.

Two kinds of input:
- the REAL samples in tests/fixtures/flashscore (read only; a test is skipped, with a reason,
  when a sample is absent). They are read with plain methods of this file (`json` and a regular
  expression), NOT with the A13 reader and NOT with the code under test, so the expected values
  are proven against the files and not against the mapping;
- kinds and reasons MADE UP in this file. They prove how the lookup treats an unknown value and
  say nothing about the real site. The real names of an own goal, a red card, a second yellow
  card or a missed penalty are NOT known (no sample), so a made-up name proves nothing about them.
"""

import hashlib
import json
import re
import socket
from collections import Counter
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import CardColour, EventType
from fanfeed.sources.flashscore.incident_kinds import (
    GOAL_REASON_TABLE,
    INCIDENT_KIND_TABLE,
    SEEN_BUT_UNMAPPED_INCIDENT_KINDS,
    GoalReasonRow,
    GoalVariant,
    IncidentKindLookup,
    IncidentKindRow,
    IncidentRole,
    _index_by_raw_kind,
    lookup_incident_kind,
    map_goal_reasons,
)

SAMPLES = Path(__file__).resolve().parents[1] / "fixtures" / "flashscore"
FINISHED = "lineups_finished_20261207-105333.json"
LIVE = "match_detail_live_20261129-164504.json"
KIND_WORD = re.compile(r"EventIncident[A-Za-z]*")


def _sample_text(name: str) -> str:
    path = SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/flashscore")
    return path.read_text(encoding="utf-8")


def _wrappers(name: str) -> list[dict[str, Any]]:
    """The incident wrappers of a `dlie2` sample, by walking its JSON (not by the reader)."""
    answer = json.loads(_sample_text(name))
    found: list[dict[str, Any]] = []
    for participant in answer["data"]["findEventById"]["eventParticipants"]:
        for player in participant["lineup"]["players"]:
            found.extend(player["incidents"])
    return found


def _hash_folder() -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(SAMPLES.glob("*"))
        if path.is_file()
    }


# ----------------------------------------------------------------------------------------------
# One test per mapped row, with a value copied from a real sample.
# ----------------------------------------------------------------------------------------------

# Each value is the wrapper `__typename` of an incident of lineups_finished_20261207-105333.json,
# at eventParticipants[i].lineup.players[j].incidents[k]. The reader's position of the entry is
# given too.
MAPPED_ROWS = [
    # position 0: i=0, j=2, k=0, a goal of Pubill M. (HOME), 6'
    pytest.param("EventIncidentGoal", EventType.GOAL, IncidentRole.GOAL, None, id="goal"),
    # position 10: i=0, j=10, k=0, the assist of that goal, Lee Kang-In (HOME), 6'
    pytest.param(
        "EventIncidentAssistance", EventType.GOAL, IncidentRole.GOAL_ASSIST, None, id="assist"
    ),
    # position 21: i=1, j=2, k=0, a yellow card of Bartra M. (AWAY), 78'
    pytest.param(
        "EventIncidentYellowCard",
        EventType.CARD,
        IncidentRole.CARD,
        CardColour.YELLOW,
        id="yellow-card",
    ),
    # position 12: i=0, j=13, k=0, the player coming on, Grimaldo A. (HOME), 73'
    pytest.param(
        "EventIncidentSubstitutionIn",
        EventType.SUBSTITUTION,
        IncidentRole.SUBSTITUTION_ON,
        None,
        id="substitution-on",
    ),
    # position 4: i=0, j=5, k=2, the player going off, Simeone G. (HOME), 87'
    pytest.param(
        "EventIncidentSubstitutionOut",
        EventType.SUBSTITUTION,
        IncidentRole.SUBSTITUTION_OFF,
        None,
        id="substitution-off",
    ),
]


@pytest.mark.parametrize(("raw_kind", "event_type", "role", "colour"), MAPPED_ROWS)
def test_a_mapped_row_gives_its_event_kind(
    raw_kind: str, event_type: EventType, role: IncidentRole, colour: CardColour | None
) -> None:
    lookup = lookup_incident_kind(raw_kind)
    assert lookup.is_recognised
    assert lookup.raw_kind == raw_kind
    assert lookup.row is not None
    assert lookup.row.raw_kind == raw_kind
    assert lookup.row.event_type is event_type
    assert lookup.row.role is role
    assert lookup.row.card_colour is colour


@pytest.mark.parametrize(("raw_kind", "event_type", "role", "colour"), MAPPED_ROWS)
def test_the_copied_kind_is_in_the_real_sample_text(
    raw_kind: str, event_type: EventType, role: IncidentRole, colour: CardColour | None
) -> None:
    # Proves the value above was really copied from the file (the raw text, not the code).
    assert f'"__typename":"{raw_kind}"' in _sample_text(FINISHED)


def test_the_five_copied_rows_are_the_whole_table() -> None:
    copied = {param.values[0] for param in MAPPED_ROWS}
    assert copied == {row.raw_kind for row in INCIDENT_KIND_TABLE}
    assert len(INCIDENT_KIND_TABLE) == len(MAPPED_ROWS)


def test_an_assist_is_part_of_a_goal_and_never_a_card_or_substitution() -> None:
    row = lookup_incident_kind("EventIncidentAssistance").row
    assert row is not None
    assert row.event_type is EventType.GOAL
    assert row.role is IncidentRole.GOAL_ASSIST


# ----------------------------------------------------------------------------------------------
# Real samples: every kind that occurs is mapped or deliberately listed as unmapped.
# ----------------------------------------------------------------------------------------------


def test_every_incident_kind_in_every_real_json_sample_is_mapped_or_listed_as_unmapped() -> None:
    files = sorted(SAMPLES.glob("*.json"))
    if not files:
        pytest.skip("no real JSON samples in tests/fixtures/flashscore")
    seen: set[str] = set()
    for path in files:
        seen.update(KIND_WORD.findall(path.read_text(encoding="utf-8")))
    if not seen:
        pytest.skip("no incident kind words in the real samples")
    known = {row.raw_kind for row in INCIDENT_KIND_TABLE} | SEEN_BUT_UNMAPPED_INCIDENT_KINDS
    unknown = seen - known
    assert not unknown, f"incident kinds that are neither mapped nor listed: {unknown}"


def test_the_kinds_of_the_finished_sample_are_counted_two_ways() -> None:
    # Counts copied from docs/BUILD_LOG.md ("Incident kinds in match A, with counts"), made there
    # with grep. Here: a walk over the JSON and a count of the raw text must both agree.
    expected = {
        "EventIncidentGoal": 11,
        "EventIncidentAssistance": 10,
        "EventIncidentSubstitutionIn": 9,
        "EventIncidentSubstitutionOut": 9,
        "EventIncidentYellowCard": 2,
    }
    walked = Counter(wrapper["__typename"] for wrapper in _wrappers(FINISHED))
    assert dict(walked) == expected
    text = _sample_text(FINISHED)
    for kind, count in expected.items():
        assert text.count(f'"{kind}"') == count


def test_the_kinds_of_the_live_sample_are_counted_two_ways() -> None:
    walked = Counter(wrapper["__typename"] for wrapper in _wrappers(LIVE))
    assert dict(walked) == {"EventIncidentYellowCard": 1}
    assert _sample_text(LIVE).count('"EventIncidentYellowCard"') == 1


def test_every_kind_of_the_table_occurs_in_a_real_sample() -> None:
    # No row is invented: each raw kind of the table is in at least one real sample.
    text = _sample_text(FINISHED) + _sample_text(LIVE)
    for row in INCIDENT_KIND_TABLE:
        assert f'"{row.raw_kind}"' in text


def test_every_incident_of_the_real_samples_is_recognised() -> None:
    for name in (FINISHED, LIVE):
        for wrapper in _wrappers(name):
            assert lookup_incident_kind(wrapper["__typename"]).is_recognised


def test_the_unmapped_list_and_the_table_do_not_overlap() -> None:
    mapped = {row.raw_kind for row in INCIDENT_KIND_TABLE}
    assert not mapped & SEEN_BUT_UNMAPPED_INCIDENT_KINDS


# ----------------------------------------------------------------------------------------------
# Goal reasons: regular goal and penalty goal, from the real sample.
# ----------------------------------------------------------------------------------------------


def test_the_goals_of_the_real_sample_are_ten_regular_and_one_penalty() -> None:
    goals = [w for w in _wrappers(FINISHED) if w["__typename"] == "EventIncidentGoal"]
    variants = Counter(map_goal_reasons(tuple(goal["incident"]["reasons"])) for goal in goals)
    assert variants == {GoalVariant.REGULAR: 10, GoalVariant.PENALTY: 1}


def test_a_goal_without_reasons_is_regular() -> None:
    # Copied from position 0 of lineups_finished_20261207-105333.json: `"reasons":[]`.
    assert map_goal_reasons(()) is GoalVariant.REGULAR


def test_a_goal_with_the_reason_penalty_is_a_penalty_goal() -> None:
    # Copied from position 13 (i=0, j=13, k=1, Grimaldo A., 81'): `"reasons":["Penalty"]`.
    assert '"reasons":["Penalty"]' in _sample_text(FINISHED)
    assert map_goal_reasons(("Penalty",)) is GoalVariant.PENALTY


@pytest.mark.parametrize(
    "reasons",
    [
        pytest.param(("Own goal",), id="made-up-own-goal-reason"),
        pytest.param(("Penalty", "Tripping"), id="made-up-penalty-and-another"),
        pytest.param(("Penalty", "Penalty"), id="made-up-penalty-twice"),
        pytest.param(("penalty",), id="made-up-other-case"),
        pytest.param(("Penalty ",), id="made-up-trailing-space"),
        pytest.param(("",), id="made-up-empty-reason"),
        pytest.param(None, id="no-reasons-list"),
    ],
)
def test_reasons_that_are_not_in_the_table_are_not_guessed(reasons: tuple[str, ...] | None) -> None:
    assert map_goal_reasons(reasons) is None


def test_the_goal_reason_table_holds_exactly_the_two_observed_rows() -> None:
    assert [(row.raw_reasons, row.variant) for row in GOAL_REASON_TABLE] == [
        ((), GoalVariant.REGULAR),
        (("Penalty",), GoalVariant.PENALTY),
    ]


# ----------------------------------------------------------------------------------------------
# Unrecognised kinds: MADE UP names. Never a crash, never a guess.
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw_kind",
    [
        pytest.param("EventIncidentOwnGoal", id="made-up-own-goal-name"),
        pytest.param("EventIncidentRedCard", id="made-up-red-card-name"),
        pytest.param("EventIncidentYellowRedCard", id="made-up-second-yellow-name"),
        pytest.param("EventIncidentPenaltyMissed", id="made-up-missed-penalty-name"),
        pytest.param("EventIncidentVarDecision", id="made-up-var-name"),
        pytest.param("", id="made-up-empty"),
        pytest.param(" EventIncidentGoal", id="made-up-leading-space"),
        pytest.param("EventIncidentGoal ", id="made-up-trailing-space"),
        pytest.param("eventincidentgoal", id="made-up-lower-case"),
        pytest.param("EventIncidentGoal\n", id="made-up-newline"),
        pytest.param("goal", id="made-up-bare-word"),
        pytest.param("x" * 10_000, id="made-up-very-long"),
        pytest.param("\u00c9v\u00e9nement \u26bd", id="made-up-non-ascii"),
    ],
)
def test_an_unknown_kind_is_reported_as_unrecognised(raw_kind: str) -> None:
    lookup = lookup_incident_kind(raw_kind)
    assert isinstance(lookup, IncidentKindLookup)
    assert not lookup.is_recognised
    assert lookup.row is None
    assert lookup.raw_kind == raw_kind


# ----------------------------------------------------------------------------------------------
# The table and the result types.
# ----------------------------------------------------------------------------------------------


def test_the_table_is_immutable_and_has_unique_kinds() -> None:
    assert isinstance(INCIDENT_KIND_TABLE, tuple)
    assert isinstance(GOAL_REASON_TABLE, tuple)
    assert len({row.raw_kind for row in INCIDENT_KIND_TABLE}) == len(INCIDENT_KIND_TABLE)
    with pytest.raises(FrozenInstanceError):
        INCIDENT_KIND_TABLE[0].raw_kind = "other"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        GOAL_REASON_TABLE[0].variant = GoalVariant.PENALTY  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        lookup_incident_kind("EventIncidentGoal").raw_kind = "other"  # type: ignore[misc]


def test_only_yellow_is_mapped_because_no_other_card_is_in_a_sample() -> None:
    colours = {row.card_colour for row in INCIDENT_KIND_TABLE if row.card_colour is not None}
    assert colours == {CardColour.YELLOW}


def test_a_card_row_has_a_colour_and_no_other_row_has_one() -> None:
    for row in INCIDENT_KIND_TABLE:
        assert (row.role is IncidentRole.CARD) == (row.card_colour is not None)


def test_a_duplicate_raw_kind_in_a_table_is_refused() -> None:
    goal = IncidentKindRow("EventIncidentGoal", EventType.GOAL, IncidentRole.GOAL)
    with pytest.raises(ValueError, match="twice"):
        _index_by_raw_kind((goal, goal))


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(
            lambda: IncidentKindRow("K", EventType.GOAL, IncidentRole.GOAL, CardColour.YELLOW),
            id="made-up-goal-with-a-colour",
        ),
        pytest.param(
            lambda: IncidentKindRow("K", EventType.CARD, IncidentRole.CARD),
            id="made-up-card-without-a-colour",
        ),
        pytest.param(
            lambda: IncidentKindRow("K", EventType.CARD, IncidentRole.GOAL),
            id="made-up-role-and-type-disagree",
        ),
        pytest.param(
            lambda: IncidentKindRow("", EventType.GOAL, IncidentRole.GOAL),
            id="made-up-empty-kind",
        ),
        pytest.param(
            lambda: IncidentKindRow(" K", EventType.GOAL, IncidentRole.GOAL),
            id="made-up-padded-kind",
        ),
    ],
)
def test_a_row_that_does_not_make_sense_is_refused(build: Any) -> None:
    with pytest.raises(ValueError):
        build()


def test_a_goal_reason_row_keeps_its_values() -> None:
    row = GoalReasonRow(("A",), GoalVariant.REGULAR)
    assert row.raw_reasons == ("A",)
    assert row.variant is GoalVariant.REGULAR


# ----------------------------------------------------------------------------------------------
# No network, and the real samples stay as they are.
# ----------------------------------------------------------------------------------------------


def test_mapping_never_touches_the_network() -> None:
    with (
        patch.object(socket, "socket", side_effect=AssertionError("network used")),
        patch.object(socket, "getaddrinfo", side_effect=AssertionError("network used")),
        patch.object(socket, "create_connection", side_effect=AssertionError("network used")),
    ):
        for row in INCIDENT_KIND_TABLE:
            assert lookup_incident_kind(row.raw_kind).row is row
        assert not lookup_incident_kind("MADE UP").is_recognised
        assert map_goal_reasons(("Penalty",)) is GoalVariant.PENALTY


def test_the_real_samples_are_unchanged_by_these_tests() -> None:
    if not (SAMPLES / FINISHED).is_file():
        pytest.skip(f"real sample {FINISHED} is absent from tests/fixtures/flashscore")
    before = _hash_folder()
    for name in (FINISHED, LIVE):
        for wrapper in _wrappers(name):
            lookup_incident_kind(wrapper["__typename"])
            map_goal_reasons(tuple(wrapper["incident"]["reasons"]))
    assert _hash_folder() == before
