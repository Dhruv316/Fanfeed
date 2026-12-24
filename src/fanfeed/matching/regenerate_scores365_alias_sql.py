"""Regenerate the 365Scores alias migration from the seed data file (A18 step 3).

    uv run python -m fanfeed.matching.regenerate_scores365_alias_sql

It reads and validates `src/fanfeed/matching/data/scores365_alias_seed.json` (read only, with the
step 2 loader), builds the SQL with `render_scores365_alias_migration` and writes the migration
file as UTF-8 with LF line endings. It touches no other file, never the samples, and never a
database. A data file that cannot be used stops it with a message and exit code 1 (nothing is
written).
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from fanfeed.matching.alias_seed import ALIAS_SEED_PATH
from fanfeed.matching.alias_seed_reader import load_alias_seed
from fanfeed.matching.errors import AliasSeedError, AliasTableError, TeamSeedError
from fanfeed.matching.scores365_alias_sql import (
    MIGRATION_FILE_NAME,
    render_scores365_alias_migration,
)

MIGRATION_PATH: Final = (
    Path(__file__).resolve().parents[3] / "supabase" / "migrations" / MIGRATION_FILE_NAME
)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Regenerate the 365Scores alias migration.")
    parser.add_argument("--seed", type=Path, default=ALIAS_SEED_PATH, help="data file to read")
    parser.add_argument("--output", type=Path, default=MIGRATION_PATH, help="file to write")
    args = parser.parse_args(argv)
    try:
        text = render_scores365_alias_migration(load_alias_seed(args.seed))
    except (OSError, AliasSeedError, AliasTableError, TeamSeedError) as exc:
        print(f"cannot regenerate: {exc}")
        return 1
    args.output.write_bytes(text.encode("utf-8"))
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
