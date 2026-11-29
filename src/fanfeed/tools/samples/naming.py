"""File naming for samples: `<what>_<state>_<YYYYMMDD-HHMMSS>[-<n>].<json|html|txt>`."""

import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from fanfeed.tools.samples.constants import (
    MAX_PATH_LENGTH,
    SAMPLE_NAME_RE,
    TIMESTAMP_FORMAT,
)

# The MIME types that may be saved as a sample, and the file extension each one gets.
# The extension follows the MIME type the server declared. It is never guessed from the body.
_TEXT_LIKE = re.compile(r"^(text/.+|application/(.+\+)?xml|application/x-ndjson)$")


@dataclass(frozen=True)
class ParsedName:
    what: str
    state: str
    stamp: str
    discriminator: int | None
    extension: str


def extension_for(mime: str) -> str | None:
    """`json`, `html` or `txt` for a text-like MIME type; None for anything else (images...)."""
    lowered = mime.split(";", 1)[0].strip().lower()
    if lowered == "" or lowered == "application/octet-stream":
        return None
    if "json" in lowered:
        return "json"
    if lowered in {"text/html", "application/xhtml+xml"}:
        return "html"
    if _TEXT_LIKE.match(lowered) or lowered == "application/javascript":
        return "txt"
    return None


def base_name(what: str, state: str, moment: datetime) -> str:
    """The name without extension. The time is the HAR entry's own start time, in UTC."""
    return f"{what}_{state}_{moment.astimezone(UTC).strftime(TIMESTAMP_FORMAT)}"


def candidate_names(base: str, extension: str, limit: int = 99) -> list[str]:
    """`base.ext`, then `base-2.ext`, `base-3.ext`... for different bodies in the same second."""
    names = [f"{base}.{extension}"]
    names.extend(f"{base}-{n}.{extension}" for n in range(2, limit + 1))
    return names


def parse_sample_name(name: str) -> ParsedName | None:
    """Split a sample file name into its parts, or None when it breaks the naming rule."""
    match = SAMPLE_NAME_RE.match(name)
    if match is None:
        return None
    try:
        datetime.strptime(match.group("stamp"), TIMESTAMP_FORMAT)
    except ValueError:
        return None
    n = match.group("n")
    return ParsedName(
        what=match.group("what"),
        state=match.group("state"),
        stamp=match.group("stamp"),
        discriminator=int(n) if n else None,
        extension=match.group("ext"),
    )


def path_too_long(path: Path) -> bool:
    """True when the absolute path would be near the Windows limit (260)."""
    return len(os.path.abspath(path)) > MAX_PATH_LENGTH
