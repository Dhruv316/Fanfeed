"""The fixtures normalizer on the REAL Flashscore samples (A08a part 1). Offline.

The two real pages (tests/fixtures/flashscore, read only) are served by `ReplayFetcher`, parsed by
the A07c adapter, and normalized with a matcher built from the A08 team seed and the in-memory
fake lookup (no stored match, so every fixture is new). Anything marked MADE UP is invented.

HOW THE COUNTS WERE MADE, independently of the parser: `_raw_entries` reads the bytes of the page
itself. The `fixtures` feed is the text between the two backticks after
`cjs.initialFeeds['fixtures']`. Its records are split at `~`, a record is a fixture when it starts
with `AA÷`, its fields are split at `¬` and read as `KEY÷value`. `AA` is the match id and `AD`
the kickoff as Unix seconds. That reading gives 110 (Premier League) and 120 (La Liga) fixtures,
the numbers recorded in A07a and A07b.

THE HAND-CHECKED FIXTURES. The values below were read straight from the raw fields of the pages
with the reading above, not from our parser: the team names (`AE`, `AF`), the team ids (`PX`,
`PY`), the status code (`AB` = 1) and the kickoff (`AD`, Unix seconds, turned into UTC by hand).
Our team ids are the Flashscore team ids of the seed (supabase/migrations/
20261205120000_seed_teams_and_aliases.sql). A test that needs a real page skips with a reason
when the page is absent.
"""

import copy
import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.matching.alias_matcher import AliasMatcher, AliasRow
from fanfeed.matching.team_seed_reader import load_team_seed
from fanfeed.normalize.fixtures import NormalizedFixtures, normalize_fixtures
from fanfeed.pipeline.fixture_model import MatchResolution
from fanfeed.sources.flashscore.adapter import FlashscoreFixturesAdapter
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY, build_fixtures_url
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.validate.fixture_flags import FlagCode
from tests.fakes.match_lookup import InMemoryMatchLookup

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
MIGRATIONS = ROOT / "supabase" / "migrations"
PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
# The internal league ids are the slugs seeded in the first migration (checked by a test below).
LEAGUE_IDS = {PREMIER_LEAGUE_KEY: "premier-league", LA_LIGA_KEY: "la-liga"}
FEED_MARKER = "cjs.initialFeeds['fixtures']"
NOW = datetime(2026, 12, 6, 10, 0, tzinfo=UTC)
LATER = datetime(2027, 3, 9, 23, 59, tzinfo=UTC)
ZERO = timedelta(0)

# Read by hand from the raw fields of the pages (see the module text):
# source match id -> (home team id, away team id, kickoff in UTC).
HAND_CHECKED = {
    PREMIER_LEAGUE_KEY: {
        # Everton v Liverpool, AD 1795953600
        "U5EV20Ls": ("KluSTr9s", "lId4TMwf", datetime(2026, 11, 29, 12, 0, tzinfo=UTC)),
        # Brighton v Newcastle, AD 1795961100
        "6TzEpJ5D": ("2XrRecc3", "p6ahwuwJ", datetime(2026, 11, 29, 14, 5, tzinfo=UTC)),
        # Chelsea v Nottingham (the last entry of the page), AD 1801330200
        "Y7dcVAyq": ("4fGZN2oK", "UsushcZr", datetime(2027, 1, 30, 17, 30, tzinfo=UTC)),
    },
    LA_LIGA_KEY: {
        # Real Sociedad v Real Madrid, AD 1796234400
        "SYXHE5ln": ("jNvak2f3", "W8mj7MDD", datetime(2026, 12, 2, 18, 0, tzinfo=UTC)),
        # Barcelona v Atl. Madrid, AD 1796243400
        "4v9a9AC6": ("SKbpVP5K", "jaarqpLQ", datetime(2026, 12, 2, 20, 30, tzinfo=UTC)),
        # Real Sociedad v Elche (the last entry of the page), AD 1803830400
        "GWTmfgPh": ("jNvak2f3", "4jl02tPF", datetime(2027, 2, 28, 16, 0, tzinfo=UTC)),
    },
}
LEAGUES = [PREMIER_LEAGUE_KEY, LA_LIGA_KEY]


# ---- helpers --------------------------------------------------------------------------------


def _body(league_key: str) -> bytes:
    path = SAMPLES / PAGES[league_key]
    if not path.is_file():
        pytest.skip(f"real sample {path.name} is not in tests/fixtures/flashscore")
    return path.read_bytes()


def _raw_entries(body: bytes) -> list[tuple[str, int]]:
    """The independent reading: (match id, kickoff in Unix seconds) of every fixture, in order."""
    text = body.decode("utf-8")
    start = text.index("`", text.index(FEED_MARKER)) + 1
    end = text.index("`", start)
    entries: list[tuple[str, int]] = []
    for chunk in text[start:end].split("~"):
        if not chunk.startswith("AA÷"):
            continue
        fields: dict[str, str] = {}
        for part in chunk.split("¬"):
            key, separator, value = part.partition("÷")
            if separator:
                fields[key] = value
        entries.append((fields["AA"], int(fields["AD"])))
    return entries


async def _parsed(league_key: str) -> ParseResult[FixtureRecord]:
    """The A07c adapter, served by `ReplayFetcher` with the real page of this league."""
    selection = ReplaySelection(file_name=PAGES[league_key])
    routes = {build_fixtures_url(league_key): selection}
    fetcher = ReplayFetcher(SAMPLES.parent, Source.FLASHSCORE, routes=routes)
    return await FlashscoreFixturesAdapter(fetcher).fetch_fixtures(league_key)


def _matcher() -> AliasMatcher:
    """A matcher from the committed A08 seed: one Flashscore alias per team (its official name)."""
    rows: list[AliasRow] = []
    for team in load_team_seed():
        assert team.flashscore_team_id is not None
        rows.append(AliasRow(Source.FLASHSCORE, team.name, team.flashscore_team_id))
    return AliasMatcher(rows)


async def _normalized(
    league_key: str,
    parsed: ParseResult[FixtureRecord],
    lookup: InMemoryMatchLookup | None = None,
    now: datetime = NOW,
) -> NormalizedFixtures:
    return await normalize_fixtures(
        parsed,
        league_key=league_key,
        league_ids=LEAGUE_IDS,
        matcher=_matcher(),
        lookup=lookup if lookup is not None else InMemoryMatchLookup(),
        now=now,
    )


def _hashes(paths: list[Path]) -> dict[str, str]:
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(paths)}


def _guarded_files() -> list[Path]:
    samples = [path for path in SAMPLES.glob("fixtures_*") if path.is_file()]
    notes = SAMPLES / "_notes.md"
    migrations = [path for path in MIGRATIONS.iterdir() if path.is_file()]
    return samples + ([notes] if notes.is_file() else []) + migrations


# ---- the real pages -------------------------------------------------------------------------


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_real_every_fixture_is_normalized_none_is_held(league_key: str) -> None:
    body = _body(league_key)
    parsed = await _parsed(league_key)
    out = await _normalized(league_key, parsed)
    independent = _raw_entries(body)
    # The counts agree with the independent count of `AA÷` records in the feed.
    assert out.counts.received == len(independent)
    assert out.counts.received == len(parsed.records)
    assert out.counts.to_save == len(independent)
    assert out.counts.held == 0
    assert out.counts.to_save + out.counts.held == out.counts.received
    # All teams are seeded: no unknown_team, and in fact no flag of any kind on the real samples.
    assert out.held == ()
    assert [flag for flag in out.flags if flag.code is FlagCode.UNKNOWN_TEAM] == []
    assert out.flags == ()
    assert out.counts.warning_flags == 0
    assert out.counts.parser_skipped == parsed.skipped
    assert out.counts.parser_warnings == len(parsed.warnings)


def test_real_the_independent_counts_are_110_and_120() -> None:
    assert len(_raw_entries(_body(PREMIER_LEAGUE_KEY))) == 110
    assert len(_raw_entries(_body(LA_LIGA_KEY))) == 120


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_real_ids_and_kickoffs_follow_the_page_order_and_the_raw_fields(
    league_key: str,
) -> None:
    body = _body(league_key)
    out = await _normalized(league_key, await _parsed(league_key))
    raw = _raw_entries(body)
    seen = [(fixture.source_match_id, int(fixture.kickoff.timestamp())) for fixture in out.to_save]
    assert seen == raw


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_real_every_kickoff_is_utc_aware(league_key: str) -> None:
    _body(league_key)
    out = await _normalized(league_key, await _parsed(league_key))
    for fixture in out.to_save:
        assert fixture.kickoff.tzinfo is not None
        assert fixture.kickoff.utcoffset() == ZERO
        assert fixture.fetched_at.utcoffset() == ZERO


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_real_no_score_and_no_minute_is_invented(league_key: str) -> None:
    _body(league_key)
    out = await _normalized(league_key, await _parsed(league_key))
    for fixture in out.to_save:
        # Observed in the samples: only upcoming matches (raw status 1), and no score fields.
        assert fixture.status is MatchStatus.NOT_STARTED
        assert fixture.home_score is None
        assert fixture.away_score is None
        assert not hasattr(fixture, "minute")
        assert fixture.league_id == LEAGUE_IDS[league_key]
        assert fixture.resolution is MatchResolution.NEW
        assert fixture.match_id is None
        assert fixture.kickoff_changed is False


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_real_three_fixtures_checked_by_hand_in_full(league_key: str) -> None:
    _body(league_key)
    out = await _normalized(league_key, await _parsed(league_key))
    by_id = {fixture.source_match_id: fixture for fixture in out.to_save}
    expected = HAND_CHECKED[league_key]
    assert len(expected) == 3
    for source_id, (home_id, away_id, kickoff) in expected.items():
        fixture = by_id[source_id]
        assert fixture.source is Source.FLASHSCORE
        assert fixture.league_id == LEAGUE_IDS[league_key]
        assert fixture.home_team_id == home_id
        assert fixture.away_team_id == away_id
        assert fixture.kickoff == kickoff
        assert fixture.status is MatchStatus.NOT_STARTED
        assert fixture.home_score is None
        assert fixture.away_score is None


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_real_running_twice_gives_identical_results(league_key: str) -> None:
    _body(league_key)
    parsed = await _parsed(league_key)
    assert await _normalized(league_key, parsed) == await _normalized(league_key, parsed)


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_real_the_input_parse_result_is_not_changed(league_key: str) -> None:
    _body(league_key)
    parsed = await _parsed(league_key)
    before = copy.deepcopy(parsed)
    await _normalized(league_key, parsed)
    assert parsed == before
    assert parsed.records == before.records


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_real_only_normalized_at_depends_on_now(league_key: str) -> None:
    _body(league_key)
    parsed = await _parsed(league_key)
    early = await _normalized(league_key, parsed, now=NOW)
    late = await _normalized(league_key, parsed, now=LATER)
    assert early.normalized_at == NOW
    assert late.normalized_at == LATER
    assert (early.to_save, early.held, early.flags, early.counts) == (
        late.to_save,
        late.held,
        late.flags,
        late.counts,
    )


@pytest.mark.parametrize("league_key", LEAGUES)
async def test_real_a_wrong_league_asked_for_holds_every_fixture(league_key: str) -> None:
    # The record carries the league it was parsed for. Asking the normalizer for the OTHER league
    # must hold everything with league_mismatch (the real fixtures with a made-up request).
    _body(league_key)
    parsed = await _parsed(league_key)
    other = LA_LIGA_KEY if league_key == PREMIER_LEAGUE_KEY else PREMIER_LEAGUE_KEY
    out = await _normalized(other, parsed)
    assert out.to_save == ()
    assert out.counts.held == len(parsed.records)
    assert {flag.code for flag in out.flags} == {FlagCode.LEAGUE_MISMATCH}


async def test_real_fixtures_with_a_made_up_mapping_show_a_changed_kickoff() -> None:
    # MADE UP mapping on a REAL fixture: the stored kickoff is one day earlier than the page's.
    body = _body(PREMIER_LEAGUE_KEY)
    parsed = await _parsed(PREMIER_LEAGUE_KEY)
    first_id, first_epoch = _raw_entries(body)[0]
    stored = datetime.fromtimestamp(first_epoch, UTC) - timedelta(days=1)
    lookup = InMemoryMatchLookup()
    lookup.add_mapping(Source.FLASHSCORE, first_id, "made-up-match-id", stored)
    out = await _normalized(PREMIER_LEAGUE_KEY, parsed, lookup)
    first = out.to_save[0]
    assert first.resolution is MatchResolution.MAPPED
    assert first.match_id == "made-up-match-id"
    assert first.kickoff_changed is True
    assert [flag.code for flag in out.flags] == [FlagCode.KICKOFF_CHANGED]
    assert out.counts.mapped == 1
    assert out.counts.new == len(parsed.records) - 1


def test_real_the_league_ids_are_the_ones_the_first_migration_seeds() -> None:
    path = MIGRATIONS / "20261128120000_create_core_tables.sql"
    text = path.read_text(encoding="utf-8")
    assert "('premier-league', 'Premier League')" in text
    assert "('la-liga', 'La Liga')" in text


async def test_real_the_samples_and_the_migrations_are_unchanged_by_the_normalizer() -> None:
    files = _guarded_files()
    before = _hashes(files)
    for league_key in LEAGUES:
        _body(league_key)
        await _normalized(league_key, await _parsed(league_key))
    assert _hashes(_guarded_files()) == before
