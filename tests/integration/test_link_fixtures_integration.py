"""The 365Scores link run on a real PostgreSQL (A18a step 4).

Runs only when TEST_DATABASE_URL is set (see conftest.py). Each test starts from an empty database
to which ALL migrations were applied TWICE (`migrated_twice`), then loads the REAL Flashscore
pages with the A08b command (replay). The 365Scores games come from the REAL saved day lists
(read only). Anything changed or invented here is labeled MADE UP. Nothing reaches the network.

Not repeated here: the A08 team and alias tests, the A08b load tests, the A18 alias tests.
The clock is fixed: the samples are old, and the candidate window is counted from "now".
The last test is a MEASUREMENT: run pytest with `-s` to see its numbers.
"""

import asyncio
import hashlib
import time
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from contextlib import suppress
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, LiteralString
from urllib.parse import urlsplit

import psycopg
import pytest
from psycopg import sql

from fanfeed.config.match_link import MatchLinkSettings
from fanfeed.config.settings import Settings
from fanfeed.db.migrate import apply_migrations
from fanfeed.db.pool import Database
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import SourceBlockedError
from fanfeed.matching.alias_loader import load_alias_matcher
from fanfeed.matching.alias_matcher import AliasMatcher
from fanfeed.matching.match_link_flags import LinkAction, LinkFlagCode
from fanfeed.matching.match_links import LinkCandidate, decide_match_links
from fanfeed.pipeline import link_fixtures_command as link_command
from fanfeed.pipeline import load_fixtures_command as load_command
from fanfeed.pipeline.link_fixtures import REAL_LINK_HOOKS, LinkHooks, link_fixtures
from fanfeed.pipeline.load_fixtures import FixturesAccess, LoadMode, StaticFixturesAccess
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.scores365.fixtures_adapter import Scores365FixturesAdapter

Conn = psycopg.Connection[Any]
Run = tuple[int, str, str]
Rows = list[tuple[Any, ...]]

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
MIGRATIONS_DIR = ROOT / "supabase" / "migrations"
PL, LL = "premier-league", "la-liga"
KEYS = (PL, LL)
INDEX = "source_mappings_one_link_per_match"
# A day after the first list and a week before the second: both are inside the default window.
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
DAY_LISTS = {
    "live_list_na_20261129-092659.json": date(2026, 11, 29),
    "fixtures_na_20261211-103835.json": date(2026, 12, 7),
}
# What `--from-samples` replays: the newest saved list that holds a game of the league.
REPLAYED = {PL: "live_list_na_20261129-092659.json", LL: "fixtures_na_20261211-103835.json"}
FLASHSCORE_PAGES = ("fixtures_na_20261129-091451.html", "fixtures_na_20261130-202219.html")


def sample_hashes() -> dict[Path, str]:
    return {
        path: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(FIXTURES.rglob("*"))
        if path.is_file()
    }


@pytest.fixture(scope="module", autouse=True)
def samples_unchanged() -> Iterator[None]:
    before = sample_hashes()
    yield
    assert sample_hashes() == before


@pytest.fixture(scope="module", autouse=True)
def clean_up_after_module(test_database_url: str) -> Iterator[None]:
    """Every test starts from an empty database; this empties the rows of the LAST test too."""
    yield
    with psycopg.connect(test_database_url, autocommit=True) as connection:
        if scalar(connection, "SELECT to_regclass('public.source_mappings') IS NOT NULL"):
            connection.execute("DELETE FROM public.source_mappings")
            connection.execute("DELETE FROM public.matches")


def scalar(conn: Conn, query: LiteralString, params: tuple[Any, ...] = ()) -> Any:
    row = conn.execute(query, params).fetchone()
    assert row is not None
    return row[0]


def skip_without_real_samples() -> None:
    wanted = [FIXTURES / "flashscore" / name for name in (*FLASHSCORE_PAGES, "_notes.md")]
    wanted += [FIXTURES / "scores365" / name for name in (*DAY_LISTS, "_notes.md")]
    for path in wanted:
        if not path.is_file():
            pytest.skip(f"real sample file {path.parent.name}/{path.name} is not in the project")


@pytest.fixture
def loaded(migrated_twice: Conn, test_database_url: str) -> Conn:
    """Teams, aliases, 230 matches and their Flashscore links, as the A08b replay makes them."""
    skip_without_real_samples()
    out: list[str] = []
    environ = {"DATABASE_URL": test_database_url}
    code = load_command.main(["--from-samples"], environ, out=out.append, err=out.append)
    assert code == 0, "\n".join(out)
    assert scalar(migrated_twice, "SELECT count(*) FROM public.matches") == 230
    return migrated_twice


def link(
    url: str,
    *argv: str,
    live: FixturesAccess | None = None,
    hooks: LinkHooks = REAL_LINK_HOOKS,
) -> Run:
    """Run the command logic. `live` replaces the live source side (then: no --from-samples)."""
    out: list[str] = []
    err: list[str] = []
    wiring = link_command.LinkWiring(now=lambda: NOW, hooks=hooks)
    if live is None:
        argv = ("--from-samples", *argv)
    else:
        wiring = replace(wiring, live_access_factory=lambda _settings: live)
    code = link_command.main(list(argv), {"DATABASE_URL": url}, out.append, err.append, wiring)
    return code, "\n".join(out), "\n".join(err)


def league_block(text: str, league: str) -> str:
    return text.split(f"League {league} ")[1].split("\n\n")[0]


async def sample_games(name: str, league: str) -> tuple[FixtureRecord, ...]:
    replay = ReplayFetcher(FIXTURES, Source.SCORES365, ReplaySelection(file_name=name))
    try:
        adapter = Scores365FixturesAdapter(replay)
        return tuple((await adapter.fetch_fixtures(league, DAY_LISTS[name])).records)
    finally:
        await replay.aclose()


def real_games(league: str) -> tuple[FixtureRecord, ...]:
    return asyncio.run(sample_games(REPLAYED[league], league))


class GivenGames:
    """A 365Scores day list made of the records given to it, or of the error given to it."""

    def __init__(self, outcomes: Mapping[str, Sequence[FixtureRecord] | Exception]) -> None:
        self.outcomes = outcomes

    @property
    def source(self) -> Source:
        return Source.SCORES365

    async def fetch_fixtures(
        self, league_key: str | None = None, day: date | str | None = None
    ) -> ParseResult[FixtureRecord]:
        outcome = self.outcomes[league_key or ""]
        if isinstance(outcome, Exception):
            raise outcome
        return ParseResult(
            source=Source.SCORES365,
            fetched_at=outcome[0].fetched_at if outcome else NOW,
            body_sha256="0" * 64,
            records=tuple(outcome),
            skipped=0,
            warnings=(),
        )


def given(pl: Sequence[FixtureRecord] | Exception, ll: Sequence[FixtureRecord] | Exception) -> Any:
    return StaticFixturesAccess(GivenGames({PL: pl, LL: ll}))


def table(conn: Conn, query: LiteralString) -> Rows:
    return conn.execute(query).fetchall()


def scores365_links(conn: Conn) -> Rows:
    return table(
        conn,
        "SELECT source_id, match_id, xmin::text FROM public.source_mappings "
        "WHERE source = 'scores365' AND kind = 'match' ORDER BY source_id",
    )


def matches(conn: Conn) -> Rows:
    return table(conn, "SELECT m.*, m.xmin::text FROM public.matches AS m ORDER BY m.id")


def older_rows(conn: Conn) -> tuple[Rows, Rows, Rows]:
    """What a link run must never touch: Flashscore links, teams and every alias."""
    return (
        table(
            conn,
            "SELECT source, kind, source_id, match_id, xmin::text FROM public.source_mappings "
            "WHERE source = 'flashscore' ORDER BY kind, source_id",
        ),
        table(conn, "SELECT id, name, xmin::text FROM public.teams ORDER BY id"),
        table(
            conn,
            "SELECT source, alias, team_id, xmin::text FROM public.team_aliases "
            "ORDER BY source, alias",
        ),
    )


def everything(conn: Conn) -> tuple[Rows, Rows, tuple[Rows, Rows, Rows]]:
    return matches(conn), scores365_links(conn), older_rows(conn)


def linked_match_of(conn: Conn, game_id: str) -> str:
    return str(
        scalar(
            conn,
            "SELECT match_id FROM public.source_mappings "
            "WHERE source = 'scores365' AND source_id = %s",
            (game_id,),
        )
    )


def test_migrations_applied_again_write_nothing(
    migrated_twice: Conn, test_database_url: str
) -> None:
    query: LiteralString = (
        "SELECT version, checksum, xmin::text FROM fanfeed_internal.applied_migrations "
        "ORDER BY version"
    )
    index: LiteralString = "SELECT oid::text, xmin::text FROM pg_class WHERE relname = %s"
    before = table(migrated_twice, query)
    index_before = migrated_twice.execute(index, (INDEX,)).fetchall()
    said: list[str] = []
    applied = apply_migrations(
        test_database_url, MIGRATIONS_DIR, connect_timeout_seconds=5, say=said.append
    )
    assert applied == 0
    assert "Nothing to apply. The database is up to date." in said
    assert len(before) == len(list(MIGRATIONS_DIR.glob("*.sql")))
    assert table(migrated_twice, query) == before
    assert len(index_before) == 1
    assert migrated_twice.execute(index, (INDEX,)).fetchall() == index_before


def test_real_link_run_links_the_real_games_to_the_right_matches(
    loaded: Conn, test_database_url: str
) -> None:
    older = older_rows(loaded)
    before = matches(loaded)
    code, text, err = link(test_database_url)
    assert (code, err) == (0, "")
    assert "RESULT: OK (every requested league succeeded)" in text

    expected = {PL: 6, LL: 1}
    for league, count in expected.items():
        block = league_block(text, league)
        assert f"games read: {count}\n" in block
        assert f"linked new: {count}   already linked (no_change): 0   conflicts: 0" in block
        assert "skipped: 0" in block
        # The printed summary equals counts made here, straight from the tables.
        total = scalar(
            loaded, "SELECT count(*) FROM public.matches WHERE league_id = %s", (league,)
        )
        linked = scalar(
            loaded,
            "SELECT count(*) FROM public.matches AS m WHERE m.league_id = %s AND EXISTS "
            "(SELECT 1 FROM public.source_mappings AS s WHERE s.match_id = m.id "
            "AND s.source = 'scores365' AND s.kind = 'match')",
            (league,),
        )
        assert linked == count
        assert f"  {league}: {total} matches, {linked} linked to scores365" in text

    # Independent check of every link: the game's own names -> aliases -> team ids of the match.
    games = {game.match_id: game for league in KEYS for game in real_games(league)}
    rows = scores365_links(loaded)
    assert {row[0] for row in rows} == set(games)
    team_of: LiteralString = (
        "SELECT team_id FROM public.team_aliases WHERE source = 'scores365' AND alias = %s"
    )
    for game_id, match_id, _xmin in rows:
        game = games[game_id]
        row = loaded.execute(
            "SELECT league_id, home_team_id, away_team_id, kickoff FROM public.matches "
            "WHERE id = %s",
            (match_id,),
        ).fetchone()
        assert row is not None
        assert row[0] == game.league_name
        assert row[1] == scalar(loaded, team_of, (game.home_team_name,))
        assert row[2] == scalar(loaded, team_of, (game.away_team_name,))
        assert abs(row[3] - game.kickoff) <= timedelta(minutes=90)
        flashscore = scalar(
            loaded,
            "SELECT count(*) FROM public.source_mappings "
            "WHERE source = 'flashscore' AND kind = 'match' AND match_id = %s",
            (match_id,),
        )
        assert flashscore == 1
    # One write transaction per league: the rows of a league share one row version.
    assert len({row[2] for row in rows}) == 2
    assert older_rows(loaded) == older
    assert matches(loaded) == before


def test_the_day_lists_give_the_numbers_of_the_step_2_overlap_report(
    loaded: Conn, test_database_url: str
) -> None:
    """Step 2 read BOTH day lists. One command run replays one list per league, so here the
    same run function is called once per list, in dry-run."""
    before = everything(loaded)
    totals = {league: [0, 0, 0] for league in KEYS}  # games read, would link, no_candidate

    async def run(name: str) -> None:
        replay = ReplayFetcher(FIXTURES, Source.SCORES365, ReplaySelection(file_name=name))
        database = Database(Settings(database_url=test_database_url))
        await database.open()
        result = await link_fixtures(
            KEYS,
            database,
            StaticFixturesAccess(Scores365FixturesAdapter(replay), replay.aclose),
            days=dict.fromkeys(KEYS, DAY_LISTS[name]),
            mode=LoadMode.DRY_RUN,
            now=NOW,
            settings=MatchLinkSettings(),
        )
        assert result.succeeded
        for report in result.leagues:
            found = totals[report.league_key]
            found[0] += report.games_read
            found[1] += report.count(LinkAction.LINK)
            found[2] += report.flag_count(LinkFlagCode.NO_CANDIDATE)
            others = set(LinkFlagCode) - {LinkFlagCode.NO_CANDIDATE}
            assert all(report.flag_count(code) == 0 for code in others)

    for name in DAY_LISTS:
        asyncio.run(run(name), loop_factory=asyncio.SelectorEventLoop)
    assert totals == {PL: [6, 6, 0], LL: [5, 1, 4]}
    assert everything(loaded) == before


def test_a_second_identical_run_writes_nothing(loaded: Conn, test_database_url: str) -> None:
    assert link(test_database_url)[0] == 0
    first = everything(loaded)
    assert len(first[1]) == 7
    code, text, err = link(test_database_url)
    assert (code, err) == (0, "")
    for league, count in {PL: 6, LL: 1}.items():
        assert f"linked new: 0   already linked (no_change): {count}" in league_block(text, league)
    assert everything(loaded) == first  # row counts and every xmin


def test_a_second_game_id_for_a_linked_match_is_a_conflict(
    loaded: Conn, test_database_url: str
) -> None:
    assert link(test_database_url)[0] == 0
    before = everything(loaded)
    real = real_games(LL)[0]
    made_up = real.model_copy(update={"match_id": "999000001"})  # MADE UP game id
    code, text, err = link(test_database_url, live=given((), (made_up,)))
    assert (code, err) == (0, "")
    block = league_block(text, LL)
    assert "linked new: 0   already linked (no_change): 0   conflicts: 1" in block
    assert f"game 999000001 | {real.home_team_name} v {real.away_team_name} | " in block
    assert "match_already_linked" in block
    assert "RESULT: OK, WITH 1 CONFLICTS" in text
    assert everything(loaded) == before


def test_a_stored_link_that_disagrees_changes_nothing(loaded: Conn, test_database_url: str) -> None:
    assert link(test_database_url)[0] == 0
    game_id = real_games(LL)[0].match_id
    match_id = linked_match_of(loaded, game_id)
    # MADE UP: the stored match is moved by 3 hours.
    loaded.execute(
        "UPDATE public.matches SET kickoff = kickoff + interval '3 hours' WHERE id = %s",
        (match_id,),
    )
    before = everything(loaded)
    code, text, err = link(test_database_url)
    assert (code, err) == (0, "")
    block = league_block(text, LL)
    assert "conflicts: 1" in block
    assert f"game {game_id} | " in block and "link_disagrees" in block
    assert everything(loaded) == before


def test_the_database_refuses_a_second_link_of_one_match(
    loaded: Conn, test_database_url: str
) -> None:
    older = older_rows(loaded)
    assert link(test_database_url)[0] == 0
    game_id = real_games(LL)[0].match_id
    match_id = linked_match_of(loaded, game_id)
    before = everything(loaded)
    with pytest.raises(psycopg.errors.UniqueViolation) as raised:
        loaded.execute(
            "INSERT INTO public.source_mappings (source, kind, source_id, match_id) "
            "VALUES ('scores365', 'match', '999000002', %s)",  # MADE UP game id
            (match_id,),
        )
    assert raised.value.diag.constraint_name == INDEX
    assert everything(loaded) == before
    assert older_rows(loaded) == older


def test_dry_run_prints_the_plan_and_writes_nothing(loaded: Conn, test_database_url: str) -> None:
    before = everything(loaded)
    code, text, err = link(test_database_url, "--dry-run")
    assert (code, err) == (0, "")
    assert "DRY RUN (nothing is written)" in text
    for league, count in {PL: 6, LL: 1}.items():
        block = league_block(text, league)
        assert f"would link: {count} " in block
        assert block.count("would link game ") == count
        assert f"  {league}: " in text
    assert "0 linked to scores365" in text
    assert everything(loaded) == before


def test_one_failed_league_does_not_stop_the_other(loaded: Conn, test_database_url: str) -> None:
    blocked = SourceBlockedError(Source.SCORES365, "made-up block", status=403)
    code, text, err = link(test_database_url, live=given(blocked, real_games(LL)))
    assert (code, err) == (1, "")
    assert "FAILED. Nothing was written" in league_block(text, PL)
    assert "SourceBlockedError" in league_block(text, PL)
    assert "linked new: 1 " in league_block(text, LL)
    assert f"RESULT: FAILED (leagues that failed: {PL})" in text
    assert [row[0] for row in scores365_links(loaded)] == [real_games(LL)[0].match_id]
    assert f"  {PL}: 110 matches, 0 linked to scores365" in text
    assert f"  {LL}: 120 matches, 1 linked to scores365" in text


# ---- queries -----------------------------------------------------------------------------------


class Counter:
    """Statements run through `psycopg.AsyncCursor.execute` (the empty health check is not one)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.total = 0
        original = psycopg.AsyncCursor.execute

        async def counting(cursor: Any, query: Any, *args: Any, **kwargs: Any) -> Any:
            if query:
                self.total += 1
            return await original(cursor, query, *args, **kwargs)

        monkeypatch.setattr(psycopg.AsyncCursor, "execute", counting)
        self.operations: list[tuple[str, int]] = []

    def hooks(self) -> LinkHooks:
        def wrap(name: str, real: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
            async def counted(*args: Any, **kwargs: Any) -> Any:
                start = self.total
                result = await real(*args, **kwargs)
                self.operations.append((name, self.total - start))
                return result

            return counted

        return LinkHooks(
            load_matcher=wrap("aliases", REAL_LINK_HOOKS.load_matcher),
            read_candidates=wrap("candidates", REAL_LINK_HOOKS.read_candidates),
            read_links=wrap("links", REAL_LINK_HOOKS.read_links),
            add_links=wrap("write", REAL_LINK_HOOKS.add_links),
            read_coverage=wrap("summary", REAL_LINK_HOOKS.read_coverage),
        )


PER_LEAGUE = [("aliases", 1), ("candidates", 1), ("links", 1), ("write", 1)]


def test_the_queries_of_the_real_run_stay_constant(
    loaded: Conn, test_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    counter = Counter(monkeypatch)
    assert link(test_database_url, hooks=counter.hooks())[0] == 0
    assert counter.operations == [*PER_LEAGUE, *PER_LEAGUE, ("summary", 1)]
    assert counter.total == 9  # nothing runs outside the counted operations


def made_up_batch(conn: Conn, size: int) -> tuple[FixtureRecord, ...]:
    """MADE UP: `size` Premier League matches, three hours apart, and one game for each. The
    teams and their names are the real ones."""
    pairs: list[tuple[str, str, str, str]] = []
    teams = table(
        conn,
        "SELECT a.team_id, a.alias FROM public.team_aliases AS a WHERE a.source = 'scores365' "
        "AND a.team_id IN (SELECT home_team_id FROM public.matches "
        "WHERE league_id = 'premier-league') ORDER BY a.alias",
    )
    assert len(teams) == 20
    for home_id, home in teams:
        pairs.extend((home_id, away_id, home, away) for away_id, away in teams if away != home)
    conn.execute("DELETE FROM public.source_mappings")
    conn.execute("DELETE FROM public.matches")
    template = real_games(PL)[0]
    games = []
    for number in range(size):
        home_id, away_id, home, away = pairs[number % len(pairs)]
        kickoff = NOW + timedelta(hours=3 * number)
        conn.execute(
            "INSERT INTO public.matches "
            "(id, league_id, home_team_id, away_team_id, kickoff, status, source, updated_at) "
            "VALUES (%s, 'premier-league', %s, %s, %s, 'not_started', 'flashscore', %s)",
            (f"made-up-{number}", home_id, away_id, kickoff, NOW),
        )
        games.append(
            template.model_copy(
                update={
                    "match_id": str(900_000_000 + number),
                    "home_team_name": home,
                    "away_team_name": away,
                    "kickoff": kickoff,
                }
            )
        )
    return tuple(games)


def test_the_queries_of_400_made_up_games_stay_constant(
    loaded: Conn, test_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    games = made_up_batch(loaded, 400)
    counter = Counter(monkeypatch)
    code, text, err = link(
        test_database_url, "--league", PL, live=given(games, ()), hooks=counter.hooks()
    )
    assert (code, err) == (0, "")
    assert "linked new: 400 " in text
    assert counter.operations == [*PER_LEAGUE, ("summary", 1)]
    assert counter.total == 5
    assert len(scores365_links(loaded)) == 400


# ---- secrets -----------------------------------------------------------------------------------

ROLE = "fanfeed_link_secret_check"
PASSWORD = "MadeUpSecretPw5821"


@pytest.fixture
def secret_url(loaded: Conn, test_database_url: str) -> Iterator[str]:
    """The test database reached as a temporary role whose password is MADE UP and recognizable.
    Needs a test user that may create roles (the `postgres` user of the Docker image may)."""
    loaded.execute("DROP ROLE IF EXISTS fanfeed_link_secret_check")
    loaded.execute("CREATE ROLE fanfeed_link_secret_check LOGIN PASSWORD 'MadeUpSecretPw5821'")
    # Membership gives the role the rights of the table owner.
    owner = sql.Identifier(scalar(loaded, "SELECT current_user"))
    loaded.execute(sql.SQL("GRANT {} TO fanfeed_link_secret_check").format(owner))
    parts = urlsplit(test_database_url)
    host = parts.netloc.rsplit("@", 1)[-1]
    try:
        yield parts._replace(netloc=f"{ROLE}:{PASSWORD}@{host}").geturl()
    finally:
        with suppress(psycopg.Error):
            loaded.execute("DROP ROLE fanfeed_link_secret_check")


def assert_no_secret(url: str, run: Run) -> None:
    shown = run[1] + "\n" + run[2]
    for secret in (url, PASSWORD, ROLE, "postgresql://"):
        assert secret not in shown


def test_no_output_holds_the_database_url(loaded: Conn, secret_url: str) -> None:
    for argv in (("--dry-run",), ()):
        run = link(secret_url, *argv)
        assert run[0] == 0
        assert_no_secret(secret_url, run)
    # A real database error, whose own message (MADE UP trigger) holds the URL.
    loaded.execute("DELETE FROM public.source_mappings WHERE source = 'scores365'")
    loaded.execute(
        "CREATE OR REPLACE FUNCTION public.made_up_refusal() RETURNS trigger LANGUAGE plpgsql "
        f"AS $$ BEGIN RAISE EXCEPTION 'made up: {secret_url}'; END $$"
    )
    loaded.execute(
        "CREATE TRIGGER made_up_refusal BEFORE INSERT ON public.source_mappings "
        "FOR EACH ROW EXECUTE FUNCTION public.made_up_refusal()"
    )
    try:
        run = link(secret_url)
        assert run[0] == 1
        assert "[database]" in run[1]
        assert_no_secret(secret_url, run)
    finally:
        loaded.execute("DROP FUNCTION public.made_up_refusal() CASCADE")


def test_an_unreachable_database_does_not_print_the_url() -> None:
    skip_without_real_samples()
    # MADE UP address: port 1 of this computer, where nothing listens.
    url = f"postgresql://{ROLE}:{PASSWORD}@127.0.0.1:1/made_up_test_db"
    run = link(url)
    assert run[0] == 1
    assert_no_secret(url, run)


# ---- measurement -------------------------------------------------------------------------------


def test_measurement_of_the_link_run(
    loaded: Conn, test_database_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """MEASUREMENT. Prints times; asserts only that the runs did what they should."""
    lines = []
    for label in ("first run", "second run"):
        started = time.perf_counter()
        assert link(test_database_url)[0] == 0
        lines.append(f"MEASURED replay link {label}: {time.perf_counter() - started:.3f} s")

    games = made_up_batch(loaded, 400)
    matcher: list[AliasMatcher] = []

    async def read_matcher() -> None:
        database = Database(Settings(database_url=test_database_url))
        await database.open()
        try:
            async with database.connection() as conn:
                matcher.append(await load_alias_matcher(conn))
        finally:
            await database.close()

    asyncio.run(read_matcher(), loop_factory=asyncio.SelectorEventLoop)
    candidates = tuple(
        LinkCandidate(row[0], row[1], row[2], row[3], row[4], MatchStatus(row[5]))
        for row in table(
            loaded,
            "SELECT id, league_id, home_team_id, away_team_id, kickoff, status FROM public.matches",
        )
    )
    times = []
    for _ in range(5):
        started = time.perf_counter()
        result = decide_match_links(
            games,
            league_key=PL,
            matcher=matcher[0],
            candidates=candidates,
            links_by_game={},
            links_by_match={},
            settings=MatchLinkSettings(),
        )
        times.append((time.perf_counter() - started) * 1000)
        assert result.action_counts[LinkAction.LINK] == 400
    lines.append(
        f"MEASURED decide_match_links, 400 games x 400 candidates: "
        f"{min(times):.1f} to {max(times):.1f} ms in 5 runs"
    )
    with capsys.disabled():
        print()
        print("\n".join(lines))
