"""`link_fixtures` (A18a step 3): one run that links 365Scores games to OUR matches.

It follows `load_fixtures` in structure. For each league key, in the order given:
1. fetch and parse the games with the 365Scores fixtures adapter (ONE request);
2. without a game, stop here: there is nothing to read or decide;
3. build the alias matcher from the database (A08 loader, A18 aliases);
4. read the candidate matches (look-back and look-ahead window of the settings, plus the matches
   the games are already linked to) and the stored links;
5. decide with `decide_match_links`;
6. WRITE mode: insert the `link` decisions in one transaction. DRY_RUN: nothing is written.
After the last league ONE query reads how many matches of each league carry a link.

THE RULES (tests/unit/test_link_fixtures.py):
- A typed source or database error fails that league only. Any other exception is a bug: it
  propagates after the fetchers and the pool have been closed.
- Skips and conflicts are reported and are NOT a failure.
- Nothing creates a match, a team or an alias. Stored links are never changed or removed.
- One request per league, no loop, no schedule. No environment read, no print, no log.
- No pooled connection is held while the games are being fetched.
"""

import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Final, Protocol, runtime_checkable

from fanfeed.config.match_link import MatchLinkSettings
from fanfeed.db.match_links import (
    LinkCoverage,
    LinkWriteResult,
    StoredLinks,
    add_match_links,
    get_link_candidates,
    get_link_coverage,
    get_match_links,
)
from fanfeed.db.repositories import Connection
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import DatabaseError, SourceError
from fanfeed.matching.alias_loader import load_alias_matcher
from fanfeed.matching.alias_matcher import AliasMatcher
from fanfeed.matching.match_link_flags import LinkAction, LinkFlag, LinkFlagCode
from fanfeed.matching.match_links import LinkCandidate, LinkResult, decide_match_links
from fanfeed.pipeline.load_fixtures import (
    MAX_FAILURE_TEXT,
    FailureStage,
    FixturesAccess,
    LeagueFailure,
    LoadDatabase,
    LoadMode,
    LoadRequestError,
)
from fanfeed.shared.redact import redact
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.scores365.request_config import (
    SCORES365_REQUEST_CONFIG,
    Scores365RequestConfig,
)

LINK_SOURCE: Final[Source] = Source.SCORES365


@runtime_checkable
class DayFixturesProvider(Protocol):
    """A fixtures adapter that takes a league key and a day (the 365Scores adapter does)."""

    async def fetch_fixtures(
        self, league_key: str | None = None, day: date | str | None = None
    ) -> ParseResult[FixtureRecord]: ...


@dataclass(frozen=True, slots=True)
class LinkHooks:
    """The database pieces, each taking an open connection. The defaults are the real ones."""

    load_matcher: Callable[[Connection], Awaitable[AliasMatcher]] = load_alias_matcher
    read_candidates: Callable[..., Awaitable[tuple[LinkCandidate, ...]]] = get_link_candidates
    read_links: Callable[
        [Connection, Source, Sequence[str], Sequence[str]], Awaitable[StoredLinks]
    ] = get_match_links
    add_links: Callable[
        [Connection, Source, Sequence[tuple[str, str]]], Awaitable[LinkWriteResult]
    ] = add_match_links
    read_coverage: Callable[
        [Connection, Source, Sequence[str]], Awaitable[tuple[LinkCoverage, ...]]
    ] = get_link_coverage


REAL_LINK_HOOKS: Final[LinkHooks] = LinkHooks()


@dataclass(frozen=True, slots=True)
class GameNote:
    """A skipped or conflicting game, as the report shows it: id, source team names, flag."""

    game_id: str
    home_team: str
    away_team: str
    flag: LinkFlag


@dataclass(frozen=True, slots=True)
class LeagueLinkReport:
    """One league. `failure` set means nothing was written for it.

    `written` is None in dry-run, when there was nothing to write and when the league failed.
    """

    league_key: str
    games_read: int
    result: LinkResult | None
    written: LinkWriteResult | None
    skipped: tuple[GameNote, ...]
    conflicts: tuple[GameNote, ...]
    write_conflicts: tuple[tuple[str, str, str], ...]  # game id, home name, away name
    failure: LeagueFailure | None
    elapsed_seconds: float

    @property
    def succeeded(self) -> bool:
        return self.failure is None

    def count(self, action: LinkAction) -> int:
        return 0 if self.result is None else self.result.action_counts[action]

    def flag_count(self, code: LinkFlagCode) -> int:
        return 0 if self.result is None else self.result.flag_counts[code]

    @property
    def conflict_total(self) -> int:
        return len(self.conflicts) + len(self.write_conflicts)


@dataclass(frozen=True, slots=True)
class LinkRunResult:
    mode: LoadMode
    leagues: tuple[LeagueLinkReport, ...]
    coverage: tuple[LinkCoverage, ...]
    coverage_failure: LeagueFailure | None
    elapsed_seconds: float

    @property
    def succeeded(self) -> bool:
        return bool(self.leagues) and all(item.succeeded for item in self.leagues)

    @property
    def failed_leagues(self) -> tuple[str, ...]:
        return tuple(item.league_key for item in self.leagues if not item.succeeded)

    @property
    def conflict_total(self) -> int:
        return sum(item.conflict_total for item in self.leagues)


def _failure(stage: FailureStage, exc: Exception) -> LeagueFailure:
    return LeagueFailure(stage, type(exc).__name__, redact(str(exc))[:MAX_FAILURE_TEXT])


@dataclass(frozen=True, slots=True)
class LeagueLinking:
    """What one league's reads, decision and save gave. Shared with the link job (A18b)."""

    candidates: tuple[LinkCandidate, ...]
    links: StoredLinks
    result: LinkResult
    written: LinkWriteResult | None  # None: dry run, or no `link` decision (no transaction)


def new_links_of(result: LinkResult) -> list[tuple[str, str]]:
    """(game id, match id) of every `link` decision."""
    return [
        (decision.game_id, decision.match_id)
        for decision in result.decisions
        if decision.action is LinkAction.LINK and decision.match_id is not None
    ]


async def link_games(
    league_key: str,
    games: Sequence[FixtureRecord],
    *,
    database: LoadDatabase,
    matcher: AliasMatcher,
    mode: LoadMode,
    moment: datetime,
    settings: MatchLinkSettings,
    hooks: LinkHooks,
) -> LeagueLinking:
    """Read, decide and (in write mode) save the games of one league."""
    game_ids = [game.match_id for game in games]
    async with database.connection() as conn:
        candidates = await hooks.read_candidates(
            conn,
            LINK_SOURCE,
            league_key,  # the seeded internal league ids are our league keys
            start=moment - timedelta(days=settings.link_lookback_days),
            end=moment + timedelta(days=settings.link_lookahead_days),
            source_ids=game_ids,
        )
        links = await hooks.read_links(
            conn, LINK_SOURCE, [item.match_id for item in candidates], game_ids
        )
    result = decide_match_links(
        games,
        league_key=league_key,
        matcher=matcher,
        candidates=candidates,
        links_by_game=links.by_game,
        links_by_match=links.by_match,
        settings=settings,
    )
    new_links = new_links_of(result)
    if mode is LoadMode.DRY_RUN or not new_links:
        return LeagueLinking(candidates, links, result, None)
    async with database.connection() as conn:
        written = await hooks.add_links(conn, LINK_SOURCE, new_links)
    return LeagueLinking(candidates, links, result, written)


def _notes(
    games: Mapping[str, FixtureRecord], result: LinkResult, action: LinkAction
) -> tuple[GameNote, ...]:
    return tuple(
        GameNote(
            decision.game_id,
            games[decision.game_id].home_team_name,
            games[decision.game_id].away_team_name,
            decision.flag,
        )
        for decision in result.decisions
        if decision.action is action and decision.flag is not None
    )


def league_report(
    league_key: str,
    games_read: int,
    games: Mapping[str, FixtureRecord],
    result: LinkResult | None,
    written: LinkWriteResult | None,
    elapsed_seconds: float,
) -> LeagueLinkReport:
    """The report of a league that did not fail. Shared with the link job (A18b)."""
    lost = () if written is None else written.conflicts
    return LeagueLinkReport(
        league_key,
        games_read,
        result,
        written,
        () if result is None else _notes(games, result, LinkAction.SKIP),
        () if result is None else _notes(games, result, LinkAction.CONFLICT),
        tuple((i, games[i].home_team_name, games[i].away_team_name) for i in lost),
        None,
        elapsed_seconds,
    )


async def _link_league(
    league_key: str,
    *,
    database: LoadDatabase,
    provider: DayFixturesProvider,
    day: date,
    mode: LoadMode,
    moment: datetime,
    settings: MatchLinkSettings,
    timer: Callable[[], float],
    hooks: LinkHooks,
) -> LeagueLinkReport:
    started = timer()
    read = 0
    try:
        parsed = await provider.fetch_fixtures(league_key, day)  # the ONE request of this league
        games = {game.match_id: game for game in parsed.records}
        read = len(parsed.records)
        result: LinkResult | None = None
        written: LinkWriteResult | None = None
        if games:
            async with database.connection() as conn:
                matcher = await hooks.load_matcher(conn)
            linking = await link_games(
                league_key,
                parsed.records,
                database=database,
                matcher=matcher,
                mode=mode,
                moment=moment,
                settings=settings,
                hooks=hooks,
            )
            result, written = linking.result, linking.written
    except SourceError as exc:
        failure = _failure(FailureStage.SOURCE, exc)
    except DatabaseError as exc:
        failure = _failure(FailureStage.DATABASE, exc)
    else:
        return league_report(league_key, read, games, result, written, timer() - started)
    return LeagueLinkReport(league_key, read, None, None, (), (), (), failure, timer() - started)


async def _close_all(database: LoadDatabase, access: FixturesAccess) -> None:
    """Close the fetchers, then the pool. Both are tried; the first error is raised."""
    errors: list[Exception] = []
    for closer in (access.aclose, database.close):
        try:
            await closer()
        except Exception as exc:
            errors.append(exc)
    if errors:
        raise errors[0]


def _check_request(league_keys: Sequence[str], config: Scores365RequestConfig) -> tuple[str, ...]:
    keys = tuple(league_keys)
    if not keys:
        raise LoadRequestError("no league was requested")
    if len(set(keys)) != len(keys):
        raise LoadRequestError("a league key was requested twice")
    for key in keys:
        config.league(key)  # raises UnknownLeagueError before anything is fetched
    return keys


async def _run(
    league_keys: Sequence[str],
    database: LoadDatabase,
    access: FixturesAccess,
    *,
    days: Mapping[str, date],
    mode: LoadMode,
    moment: datetime,
    settings: MatchLinkSettings,
    timer: Callable[[], float],
    config: Scores365RequestConfig,
    hooks: LinkHooks,
) -> LinkRunResult:
    started = timer()
    keys = _check_request(league_keys, config)
    adapter: object = access.fixtures(LINK_SOURCE)
    if not isinstance(adapter, DayFixturesProvider):
        raise LoadRequestError("the 365Scores fixtures adapter does not take a league and a day")
    reports = [
        await _link_league(
            key,
            database=database,
            provider=adapter,
            day=days[key],
            mode=mode,
            moment=moment,
            settings=settings,
            timer=timer,
            hooks=hooks,
        )
        for key in keys
    ]
    coverage: tuple[LinkCoverage, ...] = ()
    coverage_failure: LeagueFailure | None = None
    try:
        async with database.connection() as conn:
            coverage = await hooks.read_coverage(conn, LINK_SOURCE, keys)
    except DatabaseError as exc:
        coverage_failure = _failure(FailureStage.DATABASE, exc)
    return LinkRunResult(mode, tuple(reports), coverage, coverage_failure, timer() - started)


async def link_fixtures(
    league_keys: Sequence[str],
    database: LoadDatabase,
    access: FixturesAccess,
    *,
    days: Mapping[str, date],
    mode: LoadMode,
    now: datetime,
    settings: MatchLinkSettings,
    timer: Callable[[], float] = time.monotonic,
    config: Scores365RequestConfig = SCORES365_REQUEST_CONFIG,
    hooks: LinkHooks = REAL_LINK_HOOKS,
) -> LinkRunResult:
    """Run the requested leagues, one after the other. See the module text for the rules.

    `days` gives each league the day of its 365Scores day list, `now` (timezone-aware) is the
    moment the candidate window is counted from. The function closes `access` and `database`
    before it returns or raises.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    try:
        result = await _run(
            league_keys,
            database,
            access,
            days=days,
            mode=mode,
            moment=now.astimezone(UTC),
            settings=settings,
            timer=timer,
            config=config,
            hooks=hooks,
        )
    except BaseException:
        with suppress(Exception):
            await _close_all(database, access)
        raise
    await _close_all(database, access)
    return result


if __name__ == "__main__":
    # `python -m fanfeed.pipeline.link_fixtures`. The command lives in `link_fixtures_command`.
    import sys

    from fanfeed.pipeline.link_fixtures_command import main

    sys.exit(main())
