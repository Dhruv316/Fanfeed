"""Flashscore events parser checks (A13c step 1): limits and structure checks, all pure.

Used by `events_parser.py`. No I/O, no network, no clock, no logging. No message built here ever
holds body text: only positions, the two side words and the limits below.

THE LIMITS (generous on purpose; they catch a broken or doubled answer, not an odd match)
- `MAX_PLAUSIBLE_MINUTE` = 130. A minute above it is FLAGGED: the record is kept and the parse
  result gets a warning (the A06b way for a value that is odd but readable: see the kickoff
  warning of `parse_fixtures`; a parser does not judge values, A11 does). 130 is far beyond the
  90 minutes plus added time of a match and 120 minutes of extra time. The real samples top out
  at 90+9'. Added time is not added to the bound: the minute text allows at most 2 digits of it.
- `MAX_GOALS_PER_SIDE` = 25. More goal events than that for one side is an ERROR
  (`SourceFormatError`): no real match comes near it (the real sample has 6 for one side), so
  it means a doubled or broken answer.

THE STRUCTURE (observed in samples: `lineups_finished_20261207-105333.json` and
`match_detail_live_20261129-164504.json`; every participant has `type.side` HOME or AWAY and a
`lineup.players` list, and every player has an `incidents` list, empty or not). The reader of
A13 is lenient on purpose (the lineups adapter shares it). For EVENTS a missing part could hide
events, so `check_participants` is strict: it raises when the answer has no participant, when a
participant is not an object, has no `lineup.players` list or a side other than HOME or AWAY
(or the same side as another participant), when a player is not an object or has no `incidents`
list. Exactly two participants is NOT demanded (observed in two samples only).
UNVERIFIED: that Flashscore never answers a real match with an unpublished lineup in this form.
In that case this parser raises instead of returning an empty result (decision in
docs/BUILD_LOG.md, "A13c step 1").
"""

from collections.abc import Mapping
from typing import Final

from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.incident_side import AWAY_SIDE, HOME_SIDE
from fanfeed.sources.flashscore.pq_answer import (
    DATA_KEY,
    EVENT_KEY,
    PARTICIPANTS_KEY,
    decode_answer,
    dig,
    list_of,
    mapping_of,
)
from fanfeed.sources.parsing import changed_format

# Media types accepted for the events answer (A13c step 2). The samples are JSON; a header that is
# missing, or has no media type, is accepted (the same rule as the fixtures parser).
JSON_MEDIA_TYPE: Final = "application/json"
JSON_SUFFIX: Final = "+json"

MAX_PLAUSIBLE_MINUTE: Final = 130
MAX_GOALS_PER_SIDE: Final = 25
# Characters of an id that a warning shows (the same cut as the fixtures parser).
SHOWN_CHARS: Final = 30
# The key of a GraphQL answer that reports problems. UNVERIFIED for Flashscore: not in any sample.
ERRORS_KEY: Final = "errors"


def shown(value: str) -> str:
    """An id for a warning line: quoted, cut at `SHOWN_CHARS` characters."""
    text = repr(value)
    return text if len(text) <= SHOWN_CHARS else text[: SHOWN_CHARS - 3] + "..."


def minute_warning(position: int, minute: int) -> str | None:
    """The warning for an implausible minute of the entry at `position`, or None."""
    if minute <= MAX_PLAUSIBLE_MINUTE:
        return None
    return (
        f"implausible minute at position {position}: above {MAX_PLAUSIBLE_MINUTE}, "
        "the event was kept"
    )


def check_goal_counts(raw: RawResponse, goals_by_side: Mapping[str, int]) -> None:
    """Raise `SourceFormatError` when one side has more goal events than `MAX_GOALS_PER_SIDE`."""
    for side, label in ((HOME_SIDE, "home"), (AWAY_SIDE, "away")):
        if goals_by_side.get(side, 0) > MAX_GOALS_PER_SIDE:
            raise changed_format(
                raw.source,
                f"more than {MAX_GOALS_PER_SIDE} goal events for the {label} side",
            )


def _broken(raw: RawResponse, where: str, problem: str) -> SourceFormatError:
    return changed_format(raw.source, f"{where}: {problem}")


def check_participants(raw: RawResponse) -> list[object]:
    """Check the shape of the participants and their players, and return the participants.

    Pure; see the module text. Raises `SourceFormatError` naming positions only. The overall
    structure (an object with `data.findEventById.eventParticipants` as a list) was already
    checked by the A13 reader, which the caller runs first.
    """
    answer = decode_answer(raw)
    if isinstance(answer, dict) and ERRORS_KEY in answer:
        raise changed_format(raw.source, "the answer reports errors")
    participants = list_of(dig(answer, DATA_KEY, EVENT_KEY, PARTICIPANTS_KEY))
    if not participants:
        raise changed_format(raw.source, "the answer has no event participants")
    sides: set[str] = set()
    for index, participant in enumerate(participants):
        where = f"participant at position {index}"
        values = mapping_of(participant)
        if values is None:
            raise _broken(raw, where, "it is not an object")
        side = dig(values, "type", "side")
        if side not in (HOME_SIDE, AWAY_SIDE):
            raise _broken(raw, where, "the side marker is not HOME or AWAY")
        if side in sides:
            raise _broken(raw, where, "the side marker is used twice")
        sides.add(str(side))
        players = list_of(dig(values, "lineup", "players"))
        if players is None:
            raise _broken(raw, where, "it has no lineup players list")
        for player_index, player in enumerate(players):
            player_values = mapping_of(player)
            if player_values is None or list_of(player_values.get("incidents")) is None:
                raise _broken(
                    raw, f"{where}, player at position {player_index}", "it has no incidents list"
                )
    return participants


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
