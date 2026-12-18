"""A14 step 1: the event identity (dedupe keys). Offline, MADE UP records.

The GOLDEN tests pin the algorithm: the expected key texts are written into the test. If one of
them fails, the algorithm changed, and EVERY stored key would change with it. Changing a golden
key therefore means a data migration of the stored events, never just a test edit.
"""

import copy
import hashlib
import re
import socket
from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import CardColour, EventStatus, EventType, Source
from fanfeed.domain.events import GoalEvent
from fanfeed.sources.records import EventRecord
from fanfeed.validate.event_identity import (
    INCIDENT_ID_FORMS,
    KEY_VERSION,
    EventIdentityError,
    event_dedupe_key,
    event_dedupe_keys,
    uses_incident_id,
)
from fanfeed.validate.event_update_types import MatchContext
from tests.unit.event_identity_helpers import AWAY, CONTEXT, HOME, card, goal, substitution

KEY_SHAPE = re.compile(r"v1:[0-9a-f]{64}")
FS = Source.FLASHSCORE


def _canonical(parts: list[str]) -> str:
    """The canonical string written out here on its own, to check the golden keys from scratch."""
    return "".join(f"{len(part)}:{part}" for part in parts)


def _hash(parts: list[str]) -> str:
    return "v1:" + hashlib.sha256(_canonical(parts).encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ golden keys

# CHANGING ANY OF THESE MEANS A DATA MIGRATION: every stored dedupe key would change.
GOLDEN: list[tuple[str, list[EventRecord], tuple[str, ...]]] = [
    (
        "flashscore goal, incident form",
        [goal(source=FS, incident_id="tlsZW4uT", assist="Lee Kang-In")],
        ("v1:f6f5053ce2c1a92a091c112751cd0600afeb2d99e53cbab9f5141865618d8a18",),
    ),
    (
        "flashscore card, incident form",
        [card(source=FS, incident_id="abc123")],
        ("v1:3949f0d81ca6014707bea340ec423570d24095338ba4eb55b3584bc8524d7b8d",),
    ),
    (
        "flashscore substitution, incident form",
        [substitution(source=FS, incident_id="xyz789")],
        ("v1:243c6618fe4d9b0ce29e23f2228e23df3f23ff1a4b3160c2081b65b0270a92b1",),
    ),
    (
        "365scores goal with assist, natural form",
        [goal(assist="Lee Kang-In")],
        ("v1:0828c3f0f8881b8a2164d8969fc7af1c480560214fab7f464fb96b890db32168",),
    ),
    (
        "365scores away goal without assist at 81, natural form",
        [goal(team=AWAY, minute=81, player="Alex Grimaldo")],
        ("v1:cdbeb7421a6145b8996a8e84d417393510e3b910851fa5c8fa97c523aef7dd05",),
    ),
    (
        "365scores card with added time and an accent in the name",
        [card(minute=90, added_time=5, player="Dani Ceballós")],
        ("v1:c3cc1b21b4ba35c90e7ab5cbbdf4c6fd3ad9da97857ce6c69b42a4db1405df21",),
    ),
    (
        "365scores substitution, natural form",
        [substitution()],
        ("v1:9031fe25bc81bdc49d6665927a2107d65cac874a9bdfeb39954c6b930bbc8d02",),
    ),
    (
        "365scores goal by an unknown player (empty part)",
        [goal(player="?")],
        ("v1:37ab0c13cb88f922ff4fc059222db14ae34dae108fa7decb8c1b12259afabb88",),
    ),
    (
        "two identical goals: ordinal 1 and ordinal 2",
        [goal(), goal()],
        (
            "v1:f3872aa0b9e329fc70b8151303e5fb35150a79f2f89ac5efeda3a80ea1076cb7",
            "v1:7d3cd765bfdfbb32c635200b8f4f0e6c58019b10e19978d8466c6c5f8326b3e2",
        ),
    ),
    (
        "365scores away substitution in first half added time",
        [substitution(minute=45, added_time=2, team=AWAY)],
        ("v1:d7f40d1f37a92f281a39494c6f82c6afb043e547a0ee0ab3272cc6b574f7a3fb",),
    ),
]


def test_there_are_at_least_eight_golden_cases() -> None:
    assert len(GOLDEN) >= 8
    assert len({key for _, _, keys in GOLDEN for key in keys}) == sum(len(k) for _, _, k in GOLDEN)


@pytest.mark.parametrize(("label", "records", "expected"), GOLDEN, ids=[g[0] for g in GOLDEN])
def test_golden_keys(label: str, records: list[EventRecord], expected: tuple[str, ...]) -> None:
    assert event_dedupe_keys(CONTEXT, records) == expected, label


def test_the_golden_incident_key_follows_the_documented_canonical_string() -> None:
    record = goal(source=FS, incident_id="tlsZW4uT", assist="Lee Kang-In")
    assert event_dedupe_key(CONTEXT, record) == _hash(["I", "match-1", "flashscore", "tlsZW4uT"])


def test_the_golden_natural_key_follows_the_documented_canonical_string() -> None:
    record = goal(assist="Lee Kang-In")
    parts = [
        "N",
        "match-1",
        "scores365",
        "goal",
        "home",
        "6",
        "",
        "marc pubill",
        "lee kang in",
        "1",
    ]
    assert event_dedupe_key(CONTEXT, record) == _hash(parts)


def test_the_canonical_string_is_length_prefixed() -> None:
    assert _canonical(["N", "a:1", ""]) == "1:N3:a:10:"


# ------------------------------------------------------------------ the key text


def test_every_key_has_the_version_prefix_and_a_fixed_shape() -> None:
    assert KEY_VERSION == "v1"
    for _, _records, keys in GOLDEN:
        for key in keys:
            assert KEY_SHAPE.fullmatch(key)
            assert len(key) == 67
    assert KEY_SHAPE.fullmatch(event_dedupe_key(CONTEXT, goal()))


def test_a_key_fits_the_a02_dedupe_key_field() -> None:
    key = event_dedupe_key(CONTEXT, goal())
    event = GoalEvent(
        match_id="match-1",
        minute=6,
        team_id="team-home",
        status=EventStatus.VALID,
        source=Source.SCORES365,
        dedupe_key=key,
        updated_at=datetime(2026, 12, 8, tzinfo=UTC),
        player_name="Marc Pubill",
    )
    assert event.dedupe_key == key


# ------------------------------------------------------------------ which form


def test_the_form_table_lists_flashscore_goal_card_and_substitution_only() -> None:
    assert frozenset((FS, kind) for kind in EventType) == INCIDENT_ID_FORMS
    assert not any(uses_incident_id(Source.SCORES365, kind) for kind in EventType)
    assert not any(uses_incident_id(Source.RUBISCORE, kind) for kind in EventType)


def test_the_incident_form_ignores_every_other_field() -> None:
    first = goal(source=FS, incident_id="id-1", minute=6, player="A B")
    second = goal(source=FS, incident_id="id-1", minute=7, player="C D", assist="E F")
    assert event_dedupe_key(CONTEXT, first) == event_dedupe_key(CONTEXT, second)
    other = goal(source=FS, incident_id="id-2", minute=6, player="A B")
    assert event_dedupe_key(CONTEXT, first) != event_dedupe_key(CONTEXT, other)


def test_the_natural_form_ignores_an_incident_id_a_record_happens_to_carry() -> None:
    plain = goal()
    with_id = goal(incident_id="whatever")
    assert event_dedupe_key(CONTEXT, plain) == event_dedupe_key(CONTEXT, with_id)


def test_a_flashscore_record_without_an_incident_id_is_an_error_without_body_text() -> None:
    with pytest.raises(EventIdentityError) as caught:
        event_dedupe_key(CONTEXT, goal(source=FS, player="Secret Player"))
    assert "Secret" not in str(caught.value)
    with pytest.raises(EventIdentityError, match="position 1"):
        event_dedupe_keys(CONTEXT, [goal(), goal(source=FS)])


# ------------------------------------------------------------------ key rules


def test_two_events_that_differ_only_in_the_ordinal_get_different_keys() -> None:
    record = goal()
    assert event_dedupe_key(CONTEXT, record, ordinal=1) != event_dedupe_key(
        CONTEXT, record, ordinal=2
    )
    assert event_dedupe_key(CONTEXT, record) == event_dedupe_key(CONTEXT, record, ordinal=1)


def test_a_bad_ordinal_raises() -> None:
    for ordinal in (0, -1):
        with pytest.raises(EventIdentityError):
            event_dedupe_key(CONTEXT, goal(), ordinal=ordinal)


def test_the_same_event_under_two_sources_gets_two_keys() -> None:
    first = event_dedupe_key(CONTEXT, goal(source=Source.SCORES365))
    second = event_dedupe_key(CONTEXT, goal(source=Source.RUBISCORE))
    assert first != second
    a = event_dedupe_key(CONTEXT, goal(source=FS, incident_id="same"))
    b = event_dedupe_key(CONTEXT, goal(source=Source.SCORES365, incident_id="same"))
    assert a != b


def test_a_different_match_id_gives_a_different_key() -> None:
    other = MatchContext("match-2", "team-home", "team-away", HOME, AWAY)
    assert event_dedupe_key(CONTEXT, goal()) != event_dedupe_key(other, goal())
    record = goal(source=FS, incident_id="id-1")
    assert event_dedupe_key(CONTEXT, record) != event_dedupe_key(other, record)


@pytest.mark.parametrize(
    "changed",
    [
        goal(minute=7),
        goal(added_time=1),
        goal(player="Marc Pubillo"),
        goal(assist="Lee Kang-In"),
        goal(team=AWAY),
    ],
)
def test_a_changed_part_under_the_natural_form_gives_a_different_key(changed: EventRecord) -> None:
    assert event_dedupe_key(CONTEXT, changed) != event_dedupe_key(CONTEXT, goal())


def test_a_corrected_player_name_that_normalizes_the_same_keeps_the_key() -> None:
    base = event_dedupe_key(CONTEXT, goal(player="Dani Ceballos"))
    for spelling in ("Dani Ceballós", "DANI  CEBALLOS", "dani ceballos."):
        assert event_dedupe_key(CONTEXT, goal(player=spelling)) == base


def test_an_unknown_player_gives_an_empty_part_and_still_a_valid_key() -> None:
    key = event_dedupe_key(CONTEXT, goal(player="?"))
    assert KEY_SHAPE.fullmatch(key)
    parts = ["N", "match-1", "scores365", "goal", "home", "6", "", "", "", "1"]
    assert key == _hash(parts)


def test_a_missing_assist_and_a_goal_without_one_are_the_same_empty_part() -> None:
    assert event_dedupe_key(CONTEXT, goal(assist=None)) == event_dedupe_key(
        CONTEXT, goal(assist="?")
    )


def test_the_card_colour_is_not_part_of_the_key() -> None:
    yellow = card(colour=CardColour.YELLOW)
    red = card(colour=CardColour.RED)
    assert event_dedupe_key(CONTEXT, yellow) == event_dedupe_key(CONTEXT, red)


def test_the_kind_is_part_of_the_key() -> None:
    assert event_dedupe_key(CONTEXT, goal(player="A B")) != event_dedupe_key(
        CONTEXT, card(team=HOME, minute=6, player="A B")
    )


def test_substitution_players_are_primary_on_and_secondary_off() -> None:
    swapped = substitution(player_on="Daniel Martinez", player_off="Alex Grimaldo")
    assert event_dedupe_key(CONTEXT, substitution()) != event_dedupe_key(CONTEXT, swapped)


def test_a_team_that_is_neither_side_is_an_error_without_names() -> None:
    with pytest.raises(EventIdentityError) as caught:
        event_dedupe_keys(CONTEXT, [goal(team="Somebody Else")])
    assert "Somebody" not in str(caught.value)


# ------------------------------------------------------------------ the list helper


def test_the_helper_assigns_ordinals_in_source_order() -> None:
    records: list[EventRecord] = [goal(), goal(minute=9), goal(), goal()]
    keys = event_dedupe_keys(CONTEXT, records)
    assert keys[0] == event_dedupe_key(CONTEXT, goal(), ordinal=1)
    assert keys[1] == event_dedupe_key(CONTEXT, goal(minute=9), ordinal=1)
    assert keys[2] == event_dedupe_key(CONTEXT, goal(), ordinal=2)
    assert keys[3] == event_dedupe_key(CONTEXT, goal(), ordinal=3)
    assert len(set(keys)) == 4


def test_the_helper_is_stable_and_returns_one_key_per_record() -> None:
    records: list[EventRecord] = [goal(), card(), goal(), substitution(), card()]
    assert event_dedupe_keys(CONTEXT, records) == event_dedupe_keys(CONTEXT, list(records))
    assert len(event_dedupe_keys(CONTEXT, records)) == len(records)
    assert event_dedupe_keys(CONTEXT, []) == ()


def test_the_ordinal_depends_on_the_source_order_not_on_the_content() -> None:
    a, b = goal(), goal()
    assert event_dedupe_keys(CONTEXT, [a, b]) == event_dedupe_keys(CONTEXT, [b, a])


def test_a_repeated_incident_id_raises_with_the_positions() -> None:
    records: list[EventRecord] = [
        goal(source=FS, incident_id="x"),
        card(source=FS, incident_id="x"),
    ]
    # Different kinds with the same incident id: the key does not use the kind, so it repeats.
    with pytest.raises(EventIdentityError, match="position 1.*position 0"):
        event_dedupe_keys(CONTEXT, records)


def test_events_of_two_sources_in_one_list_keep_separate_keys() -> None:
    records: list[EventRecord] = [goal(source=Source.SCORES365), goal(source=Source.RUBISCORE)]
    keys = event_dedupe_keys(CONTEXT, records)
    assert keys[0] != keys[1]
    # Each source starts its own ordinal at 1: the source is part of the identical parts.
    assert keys[0] == event_dedupe_key(CONTEXT, records[0], ordinal=1)
    assert keys[1] == event_dedupe_key(CONTEXT, records[1], ordinal=1)


# ------------------------------------------------------------------ purity


def test_the_functions_never_change_their_inputs() -> None:
    records: list[EventRecord] = [
        goal(assist="Lee Kang-In"),
        goal(source=FS, incident_id="a"),
        card(),
        substitution(),
    ]
    before = copy.deepcopy(records)
    context_before = copy.deepcopy(CONTEXT)
    event_dedupe_keys(CONTEXT, records)
    event_dedupe_key(CONTEXT, records[0])
    assert records == before
    assert context_before == CONTEXT


def test_the_functions_use_no_network_and_no_clock() -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("must not be called")

    records: list[EventRecord] = [goal(), goal(source=FS, incident_id="a")]
    with (
        patch.object(socket, "socket", boom),
        patch.object(socket, "create_connection", boom),
        patch("time.time", boom),
        patch("time.monotonic", boom),
        patch("time.perf_counter", boom),
    ):
        assert len(event_dedupe_keys(CONTEXT, records)) == 2
