"""The 365Scores alias migration, its generator and the matcher on its rows (A18 step 3). Offline.

The data file's own rules are tested in `test_matching_scores365_alias_seed.py` (step 2) and are
not repeated. Data here is the COMMITTED files (read only), the REAL samples (read only) or MADE
UP text (labeled). Rows are read back from the SQL with a regular expression, not with the
generator. Tests that need the real samples skip with a reason when they are absent.
"""

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final

import pytest

from fanfeed.db.migrate import FILE_NAME, compute_checksum, discover_migrations, plan_migrations
from fanfeed.domain.enums import Source
from fanfeed.matching.alias_matcher import AliasMatcher, AliasRow, TeamMatch, UnknownTeam
from fanfeed.matching.alias_seed import ALIAS_SEED_PATH, AliasSeedRow, Evidence
from fanfeed.matching.alias_seed_reader import load_alias_seed
from fanfeed.matching.errors import (
    AliasSeedEntryError,
    AliasSeedFormatError,
    AmbiguousAliasError,
)
from fanfeed.matching.name_key import name_key
from fanfeed.matching.regenerate_scores365_alias_sql import MIGRATION_PATH, main
from fanfeed.matching.scores365_alias_sql import (
    MIGRATION_FILE_NAME,
    render_scores365_alias_migration,
)
from tests.unit.test_matching_scores365_alias_seed import _records_by_file

ROOT: Final = Path(__file__).resolve().parents[2]
MIGRATIONS: Final = ROOT / "supabase" / "migrations"
NEW_PATH: Final = MIGRATIONS / MIGRATION_FILE_NAME
CORE_PATH: Final = MIGRATIONS / "20261128120000_create_core_tables.sql"
TEAMS_PATH: Final = MIGRATIONS / "20261205120000_seed_teams_and_aliases.sql"
SCORES365: Final = ROOT / "tests" / "fixtures" / "scores365"

# The UNRESOLVED list of docs/BUILD_LOG.md, "A18 step 2" (step 2 tests the log against it).
UNRESOLVED: Final[frozenset[str]] = frozenset()

_LITERAL: Final = r"'((?:[^']|'')*)'"
ALIAS_ROW: Final = re.compile(rf"^    \({_LITERAL}, {_LITERAL}, {_LITERAL}\),?$", re.MULTILINE)


def sql_rows(sql: str) -> list[tuple[str, str, str]]:
    """(source, alias, team id) of every alias row line of a migration text."""
    return [
        (source.replace("''", "'"), alias.replace("''", "'"), team.replace("''", "'"))
        for source, alias, team in ALIAS_ROW.findall(sql)
    ]


def committed() -> str:
    return NEW_PATH.read_bytes().decode("utf-8")


def code_only(sql: str) -> str:
    """The SQL without comment lines, every string literal replaced by ''."""
    lines = [line for line in sql.split("\n") if not line.lstrip().startswith("--")]
    return re.sub(_LITERAL, "''", "\n".join(lines))


def data_entries() -> list[dict[str, Any]]:
    """The data file read with plain json, not with the project's loader."""
    entries: list[dict[str, Any]] = json.loads(ALIAS_SEED_PATH.read_text("utf-8"))["aliases"]
    return entries


def made_up(alias: str = "MADE UP FC", team_id: str = "mu-1", league: str = "mu") -> AliasSeedRow:
    return AliasSeedRow(league, alias, team_id, Evidence.KICKOFF, True, None)


# ---- the generator and the committed file --------------------------------------------------------


def test_the_committed_migration_equals_the_generator_output_byte_for_byte() -> None:
    expected = render_scores365_alias_migration(load_alias_seed()).encode("utf-8")
    assert NEW_PATH.read_bytes() == expected


def test_the_command_writes_the_committed_bytes(tmp_path: Path) -> None:
    target = tmp_path / "regenerated.sql"
    assert main(["--output", str(target)]) == 0
    assert target.read_bytes() == NEW_PATH.read_bytes()
    assert MIGRATION_PATH == NEW_PATH


def test_made_up_changing_the_data_file_changes_the_sql(tmp_path: Path) -> None:
    # MADE UP change of one alias text in a copy of the data file: the drift check would fail.
    seed = tmp_path / "seed.json"
    text = ALIAS_SEED_PATH.read_text("utf-8").replace('"Arsenal"', '"MADE UP Arsenal"')
    seed.write_text(text, encoding="utf-8", newline="\n")
    target = tmp_path / "changed.sql"
    assert main(["--seed", str(seed), "--output", str(target)]) == 0
    assert target.read_bytes() != NEW_PATH.read_bytes()


_GOOD_ENTRY: Final = data_entries()[0]


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        json.dumps({"comment": "MADE UP", "source": "flashscore", "aliases": [_GOOD_ENTRY]}),
        json.dumps(
            {
                "comment": "MADE UP",
                "source": "scores365",
                "aliases": [_GOOD_ENTRY | {"flashscore_team_id": "made-up-no-such-team"}],
            }
        ),
        json.dumps(
            {
                "comment": "MADE UP",
                "source": "scores365",
                "aliases": [_GOOD_ENTRY, _GOOD_ENTRY],
            }
        ),
    ],
    ids=["not-json", "wrong-source", "unknown-team", "repeated-alias"],
)
def test_made_up_an_invalid_data_file_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], content: str
) -> None:
    seed = tmp_path / "seed.json"
    seed.write_text(content, encoding="utf-8")
    target = tmp_path / "never_written.sql"
    assert main(["--seed", str(seed), "--output", str(target)]) == 1
    assert "cannot regenerate" in capsys.readouterr().out
    assert not target.exists()


def test_made_up_an_ambiguous_data_file_writes_nothing(tmp_path: Path) -> None:
    # MADE UP: the first real alias is given, in upper case, to a second real team.
    other = data_entries()[1]["flashscore_team_id"]
    clash = _GOOD_ENTRY | {"alias": _GOOD_ENTRY["alias"].upper(), "flashscore_team_id": other}
    clash["scores365_team_id"] = "made-up-id"
    data = {"comment": "MADE UP", "source": "scores365", "aliases": [_GOOD_ENTRY, clash]}
    seed = tmp_path / "seed.json"
    seed.write_text(json.dumps(data), encoding="utf-8")
    target = tmp_path / "never_written.sql"
    assert main(["--seed", str(seed), "--output", str(target)]) == 1
    assert not target.exists()


@pytest.mark.parametrize(
    ("alias", "literal"),
    [
        ("MADE UP O'Brien", "'MADE UP O''Brien'"),
        ("MADE UP Atlético Ñandú", "'MADE UP Atlético Ñandú'"),
        ("MADE UP Brighton & Hove", "'MADE UP Brighton & Hove'"),
        (
            "MADE UP x'); drop table public.teams; --",
            "'MADE UP x''); drop table public.teams; --'",
        ),
    ],
)
def test_made_up_text_is_escaped(alias: str, literal: str) -> None:
    sql = render_scores365_alias_migration([made_up(alias)])
    assert f"    ('scores365', {literal}, 'mu-1')\n" in sql
    assert sql_rows(sql) == [("scores365", alias, "mu-1")]
    assert "drop" not in code_only(sql).lower()


@pytest.mark.parametrize(
    "row",
    [
        made_up(alias="  "),
        made_up(alias="MADE\nUP"),
        made_up(alias="MADE\x00UP"),
        made_up(team_id=""),
        made_up(team_id="a\u2028b"),
        made_up(league="mu\ndrop table public.teams;"),
    ],
)
def test_made_up_unsafe_rows_are_refused_without_echoing_them(row: AliasSeedRow) -> None:
    with pytest.raises(AliasSeedEntryError) as caught:
        render_scores365_alias_migration([made_up("MADE UP Other", "mu-2"), row])
    assert caught.value.position == 1
    assert "MADE" not in str(caught.value) and "drop" not in str(caught.value)


def test_made_up_no_rows_or_a_repeated_alias_are_refused() -> None:
    with pytest.raises(AliasSeedFormatError):
        render_scores365_alias_migration([])
    with pytest.raises(AliasSeedEntryError):
        render_scores365_alias_migration([made_up(), made_up(team_id="mu-2")])


# ---- the migration file --------------------------------------------------------------------------


def test_one_row_per_data_entry_in_file_order() -> None:
    entries = data_entries()
    expected = [("scores365", e["alias"], e["flashscore_team_id"]) for e in entries]
    assert sql_rows(committed()) == expected
    assert len(expected) == 40


def test_the_comment_block_states_what_it_is_and_the_row_count() -> None:
    header = committed().split("\n\n", 1)[0]
    assert all(line.startswith("--") for line in header.split("\n"))
    assert "source scores365" in header
    assert f"Rows in this file: {len(data_entries())}." in header
    assert "scores365_alias_seed.json" in header
    assert "uv run python -m fanfeed.matching.regenerate_scores365_alias_sql" in header
    assert "Do not edit by hand" in header
    assert "team_aliases_pkey" in header


def test_it_is_one_plain_values_insert_that_is_safe_to_run_twice() -> None:
    statements = [part.strip() for part in code_only(committed()).split(";") if part.strip()]
    assert len(statements) == 1
    statement = statements[0]
    assert statement.startswith("insert into public.team_aliases (source, alias, team_id)\nvalues")
    assert statement.endswith("on conflict do nothing")
    core = CORE_PATH.read_text("utf-8")
    assert "constraint team_aliases_pkey primary key (source, alias)" in core


def test_a_missing_team_must_fail_and_cannot_be_skipped_silently() -> None:
    # A select, join or filter could insert nothing for a missing team. Plain values cannot,
    # and the foreign key (which `on conflict do nothing` does not cover) then fails the file.
    code = code_only(committed()).lower()
    for word in ("select", "join", "where", "from", "exists", "do update", "exception"):
        assert re.search(rf"\b{word}\b", code) is None, word
    core = CORE_PATH.read_text("utf-8")
    assert "team_id text not null references public.teams (id)," in core


def test_every_team_id_is_a_stable_key_that_the_a08_migration_inserts() -> None:
    a08 = TEAMS_PATH.read_text("utf-8")
    teams_insert = a08.split("insert into public.teams", 1)[1].split("on conflict", 1)[0]
    inserted = set(re.findall(r"^    \('([^']+)', '", teams_insert, re.MULTILINE))
    assert len(inserted) == 40
    assert {team for _, _, team in sql_rows(committed())} == inserted


def test_no_ddl_no_supabase_only_word_and_no_transaction_statement() -> None:
    code = code_only(committed()).lower()
    words = [
        "create",
        "alter",
        "drop",
        "truncate",
        "delete",
        "update",
        "grant",
        "revoke",
        "policy",
        "security",
    ]
    words += ["begin", "commit", "rollback", "extension"]
    for word in words:
        assert re.search(rf"\b{word}\b", code) is None, word
    for word in ("auth.", "anon", "authenticated", "service_role", "supabase"):
        assert word not in code, word


def test_the_file_is_byte_exact_utf8_with_lf() -> None:
    raw = NEW_PATH.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw
    assert raw.endswith(b"\n") and not raw.endswith(b"\n\n")
    attributes = (MIGRATIONS / ".gitattributes").read_text("utf-8").splitlines()
    assert f"{MIGRATION_FILE_NAME} -text" in attributes


def test_the_runner_lists_it_sixth_and_plans_it_after_the_earlier_five() -> None:
    assert FILE_NAME.match(MIGRATION_FILE_NAME)
    found = discover_migrations(MIGRATIONS)
    assert len(found) == 7  # one later file, A18a step 3
    assert found[5].path.name == MIGRATION_FILE_NAME
    assert found[5].checksum == compute_checksum(NEW_PATH.read_bytes())
    assert found[5].version > found[4].version
    applied = {migration.version: migration.checksum for migration in found[:5]}
    assert plan_migrations(found, applied) == found[5:]


# ---- the matcher on the rows that both seed migrations insert -----------------------------------


def database_rows() -> list[AliasRow]:
    """The alias rows the database holds after all migrations, read from the SQL files."""
    sql = TEAMS_PATH.read_text("utf-8") + committed()
    return [AliasRow(Source(source), alias, team) for source, alias, team in sql_rows(sql)]


def matcher() -> AliasMatcher:
    return AliasMatcher(database_rows())


def real_teams() -> set[tuple[str, str]]:
    """(league, name) of every side of every real game, read with the step 2 sample reader.

    That reader goes through `parse_scores365_fixtures` and skips when the samples are absent.
    """
    records = [record for group in _records_by_file().values() for record in group]
    return {(r.league_name, r.home_team_name) for r in records} | {
        (r.league_name, r.away_team_name) for r in records
    }


def test_every_real_team_of_both_leagues_matches_its_own_row() -> None:
    build = matcher()
    teams = real_teams()
    team_of = {entry["alias"]: entry["flashscore_team_id"] for entry in data_entries()}
    unknown = set()
    matched: dict[str, set[str]] = {}
    for league, name in teams:
        result = build.match(Source.SCORES365, name)
        if isinstance(result, UnknownTeam):
            unknown.add(name)
            continue
        assert result.team_id == team_of[name], name
        matched.setdefault(league, set()).add(result.team_id)
    assert unknown == UNRESOLVED
    assert {league: len(ids) for league, ids in matched.items()} == {
        "premier-league": 20,
        "la-liga": 20,
    }


def _without_accents(text: str) -> str:
    split = unicodedata.normalize("NFKD", text)
    return "".join(char for char in split if not unicodedata.combining(char))


VARIANTS: Final[tuple[Callable[[str], str], ...]] = (
    str.upper,
    _without_accents,
    lambda name: "  " + name.replace(" ", "   ") + "  ",
    lambda name: "(" + name.replace(" ", "-") + ").",
)


def test_made_up_variants_of_the_real_names_match_the_same_team() -> None:
    build = matcher()
    names = sorted(name for _, name in real_teams() - set(UNRESOLVED))
    for name in names:
        expected = build.match(Source.SCORES365, name)
        assert isinstance(expected, TeamMatch)
        for change in VARIANTS:
            assert build.match(Source.SCORES365, change(name)) == expected, change(name)
    # The variants are not all no-ops: there is a real accented name among them.
    assert any(_without_accents(name) != name for name in names)


def test_made_up_unknown_and_unresolved_names_are_unknown() -> None:
    build = matcher()
    for name in ("MADE UP Rovers", "Arsenal MADE UP", "Man Utd MADE UP", "", "  ", *UNRESOLVED):
        assert build.match(Source.SCORES365, name) == UnknownTeam(Source.SCORES365, name)


def test_matching_is_per_source() -> None:
    build = matcher()
    rows = database_rows()
    keys = {
        source: {name_key(row.alias) for row in rows if row.source is source}
        for source in (Source.FLASHSCORE, Source.SCORES365)
    }
    only_one = 0
    for row in rows:
        other = Source.SCORES365 if row.source is Source.FLASHSCORE else Source.FLASHSCORE
        result = build.match(other, row.alias)
        if name_key(row.alias) not in keys[other]:
            assert isinstance(result, UnknownTeam), row.alias
            only_one += 1
        else:
            assert isinstance(result, TeamMatch) and result.team_id == row.team_id
    # Ten teams are spelled differently: ten texts on each side belong to one source only.
    assert only_one == 20


def test_an_identical_text_still_needs_a_row_of_its_own_source() -> None:
    flashscore_only = AliasMatcher(r for r in database_rows() if r.source is Source.FLASHSCORE)
    assert isinstance(flashscore_only.match(Source.FLASHSCORE, "Arsenal"), TeamMatch)
    assert isinstance(flashscore_only.match(Source.SCORES365, "Arsenal"), UnknownTeam)


def test_made_up_an_ambiguous_alias_set_cannot_be_built() -> None:
    clash = AliasRow(Source.SCORES365, "ARSENAL.", "made-up-other-team")
    with pytest.raises(AmbiguousAliasError) as caught:
        AliasMatcher([*database_rows(), clash])
    assert caught.value.source is Source.SCORES365
    assert caught.value.key == "arsenal"
    # The same text for another team under another source is no clash.
    AliasMatcher([*database_rows(), AliasRow(Source.RUBISCORE, "Arsenal", "made-up-other-team")])


def test_the_real_samples_are_unchanged_by_this_reading() -> None:
    def hashes() -> dict[str, str]:
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in SCORES365.glob("*")}

    before = hashes()
    real_teams()
    assert hashes() == before
