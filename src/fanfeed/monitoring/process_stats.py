"""Resident memory and CPU time of the current process, from the standard library only.

Every reading can be unavailable on some platforms. An unavailable reading is `None`, and
nothing in this module raises.
"""

import mmap
import time
from dataclasses import dataclass
from pathlib import Path

_STATM_PATH = Path("/proc/self/statm")
_BYTES_PER_MB = 1024 * 1024


@dataclass(frozen=True)
class ProcessStats:
    """Readings for this process. `None` means the platform could not provide the number."""

    rss_mb: float | None
    cpu_seconds: float | None


def read_rss_mb(statm_path: Path = _STATM_PATH) -> float | None:
    """Current resident memory in MB (1 MB = 1,048,576 bytes), or None if unavailable.

    Reads Linux `/proc/self/statm`, whose second field is the resident set size in pages. On
    systems without it (Windows, macOS) the answer is None rather than a guess.
    """
    try:
        resident_pages = int(statm_path.read_text(encoding="ascii").split()[1])
    except (OSError, ValueError, IndexError):
        return None
    return round(resident_pages * mmap.PAGESIZE / _BYTES_PER_MB, 1)


def read_cpu_seconds() -> float | None:
    """CPU time (user plus system, all threads) used by this process so far, or None."""
    try:
        return round(time.process_time(), 2)
    except (OSError, ValueError):
        return None


def read_process_stats() -> ProcessStats:
    """Take both readings. Never raises."""
    return ProcessStats(rss_mb=read_rss_mb(), cpu_seconds=read_cpu_seconds())
