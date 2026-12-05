"""The distinct teams of fixture parse results (A08 part 1): the list the team study is based on.

A pure function over fixture records. No database, no network, no clock, no file reads. It does
NOT normalize: a name is returned exactly as the record holds it (no case change, no trimming, no
accent or abbreviation handling, no HTML entity decoding). Turning a name into a matching key and
matching it to our teams is part 2 of A08; seed data from this list is part 3.

WHAT "DISTINCT" MEANS. One team is one `(league key, team name, source team id)`:
- a team that plays at home and away is listed once;
- a team in two leagues is listed once per league (the same name or id in two leagues stays two
  entries);
- the same id with two different names, or the same name with two different ids, stays two
  entries. Nothing is merged and nothing is guessed: such a case is for a person to look at.
  (The real samples have none, see docs/BUILD_LOG.md, "What the teams samples show".)
- `source_team_id` is None only where the record has no team id; None and a real id are different.

THE LEAGUE KEY is given by the caller (the mapping key), the same way `parse_fixtures` is bound to
a league. It is not read from the record, because `FixtureRecord.league_name` holds our league key
only by an A07a decision that is still an open question for the owner.

STABLE ORDER. The result is sorted by league key, then team name, then team id (a missing id
first), with the plain text order of Python (code points). That is not a normalization and does
not change a name. The same records in any order give the same result, so seed data made from it
does not move between two fetches of a page.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord


@dataclass(frozen=True, slots=True)
class DistinctTeam:
    """One team of one league as ONE source writes it. All text is exactly as in the record."""

    league_key: str
    name: str
    source_team_id: str | None


def _sort_key(team: DistinctTeam) -> tuple[str, str, bool, str]:
    # A missing id sorts before every real id (False < True).
    return (
        team.league_key,
        team.name,
        team.source_team_id is not None,
        team.source_team_id or "",
    )


def distinct_teams(results: Mapping[str, ParseResult[FixtureRecord]]) -> tuple[DistinctTeam, ...]:
    """The distinct teams of the given fixture parse results, in a stable order.

    `results` maps a league key to the parse result of that league's fixtures. Every record
    gives two teams (home and away). Pure: see the module text.
    """
    found: set[DistinctTeam] = set()
    for league_key, result in results.items():
        for record in result.records:
            found.add(DistinctTeam(league_key, record.home_team_name, record.home_source_team_id))
            found.add(DistinctTeam(league_key, record.away_team_name, record.away_source_team_id))
    return tuple(sorted(found, key=_sort_key))
