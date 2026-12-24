"""The curated 365Scores alias seed file: its format and row type (A18 step 2).

The file `data/scores365_alias_seed.json` lists how 365Scores writes the teams of both leagues
and which official team each text means. The official team is identified as in the A08 team seed:
by its Flashscore team id. The file is reviewed data, edited by hand (there is no generator,
because the evidence class of a row is a decision and cannot be derived from one sample). It holds
no SQL and no secret. `alias_seed_reader.py` loads and validates it.

THE FORMAT (JSON, as the A08 seed file): UTF-8 without BOM, LF line endings, one newline at the
end, one alias per line, names written as they are. The top level is an object with exactly
`comment` (text), `source` (`scores365`) and `aliases` (a list). An entry has `league_key`,
`alias` (exactly as in the samples), `flashscore_team_id`, `evidence` (`key`, `kickoff` or
`curated`), `verified` (true or false) and, where known, `scores365_team_id`.

EVIDENCE. `key`: the name keys of the alias and the official name are equal. `kickoff`: the same
league, kickoff and home or away position identify the team. `curated`: a person's choice without
either; it is refused unless the owner approved that row, and it is never `verified`.
"""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final

from fanfeed.domain.enums import Source

FIELD_COMMENT: Final = "comment"
FIELD_SOURCE: Final = "source"
FIELD_ALIASES: Final = "aliases"

FIELD_LEAGUE_KEY: Final = "league_key"
FIELD_ALIAS: Final = "alias"
FIELD_TEAM_ID: Final = "flashscore_team_id"
FIELD_EVIDENCE: Final = "evidence"
FIELD_VERIFIED: Final = "verified"
FIELD_SOURCE_TEAM_ID: Final = "scores365_team_id"

ALIAS_SEED_SOURCE: Final = Source.SCORES365
ALIAS_SEED_PATH: Final = Path(__file__).resolve().parent / "data" / "scores365_alias_seed.json"

# The curated alias texts the owner approved. A18 step 2: none.
APPROVED_CURATED_ALIASES: Final[frozenset[str]] = frozenset()


class Evidence(StrEnum):
    """Why an alias row belongs to its official team."""

    KEY = "key"
    KICKOFF = "kickoff"
    CURATED = "curated"


@dataclass(frozen=True, slots=True)
class AliasSeedRow:
    """One 365Scores alias. `team_id` is the official team (`teams.id` of the A08 seed)."""

    league_key: str
    alias: str
    team_id: str
    evidence: Evidence
    verified: bool
    scores365_team_id: str | None
