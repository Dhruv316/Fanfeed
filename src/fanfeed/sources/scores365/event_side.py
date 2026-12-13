"""365Scores team side (A17b step 1): an event's `competitorId` -> the team name.

The game data holds both team ids and names, so the payload names are used when present.
When the caller gives names too, they must be exactly equal to the payload names.
"""

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError


class Scores365SideError(SourceFormatError, ValueError):
    """The team of one entry could not be decided. The text never holds a payload value."""

    def __init__(self, source: Source, message: str, position: int) -> None:
        super().__init__(source, message)
        self.args = (source, message, position)
        self.position = position


def _error(position: int, what: str) -> Scores365SideError:
    return Scores365SideError(Source.SCORES365, f"entry {position}: {what}", position)


def _name(position: int, payload: str | None, given: str | None) -> str:
    if payload is not None and given is not None and payload != given:
        raise _error(position, "the payload team name differs from the given name")
    name = given if payload is None else payload
    if name is None or not name.strip():
        raise _error(position, "there is no team name")
    return name


def resolve_team_name(
    competitor_id: int | None,
    position: int,
    *,
    home_team_id: int | None,
    away_team_id: int | None,
    home_team_name: str | None = None,
    away_team_name: str | None = None,
    payload_home_name: str | None = None,
    payload_away_name: str | None = None,
) -> str:
    """The team name for `competitor_id`. Pure.

    Raises `Scores365SideError` for an id that is neither team, unusable team ids, a missing
    name, or names that disagree.
    """
    home = _name(position, payload_home_name, home_team_name)
    away = _name(position, payload_away_name, away_team_name)
    if home_team_id is None or away_team_id is None or home_team_id == away_team_id:
        raise _error(position, "the two team ids are not usable")
    if competitor_id == home_team_id:
        return home
    if competitor_id == away_team_id:
        return away
    raise _error(position, "the team id is neither the home nor the away team")
