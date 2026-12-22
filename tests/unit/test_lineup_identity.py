"""The lineup key (A14a): GOLDEN tests (fixed inputs, expected strings) and sample evidence."""

import pytest

from fanfeed.domain.enums import Source
from fanfeed.matching.name_key import name_key
from fanfeed.validate.lineup_identity import LineupKeyError, lineup_key
from tests.unit.lineup_update_helpers import (
    FINISHED_SAMPLE,
    LIVE_SAMPLE,
    SCORES365_FINISHED,
    SCORES365_LIVE,
    official,
    real_flashscore,
    real_scores365,
)


@pytest.mark.parametrize(
    ("player_id", "name", "shirt", "expected"),
    [
        # The ID form: the key IS the id (spaces at the ends removed), nothing else counts.
        ("nkVV0IXb", "Raya D.", 1, "nkVV0IXb"),
        ("nkVV0IXb", "A completely different name", 99, "nkVV0IXb"),
        ("  4CQLQWTa ", "Whoever", None, "4CQLQWTa"),
        ("1234567", "Made Up", 7, "1234567"),
        # The NAME form: `name:` + the A08 name key + `#` + the shirt number (or `-`).
        (None, "Raya D.", 1, "name:raya d#1"),
        (None, "Raya D.", None, "name:raya d#-"),
        (None, "  RAYA   d  ", 1, "name:raya d#1"),
        (None, "Ødegaard M.", 8, "name:ødegaard m#8"),
        (None, "Müller", 0, "name:muller#0"),
        ("", "Raya D.", 1, "name:raya d#1"),
        ("   ", "Raya D.", 1, "name:raya d#1"),
    ],
)
def test_golden_keys(player_id: str | None, name: str, shirt: int | None, expected: str) -> None:
    assert lineup_key(source_player_id=player_id, player_name=name, shirt_number=shirt) == expected


def test_the_name_form_uses_the_a08_name_key() -> None:
    assert lineup_key(source_player_id=None, player_name="Gabriel Jesus", shirt_number=9) == (
        f"name:{name_key('Gabriel Jesus')}#9"
    )


def test_a_corrected_name_or_number_changes_the_name_key_but_not_the_id_key() -> None:
    old = lineup_key(source_player_id=None, player_name="Gabriel", shirt_number=6)
    assert old != lineup_key(source_player_id=None, player_name="Gabriel M.", shirt_number=6)
    assert old != lineup_key(source_player_id=None, player_name="Gabriel", shirt_number=7)
    a = lineup_key(source_player_id="x1", player_name="Gabriel", shirt_number=6)
    assert a == lineup_key(source_player_id="x1", player_name="Gabriel M.", shirt_number=7)


@pytest.mark.parametrize("name", ["", "   ", "...", "-", "!!"])
def test_a_name_without_letters_or_digits_has_no_key(name: str) -> None:
    with pytest.raises(LineupKeyError):
        lineup_key(source_player_id=None, player_name=name, shirt_number=1)


def test_an_id_that_looks_like_the_name_form_is_refused_without_echoing_it() -> None:
    with pytest.raises(LineupKeyError) as caught:
        lineup_key(source_player_id="name:secret-id", player_name="X", shirt_number=1)
    assert "secret-id" not in str(caught.value)


def test_the_two_forms_can_never_collide() -> None:
    assert lineup_key(source_player_id="abc", player_name="x", shirt_number=1) == "abc"
    assert lineup_key(source_player_id=None, player_name="abc", shirt_number=1).startswith("name:")


# ---- evidence from the REAL samples: which form each source uses ------------------------------


@pytest.mark.parametrize(
    ("parsed", "players"),
    [
        (official(), 40),
        (real_flashscore(FINISHED_SAMPLE, "Atl. Madrid", "Betis"), 46),
        (real_flashscore(LIVE_SAMPLE, "Arsenal", "Manchester City"), 40),
    ],
)
def test_every_real_flashscore_record_has_a_player_id_so_the_id_form_is_used(
    parsed: object, players: int
) -> None:
    records = parsed.records  # type: ignore[attr-defined]
    assert parsed.source is Source.FLASHSCORE  # type: ignore[attr-defined]
    assert len(records) == players
    assert all(r.source_player_id for r in records)
    keys = {
        (
            r.team_name,
            lineup_key(
                source_player_id=r.source_player_id,
                player_name=r.player_name,
                shirt_number=r.shirt_number,
            ),
        )
        for r in records
    }
    assert len(keys) == players  # unique inside the match
    assert all(not key.startswith("name:") for _, key in keys)


@pytest.mark.parametrize(("sample", "players"), [(SCORES365_FINISHED, 46), (SCORES365_LIVE, 40)])
def test_every_real_scores365_record_has_a_player_id_so_the_id_form_is_used(
    sample: str, players: int
) -> None:
    records = real_scores365(sample).records
    assert len(records) == players and all(r.source_player_id for r in records)
    keys = {(r.team_name, r.source_player_id) for r in records}
    assert len(keys) == players
