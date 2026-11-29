"""Shared constants: the label vocabulary, the checklist, header rules and limits.

The vocabulary lives here and nowhere else. Help text, `save` and `check` all read it.
It is derived from docs/06_SAMPLE_COLLECTION_GUIDE.md.
"""

import re
from dataclasses import dataclass

SOURCES: tuple[str, ...] = ("flashscore", "rubiscore", "scores365")

UNLABELED = "unlabeled"
# Reserved for the sampler (A05a). `save` refuses it, `check` lists such samples separately.
POLL_STATE = "poll"

# What a sample is (docs/06 items 1, 2, 4, 5, 8).
WHATS: tuple[str, ...] = ("fixtures", "live_list", "match_detail", "ratings", "lineups")
# The state of the match at capture time (docs/06 items 3, 6, 8).
#   na                 : the sample is a list (fixtures, live_list), not about one match state
#   lineup_unpublished : docs/06 item 8, "a lineup not yet published"
#   correction         : docs/06 item 6, a disallowed goal or VAR change
STATES: tuple[str, ...] = (
    "na",
    "not_started",
    "live",
    "half_time",
    "finished",
    "postponed",
    "lineup_unpublished",
    "correction",
)

ALL_WHATS: tuple[str, ...] = (*WHATS, UNLABELED)
ALL_STATES: tuple[str, ...] = (*STATES, POLL_STATE, UNLABELED)
EXTENSIONS: tuple[str, ...] = ("json", "html", "txt")

TIMESTAMP_FORMAT = "%Y%m%d-%H%M%S"

# <what>_<state>_<YYYYMMDD-HHMMSS>[-<n>].<ext>. The optional -<n> is the tool's tie-breaker for
# two different bodies saved in the same second.
SAMPLE_NAME_RE = re.compile(
    r"^(?P<what>" + "|".join(ALL_WHATS) + r")"
    r"_(?P<state>" + "|".join(sorted(ALL_STATES, key=len, reverse=True)) + r")"
    r"_(?P<stamp>\d{8}-\d{6})"
    r"(?:-(?P<n>\d{1,3}))?"
    r"\.(?P<ext>" + "|".join(EXTENSIONS) + r")$"
)

DEFAULT_MAX_SIZE_MB = 5.0
# Windows' classic path limit is 260 characters. Stay well under it.
MAX_PATH_LENGTH = 200

DEFAULT_INTERVAL_SECONDS = 60
DEFAULT_DURATION_MINUTES = 120
REQUEST_FILE_FORMAT = "fanfeed-request-file"
REQUEST_FILE_VERSION = 1

# Removed from every saved header list (notes and request files).
SECRET_HEADER_NAMES: frozenset[str] = frozenset(
    {"cookie", "set-cookie", "authorization", "proxy-authorization"}
)

# Also removed from request files: set by the browser or by curl_cffi itself (docs/BUILD_LOG.md,
# build 10, step 3c). name -> reason shown to the owner.
BROWSER_MANAGED_HEADERS: dict[str, str] = {
    "host": "set by the HTTP client from the URL",
    "content-length": "set by the HTTP client; a GET has no body",
    "connection": "managed by the HTTP client",
    "keep-alive": "managed by the HTTP client",
    "accept-encoding": "curl_cffi sets it and decodes gzip, brotli and zstd itself",
    "upgrade-insecure-requests": "browser page-load header; impersonation sets its own",
    "user-agent": "set by impersonation to match the TLS profile; another would clash",
}
BROWSER_MANAGED_PREFIXES: dict[str, str] = {
    "sec-": "browser-managed (client hints and fetch metadata); impersonation sets its own",
}

# A header or query-parameter name that looks like it carries a secret. Values are masked in
# notes and in the listing. The request file keeps them (it is a local file) but warns.
SUSPICIOUS_NAME_RE = re.compile(
    r"token|secret|session|passw|api[-_]?key|csrf|xsrf|jwt|bearer|auth", re.IGNORECASE
)
MASKED_VALUE = "<withheld: name looks like a secret, check by hand>"


@dataclass(frozen=True)
class ChecklistItem:
    """One docs/06 item as `check` can test it with `what` and `state` labels."""

    key: str
    text: str
    what: str | None  # None means any `what`
    states: tuple[str, ...]  # any of these states counts
    sources: tuple[str, ...]
    required: bool = True


_ALL = SOURCES
_RUBI = ("rubiscore",)
_NOT_RUBI = ("flashscore", "scores365")
_MATCH_STATES = ("not_started", "live", "half_time", "finished")

CHECKLIST: tuple[ChecklistItem, ...] = (
    ChecklistItem("fixtures", "1. Fixtures list", "fixtures", ("na",), _ALL),
    ChecklistItem("live_list", "2. Live matches list", "live_list", ("na",), _ALL),
    ChecklistItem("state_not_started", "3. A match: not started", None, ("not_started",), _ALL),
    ChecklistItem("state_live", "3. A match: live", None, ("live",), _ALL),
    ChecklistItem("state_half_time", "3. A match: half time", None, ("half_time",), _ALL),
    ChecklistItem("state_finished", "3. A match: finished", None, ("finished",), _ALL),
    ChecklistItem(
        "state_postponed",
        "3. A match: postponed (if one exists)",
        None,
        ("postponed",),
        _ALL,
        False,
    ),
    ChecklistItem("detail_live", "4. Match detail, live", "match_detail", ("live",), _ALL),
    ChecklistItem("ratings_live", "5. Ratings during the match", "ratings", ("live",), _RUBI),
    ChecklistItem(
        "ratings_finished",
        "5. Ratings after full time",
        "ratings",
        ("finished",),
        _RUBI,
    ),
    ChecklistItem(
        "correction",
        "6. A correction (disallowed goal or VAR), if lucky",
        None,
        ("correction",),
        _ALL,
        False,
    ),
    ChecklistItem(
        "lineup_unpublished",
        "8. Lineup not yet published",
        "lineups",
        ("lineup_unpublished",),
        _NOT_RUBI,
    ),
    ChecklistItem(
        "lineup_before_kickoff",
        "8. Lineup published before kickoff",
        "lineups",
        ("not_started",),
        _NOT_RUBI,
    ),
    ChecklistItem("lineup_live", "8. Live lineup", "lineups", ("live",), _NOT_RUBI),
    ChecklistItem("lineup_finished", "8. Finished lineup", "lineups", ("finished",), _NOT_RUBI),
    ChecklistItem(
        "lineup_rubiscore",
        "8. Lineups (only if Rubiscore pages show them)",
        "lineups",
        ("lineup_unpublished", *_MATCH_STATES),
        _RUBI,
        False,
    ),
)

# docs/06 item 7 (a live match sampled about every minute) is covered by the sampler (A05a).
POLL_ITEM_TEXT = "7. Live match sampled about every minute (sampler, A05a)"


def checklist_for(source: str) -> tuple[ChecklistItem, ...]:
    return tuple(item for item in CHECKLIST if source in item.sources)
