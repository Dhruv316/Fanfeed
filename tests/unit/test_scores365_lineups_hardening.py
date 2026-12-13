"""Hardening of `parse_scores365_lineups` (A17c step 4). Offline.

Built from the REAL samples (read only): the game data of the FINISHED game 4750769 and of the
LIVE game 4741992, the only two samples that hold lineups. Every change to a copy, and every
body called MADE UP, is invented in memory; no file is written. The A17b mapping tests are in
`test_scores365_lineups_parser.py` and the shared pieces are tested in
`test_scores365_answer_checks.py`: here only the lineups parser's use of them is checked.
"""

import hashlib
import json
import random
import socket
import time
import tracemalloc
from copy import deepcopy
from dataclasses import replace
from typing import Any
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import LineupRole, Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import Capability, ParseResult
from fanfeed.sources.records import LineupEntryRecord
from fanfeed.sources.sample_listing import list_samples
from fanfeed.sources.scores365.event_side import Scores365SideError
from fanfeed.sources.scores365.lineups_parser import (
    MAX_BENCH_PER_TEAM,
    MAX_STARTERS_PER_TEAM,
    Scores365LineupError,
    parse_scores365_lineups,
)
from tests.contract_kit import RULES, Rule, RuleCase, check_parser_contract
from tests.contract_kit.rules import EMPTY_BODY_CASE, _damaged_responses
from tests.unit.conftest import SCORES365_SAMPLES
from tests.unit.test_scores365_lineups_parser import (
    FINISHED,
    LIVE,
    SIDES,
    _body,
    _members,
    _raw_top,
    _real,
    _response,
    _sample,
)

SAMPLES = (FINISHED, LIVE)
SIDE_OF = {"homeCompetitor": "home", "awayCompetitor": "away"}


def _parse(top: dict[str, Any]) -> ParseResult[LineupEntryRecord]:
    return parse_scores365_lineups(_body(top))


def _hashes() -> list[str]:
    return [hashlib.sha256(_sample(name).read_bytes()).hexdigest() for name in SAMPLES]


def _position_of(top: dict[str, Any], side: str, index: int) -> int:
    """The reader's entry position of `members[index]`, counted by hand: the items before it
    (home first) that are not coaches (status 4)."""
    before = 0
    for key in SIDES:
        for at, member in enumerate(_members(top, key)):
            if key == side and at == index:
                return before
            before += member["status"] != 4
    raise AssertionError("no such member")


def _name_of(top: dict[str, Any], member_id: int) -> str:
    names = [m["name"] for m in top["game"]["members"] if m.get("id") == member_id]
    assert len(names) == 1
    return str(names[0])


# ---------------------------------------------------------------- shared checks are used (MADE UP)

GAME = b'"game": {"id": 1, "homeCompetitor": {"id": 2}, "awayCompetitor": {"id": 3}, "events": []}'


@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        (b"{" + GAME + b"}", "text/html"),
        (b'{"error": "made up"}', "application/json"),
        (b"<html>made up</html>", "text/html"),
        (b'{"requestedUpdateId": 7, ' + GAME + b"}", "application/json"),
    ],
    ids=["content-type", "error-object", "html", "delta"],
)
def test_a_bad_answer_raises(body: bytes, content_type: str) -> None:
    raw = replace(_response(body), headers={"content-type": content_type})
    with pytest.raises(SourceFormatError):
        parse_scores365_lineups(raw)


@pytest.mark.parametrize(
    "status_and_body",
    [(200, b""), (200, b"  \n"), (204, b"")],
    ids=["empty-body", "whitespace-body", "http-204"],
)
def test_an_empty_answer_is_a_valid_empty_result(status_and_body: tuple[int, bytes]) -> None:
    status, body = status_and_body
    result = parse_scores365_lineups(replace(_response(body), status=status))
    assert (result.records, result.skipped, result.warnings) == ((), 0, ())


# ---------------------------------------------------------------- truncation, garbage


@pytest.mark.parametrize("name", SAMPLES)
def test_every_cut_of_a_real_sample_is_changed_format(name: str) -> None:
    body = _sample(name).read_bytes()
    size = len(body)
    lengths = [1, *(size * p // 100 for p in (10, 25, 50, 75, 90, 99)), size - 1]
    assert len(set(lengths)) == 8
    for length in lengths:
        with pytest.raises(SourceFormatError) as error:
            parse_scores365_lineups(_response(body[:length]))
        assert error.value.__context__ is None


def test_garbage_is_always_the_typed_error() -> None:
    source = random.Random(365)
    bodies = [source.randbytes(source.randrange(1, 400)) for _ in range(200)]
    bodies += [b"null", b"[]", b"\xff\xfe\x00", b"[" * 100_000, b'{"game": {}}']
    bodies += [b'{"game":' + b"[" * 100_000 + b"]" * 100_000 + b"}"]
    bodies += [b'{"game": "\xff"}']
    bodies += [b'{"game": {"id": 1, "homeCompetitor": {}, "awayCompetitor": []}}']
    assert len(bodies) == 208
    for body in bodies:
        with pytest.raises(SourceFormatError):
            parse_scores365_lineups(_response(body))


# ---------------------------------------------------------------- missing fields

# (sample, side, index in `members`): a starter, a bench player, a Missing player.
TARGETS = [
    (FINISHED, "homeCompetitor", 0),  # Jan Oblak, starter
    (FINISHED, "homeCompetitor", 12),  # Rodrigo Mendoza, bench
    (FINISHED, "awayCompetitor", 5),  # Marc Roca, starter
    (LIVE, "homeCompetitor", 0),  # David Raya, starter
    (LIVE, "awayCompetitor", 19),  # Allan Elias, bench
]


@pytest.mark.parametrize(("name", "side", "index"), TARGETS)
@pytest.mark.parametrize("field", ["status", "id"])
def test_a_lineup_field_removed_raises_with_the_position(
    name: str, side: str, index: int, field: str
) -> None:
    top = _raw_top(name)
    target = _members(top, side)[index]
    content = [_name_of(top, target["id"]), top["game"][side]["name"]]
    position = _position_of(top, side, index)
    del target[field]
    with pytest.raises(Scores365LineupError) as error:
        _parse(top)
    assert (error.value.position, error.value.step) == (
        position,
        "marker" if field == "status" else "fields",
    )
    for value in content:
        assert value not in str(error.value)


@pytest.mark.parametrize(("name", "side", "index"), TARGETS)
@pytest.mark.parametrize("how", ["name-key", "member-object"])
def test_a_missing_player_name_raises_with_the_position(
    name: str, side: str, index: int, how: str
) -> None:
    top = _raw_top(name)
    member_id = _members(top, side)[index]["id"]
    content = _name_of(top, member_id)
    members = top["game"]["members"]
    if how == "name-key":
        for item in members:
            if item.get("id") == member_id:
                del item["name"]
    else:
        top["game"]["members"] = [m for m in members if m.get("id") != member_id]
    with pytest.raises(Scores365LineupError, match="step fields") as error:
        _parse(top)
    assert error.value.position == _position_of(top, side, index)
    assert content not in str(error.value)


@pytest.mark.parametrize("name", SAMPLES)
def test_a_lineup_item_that_is_not_an_object_raises_with_the_position(name: str) -> None:
    top = _raw_top(name)
    top["game"]["awayCompetitor"]["lineups"]["members"][2] = "made up"
    with pytest.raises(Scores365LineupError, match="step fields") as error:
        _parse(top)
    assert error.value.position == _position_of(_raw_top(name), "awayCompetitor", 2)


@pytest.mark.parametrize("name", SAMPLES)
@pytest.mark.parametrize("side", SIDES)
def test_a_competitor_without_an_id_raises_the_typed_side_error(name: str, side: str) -> None:
    top = _raw_top(name)
    content = [top["game"][key]["name"] for key in SIDES]
    del top["game"][side]["id"]
    with pytest.raises(Scores365SideError) as error:
        _parse(top)
    for value in content:
        assert value not in str(error.value)


@pytest.mark.parametrize("name", SAMPLES)
def test_a_coach_is_still_only_counted_even_without_an_id(name: str) -> None:
    top = _raw_top(name)
    members = _members(top, "homeCompetitor")
    coach = next(m for m in members if m["status"] == 4)
    del coach["id"]
    members.append(deepcopy(coach))  # MADE UP: a second coach without an id
    result = _parse(top)
    assert result.skipped == parse_scores365_lineups(_real(name)).skipped + 1
    assert len(result.records) == len(parse_scores365_lineups(_real(name)).records)


def test_a_missing_shirt_number_is_still_accepted() -> None:
    top = _raw_top(FINISHED)
    member_id = _members(top, "homeCompetitor")[0]["id"]
    for item in top["game"]["members"]:
        if item.get("id") == member_id:
            del item["jerseyNumber"]
    first = _parse(top).records[0]
    assert first.shirt_number is None and first.role is LineupRole.STARTER


# ---------------------------------------------------------------- duplicates


@pytest.mark.parametrize("name", SAMPLES)
def test_a_repeated_real_player_keeps_the_first_and_warns(name: str) -> None:
    plain = parse_scores365_lineups(_real(name))
    top = _raw_top(name)
    members = _members(top, "homeCompetitor")
    members.insert(1, deepcopy(members[0]))
    result = _parse(top)
    assert result.records == plain.records
    assert len(result.warnings) == len(plain.warnings) + 1
    shown = repr(str(members[0]["id"]))
    line = next(w for w in result.warnings if w.startswith("duplicate"))
    assert line == (
        f"duplicate home player id {shown}: kept the entry at position 0, "
        f"dropped the entry at position 1"
    )
    assert result.skipped == plain.skipped


def test_the_same_id_on_the_other_side_is_another_entry() -> None:
    top = _raw_top(FINISHED)
    _members(top, "awayCompetitor").append(deepcopy(_members(top, "homeCompetitor")[0]))
    result = _parse(top)  # MADE UP: one id on both sides
    assert len(result.records) == len(parse_scores365_lineups(_real(FINISHED)).records) + 1
    assert not [w for w in result.warnings if w.startswith("duplicate")]


def test_same_name_and_shirt_with_different_ids_are_not_merged_made_up() -> None:
    top = _raw_top(FINISHED)
    members = _members(top, "homeCompetitor")
    twin = deepcopy(members[0])
    twin["id"] = 999_001
    members.append(twin)
    for item in top["game"]["members"]:
        if item.get("id") == members[0]["id"]:
            top["game"]["members"].append(dict(item, id=999_001))
            break
    result = _parse(top)
    assert len(result.records) == len(parse_scores365_lineups(_real(FINISHED)).records) + 1
    twins = [r for r in result.records if r.player_name == result.records[0].player_name]
    assert len(twins) == 2
    assert not [w for w in result.warnings if w.startswith("duplicate")]


def test_players_without_an_id_are_never_merged_they_raise_made_up() -> None:
    top = _raw_top(LIVE)
    members = _members(top, "homeCompetitor")
    for index in (3, 4):  # MADE UP: two identical players that lost their id
        members[index] = {k: v for k, v in members[0].items() if k != "id"}
    with pytest.raises(Scores365LineupError) as error:
        _parse(top)
    assert error.value.position == _position_of(_raw_top(LIVE), "homeCompetitor", 3)


# ---------------------------------------------------------------- empty or unpublished (MADE UP)


@pytest.mark.parametrize("how", ["no-lineups", "empty-object", "no-members", "empty-members"])
def test_an_empty_or_unpublished_lineup_is_an_empty_result(how: str) -> None:
    top = _raw_top(LIVE)
    for side in SIDES:
        block = top["game"][side]
        if how == "no-lineups":
            del block["lineups"]
        elif how == "empty-object":
            block["lineups"] = {}
        elif how == "no-members":
            del block["lineups"]["members"]
        else:
            block["lineups"]["members"] = []
    result = _parse(top)
    assert (result.records, result.skipped, result.warnings) == ((), 0, ())
    assert result.source is Source.SCORES365


def test_one_published_and_one_unpublished_lineup_gives_the_published_players() -> None:
    top = _raw_top(LIVE)
    del top["game"]["awayCompetitor"]["lineups"]  # MADE UP
    result = _parse(top)
    assert {r.team_name for r in result.records} == {top["game"]["homeCompetitor"]["name"]}
    assert len(result.records) == 20


# ---------------------------------------------------------------- sanity (MADE UP)


def _add_bench(top: dict[str, Any], side: str, count: int) -> None:
    for number in range(count):
        member_id = 900_000 + number
        _members(top, side).append(
            {
                "id": member_id,
                "status": 2,
                "statusText": "Substitute",
                "position": {"id": 3, "name": "Midfielder"},
            }
        )
        top["game"]["members"].append(
            {"id": member_id, "name": f"Made Up {number}", "jerseyNumber": number % 90 + 1}
        )


def test_twelve_starters_for_one_team_are_kept_and_flagged() -> None:
    top = _raw_top(FINISHED)
    bench = next(m for m in _members(top, "homeCompetitor") if m["status"] == 2)
    bench["status"], bench["statusText"] = 1, "Starting"  # MADE UP: a twelfth starter
    result = _parse(top)
    starters = [r for r in result.records if r.role is LineupRole.STARTER]
    assert len([r for r in starters if r.team_name == "Atletico Madrid"]) == 12
    line = f"implausible lineup for the home side: more than {MAX_STARTERS_PER_TEAM} starters, kept"
    assert [w for w in result.warnings if w.startswith("implausible")] == [line]
    assert len(result.records) == 46


@pytest.mark.parametrize(("extra", "flagged"), [(MAX_BENCH_PER_TEAM - 12, False), (14, True)])
def test_a_bench_above_the_bound_is_kept_and_flagged(extra: int, flagged: bool) -> None:
    top = _raw_top(FINISHED)
    _add_bench(top, "awayCompetitor", extra)  # MADE UP: 25 is inside, 26 is outside
    result = _parse(top)
    assert len(result.records) == 46 + extra
    line = (
        f"implausible lineup for the away side: more than {MAX_BENCH_PER_TEAM} on the bench, kept"
    )
    found = [w for w in result.warnings if w.startswith("implausible")]
    assert found == ([line] if flagged else [])


def test_an_unrecognised_role_is_skipped_and_counted() -> None:
    top = _raw_top(LIVE)
    _members(top, "awayCompetitor")[1]["status"] = 9  # MADE UP: a status no sample shows
    plain = parse_scores365_lineups(_real(LIVE))
    result = _parse(top)
    assert (len(result.records), result.skipped) == (len(plain.records) - 1, plain.skipped + 1)
    assert sum("unrecognised status" in w for w in result.warnings) == 1


# ---------------------------------------------------------------- size and memory


def test_time_and_memory_of_the_largest_lineup_sample() -> None:
    raw = _real(FINISHED)  # 134,727 bytes: the largest sample the lineups parser reads
    assert len(raw.body) == max(len(_real(name).body) for name in SAMPLES)
    parse_scores365_lineups(raw)  # warm-up
    runs: list[float] = []
    for _ in range(20):
        start = time.perf_counter()
        parse_scores365_lineups(raw)
        runs.append(time.perf_counter() - start)
    tracemalloc.start()
    result = parse_scores365_lineups(raw)
    held, peak = tracemalloc.get_traced_memory()[0], tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    print(f"lineups: median {sorted(runs)[10] * 1000:.2f} ms, peak {peak} B, held {held} B")
    assert len(result.records) == 46
    assert max(runs) < 5.0
    assert peak < 64 * 1024 * 1024  # far below the 512 MB host


# ---------------------------------------------------------------- determinism, network, samples


@pytest.mark.parametrize("name", SAMPLES)
def test_the_same_sample_twice_gives_equal_results(name: str) -> None:
    assert parse_scores365_lineups(_real(name)) == parse_scores365_lineups(_real(name))


def test_the_hardened_parser_never_touches_the_network() -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the lineups parser reached for the network")

    raws: list[RawResponse] = [_real(FINISHED), _response(b""), _response(b"<html></html>")]
    with patch.object(socket, "socket", refuse), patch.object(socket, "create_connection", refuse):
        assert parse_scores365_lineups(raws[0]).records
        assert parse_scores365_lineups(raws[1]).is_empty
        with pytest.raises(SourceFormatError):
            parse_scores365_lineups(raws[2])


# ---------------------------------------------------------------- contract kit


def _rule_3_for_lineups(stock: Rule) -> Rule:
    """Rule 3 with the empty body turned around: A06b makes it a valid empty result for lineups
    (as in A13c and A17c step 3). The other sub-cases are the kit's own."""

    def check(case: RuleCase) -> str | None:
        problems: list[str] = []
        for label, damaged in _damaged_responses(case):
            outcome = case.run_parser_on(damaged)
            if label == EMPTY_BODY_CASE:
                if outcome.result is None or outcome.result.records:
                    problems.append(f"{label}: the parser {outcome.summary()}")
            elif not outcome.format_error:
                problems.append(f"{label}: the parser {outcome.summary()}")
        return "; ".join(problems) or None

    return replace(stock, check=check)


def test_the_contract_kit_passes_on_the_real_samples() -> None:
    before = _hashes()
    listed = {s.name: s for s in list_samples(SCORES365_SAMPLES.parent, Source.SCORES365)}
    samples = [listed[name] for name in SAMPLES]
    rules = [_rule_3_for_lineups(r) if r.number == 3 else r for r in RULES]
    report = check_parser_contract(
        parse_scores365_lineups, Capability.LINEUPS, samples, rules=rules
    )
    assert report.passed
    assert report.checks == len(RULES) * len(SAMPLES) == 10
    assert _hashes() == before


def test_the_real_samples_are_unchanged_by_the_hardening_tests() -> None:
    before = _hashes()
    for name in SAMPLES:
        _parse(_raw_top(name))
        parse_scores365_lineups(_real(name))
    assert _hashes() == before
    assert json.loads(_sample(FINISHED).read_bytes())["game"]["id"] == 4750769
