"""The identity of a match event (A14 step 1): the deterministic dedupe key. Pure, nothing else.

`event_dedupe_key` computes the text of the A02 `dedupe_key` field for ONE event record of ONE
internal match. `event_dedupe_keys` does it for a whole list in source order and is the function
callers use (it assigns the ordinals). Running the same scrape twice gives the same keys, so a
second run finds the same events and creates no duplicates (R9).

THE KEY TEXT. `v1:` and then the 64 lower-case hex digits of the SHA-256 of a canonical string
(67 characters in all, no space). The version prefix lets a future algorithm live next to this one.
The A02 field rule is only "not empty after trimming"; the key follows it. A change of ANY rule
below changes keys, so it is a data migration: the golden tests pin the algorithm on purpose.

THE CANONICAL STRING. A list of parts, each written as `<length>:<text>` and joined without a
separator. The length is the number of characters (Unicode code points) of the text, so the string
is unambiguous whatever the parts hold (a colon or a digit inside a part cannot move a boundary).
It is encoded as UTF-8 and hashed. Nothing depends on the platform, the locale, the environment
or Python's `hash()`.

TWO FORMS. The first part of the canonical string names the form.
- `I` (the source's own INCIDENT id): `I`, internal match id, source, source incident id.
- `N` (the NATURAL form): `N`, internal match id, source, kind, team side (`home` or `away`),
  minute, added time (empty when none), the normalized primary player, the normalized secondary
  player, ordinal. The primary player is the scorer, the carded player, or the player coming on.
  The secondary player is the assist (empty when none), nothing for a card (empty), or the player
  going off. Players are normalized with the A08 `name_key` (accents, case and punctuation
  removed); a name with no letter or digit, and a missing assist, give an empty part. The ordinal
  separates truly identical events (same parts) by their order in the source, from 1.
Which form a source and kind use is the table `INCIDENT_ID_FORMS` (the evidence is in
docs/BUILD_LOG.md, "A14 step 1"). A pair that is not in the table uses the natural form, and an
id the record happens to carry is then ignored. A pair that IS in the table but a record without
an id is an error (`EventIdentityError`): the source changed, and a guess would make a new key.

NOT in the key: the card colour (a colour correction is an update of the same event), the
source's own match id and team names (the internal match id and the side stand for them), the
time the record was fetched. Events of different sources are NOT merged: the source is part of
every key, so the same real event seen by two sources has two keys (A19 decides how they combine).

KNOWN WEAKNESS of the natural form: when a source corrects a minute or changes a name to another
name, the key changes. The old event then vanishes and a new one appears; the rules of step 2
(vanished, reappeared, hold) handle that. A corrected spelling that normalizes to the same name
keeps the key.

Errors never hold a name or other body text, only the position in the list.
"""

import hashlib
from collections import Counter
from collections.abc import Sequence
from typing import Final

from fanfeed.domain.enums import EventType, Source
from fanfeed.matching.name_key import name_key
from fanfeed.sources.records import CardRecord, EventRecord, GoalRecord, SubstitutionRecord
from fanfeed.validate.event_update_types import MatchContext

KEY_VERSION: Final = "v1"

_FORM_INCIDENT: Final = "I"
_FORM_NATURAL: Final = "N"

# (source, kind) pairs whose records ALWAYS carry the source's own incident id (sample evidence).
INCIDENT_ID_FORMS: Final[frozenset[tuple[Source, EventType]]] = frozenset(
    {
        (Source.FLASHSCORE, EventType.GOAL),
        (Source.FLASHSCORE, EventType.CARD),
        (Source.FLASHSCORE, EventType.SUBSTITUTION),
    }
)


class EventIdentityError(ValueError):
    """An event record cannot get a key. The text never holds a name or any body text."""


def uses_incident_id(source: Source, kind: EventType) -> bool:
    """True when this source and kind are keyed by the source's incident id."""
    return (source, kind) in INCIDENT_ID_FORMS


def _canonical(parts: Sequence[str]) -> str:
    return "".join(f"{len(part)}:{part}" for part in parts)


def _key(parts: Sequence[str]) -> str:
    data = _canonical(parts).encode("utf-8", errors="surrogatepass")
    return f"{KEY_VERSION}:{hashlib.sha256(data).hexdigest()}"


def _players(record: EventRecord) -> tuple[str, str]:
    """The primary and the secondary player of a record, normalized. Empty means unknown."""
    if isinstance(record, GoalRecord):
        assist = record.assist_player_name
        return name_key(record.player_name), name_key(assist) if assist is not None else ""
    if isinstance(record, CardRecord):
        return name_key(record.player_name), ""
    if isinstance(record, SubstitutionRecord):
        return name_key(record.player_on_name), name_key(record.player_off_name)
    raise EventIdentityError("unknown event record type")


def natural_parts(context: MatchContext, record: EventRecord) -> tuple[str, ...]:
    """The natural parts of a record WITHOUT the ordinal: what makes two events 'identical'."""
    primary, secondary = _players(record)
    try:
        side = context.side_of(record.team_name)
    except ValueError as exc:
        raise EventIdentityError("the team of the event is neither side of the match") from exc
    return (
        context.match_id,
        record.source.value,
        record.type.value,
        side,
        str(record.minute),
        "" if record.added_time is None else str(record.added_time),
        primary,
        secondary,
    )


def event_dedupe_key(context: MatchContext, record: EventRecord, *, ordinal: int = 1) -> str:
    """The dedupe key of ONE record. `ordinal` (from 1) only matters for the natural form.

    Prefer `event_dedupe_keys`, which assigns the ordinals. Raises `EventIdentityError` for an
    ordinal below 1, a team name that is neither side of the match, or a record that must have
    an incident id and has none.
    """
    if ordinal < 1:
        raise EventIdentityError("the ordinal must be 1 or more")
    if uses_incident_id(record.source, record.type):
        if record.source_event_id is None:
            raise EventIdentityError(
                "this source and kind must carry an incident id and it is empty"
            )
        return _key([_FORM_INCIDENT, context.match_id, record.source.value, record.source_event_id])
    return _key([_FORM_NATURAL, *natural_parts(context, record), str(ordinal)])


def event_dedupe_keys(context: MatchContext, records: Sequence[EventRecord]) -> tuple[str, ...]:
    """The keys of a whole list, in the order of `records` (the source order).

    The ordinal of a natural-form record is its place among the records with the same natural
    parts, counted from 1 in list order. The result has one key per record and the keys are
    unique: a repeated incident id raises `EventIdentityError` (the position, never the id).
    """
    seen: Counter[tuple[str, ...]] = Counter()
    keys: list[str] = []
    first_at: dict[str, int] = {}
    for position, record in enumerate(records):
        try:
            if uses_incident_id(record.source, record.type):
                key = event_dedupe_key(context, record)
            else:
                parts = natural_parts(context, record)
                seen[parts] += 1
                key = event_dedupe_key(context, record, ordinal=seen[parts])
        except EventIdentityError as exc:
            raise EventIdentityError(f"event at position {position}: {exc}") from exc
        earlier = first_at.setdefault(key, position)
        if earlier != position:
            raise EventIdentityError(
                f"event at position {position} has the same incident id as the event "
                f"at position {earlier}"
            )
        keys.append(key)
    return tuple(keys)
