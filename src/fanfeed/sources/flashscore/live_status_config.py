"""Flashscore DAY FEED request configuration (A10 step 2). Pure values, pure functions.

The day feed is the text feed that lists every football match of one day with its status and
score (docs/BUILD_LOG.md, "Flashscore day feed: where the fields sit"). The live poll of A11 and
A12 will use it. Nothing here does I/O or touches the network, and nothing reads a response:
the raw day feed reader is step 3.

Every value is "observed in samples" unless a comment says UNVERIFIED. The two day feed samples
have NO entry in tests/fixtures/flashscore/_notes.md, so their URLs come from the A10 step 1
study (docs/BUILD_LOG.md) and their request headers are not known at all. Nothing was fetched
from the live site. No per-match request is configured here: no sample proves one that carries
status, score and minute (docs/BUILD_LOG.md, "Flashscore per-match requests: what they hold").
"""

from dataclasses import dataclass
from typing import Final

from fanfeed.sources.fetch.request_headers import clean_request_headers

# THE ONE PLACE for the content types that the day feed parser accepts (A10b). A response without
# a `content-type` header is also accepted. UNVERIFIED: no sample or note records the content type
# of the day feed. `text/plain` is what `_notes.md` records for the other text feeds of the same
# host (`g_1_*` and `df_lcpo_1_*`). If the real value differs, change this one line; the smoke test
# (A10b step 3) prints the real value.
DAY_FEED_ACCEPTED_CONTENT_TYPES: Final[tuple[str, ...]] = ("text/plain",)

# Observed in samples: the host of every `/x/feed/` text URL in _notes.md and in the step 1 study.
FEED_BASE_URL = "https://global.flashscore.ninja"

# ---------------------------------------------------------------------------------------------
# THE ONE PLACE for the version-bound values. They are bound to the site's own front-end release
# and may change at any release. UNVERIFIED: how long any of them stays valid. When one goes
# stale the adapter must raise a typed changed-format or empty-result error (never guess), and the
# fix is changing the one value here (see docs/BUILD_LOG.md, "A10 step 2").
# ---------------------------------------------------------------------------------------------
# Observed in samples: the first path segment of every text feed URL (`/26/x/feed/...`). The
# same number is `projectId=26` in the `pq_graphql` URLs. What it means is UNVERIFIED.
FEED_PROJECT_ID = "26"
# Observed in samples: the second path segment (`/26/x/feed/...`). Its meaning is UNVERIFIED.
FEED_VERSION_SEGMENT = "x"
# Observed in samples: the same value in both day feed URLs (the live tab and the finished tab),
# so no sample shows what it changes. It looks like a time zone offset in hours (the owner is in
# India) but that is UNVERIFIED; the other possible reading is a page or format number.
FEED_TIMEZONE_LIKE_SEGMENT = "5"
# Observed in samples: the same value in both day feed URLs. Looks like a language and country
# locale; what it changes in the answer is UNVERIFIED (the answers hold English names).
FEED_LOCALE_SEGMENT = "en-india"
# Observed in samples: the same last value `1` in both day feed URLs. Meaning UNVERIFIED.
FEED_LAST_SEGMENT = "1"

# Observed in samples: the sport segment is `1` in both URLs and both answers hold football only.
# That `1` is the football id is therefore only SUPPORTED. UNVERIFIED for every other sport.
SPORT_IDS: tuple[tuple[str, str], ...] = (("football", "1"),)

# Observed in samples: the day offset segment is `0` in the live tab feed (all matches of the
# live tab's day, every status, not only live ones) and `-1` in the "finished yesterday" feed.
# They are two values of one parameter: the samples differ in nothing else. That `0` means "today"
# and `-1` "yesterday" is SUPPORTED by the page name only. UNVERIFIED: any other offset (the
# site's own page offers other days, but no sample shows them), so none is allowed here.
LIVE_TAB_DAY_OFFSET = 0
FINISHED_TAB_DAY_OFFSET = -1
OBSERVED_DAY_OFFSETS: tuple[int, ...] = (LIVE_TAB_DAY_OFFSET, FINISHED_TAB_DAY_OFFSET)

# Observed in samples: `f_<sport>_<day offset>_<timezone-like>_<locale>_<last>` after `/feed/`.
DAY_FEED_URL_PATTERN = (
    "{base_url}/{project_id}/{version_segment}/feed/"
    "f_{sport}_{day_offset}_{timezone_like}_{locale}_{last}"
)

# Headers: the day feed samples have NO entry in _notes.md, so the headers of the day feed
# requests are NOT known. These six come from the three text feed requests of the same host in
# _notes.md (`g_1_Y1N6nuy1` and two `df_lcpo_1_Y1N6nuy1`, 2026-11-29), where the three requests
# show the same value, after A06's cleaning. UNVERIFIED: whether the day feed needs any of them,
# and whether they are the same in 2026-12. Left out on purpose:
# - accept-language: differs per sample, the owner's browser setting;
# - if-none-match: an ETag of an earlier answer (a cache value, not a constant);
# - x-fsign (the same value in the three feed requests) and x-signature (a 32 character hash,
#   seen on one request): these look like a token or session value. Not copied; listed as a
#   question in docs/BUILD_LOG.md.
DAY_FEED_REQUEST_HEADERS: tuple[tuple[str, str], ...] = (
    ("accept", "*/*"),
    ("cache-control", "no-cache"),
    ("origin", "https://www.flashscore.in"),
    ("pragma", "no-cache"),
    ("priority", "u=1, i"),
    ("referer", "https://www.flashscore.in/"),
)


class InvalidSportError(ValueError):
    """The sport name is empty or not one the samples prove."""


class InvalidDayOffsetError(ValueError):
    """The day offset is empty, not a whole number or not one the samples show."""


@dataclass(frozen=True)
class FlashscoreDayFeedConfig:
    """Everything needed to build the day feed request. Immutable."""

    base_url: str
    project_id: str
    version_segment: str
    timezone_like: str
    locale: str
    last_segment: str
    sport_ids: tuple[tuple[str, str], ...]
    allowed_day_offsets: tuple[int, ...]
    url_pattern: str
    headers: tuple[tuple[str, str], ...]
    # A10b step 2: the content types the day feed parser accepts (UNVERIFIED, see the constant).
    accepted_content_types: tuple[str, ...] = DAY_FEED_ACCEPTED_CONTENT_TYPES

    def __post_init__(self) -> None:
        if not self.base_url.startswith("https://") or self.base_url.endswith("/"):
            raise ValueError("base_url must start with https:// and have no trailing slash")
        for name in ("project_id", "version_segment", "timezone_like", "last_segment"):
            value: str = getattr(self, name)
            if not (value.isascii() and value.isalnum()):
                raise ValueError(f"{name} must be non-empty letters and digits")
        if not self.locale or not self.locale.replace("-", "").isalnum():
            raise ValueError("locale must be non-empty letters, digits and hyphens")
        if not self.sport_ids or not self.allowed_day_offsets:
            raise ValueError("sport_ids and allowed_day_offsets must not be empty")
        for sport, sport_id in self.sport_ids:
            if not sport or not sport_id.isalnum():
                raise ValueError("each sport needs a name and an id of letters and digits")
        placeholders = (
            "{base_url}",
            "{project_id}",
            "{version_segment}",
            "{sport}",
            "{day_offset}",
            "{timezone_like}",
            "{locale}",
            "{last}",
        )
        for placeholder in placeholders:
            if placeholder not in self.url_pattern:
                raise ValueError(f"url_pattern must contain {placeholder}")
        if not self.accepted_content_types or any(
            not kind or kind != kind.strip().lower() or kind.count("/") != 1 or ";" in kind
            for kind in self.accepted_content_types
        ):
            raise ValueError("accepted_content_types must be lower case media types such as a/b")
        if clean_request_headers(dict(self.headers)) != dict(self.headers):
            raise ValueError("headers must already be clean (see request_headers.py)")

    def request_headers(self) -> dict[str, str]:
        """A fresh copy of the headers, safe for the caller to change."""
        return dict(self.headers)


FLASHSCORE_DAY_FEED_CONFIG = FlashscoreDayFeedConfig(
    base_url=FEED_BASE_URL,
    project_id=FEED_PROJECT_ID,
    version_segment=FEED_VERSION_SEGMENT,
    timezone_like=FEED_TIMEZONE_LIKE_SEGMENT,
    locale=FEED_LOCALE_SEGMENT,
    last_segment=FEED_LAST_SEGMENT,
    sport_ids=SPORT_IDS,
    allowed_day_offsets=OBSERVED_DAY_OFFSETS,
    url_pattern=DAY_FEED_URL_PATTERN,
    headers=DAY_FEED_REQUEST_HEADERS,
    accepted_content_types=DAY_FEED_ACCEPTED_CONTENT_TYPES,
)


def _parse_day_offset(day_offset: int | str) -> int:
    if isinstance(day_offset, bool):
        raise InvalidDayOffsetError("the day offset must be a whole number, not a yes/no value")
    if isinstance(day_offset, int):
        return day_offset
    text = day_offset.strip()
    if not text:
        raise InvalidDayOffsetError("the day offset is empty")
    try:
        return int(text)
    except ValueError:
        raise InvalidDayOffsetError(
            f"the day offset {day_offset!r} is not a whole number"
        ) from None


def build_day_feed_url(
    sport: str,
    day_offset: int | str,
    config: FlashscoreDayFeedConfig = FLASHSCORE_DAY_FEED_CONFIG,
) -> str:
    """The day feed request URL for one sport and one day offset. Pure: no I/O.

    `sport` is a name from the configuration ("football"). `day_offset` is a whole number or its
    text; only the offsets the samples show are allowed (0 and -1). Raises `InvalidSportError` for
    an empty or unknown sport and `InvalidDayOffsetError` for an empty, non-numeric or unknown
    day offset.
    """
    sport_name = sport.strip().lower()
    if not sport_name:
        raise InvalidSportError("the sport is empty")
    sport_id = dict(config.sport_ids).get(sport_name)
    if sport_id is None:
        known = ", ".join(name for name, _ in config.sport_ids)
        raise InvalidSportError(f"unknown sport {sport!r}: the samples prove only {known}")
    offset = _parse_day_offset(day_offset)
    if offset not in config.allowed_day_offsets:
        raise InvalidDayOffsetError(
            f"unknown day offset {offset}: the samples show only {config.allowed_day_offsets}"
        )
    return config.url_pattern.format(
        base_url=config.base_url,
        project_id=config.project_id,
        version_segment=config.version_segment,
        sport=sport_id,
        day_offset=offset,
        timezone_like=config.timezone_like,
        locale=config.locale,
        last=config.last_segment,
    )


def build_live_tab_day_feed_url(
    sport: str = "football", config: FlashscoreDayFeedConfig = FLASHSCORE_DAY_FEED_CONFIG
) -> str:
    """The live tab form (day offset 0). It lists matches of every status, not only live ones."""
    return build_day_feed_url(sport, LIVE_TAB_DAY_OFFSET, config)


def build_finished_tab_day_feed_url(
    sport: str = "football", config: FlashscoreDayFeedConfig = FLASHSCORE_DAY_FEED_CONFIG
) -> str:
    """The finished tab form (day offset -1, the "finished yesterday" page's feed)."""
    return build_day_feed_url(sport, FINISHED_TAB_DAY_OFFSET, config)
