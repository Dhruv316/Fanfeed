"""The SQL of the 365Scores alias migration, built from the alias seed file (A18 step 3).

`render_scores365_alias_migration(rows)` takes the rows of the alias seed file (see
`alias_seed.py`) and returns the whole text of the migration file. It is pure: no file, no
network, no database, no clock, no environment. The committed migration must equal this text
byte for byte (a test checks it), so it is never edited by hand.

The rows must come from `load_alias_seed` (or `parse_alias_seed`), which validates the data file:
`regenerate_scores365_alias_sql.py` does that, so a data file that fails the step 2 validation
produces no SQL.

WHAT THE SQL DOES. One insert into `team_aliases`, one row per seed entry: source `scores365`,
the alias exactly as in the data file, and the team id. The team id IS the stable key of a team:
`teams.id` is the Flashscore team id, written by the A08 migration. No id is looked up or
generated.

IDEMPOTENT. `on conflict do nothing` (the A08 pattern) on `team_aliases_pkey`, primary key
(source, alias): a row that already exists is left as it is, even if it points to another team.

A MISSING TEAM FAILS. The rows are plain `values`, never a select or a join that could drop a
row without a word. `team_aliases.team_id` references `teams.id`, and `on conflict do nothing`
does not cover a foreign key: a new row for a missing team raises a foreign key error that names
the id, and the whole migration is rolled back.

ESCAPING is `sql_literal` of the A08 generator. WHAT IS REFUSED here (the first problem stops
the build): no rows (`AliasSeedFormatError`); a league key that is not plain (it is written into
a comment line), a blank or control character text, or a repeated alias text, which
`on conflict do nothing` would drop silently (`AliasSeedEntryError`, without any input text).
"""

import re
import unicodedata
from collections.abc import Sequence
from typing import Final

from fanfeed.matching.alias_seed import (
    ALIAS_SEED_SOURCE,
    FIELD_ALIAS,
    FIELD_LEAGUE_KEY,
    FIELD_TEAM_ID,
    AliasSeedRow,
)
from fanfeed.matching.errors import AliasSeedEntryError, AliasSeedFormatError
from fanfeed.matching.team_seed_sql import sql_literal

# Supabase CLI naming, like the earlier migrations: <14-digit UTC timestamp>_<name>.sql
MIGRATION_FILE_NAME: Final = "20261224120000_seed_scores365_team_aliases.sql"
REGENERATE_COMMAND: Final = "uv run python -m fanfeed.matching.regenerate_scores365_alias_sql"

_LEAGUE_KEY: Final = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
# Control characters, and the Unicode line and paragraph separators.
_UNSAFE_CATEGORIES: Final = frozenset({"Cc", "Zl", "Zp"})

_HEADER: Final = """\
-- FanFeed migration 6 (build A18 step 3): the {source} team aliases.
--
-- Adds how the source {source} writes the teams of both leagues to public.team_aliases.
-- Rows in this file: {count}.
--
-- GENERATED from the reviewed seed data file
-- src/fanfeed/matching/data/scores365_alias_seed.json. Do not edit by hand: when that file
-- changes, regenerate. To regenerate, run this in the project folder:
--   {command}
-- Once this file has been applied to a database it must never change (the migration runner
-- refuses an edited file): put a later change of the data into a NEW migration.
--
-- Plain PostgreSQL only. Safe to run twice: on conflict do nothing, which relies on
-- team_aliases_pkey, the primary key (source, alias). No table, column, constraint or policy
-- is changed. The migration runner wraps the file in a transaction: no BEGIN or COMMIT here.
-- team_id is teams.id, the Flashscore team id of the A08 seed migration. A team that does not
-- exist breaks the foreign key of team_aliases.team_id: the migration fails, nothing is kept.
"""


def _check_row(position: int, row: AliasSeedRow) -> None:
    if _LEAGUE_KEY.fullmatch(row.league_key) is None:
        problem = "has a league key that is not a plain key"
        raise AliasSeedEntryError(position, problem, FIELD_LEAGUE_KEY)
    for field, text in ((FIELD_ALIAS, row.alias), (FIELD_TEAM_ID, row.team_id)):
        if not text.strip():
            raise AliasSeedEntryError(position, f"has no text in the field {field!r}", field)
        if any(unicodedata.category(char) in _UNSAFE_CATEGORIES for char in text):
            raise AliasSeedEntryError(position, "has a control character", field)


def render_scores365_alias_migration(rows: Sequence[AliasSeedRow]) -> str:
    """The exact text of the alias migration for these seed rows, in their order.

    Raises one of the errors listed in the module text. The text uses LF line endings and ends
    with one newline.
    """
    if not rows:
        raise AliasSeedFormatError("there are no aliases: a migration needs at least one row")
    seen: set[str] = set()
    values: list[str] = []
    previous_league: str | None = None
    for position, row in enumerate(rows):
        _check_row(position, row)
        if row.alias in seen:
            raise AliasSeedEntryError(position, "repeats an earlier alias", FIELD_ALIAS)
        seen.add(row.alias)
        if row.league_key != previous_league:
            values.append(f"    -- {row.league_key}")
            previous_league = row.league_key
        fields = (ALIAS_SEED_SOURCE.value, row.alias, row.team_id)
        comma = "" if position == len(rows) - 1 else ","
        values.append(f"    ({', '.join(sql_literal(field) for field in fields)}){comma}")
    header = _HEADER.format(
        source=ALIAS_SEED_SOURCE.value, count=len(rows), command=REGENERATE_COMMAND
    )
    lines = [
        header,
        "insert into public.team_aliases (source, alias, team_id)",
        "values",
        *values,
        "on conflict do nothing;",
    ]
    return "\n".join(lines) + "\n"
