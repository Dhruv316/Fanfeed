"""The SQL of the team seed migration, built from the seed file (A08 part 3.2).

`render_team_seed_migration(teams)` takes the entries of the seed file (see `team_seed.py` and
`team_seed_reader.py`) and returns the whole text of the migration file
`supabase/migrations/20261205120000_seed_teams_and_aliases.sql`. It is pure: no file, no
network, no database, no clock, no environment. The same input gives the same text. The
committed migration must equal this text byte for byte (a test checks it), so it is never
edited by hand: run `uv run python -m fanfeed.matching.regenerate_team_seed_sql`.

WHAT THE SQL DOES. Two inserts, `teams` first and `team_aliases` second, each with
`on conflict do nothing` (the pattern of the first migration), so it is safe to run twice and
safe when some rows already exist.
- `teams`: `id` is the Flashscore team id of the seed entry, exactly as written there (the
  seed file is the only source of ids; none is invented), and `name` is the official name of
  the seed entry, exactly as written there. The `teams` table has no league column, so the
  league key of an entry is not stored; the SQL only uses it for a comment line that groups
  the rows.
- `team_aliases`: one row per team: source `flashscore` (the value of `Source.FLASHSCORE`),
  alias = the official name, `team_id` = the same id text as in the `teams` row.

ESCAPING. Every text is written as a standard SQL string literal in single quotes, and a single
quote inside it is doubled (`O'Brien` is written `'O''Brien'`). Nothing else is changed: a
backslash is a plain character in a standard literal (PostgreSQL default
`standard_conforming_strings = on`), and letters with accents are written as they are (the file
is UTF-8). A character that cannot sit safely in a one-line literal (a control character such as
a line break or a NUL, or a Unicode line or paragraph separator) is refused.

WHAT IS REFUSED (before any text is built; the first problem stops the build). The errors are
those of the seed reader, they name a position and one of our own field names and never echo a
text of the input:
- no teams at all: `TeamSeedFormatError` (an insert with no row is not valid SQL);
- an entry without a Flashscore team id: `MissingSeedFieldError` (the id is the key of the row);
- an empty or blank league key, name or id: `EmptySeedFieldError`;
- a league key that is not lower case letters and digits joined by single hyphens (it is written
  into a comment line, so it must be plain), or a control character in a name or id:
  `MalformedSeedEntryError`;
- the same team id twice, or the same name twice (over BOTH leagues, because the alias key is
  (source, alias) for the whole table): `DuplicateSeedEntryError`. Without this the second row
  would be dropped silently by `on conflict do nothing`.
"""

import re
import unicodedata
from collections.abc import Sequence
from typing import Final, Literal

from fanfeed.domain.enums import Source
from fanfeed.matching.errors import (
    DuplicateSeedEntryError,
    EmptySeedFieldError,
    MalformedSeedEntryError,
    MissingSeedFieldError,
    TeamSeedFormatError,
)
from fanfeed.matching.team_seed import FIELD_LEAGUE_KEY, FIELD_NAME, FIELD_TEAM_ID, SeedTeam

# Supabase CLI naming, like the first migration: <14-digit UTC timestamp>_<name>.sql
MIGRATION_FILE_NAME: Final = "20261205120000_seed_teams_and_aliases.sql"
REGENERATE_COMMAND: Final = "uv run python -m fanfeed.matching.regenerate_team_seed_sql"

_LEAGUE_KEY: Final = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
# Control characters, and the Unicode line and paragraph separators.
_UNSAFE_CATEGORIES: Final = frozenset({"Cc", "Zl", "Zp"})

_HEADER: Final = f"""\
-- FanFeed migration 2 (build A08 part 3.2): seed the teams and their Flashscore aliases.
--
-- GENERATED from src/fanfeed/matching/data/team_seed.json. Do not edit by hand.
-- To regenerate, run this in the project folder:
--   {REGENERATE_COMMAND}
--
-- Plain PostgreSQL only. Safe to run twice: every insert ends with on conflict do nothing.
-- The migration runner wraps the file in a transaction: there is no BEGIN or COMMIT here.
-- teams.id is the Flashscore team id and teams.name the official name, both as in the seed
-- file. Texts are standard SQL literals in single quotes; a single quote inside a text is
-- doubled. The teams table has no league column, so the league only groups the rows below.
"""


def sql_literal(text: str) -> str:
    """`text` as a standard SQL string literal: in single quotes, each single quote doubled."""
    return "'" + text.replace("'", "''") + "'"


def _has_unsafe_character(text: str) -> bool:
    return any(unicodedata.category(char) in _UNSAFE_CATEGORIES for char in text)


def _check_entry(position: int, team: SeedTeam) -> str:
    """Validate one entry. Returns its team id (never None: that case raises)."""
    if not team.league_key.strip():
        raise EmptySeedFieldError(position, FIELD_LEAGUE_KEY)
    if not team.name.strip():
        raise EmptySeedFieldError(position, FIELD_NAME)
    team_id = team.flashscore_team_id
    if team_id is None:
        raise MissingSeedFieldError(position, FIELD_TEAM_ID)
    if not team_id.strip():
        raise EmptySeedFieldError(position, FIELD_TEAM_ID)
    if _LEAGUE_KEY.fullmatch(team.league_key) is None:
        problem = "the league key is not a plain key"
        raise MalformedSeedEntryError(position, problem, FIELD_LEAGUE_KEY)
    if _has_unsafe_character(team.name):
        raise MalformedSeedEntryError(position, "the name has a control character", FIELD_NAME)
    if _has_unsafe_character(team_id):
        raise MalformedSeedEntryError(position, "the id has a control character", FIELD_TEAM_ID)
    return team_id


def _checked_ids(teams: Sequence[SeedTeam]) -> list[str]:
    """Validate every entry and the whole list. Returns the team ids in the order of `teams`."""
    if not teams:
        raise TeamSeedFormatError("there are no teams: a migration needs at least one row")
    ids: list[str] = []
    first_by_id: dict[str, int] = {}
    first_by_name: dict[str, int] = {}
    for position, team in enumerate(teams):
        team_id = _check_entry(position, team)
        seen = first_by_id.setdefault(team_id, position)
        if seen != position:
            raise DuplicateSeedEntryError(position, seen, FIELD_TEAM_ID)
        seen = first_by_name.setdefault(team.name, position)
        if seen != position:
            raise DuplicateSeedEntryError(position, seen, FIELD_NAME)
        ids.append(team_id)
    return ids


def _rows(
    teams: Sequence[SeedTeam], ids: Sequence[str], table: Literal["team", "alias"]
) -> list[str]:
    """The lines between `values` and `on conflict`: a comment per league, then one row per team.

    `table` says which rows: the `teams` rows or the `team_aliases` rows. The last row has no
    comma.
    """
    lines: list[str] = []
    last_row_index = len(teams) - 1
    previous_league: str | None = None
    for index, (team, team_id) in enumerate(zip(teams, ids, strict=True)):
        if team.league_key != previous_league:
            lines.append(f"    -- {team.league_key}")
            previous_league = team.league_key
        id_text = sql_literal(team_id)
        name_text = sql_literal(team.name)
        if table == "team":
            fields = f"{id_text}, {name_text}"
        else:
            fields = f"{sql_literal(Source.FLASHSCORE.value)}, {name_text}, {id_text}"
        comma = "" if index == last_row_index else ","
        lines.append(f"    ({fields}){comma}")
    return lines


def render_team_seed_migration(teams: Sequence[SeedTeam]) -> str:
    """The exact text of the seed migration for these seed entries. Pure and deterministic.

    Raises one of the errors listed in the module text. The text uses LF line endings and ends
    with one newline.
    """
    ids = _checked_ids(teams)
    lines = [
        _HEADER,
        "insert into public.teams (id, name)",
        "values",
        *_rows(teams, ids, "team"),
        "on conflict do nothing;",
        "",
        "insert into public.team_aliases (source, alias, team_id)",
        "values",
        *_rows(teams, ids, "alias"),
        "on conflict do nothing;",
    ]
    return "\n".join(lines) + "\n"
