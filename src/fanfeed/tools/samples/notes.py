"""`_notes.md`: skeleton, appended entries, parsing and the secret scan.

The tool only ever creates the file or appends to it. Text already in it is never edited.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from fanfeed.tools.samples.constants import POLL_ITEM_TEXT, UNLABELED, checklist_for
from fanfeed.tools.samples.headers import Header

NOTES_NAME = "_notes.md"
TODO_MARK = "TODO"

BODY_NOTE = (
    "A HAR may already have decoded the body (for example gzip or the text encoding), so a "
    "sample saved from a HAR is not guaranteed to be byte-for-byte what came over the wire. "
    'DevTools "Copy response" is the byte-exact fallback.'
)

# Text that looks like a cookie, a login header or a token. `check` reports only the line
# number and the kind, never the text itself.
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "cookie or authorization header text",
        re.compile(
            r"\b(?:cookie|set-cookie|authorization|proxy-authorization)\s*[:=]\s*\S+",
            re.IGNORECASE,
        ),
    ),
    ("bearer token", re.compile(r"\bbearer\s+[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE)),
    (
        "token, key or session value",
        re.compile(
            r"\b(?:access_token|id_token|refresh_token|token|sessionid|session_id|sid|"
            r"api[_-]?key|apikey|secret|password|passwd)\b\s*[=:]\s*[A-Za-z0-9._~+/=-]{8,}",
            re.IGNORECASE,
        ),
    ),
    (
        "JWT-like string",
        re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    ),
)


@dataclass(frozen=True)
class SampleRecord:
    file_name: str
    url: str  # already masked by the caller
    method: str
    status: int
    content_type: str
    headers_kept: list[Header]  # already masked by the caller
    removed_names: list[str]
    removed_count: int
    captured_utc: str
    what: str
    state: str
    har_name: str
    har_index: int


def skeleton(source: str) -> str:
    lines = [
        f"# Sample notes: {source}",
        "",
        "Made by `uv run python -m fanfeed.tools.samples save`. The files next to this one are",
        "real responses, saved exactly as received. Never edit a sample. The tool only appends",
        "to this file; the owner fills in the empty fields.",
        "",
        f"Body note: {BODY_NOTE}",
        "",
        "Terms and robots notes (read the site's terms and robots rules before launch):",
        "- ",
        "",
        "Checklist from docs/06_SAMPLE_COLLECTION_GUIDE.md. Tick by hand; `check` prints the",
        "coverage from the file names:",
    ]
    for item in checklist_for(source):
        optional = "" if item.required else " (optional)"
        lines.append(f"- [ ] {item.text}{optional}")
    lines.append(f"- [ ] {POLL_ITEM_TEXT}")
    lines.extend(["", "Samples (one entry per file, newest last):", ""])
    return "\n".join(lines) + "\n"


def entry_text(record: SampleRecord) -> str:
    labelled = record.what != UNLABELED and record.state != UNLABELED
    what = record.what if record.what != UNLABELED else f"{TODO_MARK} (not given)"
    state = record.state if record.state != UNLABELED else f"{TODO_MARK} (not given)"
    lines = [
        f"## {record.file_name}",
        f"- URL: {record.url}",
        f"- Method: {record.method}",
        f"- Status: {record.status}",
        f"- Content type: {record.content_type or 'none given'}",
        f"- Captured (UTC): {record.captured_utc}",
        f"- What: {what}",
        f"- Match state: {state}",
        f"- Found via: HAR export ({record.har_name}, entry {record.har_index})",
        f"- Request headers kept ({len(record.headers_kept)}):",
    ]
    lines.extend(f"  - {name}: {value}" for name, value in record.headers_kept)
    removed = ", ".join(record.removed_names) if record.removed_names else "none"
    lines.append(f"- Request headers removed ({record.removed_count}): {removed}")
    lines.extend(
        [
            "- Headers that were needed (owner or setup chat):",
            "- How it was found (tab, filter):",
            "- Anything strange:",
            "- Terms and robots notes:",
            f"- Body note: {BODY_NOTE}",
        ]
    )
    if not labelled:
        lines.append(
            f"- {TODO_MARK}: label this sample. Run `save` again for this entry with --what and "
            "--state, then delete the unlabeled file and this entry by hand."
        )
    return "\n".join(lines) + "\n\n"


def sections(text: str) -> dict[str, str]:
    """Entries of a notes file: file name -> the entry's text (`## name` up to the next one)."""
    found: dict[str, str] = {}
    name: str | None = None
    chunk: list[str] = []
    for line in text.splitlines():
        if line.startswith("## "):
            if name is not None:
                found[name] = "\n".join(chunk)
            name = line[3:].strip()
            chunk = []
        elif name is not None:
            chunk.append(line)
    if name is not None:
        found[name] = "\n".join(chunk)
    return found


def has_entry(notes_path: Path, file_name: str) -> bool:
    if not notes_path.exists():
        return False
    return file_name in sections(notes_path.read_text(encoding="utf-8"))


def append_entry(notes_path: Path, source: str, record: SampleRecord) -> str:
    """Append one entry. Creates the file from the skeleton if needed.

    Returns "created" (new file with the entry), "appended", or "exists" (nothing written).
    """
    if not notes_path.exists():
        with notes_path.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(skeleton(source) + entry_text(record))
        return "created"
    existing = notes_path.read_text(encoding="utf-8")
    if record.file_name in sections(existing):
        return "exists"
    prefix = "" if existing.endswith("\n\n") else ("\n" if existing.endswith("\n") else "\n\n")
    with notes_path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(prefix + entry_text(record))
    return "appended"


def scan_secrets(text: str) -> list[tuple[int, str]]:
    """(line number, kind) for text that looks like a cookie or token. Never returns the text."""
    hits: list[tuple[int, str]] = []
    for number, line in enumerate(text.splitlines(), start=1):
        for kind, pattern in _SECRET_PATTERNS:
            if pattern.search(line):
                hits.append((number, kind))
                break
    return hits
