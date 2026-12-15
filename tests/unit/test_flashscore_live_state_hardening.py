"""A10b step 1: hardening of `parse_live_states` and the A06b contract kit. Offline.

Real day feeds are only read; every change is made to a copy in memory. Every other body is
MADE UP, and it is UNVERIFIED that the site ever returns anything like it.
"""

import hashlib
import random
import time
import tracemalloc
from datetime import UTC, datetime, timedelta

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore import live_state_checks as checks
from fanfeed.sources.flashscore.live_state_parser import parse_live_states
from fanfeed.sources.parsing import Capability
from fanfeed.sources.sample_listing import list_samples
from tests.contract_kit import check_parser_contract
from tests.unit.day_feed_raw_helpers import (
    FINISHED_TAB,
    LIVE_TAB,
    SAMPLE_SHA256,
    SAMPLES,
    sample_sha256,
)

FEEDS = (LIVE_TAB, FINISHED_TAB)
NOW = datetime(2026, 12, 13, 15, 38, 24, tzinfo=UTC)
needs_samples = pytest.mark.skipif(
    not all((SAMPLES / name).is_file() for name in FEEDS),
    reason="the two real day feed samples are not in tests/fixtures/flashscore",
)
# Arsenal v Bournemouth: live in the live tab feed, finished in the other.
OUR_MATCH = "Op5wFtYI"


def _raw(body: bytes, status: int = 200, content_type: str = "text/plain") -> RawResponse:
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/day-feed",
        status=status,
        headers={"content-type": content_type},
        body=body,
        fetched_at=NOW,
        elapsed_ms=0,
    )


def _real(name: str) -> bytes:
    return (SAMPLES / name).read_bytes()


def _refused(body: bytes, content_type: str = "text/plain") -> str:
    with pytest.raises(SourceFormatError) as caught:
        parse_live_states(_raw(body, content_type=content_type))
    assert caught.value.__context__ is None
    return str(caught.value)


def _entry_of(text: str, match_id: str) -> str:
    start = text.index(f"~AA÷{match_id}¬") + 1
    return text[start : text.index("~", start)]


# --- truncation -------------------------------------------------------------------------------


@needs_samples
@pytest.mark.parametrize("name", FEEDS)
@pytest.mark.parametrize("cut", ["one", 0.10, 0.25, 0.50, 0.75, 0.90, 0.99, "last"])
def test_every_cut_of_a_real_feed_is_refused(name: str, cut: str | float) -> None:
    body = _real(name)
    sizes = {"one": 1, "last": len(body) - 1}
    size = int(len(body) * cut) if isinstance(cut, float) else sizes[cut]
    _refused(body[:size])


@needs_samples
@pytest.mark.parametrize("name", FEEDS)
def test_a_cut_between_two_records_is_refused(name: str) -> None:
    body = _real(name)
    mark = "¬~".encode()
    size = body.index(mark, len(body) // 2) + len(mark)
    assert "no end record" in _refused(body[:size])


# --- missing fields and duplicates -------------------------------------------------------------


@needs_samples
@pytest.mark.parametrize("key", ["AA", "AC", "AG", "AH"])
def test_a_missing_required_field_names_the_position(key: str) -> None:
    text = _real(LIVE_TAB).decode()
    entry = _entry_of(text, OUR_MATCH)
    fields = entry.split("¬")
    broken = "¬".join(f for f in fields if not f.startswith(f"{key}÷"))
    assert broken != entry
    message = _refused(text.replace(entry, broken).encode())
    assert "134" in message
    assert OUR_MATCH not in message
    assert "Arsenal" not in message


@needs_samples
def test_both_scores_missing_from_a_started_match_is_refused() -> None:
    text = _real(FINISHED_TAB).decode()
    entry = _entry_of(text, OUR_MATCH)
    kept = [f for f in entry.split("¬") if not f.startswith(("AG÷", "AH÷"))]
    assert "has no score" in _refused(text.replace(entry, "¬".join(kept)).encode())


@needs_samples
@pytest.mark.parametrize("key", ["ZA", "ZE", "ZC"])
def test_a_damaged_section_header_is_refused(key: str) -> None:
    text = _real(LIVE_TAB).decode()
    start = text.index("~ZA÷ENGLAND: EPL¬") + 1
    header = text[start : text.index("~", start)]
    broken = "¬".join(f for f in header.split("¬") if not f.startswith(f"{key}÷"))
    assert "section" in _refused(text.replace(header, broken).encode())


@needs_samples
def test_two_glued_records_are_refused() -> None:
    text = _real(LIVE_TAB).decode()
    entry = _entry_of(text, OUR_MATCH)
    assert "runs into" in _refused(text.replace(entry + "~", entry).encode())


@needs_samples
@pytest.mark.parametrize("name", FEEDS)
def test_a_duplicated_match_keeps_the_first_and_warns(name: str) -> None:
    text = _real(name).decode()
    entry = _entry_of(text, OUR_MATCH)
    clean = parse_live_states(_raw(text.encode()))
    result = parse_live_states(_raw(text.replace(entry, f"{entry}~{entry}").encode()))
    assert result.records == clean.records
    duplicates = [line for line in result.warnings if line.startswith("duplicate")]
    assert len(duplicates) == 1


# --- garbage and made-up answers ----------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(random.Random(1).randbytes(4096), id="random-1"),
        pytest.param(random.Random(2).randbytes(4096), id="random-2"),
        pytest.param(b"null", id="null"),
        pytest.param(b"[]", id="list"),
        pytest.param(b"[" * 5000 + b"]" * 5000, id="deep"),
        pytest.param(b"\xff\xfe\x00", id="not-utf8"),
        pytest.param(b"", id="empty"),
        pytest.param(b'{"errors":[{"message":"made up"}]}', id="error-object"),
        pytest.param(b"{}", id="empty-object"),
        pytest.param(b"<!doctype html><html>made up challenge</html>", id="html"),
        pytest.param("SA÷2¬~A1÷x¬~".encode(), id="other-sport"),
        pytest.param("SA÷1¬~A1÷x¬~".encode(), id="no-section-no-match"),
    ],
)
def test_made_up_bad_bodies_are_refused(body: bytes) -> None:
    _refused(body)


@pytest.mark.parametrize("content_type", ["application/json", "text/html", "image/png"])
def test_a_wrong_content_type_is_refused(content_type: str) -> None:
    assert "content type" in _refused("SA÷1¬~A1÷x¬~".encode(), content_type)


def test_the_accepted_content_types_are_one_configuration_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = "SA÷1¬~ZA÷X¬ZE÷a¬ZC÷b¬~A1÷x¬~".encode()
    monkeypatch.setattr(checks, "DAY_FEED_ACCEPTED_CONTENT_TYPES", ("application/octet-stream",))
    assert parse_live_states(_raw(body, content_type="Application/Octet-Stream; x=1")).records == ()
    assert "content type" in _refused(body, "text/plain")


def test_http_204_is_empty() -> None:
    assert parse_live_states(_raw(b"", status=204)).records == ()


OURS = "ZA÷MADE UP¬ZE÷SY30SsKF¬ZC÷CfoA8Dmm¬"
OTHER = "ZA÷MADE UP OTHER¬ZE÷otherZE1¬ZC÷otherZC1¬"


def _feed(*records: str) -> RawResponse:
    return _raw(("SA÷1¬~" + "~".join(records) + "~~A1÷madeup¬~").encode())


@pytest.mark.parametrize(
    "records",
    [
        pytest.param((OTHER, "AA÷other001¬AC÷1¬"), id="only-other-leagues"),
        pytest.param((OURS,), id="sections-without-matches"),
    ],
)
def test_a_made_up_day_without_our_matches_is_empty(records: tuple[str, ...]) -> None:
    result = parse_live_states(_feed(*records))
    assert result.records == ()
    assert result.warnings == ()


def _kickoff(delta: timedelta) -> str:
    return str(int((NOW + delta).timestamp()))


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        pytest.param("AC÷13¬AG÷26¬AH÷0¬", "implausible score", id="score-high"),
        pytest.param("AC÷13¬AG÷25¬AH÷0¬", None, id="score-at-bound"),
        pytest.param("AC÷1¬AG÷1¬AH÷0¬", "with a score", id="not-started-score"),
        pytest.param("AC÷1¬AE÷Made Up¬AF÷made up ¬", "same team", id="same-team"),
        pytest.param(
            f"AC÷1¬AD÷{_kickoff(-timedelta(hours=3, seconds=1))}¬",
            "long after",
            id="late",
        ),
        pytest.param(f"AC÷1¬AD÷{_kickoff(-timedelta(hours=3))}¬", None, id="late-bound"),
        pytest.param(f"AC÷1¬AD÷{_kickoff(timedelta(days=366))}¬", "year", id="far-ahead"),
        pytest.param(f"AC÷3¬AG÷0¬AH÷0¬AD÷{_kickoff(-timedelta(days=366))}¬", "year", id="far-back"),
        pytest.param("AC÷1¬AD÷soon¬", "not readable", id="bad-kickoff"),
    ],
)
def test_made_up_sanity_cases(fields: str, expected: str | None) -> None:
    result = parse_live_states(_feed(OURS, f"AA÷madeUp01¬{fields}"))
    assert len(result.records) == 1
    if expected is None:
        assert result.warnings == ()
    else:
        assert len(result.warnings) == 1
        assert expected in result.warnings[0]


# --- cost, contract kit, determinism ------------------------------------------------------------


@needs_samples
def test_size_time_and_memory() -> None:
    largest = _raw(max((_real(name) for name in FEEDS), key=len))
    tracemalloc.start()
    try:
        parse_live_states(largest)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    live = _raw(_real(LIVE_TAB))
    started = time.process_time()
    for _ in range(100):
        parse_live_states(live)
    assert time.process_time() - started < 120
    assert peak < 64 * 1024 * 1024


@needs_samples
def test_contract_kit_and_determinism() -> None:
    samples = [
        sample for sample in list_samples(SAMPLES.parent, Source.FLASHSCORE) if sample.name in FEEDS
    ]
    report = check_parser_contract(parse_live_states, Capability.LIVE_STATE, samples)
    assert report.passed
    assert report.checks == 10
    for name in FEEDS:
        assert parse_live_states(_raw(_real(name))) == parse_live_states(_raw(_real(name)))
        assert sample_sha256(name) == SAMPLE_SHA256[name]
        assert hashlib.sha256(_real(name)).hexdigest() == SAMPLE_SHA256[name]
