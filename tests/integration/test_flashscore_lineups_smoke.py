"""Opt-in real-world smoke test: the Flashscore LINEUPS of the finished sample match (A13e).

It runs ONLY when the environment variable FANFEED_SMOKE_FLASHSCORE_LINEUPS is exactly 1. Any
other value (unset, empty, 0, true, ...) skips it with a clear reason, and importing or
collecting this file never touches the network.

What it does when it runs: it builds the real `CurlFetcher`, wraps it in a `ResilientFetcher`
with exactly ONE attempt, and hands that to `FlashscoreLineupsAdapter`. It asks for the lineups of
the FINISHED sample match once, so it makes ONE request in total. The address and the request
headers come from the A13 incidents configuration; no address is written in this file.

Which match: by default the finished match of the real samples. Its event id is read from the
entry of `lineups_finished_20261207-105333.json` in `_notes.md`, and the two team names are read
from that saved answer. They can be replaced with FANFEED_SMOKE_LINEUPS_EVENT_ID,
FANFEED_SMOKE_LINEUPS_HOME and FANFEED_SMOKE_LINEUPS_AWAY (an unset or empty variable means the
default).

What it checks:
1. the availability outcome is official;
2. both teams are present;
3. the starters per team equal what the parser gives on the SAVED finished sample. A finished
   match does not change, so a difference means Flashscore changed its data or a version-bound
   value (the query hash) went stale. Made only when the default event id is used.

Rules: ONE request, never a retry; it prints only counts and the first three players (name, role,
shirt number), never a body, a header or an address; it reads no credentials; a fetch or parse
error is shown as the typed error name and its short message and fails the test.
"""

import asyncio
import dataclasses
import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from fanfeed.config.settings import Settings
from fanfeed.domain.enums import LineupRole, Source
from fanfeed.domain.errors import SourceError
from fanfeed.sources.fetch import (
    CurlFetcher,
    FetchConfig,
    Fetcher,
    ImpersonationError,
    ResilientFetcher,
    SourcePolicy,
    source_policy_from_settings,
)
from fanfeed.sources.flashscore.incidents_config import build_incidents_url
from fanfeed.sources.flashscore.lineups_adapter import FlashscoreLineupsAdapter
from fanfeed.sources.parsing import LineupAvailability, ParseResult, safe_description
from fanfeed.sources.records import LineupEntryRecord, SourceMatchRef
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

VARIABLE = "FANFEED_SMOKE_FLASHSCORE_LINEUPS"
EVENT_ID_VARIABLE = "FANFEED_SMOKE_LINEUPS_EVENT_ID"
HOME_VARIABLE = "FANFEED_SMOKE_LINEUPS_HOME"
AWAY_VARIABLE = "FANFEED_SMOKE_LINEUPS_AWAY"
ENABLED_VALUE = "1"
SHOWN_PLAYERS = 3

SAMPLES = Path(__file__).resolve().parents[1] / "fixtures" / "flashscore"
NOTES_FILE = SAMPLES / "_notes.md"
FINISHED_SAMPLE_NAME = "lineups_finished_20261207-105333.json"
FINISHED_SAMPLE = SAMPLES / FINISHED_SAMPLE_NAME

StarterCounts = tuple[int, int]


@dataclass(frozen=True)
class LineupsTarget:
    """The match to ask for: its Flashscore event id and the two team names."""

    event_id: str
    home_team_name: str
    away_team_name: str


def process_environment() -> Mapping[str, str]:
    """The process environment: the one place this file reads it."""
    return os.environ


def smoke_enabled(env: Mapping[str, str] | None = None) -> bool:
    """True only when the switch is exactly 1. Reads the process environment by default."""
    values = process_environment() if env is None else env
    return values.get(VARIABLE) == ENABLED_VALUE


# Evaluated when the file is imported. It only reads the switch and makes no request.
pytestmark = pytest.mark.skipif(
    not smoke_enabled(),
    reason=(
        f"{VARIABLE} is not set to {ENABLED_VALUE}. This smoke test makes one real request "
        f"and only runs when {VARIABLE}={ENABLED_VALUE}."
    ),
)


def _read_sample_text(path: Path) -> str:
    if not path.is_file():
        pytest.fail(f"the real sample {path.name} is missing from tests/fixtures/flashscore")
    return path.read_text(encoding="utf-8")


def default_event_id(notes_text: str) -> str:
    """The event id in the `_notes.md` URL of the finished sample (query item `eventId`)."""
    entry = re.search(
        rf"^## {re.escape(FINISHED_SAMPLE_NAME)}\n- URL: (\S+)$", notes_text, re.MULTILINE
    )
    if entry is None:
        raise ValueError(f"_notes.md has no entry for {FINISHED_SAMPLE_NAME}")
    values = parse_qs(urlsplit(entry.group(1)).query).get("eventId", [])
    if len(values) != 1 or not values[0]:
        raise ValueError(f"the _notes.md entry of {FINISHED_SAMPLE_NAME} has no single eventId")
    return values[0]


def default_team_names(sample_text: str) -> tuple[str, str]:
    """The home and away team names as the saved finished answer writes them."""
    participants = json.loads(sample_text)["data"]["findEventById"]["eventParticipants"]
    names = {item["type"]["side"]: item["name"] for item in participants}
    return names["HOME"], names["AWAY"]


def default_target() -> LineupsTarget:
    """The finished sample match, read from `_notes.md` and from the saved answer."""
    event_id = default_event_id(_read_sample_text(NOTES_FILE))
    home, away = default_team_names(_read_sample_text(FINISHED_SAMPLE))
    return LineupsTarget(event_id, home, away)


def target_from_environment(default: LineupsTarget, env: Mapping[str, str]) -> LineupsTarget:
    """The default match with any of the three overrides applied. Empty counts as not set."""
    return LineupsTarget(
        event_id=env.get(EVENT_ID_VARIABLE) or default.event_id,
        home_team_name=env.get(HOME_VARIABLE) or default.home_team_name,
        away_team_name=env.get(AWAY_VARIABLE) or default.away_team_name,
    )


def starter_counts(
    result: ParseResult[LineupEntryRecord], home_team_name: str, away_team_name: str
) -> StarterCounts:
    """Starters of the home team and of the away team."""
    starters = [record for record in result.records if record.role is LineupRole.STARTER]
    home = sum(1 for record in starters if record.team_name == home_team_name)
    away = sum(1 for record in starters if record.team_name == away_team_name)
    return home, away


def smoke_policy() -> SourcePolicy:
    """The Flashscore policy from the default settings, with exactly ONE attempt (no retry)."""
    policy = source_policy_from_settings(Settings(), Source.FLASHSCORE)
    one_attempt = dataclasses.replace(policy.retry, max_attempts=1)
    return dataclasses.replace(policy, retry=one_attempt)


def smoke_fetcher() -> ResilientFetcher:
    """The real `CurlFetcher` inside a `ResilientFetcher`. Building it connects to nothing."""
    inner = CurlFetcher(Source.FLASHSCORE, FetchConfig())
    return ResilientFetcher(Source.FLASHSCORE, inner, smoke_policy())


def _describe_error(error: SourceError) -> str:
    return f"{type(error).__name__}: {safe_description(error.message)}"


async def fetch_lineups_once(
    fetcher: Fetcher, target: LineupsTarget
) -> ParseResult[LineupEntryRecord]:
    """ONE adapter call for the target match. A typed error fails the test."""
    adapter = FlashscoreLineupsAdapter(fetcher)
    match = SourceMatchRef(source=Source.FLASHSCORE, match_id=target.event_id)
    try:
        return await adapter.fetch_lineups(match, target.home_team_name, target.away_team_name)
    except SourceError as error:
        pytest.fail(_describe_error(error), pytrace=False)


async def saved_sample_starter_counts(target: LineupsTarget) -> StarterCounts:
    """The starters per team that the parser gives on the saved finished sample."""
    # The replay only serves the saved file for the exact configured address of the match.
    routes = {build_incidents_url(target.event_id): ReplaySelection(file_name=FINISHED_SAMPLE_NAME)}
    replay = ReplayFetcher(SAMPLES.parent, Source.FLASHSCORE, routes=routes)
    try:
        saved = await fetch_lineups_once(replay, target)
    finally:
        await replay.aclose()
    return starter_counts(saved, target.home_team_name, target.away_team_name)


def _player_line(record: LineupEntryRecord) -> str:
    return f"  {record.player_name}, {record.role.value}, shirt {record.shirt_number}"


def print_report(
    result: ParseResult[LineupEntryRecord], counts: StarterCounts, expected: StarterCounts | None
) -> None:
    """Counts and the first three players only: never raw data, headers or body text."""
    availability = result.availability.value if result.availability else "none"
    print(f"availability: {availability}")
    print(f"lineup entries: {len(result.records)}, {result.skipped} entries skipped")
    print(f"starters: home {counts[0]}, away {counts[1]}")
    if expected is None:
        print("saved sample starters: not compared (another match was asked for)")
    else:
        print(f"saved sample starters: home {expected[0]}, away {expected[1]}")
    for record in result.records[:SHOWN_PLAYERS]:
        print(_player_line(record))


def check_result(
    result: ParseResult[LineupEntryRecord],
    target: LineupsTarget,
    counts: StarterCounts,
    expected: StarterCounts | None,
) -> None:
    """The checks of the smoke test."""
    assert result.availability is LineupAvailability.OFFICIAL, (
        f"the availability is {result.availability}, not official: the lineup is not "
        "published or the data changed"
    )
    teams = {record.team_name for record in result.records}
    assert {target.home_team_name, target.away_team_name} <= teams, "a team is missing"
    if expected is not None:
        assert counts == expected, (
            f"starters per team (home, away) are {counts}, the saved finished sample gives "
            f"{expected}: Flashscore changed its data or the query hash went stale"
        )


async def _run(fetcher: Fetcher, target: LineupsTarget, compare: bool) -> None:
    try:
        result = await fetch_lineups_once(fetcher, target)
    finally:
        await fetcher.aclose()
    counts = starter_counts(result, target.home_team_name, target.away_team_name)
    expected = await saved_sample_starter_counts(target) if compare else None
    print_report(result, counts, expected)
    check_result(result, target, counts, expected)


def test_flashscore_lineups_real_world_smoke() -> None:
    default = default_target()
    target = target_from_environment(default, process_environment())
    compare = target.event_id == default.event_id
    try:
        fetcher = smoke_fetcher()
    except ImpersonationError as error:
        pytest.fail(f"{type(error).__name__}: {safe_description(str(error))}", pytrace=False)
    asyncio.run(_run(fetcher, target, compare), loop_factory=asyncio.SelectorEventLoop)
