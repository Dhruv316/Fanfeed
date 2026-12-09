"""Rubiscore MATCH DATA request configuration (A15 step 1). Pure values, two pure functions.

The player ratings of one match come with the match data: `GET /api/match/{match_id}` holds the
whole match model, and the ratings sit in its `data.match.playerStats` list (evidence in
docs/BUILD_LOG.md, "A15 step 1: sample study and request configuration"). The same answer also
holds lineups, events and statistics; this module only says how to ASK for it. Nothing here does
I/O or touches the network, and nothing reads a response: the raw ratings reader is step 2.

Every value is "observed in samples" (tests/fixtures/rubiscore/_notes.md and the step 1 study)
unless a comment says UNVERIFIED. Nothing here was fetched from the live site.
"""

from dataclasses import dataclass

from fanfeed.sources.fetch.request_headers import clean_request_headers

# Observed in samples: the origin of every request URL in _notes.md.
BASE_URL = "https://rubiscore.com"
# Observed in samples: the one query parameter of the match data URL (`?locale=en-US`).
LOCALE = "en-US"

# Observed in samples: the match data URL of the live match sample and of both polling runs in
# _notes.md. `{match_id}` is the `eventId` of the match (the same number the on-air list, the
# fixtures list and the match data itself show). UNVERIFIED: whether `internalId` (always equal to
# `eventId` in every sample) would work as well, and whether other locales change any value.
MATCH_URL_PATTERN = "{base_url}/api/match/{match_id}?locale={locale}"

# Observed in samples: the match page URL, which is also the `referer` of every match data request
# in _notes.md. `{slug}` and `{short_code}` are the `slug` and `customId` of a list entry (or the
# `slug` and `shortcode` of the match data), for example `arsenal-manchester-city` and `laR`.
MATCH_PAGE_URL_PATTERN = "{base_url}/football/match/{slug}-{short_code}"

# Headers of the match data requests in _notes.md (the browser capture and the two polling runs),
# after A06's cleaning, kept only where they are the same for every match. Left out on purpose:
# accept-language (the owner's own browser setting, and the `locale` parameter already fixes the
# language) and referer (it names the match, see `build_match_page_url`). Dropped by A06's
# cleaning, so not listed: accept-encoding, user-agent, sec-*. No header of these requests looks
# like a token or a session value (the `_rsc` query value and the `next-router-state-tree`
# header belong to the page request, not to this one, and are NOT used here).
# UNVERIFIED: whether the site needs any of these. The "Headers that were needed" field in
# _notes.md is empty. The polling runs got 75 and 12 answers with status ok using the six headers
# (these four plus accept-language and referer) and a browser impersonation, but no plainer
# request was ever tried.
MATCH_REQUEST_HEADERS: tuple[tuple[str, str], ...] = (
    ("accept", "*/*"),
    ("cache-control", "no-cache"),
    ("pragma", "no-cache"),
    ("priority", "u=1, i"),
)


class InvalidMatchIdError(ValueError):
    """The Rubiscore match id is empty or not made of digits only."""


class InvalidMatchPageError(ValueError):
    """The slug or short code of a Rubiscore match page is empty or has a character not seen."""


@dataclass(frozen=True)
class RubiscoreMatchConfig:
    """Everything needed to build the match data request. Immutable."""

    base_url: str
    locale: str
    url_pattern: str
    page_url_pattern: str
    headers: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        if not self.base_url.startswith("https://") or self.base_url.endswith("/"):
            raise ValueError("base_url must start with https:// and have no trailing slash")
        if not self.locale or not self.locale.replace("-", "").isalnum():
            raise ValueError("locale must be letters, digits and hyphens, for example en-US")
        for placeholder in ("{base_url}", "{match_id}", "{locale}"):
            if placeholder not in self.url_pattern:
                raise ValueError(f"url_pattern must contain {placeholder}")
        for placeholder in ("{base_url}", "{slug}", "{short_code}"):
            if placeholder not in self.page_url_pattern:
                raise ValueError(f"page_url_pattern must contain {placeholder}")
        if clean_request_headers(dict(self.headers)) != dict(self.headers):
            raise ValueError("headers must already be clean (see request_headers.py)")

    def request_headers(self, referer: str | None = None) -> dict[str, str]:
        """A fresh copy of the headers, with `referer` added when given. Safe to change."""
        headers = dict(self.headers)
        if referer is not None:
            headers["referer"] = referer
        return headers


RUBISCORE_MATCH_CONFIG = RubiscoreMatchConfig(
    base_url=BASE_URL,
    locale=LOCALE,
    url_pattern=MATCH_URL_PATTERN,
    page_url_pattern=MATCH_PAGE_URL_PATTERN,
    headers=MATCH_REQUEST_HEADERS,
)


def build_match_url(match_id: str, config: RubiscoreMatchConfig = RUBISCORE_MATCH_CONFIG) -> str:
    """The match data request URL for one Rubiscore match id. Pure: no I/O.

    The match id is the `eventId` of the list entries. Raises `InvalidMatchIdError` for an empty id,
    an id with spaces, or any character that is not an ASCII digit (every id in the samples is 11
    digits; the length is not enforced because it is not proven).
    """
    if not match_id.strip():
        raise InvalidMatchIdError("the match id is empty")
    if not (match_id.isascii() and match_id.isdigit()):
        raise InvalidMatchIdError(
            f"the match id {match_id!r} must be digits only (no letters, spaces or symbols)"
        )
    return config.url_pattern.format(
        base_url=config.base_url, match_id=match_id, locale=config.locale
    )


def _is_slug_text(text: str) -> bool:
    return bool(text) and text.isascii() and text.replace("-", "").isalnum()


def build_match_page_url(
    slug: str, short_code: str, config: RubiscoreMatchConfig = RUBISCORE_MATCH_CONFIG
) -> str:
    """The match page URL (the referer of the match data request). Pure: no I/O.

    Raises `InvalidMatchPageError` for an empty slug or short code, or one with a character other
    than ASCII letters, digits and hyphens (the only characters the samples show; the slug is
    lower case in every sample and the short code mixes cases, so no case rule is applied).
    """
    if not _is_slug_text(slug):
        raise InvalidMatchPageError(f"the slug {slug!r} must be letters, digits and hyphens")
    if not (short_code.isascii() and short_code.isalnum()):
        raise InvalidMatchPageError(f"the short code {short_code!r} must be letters and digits")
    return config.page_url_pattern.format(
        base_url=config.base_url, slug=slug, short_code=short_code
    )
