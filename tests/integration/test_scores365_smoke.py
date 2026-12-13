"""Opt-in real-world smoke test: the 365Scores fallback adapters (A17d step 4).

It runs ONLY when the environment variable FANFEED_SMOKE_SCORES365 is exactly 1. Any other value
(unset, empty, 0, true, ...) skips it with a clear reason, and importing or collecting this file
never touches the network.

What it does when it runs: it builds the registry the normal way (`build_registry`: one real
`CurlFetcher` per source, each inside a `ResilientFetcher`) with the 365Scores attempts set to 1 on
a COPY of the default settings, and asks the four registered 365Scores adapters. It makes AT MOST
FOUR requests, in this order, and stops at the first error:
1. the fixtures of the Premier League (one day list request);
2. the fixtures of LaLiga (one day list request);
3. the events of the finished reference game (one game data request);
4. the lineups of the same game (one game data request).
No address is written in this file: the requests come from the A17 configuration.

Which day: the fixtures adapter needs a day (the day list holds one day). The default is the
next Saturday after today (UTC date), a day that is not over and, in most weeks, has games of both
leagues. It can be replaced with FANFEED_SMOKE_SCORES365_DAY (YYYY-MM-DD). UNVERIFIED: a Saturday
without a game of one league fails the "more than zero fixtures" check; the failure text says so.

Which game: by default the finished game of the real samples (Atletico Madrid v Real Betis). Its
id is read from the `_notes.md` entry of `match_detail_finished_20261211-103835.json` and checked
against the configured request builder. It can be replaced with FANFEED_SMOKE_SCORES365_GAME_ID
(an unset or empty variable means the default).

What it checks:
1. fixtures: more than zero per league; every kickoff is a valid UTC time; when the day is after
   today, most kickoffs lie in the future;
2. events of the finished game: more than zero; the goal events per team equal what the parser
   gives on the saved finished sample (a finished game does not change, so a difference means
   365Scores changed its data or a season-bound parameter went stale). Compared only for the
   default game; another game has no saved sample;
3. lineups: exactly two teams, and the goal-scoring teams are among them.

Rules (checked offline by tests/unit/test_scores365_smoke_guard.py):
- At most four requests, never a retry. After the first error the test stops.
- It prints only counts and the first three items of each list (team names with kickoff, or
  minute, kind and player). It never prints a body, a header or an address.
- It reads no credentials; the only environment variables it reads are the three named above.
- A fetch or parse error is shown as the typed error name and its short message, and fails the
  test.
"""

import asyncio
import os
import re
import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from fanfeed.config.settings import Settings
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceError
from fanfeed.sources.default_adapters import build_registry
from fanfeed.sources.fetch import CurlFetcher, FetchConfig, Fetcher, ImpersonationError
from fanfeed.sources.parsing import Capability, ParseResult, safe_description
from fanfeed.sources.records import (
    EventRecord,
    FixtureRecord,
    GoalRecord,
    LineupEntryRecord,
    SourceMatchRef,
    SubstitutionRecord,
)
from fanfeed.sources.registry import AdapterRegistry
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.scores365.events_adapter import Scores365EventsAdapter
from fanfeed.sources.scores365.fixtures_adapter import Scores365FixturesAdapter
from fanfeed.sources.scores365.request_config import (
    LA_LIGA_KEY,
    PREMIER_LEAGUE_KEY,
    build_game_url,
)

VARIABLE = "FANFEED_SMOKE_SCORES365"
GAME_ID_VARIABLE = "FANFEED_SMOKE_SCORES365_GAME_ID"
DAY_VARIABLE = "FANFEED_SMOKE_SCORES365_DAY"
ENABLED_VALUE = "1"
SHOWN_ITEMS = 3
LEAGUE_KEYS = (PREMIER_LEAGUE_KEY, LA_LIGA_KEY)
SATURDAY = 5

SAMPLES = Path(__file__).resolve().parents[1] / "fixtures" / "scores365"
NOTES_FILE = SAMPLES / "_notes.md"
FINISHED_SAMPLE_NAME = "match_detail_finished_20261211-103835.json"
DAY_FORMAT = re.compile(r"\d{4}-\d{2}-\d{2}")

GoalCounts = dict[str, int]


@dataclass(frozen=True)
class SmokeData:
    """What the four requests returned."""

    fixtures: Mapping[str, ParseResult[FixtureRecord]]
    events: ParseResult[EventRecord]
    lineups: ParseResult[LineupEntryRecord]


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
        f"{VARIABLE} is not set to {ENABLED_VALUE}. This smoke test makes up to four real "
        f"requests and only runs when {VARIABLE}={ENABLED_VALUE}."
    ),
)


# ---- what to ask for ------------------------------------------------------------------------


def default_game_id(notes_text: str) -> str:
    """The game id in the `_notes.md` URL of the finished sample, checked against the builder."""
    entry = re.search(
        rf"^## {re.escape(FINISHED_SAMPLE_NAME)}\n- URL: (\S+)$", notes_text, re.MULTILINE
    )
    if entry is None:
        raise ValueError(f"_notes.md has no entry for {FINISHED_SAMPLE_NAME}")
    url = entry.group(1)
    values = parse_qs(urlsplit(url).query).get("gameId", [])
    if len(values) != 1 or not values[0]:
        raise ValueError(f"the _notes.md entry of {FINISHED_SAMPLE_NAME} has no single gameId")
    if build_game_url(values[0]) != url:
        raise ValueError("the sample URL in _notes.md is not the configured game data URL")
    return values[0]


def game_id_from_environment(default: str, env: Mapping[str, str]) -> str:
    """The override when it is set and not empty, else the default."""
    return env.get(GAME_ID_VARIABLE) or default


def default_day(today: date) -> date:
    """The next Saturday AFTER `today` (a week later when today is a Saturday)."""
    return today + timedelta(days=(SATURDAY - today.weekday()) % 7 or 7)


def day_from_environment(default: date, env: Mapping[str, str]) -> date:
    """The override (YYYY-MM-DD) when it is set and not empty, else the default."""
    text = env.get(DAY_VARIABLE)
    if not text:
        return default
    if DAY_FORMAT.fullmatch(text) is None:
        raise ValueError(f"{DAY_VARIABLE} must be written YYYY-MM-DD")
    return date.fromisoformat(text)


def _read_notes() -> str:
    if not NOTES_FILE.is_file():
        pytest.fail("the real sample notes _notes.md are missing from tests/fixtures/scores365")
    return NOTES_FILE.read_text(encoding="utf-8")


# ---- the real stack -------------------------------------------------------------------------


def smoke_settings() -> Settings:
    """The default settings with exactly ONE 365Scores attempt (no retry), on a copy."""
    return Settings().model_copy(update={"scores365_max_attempts": 1})


def smoke_registry(
    inner: Mapping[Source, Fetcher] | None = None, settings: Settings | None = None
) -> AdapterRegistry:
    """The registry from the normal build path. Building it connects to nothing.

    Without `inner` it holds one real `CurlFetcher` per source, as the service does.
    """
    chosen = smoke_settings() if settings is None else settings
    if inner is None:
        config = FetchConfig.from_settings(chosen)
        inner = {source: CurlFetcher(source, config) for source in Source}
    return build_registry(chosen, inner)


def _describe_error(error: SourceError) -> str:
    return f"{type(error).__name__}: {safe_description(error.message)}"


async def fetch_all(registry: AdapterRegistry, day: date, game_id: str) -> SmokeData:
    """The four requests, one after the other. A typed error fails the test at once."""
    adapter = registry.adapter(Source.SCORES365, Capability.FIXTURES)
    if not isinstance(adapter, Scores365FixturesAdapter):
        pytest.fail("the registered 365Scores fixtures adapter is not the expected one")
    match = SourceMatchRef(source=Source.SCORES365, match_id=game_id)
    fixtures: dict[str, ParseResult[FixtureRecord]] = {}
    try:
        for league_key in LEAGUE_KEYS:
            fixtures[league_key] = await adapter.fetch_fixtures(league_key, day)
        events = await registry.match_detail(Source.SCORES365).fetch_events(match)
        lineups = await registry.lineups(Source.SCORES365).fetch_lineups(match)
    except SourceError as error:
        pytest.fail(_describe_error(error), pytrace=False)
    return SmokeData(fixtures=fixtures, events=events, lineups=lineups)


async def saved_goal_counts(game_id: str) -> GoalCounts:
    """The goal events per team that the events adapter gives on the saved finished sample."""
    routes = {build_game_url(game_id): ReplaySelection(file_name=FINISHED_SAMPLE_NAME)}
    replay = ReplayFetcher(SAMPLES.parent, Source.SCORES365, routes=routes)
    try:
        saved = await Scores365EventsAdapter(replay).fetch_events(
            SourceMatchRef(source=Source.SCORES365, match_id=game_id)
        )
    except SourceError as error:
        pytest.fail(f"the saved sample: {_describe_error(error)}", pytrace=False)
    finally:
        await replay.aclose()
    return goal_counts(saved.records)


# ---- the checks and the report --------------------------------------------------------------


def plain(text: str) -> str:
    """Plain ASCII: accents dropped, anything else non-ASCII becomes `?` (safe for any console)."""
    decomposed = unicodedata.normalize("NFKD", text)
    kept = (char for char in decomposed if not unicodedata.combining(char))
    return "".join(char if " " <= char < "\x7f" else "?" for char in kept)


def goal_counts(records: Sequence[EventRecord]) -> GoalCounts:
    """The number of goal events per team name, sorted by team name."""
    counts = Counter(record.team_name for record in records if isinstance(record, GoalRecord))
    return dict(sorted(counts.items()))


def lineup_team_names(records: Sequence[LineupEntryRecord]) -> list[str]:
    """The distinct team names of the lineup entries, sorted."""
    return sorted({record.team_name for record in records})


def check_fixtures(
    league_key: str, result: ParseResult[FixtureRecord], day: date, today: date, now: datetime
) -> None:
    """More than zero fixtures, valid UTC kickoffs, and (for a coming day) most in the future."""
    assert result.records, (
        f"no {league_key} fixtures on {day.isoformat()}: that day may hold no game of the league "
        f"(try another day with {DAY_VARIABLE}), or 365Scores changed its data or a "
        f"season-bound parameter went stale"
    )
    for record in result.records:
        offset = record.kickoff.utcoffset()
        assert offset == timedelta(0), f"a {league_key} kickoff is not in UTC"
    if day > today:
        coming = sum(1 for record in result.records if record.kickoff > now)
        assert coming * 2 > len(result.records), (
            f"only {coming} of {len(result.records)} {league_key} kickoffs on "
            f"{day.isoformat()} lie in the future"
        )


def check_events(result: ParseResult[EventRecord], saved: GoalCounts | None) -> None:
    """More than zero events; the goal events per team equal the saved sample's (if compared)."""
    assert result.records, "the answer held no events"
    if saved is None:
        return
    now = goal_counts(result.records)
    assert now == saved, (
        f"goal events per team are {now} now but {saved} on the saved finished sample: "
        f"365Scores changed its data, or a season-bound parameter went stale"
    )


def check_lineups(result: ParseResult[LineupEntryRecord], scoring_teams: Sequence[str]) -> None:
    """Both teams present: exactly two team names, and the goal-scoring teams are among them."""
    teams = lineup_team_names(result.records)
    assert len(teams) == 2, f"the lineups name {len(teams)} teams, expected both teams (2)"
    missing = sorted(set(scoring_teams) - set(teams))
    assert not missing, f"{len(missing)} goal-scoring team(s) are missing from the lineups"


def _kickoff_text(record: FixtureRecord) -> str:
    return record.kickoff.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def _event_line(record: EventRecord) -> str:
    player = record.player_on_name if isinstance(record, SubstitutionRecord) else record.player_name
    added = f"+{record.added_time}" if record.added_time else ""
    return f"  {record.minute}{added}' {record.type.value} {plain(player)}"


def print_report(data: SmokeData, day: date, saved: GoalCounts | None) -> None:
    """Counts and the first three items only: never raw data, headers or body text."""
    for league_key in LEAGUE_KEYS:
        result = data.fixtures[league_key]
        print(
            f"fixtures {league_key} on {day.isoformat()}: {len(result.records)}, "
            f"{result.skipped} skipped"
        )
        for record in result.records[:SHOWN_ITEMS]:
            home, away = plain(record.home_team_name), plain(record.away_team_name)
            print(f"  {home} v {away} {_kickoff_text(record)}")
    events = data.events
    print(f"events: {len(events.records)}, {events.skipped} skipped")
    now = goal_counts(events.records)
    print("goal events: " + (", ".join(f"{plain(t)} {n}" for t, n in now.items()) or "none"))
    if saved is None:
        print("saved sample goal events: not compared (another game was asked for)")
    else:
        print("saved sample goal events: " + ", ".join(f"{plain(t)} {n}" for t, n in saved.items()))
    for event in events.records[:SHOWN_ITEMS]:
        print(_event_line(event))
    lineups = data.lineups
    teams = lineup_team_names(lineups.records)
    print(f"lineups: {len(lineups.records)}, {lineups.skipped} skipped, teams: {len(teams)}")
    for entry in lineups.records[:SHOWN_ITEMS]:
        print(f"  {plain(entry.team_name)}: {plain(entry.player_name)} ({entry.role.value})")


def check_all(
    data: SmokeData, day: date, today: date, now: datetime, saved: GoalCounts | None
) -> None:
    """All checks of the smoke test, in the order of the report."""
    for league_key in LEAGUE_KEYS:
        check_fixtures(league_key, data.fixtures[league_key], day, today, now)
    check_events(data.events, saved)
    check_lineups(data.lineups, list(goal_counts(data.events.records)))


async def _run(registry: AdapterRegistry, day: date, game_id: str, compare: bool) -> None:
    try:
        data = await fetch_all(registry, day, game_id)
    finally:
        await registry.aclose()
    saved = await saved_goal_counts(game_id) if compare else None
    now = datetime.now(UTC)
    print_report(data, day, saved)
    check_all(data, day, now.date(), now, saved)


def test_scores365_real_world_smoke() -> None:
    env = process_environment()
    default = default_game_id(_read_notes())
    game_id = game_id_from_environment(default, env)
    day = day_from_environment(default_day(datetime.now(UTC).date()), env)
    try:
        registry = smoke_registry()
    except ImpersonationError as error:
        pytest.fail(f"{type(error).__name__}: {safe_description(str(error))}", pytrace=False)
    asyncio.run(
        _run(registry, day, game_id, game_id == default), loop_factory=asyncio.SelectorEventLoop
    )
