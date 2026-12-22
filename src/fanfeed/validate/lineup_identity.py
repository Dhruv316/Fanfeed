"""The lineup key (A14a): the identity of one lineup entry inside a match, a source and a team.

PURE. No I/O, no clock, no randomness. The same inputs always give the same key.

THE RULE
1. The source gives a player id: the key IS that id, exactly as the source writes it (spaces at
   the ends removed).
2. No id: the key is `name:` + the normalized player name + `#` + the shirt number (or `-` when
   there is none). The normalized name is the A08 `name_key` (NFKD, case folding, accents and
   punctuation removed, spaces collapsed).

The `name:` prefix keeps the two forms apart: an id that starts with `name:` is refused
(`LineupKeyError`), so an id can never be mistaken for the name form. A name that holds no letter
and no digit has no key and is refused too.

WHICH SOURCE USES WHICH FORM (evidence: the real samples, docs/BUILD_LOG.md "A14a")
- Flashscore: the ID form. Every one of the 46 + 40 + 40 official records in the three real
  samples has a `source_player_id` (the parser cannot build a record without one).
- 365Scores: the ID form. Every one of the 46 + 40 records of the two real samples has one.
- The name form is the fallback for a source that gives no id (none of the real samples needs it).

KNOWN WEAKNESS OF THE NAME FORM. The key holds the name AND the shirt number, so a corrected name
or a corrected shirt number gives another key. It looks like a removal plus an addition: the new
entry is inserted at once and the old one is held and removed only after the confirming polls
(the removal rule). A wrong key can therefore never delete a player by itself. With the ID form
a correction of the name, the shirt number, the position or the role stays an update of the same
entry.
"""

from typing import Final

from fanfeed.matching.name_key import name_key

NAME_FORM_PREFIX: Final = "name:"
NO_SHIRT: Final = "-"


class LineupKeyError(ValueError):
    """A lineup entry cannot get a key. The text never holds a name or an id."""


def lineup_key(
    *, source_player_id: str | None, player_name: str, shirt_number: int | None = None
) -> str:
    """The key of one lineup entry. See the module text for the rule."""
    if source_player_id is not None and source_player_id.strip():
        player_id = source_player_id.strip()
        if player_id.startswith(NAME_FORM_PREFIX):
            raise LineupKeyError("a source player id must not start with the name form prefix")
        return player_id
    normalized = name_key(player_name)
    if not normalized:
        raise LineupKeyError("the player name has no letter or digit, so it has no key")
    shirt = NO_SHIRT if shirt_number is None else str(shirt_number)
    return f"{NAME_FORM_PREFIX}{normalized}#{shirt}"
