"""Flashscore raw lineup reader and lineup request reuse (A13a). Offline: no network.

Two kinds of input:
- the REAL samples in tests/fixtures/flashscore (read only; a test is skipped, with a reason, when
  a sample is absent). Counts are checked against counts made by plain text methods on the raw
  file (`re` on the text), not by the reader's logic. The hand-checked players were read by the
  author from the raw files (see the comment above each group);
- JSON that is MADE UP in this file (never saved under tests/fixtures). It proves how the reader
  treats odd values and says nothing about the real site.
"""

import hashlib
import json
import re
import socket
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.fetch.request_headers import clean_request_headers
from fanfeed.sources.flashscore import incidents_config
from fanfeed.sources.flashscore.incidents_config import (
    FLASHSCORE_INCIDENTS_CONFIG,
    build_incidents_url,
)
from fanfeed.sources.flashscore.incidents_reader import read_raw_incident_entries
from fanfeed.sources.flashscore.lineups_reader import (
    RawLineupEntries,
    RawLineupEntry,
    RawPlayerRole,
    read_raw_lineup_entries,
)

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
NOTES = SAMPLES / "_notes.md"
FETCHED_AT = datetime(2026, 12, 20, 21, 0, tzinfo=UTC)

OFFICIAL = "lineups_not_started_20261220-153544.json"  # Arsenal v Manchester Utd, official
FINISHED = "lineups_finished_20261207-105333.json"  # Atletico Madrid v Betis, finished
LIVE = "match_detail_live_20261129-164504.json"  # Arsenal v Manchester City, in play
PREDICTED = "lineups_lineup_unpublished_20261219-151852.json"  # Liverpool v Tottenham, predicted
FORM_QUERY = "lineups_lineup_unpublished_20261219-151851.json"  # same match, form and table data
MISSING_QUERY = "match_detail_live_20261129-164505.json"  # missing players query (dmpe2)
DELTA_QUERY = "match_detail_live_20261129-164505-2.json"  # live delta (dlieu)
OFFICIAL_SAMPLES = (OFFICIAL, FINISHED, LIVE)
# Players per team in each sample, counted by hand from the raw files (see the study).
EXPECTED_COUNTS = {
    OFFICIAL: (20, 20),
    FINISHED: (23, 23),
    LIVE: (20, 20),
    PREDICTED: (11, 11),
}


def _bytes(name: str) -> bytes:
    path = SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/flashscore")
    return path.read_bytes()


def _response(body: bytes) -> RawResponse:
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/pq_graphql",
        status=200,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def _read(name: str) -> RawLineupEntries:
    return read_raw_lineup_entries(_response(_bytes(name)))


def _per_team(result: RawLineupEntries) -> tuple[int, int]:
    home = sum(1 for e in result.entries if e.participant_index == 0)
    return home, len(result.entries) - home


def _independent_player_counts(name: str) -> tuple[int, int]:
    """Players per team by a plain text method: every player has exactly one `"number":"` key.

    The raw text is cut at each participant start. No JSON parsing and no reader code is used.
    """
    text = _bytes(name).decode("utf-8")
    chunks = re.split(r'"__typename":"EventParticipant","id":"', text)[1:3]
    assert len(chunks) == 2
    return chunks[0].count('"number":"'), chunks[1].count('"number":"')


def _independent_group_sizes(name: str, group_type: str) -> list[int]:
    """Size of each `groupType` group by a plain regular expression on the raw text."""
    text = _bytes(name).decode("utf-8")
    pattern = rf'"groupType":"{group_type}"[^\]]*?"playerIds":\[([^\]]*)\]'
    return [len(m.split(",")) for m in re.findall(pattern, text)]


# ---------- real samples: counts ----------


@pytest.mark.parametrize("name", [*OFFICIAL_SAMPLES, PREDICTED])
def test_entry_count_per_team_equals_the_independent_count(name: str) -> None:
    result = _read(name)
    assert _per_team(result) == _independent_player_counts(name) == EXPECTED_COUNTS[name]
    assert [e.position for e in result.entries] == list(range(len(result.entries)))


@pytest.mark.parametrize("name", OFFICIAL_SAMPLES)
def test_official_lineups_have_eleven_starters_per_team(name: str) -> None:
    result = _read(name)
    assert _independent_group_sizes(name, "STARTERS") == [11, 11]
    for index in (0, 1):
        starters = [
            e
            for e in result.entries
            if e.participant_index == index and e.group_types == ("STARTERS",)
        ]
        assert len(starters) == 11
        # The starters are the first eleven players of the list (observed in all samples).
        assert [e.list_index for e in starters] == list(range(11))


@pytest.mark.parametrize(("name", "bench"), [(OFFICIAL, 9), (LIVE, 9), (FINISHED, 12)])
def test_official_bench_sizes(name: str, bench: int) -> None:
    result = _read(name)
    assert _independent_group_sizes(name, "SUBSTITUTES") == [bench, bench]
    for index in (0, 1):
        found = [
            e
            for e in result.entries
            if e.participant_index == index and e.group_types == ("SUBSTITUTES",)
        ]
        assert len(found) == bench


def test_every_player_is_in_exactly_one_group() -> None:
    for name in (*OFFICIAL_SAMPLES, PREDICTED):
        assert all(len(e.group_types) == 1 for e in _read(name).entries), name


def test_predicted_sample_has_one_group_of_eleven_and_no_bench() -> None:
    result = _read(PREDICTED)
    assert _independent_group_sizes(PREDICTED, "PREDICTED_STARTERS") == [11, 11]
    assert {e.group_types for e in result.entries} == {("PREDICTED_STARTERS",)}


# ---------- real samples: raw facts that tell predicted, official and absent apart ----------


def test_official_samples_hold_the_lineup_block_only() -> None:
    for name in OFFICIAL_SAMPLES:
        for part in _read(name).participants:
            assert part.predicted is None
            assert part.official is not None
            assert part.official.typename == "Lineup"
            assert part.official.used_substitutions is not None
            assert part.official.players_with_incidents_key == part.official.players_count
            assert {g.group_type for g in part.official.groups or ()} == {
                "STARTERS",
                "SUBSTITUTES",
            }


def test_predicted_sample_holds_the_predicted_block_only() -> None:
    result = _read(PREDICTED)
    assert result.event_stage is None
    assert result.should_update is None
    for part in result.participants:
        assert part.official is None
        assert part.predicted is not None
        assert part.predicted.typename == "PredictedLineup"
        assert part.predicted.used_substitutions is None
        assert part.predicted.players_with_incidents_key == 0
        assert [g.group_type for g in part.predicted.groups or ()] == ["PREDICTED_STARTERS"]
    assert {e.block_key for e in result.entries} == {"predictedLineup"}


def test_the_not_started_official_sample_says_not_started() -> None:
    result = _read(OFFICIAL)
    assert (result.event_stage, result.event_stage_type, result.should_update) == (1, 1, True)
    assert all(e.block_key == "lineup" for e in result.entries)


def test_live_and_finished_stage_values() -> None:
    assert _read(LIVE).event_stage_type == 2
    finished = _read(FINISHED)
    assert (finished.event_stage, finished.event_stage_type) == (3, 3)
    assert finished.should_update is False


@pytest.mark.parametrize("name", [FORM_QUERY, MISSING_QUERY])
def test_answers_without_a_players_list_give_no_entries(name: str) -> None:
    # Observed: other queries about the same events (form tables, missing players). They hold no
    # lineup players, which is NOT the same as an unpublished `dlie2` answer (never captured).
    result = _read(name)
    assert result.entries == ()
    for part in result.participants:
        assert part.predicted is None
        if part.official is not None:
            assert part.official.players_count is None


def test_missing_players_are_counted_as_skipped_not_as_entries() -> None:
    result = _read(MISSING_QUERY)
    # Observed: two missing players in the HOME block, one in the AWAY block, none unsure.
    assert result.skipped_non_players == 3


def test_coaches_are_counted_as_skipped() -> None:
    assert _read(OFFICIAL).skipped_non_players == 2  # one coach per team
    assert _read(PREDICTED).skipped_non_players == 2
    assert _read(FINISHED).skipped_non_players == 2


def test_the_live_delta_answer_is_an_unrecognised_structure() -> None:
    with pytest.raises(SourceFormatError):
        _read(DELTA_QUERY)


# ---------- real samples: finished and live starters are the starters at kickoff ----------


def test_substituted_starters_stay_in_the_starters_group() -> None:
    # Observed in the finished sample: five HOME starters have a SubstitutionOut incident and all
    # five are still in STARTERS; the five who came on are in SUBSTITUTES.
    entries = _read(FINISHED).entries
    out = read_raw_incident_entries(_response(_bytes(FINISHED)))
    out_ids = {
        e.holder_id
        for e in out.entries
        if e.typename == "EventIncidentSubstitutionOut" and e.participant_side == "HOME"
    }
    in_ids = {
        e.holder_id
        for e in out.entries
        if e.typename == "EventIncidentSubstitutionIn" and e.participant_side == "HOME"
    }
    by_id = {e.player_id: e for e in entries if e.participant_side == "HOME"}
    assert len(out_ids) == len(in_ids) == 5
    assert all(by_id[i].group_types == ("STARTERS",) for i in out_ids)
    assert all(by_id[i].group_types == ("SUBSTITUTES",) for i in in_ids)


# ---------- real samples: hand-checked entries ----------


def _expected(**values: Any) -> dict[str, Any]:
    return values


GK = (RawPlayerRole(suffix="(G)", title="Goalkeeper"),)
CAPTAIN = (RawPlayerRole(suffix="(C)", title="Captain"),)

# Read by the author from lineups_not_started_20261220-153544.json (raw text): each player object
# with id, fieldName, listName, number, playerRoles and participant.url; the formation rows from
# `formation.lines[0].rows` of the same participant; the group from `groups[].playerIds`.
OFFICIAL_HAND = [
    # Arsenal (HOME), the goalkeeper and a starter.
    _expected(
        player_id="nkVV0IXb",
        side="HOME",
        pid="AeKnlZrI",
        name="Arsenal",
        index=0,
        group="STARTERS",
        field="Raya",
        list_name="Raya D.",
        number="1",
        team="Spain",
        url="raya-david",
        roles=GK,
        place=(1, 0, 0),
    ),
    # The captain, a starter in the third row (row 3, middle of three).
    _expected(
        player_id="ID32TGhp",
        side="HOME",
        pid="AeKnlZrI",
        name="Arsenal",
        index=8,
        group="STARTERS",
        field="Odegaard",
        list_name="Odegaard M.",
        number="8",
        team="Norway",
        url="odegaard-martin",
        roles=CAPTAIN,
        place=(1, 3, 1),
    ),
    # A bench defender: no role, not in the formation.
    _expected(
        player_id="EgIM3sB7",
        side="HOME",
        pid="AeKnlZrI",
        name="Arsenal",
        index=13,
        group="SUBSTITUTES",
        field="Saliba",
        list_name="Saliba W.",
        number="2",
        team="France",
        url="saliba-william",
        roles=(),
        place=None,
    ),
    # A bench goalkeeper (number 13).
    _expected(
        player_id="Yq2dyUwN",
        side="HOME",
        pid="AeKnlZrI",
        name="Arsenal",
        index=11,
        group="SUBSTITUTES",
        field="Arrizabalaga",
        list_name="Arrizabalaga K.",
        number="13",
        team="Spain",
        url="arrizabalaga-kepa",
        roles=GK,
        place=None,
    ),
    # Manchester Utd (AWAY): goalkeeper, captain, bench forward.
    _expected(
        player_id="UFssg7X4",
        side="AWAY",
        pid="ILNfnDDU",
        name="Manchester Utd",
        index=0,
        group="STARTERS",
        field="Lammens",
        list_name="Lammens S.",
        number="1",
        team="Belgium",
        url="lammens-senne",
        roles=GK,
        place=(1, 0, 0),
    ),
    _expected(
        player_id="GYvAMDm2",
        side="AWAY",
        pid="ILNfnDDU",
        name="Manchester Utd",
        index=8,
        group="STARTERS",
        field="Fernandes",
        list_name="Fernandes B.",
        number="8",
        team="Portugal",
        url="fernandes-bruno",
        roles=CAPTAIN,
        place=(1, 3, 1),
    ),
    _expected(
        player_id="CCdlIA7L",
        side="AWAY",
        pid="ILNfnDDU",
        name="Manchester Utd",
        index=16,
        group="SUBSTITUTES",
        field="Zirkzee",
        list_name="Zirkzee J.",
        number="11",
        team="Netherlands",
        url="zirkzee-joshua",
        roles=(),
        place=None,
    ),
]

# Read by the author from lineups_lineup_unpublished_20261219-151852.json (raw text), same way.
PREDICTED_HAND = [
    _expected(
        player_id="UZrQ3bwP",
        side="HOME",
        pid="UyPWd3Rk",
        name="Liverpool",
        index=0,
        group="PREDICTED_STARTERS",
        field="Alisson",
        list_name="Alisson",
        number="1",
        team="Brazil",
        url="alisson",
        roles=GK,
        place=(1, 0, 0),
    ),
    _expected(
        player_id="dERKtqoo",
        side="HOME",
        pid="UyPWd3Rk",
        name="Liverpool",
        index=5,
        group="PREDICTED_STARTERS",
        field="Szoboszlai",
        list_name="Szoboszlai D.",
        number="8",
        team="Hungary",
        url="szoboszlai-dominik",
        roles=(),
        place=(1, 2, 0),
    ),
    _expected(
        player_id="p41IV42c",
        side="HOME",
        pid="UyPWd3Rk",
        name="Liverpool",
        index=10,
        group="PREDICTED_STARTERS",
        field="Isak",
        list_name="Isak A.",
        number="9",
        team="Sweden",
        url="isak-alexander",
        roles=(),
        place=(1, 4, 0),
    ),
    _expected(
        player_id="hv1U4aGj",
        side="AWAY",
        pid="zZRvesd2",
        name="Tottenham",
        index=0,
        group="PREDICTED_STARTERS",
        field="Kinsky",
        list_name="Kinsky A.",
        number="31",
        team="Czech Republic",
        url="kinsky-antonin",
        roles=GK,
        place=(1, 0, 0),
    ),
]


def _check(entry: RawLineupEntry, want: dict[str, Any], block_key: str) -> None:
    assert entry.player_id == want["player_id"] == entry.player_participant_id
    assert entry.participant_side == want["side"]
    assert entry.participant_id == want["pid"]
    assert entry.participant_name == want["name"]
    assert entry.block_key == block_key
    assert entry.list_index == want["index"]
    assert entry.group_types == (want["group"],)
    assert entry.field_name == want["field"]
    assert entry.list_name == want["list_name"]
    assert entry.number == want["number"]
    assert entry.gender == ("MEN" if block_key == "lineup" else None)
    assert entry.team_name == want["team"]
    assert entry.url == want["url"]
    assert entry.roles == want["roles"]
    place = want["place"]
    assert (entry.formation_line, entry.formation_row, entry.formation_column) == (
        place if place is not None else (None, None, None)
    )


@pytest.mark.parametrize("want", OFFICIAL_HAND, ids=lambda w: w["player_id"])
def test_official_hand_checked_entries(want: dict[str, Any]) -> None:
    entries = {e.player_id: e for e in _read(OFFICIAL).entries}
    _check(entries[want["player_id"]], want, "lineup")


@pytest.mark.parametrize("want", PREDICTED_HAND, ids=lambda w: w["player_id"])
def test_predicted_hand_checked_entries(want: dict[str, Any]) -> None:
    entries = {e.player_id: e for e in _read(PREDICTED).entries}
    _check(entries[want["player_id"]], want, "predictedLineup")


@pytest.mark.parametrize("want", [*OFFICIAL_HAND, *PREDICTED_HAND], ids=lambda w: w["player_id"])
def test_hand_written_values_are_in_the_raw_text(want: dict[str, Any]) -> None:
    name = OFFICIAL if want in OFFICIAL_HAND else PREDICTED
    text = _bytes(name).decode("utf-8")
    start = text.index(f'"__typename":"LineupPlayer","id":"{want["player_id"]}"')
    chunk = text[start : start + 2000]
    assert f'"fieldName":"{want["field"]}"' in chunk
    assert f'"listName":"{want["list_name"]}"' in chunk
    assert f'"number":"{want["number"]}"' in chunk
    assert f'"teamName":"{want["team"]}"' in text[start : start + 6000]
    assert f'"url":"{want["url"]}"' in text[start : start + 6000]


def test_goalkeeper_and_captain_in_one_player_is_kept_as_two_roles() -> None:
    # Observed in the finished sample: the Atletico Madrid goalkeeper (number 13) is the captain.
    first = _read(FINISHED).entries[0]
    assert first.number == "13"
    assert first.roles == (*GK, *CAPTAIN)


def test_every_official_team_has_one_starting_goalkeeper_in_formation_row_zero() -> None:
    for name in OFFICIAL_SAMPLES:
        for index in (0, 1):
            keepers = [
                e
                for e in _read(name).entries
                if e.participant_index == index and e.roles and e.roles[0] == GK[0]
            ]
            starters = [e for e in keepers if e.group_types == ("STARTERS",)]
            assert len(starters) == 1
            assert starters[0].formation_row == 0


def test_formation_names_and_rows_are_raw() -> None:
    parts = _read(OFFICIAL).participants
    assert [p.official.formation_name for p in parts if p.official] == ["4-2-3-1", "4-2-3-1"]
    assert [p.official.formation_row_sizes for p in parts if p.official] == [(5,), (5,)]
    assert [p.official.formation_name for p in _read(FINISHED).participants if p.official] == [
        "4-4-2",
        "4-2-3-1",
    ]


def test_used_substitutions_are_raw() -> None:
    parts = _read(FINISHED).participants
    assert [len(p.official.used_substitutions or ()) for p in parts if p.official] == [5, 4]
    first = (parts[0].official.used_substitutions or ())[0] if parts[0].official else None
    assert first is not None
    assert (first.id, first.player_id, first.player_out_id, first.minute) == (
        "QZsa3wmR",
        "bBHauDIC",
        "YTVIJfxO",
        "56'",
    )


def test_lineup_and_incident_readers_agree_on_the_players() -> None:
    raw = _response(_bytes(FINISHED))
    incident_holders = {e.holder_id for e in read_raw_incident_entries(raw).entries}
    lineup_ids = {e.player_id for e in read_raw_lineup_entries(raw).entries}
    assert incident_holders <= lineup_ids


# ---------- purity ----------


def test_the_reader_never_touches_the_network() -> None:
    body = _bytes(OFFICIAL)

    def fail(*_: Any, **__: Any) -> None:
        raise AssertionError("the reader tried to use the network")

    with (
        patch.object(socket, "socket", fail),
        patch.object(socket, "create_connection", fail),
        patch.object(socket, "getaddrinfo", fail),
    ):
        assert len(read_raw_lineup_entries(_response(body)).entries) == 40


def test_reading_is_repeatable_and_entries_are_immutable() -> None:
    first = _read(OFFICIAL)
    assert first == _read(OFFICIAL)
    assert isinstance(first.entries, tuple)
    with pytest.raises(AttributeError):
        first.entries[0].number = "2"  # type: ignore[misc]


# ---------- made up input ----------


def _made_up(participants: list[Any]) -> RawResponse:
    body = {"data": {"findEventById": {"eventParticipants": participants}}}
    return _response(json.dumps(body).encode("utf-8"))


def test_made_up_values_stay_as_given_and_odd_items_are_skipped_and_counted() -> None:
    players: list[Any] = [
        {"id": "a", "number": "7", "fieldName": "A"},
        {"id": "b", "number": 7, "playerRoles": "x"},  # MADE UP: number is a number here
        "not an object",
        {"playerRoles": [{"suffix": "(G)"}, 5]},
    ]
    block = {
        "__typename": "Lineup",
        "players": players,
        "coaches": {"players": [{"id": "c"}]},
        "groups": [{"groupType": "STARTERS", "playerIds": ["a"]}],
    }
    result = read_raw_lineup_entries(
        _made_up([{"id": "p1", "type": {"side": "HOME"}, "lineup": block}, "junk"])
    )
    assert [e.player_id for e in result.entries] == ["a", "b", None]
    assert [e.number for e in result.entries] == ["7", None, None]  # a number is not text: None
    assert result.entries[0].group_types == ("STARTERS",)
    assert result.entries[1].group_types == ()
    assert result.entries[1].roles is None
    assert result.entries[2].roles == (RawPlayerRole(suffix="(G)", title=None),)
    assert result.skipped_non_players == 2  # one coach and one non-object player
    assert len(result.participants) == 2
    assert result.participants[1].official is None


def test_made_up_participant_without_a_block_gives_facts_but_no_entries() -> None:
    result = read_raw_lineup_entries(_made_up([{"id": "p1", "type": {"side": "AWAY"}}]))
    assert result.entries == ()
    assert result.participants[0].participant_side == "AWAY"
    assert result.participants[0].official is None
    assert result.participants[0].predicted is None


@pytest.mark.parametrize(
    "body",
    [b"", b"not json", b"[]", b'{"data": {}}', b'{"data": {"findEventById": {}}}'],
)
def test_unrecognised_structure_raises_without_the_body(body: bytes) -> None:
    with pytest.raises(SourceFormatError) as caught:
        read_raw_lineup_entries(_response(body))
    assert "not json" not in str(caught.value)


def test_error_text_never_holds_a_secret_from_the_body() -> None:
    secret = "SECRET-BODY-TOKEN-4711"
    with pytest.raises(SourceFormatError) as caught:
        read_raw_lineup_entries(_response(json.dumps({"x": secret}).encode()))
    assert secret not in str(caught.value)
    assert secret not in repr(caught.value.__context__)


# ---------- request configuration: the lineups reuse the incidents request ----------


def _notes_section(sample_name: str) -> str:
    if not NOTES.is_file():
        pytest.skip("_notes.md is absent from tests/fixtures/flashscore")
    text = NOTES.read_text(encoding="utf-8")
    match = re.search(rf"^## {re.escape(sample_name)}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    assert match, f"no entry for {sample_name} in _notes.md"
    return match.group(1)


@pytest.mark.parametrize(
    ("sample", "event_id"),
    [(OFFICIAL, "byL7b0nn"), (FINISHED, "tUkaf7Sj"), (LIVE, "Y1N6nuy1")],
)
def test_the_one_configured_request_builds_the_url_of_every_lineup_sample(
    sample: str, event_id: str
) -> None:
    url = re.search(r"- URL: (\S+)", _notes_section(sample))
    assert url is not None
    assert build_incidents_url(event_id) == url.group(1)


def test_the_headers_of_the_new_sample_match_the_configuration() -> None:
    section = _notes_section(OFFICIAL)
    for name, value in FLASHSCORE_INCIDENTS_CONFIG.headers:
        assert f"  - {name}: {value}" in section


def test_the_request_headers_hold_no_cookie_or_authorization() -> None:
    names = {name.lower() for name, _ in FLASHSCORE_INCIDENTS_CONFIG.headers}
    assert not names & {"cookie", "set-cookie", "authorization"}
    assert clean_request_headers(FLASHSCORE_INCIDENTS_CONFIG.request_headers()) == dict(
        FLASHSCORE_INCIDENTS_CONFIG.headers
    )


def test_the_url_pattern_has_the_placeholders_and_the_fixed_parameters() -> None:
    pattern = FLASHSCORE_INCIDENTS_CONFIG.url_pattern
    assert "{event_id}" in pattern
    assert "{query_hash}" in pattern
    assert "{project_id}" in pattern


def test_version_bound_values_live_only_in_the_one_named_place() -> None:
    # The query hash and the project id are written once, in `incidents_config.py`. No other
    # source file of the Flashscore package repeats the hash as a text value.
    folder = ROOT / "src" / "fanfeed" / "sources" / "flashscore"
    holders = [
        path.name
        for path in sorted(folder.glob("*.py"))
        if re.search(rf'["\']{incidents_config.INCIDENTS_QUERY_HASH}["\']', path.read_text("utf-8"))
    ]
    assert holders == ["incidents_config.py"]
    assert not hasattr(incidents_config, "LINEUPS_QUERY_HASH")


# ---------- the real samples are unchanged ----------

# SHA-256 of the real lineup samples, taken from fixtures_dec20.zip (byte-exact, read only).
PINNED = {
    "lineups_finished_20261207-105333.json": (
        "86d3ec99aa5f1a565ed304f8df638f813202d90e49f5037892824bc752c77850"
    ),
}


def test_reading_leaves_the_real_samples_unchanged() -> None:
    names = [OFFICIAL, FINISHED, LIVE, PREDICTED, FORM_QUERY, MISSING_QUERY]
    before = {n: hashlib.sha256(_bytes(n)).hexdigest() for n in names}
    for name in names:
        _read(name)
    after = {n: hashlib.sha256(_bytes(n)).hexdigest() for n in names}
    assert before == after
    for name, digest in PINNED.items():
        assert before[name] == digest
