"""Regenerate the team seed file from the real samples (A08 part 3.1). Run from the project folder.

    uv run python -m fanfeed.matching.regenerate_team_seed

It reads the two real Flashscore fixtures pages in `tests/fixtures/flashscore` (read only), parses
them with the same `ReplayFetcher` and `parse_fixtures` the adapter tests use, and writes
`render_team_seed(...)` to `src/fanfeed/matching/data/team_seed.json` as UTF-8 with LF line
endings. It touches no other file and never the samples. A missing page stops it with a message
and exit code 1 (nothing is written).
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from fanfeed.domain.enums import Source
from fanfeed.matching.team_seed import SEED_PATH, render_team_seed
from fanfeed.sources.fetch.models import FetchRequest
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY, build_fixtures_url
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

SAMPLES_DIR: Final = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "flashscore"
# The two real fixtures pages (league key -> file name), the same as in the A08 tests.
SAMPLE_PAGES: Final = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}


async def _parse_pages(samples_dir: Path) -> dict[str, ParseResult[FixtureRecord]]:
    results: dict[str, ParseResult[FixtureRecord]] = {}
    for league_key, file_name in SAMPLE_PAGES.items():
        url = build_fixtures_url(league_key)
        routes = {url: ReplaySelection(file_name=file_name)}
        fetcher = ReplayFetcher(samples_dir.parent, Source.FLASHSCORE, routes=routes)
        raw = await fetcher.fetch(FetchRequest(source=Source.FLASHSCORE, url=url, expect="html"))
        results[league_key] = parse_fixtures(raw, league_key)
    return results


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Regenerate the team seed file.")
    parser.add_argument("--output", type=Path, default=SEED_PATH, help="file to write")
    parser.add_argument("--samples-dir", type=Path, default=SAMPLES_DIR, help="real samples")
    args = parser.parse_args(argv)
    missing = [name for name in SAMPLE_PAGES.values() if not (args.samples_dir / name).is_file()]
    if missing:
        print(f"cannot regenerate: sample page missing in {args.samples_dir}: {missing}")
        return 1
    results = asyncio.run(_parse_pages(args.samples_dir), loop_factory=asyncio.SelectorEventLoop)
    args.output.write_bytes(render_team_seed(results).encode("utf-8"))
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
