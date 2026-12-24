"""The `match_events` table against a real PostgreSQL (A14c step 1).

Runs only when TEST_DATABASE_URL is set (see conftest.py). Each test starts from an empty database
to which ALL real migrations are applied. Every rejection is its own test and names the
constraint that must reject the row.

Three kinds of data, each marked:
- MADE UP: the events, players, teams, matches and keys of the hand-built cases. Teams and
  matches are made with the same helper style as `test_migrations_integration.py`.
- REAL: the finished match Atletico Madrid v Real Betis in `tests/fixtures/flashscore` and
  `tests/fixtures/scores365` (read only, parsed by the real parsers, keyed by the real A14 key
  function). Only the INTERNAL match and team ids are made up. A test that needs them skips with
  a reason when a sample is absent, and a module check proves that no sample file changed.
- The shape of the MADE UP valid cases is copied from real events of that match, see the
  docstrings of the accept tests.
"""

import hashlib
import json
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, LiteralString

import psycopg
import psycopg.errors
import pytest

from fanfeed.db.migrate import apply_migrations, discover_migrations
from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.events_parser import parse_match_events
from fanfeed.sources.records import CardRecord, EventRecord, GoalRecord, SubstitutionRecord
from fanfeed.sources.scores365.events_parser import parse_scores365_match_events
from fanfeed.validate.event_identity import event_dedupe_key, event_dedupe_keys
from fanfeed.validate.event_update_types import MatchContext

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = ROOT / "supabase" / "migrations"
FIXTURES = ROOT / "tests" / "fixtures"
FLASHSCORE_SAMPLE = FIXTURES / "flashscore" / "lineups_finished_20261207-105333.json"
SCORES365_SAMPLE = FIXTURES / "scores365" / "match_detail_finished_20261211-103835.json"
Conn = psycopg.Connection[Any]

# The columns the real migration must create: name -> (information_schema type, nullable).
EXPECTED_COLUMNS = {
    "id": ("text", False),
    "match_id": ("text", False),
    "type": ("text", False),
    "minute": ("integer", False),
    "added_time": ("integer", True),
    "team_id": ("text", False),
    "player_name": ("text", True),
    "assist_player_name": ("text", True),
    "colour": ("text", True),
    "player_on_name": ("text", True),
    "player_off_name": ("text", True),
    "status": ("text", False),
    "voided_at": ("timestamp with time zone", True),
    "source": ("text", False),
    "dedupe_key": ("text", False),
    "source_event_id": ("text", True),
    "raw_kind": ("text", True),
    "created_at": ("timestamp with time zone", False),
    "updated_at": ("timestamp with time zone", False),
}
EXPECTED_CONSTRAINTS = {
    "match_events_pkey",
    "match_events_match_id_fkey",
    "match_events_team_id_fkey",
    "match_events_match_key_unique",
    "match_events_id_not_blank",
    "match_events_type_valid",
    "match_events_status_valid",
    "match_events_source_valid",
    "match_events_colour_valid",
    "match_events_minute_not_negative",
    "match_events_added_time_positive",
    "match_events_voided_at_matches_status",
    "match_events_dedupe_key_clean",
    "match_events_text_clean",
    "match_events_player_by_type",
    "match_events_assist_only_goal",
    "match_events_colour_by_type",
    "match_events_player_on_by_type",
    "match_events_player_off_by_type",
    "match_events_assist_not_scorer",
    "match_events_players_differ",
}
UPDATED = datetime(2030, 1, 1, 10, 0, tzinfo=UTC)
FETCHED_AT = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)


def quiet(_line: str) -> None:
    return None


def lit(text: str) -> LiteralString:
    """psycopg wants literal SQL. The text here is fixed in this file or our own migration."""
    return text


def scalar(conn: Conn, query: LiteralString, params: Any = None) -> Any:
    row = conn.execute(query, params).fetchone()
    assert row is not None
    return row[0]


def hash_samples() -> dict[str, str]:
    """SHA-256 of every file under tests/fixtures, keyed by its path."""
    return {
        path.relative_to(FIXTURES).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(FIXTURES.rglob("*"))
        if path.is_file()
    }


@pytest.fixture(scope="module", autouse=True)
def samples_stay_unchanged() -> Iterator[None]:
    """No test in this module may change a real sample (hashes before and after)."""
    if not FIXTURES.is_dir():
        pytest.skip("tests/fixtures is absent, so there are no samples to protect")
    before = hash_samples()
    yield
    assert hash_samples() == before


# ---- MADE UP rows -----------------------------------------------------------------------------


def add_two_teams_and_two_matches(conn: Conn) -> None:
    """MADE UP teams t-a and t-b and two matches m-1 and m-2 (different kickoff)."""
    conn.execute("INSERT INTO public.teams (id, name) VALUES ('t-a', 'Made Up A'), ('t-b', 'B')")
    for match_id, kickoff in (("m-1", "2030-01-01T15:00:00+00"), ("m-2", "2030-01-08T15:00:00+00")):
        conn.execute(
            "INSERT INTO public.matches (id, league_id, kickoff, home_team_id, away_team_id, "
            "status, source, updated_at) VALUES "
            "(%s, 'premier-league', %s, 't-a', 't-b', 'not_started', 'flashscore', %s)",
            (match_id, kickoff, UPDATED),
        )


def goal_values(**overrides: Any) -> dict[str, Any]:
    """A MADE UP valid goal. Its shape (scorer, assist, minute, no added time) is that of the
    first real goal of the finished Atletico Madrid v Real Betis sample: 6', scorer and assist."""
    values: dict[str, Any] = {
        "match_id": "m-1",
        "type": "goal",
        "minute": 6,
        "added_time": None,
        "team_id": "t-a",
        "player_name": "Made Up Scorer",
        "assist_player_name": None,
        "colour": None,
        "player_on_name": None,
        "player_off_name": None,
        "status": "valid",
        "voided_at": None,
        "source": "flashscore",
        "dedupe_key": "v1:made-up-key-1",
        "source_event_id": None,
        "raw_kind": None,
        "updated_at": UPDATED,
    }
    values.update(overrides)
    return values


def card_values(**overrides: Any) -> dict[str, Any]:
    """A MADE UP valid yellow card. Shape: the real 90+5' yellow card of the same match."""
    values = goal_values(
        type="card",
        minute=90,
        added_time=5,
        player_name="Made Up Booked",
        colour="yellow",
        dedupe_key="v1:made-up-key-card",
    )
    values.update(overrides)
    return values


def substitution_values(**overrides: Any) -> dict[str, Any]:
    """A MADE UP valid substitution. Shape: the real 73' Atletico substitution (one on, one off)."""
    values = goal_values(
        type="substitution",
        minute=73,
        player_name=None,
        player_on_name="Made Up On",
        player_off_name="Made Up Off",
        dedupe_key="v1:made-up-key-sub",
    )
    values.update(overrides)
    return values


def insert_event(conn: Conn, values: dict[str, Any]) -> None:
    columns = ", ".join(values)
    marks = ", ".join(f"%({key})s" for key in values)
    conn.execute(lit(f"INSERT INTO public.match_events ({columns}) VALUES ({marks})"), values)


@pytest.fixture
def base(migrated: Conn) -> Conn:
    add_two_teams_and_two_matches(migrated)
    return migrated


def rejects(
    conn: Conn, values: dict[str, Any], error: type[psycopg.Error], constraint: str
) -> None:
    """The database must refuse the row, with this error class and this constraint name."""
    with pytest.raises(error) as caught:
        insert_event(conn, values)
    diag = caught.value.diag
    assert diag.constraint_name == constraint, f"{constraint} expected, got {diag.constraint_name}"
    assert scalar(conn, "SELECT count(*) FROM public.match_events") == 0


# ---- the table after all migrations, applied twice -------------------------------------------


def test_all_migrations_applied_twice_the_second_time_does_nothing(
    conn: Conn, test_database_url: str
) -> None:
    first = apply_migrations(
        test_database_url, MIGRATIONS_DIR, connect_timeout_seconds=5, say=quiet
    )
    second = apply_migrations(
        test_database_url, MIGRATIONS_DIR, connect_timeout_seconds=5, say=quiet
    )
    assert first == len(discover_migrations(MIGRATIONS_DIR)) == 6
    assert second == 0
    assert scalar(conn, "SELECT count(*) FROM fanfeed_internal.applied_migrations") == 6
    assert scalar(conn, "SELECT to_regclass('public.match_events') IS NOT NULL") is True


def test_the_match_events_sql_itself_is_harmless_to_run_again(base: Conn) -> None:
    path = MIGRATIONS_DIR / "20261219120000_create_match_events.sql"
    insert_event(base, goal_values())
    before = scalar(
        base,
        "SELECT count(*) FROM pg_constraint WHERE conrelid = %s::regclass",
        ("public.match_events",),
    )
    base.execute(lit(path.read_text(encoding="utf-8")))
    base.execute(lit(path.read_text(encoding="utf-8")))
    after = scalar(
        base,
        "SELECT count(*) FROM pg_constraint WHERE conrelid = %s::regclass",
        ("public.match_events",),
    )
    assert before == after == len(EXPECTED_CONSTRAINTS)
    assert scalar(base, "SELECT count(*) FROM public.match_events") == 1


def test_the_table_has_the_expected_columns_and_types(migrated: Conn) -> None:
    rows = migrated.execute(
        "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = 'match_events' ORDER BY ordinal_position"
    ).fetchall()
    assert [(name, (kind, nullable == "YES")) for name, kind, nullable in rows] == list(
        EXPECTED_COLUMNS.items()
    )


def test_the_table_has_exactly_the_expected_constraints_and_indexes(migrated: Conn) -> None:
    names = {
        row[0]
        for row in migrated.execute(
            "SELECT conname FROM pg_constraint WHERE conrelid = 'public.match_events'::regclass"
        ).fetchall()
    }
    assert names == EXPECTED_CONSTRAINTS
    indexes = {
        row[0]
        for row in migrated.execute(
            "SELECT indexname FROM pg_indexes "
            "WHERE schemaname = 'public' AND tablename = 'match_events'"
        ).fetchall()
    }
    assert indexes == {
        "match_events_pkey",
        "match_events_match_key_unique",
        "match_events_match_order_idx",
        "match_events_match_source_idx",
    }


def test_row_level_security_is_on_and_there_is_no_policy(migrated: Conn) -> None:
    enabled = scalar(
        migrated, "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.match_events'::regclass"
    )
    assert enabled is True
    policies = scalar(migrated, "SELECT count(*) FROM pg_policies WHERE tablename = 'match_events'")
    assert policies == 0


def test_the_id_is_made_by_the_database_when_it_is_not_given(base: Conn) -> None:
    insert_event(base, goal_values())
    insert_event(base, goal_values(dedupe_key="v1:made-up-key-2"))
    ids = [row[0] for row in base.execute("SELECT id FROM public.match_events").fetchall()]
    assert len(set(ids)) == 2
    assert all(isinstance(value, str) and value.strip() for value in ids)
    assert scalar(base, "SELECT status FROM public.match_events LIMIT 1") == "valid"
    assert scalar(base, "SELECT created_at IS NOT NULL FROM public.match_events LIMIT 1") is True


# ---- what the database REJECTS (each its own check, the constraint is named) -------------------


def test_rejects_a_duplicate_match_and_dedupe_key(base: Conn) -> None:
    insert_event(base, goal_values())
    with pytest.raises(psycopg.errors.UniqueViolation) as caught:
        insert_event(base, goal_values(minute=7, player_name="Other"))
    assert caught.value.diag.constraint_name == "match_events_match_key_unique"
    assert scalar(base, "SELECT count(*) FROM public.match_events") == 1


def test_rejects_a_negative_minute(base: Conn) -> None:
    rejects(
        base,
        goal_values(minute=-1),
        psycopg.errors.CheckViolation,
        "match_events_minute_not_negative",
    )


def test_rejects_a_negative_added_time(base: Conn) -> None:
    rejects(
        base,
        goal_values(minute=90, added_time=-1),
        psycopg.errors.CheckViolation,
        "match_events_added_time_positive",
    )


def test_rejects_an_added_time_of_zero_because_a02_wants_one_or_more(base: Conn) -> None:
    rejects(
        base,
        goal_values(minute=90, added_time=0),
        psycopg.errors.CheckViolation,
        "match_events_added_time_positive",
    )


def test_rejects_a_card_colour_on_a_goal(base: Conn) -> None:
    rejects(
        base,
        goal_values(colour="yellow"),
        psycopg.errors.CheckViolation,
        "match_events_colour_by_type",
    )


def test_rejects_an_assist_on_a_card(base: Conn) -> None:
    rejects(
        base,
        card_values(assist_player_name="Made Up Assist"),
        psycopg.errors.CheckViolation,
        "match_events_assist_only_goal",
    )


def test_rejects_a_substitution_without_the_player_going_off(base: Conn) -> None:
    rejects(
        base,
        substitution_values(player_off_name=None),
        psycopg.errors.CheckViolation,
        "match_events_player_off_by_type",
    )


def test_rejects_a_substitution_without_the_player_coming_on(base: Conn) -> None:
    rejects(
        base,
        substitution_values(player_on_name=None),
        psycopg.errors.CheckViolation,
        "match_events_player_on_by_type",
    )


def test_rejects_an_unknown_kind(base: Conn) -> None:
    rejects(
        base,
        goal_values(type="penalty_shootout"),
        psycopg.errors.CheckViolation,
        "match_events_type_valid",
    )


def test_rejects_an_unknown_source(base: Conn) -> None:
    rejects(
        base,
        goal_values(source="made_up_source"),
        psycopg.errors.CheckViolation,
        "match_events_source_valid",
    )


def test_rejects_an_unknown_status(base: Conn) -> None:
    rejects(
        base,
        goal_values(status="archived"),
        psycopg.errors.CheckViolation,
        "match_events_status_valid",
    )


def test_rejects_a_voided_event_without_voided_at(base: Conn) -> None:
    rejects(
        base,
        goal_values(status="voided", voided_at=None),
        psycopg.errors.CheckViolation,
        "match_events_voided_at_matches_status",
    )


def test_rejects_a_valid_event_with_voided_at(base: Conn) -> None:
    rejects(
        base,
        goal_values(status="valid", voided_at=UPDATED),
        psycopg.errors.CheckViolation,
        "match_events_voided_at_matches_status",
    )


def test_rejects_an_event_for_a_match_that_does_not_exist(base: Conn) -> None:
    rejects(
        base,
        goal_values(match_id="made-up-no-such-match"),
        psycopg.errors.ForeignKeyViolation,
        "match_events_match_id_fkey",
    )


def test_rejects_an_event_for_a_team_that_does_not_exist(base: Conn) -> None:
    rejects(
        base,
        goal_values(team_id="made-up-no-such-team"),
        psycopg.errors.ForeignKeyViolation,
        "match_events_team_id_fkey",
    )


# More A02 rules that the prompt did not list but the models have, so the database mirrors them.


def test_rejects_a_player_assisting_their_own_goal_ignoring_case(base: Conn) -> None:
    rejects(
        base,
        goal_values(player_name="Made Up Scorer", assist_player_name="MADE UP SCORER"),
        psycopg.errors.CheckViolation,
        "match_events_assist_not_scorer",
    )


def test_rejects_a_substitution_of_a_player_for_themselves(base: Conn) -> None:
    rejects(
        base,
        substitution_values(player_on_name="Made Up Same", player_off_name="made up same"),
        psycopg.errors.CheckViolation,
        "match_events_players_differ",
    )


def test_rejects_a_goal_without_a_scorer(base: Conn) -> None:
    rejects(
        base,
        goal_values(player_name=None),
        psycopg.errors.CheckViolation,
        "match_events_player_by_type",
    )


def test_rejects_a_substitution_with_a_scorer_field(base: Conn) -> None:
    rejects(
        base,
        substitution_values(player_name="Made Up Scorer"),
        psycopg.errors.CheckViolation,
        "match_events_player_by_type",
    )


def test_rejects_a_card_without_a_colour(base: Conn) -> None:
    rejects(
        base,
        card_values(colour=None),
        psycopg.errors.CheckViolation,
        "match_events_colour_by_type",
    )


def test_rejects_an_unknown_card_colour(base: Conn) -> None:
    rejects(
        base,
        card_values(colour="blue"),
        psycopg.errors.CheckViolation,
        "match_events_colour_valid",
    )


def test_rejects_players_on_a_goal_or_card_that_belong_to_a_substitution(base: Conn) -> None:
    rejects(
        base,
        goal_values(player_on_name="Made Up On"),
        psycopg.errors.CheckViolation,
        "match_events_player_on_by_type",
    )
    rejects(
        base,
        card_values(player_off_name="Made Up Off"),
        psycopg.errors.CheckViolation,
        "match_events_player_off_by_type",
    )


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("player_name", "  Made Up Scorer"),
        ("player_name", ""),
        ("player_name", "   "),
        ("assist_player_name", "Made Up Assist "),
        ("source_event_id", ""),
        ("source_event_id", " made-up-id"),
        ("raw_kind", " "),
    ],
)
def test_rejects_text_that_is_blank_or_has_spaces_at_the_ends(
    base: Conn, column: str, value: str
) -> None:
    rejects(
        base,
        goal_values(**{column: value}),
        psycopg.errors.CheckViolation,
        "match_events_text_clean",
    )


@pytest.mark.parametrize("key", ["", "   ", " v1:made-up", "v1:made-up "])
def test_rejects_a_blank_or_untrimmed_dedupe_key(base: Conn, key: str) -> None:
    rejects(
        base,
        goal_values(dedupe_key=key),
        psycopg.errors.CheckViolation,
        "match_events_dedupe_key_clean",
    )


# ---- what the database ACCEPTS ----------------------------------------------------------------


def test_accepts_a_valid_goal(base: Conn) -> None:
    insert_event(base, goal_values())
    assert scalar(base, "SELECT count(*) FROM public.match_events") == 1


def test_accepts_a_valid_goal_with_an_assist(base: Conn) -> None:
    insert_event(base, goal_values(assist_player_name="Made Up Assist"))
    row = base.execute("SELECT player_name, assist_player_name FROM public.match_events").fetchone()
    assert row == ("Made Up Scorer", "Made Up Assist")


def test_accepts_a_valid_card_with_added_time(base: Conn) -> None:
    insert_event(base, card_values())
    row = base.execute("SELECT colour, minute, added_time FROM public.match_events").fetchone()
    assert row == ("yellow", 90, 5)


def test_accepts_a_valid_substitution(base: Conn) -> None:
    insert_event(base, substitution_values())
    row = base.execute(
        "SELECT player_name, player_on_name, player_off_name FROM public.match_events"
    ).fetchone()
    assert row == (None, "Made Up On", "Made Up Off")


def test_accepts_a_voided_goal_with_voided_at_and_a_reinstated_one_without(base: Conn) -> None:
    insert_event(base, goal_values(status="voided", voided_at=UPDATED))
    base.execute("UPDATE public.match_events SET status = 'valid', voided_at = NULL")
    assert scalar(base, "SELECT status FROM public.match_events") == "valid"
    base.execute("UPDATE public.match_events SET status = 'voided', voided_at = now()")
    assert scalar(base, "SELECT voided_at IS NOT NULL FROM public.match_events") is True


def test_accepts_the_same_dedupe_key_in_two_different_matches(base: Conn) -> None:
    insert_event(base, goal_values(match_id="m-1"))
    insert_event(base, goal_values(match_id="m-2"))
    assert scalar(base, "SELECT count(*) FROM public.match_events") == 2


def test_accepts_the_same_event_of_two_sources_in_one_match_because_the_keys_differ(
    base: Conn,
) -> None:
    """The A14 key holds the source (`event_dedupe_key`, canonical string `N` or `I`: internal
    match id, SOURCE, ...). The same made-up goal seen by two sources has two keys, so the
    unique (match, dedupe key) accepts both. Verified here by computing the two keys."""
    context = MatchContext("m-1", "t-a", "t-b", "Made Up A", "Made Up B")
    keys = []
    for source in (Source.FLASHSCORE, Source.SCORES365):
        record = GoalRecord(
            source=source,
            fetched_at=FETCHED_AT,
            match_id="made-up-source-match",
            minute=6,
            team_name="Made Up A",
            player_name="Made Up Scorer",
            # The Flashscore pair needs an incident id, the 365Scores pair has none.
            source_event_id="madeUp01" if source is Source.FLASHSCORE else None,
        )
        keys.append(event_dedupe_key(context, record))
    assert keys[0] != keys[1]
    insert_event(base, goal_values(source="flashscore", dedupe_key=keys[0]))
    insert_event(base, goal_values(source="scores365", dedupe_key=keys[1]))
    assert scalar(base, "SELECT count(DISTINCT source) FROM public.match_events") == 2
    # The same key again, even from another source, is the same event: refused.
    with pytest.raises(psycopg.errors.UniqueViolation):
        insert_event(base, goal_values(source="scores365", dedupe_key=keys[0]))


def test_the_missing_added_time_sorts_before_added_time_and_the_order_index_is_usable(
    base: Conn,
) -> None:
    for number, (minute, added) in enumerate(
        [(90, 2), (45, 1), (45, None), (90, None), (12, None)]
    ):
        insert_event(
            base,
            goal_values(minute=minute, added_time=added, dedupe_key=f"v1:made-up-order-{number}"),
        )
    query: LiteralString = (
        "SELECT minute, added_time FROM public.match_events WHERE match_id = 'm-1' "
        "ORDER BY minute, added_time NULLS FIRST, id"
    )
    assert base.execute(query).fetchall() == [(12, None), (45, None), (45, 1), (90, None), (90, 2)]
    base.execute("SET enable_seqscan = off")
    try:
        plan = " ".join(row[0] for row in base.execute("EXPLAIN " + query).fetchall())
        assert "match_events_match_order_idx" in plan
        batch: LiteralString = (
            "EXPLAIN SELECT * FROM public.match_events "
            "WHERE match_id = 'm-1' AND source = 'flashscore'"
        )
        plan = " ".join(row[0] for row in base.execute(batch).fetchall())
        assert "match_events_match_source_idx" in plan or "match_events_match_key_unique" in plan
    finally:
        base.execute("RESET enable_seqscan")


# ---- the REAL events of both sources ----------------------------------------------------------


def _response(source: Source, body: bytes) -> RawResponse:
    return RawResponse(
        source=source,
        url="https://made-up.invalid/sample",
        status=200,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=FETCHED_AT,
        elapsed_ms=0,
    )


def _real_events() -> list[tuple[EventRecord, str, MatchContext]]:
    """Every real event of the finished Atletico Madrid v Real Betis match from BOTH sources, each
    with its real A14 key. The internal match id (`m-real`) and team ids are MADE UP; both
    sources are filed under the same internal match, as the real save step will do."""
    for sample in (FLASHSCORE_SAMPLE, SCORES365_SAMPLE):
        if not sample.is_file():
            pytest.skip(f"real sample {sample.name} is absent from {sample.parent}")
    found: list[tuple[EventRecord, str, MatchContext]] = []
    flash = parse_match_events(
        _response(Source.FLASHSCORE, FLASHSCORE_SAMPLE.read_bytes()),
        match_id="tUkaf7Sj",
        home_team_name="Atl. Madrid",
        away_team_name="Betis",
    )
    flash_context = MatchContext("m-real", "t-a", "t-b", "Atl. Madrid", "Betis")
    keys = event_dedupe_keys(flash_context, list(flash.records))
    found += [(rec, key, flash_context) for rec, key in zip(flash.records, keys, strict=True)]
    body = SCORES365_SAMPLE.read_bytes()
    game = json.loads(body)["game"]
    s365 = parse_scores365_match_events(_response(Source.SCORES365, body))
    s365_context = MatchContext(
        "m-real", "t-a", "t-b", game["homeCompetitor"]["name"], game["awayCompetitor"]["name"]
    )
    keys = event_dedupe_keys(s365_context, list(s365.records))
    found += [(rec, key, s365_context) for rec, key in zip(s365.records, keys, strict=True)]
    return found


def _row_of(record: EventRecord, key: str, context: MatchContext) -> dict[str, Any]:
    values = goal_values(
        match_id="m-real",
        type=record.type.value,
        minute=record.minute,
        added_time=record.added_time,
        team_id=context.team_id_of(record.team_name),
        player_name=None,
        source=record.source.value,
        dedupe_key=key,
        source_event_id=record.source_event_id,
    )
    if isinstance(record, GoalRecord):
        values.update(player_name=record.player_name, assist_player_name=record.assist_player_name)
    elif isinstance(record, CardRecord):
        values.update(player_name=record.player_name, colour=record.colour.value)
    else:
        assert isinstance(record, SubstitutionRecord)
        values.update(player_on_name=record.player_on_name, player_off_name=record.player_off_name)
    return values


def test_the_database_accepts_every_real_event_of_both_sources_and_a_second_copy_is_refused(
    base: Conn,
) -> None:
    base.execute(
        "INSERT INTO public.matches (id, league_id, kickoff, home_team_id, away_team_id, "
        "status, source, updated_at) VALUES "
        "('m-real', 'la-liga', '2030-02-01T15:00:00+00', 't-a', 't-b', "
        "'finished', 'flashscore', %s)",
        (UPDATED,),
    )
    events = _real_events()
    assert len(events) == 44  # 22 Flashscore + 22 365Scores events of the finished match
    keys = [key for _, key, _ in events]
    assert len(set(keys)) == 44  # the source is in every key: no key repeats across the sources
    assert all(len(key) == 67 and key == key.strip() for key in keys)
    for record, key, context in events:
        insert_event(base, _row_of(record, key, context))
    assert scalar(base, "SELECT count(*) FROM public.match_events WHERE match_id = 'm-real'") == 44
    per_source = dict(
        base.execute("SELECT source, count(*) FROM public.match_events GROUP BY source").fetchall()
    )
    assert per_source == {"flashscore": 22, "scores365": 22}
    by_type = dict(
        base.execute("SELECT type, count(*) FROM public.match_events GROUP BY type").fetchall()
    )
    assert set(by_type) == {"goal", "card", "substitution"}
    assert by_type["goal"] == 22  # 11 goals per source: the match ended 5-6
    # Filing the same events again must fail on the first duplicate, whichever source it is from.
    record, key, context = events[0]
    with pytest.raises(psycopg.errors.UniqueViolation) as caught:
        insert_event(base, _row_of(record, key, context))
    assert caught.value.diag.constraint_name == "match_events_match_key_unique"
    assert scalar(base, "SELECT count(*) FROM public.match_events") == 44
    # A real incident id is kept as text exactly as the source wrote it.
    ids = {
        row[0]
        for row in base.execute(
            "SELECT source_event_id FROM public.match_events WHERE source = 'flashscore'"
        ).fetchall()
    }
    assert "tlsZW4uT" in ids and len(ids) == 22 and re.fullmatch(r"\w+", "tlsZW4uT")
