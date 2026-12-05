"""MADE UP builders for the fixtures normalizer tests (A08a part 1). Nothing here is real data.

Team names start with `MADE UP`, ids and league keys start with `made-up-`, so a made-up value can
never be mistaken for a real one. The builders only build values: no checks live here.
"""

from datetime import UTC, datetime

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.matching.alias_matcher import AliasMatcher, AliasRow
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord

LEAGUE_KEY = "made-up-league"
OTHER_LEAGUE_KEY = "made-up-other-league"
LEAGUE_ID = "made-up-league-id"
LEAGUE_IDS = {LEAGUE_KEY: LEAGUE_ID, OTHER_LEAGUE_KEY: "made-up-other-league-id"}

FETCHED_AT = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 6, 10, 0, tzinfo=UTC)
LATER = datetime(2027, 3, 9, 23, 59, tzinfo=UTC)
KICKOFF = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)
SHA256 = "0" * 64

ALPHA = "MADE UP Alpha FC"
ALPHA_SHORT = "MADE UP Alpha"
BETA = "MADE UP Beta FC"
GAMMA = "MADE UP Gamma FC"
UNKNOWN = "MADE UP Unknown United"

ALPHA_ID = "made-up-team-alpha"
BETA_ID = "made-up-team-beta"
GAMMA_ID = "made-up-team-gamma"


def made_up_matcher() -> AliasMatcher:
    """A matcher that knows Alpha (two spellings), Beta and Gamma for Flashscore."""
    return AliasMatcher(
        [
            AliasRow(Source.FLASHSCORE, ALPHA, ALPHA_ID),
            AliasRow(Source.FLASHSCORE, ALPHA_SHORT, ALPHA_ID),
            AliasRow(Source.FLASHSCORE, BETA, BETA_ID),
            AliasRow(Source.FLASHSCORE, GAMMA, GAMMA_ID),
        ]
    )


def made_up_record(
    match_id: str,
    home: str,
    away: str,
    kickoff: datetime = KICKOFF,
    *,
    league: str = LEAGUE_KEY,
    status: MatchStatus = MatchStatus.NOT_STARTED,
    home_score: int | None = None,
    away_score: int | None = None,
) -> FixtureRecord:
    """One made-up fixture record. The league goes into `league_name`, as the parser does."""
    return FixtureRecord(
        source=Source.FLASHSCORE,
        fetched_at=FETCHED_AT,
        match_id=match_id,
        league_name=league,
        kickoff=kickoff,
        home_team_name=home,
        away_team_name=away,
        status=status,
        home_score=home_score,
        away_score=away_score,
    )


def made_up_result(
    *records: FixtureRecord, skipped: int = 0, warnings: tuple[str, ...] = ()
) -> ParseResult[FixtureRecord]:
    """A made-up parse result around the given records."""
    return ParseResult(
        source=Source.FLASHSCORE,
        fetched_at=FETCHED_AT,
        body_sha256=SHA256,
        records=records,
        skipped=skipped,
        warnings=warnings,
    )
