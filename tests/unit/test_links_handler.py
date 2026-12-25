"""The link job handler core (A18b step 2) on fakes: no database, no network.

The fake adapter and the in-memory repository are MADE UP, and so is every team, match and game,
unless a test says it uses the REAL samples (only READ; such a test skips with a reason when one
is absent). Made-up games are `FixtureRecord`s as the 365Scores parser builds them. The linking
rules are tested by the A18a tests and are not repeated here.
"""

import asyncio
import json
import re
import socket
from collections import Counter
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from functools import partial
from typing import cast

import pytest

from fanfeed.config.links import LinksSettings
from fanfeed.config.match_link import MatchLinkSettings
from fanfeed.db.match_links import LinkWriteResult, StoredLinks, get_link_candidates
from fanfeed.db.repositories import Connection
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import SourceTimeoutError
from fanfeed.matching.alias_matcher import AliasRow
from fanfeed.matching.alias_seed_reader import load_alias_seed
from fanfeed.matching.match_links import LinkCandidate
from fanfeed.pipeline.link_fixtures import LeagueLinkReport, LinkHooks
from fanfeed.pipeline.links_job import (
    LINK_JOB_HOOKS,
    LeagueCoverage,
    LinksRefresh,
    build_links_refresh_handler,
    links_job_result,
)
from fanfeed.pipeline.load_fixtures import FailureStage, LeagueFailure
from fanfeed.scheduler.due_jobs import JobKey, JobKind
from fanfeed.scheduler.jobs import JobContext, JobHandler, JobOutcome, JobResult
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from tests.fakes.link_connection import LinkConnection, as_link_connection
from tests.unit.match_link_real_helpers import (
    LEAGUES,
    day_list_games,
    fixture_hashes,
    flashscore_candidates,
)

PL, LL = LEAGUES
NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
KICKOFF = NOW + timedelta(days=1)
SECRET = "MADE-UP-SECRET-MARKER-5b81"


def team(number: int) -> str:
    return f"made-up-team-{number}"


def alias(number: int) -> AliasRow:
    return AliasRow(Source.SCORES365, f"MADE UP Club {number}", team(number))


def game(game_id: str, home: int, away: int, league: str = PL, hours: int = 0) -> FixtureRecord:
    return FixtureRecord(
        source=Source.SCORES365,
        fetched_at=NOW,
        match_id=game_id,
        league_name=league,
        kickoff=KICKOFF + timedelta(hours=hours),
        home_team_name=f"MADE UP Club {home}",
        away_team_name=f"MADE UP Club {away}",
        status=MatchStatus.NOT_STARTED,
    )


def match(
    match_id: str, home: int, away: int, league: str = PL, kickoff: datetime = KICKOFF
) -> LinkCandidate:
    return LinkCandidate(match_id, league, team(home), team(away), kickoff, MatchStatus.NOT_STARTED)


class FakeAdapter:
    """One answer per league. It records every call and any two calls in flight at once."""

    def __init__(
        self, games: dict[str, list[FixtureRecord] | Exception], events: list[str]
    ) -> None:
        self.games = games
        self.events = events
        self.calls: list[tuple[str | None, object]] = []
        self.in_flight = 0
        self.overlaps = 0

    @property
    def source(self) -> Source:
        return Source.SCORES365

    async def fetch_fixtures(
        self, league_key: str | None = None, day: date | str | None = None
    ) -> ParseResult[FixtureRecord]:
        self.calls.append((league_key, day))
        self.events.append(f"request {league_key}")
        self.in_flight += 1
        self.overlaps += self.in_flight > 1
        await asyncio.sleep(0)
        self.in_flight -= 1
        answer = self.games.get(league_key or "", [])
        if isinstance(answer, Exception):
            raise answer
        return ParseResult(
            source=Source.SCORES365,
            fetched_at=NOW,
            records=tuple(answer),
            body_sha256="0" * 64,
            skipped=0,
            warnings=(),
        )


@dataclass
class Repository:
    """Aliases, matches and links in memory, with a tally of every statement."""

    matches: list[LinkCandidate] = field(default_factory=list)
    aliases: list[AliasRow] = field(default_factory=list)
    links: dict[str, str] = field(default_factory=dict)  # game id -> match id
    writes: list[list[tuple[str, str]]] = field(default_factory=list)
    queries: Counter[str] = field(default_factory=Counter)
    events: list[str] = field(default_factory=list)
    refused: set[str] = field(default_factory=set)  # game ids the "database" refuses
    open_connections: int = 0

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[Connection]:
        self.open_connections += 1
        try:
            yield cast(Connection, None)
        finally:
            self.open_connections -= 1

    async def close(self) -> None:
        raise AssertionError("the handler must not close the shared pool")

    async def load_aliases(self, conn: Connection) -> list[AliasRow]:
        self.queries["aliases"] += 1
        return self.aliases

    async def read_candidates(
        self,
        conn: Connection,
        source: Source,
        league_id: str,
        *,
        start: datetime,
        end: datetime,
        source_ids: Sequence[str],
    ) -> tuple[LinkCandidate, ...]:
        self.queries[f"candidates {league_id}"] += 1
        self.events.append(f"candidates {league_id}")
        linked = {self.links[i] for i in source_ids if i in self.links}
        return tuple(
            m
            for m in self.matches
            if (m.league_key == league_id and start <= m.kickoff <= end) or m.match_id in linked
        )

    async def read_links(
        self,
        conn: Connection,
        source: Source,
        match_ids: Sequence[str],
        source_ids: Sequence[str],
    ) -> StoredLinks:
        self.queries["links"] += 1
        found = {g: m for g, m in self.links.items() if g in source_ids or m in match_ids}
        return StoredLinks(found, {m: g for g, m in found.items()})

    async def add_links(
        self, conn: Connection, source: Source, links: Sequence[tuple[str, str]]
    ) -> LinkWriteResult:
        self.queries["write"] += 1
        self.events.append("write")
        self.writes.append(list(links))
        refused = tuple(g for g, _ in links if g in self.refused)
        for game_id, match_id in links:
            if game_id in refused:
                continue
            assert game_id not in self.links and match_id not in self.links.values(), "overwrite"
            self.links[game_id] = match_id
        return LinkWriteResult(len(links) - len(refused), 0, refused)

    def hooks(self) -> LinkHooks:
        return LinkHooks(
            read_candidates=self.read_candidates,
            read_links=self.read_links,
            add_links=self.add_links,
        )


def handler(
    repository: Repository,
    games: dict[str, list[FixtureRecord] | Exception],
    links_settings: LinksSettings | None = None,
) -> tuple[LinksRefresh, FakeAdapter]:
    adapter = FakeAdapter(games, repository.events)
    built = LinksRefresh(
        database=repository,
        adapter=adapter,
        match_settings=MatchLinkSettings(),
        links_settings=links_settings or LinksSettings(),
        load_aliases=repository.load_aliases,
        hooks=repository.hooks(),
    )
    return built, adapter


async def run(job: JobHandler, now: datetime = NOW) -> JobResult:
    key = JobKey(JobKind.LINKS_REFRESH.value, "", Source.SCORES365.value)
    return await job(JobContext.from_key(key, now))


def two_leagues(count: int = 1) -> tuple[Repository, dict[str, list[FixtureRecord] | Exception]]:
    """`count` matches per league, each with its game."""
    repository = Repository(aliases=[alias(i) for i in range(4 * count)])
    games: dict[str, list[FixtureRecord] | Exception] = {}
    for offset, league in enumerate(LEAGUES):
        listed = []
        for i in range(count):
            home, away = offset * 2 * count + 2 * i, offset * 2 * count + 2 * i + 1
            repository.matches.append(match(f"m-{league}-{i}", home, away, league))
            listed.append(game(f"g-{league}-{i}", home, away, league))
        games[league] = listed
    return repository, games


# ---- the real overlap ----------------------------------------------------------------------------


async def test_real_first_run_links_the_overlap_and_a_second_run_writes_nothing() -> None:
    """Real 365Scores day lists against matches derived from the real Flashscore pages."""
    before = fixture_hashes()
    candidates = await flashscore_candidates()
    real = day_list_games()
    games: dict[str, list[FixtureRecord] | Exception] = {
        league: [g for g in real if g.league_name == league] for league in LEAGUES
    }
    repository = Repository(
        matches=list(candidates.matches),
        aliases=[AliasRow(Source.SCORES365, r.alias, r.team_id) for r in load_alias_seed()],
    )
    job, _ = handler(repository, games)
    # Before the first real kickoff of the overlap (the day lists are of two different days).
    moment = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)
    first = await run(job, moment)
    # The real overlap is SMALL: 7 games, 6 Premier League and 1 La Liga.
    assert first.summary[f"{PL}.linked_new"] == 6
    assert first.summary[f"{LL}.linked_new"] == 1
    assert first.summary[f"{LL}.flag_no_candidate"] == 4
    assert len(repository.links) == 7
    stored, writes = dict(repository.links), len(repository.writes)
    second = await run(job, moment)
    assert len(repository.writes) == writes == 2
    assert repository.links == stored
    assert second.summary[f"{PL}.linked_new"] == second.summary[f"{LL}.linked_new"] == 0
    assert second.summary[f"{PL}.already_linked"] == 6
    assert second.summary[f"{LL}.already_linked"] == 1
    assert fixture_hashes() == before


# ---- requests, order and queries -----------------------------------------------------------------


@pytest.mark.parametrize("count", [5, 400])
async def test_made_up_queries_per_run_do_not_grow_with_the_games(count: int) -> None:
    repository, games = two_leagues(count)
    job, adapter = handler(repository, games)
    result = await run(job)
    assert repository.queries == Counter(
        {"aliases": 1, f"candidates {PL}": 1, f"candidates {LL}": 1, "links": 2, "write": 2}
    )
    assert result.summary[f"{PL}.linked_new"] == count
    assert [len(batch) for batch in repository.writes] == [count, count]
    assert len(adapter.calls) == 2


async def test_made_up_one_league_is_finished_before_the_next_one_starts() -> None:
    repository, games = two_leagues()
    job, adapter = handler(repository, games)
    await run(job)
    assert repository.events == [
        f"request {PL}",
        f"candidates {PL}",
        "write",
        f"request {LL}",
        f"candidates {LL}",
        "write",
    ]
    assert adapter.overlaps == 0
    assert adapter.calls == [(PL, date(2026, 12, 11)), (LL, date(2026, 12, 11))]
    assert repository.open_connections == 0


async def test_made_up_a_run_without_a_link_decision_opens_no_write() -> None:
    repository = Repository(matches=[match("m1", 1, 2)], aliases=[alias(1), alias(2)])
    job, adapter = handler(repository, {PL: [], LL: []})
    result = await run(job)
    assert repository.writes == []
    assert "write" not in repository.queries
    assert len(adapter.calls) == 2
    # A day without a game still reads the candidates, so the coverage is there.
    assert result.summary[f"{PL}.coverage_matches"] == 1
    assert result.summary[f"{PL}.games_read"] == 0


async def test_made_up_the_job_reads_the_candidates_without_a_game_with_one_query() -> None:
    fake = LinkConnection()
    read = LINK_JOB_HOOKS.read_candidates
    conn = as_link_connection(fake)
    await read(conn, Source.SCORES365, PL, start=NOW, end=NOW, source_ids=[])
    assert len(fake.calls) == 1
    assert isinstance(read, partial) and read.func is get_link_candidates


# ---- conflicts and the safety rules --------------------------------------------------------------


async def test_made_up_conflicts_are_counted_and_write_nothing() -> None:
    """A second game for a linked match, and a stored link whose match moved by 3 hours."""
    moved = match("m2", 3, 4, kickoff=KICKOFF + timedelta(hours=3))
    repository = Repository(
        matches=[match("m1", 1, 2), moved],
        aliases=[alias(i) for i in range(1, 5)],
        links={"g1": "m1", "g2": "m2"},
    )
    job, _ = handler(repository, {PL: [game("g1-second", 1, 2), game("g2", 3, 4)]})
    result = await run(job)
    assert result.summary[f"{PL}.conflicts"] == 2
    assert result.summary[f"{PL}.flag_match_already_linked"] == 1
    assert result.summary[f"{PL}.flag_link_disagrees"] == 1
    assert repository.writes == []
    assert repository.links == {"g1": "m1", "g2": "m2"}
    assert result.outcome is JobOutcome.OK


async def test_made_up_only_links_are_written_and_nothing_else_changes() -> None:
    repository = Repository(
        matches=[match("m1", 1, 2), match("m3", 3, 4)],
        aliases=[alias(1), alias(2), alias(3), alias(4)],
        links={"g1": "m1"},
    )
    matches, aliases = list(repository.matches), list(repository.aliases)
    unknown = game("g9", 8, 9)
    job, _ = handler(repository, {PL: [game("g1", 1, 2), game("g3", 3, 4), unknown]})
    result = await run(job)
    assert repository.writes == [[("g3", "m3")]]
    assert repository.links == {"g1": "m1", "g3": "m3"}
    assert (repository.matches, repository.aliases) == (matches, aliases)
    assert result.summary[f"{PL}.flag_unknown_team"] == 1
    assert result.summary[f"{PL}.already_linked"] == 1


# ---- coverage ------------------------------------------------------------------------------------


def coverage_numbers(result: JobResult, league: str) -> tuple[object, ...]:
    names = ("coverage_matches", "coverage_linked", "coverage_unknown_team")
    return tuple(result.summary[f"{league}.{name}"] for name in names)


async def test_made_up_coverage_counts_the_horizon_and_excludes_unknown_teams() -> None:
    day = timedelta(days=1)
    repository = Repository(
        matches=[
            match("linked-before", 1, 2, kickoff=NOW + 2 * day),
            match("linked-by-this-run", 3, 4),
            match("unlinked", 5, 6, kickoff=NOW + 3 * day),
            match("at-the-limit", 7, 8, kickoff=NOW + 7 * day),
            match("unknown-team", 9, 99, kickoff=NOW + 2 * day),
            match("too-late", 10, 11, kickoff=NOW + 7 * day + timedelta(seconds=1)),
            match("already-started", 12, 13, kickoff=NOW - timedelta(seconds=1)),
        ],
        aliases=[alias(i) for i in range(1, 14)],
        links={"old": "linked-before"},
    )
    job, _ = handler(repository, {PL: [game("new", 3, 4)]})
    result = await run(job)
    assert coverage_numbers(result, PL) == (5, 2, 1)
    assert coverage_numbers(result, LL) == (0, 0, 0)
    # No query beyond the fixed ones.
    assert sum(repository.queries.values()) == 6  # aliases, 2 candidates, 2 links, 1 write


async def test_made_up_coverage_horizon_comes_from_the_settings() -> None:
    repository = Repository(
        matches=[match("m1", 1, 2, kickoff=NOW + timedelta(days=2))],
        aliases=[alias(1), alias(2)],
    )
    job, _ = handler(repository, {}, LinksSettings(links_coverage_horizon_days=1))
    assert coverage_numbers(await run(job), PL) == (0, 0, 0)


async def test_made_up_a_refused_link_is_not_counted_as_linked() -> None:
    repository = Repository(
        matches=[match("m1", 1, 2)], aliases=[alias(1), alias(2)], refused={"g1"}
    )
    job, _ = handler(repository, {PL: [game("g1", 1, 2)]})
    result = await run(job)
    assert coverage_numbers(result, PL) == (1, 0, 0)
    assert result.summary[f"{PL}.linked_new"] == 0
    assert result.summary[f"{PL}.write_conflicts"] == 1


# ---- errors (temporary behaviour of step 2) ------------------------------------------------------


async def test_made_up_a_source_error_leaves_the_run_without_retry_or_write() -> None:
    """TEMPORARY: step 3 replaces this with error isolation."""
    repository, games = two_leagues()
    games[PL] = SourceTimeoutError(Source.SCORES365, "MADE UP timeout")
    job, adapter = handler(repository, games)
    with pytest.raises(SourceTimeoutError):
        await run(job)
    assert [league for league, _ in adapter.calls] == [PL]  # no retry, no next league
    assert repository.writes == []
    assert repository.queries == Counter()


async def test_made_up_a_second_league_error_keeps_what_the_first_saved() -> None:
    """TEMPORARY: step 3 replaces this with error isolation."""
    repository, games = two_leagues()
    games[LL] = SourceTimeoutError(Source.SCORES365, "MADE UP timeout")
    job, adapter = handler(repository, games)
    with pytest.raises(SourceTimeoutError):
        await run(job)
    assert len(adapter.calls) == 2
    assert repository.links == {f"g-{PL}-0": f"m-{PL}-0"}


@pytest.mark.parametrize(
    ("stage", "expected"), [(FailureStage.SOURCE, 1800.0), (FailureStage.DATABASE, None)]
)
def test_made_up_the_result_asks_for_a_retry_after_a_source_failure(
    stage: FailureStage, expected: float | None
) -> None:
    """The hint only. No run can reach it before step 3 adds error isolation."""
    failure = LeagueFailure(stage, "MadeUpError", SECRET)
    report = LeagueLinkReport(PL, 0, None, None, (), (), (), failure, 0.0)
    result = links_job_result([(report, LeagueCoverage(0, 0, 0))], retry_after_seconds=1800.0)
    assert result.retry_after_seconds == expected
    assert result.outcome is JobOutcome.FAILED
    assert SECRET not in json.dumps([dict(result.summary), result.errors])


# ---- the result, the factory, determinism --------------------------------------------------------


async def test_made_up_the_result_holds_counts_and_codes_only() -> None:
    repository, games = two_leagues()
    listed = games[PL]
    assert isinstance(listed, list)
    unknown = game("g-unknown", 1, 2).model_copy(update={"home_team_name": f"MADE UP {SECRET}"})
    listed.append(unknown)
    job, _ = handler(repository, games)
    result = await run(job)
    assert result.retry_after_seconds is None
    assert result.errors == ()
    assert all(type(value) is int for value in result.summary.values())
    text = json.dumps(dict(result.summary))
    for forbidden in ("MADE UP", SECRET, "Club", "g-unknown", "made-up", "m-", "g-", "http"):
        assert forbidden not in text
    codes = {key.split(".")[1] for key in result.summary}
    assert all(re.fullmatch(r"[a-z_]+", code) for code in codes)


async def test_made_up_the_same_fakes_and_clock_give_the_same_result() -> None:
    results = []
    for _ in range(2):
        repository, games = two_leagues(3)
        job, _ = handler(repository, games)
        results.append(await run(job))
    assert results[0] == results[1]


def test_the_factory_builds_the_handler_and_connects_to_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("the factory must not connect")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    repository = Repository()
    built = build_links_refresh_handler(
        database=repository,
        adapter=FakeAdapter({}, []),
        match_settings=MatchLinkSettings(),
        links_settings=LinksSettings(),
    )
    assert isinstance(built, LinksRefresh)
    assert repository.queries == Counter()


def test_the_factory_refuses_an_adapter_of_another_source() -> None:
    class Other(FakeAdapter):
        @property
        def source(self) -> Source:
            return Source.FLASHSCORE

    with pytest.raises(ValueError, match="365Scores only"):
        build_links_refresh_handler(database=Repository(), adapter=Other({}, []))
