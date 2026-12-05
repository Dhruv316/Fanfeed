"""The matching key of a team name (A08 part 2.1): a pure function, nothing else.

`name_key(name)` turns a team name into the text that matching will compare. Matching is EXACT on
this key (part 2.2): there is no fuzzy matching, no nickname, no stop-word removal and no
abbreviation handling here. The function returns a NEW string and never changes its input or the
official name it was made from.

THE RULES, in this order:
1. Unicode normalization form NFKD. NFKD splits a letter with an accent into the plain letter and
   combining marks, so the marks can be removed. The compatibility part also turns a no-break
   space, a full-width letter or a ligature such as the one in "fi" into its plain text. NFC and
   NFD would not do that, and a team name copied from a page may hold such characters.
2. Case folding with `str.casefold()` (stronger than `lower()`; it is not locale dependent).
3. NFKD again, because case folding can make a new accent (for example a dotted capital I).
4. Every combining mark (Unicode category starting with "M") is removed. Marks are not turned
   into spaces: "Atletico" and "Atlético" give the same key.
5. Every character that is not a letter (category "L...") or a digit/number (category "N...")
   becomes a space. That covers punctuation (dot, hyphen, apostrophe, ampersand, slash and so
   on), symbols, tabs, line breaks and the no-break space.
6. Runs of spaces become one space and both ends are stripped.

LETTERS THAT DO NOT DECOMPOSE. Some letters have no accent to remove and NFKD leaves them whole
(for example the letters o with a stroke, d with a stroke, l with a stroke and the ligature ae).
The ONE rule: this function has NO mapping of its own for such letters. They stay exactly as
`str.casefold()` gives them. The real samples (docs/BUILD_LOG.md, "What the teams samples show")
hold no non-ASCII letter at all, so no letter is mapped, and a mapping for a letter that the
samples do not show would be a guess. Casefold itself does one such change: the German sharp s
becomes "ss". That is the standard library's folding, not a rule of ours. Whether "Odegaard" and
the same name with a stroked o should match is for the alias table (part 4), not for this key.

EMPTY KEY. A name that is empty, blank, or holds no letter and no digit after the rules gives the
empty key "". The function raises nothing. The caller decides what an empty key means (the
matcher of part 2.2 will refuse it).

PURE. Deterministic. It depends on no locale, no clock, no environment, no file, no network. Only
the standard library (`unicodedata`) is used. The key of a key is the same key.
"""

import unicodedata
from typing import Final

_NORMAL_FORM: Final = "NFKD"


def name_key(name: str) -> str:
    """The matching key of `name`: see the module text for the rules. Pure, raises nothing."""
    decomposed = unicodedata.normalize(_NORMAL_FORM, name)
    folded = unicodedata.normalize(_NORMAL_FORM, decomposed.casefold())
    kept: list[str] = []
    for char in folded:
        category = unicodedata.category(char)
        if category.startswith("M"):
            continue
        kept.append(char if category[0] in "LN" else " ")
    return " ".join("".join(kept).split())
