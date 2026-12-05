"""Regenerate the team seed migration from the seed file (A08 part 3.2). Run from the root.

    uv run python -m fanfeed.matching.regenerate_team_seed_sql

It reads the committed seed file `src/fanfeed/matching/data/team_seed.json` (read only), builds
the SQL with `render_team_seed_migration` and writes it to
`supabase/migrations/20261205120000_seed_teams_and_aliases.sql` as UTF-8 with LF line endings.
It touches no other file, never the samples, and never a database. A seed file that cannot be
used stops it with a message and exit code 1 (nothing is written).
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from fanfeed.matching.errors import TeamSeedError
from fanfeed.matching.team_seed import SEED_PATH
from fanfeed.matching.team_seed_reader import load_team_seed
from fanfeed.matching.team_seed_sql import MIGRATION_FILE_NAME, render_team_seed_migration

MIGRATION_PATH: Final = (
    Path(__file__).resolve().parents[3] / "supabase" / "migrations" / MIGRATION_FILE_NAME
)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Regenerate the team seed migration.")
    parser.add_argument("--seed", type=Path, default=SEED_PATH, help="seed file to read")
    parser.add_argument("--output", type=Path, default=MIGRATION_PATH, help="file to write")
    args = parser.parse_args(argv)
    try:
        text = render_team_seed_migration(load_team_seed(args.seed))
    except (OSError, TeamSeedError) as exc:
        print(f"cannot regenerate: {exc}")
        return 1
    args.output.write_bytes(text.encode("utf-8"))
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
