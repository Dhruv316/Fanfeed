"""Flashscore persisted-query answer helpers (A13 step 2): the shared, format-only part.

The `dlie2` request (see `incidents_config.py`) answers with one JSON document that holds the
lineups of both teams and, inside every player, that player's incidents. This module knows the
FORMAT of that document and nothing about incidents: it decodes the body, finds the event
participants and hands out the players, each with where it sits. The incident reader
(`incidents_reader.py`) is built on it, and the lineup reader (`lineups_reader.py`, A13a)
uses it too.
Pure: no I/O, no network, no clock, no logging. Nothing is mapped, converted or trimmed.

WHAT THE SAMPLE LOOKS LIKE (observed in samples: `lineups_finished_20261207-105333.json` and
`match_detail_live_20261129-164504.json`, see docs/BUILD_LOG.md, "A13 step 1"). One JSON object,
written on one line, no BOM:

    {"data": {"findEventById": {"eventParticipants": [
        {"id": "Kl4IpL2n", "type": {"side": "HOME"}, "name": "...",
         "lineup": {"players": [{"id": "8EZ7QILP", "fieldName": "...", "listName": "...",
                                 "incidents": [...], ...}, ...], ...}},
        {... the AWAY participant ...}]}}}

`eventParticipants` has 2 entries in both samples, HOME first. Each has `lineup.players` (23 in
the finished sample, 20 in the live one: starters first, then substitutes).

WHEN IT RAISES
`SourceFormatError` (through `changed_format`, so the text never holds the body or a piece of
it) only when the overall structure is not recognised: the body is not JSON text (or is nested
too deeply to read), the top level is not an object, or there is no `data.findEventById` object
or no `eventParticipants` list. Anything finer is NOT judged here (A13c): a participant that is
not an object, or has no `lineup.players` list (for example a lineup that is not published), gives
no players; a player that is not an object is left out.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import changed_format

# Observed in samples: the keys on the way from the top of the answer to the participants.
DATA_KEY: Final = "data"
EVENT_KEY: Final = "findEventById"
PARTICIPANTS_KEY: Final = "eventParticipants"


@dataclass(frozen=True, slots=True)
class ParticipantRef:
    """Where a player sits: the event participant (one team of the match) that holds it.

    Both values are text exactly as in the sample, or None when the key is missing or is not
    text. `id` is `eventParticipants[].id` (for example `Kl4IpL2n`: the EVENT participant id, not
    the team id). `side` is `eventParticipants[].type.side` (`HOME` or `AWAY` in the samples).
    """

    id: str | None
    side: str | None


@dataclass(frozen=True, slots=True)
class LineupPlayerSlot:
    """One entry of `eventParticipants[].lineup.players[]` and the participant that holds it.

    `player` is the raw JSON object of the player (a reference into the decoded answer, not a
    copy). Read its values with the helpers below. This object is for the readers that build on
    it and is dropped with the decoded answer, so it is not a result type.
    """

    participant: ParticipantRef
    player: Mapping[str, object]


def mapping_of(value: object) -> Mapping[str, object] | None:
    """The value if it is a JSON object, else None."""
    return value if isinstance(value, dict) else None


def list_of(value: object) -> list[object] | None:
    """The value if it is a JSON list, else None."""
    return value if isinstance(value, list) else None


def dig(value: object, *keys: str) -> object:
    """Follow `keys` through nested JSON objects. None as soon as a step is not an object."""
    for key in keys:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def text_of(values: Mapping[str, object], key: str) -> str | None:
    """The value of `key` if it is text, else None (key missing, or a value of another type)."""
    value = values.get(key)
    return value if isinstance(value, str) else None


def flag_of(values: Mapping[str, object], key: str) -> bool | None:
    """The value of `key` if it is true or false, else None."""
    value = values.get(key)
    return value if isinstance(value, bool) else None


def texts_of(values: Mapping[str, object], key: str) -> tuple[str, ...] | None:
    """The value of `key` as a tuple of texts, in order, if it is a list of texts, else None.

    An empty list gives an empty tuple (not None).
    """
    value = values.get(key)
    if not isinstance(value, list):
        return None
    if not all(isinstance(item, str) for item in value):
        return None
    return tuple(value)


def decode_answer(raw: RawResponse) -> object:
    """The JSON value of the body. Raises `SourceFormatError` when it is not JSON text.

    One decode of the body, no other copy. A body that is not valid UTF-8, not valid JSON, empty
    or nested too deeply is an unrecognised format.
    """
    parsed: object = None
    problem: str | None = None
    try:
        parsed = json.loads(raw.body)
    except RecursionError:
        problem = "the answer is nested too deeply to read"
    except ValueError:  # JSONDecodeError and UnicodeDecodeError: both hold part of the body
        problem = "the answer is not valid JSON text"
    if problem is not None:
        # Raised OUTSIDE the `except` blocks: inside them, the decode error (which holds the body)
        # would stay reachable as `__context__` of our error, even with `from None`.
        raise changed_format(raw.source, problem)
    return parsed


def read_event(raw: RawResponse) -> Mapping[str, object]:
    """The `data.findEventById` object of the answer, once the overall structure is checked.

    Raises `SourceFormatError` only when the overall structure is not recognised (see the module
    text). After it returns, `event_participants` always gives a list. The event is a reference
    into the decoded answer, which stays alive as long as the caller holds it.
    """
    answer = decode_answer(raw)
    if not isinstance(answer, dict):
        raise changed_format(raw.source, "the answer is not a JSON object")
    event = mapping_of(dig(answer, DATA_KEY, EVENT_KEY))
    if event is None:
        raise changed_format(raw.source, "the answer has no data.findEventById object")
    if list_of(event.get(PARTICIPANTS_KEY)) is None:
        raise changed_format(raw.source, "the answer has no eventParticipants list")
    return event


def event_participants(event: Mapping[str, object]) -> list[object]:
    """The `eventParticipants` list of an event returned by `read_event` (never None there)."""
    participants = list_of(event.get(PARTICIPANTS_KEY))
    return participants if participants is not None else []


def participant_ref(values: Mapping[str, object]) -> ParticipantRef:
    """Where a participant sits: its id and its side, as in the sample (None when missing)."""
    return ParticipantRef(
        id=text_of(values, "id"),
        side=text_of(mapping_of(values.get("type")) or {}, "side"),
    )


def read_lineup_players(raw: RawResponse) -> tuple[LineupPlayerSlot, ...]:
    """Every player of every participant, in source order (participants, then players).

    Raises `SourceFormatError` only when the overall structure is not recognised (see the module
    text). Players are references into the decoded answer; the answer is freed when the caller
    has taken what it needs.
    """
    slots: list[LineupPlayerSlot] = []
    for participant in event_participants(read_event(raw)):
        values = mapping_of(participant)
        if values is None:
            continue
        ref = participant_ref(values)
        players = list_of(dig(values, "lineup", "players"))
        if players is None:
            continue
        for player in players:
            player_values = mapping_of(player)
            if player_values is not None:
                slots.append(LineupPlayerSlot(participant=ref, player=player_values))
    return tuple(slots)
