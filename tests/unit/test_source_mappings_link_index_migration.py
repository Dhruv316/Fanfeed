"""The one-link-per-match index migration (A18a step 3). Static checks only: no database."""

from pathlib import Path

from fanfeed.db.migrate import FILE_NAME, compute_checksum, discover_migrations

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "supabase" / "migrations"
NAME = "20261225120000_add_source_mappings_match_unique_index.sql"
PATH = MIGRATIONS / NAME


def statements() -> list[str]:
    text = PATH.read_text(encoding="utf-8")
    code = "\n".join(line.split("--", 1)[0] for line in text.splitlines()).lower()
    return [" ".join(part.split()) for part in code.split(";") if part.strip()]


def test_the_file_is_clean_bytes_and_git_keeps_it_exact() -> None:
    data = PATH.read_bytes()
    assert not data.startswith(b"\xef\xbb\xbf") and b"\r" not in data
    data.decode("utf-8")
    assert data.endswith(b"\n") and not data.endswith(b"\n\n")
    lines = (MIGRATIONS / ".gitattributes").read_text(encoding="utf-8").splitlines()
    assert f"{NAME} -text" in lines


def test_it_is_the_seventh_and_last_migration() -> None:
    assert FILE_NAME.match(NAME) is not None
    found = discover_migrations(MIGRATIONS)
    assert len(found) == 7
    assert found[-1].path.name == NAME
    assert found[-1].checksum == compute_checksum(PATH.read_bytes())


def test_it_creates_only_the_one_unique_index_on_the_three_columns() -> None:
    # One statement, so there is no other DDL, no role, no policy and no transaction command.
    assert statements() == [
        "create unique index if not exists source_mappings_one_link_per_match "
        "on public.source_mappings (source, kind, match_id)"
    ]
