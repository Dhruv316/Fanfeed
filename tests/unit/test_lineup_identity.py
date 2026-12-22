"""The lineup key (A14a step 1): golden keys, key rules and the real lineups of both sources.

The GOLDEN keys pin the algorithm. Changing any of them means a DATA MIGRATION of the stored
`match_lineups.lineup_key` values: do not "fix" an expected string without one. Their inputs are
MADE UP. The real-sample tests read the samples only and skip when one is absent.
"""

import hashlib
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from fanfeed.domain.enums import LineupRole, Source
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.lineups_parser import parse_lineups
from fanfeed.sources.records import LineupEntryRecord
from fanfeed.sources.scores365.lineups_parser import parse_scores365_lineups
from fanfeed.validate.lineup_identity import LineupIdentityError, lineup_key, lineup_keys

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
FLASHSCORE_SAMPLE = FIXTURES / "flashscore" / "lineups_not_started_20261220-153544.json"
SCORES365_SAMPLE = FIXTURES / "scores365" / "match_detail_finished_20261211-103835.json"
FETCHED_AT = datetime(2026, 12, 20, 15, 35, 44, tzinfo=UTC)


def record(
    name: str,
    *,
    number: int | None = None,
    player_id: str | None = None,
    source: Source = Source.FLASHSCORE,
) -> LineupEntryRecord:
    """A MADE UP record."""
    return LineupEntryRecord(
        source=source,
        fetched_at=FETCHED_AT,
        match_id="made-up-match",
        team_name="Made Up Team",
        player_name=name,
        role=LineupRole.STARTER,
        shirt_number=number,
        source_player_id=player_id,
    )


GOLDEN: list[tuple[str, int | None, str | None, Source, str]] = [
    ("Made Up A.", 1, "nkVV0IXb", Source.FLASHSCORE, "v1:id:nkVV0IXb"),
    ("Made Up B", 13, "325326", Source.SCORES365, "v1:id:325326"),
    ("Made Up C", None, "0007", Source.SCORES365, "v1:id:0007"),
    ("Made Up D.", 9, None, Source.FLASHSCORE, "v1:name:made up d|9"),
    ("Made Up D", 9, None, Source.SCORES365, "v1:name:made up d|9"),
    ("Guimarães B.", 39, None, Source.FLASHSCORE, "v1:name:guimaraes b|39"),
    ("Atlético  Ñíguez", None, None, Source.SCORES365, "v1:name:atletico niguez|"),
    ("O'Made-Up | E.", 99, None, Source.FLASHSCORE, "v1:name:o made up e|99"),
    ("Ødegaard M.", 8, None, Source.FLASHSCORE, "v1:name:ødegaard m|8"),
    ("...", 5, None, Source.FLASHSCORE, "v1:name:|5"),
]


@pytest.mark.parametrize(("name", "number", "player_id", "source", "expected"), GOLDEN)
def test_golden_keys(
    name: str, number: int | None, player_id: str | None, source: Source, expected: str
) -> None:
    given = record(name, number=number, player_id=player_id, source=source)
    assert lineup_key(given) == expected
    assert expected == expected.strip()


def test_the_id_form_does_not_depend_on_the_source() -> None:
    """The table's `source` column separates sources, not the key."""
    one = record("Made Up", number=4, player_id="42", source=Source.FLASHSCORE)
    two = record("Other Spelling", number=5, player_id="42", source=Source.SCORES365)
    assert lineup_key(one) == lineup_key(two)


def test_the_id_form_and_the_name_form_never_meet() -> None:
    assert lineup_key(record("x", player_id="name:x|")) != lineup_key(record("x"))


def test_a_corrected_name_that_normalizes_the_same_keeps_the_key() -> None:
    assert lineup_key(record("Saka B.", number=7)) == lineup_key(record("SAKA  B", number=7))


def test_another_name_or_number_gives_another_key_the_known_weakness() -> None:
    base = lineup_key(record("Made Up F", number=7))
    assert lineup_key(record("Made Up G", number=7)) != base
    assert lineup_key(record("Made Up F", number=17)) != base


def test_a_missing_shirt_number_is_an_empty_part() -> None:
    assert lineup_key(record("Made Up H")) == "v1:name:made up h|"


def test_nothing_to_identify_the_player_fails_without_printing_the_name() -> None:
    with pytest.raises(LineupIdentityError) as caught:
        lineup_keys([record("Made Up", number=1), record("?!?")])
    assert "position 1" in str(caught.value)
    assert "?!?" not in str(caught.value)


def test_the_list_helper_keeps_order_and_is_stable() -> None:
    records = [record(name, number=n, player_id=p) for name, n, p, _, _ in GOLDEN]
    keys = lineup_keys(records)
    assert keys == tuple(lineup_key(item) for item in records)
    assert keys == lineup_keys(list(records))
    assert lineup_keys([]) == ()


# ---- the real lineups ------------------------------------------------------------------------


@pytest.fixture(scope="module", autouse=True)
def samples_stay_unchanged() -> Iterator[None]:
    present = [p for p in (FLASHSCORE_SAMPLE, SCORES365_SAMPLE) if p.is_file()]
    before = [hashlib.sha256(p.read_bytes()).hexdigest() for p in present]
    yield
    assert [hashlib.sha256(p.read_bytes()).hexdigest() for p in present] == before


def response(source: Source, path: Path) -> RawResponse:
    if not path.is_file():
        pytest.skip(f"real sample {path.name} is absent from {path.parent}")
    return RawResponse(
        source=source,
        url="https://made-up.invalid/sample",
        status=200,
        headers={"content-type": "application/json"},
        body=path.read_bytes(),
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def flashscore_count(data: dict[str, Any]) -> int:
    """Independent count: players with an id in each participant's `lineup.players`."""
    participants = data["data"]["findEventById"]["eventParticipants"]
    return sum(1 for p in participants for player in p["lineup"]["players"] if player.get("id"))


def scores365_count(data: dict[str, Any]) -> int:
    """Independent count: lineup members with status 1 or 2 and an id, both sides."""
    game = data["game"]
    return sum(
        1
        for side in ("homeCompetitor", "awayCompetitor")
        for member in game[side]["lineups"]["members"]
        if member.get("status") in (1, 2) and "id" in member
    )


def check_real(records: list[LineupEntryRecord], counted: int, expected_total: int) -> None:
    keys = lineup_keys(records)
    assert len(keys) == len(records) == expected_total
    assert sum(r.source_player_id is not None for r in records) == counted == expected_total
    assert all(key.startswith("v1:id:") for key in keys)  # the form BUILD_LOG documents
    assert len({(r.team_name, key) for r, key in zip(records, keys, strict=True)}) == len(keys)
    assert lineup_keys(records) == keys


def test_every_real_flashscore_entry_has_a_unique_id_form_key() -> None:
    raw = response(Source.FLASHSCORE, FLASHSCORE_SAMPLE)
    result = parse_lineups(
        raw, match_id="byL7b0nn", home_team_name="Arsenal", away_team_name="Manchester Utd"
    )
    check_real(list(result.records), flashscore_count(json.loads(raw.body)), 40)


def test_every_real_365scores_entry_has_a_unique_id_form_key() -> None:
    raw = response(Source.SCORES365, SCORES365_SAMPLE)
    result = parse_scores365_lineups(raw)
    check_real(list(result.records), scores365_count(json.loads(raw.body)), 46)
