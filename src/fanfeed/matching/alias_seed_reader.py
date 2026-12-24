"""The reader of the 365Scores alias seed file (A18 step 2): loads and validates, nothing else.

`parse_alias_seed(text, teams)` is pure and checks the text of the file (format: see
`alias_seed.py`) against the teams of the A08 seed. `load_alias_seed(path)` reads ONE file (by
default the committed one) and the A08 seed file, and calls it. No network, no database, no
environment, and nothing is kept between calls.

WHAT IS CHECKED (entries are counted from 0; the first problem stops the read):
- not UTF-8, not JSON, or a wrong top level or source: `AliasSeedFormatError`;
- an entry that is not an object, lacks a field or has an extra one, or has a value of the wrong
  type, an empty or blank text, an alias with an empty name key, or an unknown evidence class:
  `AliasSeedEntryError`;
- an official team that the A08 seed does not have in that league: `AliasSeedEntryError`;
- a `curated` row that is not approved, or a `verified` flag that does not fit the class
  (true for `key` and `kickoff`, false for `curated`): `AliasSeedEntryError`;
- two entries with the same name key for the same team, or one 365Scores team id on two
  different teams: `AliasSeedEntryError`;
- one name key on two different official teams: `AmbiguousAliasError`, the matcher's own error.

Nothing is trimmed, folded or fixed: a text is returned exactly as the file holds it. The entry
errors name a position and one of our own field names, never a text of the file.
"""

import json
from collections.abc import Sequence
from collections.abc import Set as AbstractSet
from pathlib import Path
from typing import Any

from fanfeed.matching.alias_matcher import AliasMatcher, AliasRow
from fanfeed.matching.alias_seed import (
    ALIAS_SEED_PATH,
    ALIAS_SEED_SOURCE,
    APPROVED_CURATED_ALIASES,
    FIELD_ALIAS,
    FIELD_ALIASES,
    FIELD_COMMENT,
    FIELD_EVIDENCE,
    FIELD_LEAGUE_KEY,
    FIELD_SOURCE,
    FIELD_SOURCE_TEAM_ID,
    FIELD_TEAM_ID,
    FIELD_VERIFIED,
    AliasSeedRow,
    Evidence,
)
from fanfeed.matching.errors import AliasSeedEntryError, AliasSeedFormatError
from fanfeed.matching.name_key import name_key
from fanfeed.matching.team_seed import SeedTeam
from fanfeed.matching.team_seed_reader import load_team_seed

_REQUIRED = (FIELD_LEAGUE_KEY, FIELD_ALIAS, FIELD_TEAM_ID, FIELD_EVIDENCE, FIELD_VERIFIED)
_ALLOWED = frozenset({*_REQUIRED, FIELD_SOURCE_TEAM_ID})


def _text(entry: dict[str, Any], position: int, field: str) -> str:
    value = entry[field]
    if not isinstance(value, str) or not value.strip():
        raise AliasSeedEntryError(position, f"has no text in the field {field!r}", field)
    return value


def _row(entry: object, position: int, approved_curated: AbstractSet[str]) -> AliasSeedRow:
    if not isinstance(entry, dict):
        raise AliasSeedEntryError(position, "is not an object")
    for field in _REQUIRED:
        if field not in entry:
            raise AliasSeedEntryError(position, f"has no field {field!r}", field)
    if not set(entry) <= _ALLOWED:
        raise AliasSeedEntryError(position, "has a field the format lacks")
    alias = _text(entry, position, FIELD_ALIAS)
    if not name_key(alias):
        raise AliasSeedEntryError(position, "has an alias with an empty name key", FIELD_ALIAS)
    try:
        evidence = Evidence(_text(entry, position, FIELD_EVIDENCE))
    except ValueError:
        problem = "has an unknown evidence class"
        raise AliasSeedEntryError(position, problem, FIELD_EVIDENCE) from None
    if evidence is Evidence.CURATED and alias not in approved_curated:
        problem = "is a curated row that is not approved"
        raise AliasSeedEntryError(position, problem, FIELD_EVIDENCE)
    verified = entry[FIELD_VERIFIED]
    if verified is not (evidence is not Evidence.CURATED):
        problem = "has a verified flag that does not fit its evidence class"
        raise AliasSeedEntryError(position, problem, FIELD_VERIFIED)
    source_team_id = None
    if FIELD_SOURCE_TEAM_ID in entry:
        source_team_id = _text(entry, position, FIELD_SOURCE_TEAM_ID)
    return AliasSeedRow(
        league_key=_text(entry, position, FIELD_LEAGUE_KEY),
        alias=alias,
        team_id=_text(entry, position, FIELD_TEAM_ID),
        evidence=evidence,
        verified=verified,
        scores365_team_id=source_team_id,
    )


def parse_alias_seed(
    text: str,
    teams: Sequence[SeedTeam],
    approved_curated: AbstractSet[str] = APPROVED_CURATED_ALIASES,
) -> tuple[AliasSeedRow, ...]:
    """The rows of an alias seed text, in file order, checked against the A08 `teams`."""
    try:
        data: object = json.loads(text)
    except ValueError:
        raise AliasSeedFormatError("the file is not valid JSON") from None
    if not isinstance(data, dict) or set(data) != {FIELD_COMMENT, FIELD_SOURCE, FIELD_ALIASES}:
        raise AliasSeedFormatError("the top level does not have exactly the expected fields")
    if not isinstance(data[FIELD_COMMENT], str):
        raise AliasSeedFormatError("the comment is not text")
    if data[FIELD_SOURCE] != ALIAS_SEED_SOURCE:
        raise AliasSeedFormatError(f"the source is not {ALIAS_SEED_SOURCE.value!r}")
    entries = data[FIELD_ALIASES]
    if not isinstance(entries, list) or not entries:
        raise AliasSeedFormatError("the aliases are not a list with entries")

    official = {(team.league_key, team.flashscore_team_id) for team in teams}
    rows: list[AliasSeedRow] = []
    team_of_key: dict[str, str] = {}
    team_of_source_id: dict[str, str] = {}
    for position, entry in enumerate(entries):
        row = _row(entry, position, approved_curated)
        if (row.league_key, row.team_id) not in official:
            problem = "names a team that the team seed does not have in that league"
            raise AliasSeedEntryError(position, problem, FIELD_TEAM_ID)
        key = name_key(row.alias)
        # A key on two teams is left to the matcher below, which names both teams.
        if team_of_key.get(key) == row.team_id:
            raise AliasSeedEntryError(position, "repeats an earlier alias", FIELD_ALIAS)
        team_of_key[key] = row.team_id
        if row.scores365_team_id is not None:
            first = team_of_source_id.setdefault(row.scores365_team_id, row.team_id)
            if first != row.team_id:
                problem = "gives one 365Scores team id to two teams"
                raise AliasSeedEntryError(position, problem, FIELD_SOURCE_TEAM_ID)
        rows.append(row)
    # Raises AmbiguousAliasError when two different teams share one key.
    AliasMatcher(AliasRow(ALIAS_SEED_SOURCE, row.alias, row.team_id) for row in rows)
    return tuple(rows)


def load_alias_seed(path: Path = ALIAS_SEED_PATH) -> tuple[AliasSeedRow, ...]:
    """Read the alias seed file at `path` (default: the committed one) and validate it."""
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise AliasSeedFormatError("the file is not valid UTF-8") from None
    return parse_alias_seed(text, load_team_seed())
