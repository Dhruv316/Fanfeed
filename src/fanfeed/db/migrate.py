"""Migration runner: `uv run python -m fanfeed.db.migrate`.

Reads DATABASE_URL from the environment and applies the SQL files in `supabase/migrations/` in
order. It is NOT run when the service starts (see docs/BUILD_LOG.md, build 8).

Design:
- Plain synchronous psycopg: the runner needs no event loop, so it behaves the same on Windows
  and Linux.
- Tracking table: `fanfeed_internal.applied_migrations`. A private schema keeps it out of the
  `public` schema that Supabase exposes through its API, and it does not collide with Supabase's
  own tracking table (`supabase_migrations.schema_migrations`, used by the Supabase CLI).
- Each migration runs in one transaction together with its tracking row: a failed script leaves
  nothing half applied. An advisory lock stops two runners from working at once.
- A checksum (SHA-256 of the file with line endings normalised to LF, so Windows checkouts match)
  is stored. If an applied file was edited afterwards, the runner stops and applies nothing.
- It never prints the connection URL.
"""

import argparse
import hashlib
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, LiteralString

import psycopg

from fanfeed.config.settings import SettingsError, load_settings
from fanfeed.db.errors import translate_error
from fanfeed.domain.errors import DatabaseError, MigrationError
from fanfeed.shared.redact import secret_parts

DEFAULT_DIRECTORY = Path("supabase") / "migrations"
# Supabase CLI naming: <14-digit UTC timestamp YYYYMMDDHHMMSS>_<name>.sql
FILE_NAME = re.compile(r"^(?P<version>\d{14})_(?P<name>[a-z0-9][a-z0-9_]*)\.sql$")
TRACKING_TABLE = "fanfeed_internal.applied_migrations"
LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtext('fanfeed_migrations'))"

_SETUP_SQL = (
    "CREATE SCHEMA IF NOT EXISTS fanfeed_internal",
    f"""CREATE TABLE IF NOT EXISTS {TRACKING_TABLE} (
        version text PRIMARY KEY,
        name text NOT NULL,
        checksum text NOT NULL,
        applied_at timestamptz NOT NULL DEFAULT now()
    )""",
    f"ALTER TABLE {TRACKING_TABLE} ENABLE ROW LEVEL SECURITY",
)


@dataclass(frozen=True)
class Migration:
    """One migration file."""

    version: str
    name: str
    path: Path
    sql: str
    checksum: str


def compute_checksum(content: bytes) -> str:
    """SHA-256 of the content with CRLF and lone CR turned into LF."""
    normalised = content.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(normalised).hexdigest()


def discover_migrations(directory: Path) -> list[Migration]:
    """Read every `*.sql` file in `directory`, sorted by version.

    Raises `MigrationError` for a file name that does not follow the convention or a repeated
    version. Other files (for example `.gitkeep`) are ignored.
    """
    if not directory.is_dir():
        raise MigrationError(f"migrations folder not found: {directory}")
    found: dict[str, Migration] = {}
    for path in sorted(directory.glob("*.sql")):
        match = FILE_NAME.match(path.name)
        if match is None:
            raise MigrationError(
                f"bad migration file name {path.name!r}: expected <14-digit timestamp>_<name>.sql"
            )
        version = match["version"]
        if version in found:
            raise MigrationError(f"two migrations share the version {version}")
        content = path.read_bytes()
        found[version] = Migration(
            version=version,
            name=match["name"],
            path=path,
            sql=content.decode("utf-8"),
            checksum=compute_checksum(content),
        )
    return [found[version] for version in sorted(found)]


def plan_migrations(migrations: Sequence[Migration], applied: Mapping[str, str]) -> list[Migration]:
    """Decide what to apply. `applied` maps version to the checksum stored when it was applied.

    Refuses (raises `MigrationError`) when an applied file was edited or is missing, or when a
    new migration is older than one already applied (a wrong order would skip history).
    """
    by_version = {migration.version: migration for migration in migrations}
    for version, stored in sorted(applied.items()):
        migration = by_version.get(version)
        if migration is None:
            raise MigrationError(f"migration {version} was applied but its file is missing")
        if migration.checksum != stored:
            raise MigrationError(
                f"migration {version}_{migration.name} was edited after it was applied. "
                "Never edit an applied migration: add a new one."
            )
    pending = [migration for migration in migrations if migration.version not in applied]
    if pending and applied:
        newest_applied = max(applied)
        for migration in pending:
            if migration.version < newest_applied:
                raise MigrationError(
                    f"migration {migration.version}_{migration.name} is older than the already "
                    f"applied {newest_applied}. Give it a newer timestamp."
                )
    return pending


def _literal(text: str) -> LiteralString:
    """psycopg wants literal SQL text. Ours is built from constants and our own migration files."""
    return text


def _load_applied(conn: psycopg.Connection[Any]) -> dict[str, str]:
    rows = conn.execute(_literal(f"SELECT version, checksum FROM {TRACKING_TABLE}")).fetchall()
    return {str(version): str(checksum) for version, checksum in rows}


def apply_migrations(
    url: str,
    directory: Path,
    *,
    connect_timeout_seconds: int,
    say: Callable[[str], None] = print,
) -> int:
    """Apply pending migrations. Returns how many were applied. Safe to run repeatedly."""
    migrations = discover_migrations(directory)
    secrets = secret_parts(url)
    current = "setup"
    try:
        # autocommit: we open each transaction ourselves, with `conn.transaction()`.
        with psycopg.connect(
            url,
            autocommit=True,
            connect_timeout=connect_timeout_seconds,
            prepare_threshold=None,
        ) as conn:
            for statement in _SETUP_SQL:
                conn.execute(_literal(statement))
            applied = _load_applied(conn)
            pending = plan_migrations(migrations, applied)
            say(f"Migrations found: {len(migrations)}. Already applied: {len(applied)}.")
            if not pending:
                say("Nothing to apply. The database is up to date.")
                return 0
            for migration in pending:
                current = f"{migration.version}_{migration.name}"
                say(f"Applying {current} ...")
                with conn.transaction():
                    conn.execute(LOCK_SQL)
                    # Another runner may have applied it while we waited for the lock.
                    row = conn.execute(
                        _literal(f"SELECT checksum FROM {TRACKING_TABLE} WHERE version = %s"),
                        (migration.version,),
                    ).fetchone()
                    if row is not None:
                        say("  already applied by another run, skipped")
                        continue
                    conn.execute(_literal(migration.sql))
                    conn.execute(
                        _literal(
                            f"INSERT INTO {TRACKING_TABLE} (version, name, checksum) "
                            "VALUES (%s, %s, %s)"
                        ),
                        (migration.version, migration.name, migration.checksum),
                    )
                say("  done")
            say(f"Applied {len(pending)} migration(s).")
            return len(pending)
    except psycopg.Error as exc:
        raise MigrationError(f"{current}: {translate_error(exc, secrets).message}") from None


def main(
    argv: Sequence[str] | None = None,
    environ: Mapping[str, str] | None = None,
    say: Callable[[str], None] = print,
) -> int:
    """Command line entry point. Exit codes: 0 done, 1 migration or database problem, 2 settings."""
    parser = argparse.ArgumentParser(
        prog="python -m fanfeed.db.migrate",
        description="Apply the SQL migrations to the database in DATABASE_URL.",
    )
    parser.add_argument(
        "--directory",
        type=Path,
        default=DEFAULT_DIRECTORY,
        help="folder with the migration files (default: supabase/migrations, run from the root)",
    )
    args = parser.parse_args(argv)
    try:
        settings = load_settings(environ)
    except SettingsError as exc:
        print(f"migrate: {exc}", file=sys.stderr)
        return 2
    if settings.database_url is None:
        print("migrate: DATABASE_URL is not set.", file=sys.stderr)
        return 2
    try:
        apply_migrations(
            settings.database_url.get_secret_value(),
            args.directory,
            connect_timeout_seconds=settings.db_connect_timeout_seconds,
            say=say,
        )
    except DatabaseError as exc:
        print(f"migrate: FAILED. {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
