"""Flashscore raw entry reader (A07 step 3): the HTML fixtures page, read as raw entries.

A pure function from the A06b `RawResponse` to the raw fixture entries of the page. No I/O, no
network, no clock, no logging. Nothing is mapped, converted, trimmed or judged here: every value
is the text exactly as the sample has it. Mapping to fixture records, status and time conversion
and the handling of single broken entries are later steps (A07 step 4 and A07b).

WHAT THE SAMPLE LOOKS LIKE (observed in samples: both chosen pages, see docs/BUILD_LOG.md,
"What the fixtures samples show"). The page has inline script blocks of the form

    cjs.initialFeeds['fixtures'] = {
        data: `SA÷1¬~ZA÷ENGLAND: EPL¬...¬~AA÷U5EV20Ls¬AD÷1795953600¬...¬~AA÷...¬~~`,
        ...
    }

The page has four feeds (`summary-results`, `summary-fixtures`, `results`, `fixtures`). Only the
one named `fixtures` is read, as step 1 chose. Its name is written with single quotes in the
samples (`summary-fixtures` has double quotes); that exact form is what is looked for.
Inside the backticks the data is text, not JSON: records are separated by `~`, the fields of a
record by `¬`, and a field is `KEY÷value`. The first two records are `SA÷1` and the league
header `ZA÷...`; every match record starts with `AA÷`. The last records are empty (the feed ends
with `~` or `~~`). Observed in both samples: no backtick, no `~` and no line break inside the data.

WHAT THE READER DOES
- Finds the marker, then `=`, `{`, `data:` and the opening backtick (spaces and line breaks
  between them are allowed), then takes everything up to the next backtick.
- Splits that text into records. A record that starts with `AA÷` is a fixture entry. Any other
  non-empty record (`SA`, `ZA`, ...) is a skipped marker and is only counted. Empty records are
  nothing and are not counted.
- A fixture entry keeps the values of the keys listed in `RawFixtureEntry`, as text. A key that
  is missing in the record stays None (never an empty text, never a guess). If a key appears
  twice in one record the first one is kept. Keys not listed are ignored.
- `position` is the index of the entry among the fixture entries, in source order (0, 1, 2...).

WHEN IT RAISES
`SourceFormatError` (through `changed_format`, so the text never holds the body or a piece of it)
only when the overall structure is not recognised: no `fixtures` feed marker, no data start, no
data end, the data is not valid UTF-8 text, or the data holds no `KEY÷value` field at all. A feed
with markers and zero fixture entries is understood and gives an empty result.
"""

from dataclasses import dataclass
from typing import Final

from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.parsing import changed_format

# Observed in samples: the name of the feed that holds the fixtures, with its single quotes.
FEED_MARKER: Final = b"cjs.initialFeeds['fixtures']"
_AFTER_MARKER: Final = (b"=", b"{", b"data:", b"`")  # observed: ` = {` newline, spaces, `data: ``
_FEED_END: Final = b"`"
_WHITESPACE: Final = b" \t\r\n"

# Observed in samples: the separators of the text format.
RECORD_SEPARATOR: Final = "~"
FIELD_SEPARATOR: Final = "¬"
KEY_VALUE_SEPARATOR: Final = "÷"
# Observed in samples: every match record starts with this key.
FIXTURE_FIRST_FIELD: Final = "AA" + KEY_VALUE_SEPARATOR


@dataclass(frozen=True, slots=True)
class RawFixtureEntry:
    """One match record of the `fixtures` feed. Every value is text exactly as in the sample.

    Each name is the sample's own key in lower case. Where it sits: in the match record, as the
    field `KEY÷value` (so `aa` is the field `AA÷...`). All of these are "observed in samples"
    (present in all 110 EPL and 120 La Liga records), the meaning notes come from the step 1
    study. None means the key was not in the record.
    """

    # Index among the fixture entries of the sample, in source order.
    position: int
    # AA: match id (8 characters in the samples). Always the first field of the record.
    aa: str
    # AD: kickoff, 10 digits, kept as text. A Unix timestamp in seconds (UNVERIFIED: not converted).
    ad: str | None
    # ADE: the same value as AD in every record of the samples.
    ade: str | None
    # AB: status code. `AC` and `CR` carry the same value in every record of the samples. Only
    # `1` was seen in this feed; what it means is UNVERIFIED and is not mapped here.
    ab: str | None
    ac: str | None
    cr: str | None
    # ER: round label, text such as `Round 12`.
    er: str | None
    # Home team (UNVERIFIED: "home" is inferred from the order of the two groups, first = home).
    # Name: AE, FH and CX (equal in every record of the samples).
    ae: str | None
    fh: str | None
    cx: str | None
    # PX: team id. WM: 3-letter code. WU: url slug.
    px: str | None
    wm: str | None
    wu: str | None
    # JA: a further id in the home group, meaning UNVERIFIED.
    ja: str | None
    # Away team. Name: AF and FK.
    af: str | None
    fk: str | None
    # PY: team id. WN: 3-letter code. WV: url slug.
    py: str | None
    wn: str | None
    wv: str | None
    # JB: a further id in the away group, meaning UNVERIFIED.
    jb: str | None


@dataclass(frozen=True, slots=True)
class RawFixtureEntries:
    """What the reader returns: the entries in source order and how many markers were skipped."""

    entries: tuple[RawFixtureEntry, ...]
    # Non-empty records that are not fixture entries (observed: `SA÷1` and the `ZA÷` header).
    skipped_markers: int


def _step(body: bytes, cursor: int, token: bytes) -> int | None:
    """The position after `token` if it comes next (spaces and line breaks first), else None."""
    while cursor < len(body) and body[cursor] in _WHITESPACE:
        cursor += 1
    if body.startswith(token, cursor):
        return cursor + len(token)
    return None


def _feed_text(raw: RawResponse) -> str:
    """The text between the backticks of the `fixtures` feed. Raises `SourceFormatError`."""
    body = raw.body
    marker_at = body.find(FEED_MARKER)
    if marker_at < 0:
        raise changed_format(raw.source, "the fixtures feed marker was not found")
    cursor = marker_at + len(FEED_MARKER)
    for token in _AFTER_MARKER:
        moved = _step(body, cursor, token)
        if moved is None:
            raise changed_format(raw.source, "the fixtures feed does not start with its data")
        cursor = moved
    end = body.find(_FEED_END, cursor)
    if end < 0:
        raise changed_format(raw.source, "the fixtures feed has no end")
    text: str | None
    try:
        # One copy only: the text of the feed itself, not of the whole page.
        text = str(memoryview(body)[cursor:end], "utf-8")
    except UnicodeDecodeError:
        text = None
    if text is None:
        # Raised OUTSIDE the `except` block: inside it, the decode error (which holds the feed
        # bytes) would stay reachable as `__context__` of our error, even with `from None`.
        raise changed_format(raw.source, "the fixtures feed is not valid UTF-8 text")
    if KEY_VALUE_SEPARATOR not in text:
        raise changed_format(raw.source, "the fixtures feed holds no KEY÷value field")
    return text


def _fields_of(record: str) -> dict[str, str]:
    """All `KEY÷value` fields of one record. The first one wins when a key repeats."""
    values: dict[str, str] = {}
    for part in record.split(FIELD_SEPARATOR):
        key, divider, value = part.partition(KEY_VALUE_SEPARATOR)
        if divider and key not in values:
            values[key] = value
    return values


def _entry(position: int, record: str) -> RawFixtureEntry:
    values = _fields_of(record)
    return RawFixtureEntry(
        position=position,
        aa=values["AA"],
        ad=values.get("AD"),
        ade=values.get("ADE"),
        ab=values.get("AB"),
        ac=values.get("AC"),
        cr=values.get("CR"),
        er=values.get("ER"),
        ae=values.get("AE"),
        fh=values.get("FH"),
        cx=values.get("CX"),
        px=values.get("PX"),
        wm=values.get("WM"),
        wu=values.get("WU"),
        ja=values.get("JA"),
        af=values.get("AF"),
        fk=values.get("FK"),
        py=values.get("PY"),
        wn=values.get("WN"),
        wv=values.get("WV"),
        jb=values.get("JB"),
    )


def read_raw_fixture_entries(raw: RawResponse) -> RawFixtureEntries:
    """Read the raw fixture entries of a Flashscore fixtures page. Pure: see the module text.

    Raises `SourceFormatError` only when the overall structure is not recognised.
    """
    entries: list[RawFixtureEntry] = []
    skipped = 0
    for record in _feed_text(raw).split(RECORD_SEPARATOR):
        if not record:
            continue
        if record.startswith(FIXTURE_FIRST_FIELD):
            entries.append(_entry(len(entries), record))
        else:
            skipped += 1
    return RawFixtureEntries(entries=tuple(entries), skipped_markers=skipped)
