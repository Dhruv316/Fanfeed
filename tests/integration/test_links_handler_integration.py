"""The link job HANDLER on a real PostgreSQL (A18b step 4).

Runs only when TEST_DATABASE_URL is set (see conftest.py). Every test starts from an empty
database after ALL migrations were applied twice, then loads the REAL Flashscore pages. The
handler is built by its factory and called through the runner's handler protocol. The A18a tests
of the command are not repeated; here its links are only the yardstick. MADE UP clock: see the kit.
The last test is a MEASUREMENT: run pytest with `-s` to see its numbers.
"""

import time
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import psycopg
import pytest
import structlog

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    SourceBlockedError,
    SourceCoolDownError,
    SourceEmptyResultError,
    SourceError,
    SourceFormatError,
    SourceTimeoutError,
)
from fanfeed.matching.match_link_flags import LinkFlagCode
from fanfeed.pipeline import link_fixtures_command as link_command
from fanfeed.scheduler.jobs import JobOutcome
from tests.flows.links_kit import (
    KEYS,
    LL,
    NOW,
    PASSWORD,
    PL,
    ROLE,
    Conn,
    GivenGames,
    Statements,
    coverage_part,
    empty_the_tables,
    everything,
    independent_coverage,
    links,
    load_real_fixtures_pages,
    older_rows,
    real_games,
    role_url,
    rows_of,
    run_handler,
    samples_unchanged,  # noqa: F401
    scalar,
    skip_without_real_samples,
)

pytestmark = pytest.mark.usefixtures("samples_unchanged")
REAL_COUNTS = {PL: 6, LL: 1}  # A18a step 4: the command links 6 + 1 of the same games
INDEX = "source_mappings_one_link_per_match"


@pytest.fixture(scope="module", autouse=True)
def clean_up_after_module(test_database_url: str) -> Iterator[None]:
    yield
    empty_the_tables(test_database_url)


@pytest.fixture
def loaded(migrated_twice: Conn, test_database_url: str) -> Conn:
    load_real_fixtures_pages(migrated_twice, test_database_url)
    return migrated_twice


def test_one_run_creates_the_links_of_the_command_with_the_right_teams(
    loaded: Conn, test_database_url: str
) -> None:
    out: list[str] = []
    code = link_command.main(
        ["--from-samples"],
        {"DATABASE_URL": test_database_url},
        out.append,
        out.append,
        link_command.LinkWiring(now=lambda: NOW),
    )
    assert code == 0, "\n".join(out)
    by_command = [row[:2] for row in links(loaded)]
    loaded.execute("DELETE FROM public.source_mappings WHERE source = 'scores365'")
    older = older_rows(loaded)

    result = run_handler(test_database_url)

    assert result.outcome is JobOutcome.OK and result.errors == ()
    assert result.retry_after_seconds is None
    assert [row[:2] for row in links(loaded)] == by_command
    assert len(by_command) == 7
    summary = result.summary
    for league, count in REAL_COUNTS.items():
        assert summary[f"{league}.games_read"] == count
        assert summary[f"{league}.linked_new"] == count
        assert summary[f"{league}.already_linked"] == 0
        assert summary[f"{league}.skipped"] == 0
        assert summary[f"{league}.conflicts"] == 0
    assert summary["total.linked_new"] == 7

    # An independent query: each link's match has the game's ORDERED team pair.
    games = {game.match_id: game for found in real_games().values() for game in found}
    pair_query = (
        "SELECT h.team_id, a.team_id FROM public.team_aliases AS h, public.team_aliases AS a "
        "WHERE h.source = 'scores365' AND h.alias = %s "
        "AND a.source = 'scores365' AND a.alias = %s"
    )
    for game_id, match_id, _xmin in links(loaded):
        game = games[game_id]
        wanted = rows_of(loaded, pair_query, (game.home_team_name, game.away_team_name))
        stored = rows_of(
            loaded,
            "SELECT home_team_id, away_team_id FROM public.matches WHERE id = %s",
            (match_id,),
        )
        assert stored == wanted and len(wanted) == 1
    assert older_rows(loaded) == older


@pytest.mark.parametrize("days", [7, 10])
def test_the_coverage_numbers_equal_a_count_from_the_database(
    loaded: Conn, test_database_url: str, days: int
) -> None:
    result = run_handler(test_database_url, horizon_days=days)
    expected = independent_coverage(loaded, NOW, days)
    assert coverage_part(result.summary) == expected
    assert expected[f"{PL}.coverage_linked"] > 0
    print(f"COVERAGE {days} days: {expected}")


def test_a_match_of_a_team_without_an_alias_is_counted_as_excluded(
    loaded: Conn, test_database_url: str
) -> None:
    team = scalar(
        loaded,
        "SELECT home_team_id FROM public.matches WHERE league_id = %s AND kickoff >= %s "
        "ORDER BY kickoff, id LIMIT 1",
        (LL, NOW),
    )
    # MADE UP state: this team loses its 365Scores aliases.
    loaded.execute(
        "DELETE FROM public.team_aliases WHERE source = 'scores365' AND team_id = %s", (team,)
    )
    result = run_handler(test_database_url)
    expected = independent_coverage(loaded, NOW)
    assert coverage_part(result.summary) == expected
    assert expected[f"{LL}.coverage_unknown_team"] >= 1


def test_a_second_identical_run_writes_nothing(
    loaded: Conn, test_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_handler(test_database_url)
    first = everything(loaded)
    statements = Statements(monkeypatch)

    result = run_handler(test_database_url)

    assert result.outcome is JobOutcome.OK
    for league, count in REAL_COUNTS.items():
        assert result.summary[f"{league}.linked_new"] == 0
        assert result.summary[f"{league}.already_linked"] == count
    assert everything(loaded) == first  # rows, row counts and every xmin
    assert statements.writes() == 0
    assert len(statements.texts) == 5  # 1 alias read, 2 candidate reads, 2 link reads


def test_a_made_up_second_game_of_a_linked_match_is_reported_and_changes_nothing(
    loaded: Conn, test_database_url: str
) -> None:
    run_handler(test_database_url)
    before = everything(loaded)
    games = real_games()
    made_up = games[LL][0].model_copy(update={"match_id": "999000001"})  # MADE UP game id
    with structlog.testing.capture_logs() as logged:
        result = run_handler(test_database_url, GivenGames({PL: games[PL], LL: (made_up,)}))
    assert result.outcome is JobOutcome.OK
    assert result.summary[f"{LL}.conflicts"] == 1
    assert result.summary[f"{LL}.flag_{LinkFlagCode.MATCH_ALREADY_LINKED.value}"] == 1
    assert result.summary[f"{LL}.linked_new"] == 0
    assert everything(loaded) == before
    assert any(line["event"] == "links_refresh_activity" for line in logged)


def test_a_stored_link_that_disagrees_is_reported_and_changes_nothing(
    loaded: Conn, test_database_url: str
) -> None:
    run_handler(test_database_url)
    game_id = real_games()[LL][0].match_id
    # MADE UP: the stored match is moved by 3 hours.
    loaded.execute(
        "UPDATE public.matches SET kickoff = kickoff + interval '3 hours' WHERE id = "
        "(SELECT match_id FROM public.source_mappings "
        "WHERE source = 'scores365' AND source_id = %s)",
        (game_id,),
    )
    before = everything(loaded)
    result = run_handler(test_database_url)
    assert result.outcome is JobOutcome.OK
    assert result.summary[f"{LL}.conflicts"] == 1
    assert result.summary[f"{LL}.flag_{LinkFlagCode.LINK_DISAGREES.value}"] == 1
    assert result.summary["total.conflicts"] == 1
    assert everything(loaded) == before


def source_error(kind: str) -> SourceError:
    """MADE UP typed errors of the 365Scores source."""
    source, text = Source.SCORES365, "made-up failure"
    if kind == "timeout":
        return SourceTimeoutError(source, text)
    if kind == "changed_format":
        return SourceFormatError(source, text)
    if kind == "empty":
        return SourceEmptyResultError(source, text)
    if kind == "blocked":
        return SourceBlockedError(source, text, status=403)
    return SourceCoolDownError(
        source, text, retry_at=NOW + timedelta(minutes=5), retry_after_seconds=300
    )


@pytest.mark.parametrize("kind", ["timeout", "changed_format", "empty"])
def test_a_failed_first_league_leaves_the_second_linked(
    loaded: Conn, test_database_url: str, kind: str
) -> None:
    games = real_games()
    error = source_error(kind)
    failing: dict[str, Any] = {PL: error, LL: games[LL]}
    result = run_handler(test_database_url, GivenGames(failing))

    assert result.outcome is JobOutcome.OK
    assert result.summary[f"{PL}.errors_{kind}"] == 1
    assert result.errors == (f"{PL}: {kind} ({type(error).__name__})",)
    assert result.retry_after_seconds == 1800
    assert result.summary[f"{LL}.linked_new"] == 1
    assert [row[0] for row in links(loaded)] == [games[LL][0].match_id]
    second_league = links(loaded)

    # A following normal run links the missing league and leaves the other one as it was.
    result = run_handler(test_database_url)
    assert result.retry_after_seconds is None
    assert result.summary[f"{PL}.linked_new"] == 6
    assert set(second_league) <= set(links(loaded))

    # With links stored for the first league, its failure touches none of them.
    before = everything(loaded)
    run_handler(test_database_url, GivenGames(failing))
    assert everything(loaded) == before


@pytest.mark.parametrize("kind", ["blocked", "cooldown"])
def test_a_block_stops_the_rest_of_the_run(loaded: Conn, test_database_url: str, kind: str) -> None:
    games = real_games()
    before = everything(loaded)
    adapter = GivenGames({PL: source_error(kind), LL: games[LL]})
    result = run_handler(test_database_url, adapter)

    assert adapter.calls == [PL]  # the second league was never asked for
    assert result.outcome is JobOutcome.FAILED
    assert result.summary[f"{PL}.errors_{kind}"] == 1
    assert result.summary[f"{LL}.skipped_error"] == 1
    assert result.retry_after_seconds == 1800
    assert everything(loaded) == before

    result = run_handler(test_database_url)
    assert result.outcome is JobOutcome.OK and result.summary["total.linked_new"] == 7


# ---- queries -----------------------------------------------------------------------------------


def made_up_batch(conn: Conn, league: str, size: int, first_id: int) -> tuple[Any, ...]:
    """MADE UP: `size` matches of one league, three hours apart, and one game for each. The
    teams and their names are the real ones."""
    teams = rows_of(
        conn,
        "SELECT DISTINCT ON (a.team_id) a.team_id, a.alias FROM public.team_aliases AS a "
        "JOIN public.matches AS m ON m.home_team_id = a.team_id "
        "WHERE a.source = 'scores365' AND m.league_id = %s ORDER BY a.team_id, a.alias",
        (league,),
    )
    assert len(teams) == 20
    pairs = [(h, a) for h in teams for a in teams if h != a]
    template = real_games()[league][0]
    games = []
    for number in range(size):
        (home_id, home), (away_id, away) = pairs[number % len(pairs)]
        kickoff = NOW + timedelta(hours=3 * number)
        conn.execute(
            "INSERT INTO public.matches "
            "(id, league_id, home_team_id, away_team_id, kickoff, status, source, updated_at) "
            "VALUES (%s, %s, %s, %s, %s, 'not_started', 'flashscore', %s)",
            (f"made-up-{league}-{number}", league, home_id, away_id, kickoff, NOW),
        )
        update = {
            "match_id": str(first_id + number),
            "home_team_name": home,
            "away_team_name": away,
            "kickoff": kickoff,
        }
        games.append(template.model_copy(update=update))
    return tuple(games)


# 1 alias read, and per league 1 candidate read, 1 link read and 1 insert.
QUERIES_PER_WRITING_RUN = 7


def test_the_queries_are_the_same_for_the_real_games_and_for_400_made_up_games(
    loaded: Conn, test_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    statements = Statements(monkeypatch)
    run_handler(test_database_url)
    real = len(statements.texts), statements.writes()

    # MADE UP: 400 matches and games per league replace the loaded ones.
    loaded.execute("DELETE FROM public.source_mappings")
    batch = {
        PL: made_up_batch(loaded, PL, 400, 900_000_000),
        LL: made_up_batch(loaded, LL, 400, 910_000_000),
    }
    loaded.execute("DELETE FROM public.matches WHERE id NOT LIKE 'made-up-%'")
    statements.texts.clear()
    result = run_handler(test_database_url, GivenGames(batch))

    assert result.summary["total.linked_new"] == 800
    assert (len(statements.texts), statements.writes()) == real
    assert real == (QUERIES_PER_WRITING_RUN, len(KEYS))  # one write transaction per league
    assert len({row[2] for row in links(loaded)}) == len(KEYS)


# ---- the database's own guard ------------------------------------------------------------------


def test_the_database_still_refuses_a_second_link_of_one_match(
    loaded: Conn, test_database_url: str
) -> None:
    older = older_rows(loaded)
    run_handler(test_database_url)
    before = everything(loaded)
    match_id = links(loaded)[0][1]
    with pytest.raises(psycopg.errors.UniqueViolation) as raised:
        loaded.execute(
            "INSERT INTO public.source_mappings (source, kind, source_id, match_id) "
            "VALUES ('scores365', 'match', '999000002', %s)",  # MADE UP game id
            (match_id,),
        )
    assert raised.value.diag.constraint_name == INDEX
    assert everything(loaded) == before
    assert older_rows(loaded) == older


# ---- secrets -----------------------------------------------------------------------------------


@pytest.fixture
def secret_url(loaded: Conn, test_database_url: str) -> Iterator[str]:
    yield from role_url(loaded, test_database_url)


def test_nothing_the_handler_gives_out_holds_the_database_url(
    loaded: Conn, secret_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with structlog.testing.capture_logs() as logged:
        ok = run_handler(secret_url)
        # A real database error on the SECOND league's save, whose own text (MADE UP trigger)
        # holds the URL.
        loaded.execute("DELETE FROM public.source_mappings WHERE source = 'scores365'")
        loaded.execute(
            "CREATE OR REPLACE FUNCTION public.made_up_refusal() RETURNS trigger "
            "LANGUAGE plpgsql AS $$ BEGIN "
            "IF (SELECT league_id FROM public.matches WHERE id = NEW.match_id) = 'la-liga' "
            f"THEN RAISE EXCEPTION 'made up: {secret_url}'; END IF; RETURN NEW; END $$"
        )
        loaded.execute(
            "CREATE TRIGGER made_up_refusal BEFORE INSERT ON public.source_mappings "
            "FOR EACH ROW EXECUTE FUNCTION public.made_up_refusal()"
        )
        try:
            refused = run_handler(secret_url)
        finally:
            loaded.execute("DROP FUNCTION public.made_up_refusal() CASCADE")

    assert ok.outcome is JobOutcome.OK
    assert refused.outcome is JobOutcome.FAILED and refused.retry_after_seconds is None
    assert refused.errors == ("link job failed: database error (DatabaseQueryError)",)
    assert len(links(loaded)) == 6  # the first league's save stays, the second wrote nothing
    captured = capsys.readouterr()
    shown = f"{ok!r} {refused!r} {logged!r} {captured.out} {captured.err}"
    assert "links_refresh_activity" in shown
    for secret in (secret_url, PASSWORD, ROLE, "postgresql://"):
        assert secret not in shown


def test_an_unreachable_database_does_not_show_the_url(
    capsys: pytest.CaptureFixture[str],
) -> None:
    skip_without_real_samples()
    # MADE UP address: port 1 of this computer, where nothing listens.
    url = f"postgresql://{ROLE}:{PASSWORD}@127.0.0.1:1/made_up_test_db"
    with structlog.testing.capture_logs() as logged:
        result = run_handler(url)
    assert result.outcome is JobOutcome.FAILED
    assert result.errors and "database error" in result.errors[0]
    captured = capsys.readouterr()
    shown = f"{result!r} {logged!r} {captured.out} {captured.err}"
    for secret in (url, PASSWORD, ROLE, "postgresql://"):
        assert secret not in shown


# ---- measurement -------------------------------------------------------------------------------


def test_measurement_of_the_handler_run(
    loaded: Conn, test_database_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """MEASUREMENT on the local database. Prints times; asserts only what the runs did."""
    lines = []
    for label in ("first run", "second run"):
        wall, cpu = time.perf_counter(), time.process_time()
        assert run_handler(test_database_url).outcome is JobOutcome.OK
        lines.append(
            f"MEASURED handler {label} (pool open and close included): "
            f"{(time.perf_counter() - wall) * 1000:.0f} ms wall, "
            f"{(time.process_time() - cpu) * 1000:.0f} ms CPU"
        )
    with capsys.disabled():
        print()
        print("\n".join(lines))
