"""The identity of a lineup entry (A14a step 1): the lineup key. Pure, nothing else.

`lineup_key` gives the key of ONE lineup record; `lineup_keys` does it for a whole list, in list
order, and is what callers use. The key identifies a player INSIDE one match and one team. The
match, the source and the team are NOT in the key: they are columns of `match_lineups`, and the
database's unique constraint is (match, source, team, key).

TWO FORMS, readable text with a version prefix (not a hash):
- id form, when the source gives a player id: `v1:id:<source player id>`.
- name form, only when it gives none: `v1:name:<name key>|<shirt number>`. The name is the A08
  `name_key` (accents, case and punctuation removed). It holds only letters, digits and spaces,
  so `|` cannot occur in it and the text is unambiguous. A missing shirt number gives an empty
  part.

Nothing depends on the platform, the locale, the environment or Python's `hash()`. The A08 name
key uses the Unicode tables of the pinned Python version.

A change of ANY rule here changes stored keys, so it is a DATA MIGRATION: the golden tests pin
the algorithm on purpose.

KNOWN WEAKNESS of the name form: a corrected name (one that normalizes differently) or a
corrected shirt number gives a new key, so it looks like a removal plus an addition. The
confirmation rule of step 2 handles the removal.

The helper does not judge duplicates: two equal keys in one team stay two equal keys (the save
rules decide, and the database refuses the second row).

Errors never hold a name or other body text, only the position in the list.
"""

from collections.abc import Sequence
from typing import Final

from fanfeed.matching.name_key import name_key
from fanfeed.sources.records import LineupEntryRecord

KEY_VERSION: Final = "v1"


class LineupIdentityError(ValueError):
    """A lineup record cannot get a key. The text never holds a name or any body text."""


def lineup_key(record: LineupEntryRecord) -> str:
    """The key of one record. Raises `LineupIdentityError` when nothing identifies the player:
    no id, no letter or digit in the name, and no shirt number."""
    if record.source_player_id is not None:
        return f"{KEY_VERSION}:id:{record.source_player_id}"
    name = name_key(record.player_name)
    number = "" if record.shirt_number is None else str(record.shirt_number)
    if not name and not number:
        raise LineupIdentityError("no player id, no usable name and no shirt number")
    return f"{KEY_VERSION}:name:{name}|{number}"


def lineup_keys(records: Sequence[LineupEntryRecord]) -> tuple[str, ...]:
    """The keys of a whole list, one per record, in the order of `records`."""
    keys: list[str] = []
    for position, record in enumerate(records):
        try:
            keys.append(lineup_key(record))
        except LineupIdentityError as exc:
            raise LineupIdentityError(f"lineup entry at position {position}: {exc}") from exc
    return tuple(keys)
