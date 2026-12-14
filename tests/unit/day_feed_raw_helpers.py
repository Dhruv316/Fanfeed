"""Plain-text helpers for the A10a tests: read the REAL day feed samples WITHOUT the A10 reader.

The expected values in the tests are checked against these helpers, which use only `str.split`
and `re`, so a test does not rely on the reader or on the code it checks. Read only: nothing is
written under tests/fixtures.
"""

import hashlib
import re
from pathlib import Path

SAMPLES = Path(__file__).resolve().parents[1] / "fixtures" / "flashscore"
LIVE_TAB = "live_list_live_20261213-153824.txt"
FINISHED_TAB = "fixtures_finished_20261213-205701.txt"
# Both from the BUILD_LOG list of A10 step 2 and step 3 (taken before this build).
SAMPLE_SHA256 = {
    LIVE_TAB: "9dd77c704ab913eaa224402cbebec1163631c9a6141b38f12121d35fee916140",
    FINISHED_TAB: "ae964a0f32b593d2e155a20b7f9371363bf2af2124822ace6dba88ce0d7dbfb7",
}
MATCH_RECORD_START = "AA÷"


def sample_text(name: str) -> str:
    return (SAMPLES / name).read_text(encoding="utf-8")


def sample_sha256(name: str) -> str:
    return hashlib.sha256((SAMPLES / name).read_bytes()).hexdigest()


def match_records(name: str) -> list[dict[str, str]]:
    """Every match record of the feed as {key: first value}, in source order."""
    records: list[dict[str, str]] = []
    for piece in sample_text(name).split("~"):
        if not piece.startswith(MATCH_RECORD_START):
            continue
        fields: dict[str, str] = {}
        for field in piece.split("¬"):
            key, separator, value = field.partition("÷")
            if separator:
                fields.setdefault(key, value)
        records.append(fields)
    return records


def record_of(name: str, match_id: str) -> dict[str, str]:
    found = [fields for fields in match_records(name) if fields["AA"] == match_id]
    assert len(found) == 1, f"expected one record for {match_id} in {name}"
    return found[0]


def every_value(name: str, key: str) -> list[str]:
    """Every value of `key` found by a regular expression over the raw text (one per field)."""
    return re.findall(rf"¬{key}÷([^¬~]*)", sample_text(name))
