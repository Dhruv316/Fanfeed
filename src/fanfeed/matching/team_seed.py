"""The team seed file and its generator (A08 part 3.1).

The seed file `data/team_seed.json` lists EVERY team of both leagues as the real Flashscore
fixtures samples show them. It is the single source of truth for the seed migration of A08 part
3.2: our official team names are Flashscore's spelling, exactly as in the samples, and the
alias row (source Flashscore, alias = the official name) is NOT stored here, the migration
derives it from the team entry.

`render_team_seed` builds the whole file text from the fixture parse results (league key to
`ParseResult`, the same input as `distinct_teams`). It is pure: no file, no network, no clock, no
environment. The same input gives the same text. The teams and their order are those of
`distinct_teams` (league key, name, id, in plain text order); nothing is changed, trimmed,
folded or merged. The committed file must equal this text byte for byte (a test checks it), so
it is never edited by hand: run `uv run python -m fanfeed.matching.regenerate_team_seed`.

THE FORMAT (JSON, no new dependency; why: a name keeps its exact characters and spaces, a missing
field is told apart from an empty one, and the standard library reads and writes it):
- UTF-8 without BOM, LF line endings, one newline at the end, names written as they are (no
  `\\u` escapes for letters);
- one object with `comment` (text: where the file comes from and how to regenerate it) and
  `teams` (a list, one team per line);
- a team has `league_key`, `name` and, only when the record has a team id, `flashscore_team_id`.
  (Every team of the real samples has one, so every entry of the committed file has it.)
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from fanfeed.matching.distinct_teams import DistinctTeam, distinct_teams
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord

FIELD_LEAGUE_KEY: Final = "league_key"
FIELD_NAME: Final = "name"
FIELD_TEAM_ID: Final = "flashscore_team_id"
FIELD_COMMENT: Final = "comment"
FIELD_TEAMS: Final = "teams"

# The committed file sits next to this module, so the reader finds it in the repository and in the
# installed package alike.
SEED_PATH: Final = Path(__file__).resolve().parent / "data" / "team_seed.json"

SEED_COMMENT: Final = (
    "Generated from the real Flashscore fixtures samples in tests/fixtures/flashscore (A08 part "
    "3.1). Do not edit by hand. Names are Flashscore's spelling exactly as in the samples. "
    "To regenerate: uv run python -m fanfeed.matching.regenerate_team_seed"
)


@dataclass(frozen=True, slots=True)
class SeedTeam:
    """One entry of the seed file: a team of one league, named as Flashscore spells it."""

    league_key: str
    name: str
    flashscore_team_id: str | None


def _entry_text(team: DistinctTeam) -> str:
    entry = {FIELD_LEAGUE_KEY: team.league_key, FIELD_NAME: team.name}
    if team.source_team_id is not None:
        entry[FIELD_TEAM_ID] = team.source_team_id
    return json.dumps(entry, ensure_ascii=False)


def render_team_seed(results: Mapping[str, ParseResult[FixtureRecord]]) -> str:
    """The exact text of the seed file for these parse results. Pure and deterministic."""
    comment = json.dumps(SEED_COMMENT, ensure_ascii=False)
    entries = [_entry_text(team) for team in distinct_teams(results)]
    lines = ["{", f'  "{FIELD_COMMENT}": {comment},']
    if entries:
        lines.append(f'  "{FIELD_TEAMS}": [')
        lines.append(",\n".join(f"    {entry}" for entry in entries))
        lines.append("  ]")
    else:
        lines.append(f'  "{FIELD_TEAMS}": []')
    lines.append("}")
    return "\n".join(lines) + "\n"
