"""The `link_fixtures` command (A18a step 3) on fakes: no database, no network.

All data is MADE UP unless a test says it reads the REAL samples (only READ; such a test skips
with a reason when one is absent). The decision rules themselves are tested by the A18a step 1
and 2 tests and are not repeated here.
"""

import itertools
import socket
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest

from fanfeed.config.settings import Settings
from fanfeed.db import match_links, repositories
from fanfeed.db.match_links import LinkCoverage, LinkWriteResult, StoredLinks
from fanfeed.db.repositories import Connection
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import (
    DatabaseError,
    DatabaseQueryError,
    SourceBlockedError,
    SourceEmptyResultError,
    SourceError,
    SourceFormatError,
    SourceTimeoutError,
)
from fanfeed.matching.alias_matcher import AliasMatcher, AliasRow
from fanfeed.matching.match_links import LinkCandidate
from fanfeed.pipeline.link_fixtures import REAL_LINK_HOOKS, LinkHooks
from fanfeed.pipeline.link_fixtures_command import (
    LEAGUE_KEYS,
    LinkWiring,
    main,
    today_at_source,
)
from fanfeed.pipeline.load_fixtures import FixturesAccess, StaticFixturesAccess
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from tests.fakes.link_connection import LinkConnection, as_link_connection
from tests.unit.match_link_real_helpers import (
    FIXTURES,
    fixture_hashes,
    flashscore_candidates,
    scores365_matcher,
)

PL, LL = LEAGUE_KEYS
SECRET = "MADE-UP-SECRET-MARKER-9c12"
MADE_UP_URL = f"postgresql://made_up_user:{SECRET}@made-up-host.invalid:5432/made_up_db"
ENVIRON = {"DATABASE_URL": MADE_UP_URL}
RUN_AT = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
KICKOFF = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)
TEAMS = ("Alpha", "Beta", "Gamma", "Delta", "Epsilon", "Zeta")
MATCHER = AliasMatcher(
    AliasRow(Source.SCORES365, f"MADE UP {name}", f"made-up-{name.lower()}") for name in TEAMS
)


def game(game_id: str, home: str, away: str, league: str = PL, hours: int = 0) -> FixtureRecord:
    return FixtureRecord(
        source=Source.SCORES365,
        fetched_at=RUN_AT,
        match_id=game_id,
        league_name=league,
        kickoff=KICKOFF + timedelta(hours=hours),
        home_team_name=f"MADE UP {home}",
        away_team_name=f"MADE UP {away}",
        status=MatchStatus.NOT_STARTED,
    )


def match(match_id: str, home: str, away: str, league: str = PL) -> LinkCandidate:
    return LinkCandidate(
        match_id,
        league,
        f"made-up-{home.lower()}",
        f"made-up-{away.lower()}",
        KICKOFF,
        MatchStatus.NOT_STARTED,
    )


Outcome = Sequence[FixtureRecord] | Exception


class FakeDayAdapter:
    def __init__(self, outcomes: dict[str, Outcome]) -> None:
        self.outcomes = outcomes
        self.calls: list[tuple[str | None, object]] = []
        self.closed = 0

    @property
    def source(self) -> Source:
        return Source.SCORES365

    async def fetch_fixtures(
        self, league_key: str | None = None, day: date | str | None = None
    ) -> ParseResult[FixtureRecord]:
        self.calls.append((league_key, day))
        outcome = self.outcomes[league_key or ""]
        if isinstance(outcome, Exception):
            raise outcome
        return ParseResult(
            source=Source.SCORES365,
            fetched_at=RUN_AT,
            records=tuple(outcome),
            body_sha256="0" * 64,
            skipped=0,
            warnings=(),
        )

    async def aclose(self) -> None:
        self.closed += 1


@dataclass
class Repository:
    """The link storage in memory, with the refusal rules of the real insert."""

    matches: list[LinkCandidate] = field(default_factory=list)
    links: dict[str, str] = field(default_factory=dict)  # game id -> match id
    writes: list[list[tuple[str, str]]] = field(default_factory=list)
    failing_leagues: set[str] = field(default_factory=set)
    refused: set[str] = field(default_factory=set)  # game ids the "database" refuses
    matcher: AliasMatcher = MATCHER

    def hooks(self) -> LinkHooks:
        async def load_matcher(conn: Connection) -> AliasMatcher:
            return self.matcher

        async def read_candidates(
            conn: Connection,
            source: Source,
            league_id: str,
            *,
            start: datetime,
            end: datetime,
            source_ids: Sequence[str],
        ) -> tuple[LinkCandidate, ...]:
            linked = {self.links[i] for i in source_ids if i in self.links}
            return tuple(
                m
                for m in self.matches
                if (m.league_key == league_id and start <= m.kickoff <= end) or m.match_id in linked
            )

        async def read_links(
            conn: Connection, source: Source, match_ids: Sequence[str], game_ids: Sequence[str]
        ) -> StoredLinks:
            found = {g: m for g, m in self.links.items() if g in game_ids or m in match_ids}
            return StoredLinks(found, {m: g for g, m in found.items()})

        async def add_links(
            conn: Connection, source: Source, links: Sequence[tuple[str, str]]
        ) -> LinkWriteResult:
            leagues = {m.match_id: m.league_key for m in self.matches}
            if any(leagues[match_id] in self.failing_leagues for _, match_id in links):
                raise DatabaseQueryError("made-up write failure")
            self.writes.append(list(links))
            new = {g: m for g, m in links if g not in self.refused}
            self.links.update(new)
            return LinkWriteResult(len(new), 0, tuple(g for g, _ in links if g in self.refused))

        async def read_coverage(
            conn: Connection, source: Source, league_ids: Sequence[str]
        ) -> tuple[LinkCoverage, ...]:
            return tuple(
                LinkCoverage(
                    key,
                    sum(m.league_key == key for m in self.matches),
                    sum(
                        m.league_key == key and m.match_id in self.links.values()
                        for m in self.matches
                    ),
                )
                for key in league_ids
            )

        return LinkHooks(load_matcher, read_candidates, read_links, add_links, read_coverage)


class FakeDatabase:
    def __init__(self, conn: Connection | None = None) -> None:
        self.conn = conn if conn is not None else cast(Connection, object())
        self.opened = 0
        self.closed = 0

    async def open(self) -> None:
        self.opened += 1

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[Connection]:
        yield self.conn

    async def close(self) -> None:
        self.closed += 1


class Session:
    def __init__(
        self,
        outcomes: dict[str, Outcome] | None = None,
        repository: Repository | None = None,
        *,
        hooks: LinkHooks | None = None,
        database: FakeDatabase | None = None,
        live: bool = True,
        now: datetime = RUN_AT,
    ) -> None:
        self.repository = repository if repository is not None else basic_repository()
        self.adapter = FakeDayAdapter(outcomes if outcomes is not None else basic_games())
        self.database = database if database is not None else FakeDatabase()
        self.databases_built = 0
        self.live_allowed = live
        self.out: list[str] = []
        self.err: list[str] = []
        ticks = itertools.count()
        self.wiring = LinkWiring(
            database_factory=self._database,
            live_access_factory=self._access,
            samples_dir=FIXTURES,
            hooks=hooks if hooks is not None else self.repository.hooks(),
            timer=lambda: float(next(ticks)),
            now=lambda: now,
        )

    def _database(self, settings: Settings) -> FakeDatabase:
        self.databases_built += 1
        return self.database

    def _access(self, settings: Settings) -> FixturesAccess:
        if not self.live_allowed:
            raise AssertionError("the live source side was built")
        return StaticFixturesAccess(self.adapter, self.adapter.aclose)

    def run(self, *argv: str, environ: dict[str, str] | None = None) -> int:
        env = ENVIRON if environ is None else environ
        return main(list(argv), env, self.out.append, self.err.append, self.wiring)

    @property
    def printed(self) -> str:
        return "\n".join(self.out)

    @property
    def everything(self) -> str:
        return "\n".join([*self.out, *self.err])


def basic_repository() -> Repository:
    return Repository([match("m-pl", "Alpha", "Beta"), match("m-ll", "Gamma", "Delta", LL)])


def basic_games() -> dict[str, Outcome]:
    return {PL: [game("101", "Alpha", "Beta")], LL: [game("201", "Gamma", "Delta", LL)]}


def test_made_up_a_run_links_and_a_second_run_writes_nothing() -> None:
    repository = basic_repository()
    first = Session(repository=repository)
    assert first.run() == 0
    assert repository.links == {"101": "m-pl", "201": "m-ll"}
    assert first.printed.count("linked new: 1") == 2
    assert f"{PL}: 1 matches, 1 linked to scores365" in first.printed
    assert first.printed.endswith("RESULT: OK (every requested league succeeded)")
    assert (first.database.opened, first.database.closed, first.adapter.closed) == (1, 1, 1)

    second = Session(repository=repository)
    assert second.run() == 0
    assert len(repository.writes) == 2  # both from the first run
    assert second.printed.count("linked new: 0   already linked (no_change): 1") == 2


def test_made_up_a_dry_run_prints_the_plan_and_writes_nothing() -> None:
    session = Session()
    assert session.run("--dry-run") == 0
    assert session.repository.writes == []
    assert session.repository.links == {}
    assert "would link: 1" in session.printed
    assert "would link game 101 -> match m-pl" in session.printed
    assert "Database now (nothing was written):" in session.printed
    assert f"{PL}: 1 matches, 0 linked to scores365" in session.printed


def test_made_up_one_request_per_league_for_today_in_the_source_time_zone() -> None:
    session = Session(now=datetime(2026, 12, 11, 20, 0, tzinfo=UTC))  # 01:30 on the 12th there
    assert session.run() == 0
    assert session.adapter.calls == [(PL, date(2026, 12, 12)), (LL, date(2026, 12, 12))]
    assert today_at_source(RUN_AT) == date(2026, 12, 11)


def test_made_up_one_league_only() -> None:
    session = Session()
    assert session.run("--league", LL) == 0
    assert [key for key, _ in session.adapter.calls] == [LL]
    assert session.repository.links == {"201": "m-ll"}


def test_made_up_a_league_without_games_reads_and_writes_nothing() -> None:
    session = Session({**basic_games(), PL: []})
    assert session.run() == 0
    assert "games read: 0" in session.printed
    assert session.repository.writes == [[("201", "m-ll")]]


@pytest.mark.parametrize(
    "error",
    [
        SourceBlockedError(Source.SCORES365, "made-up block", status=403),
        SourceTimeoutError(Source.SCORES365, "made-up timeout"),
        SourceFormatError(Source.SCORES365, "made-up changed format"),
        SourceEmptyResultError(Source.SCORES365, "made-up empty answer"),
    ],
    ids=["blocked", "timeout", "format", "empty"],
)
def test_made_up_a_source_error_fails_only_that_league(error: SourceError) -> None:
    session = Session({**basic_games(), PL: error})
    assert session.run() == 1
    assert f"League {PL} (day 2026-12-11): FAILED" in session.printed
    assert f"[source] {type(error).__name__}" in session.printed
    assert session.repository.links == {"201": "m-ll"}
    assert f"RESULT: FAILED (leagues that failed: {PL})" in session.printed


def test_made_up_a_failed_write_fails_only_that_league() -> None:
    repository = basic_repository()
    repository.failing_leagues = {PL}
    session = Session(repository=repository)
    assert session.run() == 1
    assert "[database] DatabaseQueryError: made-up write failure" in session.printed
    assert repository.links == {"201": "m-ll"}
    assert f"{PL}: 1 matches, 0 linked to scores365" in session.printed


@pytest.mark.parametrize(
    "argv", [("--league", "made-up-league"), ("--source", "flashscore"), ("--source", "made-up")]
)
def test_made_up_an_unknown_league_or_source_stops_before_anything_runs(
    argv: tuple[str, ...], capsys: pytest.CaptureFixture[str]
) -> None:
    session = Session()
    with pytest.raises(SystemExit) as stop:
        session.run(*argv)
    assert stop.value.code == 2
    assert argv[1] in capsys.readouterr().err
    assert (session.databases_built, session.adapter.calls) == (0, [])


def test_made_up_a_missing_database_url_is_a_clear_error() -> None:
    session = Session()
    assert session.run(environ={}) == 2
    assert "DATABASE_URL is not set" in session.everything
    assert (session.databases_built, session.adapter.calls) == (0, [])


def test_made_up_a_wrong_link_setting_is_a_usage_error() -> None:
    session = Session()
    environ = {**ENVIRON, "FANFEED_LINK_KICKOFF_WINDOW_MINUTES": "0"}
    assert session.run(environ=environ) == 2
    assert "FANFEED_LINK_KICKOFF_WINDOW_MINUTES" in session.everything
    assert SECRET not in session.everything
    assert session.databases_built == 0


@pytest.mark.parametrize(
    ("outcome", "code"),
    [
        (
            SourceBlockedError(
                Source.SCORES365,
                f"made-up block at https://made-up.invalid/games?key=1 and {MADE_UP_URL}",
                status=403,
            ),
            1,
        ),
        (RuntimeError(f"made-up crash with {SECRET} at {MADE_UP_URL}"), 1),
    ],
    ids=["source error", "crash"],
)
def test_made_up_no_url_or_secret_is_ever_printed(outcome: Exception, code: int) -> None:
    session = Session({**basic_games(), PL: outcome})
    assert session.run() == code
    for piece in (SECRET, "made-up-host.invalid", "made_up_user", "://", "Traceback"):
        assert piece not in session.everything, piece
    assert (session.database.closed, session.adapter.closed) == (1, 1)


def mixed_session(*argv: str) -> Session:
    """One game of every outcome in the Premier League."""
    repository = Repository(
        [
            match("m-new", "Alpha", "Beta"),
            match("m-kept", "Gamma", "Delta"),
            match("m-moved", "Epsilon", "Zeta"),
            match("m-late", "Alpha", "Gamma"),
            match("m-taken", "Beta", "Delta"),
        ],
        links={"2": "m-kept", "3": "m-moved", "900": "m-taken"},
    )
    games = [
        game("1", "Alpha", "Beta"),
        game("2", "Gamma", "Delta"),
        game("3", "Epsilon", "Zeta", hours=3),
        game("4", "Alpha", "Gamma", hours=2),
        game("5", "Beta", "Delta"),
        game("6", "Alpha", "Unheard"),
        game("7", "Zeta", "Alpha"),
    ]
    session = Session({PL: games, LL: []}, repository)
    assert session.run(*argv) == 0  # skips and conflicts are not a failure
    return session


def test_made_up_the_report_counts_equal_the_decisions_and_name_the_conflicts() -> None:
    session = mixed_session()
    text = session.printed
    assert "games read: 7" in text
    assert "linked new: 1   already linked (no_change): 1   conflicts: 2" in text
    assert "skipped: 3 (unknown_team: 1, kickoff_outside_window: 1, no_candidate: 1)" in text
    assert "unknown team, game 6: MADE UP Unheard" in text
    assert "game 4 | MADE UP Alpha v MADE UP Gamma | 120 minutes" in text
    assert "game 3 | MADE UP Epsilon v MADE UP Zeta | link_disagrees" in text
    assert "game 5 | MADE UP Beta v MADE UP Delta | match_already_linked" in text
    assert text.endswith("RESULT: OK, WITH 2 CONFLICTS (listed above)")
    assert session.repository.writes == [[("1", "m-new")]]
    assert f"{PL}: 5 matches, 4 linked to scores365" in text


def test_made_up_a_conflict_reported_by_the_database_is_printed_and_not_overwritten() -> None:
    repository = basic_repository()
    repository.refused = {"101"}
    session = Session(repository=repository)
    assert session.run() == 0
    assert "linked new: 0   already linked (no_change): 0   conflicts: 1" in session.printed
    assert "game 101 | MADE UP Alpha v MADE UP Beta | already linked in the database" in (
        session.printed
    )
    assert "101" not in repository.links
    assert "WITH 1 CONFLICTS" in session.printed


@pytest.mark.parametrize("games", [5, 400])
def test_made_up_the_real_hooks_send_a_constant_number_of_queries(games: int) -> None:
    """Per league: aliases, candidates, links, insert. Then ONE coverage read for the run."""
    pairs = [(f"H{n}", f"A{n}") for n in range(games)]
    names = [name for pair in pairs for name in pair]
    aliases = [
        {"source": "scores365", "alias": f"MADE UP {n}", "team_id": f"made-up-{n.lower()}"}
        for n in names
    ]
    rows = [
        {
            "id": f"m{n}",
            "league_id": PL,
            "home_team_id": f"made-up-{h.lower()}",
            "away_team_id": f"made-up-{a.lower()}",
            "kickoff": KICKOFF,
            "status": "not_started",
        }
        for n, (h, a) in enumerate(pairs)
    ]

    def answer(query: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        if query == match_links._GET_CANDIDATES:
            return rows
        if query == match_links._INSERT_LINKS:
            return [{"source_id": link["source_id"]} for link in params["links"].obj]
        return []

    class AliasAwareConnection(LinkConnection):
        def __init__(self) -> None:
            super().__init__(answer)
            self.alias_reads = 0

        @asynccontextmanager
        async def cursor(self, *, row_factory: object = None) -> AsyncIterator[Any]:
            async with super().cursor() as inner:
                owner = self

                class Cursor:
                    async def execute(self, query: str, params: object = None) -> None:
                        self.aliases = query == repositories._LIST_ALIASES
                        if self.aliases:
                            owner.alias_reads += 1
                        else:
                            await inner.execute(query, params)

                    async def fetchall(self) -> list[dict[str, Any]]:
                        return aliases if self.aliases else await inner.fetchall()

                yield Cursor()

    fake = AliasAwareConnection()
    database = FakeDatabase(as_link_connection(fake))
    listed = [game(str(n), h, a) for n, (h, a) in enumerate(pairs)]
    session = Session({PL: listed, LL: []}, hooks=REAL_LINK_HOOKS, database=database)
    assert session.run("--league", PL) == 0, session.everything
    assert f"linked new: {games}" in session.printed
    assert fake.alias_reads == 1
    assert len(fake.calls) == 4  # candidates, links, insert, coverage
    assert fake.transaction_log == ["begin", "commit"]


def test_made_up_a_failed_coverage_read_does_not_change_the_exit_code() -> None:
    repository = basic_repository()
    hooks = repository.hooks()

    async def broken(
        conn: Connection, source: Source, league_ids: Sequence[str]
    ) -> tuple[LinkCoverage, ...]:
        raise DatabaseError("made-up summary failure")

    session = Session(
        repository=repository,
        hooks=LinkHooks(
            hooks.load_matcher, hooks.read_candidates, hooks.read_links, hooks.add_links, broken
        ),
    )
    assert session.run() == 0
    assert "could not be read: DatabaseError: made-up summary failure" in session.printed


def test_made_up_the_live_source_side_makes_one_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    from fanfeed.pipeline.link_fixtures_command import build_live_access
    from fanfeed.sources import default_adapters

    seen: list[int] = []

    def capture(settings: Settings, inner: object) -> str:
        seen.append(settings.scores365_max_attempts)
        return "made-up registry"

    monkeypatch.setattr(default_adapters, "build_registry", capture)
    build_live_access(Settings())
    assert seen == [1]


# ---- the REAL samples --------------------------------------------------------------------------


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Refuse every connection except to this computer (the Windows event loop needs that)."""
    original = socket.socket.connect

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("the command reached the network")

    def connect(self: socket.socket, address: Any) -> None:
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "::1", "localhost"):
            refuse()
        original(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


async def real_repository() -> Repository:
    candidates = await flashscore_candidates()
    return Repository(list(candidates.matches), matcher=scores365_matcher())


def test_real_samples_replay_links_without_the_network_and_changes_no_sample(
    no_network: None,
) -> None:
    import asyncio

    repository = asyncio.run(real_repository(), loop_factory=asyncio.SelectorEventLoop)
    before = fixture_hashes()
    session = Session(repository=repository, live=False)
    environ = {**ENVIRON, "FANFEED_LINK_LOOKBACK_DAYS": "30"}
    assert session.run("--from-samples", environ=environ) == 0, session.everything
    text = session.printed
    assert "saved samples (no network)" in text
    # The newest saved day list that holds a game of each league.
    assert f"League {PL} (day 2026-11-29): DONE" in text
    assert f"League {LL} (day 2026-12-07): DONE" in text
    assert [len(batch) for batch in repository.writes] == [6, 1]
    assert fixture_hashes() == before


def test_real_samples_replay_needs_the_samples_folder(tmp_path: Path) -> None:
    session = Session(live=False)
    wiring = LinkWiring(
        database_factory=session.wiring.database_factory,
        samples_dir=tmp_path,
        hooks=session.wiring.hooks,
    )
    code = main(["--from-samples"], ENVIRON, session.out.append, session.err.append, wiring)
    assert code == 2
    assert "samples folder" in session.everything
    assert session.databases_built == 0
