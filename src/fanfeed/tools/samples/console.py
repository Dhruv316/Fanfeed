"""Console and file helpers for the tools (plain output, UTF-8 files)."""

import sys
from pathlib import Path


def make_console_safe() -> None:
    """Make printing never crash on characters the console encoding cannot show.

    A Windows console that is redirected to a file or a pipe uses the locale encoding (often
    cp1252), which cannot encode every team or player name. `errors="replace"` prints `?`
    instead of raising. The encoding itself is not changed.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(errors="replace")
        except (ValueError, OSError):
            continue


def write_text_file(path: Path, text: str) -> None:
    """Write UTF-8 text with LF line endings, whatever the platform (never the locale)."""
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
