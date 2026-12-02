"""Flashscore FIXTURES league configuration (A07 step 2). Pure values and one pure function.

Only the sample kind chosen in docs/BUILD_LOG.md (A07 step 1) is used: the HTML fixtures page, for
both leagues. Nothing here does I/O or touches the network, and nothing reads the page: the raw
entry reader is a later step.

Every value is "observed in samples" (tests/fixtures/flashscore/_notes.md and the step 1 study)
unless a comment says UNVERIFIED. Nothing here was fetched from the live site.
"""

from dataclasses import dataclass

from fanfeed.sources.fetch.request_headers import clean_request_headers

# Our league keys: the ids seeded in supabase/migrations/20261128120000_create_core_tables.sql.
PREMIER_LEAGUE_KEY = "premier-league"
LA_LIGA_KEY = "la-liga"

# Observed in samples: both fixtures page URLs in _notes.md are https://www.flashscore.in/...
FIXTURES_BASE_URL = "https://www.flashscore.in"
# Observed in samples: /football/england/epl/fixtures/ and /football/spain/laliga/fixtures/
FIXTURES_PATH_PATTERN = "/football/{country_slug}/{league_slug}/fixtures/"

# Headers of the two chosen page requests in _notes.md, after A06's cleaning, kept only where both
# samples show the same value. Left out on purpose: accept-language (differs per sample, the
# owner's browser setting) and referer (differs; the La Liga one is a match page of another league).
# Dropped by A06's cleaning, so not listed: accept-encoding, user-agent, sec-*.
# UNVERIFIED: whether the site needs any of these. The "Headers that were needed" field in
# _notes.md is empty, and no plain request was ever tried.
FIXTURES_PAGE_HEADERS: tuple[tuple[str, str], ...] = (
    (
        "accept",
        "text/html,application/xhtml+xml,application/xml;q=0.9,image/jxl,image/avif,"
        "image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
    ),
    ("cache-control", "no-cache"),
    ("pragma", "no-cache"),
    ("priority", "u=0, i"),
    ("upgrade-insecure-requests", "1"),
)


class UnknownLeagueError(ValueError):
    """The league key is not one of the configured Flashscore leagues."""


@dataclass(frozen=True)
class FlashscoreLeague:
    """One league as Flashscore knows it. All ids are public identifiers, not secrets."""

    league_key: str
    country_slug: str
    league_slug: str
    # Observed in samples: ZE in the page feed and tournamentId in the JSON data URL (equal).
    # Not used to build the page URL; kept as the source's own ids for later steps.
    tournament_id: str
    # Observed in samples: ZC in the page feed and tournamentStageId in the JSON data URL (equal).
    stage_id: str

    def __post_init__(self) -> None:
        for name in ("league_key", "country_slug", "league_slug", "tournament_id", "stage_id"):
            value: str = getattr(self, name)
            if not value.strip() or value != value.strip():
                raise ValueError(f"{name} must be non-empty text without surrounding spaces")


@dataclass(frozen=True)
class FlashscoreFixturesConfig:
    """Everything needed to build the fixtures page request. Immutable."""

    base_url: str
    path_pattern: str
    headers: tuple[tuple[str, str], ...]
    leagues: tuple[FlashscoreLeague, ...]

    def __post_init__(self) -> None:
        if not self.base_url.startswith("https://") or self.base_url.endswith("/"):
            raise ValueError("base_url must start with https:// and have no trailing slash")
        keys = [league.league_key for league in self.leagues]
        if len(set(keys)) != len(keys):
            raise ValueError("a league key appears twice")
        if clean_request_headers(dict(self.headers)) != dict(self.headers):
            raise ValueError("headers must already be clean (see request_headers.py)")

    def request_headers(self) -> dict[str, str]:
        """A fresh copy of the headers, safe for the caller to change."""
        return dict(self.headers)

    def league(self, league_key: str) -> FlashscoreLeague:
        for league in self.leagues:
            if league.league_key == league_key:
                return league
        known = ", ".join(sorted(league.league_key for league in self.leagues))
        raise UnknownLeagueError(f"unknown league key {league_key!r}; configured: {known}")


FLASHSCORE_FIXTURES_CONFIG = FlashscoreFixturesConfig(
    base_url=FIXTURES_BASE_URL,
    path_pattern=FIXTURES_PATH_PATTERN,
    headers=FIXTURES_PAGE_HEADERS,
    leagues=(
        FlashscoreLeague(
            league_key=PREMIER_LEAGUE_KEY,
            country_slug="england",
            league_slug="epl",
            tournament_id="SY30SsKF",
            stage_id="CfoA8Dmm",
        ),
        FlashscoreLeague(
            league_key=LA_LIGA_KEY,
            country_slug="spain",
            league_slug="laliga",
            tournament_id="QeI1Oeyi",
            stage_id="dWdJXP6U",
        ),
    ),
)


def build_fixtures_url(
    league_key: str, config: FlashscoreFixturesConfig = FLASHSCORE_FIXTURES_CONFIG
) -> str:
    """The fixtures page URL for one league. Pure: no I/O. Raises `UnknownLeagueError`."""
    league = config.league(league_key)
    path = config.path_pattern.format(
        country_slug=league.country_slug, league_slug=league.league_slug
    )
    return config.base_url + path
