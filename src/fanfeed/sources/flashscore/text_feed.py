"""Flashscore text feed helpers (A10 step 3): the format only, no match knowledge.

The Flashscore text feeds (the fixtures page feed of A07 and the day feed of A10) share one text
format, "observed in samples" (docs/BUILD_LOG.md, "Flashscore day feed: where the fields sit"):
records are separated by `~`, the fields of a record by `¬`, and a field is `KEY÷value`. Later
readers (for example a per-match feed reader) can reuse these three pure functions. They do no
I/O, touch no network, read no clock, and never put the text they read into an error.

The separators are the ones the A07 reader already names; they are imported, not copied.
"""

from collections.abc import Iterator

from fanfeed.domain.enums import Source
from fanfeed.sources.flashscore.fixtures_reader import (
    FIELD_SEPARATOR,
    KEY_VALUE_SEPARATOR,
    RECORD_SEPARATOR,
)
from fanfeed.sources.parsing import changed_format


def decode_feed_text(source: Source, body: bytes, what: str) -> str:
    """The body as text. Raises `SourceFormatError` when it is not valid UTF-8 text.

    This is the one copy of the body that the readers make (a 600 KB body gives a text of about
    the same size, because every character of the samples is below U+0100). `what` names the
    feed in the error, for example "the day feed". The body is never part of the message.
    """
    text: str | None
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        text = None
    if text is None:
        # Raised OUTSIDE the `except` block: inside it, the decode error (which holds a piece of
        # the body) would stay reachable as `__context__` of our error, even with `from None`.
        raise changed_format(source, f"{what} is not valid UTF-8 text")
    return text


def iter_records(text: str) -> Iterator[str]:
    """The non-empty records of the feed text, in source order.

    Walks the text with `str.find`: no regular expression, and no list of all records (one
    record at a time is alive). Empty records (the feed ends with `~~`) are not returned.
    """
    cursor = 0
    length = len(text)
    while cursor < length:
        end = text.find(RECORD_SEPARATOR, cursor)
        if end < 0:
            end = length
        if end > cursor:
            yield text[cursor:end]
        cursor = end + 1


def field_pairs(record: str) -> list[tuple[str, str]]:
    """Every `KEY÷value` field of one record as (key, value), in source order, repeats kept.

    A part without `÷` (for example the empty text after the last `¬`) is not a field and is
    left out. The value is the text after the FIRST `÷`, exactly as it is (no trimming).
    """
    pairs: list[tuple[str, str]] = []
    for part in record.split(FIELD_SEPARATOR):
        key, divider, value = part.partition(KEY_VALUE_SEPARATOR)
        if divider:
            pairs.append((key, value))
    return pairs
