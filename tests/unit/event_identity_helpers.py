"""Builders for the event identity tests. Everything here is MADE UP and proves nothing about a
real site; the real samples are read in `test_event_identity_real_samples.py`."""

from datetime import UTC, datetime

from fanfeed.domain.enums import CardColour, Source
from fanfeed.sources.records import CardRecord, GoalRecord, SubstitutionRecord
from fanfeed.validate.event_update_types import MatchContext

FETCHED_AT = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
HOME = "Home FC"
AWAY = "Away United"

CONTEXT = MatchContext(
    match_id="match-1",
    home_team_id="team-home",
    away_team_id="team-away",
    home_team_name=HOME,
    away_team_name=AWAY,
)


def goal(
    *,
    source: Source = Source.SCORES365,
    team: str = HOME,
    minute: int = 6,
    added_time: int | None = None,
    player: str = "Marc Pubill",
    assist: str | None = None,
    incident_id: str | None = None,
) -> GoalRecord:
    return GoalRecord(
        source=source,
        fetched_at=FETCHED_AT,
        match_id="source-match",
        minute=minute,
        added_time=added_time,
        team_name=team,
        player_name=player,
        assist_player_name=assist,
        source_event_id=incident_id,
    )


def card(
    *,
    source: Source = Source.SCORES365,
    team: str = AWAY,
    minute: int = 78,
    added_time: int | None = None,
    player: str = "Mario Bartra",
    colour: CardColour = CardColour.YELLOW,
    incident_id: str | None = None,
) -> CardRecord:
    return CardRecord(
        source=source,
        fetched_at=FETCHED_AT,
        match_id="source-match",
        minute=minute,
        added_time=added_time,
        team_name=team,
        player_name=player,
        colour=colour,
        source_event_id=incident_id,
    )


def substitution(
    *,
    source: Source = Source.SCORES365,
    team: str = HOME,
    minute: int = 73,
    added_time: int | None = None,
    player_on: str = "Alex Grimaldo",
    player_off: str = "Daniel Martinez",
    incident_id: str | None = None,
) -> SubstitutionRecord:
    return SubstitutionRecord(
        source=source,
        fetched_at=FETCHED_AT,
        match_id="source-match",
        minute=minute,
        added_time=added_time,
        team_name=team,
        player_on_name=player_on,
        player_off_name=player_off,
        source_event_id=incident_id,
    )
