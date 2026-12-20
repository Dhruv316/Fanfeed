"""A10a step 3: kickoff cross-check, invariants, coverage, agreement and cost. Offline.

Everything here reads the REAL samples (read only) and skips, with a reason, when they are
absent. No minute is built (no rule is established), so no minute bound is used.
"""

import socket
import time
import tracemalloc
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import cache
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.config import (
    FLASHSCORE_FIXTURES_CONFIG,
    LA_LIGA_KEY,
    PREMIER_LEAGUE_KEY,
    FlashscoreLeague,
)
from fanfeed.sources.flashscore.day_feed_reader import RawDayFeedMatch, read_raw_day_feed
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.flashscore.live_kickoff import day_feed_kickoff_to_utc
from fanfeed.sources.flashscore.live_state_parser import (
    FlashscoreLiveStateError,
    parse_live_states,
)
from fanfeed.sources.flashscore.live_status_mapping import (
    LIVE_STATUS_TABLE,
    SEEN_BUT_UNMAPPED_LIVE_CODES,
)
from fanfeed.sources.records import LiveStateRecord
from tests.unit.day_feed_raw_helpers import (
    FINISHED_TAB,
    LIVE_TAB,
    SAMPLES,
    every_value,
    sample_sha256,
)

FEEDS = (LIVE_TAB, FINISHED_TAB)
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}

# Every file of the sample folder is in exactly one of these: read, or not read with a reason.
READ_BY_LIVE_PARSER = frozenset(FEEDS)
NOT_READ = {
    ".gitkeep": "empty placeholder",
    "_notes.md": "notes",
    "fixtures_finished_20261213-205659.html": "web page of a day feed capture, not a feed",
    "fixtures_na_20261129-091451.html": "league page (A07 parser)",
    "fixtures_na_20261129-091452.json": "league page paging data",
    "fixtures_na_20261130-202219.html": "league page (A07 parser)",
    "fixtures_na_20261130-202221.json": "league page paging data",
    "lineups_finished_20261207-105333.json": "lineups",
    "lineups_lineup_unpublished_20261219-151849.html": "lineup not published yet",
    "lineups_lineup_unpublished_20261219-151851.json": "lineup not published yet",
    "lineups_lineup_unpublished_20261219-151852.json": "lineup not published yet",
    "lineups_not_started_20261220-153541.html": "lineups, official, before kickoff",
    "lineups_not_started_20261220-153544.json": "lineups, official, before kickoff",
    "live_list_live_20261213-153822.html": "web page of the live tab, not a feed",
    "match_detail_finished_20261207-105303.html": "match detail page",
    "match_detail_live_20261213-153229.html": "match detail page",
    **{
        f"match_detail_finished_20261207-{stem}.json": "match detail data"
        for stem in (
            "105305",
            "105306",
            "105306-2",
            "105306-3",
            "105333",
            "105335",
            "105335-2",
            "105337",
            "105337-2",
            "105339",
        )
    },
    **{
        f"match_detail_live_20261129-{stem}.json": "match detail data"
        for stem in (
            "164504",
            "164505",
            "164505-2",
            "164505-3",
            "164508",
            "164509",
            "164509-2",
        )
    },
    **{
        f"match_detail_live_{stem}.txt": "match detail, commentary or polling data"
        for stem in (
            "20261129-164515",
            "20261129-164521",
            "20261129-164557",
            "20261213-153220",
            "20261213-153224",
            "20261213-153230",
            "20261213-153231",
            "20261213-153323",
            "20261213-153323-2",
            "20261213-153409",
        )
    },
}

pytestmark = pytest.mark.skipif(
    not all((SAMPLES / name).is_file() for name in (*FEEDS, *PAGES.values())),
    reason="the real day feed and league page samples are not in tests/fixtures/flashscore",
)


def _raw(name: str) -> RawResponse:
    return RawResponse(
        source=Source.FLASHSCORE,
        url="https://made-up.invalid/sample",
        status=200,
        headers={},
        body=(SAMPLES / name).read_bytes(),
        fetched_at=datetime(2026, 12, 13, 21, 0, tzinfo=UTC),
        elapsed_ms=0,
    )


@cache
def _matches(name: str) -> dict[str, RawDayFeedMatch]:
    return {match.aa: match for match in read_raw_day_feed(_raw(name)).matches}


@pytest.mark.parametrize("name", FEEDS)
@pytest.mark.parametrize(("league", "count"), [(PREMIER_LEAGUE_KEY, 5), (LA_LIGA_KEY, 4)])
def test_day_feed_kickoff_equals_the_fixtures_record(name: str, league: str, count: int) -> None:
    fixtures = parse_fixtures(_raw(PAGES[league]), league).records
    feed = _matches(name)
    live_ids = {r.match_id for r in parse_live_states(_raw(name), [league]).records}
    both = [record for record in fixtures if record.match_id in live_ids]
    assert len(both) == count
    assert {record.match_id for record in both} == live_ids
    for record in both:
        entry = feed[record.match_id]
        assert day_feed_kickoff_to_utc(entry.ad, entry.position) == record.kickoff


def test_every_status_value_is_in_the_table_or_listed_as_unmapped() -> None:
    seen = {value for name in FEEDS for value in every_value(name, "AC")}
    assert seen <= {row.code for row in LIVE_STATUS_TABLE} | set(SEEN_BUT_UNMAPPED_LIVE_CODES)


def test_states_no_sample_shows() -> None:
    seen = {value for name in FEEDS for value in every_value(name, "AC")}
    # Penalties running, cancelled, interrupted: in no sample, in any league.
    assert not seen & {"7", "5", "36"}
    # Half time, extra time, postponed, abandoned: only outside our two leagues.
    ours = {record.raw_status for name in FEEDS for record in parse_live_states(_raw(name)).records}
    assert ours == {"1", "3", "12", "13"}


def _check_invariants(records: tuple[LiveStateRecord, ...]) -> None:
    for record in records:
        assert LiveStateRecord.model_validate(record.model_dump()) == record
        assert record.fetched_at.utcoffset() == timedelta(0)
        assert isinstance(record.status, MatchStatus)
        assert record.match_id
        # No minute rule exists, so no record has one (finished, live or not started).
        assert record.minute is None
        assert record.added_time is None
        scores = (record.home_score, record.away_score)
        if record.status is MatchStatus.NOT_STARTED:
            assert scores == (None, None)
        if record.status in (MatchStatus.LIVE, MatchStatus.HALF_TIME, MatchStatus.FINISHED):
            assert None not in scores
        assert all(score is None or score >= 0 for score in scores)
    ids = [record.match_id for record in records]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize(("name", "raising"), [(LIVE_TAB, 1), (FINISHED_TAB, 0)])
def test_invariants_over_every_section_of_a_feed(name: str, raising: int) -> None:
    """Our leagues, then each other section through a test-only configuration."""
    _check_invariants(parse_live_states(_raw(name)).records)
    sections = {(m.tournament.ze, m.tournament.zc) for m in _matches(name).values() if m.tournament}
    total = 0
    refused: list[str] = []
    for index, (ze, zc) in enumerate(sorted(sections, key=str)):
        assert ze is not None
        assert zc is not None
        key = f"test-{index}"
        league = FlashscoreLeague(key, "test", "test", ze, zc)
        config = replace(FLASHSCORE_FIXTURES_CONFIG, leagues=(league,))
        try:
            records = parse_live_states(_raw(name), [key], config).records
        except FlashscoreLiveStateError as error:
            assert error.step == "status"
            refused.append(key)
            continue
        _check_invariants(records)
        total += len(records)
    # Only the section holding the unmapped Break Time entry (live tab) is refused.
    assert len(refused) == raising
    assert total > 900


def test_every_sample_file_is_listed_as_read_or_not_read() -> None:
    on_disk = {path.name for path in SAMPLES.iterdir() if path.is_file()}
    assert not READ_BY_LIVE_PARSER & set(NOT_READ)
    assert on_disk == READ_BY_LIVE_PARSER | set(NOT_READ)


def test_the_two_feeds_agree_up_to_what_time_explains() -> None:
    early, late = _matches(LIVE_TAB), _matches(FINISHED_TAB)
    assert set(early) == set(late)
    assert len(early) == 953
    lower: set[str] = set()
    for match_id, before in early.items():
        after = late[match_id]
        assert before.ad == after.ad
        if before.ab == "3":
            assert after.ac == before.ac
        if before.ab == "2":
            assert after.ab in ("2", "3")
        if before.ag is None or before.ah is None:
            continue
        assert after.ag is not None
        assert after.ah is not None
        if int(after.ag) < int(before.ag) or int(after.ah) < int(before.ah):
            lower.add(match_id)
    # Real score corrections between the captures (neither in our leagues).
    assert lower == {"xGahHGCc", "OIvFqSEr"}
    ours = {r.match_id for r in parse_live_states(_raw(LIVE_TAB)).records}
    assert not ours & lower
    assert Counter(early[i].ac for i in ours).total() == 9


def test_parsing_both_feeds_is_cheap_offline_repeatable_and_read_only() -> None:
    raws = [_raw(name) for name in FEEDS]
    hashes = [sample_sha256(name) for name in FEEDS]
    with patch.object(socket, "socket", side_effect=AssertionError("network reached")):
        started = time.perf_counter()
        first = [parse_live_states(raw) for raw in raws]
        seconds = time.perf_counter() - started
        tracemalloc.start()
        try:
            second = [parse_live_states(raw) for raw in raws]
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
    assert first == second
    assert seconds < 10
    assert peak < 64 * 1024 * 1024
    assert [sample_sha256(name) for name in FEEDS] == hashes
