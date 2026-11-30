"""List the saved real samples of one source (A06b-2a).

The samples live in `tests/fixtures/<source>/` and are named by the rule in
docs/06_SAMPLE_COLLECTION_GUIDE.md:

    <what>_<state>_<YYYYMMDD-HHMMSS>[-N].<json|html|txt>

The time in the name is UTC. The optional `-N` (2, 3, ...) is the sample tool's tie-breaker for
two different bodies saved in the same second, so a name without it counts as the first one.

WHAT IS LISTED
Only files that follow the rule. This helper never reads, writes, renames or deletes a file; it
only looks at names. It is NOT the owner's `check` command: a file with a wrong name is simply
not listed here, and `python -m fanfeed.tools.samples check` is what reports it.

WHAT IS IGNORED
- files whose name starts with `HANDMADE_` (made-up files, they prove nothing),
- files whose name starts with an underscore (`_notes.md`, `_poll_*.jsonl`, ...),
- every folder: only the files directly inside `<fixtures>/<source>/` are looked at, so a
  `tool_tests` folder (the sample tools' own made-up files) is never entered,
- polling samples (state `poll`, saved by the sampler about once a minute) unless asked for with
  `include_polling=True` or by asking for `state="poll"`.

The vocabulary below is a COPY of `fanfeed/tools/samples/constants.py`. The live service must not
import the tools (a test enforces that), so the copy is deliberate; a test compares the two so
they cannot drift apart unnoticed.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from fanfeed.domain.enums import Source

# What a sample is, and the state of the match when it was saved (docs/06).
WHATS: Final[tuple[str, ...]] = ("fixtures", "live_list", "match_detail", "ratings", "lineups")
STATES: Final[tuple[str, ...]] = (
    "na",
    "not_started",
    "live",
    "half_time",
    "finished",
    "postponed",
    "lineup_unpublished",
    "correction",
)
UNLABELED: Final = "unlabeled"
POLL_STATE: Final = "poll"
ALL_WHATS: Final[tuple[str, ...]] = (*WHATS, UNLABELED)
ALL_STATES: Final[tuple[str, ...]] = (*STATES, POLL_STATE, UNLABELED)
EXTENSIONS: Final[tuple[str, ...]] = ("json", "html", "txt")
TIMESTAMP_FORMAT: Final = "%Y%m%d-%H%M%S"

# The content type that goes with each file extension (the type is not stored in the file).
CONTENT_TYPES: Final[dict[str, str]] = {
    "json": "application/json",
    "html": "text/html",
    "txt": "text/plain",
}

HANDMADE_PREFIX: Final = "HANDMADE_"
IGNORED_PREFIXES: Final[tuple[str, ...]] = (HANDMADE_PREFIX, "_")

_SAMPLE_NAME_RE = re.compile(
    r"^(?P<what>" + "|".join(ALL_WHATS) + r")"
    r"_(?P<state>" + "|".join(sorted(ALL_STATES, key=len, reverse=True)) + r")"
    r"_(?P<stamp>\d{8}-\d{6})"
    r"(?:-(?P<n>\d{1,3}))?"
    r"\.(?P<ext>" + "|".join(EXTENSIONS) + r")$",
    re.ASCII,
)


@dataclass(frozen=True, slots=True)
class ParsedSampleName:
    """The parts of a sample file name. `taken_at` is UTC."""

    what: str
    state: str
    taken_at: datetime
    sequence: int  # 1 for a name without `-N`, otherwise N
    extension: str


@dataclass(frozen=True, slots=True)
class SampleFile:
    """One saved sample: where it is and what its name says. The file itself is not opened."""

    source: Source
    path: Path
    what: str
    state: str
    taken_at: datetime
    sequence: int
    extension: str

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def content_type(self) -> str:
        return CONTENT_TYPES[self.extension]

    @property
    def is_polling(self) -> bool:
        return self.state == POLL_STATE


def is_ignored_name(name: str) -> bool:
    """True for a made-up (`HANDMADE_`) file or a file whose name starts with an underscore."""
    return name.startswith(IGNORED_PREFIXES)


def parse_sample_name(name: str) -> ParsedSampleName | None:
    """Split a sample file name into its parts, or None when it breaks the naming rule.

    A name that is ignored (`HANDMADE_...`, `_...`) is never a sample, so it gives None too.
    """
    if is_ignored_name(name):
        return None
    match = _SAMPLE_NAME_RE.match(name)
    if match is None:
        return None
    try:
        taken_at = datetime.strptime(match.group("stamp"), TIMESTAMP_FORMAT).replace(tzinfo=UTC)
    except ValueError:  # for example month 13 or second 61
        return None
    n = match.group("n")
    return ParsedSampleName(
        what=match.group("what"),
        state=match.group("state"),
        taken_at=taken_at,
        sequence=int(n) if n else 1,
        extension=match.group("ext"),
    )


def sample_sort_key(sample: SampleFile) -> tuple[datetime, int, str]:
    """Time order: the time in the name, then `-N`, then the file name (so the order is total)."""
    return (sample.taken_at, sample.sequence, sample.name)


def list_samples(
    fixtures_dir: Path,
    source: Source,
    *,
    what: str | None = None,
    state: str | None = None,
    include_polling: bool = False,
) -> tuple[SampleFile, ...]:
    """The real samples of `source`, oldest first (time order, see `sample_sort_key`).

    `what` and `state` narrow the list (None means any). Polling samples are left out unless
    `include_polling` is True or `state` is `"poll"`. A missing or empty source folder gives an
    empty tuple; a `fixtures_dir` that is not a folder raises `FileNotFoundError` (that is a
    wrong path, not a source without samples). A value of `what` or `state` that is not in the
    vocabulary raises `ValueError`, so a typo cannot silently match nothing.
    """
    if what is not None and what not in ALL_WHATS:
        raise ValueError(f"unknown sample kind: {what!r}")
    if state is not None and state not in ALL_STATES:
        raise ValueError(f"unknown sample state: {state!r}")
    if not fixtures_dir.is_dir():
        raise FileNotFoundError(f"the fixtures folder does not exist: {fixtures_dir}")
    folder = fixtures_dir / source.value
    if not folder.is_dir():
        return ()
    with_polling = include_polling or state == POLL_STATE
    found: list[SampleFile] = []
    for entry in folder.iterdir():
        if not entry.is_file():  # a sub-folder (for example tool_tests) is never entered
            continue
        parsed = parse_sample_name(entry.name)
        if parsed is None:
            continue
        if parsed.state == POLL_STATE and not with_polling:
            continue
        if what is not None and parsed.what != what:
            continue
        if state is not None and parsed.state != state:
            continue
        found.append(
            SampleFile(
                source=source,
                path=entry,
                what=parsed.what,
                state=parsed.state,
                taken_at=parsed.taken_at,
                sequence=parsed.sequence,
                extension=parsed.extension,
            )
        )
    return tuple(sorted(found, key=sample_sort_key))


def latest_sample(
    fixtures_dir: Path,
    source: Source,
    *,
    what: str | None = None,
    state: str | None = None,
    include_polling: bool = False,
) -> SampleFile | None:
    """The newest sample that `list_samples` would list, or None when there is none."""
    samples = list_samples(
        fixtures_dir, source, what=what, state=state, include_polling=include_polling
    )
    return samples[-1] if samples else None
