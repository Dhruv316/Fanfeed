"""Rubiscore ratings parser checks (A15b step 1): limits and structure checks, all pure.

Used by `ratings_parser.py`. No I/O, no network, no clock, no logging. No message built here ever
holds body text: only positions, counts and the limit below.

THE LIMIT (generous on purpose; it catches a broken or doubled answer, not an odd match)
- `MAX_PLAYER_ENTRIES` = 120. The real samples have 40 `playerStats` items and 40 lineup players
  (20 per team: 11 starters and 9 substitutes) in all 88 answers that hold them. 120 is three
  times that. More items than that in `playerStats`, or more players than that in the four
  lineup lists together, is an ERROR (`SourceFormatError`), not a warning. A06b has no player
  limit and no flag-or-error choice for a count; the A13c precedent (`MAX_GOALS_PER_SIDE`) is an
  error for a COUNT and a warning only for one odd but readable VALUE. A football match with
  more than 120 players is not a match answer: it means a doubled, broken or different document,
  and records built from it would be wrong. The check runs BEFORE any record is built.

THE STRUCTURE (observed in samples: `match_detail_live_20261129-164103.json` and the 87 polls)
- `ok`: the answer has `"ok": true` in all 88 samples. When the key is there and is not `true`
  the answer is an error answer and raises. A missing `ok` is accepted (only the structure
  below decides). UNVERIFIED: what Rubiscore really answers for an unknown match id or an error;
  no sample has one, so every such body in the tests is MADE UP.
- Team ids: `data.match.home.teamId` and `away.teamId` must be whole numbers and different. The
  side of every entry is worked out from them, so without them no entry could be placed.
- `playerStats` items: an item that is an object and has a whole-number `playerId` is a rating
  entry. An item that is an object WITHOUT one but with any of the keys `teamId`, `rating` or
  `minutes` is a rating entry that lost (or changed the type of) its required id: it raises,
  naming its position (the number of entries before it, the same numbering as the reader).
  Without this rule such an item would be counted as a harmless marker and the ratings would
  vanish from the result. Any other item (not an object, or an object with none of those keys)
  is a marker, as before. A non-empty `playerStats` in which NO item is a rating entry raises:
  every item being a marker means the format changed.

THE CONTENT TYPE (A15b step 2, the same rule as the Flashscore events parser, A13c step 2)
- A `content-type` header whose media type is not `application/json` (or `*+json`) raises. A
  missing header, or one with no media type, is accepted. The header value is never shown. The
  match data samples were served as `application/json` (`_notes.md`), so nothing real changes.
  Needed because the A06b contract kit feeds a wrong content type and a JSON body used to parse.
"""

from collections.abc import Mapping
from typing import Final

from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import changed_format
from fanfeed.sources.rubiscore.match_answer import (
    list_of,
    mapping_of,
    read_team_ids,
    whole_number_of,
)
from fanfeed.sources.rubiscore.ratings_reader import PLAYER_STATS_KEY

MAX_PLAYER_ENTRIES: Final = 120
# Characters of an id that a warning shows (the same cut as the Flashscore parsers).
SHOWN_CHARS: Final = 30
# Observed in samples: the content type of the match data answers (`_notes.md`).
JSON_MEDIA_TYPE: Final = "application/json"
JSON_SUFFIX: Final = "+json"
# Observed in samples: `"ok": true` is the first key of every match data answer.
OK_KEY: Final = "ok"
# Observed in samples: the keys of a `playerStats` entry, other than `playerId`, that make an
# object look like a rating entry (`passes` and `passesAccurate` are in only some entries).
ENTRY_LOOKING_KEYS: Final = ("teamId", "rating", "minutes")


def shown(value: str) -> str:
    """An id for a warning line: quoted, cut at `SHOWN_CHARS` characters."""
    cut = value if len(value) <= SHOWN_CHARS else value[: SHOWN_CHARS - 3] + "..."
    return f"'{cut}'"


def check_content_type(raw: RawResponse) -> None:
    """A `content-type` header whose media type is not JSON raises `SourceFormatError`.

    A missing header, or one with no media type, is accepted. The text never holds the header.
    """
    value = next((v for name, v in raw.headers.items() if name.lower() == "content-type"), None)
    if value is None:
        return
    media = value.split(";", 1)[0].strip().lower()
    if media and media != JSON_MEDIA_TYPE and not media.endswith(JSON_SUFFIX):
        raise changed_format(raw.source, "the content type is not JSON")


def check_ok_flag(raw: RawResponse, answer: object) -> None:
    """Raise when the answer has an `ok` key that is not `true` (an error answer)."""
    top = mapping_of(answer)
    if top is not None and OK_KEY in top and top[OK_KEY] is not True:
        raise changed_format(raw.source, "the answer says it is not ok (an error answer)")


def check_team_ids(raw: RawResponse, match: Mapping[str, object]) -> None:
    """Raise when the home or away team id is missing, not a whole number, or both are equal."""
    ids = read_team_ids(match)
    for side, value in (("home", ids.home), ("away", ids.away)):
        if value is None:
            raise changed_format(
                raw.source, f"the {side} team id is missing or is not a whole number"
            )
    if ids.home == ids.away:
        raise changed_format(raw.source, "the home and away team ids are the same")


def check_count(raw: RawResponse, what: str, count: int) -> None:
    """Raise when `count` players in `what` is above `MAX_PLAYER_ENTRIES`."""
    if count > MAX_PLAYER_ENTRIES:
        raise changed_format(
            raw.source,
            f"{what} holds {count} players, more than the limit of {MAX_PLAYER_ENTRIES}",
        )


def check_player_stats(raw: RawResponse, match: Mapping[str, object]) -> None:
    """The size and entry checks of `data.match.playerStats` (see the module text).

    A missing or non-list `playerStats` is NOT judged here: the reader raises for it.
    """
    items = list_of(match.get(PLAYER_STATS_KEY))
    if items is None:
        return
    check_count(raw, "data.match.playerStats", len(items))
    entries = 0
    for item in items:
        values = mapping_of(item)
        if values is None:
            continue
        if whole_number_of(values, "playerId") is not None:
            entries += 1
        elif any(key in values for key in ENTRY_LOOKING_KEYS):
            raise changed_format(
                raw.source,
                f"rating entry at position {entries}: the player id is missing or is not a"
                " whole number",
            )
    if items and entries == 0:
        raise changed_format(
            raw.source,
            f"none of the {len(items)} items of data.match.playerStats is a rating entry",
        )
