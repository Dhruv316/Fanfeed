"""The team alias matcher (A08 part 2.2). Offline, no network, no database.

Two kinds of data are used and each is marked:
- MADE UP alias rows (the first part). They are invented, prove nothing about the sites and only
  check what `AliasMatcher` does with them.
- The REAL Flashscore pages (tests/fixtures/flashscore, read only), served by `ReplayFetcher`,
  parsed by `parse_fixtures` and listed by `distinct_teams` (A08 part 1). The alias rows are built
  from the real team names, each with a MADE UP team id (the seed data does not exist yet). A test
  that needs the real pages skips with a reason when a page is absent. Variants of the real names
  are made in the tests by transformation.
"""

import asyncio
import hashlib
import pickle
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterator, MutableMapping
from dataclasses import FrozenInstanceError, dataclass
from pathlib import Path
from typing import cast

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import FanFeedError
from fanfeed.matching.alias_matcher import (
    AliasMatcher,
    AliasRow,
    SourceCounts,
    TeamMatch,
    UnknownTeam,
)
from fanfeed.matching.distinct_teams import DistinctTeam, distinct_teams
from fanfeed.matching.errors import AliasTableError, AmbiguousAliasError, EmptyAliasKeyError
from fanfeed.matching.name_key import name_key
from fanfeed.sources.fetch.models import FetchRequest
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY, build_fixtures_url
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"

PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
# SHA-256 of the real pages, as recorded in docs/BUILD_LOG.md and unchanged since.
SAMPLE_SHA256 = {
    PAGES[PREMIER_LEAGUE_KEY]: "4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076",
    PAGES[LA_LIGA_KEY]: "a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74",
}
# The two JSON samples next to the pages (tournament-season lists). They hold the second spelling
# of two teams (A08-1 study): `Manchester United` and `Newcastle Utd`.
JSON_SAMPLES = ("fixtures_na_20261129-091452.json", "fixtures_na_20261130-202221.json")
JSON_SPELLINGS = ("Manchester United", "Newcastle Utd")

# How the number of fixtures was counted, independently of the parser and of the reader: the
# `fixtures` feed is the text between the two backticks after `cjs.initialFeeds['fixtures']`; it is
# split at `~`; every record that starts with `AA÷` is one fixture. `_raw_fixture_count` repeats
# this at run time. The numbers were read from the real pages: 110 fixtures in the EPL page and
# 120 in the La Liga page (the same numbers as in the A08-1 tests). Each fixture has two sides.
EXPECTED_FIXTURES = {PREMIER_LEAGUE_KEY: 110, LA_LIGA_KEY: 120}
SIDES_PER_FIXTURE = 2
FEED_MARKER = b"cjs.initialFeeds['fixtures']"

# MADE UP: the values of the invented rows and names below.
ALPHA_ID = "made-up-team-alpha"
BETA_ID = "made-up-team-beta"
GAMMA_ID = "made-up-team-gamma"


# ---- made-up helpers ----------------------------------------------------------------------------


def _row(source: Source, alias: str, team_id: str) -> AliasRow:
    """MADE UP alias row."""
    return AliasRow(source=source, alias=alias, team_id=team_id)


def _made_up_matcher() -> AliasMatcher:
    """MADE UP matcher: three Flashscore teams and one Rubiscore alias."""
    return AliasMatcher(
        [
            _row(Source.FLASHSCORE, "Alpha FC", ALPHA_ID),
            _row(Source.FLASHSCORE, "Beta United", BETA_ID),
            _row(Source.FLASHSCORE, "Atlético Gamma", GAMMA_ID),
            _row(Source.RUBISCORE, "Delta Town", ALPHA_ID),
        ]
    )


def _assign(target: object, name: str, value: object) -> None:
    """Set an attribute by a name held in a variable (a test of what must be refused)."""
    setattr(target, name, value)


def _remove(target: object, name: str) -> None:
    delattr(target, name)


# ---- matching, on MADE UP rows ------------------------------------------------------------------


def test_made_up_a_name_matches_by_exact_text() -> None:
    result = _made_up_matcher().match(Source.FLASHSCORE, "Alpha FC")
    assert result == TeamMatch(Source.FLASHSCORE, ALPHA_ID, "alpha fc")


def test_made_up_a_match_carries_the_team_id_and_the_key_used() -> None:
    result = _made_up_matcher().match(Source.FLASHSCORE, "  BETA   united. ")
    assert isinstance(result, TeamMatch)
    assert result.team_id == BETA_ID
    assert result.key == name_key("Beta United")
    assert result.source is Source.FLASHSCORE


@pytest.mark.parametrize(
    "raw_name",
    [
        "ALPHA FC",  # upper case
        "alpha fc",  # lower case
        "Alpha   FC",  # extra spaces
        "  Alpha FC  ",  # outer spaces
        "Alpha\u00a0FC",  # no-break space
        "Alpha-FC",  # other punctuation
        "Alpha. FC.",  # more punctuation
        "Álpha FC",  # an accent added
    ],
)
def test_made_up_a_variant_of_a_name_matches_the_same_team(raw_name: str) -> None:
    result = _made_up_matcher().match(Source.FLASHSCORE, raw_name)
    assert result == TeamMatch(Source.FLASHSCORE, ALPHA_ID, "alpha fc")


@pytest.mark.parametrize("raw_name", ["Atletico Gamma", "ATLETICO  GAMMA", "Atlético Gamma"])
def test_made_up_accents_are_removed_on_both_sides(raw_name: str) -> None:
    # The alias row holds an accent, the raw names do not (or do): one key for all of them.
    result = _made_up_matcher().match(Source.FLASHSCORE, raw_name)
    assert isinstance(result, TeamMatch)
    assert result.team_id == GAMMA_ID


def test_made_up_an_unknown_name_gives_the_unknown_result_with_the_name_exactly_as_given() -> None:
    raw_name = "  Zeta   Rovers. "
    result = _made_up_matcher().match(Source.FLASHSCORE, raw_name)
    assert result == UnknownTeam(Source.FLASHSCORE, raw_name)
    assert isinstance(result, UnknownTeam)
    assert result.raw_name is raw_name
    assert result.source is Source.FLASHSCORE


@pytest.mark.parametrize("raw_name", ["", " ", "   ", "\t\n", "\u00a0", "...", " - / ", "&"])
def test_made_up_an_empty_or_blank_name_is_unknown_and_raises_nothing(raw_name: str) -> None:
    result = _made_up_matcher().match(Source.FLASHSCORE, raw_name)
    assert result == UnknownTeam(Source.FLASHSCORE, raw_name)


def test_made_up_matching_is_per_source_and_nothing_leaks() -> None:
    matcher = _made_up_matcher()
    # `Delta Town` is an alias of Rubiscore only.
    assert matcher.match(Source.RUBISCORE, "Delta Town") == TeamMatch(
        Source.RUBISCORE, ALPHA_ID, "delta town"
    )
    assert matcher.match(Source.FLASHSCORE, "Delta Town") == UnknownTeam(
        Source.FLASHSCORE, "Delta Town"
    )
    # `Alpha FC` is an alias of Flashscore only.
    assert matcher.match(Source.RUBISCORE, "Alpha FC") == UnknownTeam(Source.RUBISCORE, "Alpha FC")
    assert matcher.match(Source.SCORES365, "Alpha FC") == UnknownTeam(Source.SCORES365, "Alpha FC")
    assert matcher.match(Source.SCORES365, "Delta Town") == UnknownTeam(
        Source.SCORES365, "Delta Town"
    )


def test_made_up_the_same_key_may_point_to_different_teams_in_different_sources() -> None:
    matcher = AliasMatcher(
        [
            _row(Source.FLASHSCORE, "Alpha FC", ALPHA_ID),
            _row(Source.RUBISCORE, "ALPHA fc", BETA_ID),
        ]
    )
    assert matcher.match(Source.FLASHSCORE, "Alpha FC") == TeamMatch(
        Source.FLASHSCORE, ALPHA_ID, "alpha fc"
    )
    assert matcher.match(Source.RUBISCORE, "Alpha FC") == TeamMatch(
        Source.RUBISCORE, BETA_ID, "alpha fc"
    )


@pytest.mark.parametrize(
    "raw_name",
    [
        "Alpha",  # a part of the name
        "Alpha Football Club",  # a longer spelling
        "FC Alpha",  # words in another order
        "The Alpha FC",  # an extra word
        "Alpha F.C.",  # an abbreviation: `f c` is not `fc`
        "Alfa FC",  # a near spelling
        "Alpha FC 2",  # an extra digit
    ],
)
def test_made_up_there_is_no_fuzzy_matching_of_any_kind(raw_name: str) -> None:
    assert _made_up_matcher().match(Source.FLASHSCORE, raw_name) == UnknownTeam(
        Source.FLASHSCORE, raw_name
    )


def test_made_up_an_empty_matcher_knows_no_team() -> None:
    matcher = AliasMatcher([])
    answer = matcher.match(Source.FLASHSCORE, "Alpha FC")
    assert answer == UnknownTeam(Source.FLASHSCORE, "Alpha FC")
    assert dict(matcher.counts()) == {source: SourceCounts(0, 0) for source in Source}


def test_made_up_the_rows_may_come_from_a_generator() -> None:
    rows = (_row(Source.FLASHSCORE, name, ALPHA_ID) for name in ["Alpha FC", "Alpha Football"])
    matcher = AliasMatcher(rows)
    assert matcher.counts()[Source.FLASHSCORE] == SourceCounts(aliases=2, teams=1)


# ---- building: duplicates, ambiguity, empty keys, on MADE UP rows -------------------------------


def test_made_up_duplicate_rows_with_the_same_team_are_kept_once() -> None:
    matcher = AliasMatcher(
        [
            _row(Source.FLASHSCORE, "Alpha FC", ALPHA_ID),
            _row(Source.FLASHSCORE, "Alpha FC", ALPHA_ID),  # the very same row
            _row(Source.FLASHSCORE, "ALPHA  fc.", ALPHA_ID),  # the same key, other text
        ]
    )
    assert matcher.counts()[Source.FLASHSCORE] == SourceCounts(aliases=1, teams=1)
    assert matcher.match(Source.FLASHSCORE, "alpha fc") == TeamMatch(
        Source.FLASHSCORE, ALPHA_ID, "alpha fc"
    )


def test_made_up_the_same_key_with_two_team_ids_is_an_ambiguity_that_names_everything() -> None:
    rows = [
        _row(Source.FLASHSCORE, "Alpha FC", ALPHA_ID),
        _row(Source.FLASHSCORE, "Beta United", BETA_ID),
        _row(Source.FLASHSCORE, "ALPHA  FC", GAMMA_ID),
    ]
    with pytest.raises(AmbiguousAliasError) as caught:
        AliasMatcher(rows)
    error = caught.value
    assert error.source is Source.FLASHSCORE
    assert error.key == "alpha fc"
    assert {error.first_team_id, error.second_team_id} == {ALPHA_ID, GAMMA_ID}
    text = str(error)
    for part in ["flashscore", "'alpha fc'", ALPHA_ID, GAMMA_ID]:
        assert part in text


def test_made_up_the_ambiguity_error_is_the_same_whatever_the_order_of_the_rows() -> None:
    first = _row(Source.RUBISCORE, "Alpha FC", ALPHA_ID)
    second = _row(Source.RUBISCORE, "alpha fc", BETA_ID)
    with pytest.raises(AmbiguousAliasError) as forward:
        AliasMatcher([first, second])
    with pytest.raises(AmbiguousAliasError) as backward:
        AliasMatcher([second, first])
    assert str(forward.value) == str(backward.value)
    assert forward.value.first_team_id == backward.value.first_team_id
    assert forward.value.second_team_id == backward.value.second_team_id


def test_made_up_an_ambiguity_is_never_resolved_by_dropping_a_row() -> None:
    # Three rows, the last two clash: building must fail, not return a matcher without one of them.
    rows = [
        _row(Source.FLASHSCORE, "Alpha FC", ALPHA_ID),
        _row(Source.FLASHSCORE, "Beta United", BETA_ID),
        _row(Source.FLASHSCORE, "beta united", GAMMA_ID),
    ]
    with pytest.raises(AliasTableError):
        AliasMatcher(rows)


@pytest.mark.parametrize("alias", ["", "   ", "\t\n", "...", "-", " / & "])
def test_made_up_an_alias_with_an_empty_key_is_refused_with_source_and_position(
    alias: str,
) -> None:
    rows = [
        _row(Source.FLASHSCORE, "Alpha FC", ALPHA_ID),
        _row(Source.FLASHSCORE, "Beta United", BETA_ID),
        _row(Source.RUBISCORE, alias, GAMMA_ID),
        _row(Source.FLASHSCORE, "Gamma City", GAMMA_ID),
    ]
    with pytest.raises(EmptyAliasKeyError) as caught:
        AliasMatcher(rows)
    error = caught.value
    assert error.source is Source.RUBISCORE
    assert error.position == 2
    assert error.alias == alias
    assert "rubiscore" in str(error)
    assert "position 2" in str(error)


def test_made_up_the_first_row_has_position_zero() -> None:
    with pytest.raises(EmptyAliasKeyError) as caught:
        AliasMatcher([_row(Source.SCORES365, " ", ALPHA_ID)])
    assert caught.value.position == 0
    assert caught.value.source is Source.SCORES365


def test_made_up_the_errors_are_typed_fanfeed_errors() -> None:
    assert issubclass(EmptyAliasKeyError, AliasTableError)
    assert issubclass(AmbiguousAliasError, AliasTableError)
    assert issubclass(AliasTableError, FanFeedError)


def test_made_up_the_errors_survive_a_pickle_round_trip() -> None:
    empty = EmptyAliasKeyError(Source.FLASHSCORE, 3, "...")
    clash = AmbiguousAliasError(Source.RUBISCORE, "alpha fc", ALPHA_ID, BETA_ID)
    empty_copy = pickle.loads(pickle.dumps(empty))
    clash_copy = pickle.loads(pickle.dumps(clash))
    assert isinstance(empty_copy, EmptyAliasKeyError)
    assert empty_copy.source is Source.FLASHSCORE
    assert empty_copy.position == 3
    assert empty_copy.alias == "..."
    assert str(empty_copy) == str(empty)
    assert isinstance(clash_copy, AmbiguousAliasError)
    assert clash_copy.source is Source.RUBISCORE
    assert clash_copy.key == "alpha fc"
    assert clash_copy.first_team_id == ALPHA_ID
    assert clash_copy.second_team_id == BETA_ID
    assert str(clash_copy) == str(clash)


# ---- the input rows and the immutability, on MADE UP rows ---------------------------------------


def test_made_up_the_matcher_does_not_change_its_input_rows() -> None:
    rows = [
        _row(Source.FLASHSCORE, "Alpha FC", ALPHA_ID),
        _row(Source.FLASHSCORE, "ALPHA fc", ALPHA_ID),
        _row(Source.RUBISCORE, "Delta Town", BETA_ID),
    ]
    before = list(rows)
    matcher = AliasMatcher(rows)
    matcher.match(Source.FLASHSCORE, "Alpha FC")
    matcher.counts()
    assert rows == before
    assert all(now is then for now, then in zip(rows, before, strict=True))
    assert rows[1].alias == "ALPHA fc"


def test_made_up_a_change_of_the_given_list_after_building_does_not_reach_the_matcher() -> None:
    rows = [_row(Source.FLASHSCORE, "Alpha FC", ALPHA_ID)]
    matcher = AliasMatcher(rows)
    rows.append(_row(Source.FLASHSCORE, "Beta United", BETA_ID))
    rows.clear()
    assert matcher.match(Source.FLASHSCORE, "Alpha FC") == TeamMatch(
        Source.FLASHSCORE, ALPHA_ID, "alpha fc"
    )
    assert matcher.match(Source.FLASHSCORE, "Beta United") == UnknownTeam(
        Source.FLASHSCORE, "Beta United"
    )
    assert matcher.counts()[Source.FLASHSCORE] == SourceCounts(aliases=1, teams=1)


def test_made_up_the_only_public_interface_is_match_and_counts() -> None:
    public = {name for name in dir(_made_up_matcher()) if not name.startswith("_")}
    assert public == {"match", "counts"}


@pytest.mark.parametrize("name", ["match", "counts", "_index", "_counts", "anything_new"])
def test_made_up_an_attribute_of_the_matcher_cannot_be_set_or_deleted(name: str) -> None:
    matcher = _made_up_matcher()
    with pytest.raises(AttributeError):
        _assign(matcher, name, {})
    with pytest.raises(AttributeError):
        _remove(matcher, name)
    # Nothing changed.
    assert matcher.match(Source.FLASHSCORE, "Alpha FC") == TeamMatch(
        Source.FLASHSCORE, ALPHA_ID, "alpha fc"
    )


def test_made_up_the_results_are_frozen() -> None:
    matcher = _made_up_matcher()
    found = matcher.match(Source.FLASHSCORE, "Alpha FC")
    unknown = matcher.match(Source.FLASHSCORE, "Nobody")
    with pytest.raises(FrozenInstanceError):
        _assign(found, "team_id", BETA_ID)
    with pytest.raises(FrozenInstanceError):
        _assign(unknown, "raw_name", "Somebody")
    with pytest.raises(FrozenInstanceError):
        _assign(SourceCounts(1, 1), "aliases", 5)


def test_made_up_the_counts_are_a_read_only_copy() -> None:
    matcher = _made_up_matcher()
    counts = matcher.counts()
    with pytest.raises(TypeError):
        cast(MutableMapping[Source, SourceCounts], counts)[Source.FLASHSCORE] = SourceCounts(9, 9)
    assert matcher.counts()[Source.FLASHSCORE] == SourceCounts(aliases=3, teams=3)


def test_made_up_the_result_of_a_match_is_the_same_each_time() -> None:
    matcher = _made_up_matcher()
    answers = [matcher.match(Source.FLASHSCORE, "alpha fc") for _ in range(3)]
    assert answers[0] == answers[1] == answers[2]
    assert matcher.counts() == matcher.counts()


# ---- the counts, on MADE UP rows ----------------------------------------------------------------


def test_made_up_the_counts_per_source() -> None:
    matcher = AliasMatcher(
        [
            _row(Source.FLASHSCORE, "Alpha FC", ALPHA_ID),
            _row(Source.FLASHSCORE, "Alpha Football Club", ALPHA_ID),  # a second alias
            _row(Source.FLASHSCORE, "Beta United", BETA_ID),
            _row(Source.FLASHSCORE, "BETA UNITED", BETA_ID),  # a duplicate (same key)
            _row(Source.RUBISCORE, "Gamma City", GAMMA_ID),
        ]
    )
    counts = matcher.counts()
    assert counts[Source.FLASHSCORE] == SourceCounts(aliases=3, teams=2)
    assert counts[Source.RUBISCORE] == SourceCounts(aliases=1, teams=1)
    assert counts[Source.SCORES365] == SourceCounts(aliases=0, teams=0)
    assert set(counts) == set(Source)


def test_made_up_the_same_team_in_two_sources_counts_once_per_source() -> None:
    counts = _made_up_matcher().counts()
    assert counts[Source.FLASHSCORE] == SourceCounts(aliases=3, teams=3)
    assert counts[Source.RUBISCORE] == SourceCounts(aliases=1, teams=1)


# ---- the REAL samples ---------------------------------------------------------------------------


def _hash_folder() -> dict[str, str]:
    """SHA-256 of every file in the real samples folder, by file name."""
    if not SAMPLES.is_dir():
        return {}
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(SAMPLES.iterdir())
        if path.is_file()
    }


@pytest.fixture(scope="module", autouse=True)
def _samples_unchanged() -> Iterator[dict[str, str]]:
    """Hash the real samples before and after this module: no test here may change one."""
    before = _hash_folder()
    yield before
    assert _hash_folder() == before


async def _fetch_and_parse() -> dict[str, ParseResult[FixtureRecord]]:
    """Both real pages, served by `ReplayFetcher` and parsed by `parse_fixtures`."""
    results: dict[str, ParseResult[FixtureRecord]] = {}
    for league_key, file_name in PAGES.items():
        url = build_fixtures_url(league_key)
        selection = ReplaySelection(file_name=file_name)
        fetcher = ReplayFetcher(SAMPLES.parent, Source.FLASHSCORE, routes={url: selection})
        raw = await fetcher.fetch(FetchRequest(source=Source.FLASHSCORE, url=url, expect="html"))
        results[league_key] = parse_fixtures(raw, league_key)
    return results


@pytest.fixture(scope="module")
def real_results() -> dict[str, ParseResult[FixtureRecord]]:
    for file_name in PAGES.values():
        if not (SAMPLES / file_name).is_file():
            pytest.skip(f"real sample {file_name} is not in tests/fixtures/flashscore")
    return asyncio.run(_fetch_and_parse(), loop_factory=asyncio.SelectorEventLoop)


@dataclass(frozen=True, slots=True)
class RealSetup:
    """The matcher built from the real teams, and the MADE UP id given to each team."""

    matcher: AliasMatcher
    rows: tuple[AliasRow, ...]
    team_ids: dict[DistinctTeam, str]


@pytest.fixture(scope="module")
def real_setup(real_results: dict[str, ParseResult[FixtureRecord]]) -> RealSetup:
    """One alias row per real team: the official name as alias, a MADE UP team id."""
    teams = distinct_teams(real_results)
    # MADE UP ids: only a running number, so no id is taken from any site.
    team_ids = {team: f"made-up-team-{number:02d}" for number, team in enumerate(teams, start=1)}
    rows = tuple(
        AliasRow(source=Source.FLASHSCORE, alias=team.name, team_id=team_ids[team])
        for team in teams
    )
    return RealSetup(matcher=AliasMatcher(rows), rows=rows, team_ids=team_ids)


def _sides(record: FixtureRecord, league_key: str) -> tuple[DistinctTeam, DistinctTeam]:
    """The home and the away team of a fixture, as `distinct_teams` writes them."""
    home = DistinctTeam(league_key, record.home_team_name, record.home_source_team_id)
    away = DistinctTeam(league_key, record.away_team_name, record.away_source_team_id)
    return home, away


def _raw_fixture_count(league_key: str) -> int:
    """The fixtures of a real page, counted straight from the bytes (no parser, no reader)."""
    body = (SAMPLES / PAGES[league_key]).read_bytes()
    start = body.index(b"`", body.index(FEED_MARKER)) + 1
    feed = body[start : body.index(b"`", start)].decode("utf-8")
    return sum(1 for record in feed.split("~") if record.startswith("AA÷"))


def test_real_the_pages_are_the_recorded_files(
    real_results: dict[str, ParseResult[FixtureRecord]],
) -> None:
    hashes = {
        name: hashlib.sha256((SAMPLES / name).read_bytes()).hexdigest() for name in PAGES.values()
    }
    assert hashes == SAMPLE_SHA256
    assert set(real_results) == set(PAGES)


def test_real_the_independent_count_of_fixtures_is_the_expected_one() -> None:
    for file_name in PAGES.values():
        if not (SAMPLES / file_name).is_file():
            pytest.skip(f"real sample {file_name} is not in tests/fixtures/flashscore")
    assert {league: _raw_fixture_count(league) for league in PAGES} == EXPECTED_FIXTURES


def test_real_one_alias_row_per_team_and_forty_teams(real_setup: RealSetup) -> None:
    assert len(real_setup.rows) == 40
    assert len(set(real_setup.team_ids.values())) == 40
    counts = real_setup.matcher.counts()
    assert counts[Source.FLASHSCORE] == SourceCounts(aliases=40, teams=40)
    assert counts[Source.RUBISCORE] == SourceCounts(aliases=0, teams=0)
    assert counts[Source.SCORES365] == SourceCounts(aliases=0, teams=0)


def test_real_every_home_and_away_team_matches_the_team_built_for_it(
    real_results: dict[str, ParseResult[FixtureRecord]], real_setup: RealSetup
) -> None:
    unknown: list[str] = []
    wrong: list[str] = []
    for league_key, result in real_results.items():
        for record in result.records:
            for side in _sides(record, league_key):
                answer = real_setup.matcher.match(Source.FLASHSCORE, side.name)
                if isinstance(answer, UnknownTeam):
                    unknown.append(side.name)
                elif answer.team_id != real_setup.team_ids[side]:
                    wrong.append(side.name)
    assert unknown == []
    assert wrong == []


def test_real_the_matched_sides_equal_two_per_fixture_of_the_independent_count(
    real_results: dict[str, ParseResult[FixtureRecord]], real_setup: RealSetup
) -> None:
    matched: Counter[str] = Counter()
    for league_key, result in real_results.items():
        for record in result.records:
            for side in _sides(record, league_key):
                answer = real_setup.matcher.match(Source.FLASHSCORE, side.name)
                if isinstance(answer, TeamMatch):
                    matched[league_key] += 1
    expected = {league: SIDES_PER_FIXTURE * count for league, count in EXPECTED_FIXTURES.items()}
    independent = {league: SIDES_PER_FIXTURE * _raw_fixture_count(league) for league in PAGES}
    assert dict(matched) == expected
    assert independent == expected
    assert sum(matched.values()) == 460


def test_real_the_two_sides_of_a_fixture_are_two_different_teams(
    real_results: dict[str, ParseResult[FixtureRecord]], real_setup: RealSetup
) -> None:
    for league_key, result in real_results.items():
        for record in result.records:
            home_side, away_side = _sides(record, league_key)
            home = real_setup.matcher.match(Source.FLASHSCORE, home_side.name)
            away = real_setup.matcher.match(Source.FLASHSCORE, away_side.name)
            assert isinstance(home, TeamMatch)
            assert isinstance(away, TeamMatch)
            assert home.team_id != away.team_id


def test_real_every_team_matches_exactly_one_team_and_the_keys_are_all_different(
    real_setup: RealSetup,
) -> None:
    # One key per team and 40 teams give 40 aliases: no key is shared by two teams.
    keys = [name_key(row.alias) for row in real_setup.rows]
    assert len(set(keys)) == len(keys)
    for row in real_setup.rows:
        answer = real_setup.matcher.match(Source.FLASHSCORE, row.alias)
        assert answer == TeamMatch(Source.FLASHSCORE, row.team_id, name_key(row.alias))


def _accented(name: str) -> str:
    """A variant made by transformation: an acute accent on every vowel."""
    marked = "".join(char + "\u0301" if char in "aeiouAEIOU" else char for char in name)
    return unicodedata.normalize("NFC", marked)


def _deaccented(name: str) -> str:
    """A variant made by transformation: the accents of the NFD form removed."""
    decomposed = unicodedata.normalize("NFD", name)
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _punctuated(name: str) -> str:
    """A variant made by transformation: spaces and dots written as other punctuation."""
    return name.replace(" ", " - ").replace(".", " / ")


def _spaced(name: str) -> str:
    """A variant made by transformation: double, tab and no-break spaces, and outer spaces."""
    return "  \t" + name.replace(" ", " \u00a0\t ") + " \u00a0 "


VARIANTS: dict[str, Callable[[str], str]] = {
    "upper": str.upper,
    "lower": str.lower,
    "accented": _accented,
    "deaccented": lambda name: _deaccented(_accented(name)),
    "punctuated": _punctuated,
    "spaced": _spaced,
}


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_real_a_variant_of_a_real_name_matches_the_same_team_and_never_another(
    real_setup: RealSetup, variant: str
) -> None:
    transform = VARIANTS[variant]
    for team, team_id in real_setup.team_ids.items():
        answer = real_setup.matcher.match(Source.FLASHSCORE, transform(team.name))
        assert isinstance(answer, TeamMatch), f"{variant} variant of {team.name!r}"
        assert answer.team_id == team_id, f"{variant} variant of {team.name!r}"


def test_real_the_variants_are_really_different_text(real_setup: RealSetup) -> None:
    # Guards the test above: a variant that returned its input would prove nothing.
    for team in real_setup.team_ids:
        assert VARIANTS["upper"](team.name) != team.name
        assert VARIANTS["spaced"](team.name) != team.name
        assert VARIANTS["accented"](team.name) != team.name
        assert VARIANTS["deaccented"](team.name) == team.name
        if " " in team.name or "." in team.name:
            assert VARIANTS["punctuated"](team.name) != team.name


# MADE UP names: none of them is in the samples.
NOT_IN_THE_SAMPLES = ["Made-up Rovers", "Zzyzx Athletic", "Nowhere United 1999"]


@pytest.mark.parametrize("raw_name", NOT_IN_THE_SAMPLES)
def test_real_a_made_up_team_is_unknown_for_the_real_matcher(
    real_setup: RealSetup, raw_name: str
) -> None:
    answer = real_setup.matcher.match(Source.FLASHSCORE, raw_name)
    assert answer == UnknownTeam(Source.FLASHSCORE, raw_name)


def test_real_a_real_name_is_unknown_for_a_source_without_aliases(real_setup: RealSetup) -> None:
    for source in (Source.RUBISCORE, Source.SCORES365):
        for team in real_setup.team_ids:
            assert real_setup.matcher.match(source, team.name) == UnknownTeam(source, team.name)


def test_real_a_part_or_an_extension_of_a_real_name_is_not_a_match(real_setup: RealSetup) -> None:
    # No fuzzy matching, on real names: a prefix, an extra word and a clipped name are unknown.
    for team in real_setup.team_ids:
        for text in (team.name[:-1], team.name + " FC", "The " + team.name):
            answer = real_setup.matcher.match(Source.FLASHSCORE, text)
            assert answer == UnknownTeam(Source.FLASHSCORE, text), text


def test_real_the_second_json_spelling_of_two_teams_is_unknown_not_guessed(
    real_setup: RealSetup,
) -> None:
    # The A08-1 study: the JSON samples spell two teams another way than the pages
    # (`Manchester United` for `Manchester Utd`, `Newcastle Utd` for `Newcastle`). They are not
    # aliases yet (that is for part 4), so the matcher must answer unknown, not the closest team.
    present = [name for name in JSON_SAMPLES if (SAMPLES / name).is_file()]
    if len(present) != len(JSON_SAMPLES):
        pytest.skip("a real JSON sample is not in tests/fixtures/flashscore")
    text = b"".join((SAMPLES / name).read_bytes() for name in present)
    for spelling in JSON_SPELLINGS:
        assert spelling.encode("utf-8") in text
        answer = real_setup.matcher.match(Source.FLASHSCORE, spelling)
        assert answer == UnknownTeam(Source.FLASHSCORE, spelling)


def test_real_the_matcher_does_not_change_the_rows_it_was_built_from(
    real_setup: RealSetup,
) -> None:
    before = tuple(real_setup.rows)
    texts = [row.alias for row in real_setup.rows]
    real_setup.matcher.match(Source.FLASHSCORE, "Arsenal")
    assert real_setup.rows == before
    assert [row.alias for row in real_setup.rows] == texts


def test_real_the_pages_are_unchanged_by_these_tests() -> None:
    hashes = _hash_folder()
    present = [name for name in SAMPLE_SHA256 if name in hashes]
    if not present:
        pytest.skip("no real page is in tests/fixtures/flashscore")
    found = {name: hashes[name] for name in present}
    assert found == {name: SAMPLE_SHA256[name] for name in present}
