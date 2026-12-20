"""Flashscore MATCH INCIDENTS request configuration (A13 step 1). Pure values, one pure function.

The incidents (goals, assists, cards, substitutions) of one match come from the persisted-query
endpoint `pq_graphql` with the query hash `dlie2` (evidence in docs/BUILD_LOG.md, "A13 step 1").
The same request also returns the lineups of both teams: A13a confirmed it on a third sample (the
official lineup of Arsenal v Manchester Utd, URL and headers equal), so the lineups adapter reuses
this configuration and defines no second request. Nothing here does I/O or touches the
network, and nothing reads a response: the readers are separate modules.

Every value is "observed in samples" (tests/fixtures/flashscore/_notes.md and the step 1 study)
unless a comment says UNVERIFIED. Nothing here was fetched from the live site.
"""

from dataclasses import dataclass

from fanfeed.sources.fetch.request_headers import clean_request_headers

# Observed in samples: the host of every `pq_graphql` URL in _notes.md.
DATA_BASE_URL = "https://26.ds.lsapp.eu"
# Observed in samples: the path of every `pq_graphql` URL in _notes.md.
DATA_PATH = "/pq_graphql"
# Observed in samples: `projectId=26` in the URLs of this request kind.
PROJECT_ID = "26"

# THE ONE PLACE for the persisted-query hash. Observed in samples: `_hash=dlie2` in the URL of the
# live sample (Arsenal v Manchester City), of the finished sample (Atletico Madrid v Betis) and of
# the not-started official lineup sample (Arsenal v Manchester Utd, A13a); all three answers hold
# the lineups and the per-player incidents. UNVERIFIED: how long Flashscore keeps this value.
# It is bound to the site's own front-end release and may change at any release. When it stops
# working the adapter must raise a typed changed-format or empty-result error (never guess), and
# the fix is changing this one value (see docs/BUILD_LOG.md).
INCIDENTS_QUERY_HASH = "dlie2"

# Observed in samples: the same order in both URLs. `{query_hash}`, `{event_id}`, `{project_id}`
# are filled by `build_incidents_url`.
INCIDENTS_URL_PATTERN = (
    "{base_url}{path}?_hash={query_hash}&eventId={event_id}&projectId={project_id}"
)

# Headers of the two `dlie2` requests in _notes.md, after A06's cleaning, kept only where both
# samples show the same value. Left out on purpose: accept-language (differs per sample, the
# owner's browser setting). Dropped by A06's cleaning, so not listed: accept-encoding,
# user-agent, sec-*. No header of these requests looks like a token or a session value (the
# x-fsign and x-signature values belong to another host, the text feed, and are NOT used here).
# UNVERIFIED: whether the site needs any of these. The "Headers that were needed" field in
# _notes.md is empty, and no plain request was ever tried.
INCIDENTS_REQUEST_HEADERS: tuple[tuple[str, str], ...] = (
    ("accept", "*/*"),
    ("cache-control", "no-cache"),
    ("origin", "https://www.flashscore.in"),
    ("pragma", "no-cache"),
    ("priority", "u=1, i"),
    ("referer", "https://www.flashscore.in/"),
)


class InvalidEventIdError(ValueError):
    """The Flashscore event id is empty or not made of letters and digits only."""


@dataclass(frozen=True)
class FlashscoreIncidentsConfig:
    """Everything needed to build the incidents request. Immutable."""

    base_url: str
    path: str
    query_hash: str
    project_id: str
    url_pattern: str
    headers: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        if not self.base_url.startswith("https://") or self.base_url.endswith("/"):
            raise ValueError("base_url must start with https:// and have no trailing slash")
        if not self.path.startswith("/"):
            raise ValueError("path must start with /")
        for name in ("query_hash", "project_id"):
            value: str = getattr(self, name)
            if not value.isalnum():
                raise ValueError(f"{name} must be non-empty letters and digits")
        for placeholder in ("{base_url}", "{path}", "{query_hash}", "{event_id}", "{project_id}"):
            if placeholder not in self.url_pattern:
                raise ValueError(f"url_pattern must contain {placeholder}")
        if clean_request_headers(dict(self.headers)) != dict(self.headers):
            raise ValueError("headers must already be clean (see request_headers.py)")

    def request_headers(self) -> dict[str, str]:
        """A fresh copy of the headers, safe for the caller to change."""
        return dict(self.headers)


FLASHSCORE_INCIDENTS_CONFIG = FlashscoreIncidentsConfig(
    base_url=DATA_BASE_URL,
    path=DATA_PATH,
    query_hash=INCIDENTS_QUERY_HASH,
    project_id=PROJECT_ID,
    url_pattern=INCIDENTS_URL_PATTERN,
    headers=INCIDENTS_REQUEST_HEADERS,
)


def build_incidents_url(
    event_id: str, config: FlashscoreIncidentsConfig = FLASHSCORE_INCIDENTS_CONFIG
) -> str:
    """The incidents request URL for one Flashscore event id. Pure: no I/O.

    The event id is the source match id of the A07 fixture records (proved in docs/BUILD_LOG.md).
    Raises `InvalidEventIdError` for an empty id, an id with spaces or any character that is not
    a letter or a digit (every id in the samples has 8 letters and digits; the length is not
    enforced because it is not proven).
    """
    if not event_id.strip():
        raise InvalidEventIdError("the event id is empty")
    if not (event_id.isascii() and event_id.isalnum()):
        raise InvalidEventIdError(
            f"the event id {event_id!r} must be letters and digits only (no spaces or symbols)"
        )
    return config.url_pattern.format(
        base_url=config.base_url,
        path=config.path,
        query_hash=config.query_hash,
        event_id=event_id,
        project_id=config.project_id,
    )
