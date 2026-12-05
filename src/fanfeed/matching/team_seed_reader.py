"""The reader of the team seed file (A08 part 3.1): loads and validates, nothing else.

`parse_team_seed(text)` is pure and checks the text of a seed file (format: see `team_seed.py`).
`load_team_seed(path)` reads ONE file (by default the committed `data/team_seed.json`) as UTF-8 and
calls it. No network, no database, no environment, and nothing is kept between calls.

WHAT IS CHECKED. The first problem stops the read (entries are counted from 0):
- the file is not UTF-8, not JSON, or the top level is not an object with exactly `comment`
  (text) and `teams` (a list): `TeamSeedFormatError`;
- an entry is not an object, holds a field the format does not have, or a field that is not text:
  `MalformedSeedEntryError`;
- an entry has no `league_key` or no `name`: `MissingSeedFieldError`;
- a `league_key`, `name` or `flashscore_team_id` that is empty or only spaces:
  `EmptySeedFieldError`;
- two entries with the same league key and name, or with the same Flashscore team id in the SAME
  league: `DuplicateSeedEntryError` (it names both positions). The same id in two leagues is
  not checked here (a team may play in two leagues); the test of the real file does check it.

Nothing is trimmed, folded or fixed: a name is returned exactly as the file holds it. The errors
name a position and one of our own field names, never any text from the file.
"""

import json
from pathlib import Path
from typing import Any

from fanfeed.matching.errors import (
    DuplicateSeedEntryError,
    EmptySeedFieldError,
    MalformedSeedEntryError,
    MissingSeedFieldError,
    TeamSeedFormatError,
)
from fanfeed.matching.team_seed import (
    FIELD_COMMENT,
    FIELD_LEAGUE_KEY,
    FIELD_NAME,
    FIELD_TEAM_ID,
    FIELD_TEAMS,
    SEED_PATH,
    SeedTeam,
)

_ENTRY_FIELDS = frozenset({FIELD_LEAGUE_KEY, FIELD_NAME, FIELD_TEAM_ID})


def _text_field(entry: dict[str, Any], position: int, field: str, required: bool) -> str | None:
    if field not in entry:
        if required:
            raise MissingSeedFieldError(position, field)
        return None
    value = entry[field]
    if not isinstance(value, str):
        raise MalformedSeedEntryError(position, f"the field {field!r} is not text", field)
    if not value.strip():
        raise EmptySeedFieldError(position, field)
    return value


def parse_team_seed(text: str) -> tuple[SeedTeam, ...]:
    """The teams of a seed file text, in file order. Raises a `TeamSeedError` subclass."""
    try:
        data: object = json.loads(text)
    except ValueError:
        raise TeamSeedFormatError("the file is not valid JSON") from None
    if not isinstance(data, dict) or set(data) != {FIELD_COMMENT, FIELD_TEAMS}:
        raise TeamSeedFormatError(
            f"the top level must be an object with exactly {FIELD_COMMENT!r} and {FIELD_TEAMS!r}"
        )
    if not isinstance(data[FIELD_COMMENT], str):
        raise TeamSeedFormatError(f"the field {FIELD_COMMENT!r} must be text")
    entries = data[FIELD_TEAMS]
    if not isinstance(entries, list):
        raise TeamSeedFormatError(f"the field {FIELD_TEAMS!r} must be a list")

    teams: list[SeedTeam] = []
    first_by_name: dict[tuple[str, str], int] = {}
    first_by_id: dict[tuple[str, str], int] = {}
    for position, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise MalformedSeedEntryError(position, "the entry is not an object")
        if not set(entry) <= _ENTRY_FIELDS:
            raise MalformedSeedEntryError(position, "the entry has a field the format lacks")
        league_key = _text_field(entry, position, FIELD_LEAGUE_KEY, required=True)
        name = _text_field(entry, position, FIELD_NAME, required=True)
        team_id = _text_field(entry, position, FIELD_TEAM_ID, required=False)
        # `required=True` never returns None; the asserts tell mypy.
        assert league_key is not None
        assert name is not None
        seen = first_by_name.setdefault((league_key, name), position)
        if seen != position:
            raise DuplicateSeedEntryError(position, seen, FIELD_NAME)
        if team_id is not None:
            seen = first_by_id.setdefault((league_key, team_id), position)
            if seen != position:
                raise DuplicateSeedEntryError(position, seen, FIELD_TEAM_ID)
        teams.append(SeedTeam(league_key, name, team_id))
    return tuple(teams)


def load_team_seed(path: Path = SEED_PATH) -> tuple[SeedTeam, ...]:
    """Read the seed file at `path` (default: the committed one) and validate it."""
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise TeamSeedFormatError("the file is not valid UTF-8") from None
    return parse_team_seed(text)
