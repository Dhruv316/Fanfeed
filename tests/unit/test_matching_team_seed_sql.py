"""The team seed migration and its generator (A08 part 3.2). Offline: no database is reached.

The committed migration is `supabase/migrations/20261205120000_seed_teams_and_aliases.sql`. It
is built by `render_team_seed_migration` from the committed seed file. Test data that is not the
real seed file or the real migration is MADE UP and labeled so.

HOW THE ROWS ARE COUNTED. The tests below do NOT count with the generator. `parse_sql` reads the
SQL text line by line with regular expressions (a comment line sets the league, a row line is one
team or one alias) and `read_seed_json` reads the seed file with `json.loads`. The two readings
are compared with each other and with fixed numbers (20 and 20, 40 in total).
"""

import hashlib
import json
import re
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from fanfeed.db.migrate import FILE_NAME, compute_checksum, discover_migrations, plan_migrations
from fanfeed.matching.errors import (
    DuplicateSeedEntryError,
    EmptySeedFieldError,
    MalformedSeedEntryError,
    MissingSeedFieldError,
    TeamSeedError,
    TeamSeedFormatError,
)
from fanfeed.matching.regenerate_team_seed_sql import MIGRATION_PATH, main
from fanfeed.matching.team_seed import SEED_PATH, SeedTeam
from fanfeed.matching.team_seed_reader import load_team_seed
from fanfeed.matching.team_seed_sql import (
    MIGRATION_FILE_NAME,
    render_team_seed_migration,
    sql_literal,
)

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "supabase" / "migrations"
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"
FIRST_NAME = "20261128120000_create_core_tables.sql"
NEW_PATH = MIGRATIONS / MIGRATION_FILE_NAME
# The migration of A08a part 2 comes after this one (its own tests: test_source_mappings_migration).
MAPPINGS_NAME = "20261205150000_create_source_mappings.sql"
EVENTS_NAME = "20261219120000_create_match_events.sql"  # A14c step 1
LINEUPS_NAME = "20261221120000_create_match_lineups.sql"  # A14a
SCORES365_NAME = "20261224120000_seed_scores365_team_aliases.sql"  # A18 step 3
INDEX_NAME = "20261225120000_add_source_mappings_match_unique_index.sql"  # A18a step 3
# SHA-256 of the first migration as it was before this build (A04). It must never change.
FIRST_SHA256 = "469f78ba9b007b9b7f425ecf2d4ebad54c75d97cf7629f69f1bfa9999f136919"
# SHA-256 of the real Flashscore samples as they were before this build.
SAMPLE_SHA256 = {
    # Re-pinned in A13 and again in A13a: the owner appended entries to _notes.md (the old bytes are
    # an exact prefix, proven in test_due_jobs.py).
    "_notes.md": "9950bd93570355c7761cb6851d4cfb8d46d850c0811a7aade410a8d9eda36f3b",
    "fixtures_na_20261129-091451.html": (
        "4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076"
    ),
    "fixtures_na_20261129-091452.json": (
        "08a2adca4a1faebd47f08cb76029eb7be02831deb4ff1e7e0fd944c921ceeaae"
    ),
    "fixtures_na_20261130-202219.html": (
        "a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74"
    ),
    "fixtures_na_20261130-202221.json": (
        "c1bd642677f91097a8cd5d9348066da479ef49ecb941ca3b22869e2850876ce0"
    ),
}
# Statement words that must not appear in the migration. A schema change would be listed here
# as an allowed exception AND in docs/BUILD_LOG.md. This build makes none.
ALLOWED_EXCEPTIONS: tuple[str, ...] = ()
FORBIDDEN_WORDS = (
    "delete",
    "truncate",
    "drop",
    "alter",
    "update",
    "create",
    "grant",
    "revoke",
    "policy",
    "begin",
    "commit",
    "rollback",
)
SUPABASE_ONLY = ("auth.", "anon", "authenticated", "service_role", "supabase_")
LITERAL = re.compile(r"'(?:[^']|'')*'")
QUOTED = r"('(?:[^']|'')*')"
TEAM_ROW = re.compile(rf"^    \({QUOTED}, {QUOTED}\),?$")
ALIAS_ROW = re.compile(rf"^    \({QUOTED}, {QUOTED}, {QUOTED}\),?$")
LEAGUE_LINE = re.compile(r"^    -- (\S+)$")
BOM = b"\xef\xbb\xbf"


class TeamRow(NamedTuple):
    league: str
    team_id: str
    name: str


class AliasRow(NamedTuple):
    league: str
    source: str
    alias: str
    team_id: str


class ParsedSql(NamedTuple):
    teams: list[TeamRow]
    aliases: list[AliasRow]


def unquote(literal: str) -> str:
    """The text of a standard SQL literal: outer quotes off, each doubled quote made single."""
    assert literal.startswith("'")
    assert literal.endswith("'")
    return literal[1:-1].replace("''", "'")


def parse_sql(sql: str) -> ParsedSql:
    """Read the two inserts line by line, without the generator. Any other line is an error."""
    teams: list[TeamRow] = []
    aliases: list[AliasRow] = []
    table = ""
    league = ""
    in_header = True
    for line in sql.split("\n")[:-1]:
        if in_header and (line.startswith("--") or line == ""):
            continue
        in_header = False
        if line == "insert into public.teams (id, name)":
            table, league = "teams", ""
        elif line == "insert into public.team_aliases (source, alias, team_id)":
            table, league = "aliases", ""
        elif line in ("values", "on conflict do nothing;", ""):
            continue
        elif (found := LEAGUE_LINE.match(line)) is not None:
            league = found[1]
        elif table == "teams" and (row := TEAM_ROW.match(line)) is not None:
            teams.append(TeamRow(league, unquote(row[1]), unquote(row[2])))
        elif table == "aliases" and (alias_row := ALIAS_ROW.match(line)) is not None:
            aliases.append(
                AliasRow(
                    league,
                    unquote(alias_row[1]),
                    unquote(alias_row[2]),
                    unquote(alias_row[3]),
                )
            )
        else:
            pytest.fail(f"a line of the migration is not of a known shape: {line!r}")
    return ParsedSql(teams, aliases)


def code_only(sql: str) -> str:
    """The SQL without comment lines, and with every string literal replaced by ''."""
    lines = [line for line in sql.split("\n") if not line.lstrip().startswith("--")]
    return LITERAL.sub("''", "\n".join(lines))


def read_seed_json() -> list[dict[str, Any]]:
    """The seed entries read with plain json, not with the project's reader."""
    data = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    entries: list[dict[str, Any]] = data["teams"]
    return entries


@pytest.fixture(scope="module")
def committed() -> str:
    return NEW_PATH.read_bytes().decode("utf-8")


@pytest.fixture(scope="module")
def parsed(committed: str) -> ParsedSql:
    return parse_sql(committed)


def made_up(
    league_key: str = "made-up-league", name: str = "Made Up FC", team_id: str | None = "mu000001"
) -> SeedTeam:
    return SeedTeam(league_key, name, team_id)


# --- the committed file against the generator ---


def test_the_committed_migration_equals_the_generator_output_byte_for_byte() -> None:
    expected = render_team_seed_migration(load_team_seed()).encode("utf-8")
    assert NEW_PATH.read_bytes() == expected


def test_the_generator_is_deterministic() -> None:
    teams = load_team_seed()
    first = render_team_seed_migration(teams)
    second = render_team_seed_migration(teams)
    assert first.encode("utf-8") == second.encode("utf-8")
    assert render_team_seed_migration(list(teams)) == first


def test_the_regeneration_command_writes_the_committed_bytes(tmp_path: Path) -> None:
    target = tmp_path / "regenerated.sql"
    assert main(["--output", str(target)]) == 0
    assert target.read_bytes() == NEW_PATH.read_bytes()
    assert MIGRATION_PATH == NEW_PATH


def test_the_regeneration_command_stops_without_writing_on_a_missing_seed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "never_written.sql"
    assert main(["--seed", str(tmp_path / "no_such_seed.json"), "--output", str(target)]) == 1
    assert "cannot regenerate" in capsys.readouterr().out
    assert not target.exists()


def test_the_regeneration_command_stops_without_writing_on_a_bad_seed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seed = tmp_path / "seed.json"
    # MADE UP: one entry without a Flashscore team id, which the migration cannot use.
    seed.write_text(
        '{"comment": "MADE UP", "teams": [{"league_key": "la-liga", "name": "Made Up FC"}]}',
        encoding="utf-8",
    )
    target = tmp_path / "never_written.sql"
    assert main(["--seed", str(seed), "--output", str(target)]) == 1
    assert "cannot regenerate" in capsys.readouterr().out
    assert not target.exists()


# --- file name, order, earlier files ---


def test_the_file_name_follows_the_numbering_and_is_the_second_in_order() -> None:
    assert FILE_NAME.match(MIGRATION_FILE_NAME) is not None
    names = sorted(path.name for path in MIGRATIONS.glob("*.sql"))
    assert names == [
        FIRST_NAME,
        MIGRATION_FILE_NAME,
        MAPPINGS_NAME,
        EVENTS_NAME,
        LINEUPS_NAME,
        SCORES365_NAME,
        INDEX_NAME,
    ]
    assert names[1] == MIGRATION_FILE_NAME
    assert NEW_PATH.name > FIRST_NAME


def test_the_first_migration_is_unchanged() -> None:
    digest = hashlib.sha256((MIGRATIONS / FIRST_NAME).read_bytes()).hexdigest()
    assert digest == FIRST_SHA256


def test_the_runner_lists_the_new_file_after_the_first_one() -> None:
    found = discover_migrations(MIGRATIONS)
    paths = [migration.path.name for migration in found]
    assert paths == [
        FIRST_NAME,
        MIGRATION_FILE_NAME,
        MAPPINGS_NAME,
        EVENTS_NAME,
        LINEUPS_NAME,
        SCORES365_NAME,
        INDEX_NAME,
    ]
    names = [migration.name for migration in found]
    assert names == [
        "create_core_tables",
        "seed_teams_and_aliases",
        "create_source_mappings",
        "create_match_events",
        "create_match_lineups",
        "seed_scores365_team_aliases",
        "add_source_mappings_match_unique_index",
    ]
    assert found[1].version == MIGRATION_FILE_NAME.split("_", 1)[0]
    assert found[1].checksum == compute_checksum(NEW_PATH.read_bytes())


def test_the_runner_plans_only_the_new_file_when_the_first_is_applied() -> None:
    first, new, *_later = discover_migrations(MIGRATIONS)
    assert plan_migrations([first, new], {}) == [first, new]
    assert plan_migrations([first, new], {first.version: first.checksum}) == [new]
    both = {first.version: first.checksum, new.version: new.checksum}
    assert plan_migrations([first, new], both) == []


def test_git_keeps_the_new_file_byte_exact() -> None:
    attributes = (MIGRATIONS / ".gitattributes").read_text(encoding="utf-8")
    assert f"{MIGRATION_FILE_NAME} -text" in attributes.splitlines()


# --- counts, independent of the generator ---


def test_team_and_alias_rows_equal_the_seed_counts_in_total_and_per_league(
    parsed: ParsedSql,
) -> None:
    seed = read_seed_json()
    seed_per_league: dict[str, int] = {}
    for entry in seed:
        seed_per_league[entry["league_key"]] = seed_per_league.get(entry["league_key"], 0) + 1
    assert seed_per_league == {"la-liga": 20, "premier-league": 20}
    assert len(parsed.teams) == len(seed)
    assert len(parsed.aliases) == len(seed)
    assert len(parsed.teams) == 40
    assert len(parsed.aliases) == 40
    for league, count in seed_per_league.items():
        assert len([row for row in parsed.teams if row.league == league]) == count
        assert len([row for row in parsed.aliases if row.league == league]) == count


def test_each_row_sits_under_the_league_its_seed_entry_has(parsed: ParsedSql) -> None:
    league_of_id = {entry["flashscore_team_id"]: entry["league_key"] for entry in read_seed_json()}
    assert all(league_of_id[row.team_id] == row.league for row in parsed.teams)
    assert all(league_of_id[row.team_id] == row.league for row in parsed.aliases)


def test_rows_are_in_the_order_of_the_seed_file(parsed: ParsedSql) -> None:
    seed = read_seed_json()
    assert [row.team_id for row in parsed.teams] == [entry["flashscore_team_id"] for entry in seed]
    assert [row.name for row in parsed.teams] == [entry["name"] for entry in seed]
    assert [row.alias for row in parsed.aliases] == [entry["name"] for entry in seed]


def test_every_seed_name_is_in_the_sql_as_an_escaped_literal(committed: str) -> None:
    for entry in read_seed_json():
        name_literal = "'" + entry["name"].replace("'", "''") + "'"
        id_literal = "'" + entry["flashscore_team_id"] + "'"
        assert f"    ({id_literal}, {name_literal})" in committed
        assert f"    ('flashscore', {name_literal}, {id_literal})" in committed


def test_the_real_names_with_special_characters_are_listed_and_written_exactly(
    committed: str,
) -> None:
    special = {
        entry["name"]
        for entry in read_seed_json()
        if not all(char.isascii() and (char.isalnum() or char == " ") for char in entry["name"])
    }
    # The real seed file has two names with a dot and none with a quote, a backslash or a letter
    # outside ASCII. If a later seed gets one, this list must be extended on purpose.
    assert special == {"Atl. Madrid", "Dep. A Coruna"}
    assert "    ('jaarqpLQ', 'Atl. Madrid')" in committed
    assert "    ('Q51ZzMS6', 'Dep. A Coruna')" in committed
    assert "    ('flashscore', 'Atl. Madrid', 'jaarqpLQ')" in committed
    assert "    ('flashscore', 'Dep. A Coruna', 'Q51ZzMS6')" in committed


def test_alias_rows_are_flashscore_official_name_and_point_to_the_team_id(
    parsed: ParsedSql,
) -> None:
    assert {row.source for row in parsed.aliases} == {"flashscore"}
    assert [(row.alias, row.team_id) for row in parsed.aliases] == [
        (row.name, row.team_id) for row in parsed.teams
    ]
    assert len({row.team_id for row in parsed.teams}) == len(parsed.teams)
    assert len({row.name for row in parsed.teams}) == len(parsed.teams)


# --- escaping (made up names) ---


def test_a_made_up_name_with_an_apostrophe_and_a_quote_is_escaped() -> None:
    team = made_up(name='MADE UP O\'Brien "Quote" FC')
    sql = render_team_seed_migration([team])
    assert "    ('mu000001', 'MADE UP O''Brien \"Quote\" FC')" in sql
    assert "    ('flashscore', 'MADE UP O''Brien \"Quote\" FC', 'mu000001')" in sql
    parsed_made_up = parse_sql(sql)
    assert parsed_made_up.teams[0].name == 'MADE UP O\'Brien "Quote" FC'
    assert parsed_made_up.aliases[0].alias == 'MADE UP O\'Brien "Quote" FC'


@pytest.mark.parametrize(
    ("text", "literal"),
    [
        ("plain", "'plain'"),
        ("it's", "'it''s'"),
        ("''", "''''''"),
        ("a\\b", "'a\\b'"),
        ("MADE UP Atlético Ñandú 東京", "'MADE UP Atlético Ñandú 東京'"),
        ("x'); drop table public.teams; --", "'x''); drop table public.teams; --'"),
        (" outer spaces ", "' outer spaces '"),
    ],
)
def test_sql_literal_cases(text: str, literal: str) -> None:
    assert sql_literal(text) == literal
    assert unquote(literal) == text


def test_a_made_up_injection_name_stays_inside_its_literal() -> None:
    sql = render_team_seed_migration([made_up(name="x'); drop table public.teams; --")])
    code = code_only(sql)
    assert "drop" not in code.lower()
    assert len([line for line in sql.split("\n") if line.startswith("insert into")]) == 2
    assert parse_sql(sql).teams[0].name == "x'); drop table public.teams; --"


def test_made_up_output_layout_with_two_leagues() -> None:
    teams = [
        SeedTeam("league-a", "MADE UP One", "id1"),
        SeedTeam("league-a", "MADE UP Two", "id2"),
        SeedTeam("league-b", "MADE UP Three", "id3"),
    ]
    body = render_team_seed_migration(teams).split("\n\n", 1)[1]
    assert body == (
        "insert into public.teams (id, name)\n"
        "values\n"
        "    -- league-a\n"
        "    ('id1', 'MADE UP One'),\n"
        "    ('id2', 'MADE UP Two'),\n"
        "    -- league-b\n"
        "    ('id3', 'MADE UP Three')\n"
        "on conflict do nothing;\n"
        "\n"
        "insert into public.team_aliases (source, alias, team_id)\n"
        "values\n"
        "    -- league-a\n"
        "    ('flashscore', 'MADE UP One', 'id1'),\n"
        "    ('flashscore', 'MADE UP Two', 'id2'),\n"
        "    -- league-b\n"
        "    ('flashscore', 'MADE UP Three', 'id3')\n"
        "on conflict do nothing;\n"
    )


# --- what the generator refuses (made up input) ---


def test_no_teams_is_refused() -> None:
    with pytest.raises(TeamSeedFormatError):
        render_team_seed_migration([])


def test_an_entry_without_a_team_id_is_refused_with_its_position() -> None:
    with pytest.raises(MissingSeedFieldError) as caught:
        render_team_seed_migration([made_up(), made_up(name="MADE UP Two", team_id=None)])
    assert caught.value.position == 1
    assert caught.value.field == "flashscore_team_id"


@pytest.mark.parametrize(
    ("team", "field"),
    [
        (SeedTeam("league-a", "   ", "id1"), "name"),
        (SeedTeam("league-a", "MADE UP", " "), "flashscore_team_id"),
        (SeedTeam("", "MADE UP", "id1"), "league_key"),
    ],
)
def test_blank_fields_are_refused(team: SeedTeam, field: str) -> None:
    with pytest.raises(EmptySeedFieldError) as caught:
        render_team_seed_migration([team])
    assert caught.value.field == field


@pytest.mark.parametrize("league_key", ["Premier League", "a\nb", "-x", "x--y", "x_y", "A"])
def test_a_league_key_that_is_not_plain_is_refused(league_key: str) -> None:
    with pytest.raises(MalformedSeedEntryError) as caught:
        render_team_seed_migration([made_up(league_key=league_key)])
    assert caught.value.field == "league_key"


@pytest.mark.parametrize("bad", ["a\nb", "a\rb", "a\x00b", "a\tb", "a\u2028b", "a\u2029b"])
def test_a_control_character_in_a_name_or_an_id_is_refused(bad: str) -> None:
    with pytest.raises(MalformedSeedEntryError) as in_name:
        render_team_seed_migration([made_up(name=bad)])
    assert in_name.value.field == "name"
    with pytest.raises(MalformedSeedEntryError) as in_id:
        render_team_seed_migration([made_up(team_id=bad)])
    assert in_id.value.field == "flashscore_team_id"


def test_a_repeated_id_or_a_repeated_name_is_refused_even_across_leagues() -> None:
    same_id = [made_up("league-a", "MADE UP One", "x"), made_up("league-b", "MADE UP Two", "x")]
    with pytest.raises(DuplicateSeedEntryError) as by_id:
        render_team_seed_migration(same_id)
    assert (by_id.value.position, by_id.value.first_position) == (1, 0)
    assert by_id.value.field == "flashscore_team_id"
    same_name = [made_up("league-a", "MADE UP", "x"), made_up("league-b", "MADE UP", "y")]
    with pytest.raises(DuplicateSeedEntryError) as by_name:
        render_team_seed_migration(same_name)
    assert (by_name.value.position, by_name.value.first_position) == (1, 0)
    assert by_name.value.field == "name"


def test_an_error_never_echoes_a_text_of_the_input() -> None:
    marker = "MADE-UP-MARKER-4711"
    cases = [
        [made_up(name=marker + "\n")],
        [made_up(team_id=marker + "\n")],
        [made_up(league_key=marker.upper())],
        [made_up(name=marker, team_id="x"), made_up(name=marker, team_id="y")],
        [made_up(name="a", team_id=marker), made_up(name="b", team_id=marker)],
    ]
    for teams in cases:
        with pytest.raises(TeamSeedError) as caught:
            render_team_seed_migration(teams)
        assert marker not in str(caught.value)
        assert marker.lower() not in str(caught.value).lower()


# --- the statements: idempotent, nothing destructive, plain PostgreSQL ---


def test_there_are_exactly_two_statements_and_each_is_idempotent(committed: str) -> None:
    statements = [part.strip() for part in code_only(committed).split(";") if part.strip()]
    assert len(statements) == 2
    assert statements[0].startswith("insert into public.teams (id, name)")
    assert statements[1].startswith("insert into public.team_aliases (source, alias, team_id)")
    for statement in statements:
        assert statement.endswith("on conflict do nothing")
        assert statement.count("insert into") == 1
        assert statement.count("on conflict") == 1


def test_the_conflict_clause_has_a_real_unique_key_in_the_first_migration() -> None:
    first = (MIGRATIONS / FIRST_NAME).read_text(encoding="utf-8")
    teams_table = re.search(r"create table if not exists public\.teams \((.*?)\n\);", first, re.S)
    assert teams_table is not None
    assert "id text primary key" in teams_table[1]
    assert "constraint team_aliases_pkey primary key (source, alias)" in first
    assert "'flashscore'" in first


def test_no_destructive_or_schema_statement_and_no_other_statement_word(committed: str) -> None:
    code = code_only(committed).lower()
    for word in FORBIDDEN_WORDS:
        if word in ALLOWED_EXCEPTIONS:
            continue
        assert re.search(rf"\b{word}\b", code) is None, word
    assert ALLOWED_EXCEPTIONS == ()


def test_no_supabase_only_role_extension_or_function(committed: str) -> None:
    code = code_only(committed).lower()
    for word in SUPABASE_ONLY:
        assert word not in code, word
    assert "extension" not in code


def test_no_policy_and_no_row_level_security_change(committed: str) -> None:
    code = code_only(committed).lower()
    assert "policy" not in code
    assert "row level security" not in code
    assert "alter table" not in code


def test_the_migration_only_inserts_into_the_two_known_tables(committed: str) -> None:
    code = code_only(committed).lower()
    assert re.findall(r"insert into ([\w.]+)", code) == ["public.teams", "public.team_aliases"]
    assert "public.leagues" not in code
    assert "public.matches" not in code


# --- encoding ---


def test_the_file_is_utf8_without_bom_with_lf_and_one_final_newline() -> None:
    raw = NEW_PATH.read_bytes()
    assert not raw.startswith(BOM)
    raw.decode("utf-8")
    assert b"\r" not in raw
    assert b"\x00" not in raw
    assert raw.endswith(b"\n")
    assert not raw.endswith(b"\n\n")


def test_the_generator_output_has_the_same_encoding_properties() -> None:
    text = render_team_seed_migration([made_up(name="MADE UP Atlético Ñandú")])
    raw = text.encode("utf-8")
    assert not raw.startswith(BOM)
    assert b"\r" not in raw
    assert raw.endswith(b"\n")
    assert not raw.endswith(b"\n\n")
    assert "Atlético Ñandú" in text


def test_the_header_says_the_file_is_generated_and_how_to_regenerate_it(committed: str) -> None:
    header = committed.split("\n\n", 1)[0]
    assert all(line.startswith("--") for line in header.split("\n"))
    assert "GENERATED from src/fanfeed/matching/data/team_seed.json" in header
    assert "uv run python -m fanfeed.matching.regenerate_team_seed_sql" in header


# --- the real samples ---


@pytest.mark.parametrize("name", sorted(SAMPLE_SHA256))
def test_the_real_samples_are_unchanged(name: str) -> None:
    path = SAMPLES / name
    if not path.is_file():
        pytest.skip(f"the real sample {name} is not in tests/fixtures/flashscore")
    assert hashlib.sha256(path.read_bytes()).hexdigest() == SAMPLE_SHA256[name]
