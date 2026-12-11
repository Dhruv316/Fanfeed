"""365Scores REQUEST configuration (A17 step 2). Pure values and small pure functions.

Two request kinds are built here, both `GET` on `webws.365scores.com`, both in the full form
(WITHOUT `lastUpdateId`, the form chosen in docs/BUILD_LOG.md, "A17 step 1: sample study"):

- the games of ONE DAY (`/web/games/allscores/`, all competitions of that day; the games of our
  two leagues are picked out of the answer by competition id, which is a later step);
- the full data of ONE GAME (`/web/game/?gameId=`).

NOT built: the games of ONE COMPETITION. No sample shows a URL for it (the only competition level
samples are standings tables), so that request is skipped and asked about in the report.

Nothing here does I/O or touches the network, and nothing reads a response: the raw readers are
steps 3 and 4. Every value is "observed in samples" (tests/fixtures/scores365/_notes.md and the
step 1 study) unless a comment says UNVERIFIED. Nothing here was fetched from the live site.
"""

import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import quote

from fanfeed.sources.fetch.request_headers import clean_request_headers

# Our league keys: the ids seeded in supabase/migrations/20261128120000_create_core_tables.sql
# (the same two keys the Flashscore configuration uses).
PREMIER_LEAGUE_KEY = "premier-league"
LA_LIGA_KEY = "la-liga"

# Observed in samples: the host of every `/web/...` URL in _notes.md. UNVERIFIED: how long it
# stays the same.
BASE_URL = "https://webws.365scores.com"

# Observed in samples: the four parameters every `/web/...` URL in _notes.md starts with.
# `appTypeId=5` and `userCountryId=80` are the same in all 15 URLs. UNVERIFIED: what they mean and
# whether another value would be accepted.
APP_TYPE_ID = "5"
USER_COUNTRY_ID = "80"
# Observed in samples: `langId=1` in the 2026-12-07 day list and in the live and finished game
# data; `langId=9` only in three 2026-11-29 captures (day list, catalogue, standings). 1 gives the
# status text "Ended", 9 gives "Final". UNVERIFIED choice: the owner has not answered step 1
# question 2, so the majority value 1 is used.
LANG_ID = "1"
# Observed in samples: `timezoneName=Asia%2FCalcutta` in every URL. It decides the day of a day
# list and the offset of `startTime` (always +05:30). UNVERIFIED choice: step 1 question 3 is
# unanswered, so the captured value is kept.
TIMEZONE_NAME = "Asia/Calcutta"

# Observed in samples: the day list URL of `fixtures_na_20261211-103835.json` (2026-12-07). The
# fixed parameters `sports=1` (soccer), `showOdds=true`, `onlyMajorGames=true` and `withTop=true`
# are the same in both day list URLs. `{day}` is `dd/mm/yyyy` (slashes NOT encoded), used for
# both `startDate` and `endDate` (one day per request, as in both samples).
# UNVERIFIED: whether `onlyMajorGames=true` ever leaves out a Premier League or LaLiga game (step
# 1 question 4 is unanswered), and whether other values or a longer date range work.
DAY_URL_PATTERN = (
    "{base_url}/web/games/allscores/?{common_query}&sports=1"
    "&startDate={day}&endDate={day}&showOdds=true&onlyMajorGames=true&withTop=true"
)

# Observed in samples: the game data URLs of the live game 4741992 and the finished game 4750769.
# `{game_id}` is the 365Scores game id (the `id` of a game in a day list). The request has NO
# `lastUpdateId` (see above). UNVERIFIED: whether other parameters change the answer.
GAME_URL_PATTERN = "{base_url}/web/game/?{common_query}&gameId={game_id}"

# Headers of the `webws.365scores.com` requests in _notes.md, after A06's cleaning, kept only
# where ALL 14 such entries show the same value. Left out on purpose: accept-language (differs per
# capture, the owner's browser setting; the `langId` parameter fixes the language). Dropped by
# A06's cleaning, so not listed: accept-encoding, user-agent, sec-*. `origin` and `referer` are
# the same plain site address in every entry (no token, no session value, no match name).
# UNVERIFIED: whether the site needs any of these. "Headers that were needed" in _notes.md is
# empty for every entry and no plainer request was ever tried.
REQUEST_HEADERS: tuple[tuple[str, str], ...] = (
    ("accept", "*/*"),
    ("cache-control", "no-cache"),
    ("origin", "https://www.365scores.com"),
    ("pragma", "no-cache"),
    ("priority", "u=1, i"),
    ("referer", "https://www.365scores.com/"),
)

_DAY_FORMAT = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


class UnknownLeagueError(ValueError):
    """The league key is not one of the configured 365Scores leagues."""


class InvalidGameIdError(ValueError):
    """The 365Scores game id is empty or not made of digits only."""


class InvalidDayError(ValueError):
    """The day is not a date or text in the form YYYY-MM-DD (a real calendar day)."""


@dataclass(frozen=True)
class Scores365League:
    """One league as 365Scores knows it. The competition id is a public identifier."""

    league_key: str
    # Observed in samples: `competitionId` of the games and `id` in the `competitions` block of the
    # day lists (7 "Premier League", 11 "LaLiga"); also `competitions=7` / `competitions=11` in the
    # standings URLs. Kept as text. Not part of any URL built here (the day list holds all
    # competitions); step 3 uses it to pick our leagues out of the answer.
    competition_id: str

    def __post_init__(self) -> None:
        if not self.league_key.strip() or self.league_key != self.league_key.strip():
            raise ValueError("league_key must be non-empty text without surrounding spaces")
        if not (self.competition_id.isascii() and self.competition_id.isdigit()):
            raise ValueError("competition_id must be digits only")


@dataclass(frozen=True)
class SeasonBound:
    """The season and stage 365Scores uses for one league right now."""

    league_key: str
    season_num: int
    stage_num: int

    def __post_init__(self) -> None:
        if self.season_num < 1 or self.stage_num < 1:
            raise ValueError("season_num and stage_num must be positive")


# ONE NAMED PLACE for every parameter bound to a season or stage. THESE VALUES CHANGE EACH SEASON.
# Observed in samples: `seasonNum=132, stageNum=1` with `competitions=7` (Premier League standings
# URL, 2026-11-29) and `seasonNum=99, stageNum=1` with `competitions=11` (LaLiga standings URL,
# 2026-12-11); the same numbers are `currentSeasonNum` / `currentStageNum` in the `competitions`
# block of both day lists and `seasonNum` / `stageNum` of every Premier League and LaLiga game.
# NO request built in this module carries them (the day list and the game data URLs have no season
# parameter); the adapter will use them in step 3 to CHECK the answer. UNVERIFIED: how long they
# stay valid, when they change, and whether the stage number changes inside a season. When one goes
# stale the adapter raises a typed changed-format error (games found but another season) or an
# empty-result error (no game of the league), and the fix is changing ONE value here.
SEASON_BOUND_PARAMETERS: tuple[SeasonBound, ...] = (
    SeasonBound(league_key=PREMIER_LEAGUE_KEY, season_num=132, stage_num=1),
    SeasonBound(league_key=LA_LIGA_KEY, season_num=99, stage_num=1),
)


@dataclass(frozen=True)
class Scores365RequestConfig:
    """Everything needed to build the 365Scores requests. Immutable."""

    base_url: str
    app_type_id: str
    lang_id: str
    timezone_name: str
    user_country_id: str
    day_url_pattern: str
    game_url_pattern: str
    headers: tuple[tuple[str, str], ...]
    leagues: tuple[Scores365League, ...]
    season_bound: tuple[SeasonBound, ...]

    def __post_init__(self) -> None:
        if not self.base_url.startswith("https://") or self.base_url.endswith("/"):
            raise ValueError("base_url must start with https:// and have no trailing slash")
        for name in ("app_type_id", "lang_id", "user_country_id"):
            value: str = getattr(self, name)
            if not (value.isascii() and value.isdigit()):
                raise ValueError(f"{name} must be digits only")
        if not self.timezone_name.strip():
            raise ValueError("timezone_name must not be empty")
        for placeholder in ("{base_url}", "{common_query}", "{day}"):
            if placeholder not in self.day_url_pattern:
                raise ValueError(f"day_url_pattern must contain {placeholder}")
        for placeholder in ("{base_url}", "{common_query}", "{game_id}"):
            if placeholder not in self.game_url_pattern:
                raise ValueError(f"game_url_pattern must contain {placeholder}")
        keys = [league.league_key for league in self.leagues]
        if len(set(keys)) != len(keys):
            raise ValueError("a league key appears twice")
        competition_ids = [league.competition_id for league in self.leagues]
        if len(set(competition_ids)) != len(competition_ids):
            raise ValueError("a competition id appears twice")
        if sorted(bound.league_key for bound in self.season_bound) != sorted(keys):
            raise ValueError("every league needs exactly one season-bound entry")
        if clean_request_headers(dict(self.headers)) != dict(self.headers):
            raise ValueError("headers must already be clean (see request_headers.py)")

    @property
    def common_query(self) -> str:
        """The four parameters every `/web/...` URL starts with, in the order the samples show."""
        zone = quote(self.timezone_name, safe="")
        return (
            f"appTypeId={self.app_type_id}&langId={self.lang_id}"
            f"&timezoneName={zone}&userCountryId={self.user_country_id}"
        )

    def request_headers(self) -> dict[str, str]:
        """A fresh copy of the headers, safe for the caller to change."""
        return dict(self.headers)

    def league(self, league_key: str) -> Scores365League:
        for league in self.leagues:
            if league.league_key == league_key:
                return league
        known = ", ".join(sorted(league.league_key for league in self.leagues))
        raise UnknownLeagueError(f"unknown league key {league_key!r}; configured: {known}")

    def season_for(self, league_key: str) -> SeasonBound:
        """The season-bound entry of one league. Raises `UnknownLeagueError`."""
        self.league(league_key)
        for bound in self.season_bound:
            if bound.league_key == league_key:
                return bound
        raise UnknownLeagueError(f"no season-bound entry for {league_key!r}")


SCORES365_REQUEST_CONFIG = Scores365RequestConfig(
    base_url=BASE_URL,
    app_type_id=APP_TYPE_ID,
    lang_id=LANG_ID,
    timezone_name=TIMEZONE_NAME,
    user_country_id=USER_COUNTRY_ID,
    day_url_pattern=DAY_URL_PATTERN,
    game_url_pattern=GAME_URL_PATTERN,
    headers=REQUEST_HEADERS,
    leagues=(
        Scores365League(league_key=PREMIER_LEAGUE_KEY, competition_id="7"),
        Scores365League(league_key=LA_LIGA_KEY, competition_id="11"),
    ),
    season_bound=SEASON_BOUND_PARAMETERS,
)


def format_day(day: date | str) -> str:
    """A day as `dd/mm/yyyy`, the form of `startDate` in the samples. Pure: no I/O.

    Accepts a `date` or text in the form `YYYY-MM-DD`. Raises `InvalidDayError` for anything else
    (other separators, a day-first text, a month 13, 30 February, blank text).
    """
    if isinstance(day, str):
        found = _DAY_FORMAT.fullmatch(day)
        if found is None:
            raise InvalidDayError(f"the day {day!r} must be written YYYY-MM-DD")
        year, month, number = (int(part) for part in found.groups())
        try:
            day = date(year, month, number)
        except ValueError as error:
            raise InvalidDayError(f"the day {day!r} is not a real calendar day") from error
    return f"{day.day:02d}/{day.month:02d}/{day.year:04d}"


def build_day_url(
    day: date | str, config: Scores365RequestConfig = SCORES365_REQUEST_CONFIG
) -> str:
    """The day list request URL (all competitions of one day). Pure: no I/O.

    The day is the day in the configured time zone. Raises `InvalidDayError`.
    """
    return config.day_url_pattern.format(
        base_url=config.base_url, common_query=config.common_query, day=format_day(day)
    )


def build_game_url(game_id: str, config: Scores365RequestConfig = SCORES365_REQUEST_CONFIG) -> str:
    """The full game data request URL for one 365Scores game id. Pure: no I/O.

    Raises `InvalidGameIdError` for an empty id, an id with spaces, or any character that is not
    an ASCII digit (every id in the samples is 7 digits; the length is not enforced because it
    is not proven).
    """
    if not game_id.strip():
        raise InvalidGameIdError("the game id is empty")
    if not (game_id.isascii() and game_id.isdigit()):
        raise InvalidGameIdError(
            f"the game id {game_id!r} must be digits only (no letters, spaces or symbols)"
        )
    return config.game_url_pattern.format(
        base_url=config.base_url, common_query=config.common_query, game_id=game_id
    )
