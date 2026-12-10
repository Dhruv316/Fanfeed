"""The optional fields added to `PlayerRatingRecord` in A15a step 1. Offline, made up data."""

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from fanfeed.domain.enums import Source
from fanfeed.sources.records import PlayerRatingRecord

BASE: dict[str, Any] = {
    "source": Source.RUBISCORE,
    "fetched_at": datetime(2026, 12, 9, 10, 0, tzinfo=UTC),
    "match_id": "m-1",
    "team_name": "Made Up FC",
    "player_name": "Made Up Player",
    "rating": 6.5,
}


def test_the_old_way_of_building_the_record_still_works() -> None:
    record = PlayerRatingRecord(**BASE)
    assert record.rating == 6.5
    assert record.source_player_id is None
    assert record.shirt_number is None
    assert record.position is None


def test_the_new_fields_can_be_set() -> None:
    record = PlayerRatingRecord(**BASE, source_player_id="774583", shirt_number=1, position="G")
    assert (record.source_player_id, record.shirt_number, record.position) == ("774583", 1, "G")


@pytest.mark.parametrize(
    "bad",
    [
        {"source_player_id": ""},
        {"source_player_id": 774583},
        {"shirt_number": 0},
        {"shirt_number": True},
        {"shirt_number": "7"},
        {"position": ""},
    ],
)
def test_bad_new_values_are_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        PlayerRatingRecord(**BASE, **bad)


def test_unknown_fields_are_still_rejected() -> None:
    with pytest.raises(ValidationError):
        PlayerRatingRecord(**BASE, **{"nonsense": 1})
