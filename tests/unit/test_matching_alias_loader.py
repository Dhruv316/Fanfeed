"""The async alias loader (A08 part 4.1). Offline, no database.

Three kinds of data, each marked:
- MADE UP alias rows from a fake `list_aliases` (the first part). The test replaces the name
  `list_aliases` inside the loader module, so no connection is needed. They are invented and only
  check what the loader does with rows.
- The COMMITTED seed file (`src/fanfeed/matching/data/team_seed.json`, read only) turned into
  alias rows (alias = official name, source Flashscore) with a MADE UP team id per team.
- The REAL Flashscore pages (tests/fixtures/flashscore, read only), served by `ReplayFetcher` and
  parsed by `parse_fixtures`. A test that needs them skips with a reason when a page is absent.
The real samples and the migration files are guarded against change by `tests/unit/conftest.py`.
"""

import ast
import asyncio
import builtins
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, NoReturn, cast

import pytest

from fanfeed.db.repositories import Connection
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import DatabaseUnavailableError
from fanfeed.matching import alias_loader
from fanfeed.matching.alias_loader import load_alias_matcher
from fanfeed.matching.alias_matcher import AliasMatcher, AliasRow, SourceCounts, TeamMatch
from fanfeed.matching.errors import AmbiguousAliasError, EmptyAliasKeyError
from fanfeed.matching.team_seed_reader import load_team_seed
from fanfeed.sources.fetch.models import FetchRequest
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY, build_fixtures_url
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
LOADER_SOURCE = ROOT / "src" / "fanfeed" / "matching" / "alias_loader.py"

PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
EXPECTED_FIXTURES = {PREMIER_LEAGUE_KEY: 110, LA_LIGA_KEY: 120}

# MADE UP ids and names.
ALPHA_ID = "made-up-team-alpha"
BETA_ID = "made-up-team-beta"


class _ForbiddenConnection:
    """MADE UP stand-in for a connection that the loader must only pass on, never touch."""

    def __getattr__(self, name: str) -> NoReturn:
        raise AssertionError(f"the loader used the connection itself: {name}")


class FakeAliasSource:
    """MADE UP replacement for `list_aliases`: returns the rows it holds and notes each call."""

    def __init__(self, rows: Iterable[AliasRow]) -> None:
        self.rows = list(rows)
        self.connections: list[object] = []

    async def __call__(self, conn: Connection) -> list[AliasRow]:
        self.connections.append(conn)
        return list(self.rows)


class FailingAliasSource:
    """MADE UP replacement for `list_aliases` that fails like a database that is down."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    async def __call__(self, conn: Connection) -> list[AliasRow]:
        raise self.error


def _install(monkeypatch: pytest.MonkeyPatch, source: Callable[[Connection], Any]) -> Connection:
    monkeypatch.setattr(alias_loader, "list_aliases", source)
    return cast(Connection, _ForbiddenConnection())


def _rows() -> list[AliasRow]:
    """MADE UP alias rows."""
    return [
        AliasRow(Source.FLASHSCORE, "Alpha FC", ALPHA_ID),
        AliasRow(Source.FLASHSCORE, "Beta United", BETA_ID),
        AliasRow(Source.RUBISCORE, "Alpha", ALPHA_ID),
    ]


# ---- made-up rows --------------------------------------------------------------------------------


async def test_made_up_the_matcher_matches_by_the_loaded_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = FakeAliasSource(_rows())
    conn = _install(monkeypatch, source)
    matcher = await load_alias_matcher(conn)
    assert isinstance(matcher, AliasMatcher)
    found = matcher.match(Source.FLASHSCORE, "  ALPHA   fc ")
    assert found == TeamMatch(Source.FLASHSCORE, ALPHA_ID, "alpha fc")
    assert matcher.match(Source.FLASHSCORE, "beta united") == TeamMatch(
        Source.FLASHSCORE, BETA_ID, "beta united"
    )
    assert matcher.match(Source.RUBISCORE, "alpha") == TeamMatch(
        Source.RUBISCORE, ALPHA_ID, "alpha"
    )
    # Per source, and nothing is guessed: "Alpha" is not known to Flashscore, "Beta" at all.
    assert not isinstance(matcher.match(Source.FLASHSCORE, "Alpha"), TeamMatch)
    assert not isinstance(matcher.match(Source.SCORES365, "Alpha FC"), TeamMatch)
    assert matcher.counts()[Source.FLASHSCORE] == SourceCounts(aliases=2, teams=2)
    assert source.connections == [conn]


async def test_made_up_the_loader_reads_again_on_every_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = FakeAliasSource(_rows())
    conn = _install(monkeypatch, source)
    first = await load_alias_matcher(conn)
    assert isinstance(first.match(Source.FLASHSCORE, "Alpha FC"), TeamMatch)

    source.rows = [AliasRow(Source.FLASHSCORE, "Gamma Town", "made-up-team-gamma")]
    second = await load_alias_matcher(conn)

    assert second is not first
    assert isinstance(second.match(Source.FLASHSCORE, "Gamma Town"), TeamMatch)
    assert not isinstance(second.match(Source.FLASHSCORE, "Alpha FC"), TeamMatch)
    # The first matcher is a snapshot and is not changed by the second read.
    assert isinstance(first.match(Source.FLASHSCORE, "Alpha FC"), TeamMatch)
    assert not isinstance(first.match(Source.FLASHSCORE, "Gamma Town"), TeamMatch)
    assert len(source.connections) == 2


async def test_made_up_an_empty_table_gives_a_matcher_that_knows_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    matcher = await load_alias_matcher(_install(monkeypatch, FakeAliasSource([])))
    assert not isinstance(matcher.match(Source.FLASHSCORE, "Alpha FC"), TeamMatch)
    assert matcher.counts()[Source.FLASHSCORE] == SourceCounts(aliases=0, teams=0)


async def test_made_up_an_empty_key_error_passes_through_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [*_rows(), AliasRow(Source.FLASHSCORE, "!!! ...", "made-up-team-gamma")]
    with pytest.raises(EmptyAliasKeyError) as direct:
        AliasMatcher(rows)
    conn = _install(monkeypatch, FakeAliasSource(rows))
    with pytest.raises(EmptyAliasKeyError) as raised:
        await load_alias_matcher(conn)
    error = raised.value
    assert type(error) is EmptyAliasKeyError
    assert (error.source, error.position, error.alias) == (Source.FLASHSCORE, 3, "!!! ...")
    assert error.args == direct.value.args
    assert str(error) == str(direct.value)
    assert error.__cause__ is None
    assert error.__context__ is None


async def test_made_up_an_ambiguity_error_passes_through_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [*_rows(), AliasRow(Source.FLASHSCORE, "ALPHA fc", BETA_ID)]
    with pytest.raises(AmbiguousAliasError) as direct:
        AliasMatcher(rows)
    conn = _install(monkeypatch, FakeAliasSource(rows))
    with pytest.raises(AmbiguousAliasError) as raised:
        await load_alias_matcher(conn)
    error = raised.value
    assert type(error) is AmbiguousAliasError
    assert (error.source, error.key) == (Source.FLASHSCORE, "alpha fc")
    assert (error.first_team_id, error.second_team_id) == (ALPHA_ID, BETA_ID)
    assert error.args == direct.value.args
    assert str(error) == str(direct.value)
    assert error.__cause__ is None
    assert error.__context__ is None


async def test_made_up_a_database_error_from_the_listing_passes_through_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = DatabaseUnavailableError("made up: the database is not reachable")
    conn = _install(monkeypatch, FailingAliasSource(original))
    with pytest.raises(DatabaseUnavailableError) as raised:
        await load_alias_matcher(conn)
    assert raised.value is original


async def test_made_up_the_loader_does_no_io_of_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    source = FakeAliasSource(_rows())
    conn = _install(monkeypatch, source)

    def refuse(*args: object, **kwargs: object) -> NoReturn:
        raise AssertionError("the loader opened a file")

    with monkeypatch.context() as patch:
        patch.setattr(builtins, "open", refuse)
        await load_alias_matcher(conn)
    # The connection was only passed on (touching it fails the test), once, to the one source.
    assert source.connections == [conn]


def test_the_loader_module_imports_only_the_repository_and_the_matcher() -> None:
    tree = ast.parse(LOADER_SOURCE.read_text(encoding="utf-8"))
    imported = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module is not None
    }
    plain = [
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    ]
    assert plain == []
    assert imported == {"fanfeed.db.repositories", "fanfeed.matching.alias_matcher"}


# ---- the committed seed file and the real pages --------------------------------------------------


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


async def test_the_loader_on_the_seed_rows_matches_every_side_of_every_real_fixture(
    monkeypatch: pytest.MonkeyPatch,
    real_results: dict[str, ParseResult[FixtureRecord]],
) -> None:
    seed = load_team_seed()
    # MADE UP team ids (`made-up-team-NN`): the real ids of the seed file are not used here.
    team_id_of = {team.name: f"made-up-team-{number:02d}" for number, team in enumerate(seed)}
    rows = [AliasRow(Source.FLASHSCORE, name, team_id) for name, team_id in team_id_of.items()]
    assert len(rows) == len(seed)
    conn = _install(monkeypatch, FakeAliasSource(rows))

    matcher = await load_alias_matcher(conn)

    assert matcher.counts()[Source.FLASHSCORE] == SourceCounts(aliases=40, teams=40)
    sides = 0
    for league_key, result in real_results.items():
        assert len(result.records) == EXPECTED_FIXTURES[league_key]
        for record in result.records:
            for name in (record.home_team_name, record.away_team_name):
                found = matcher.match(Source.FLASHSCORE, name)
                assert isinstance(found, TeamMatch), f"unknown team {name!r}"
                assert found.team_id == team_id_of[name]
                sides += 1
    assert sides == 2 * sum(EXPECTED_FIXTURES.values())
