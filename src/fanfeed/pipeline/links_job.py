"""The link job handler CORE (A18b step 2): the job kind `links_refresh`, one run per refresh.

It adds NO linking rule and no SQL: the reads, `decide_match_links`, the batch save and the league
report are the ones of the `link_fixtures` command (`link_fixtures.py`, A18a).

THE STEPS OF ONE RUN, for each league in turn, one completely before the next:
(a) ONE request through the 365Scores fixtures adapter for the league and today's day list at the
    source. No retry here: the resilience layer under the adapter does that.
(b) The matcher and the teams it knows, from the database aliases. ONE query per RUN: read after
    the first answer and used for both leagues.
(c) READ the candidate matches (one query) and their stored links (one query).
(d) DECIDE with `decide_match_links`.
(e) SAVE the `link` decisions in ONE transaction (none without a `link` decision).
(f) REPORT the counts the command prints.
(g) COVERAGE from the candidates of (c), no extra query: see `coverage_of`.

The candidates and links are read even when the day list has no game of the league, so that the
coverage is always computed.

QUERIES PER RUN, whatever the number of games or matches: 1 alias read, and per league 1 candidate
read, 1 link read and at most 1 write transaction. No connection is held during a request.

NOTHING IS KEPT between runs. Linking is idempotent, so a restart loses nothing. The handler never
creates a match, a team or an alias and never changes or removes a link. A conflict (including
`link_disagrees`) is counted and writes nothing.

TEMPORARY, to be replaced in step 3: there is NO error isolation. Any error of the adapter or of
the database leaves the run unchanged. Nothing is written for the failing league (the save comes
after its request) and the leagues after it are not processed; what an earlier league saved stays.
So no run of this step can reach the retry hint of `links_job_result`: a run that raised has no
result.

NOT REGISTERED in this step: no service or command builds this handler, so no link job runs.
"""

import time
from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import partial
from typing import Final, Protocol

from fanfeed.config.links import LinksSettings, load_links_settings
from fanfeed.config.match_link import MatchLinkSettings, load_match_link_settings
from fanfeed.db.match_links import get_link_candidates
from fanfeed.db.repositories import Connection, list_aliases
from fanfeed.domain.enums import Source
from fanfeed.matching.alias_matcher import AliasMatcher, AliasRow
from fanfeed.matching.match_link_flags import LinkAction, LinkFlagCode
from fanfeed.matching.match_links import LinkCandidate
from fanfeed.pipeline.link_fixtures import (
    LINK_SOURCE,
    REAL_LINK_HOOKS,
    DayFixturesProvider,
    LeagueLinking,
    LeagueLinkReport,
    LinkHooks,
    league_report,
    link_games,
    new_links_of,
)
from fanfeed.pipeline.link_fixtures_command import LEAGUE_KEYS, today_at_source
from fanfeed.pipeline.load_fixtures import FailureStage, LoadDatabase, LoadMode
from fanfeed.scheduler.jobs import JobContext, JobOutcome, JobResult

# The statements of one run.
ALIAS_READ_QUERIES: Final = 1
CANDIDATE_READ_QUERIES_PER_LEAGUE: Final = 1
LINK_READ_QUERIES_PER_LEAGUE: Final = 1
MAX_WRITE_TRANSACTIONS_PER_LEAGUE: Final = 1

# The command's hooks, except that the candidates are read even without a game (coverage).
LINK_JOB_HOOKS: Final = replace(
    REAL_LINK_HOOKS,
    read_candidates=partial(get_link_candidates, read_without_source_ids=True),
)


class LinkSource(DayFixturesProvider, Protocol):
    """The 365Scores fixtures adapter. One request per call."""

    @property
    def source(self) -> Source: ...


@dataclass(frozen=True, slots=True)
class LeagueCoverage:
    """Our matches of one league that kick off within the coverage horizon. Numbers only.

    `matches` counts them all. `unknown_team` of them have a team without a 365Scores alias: they
    are EXCLUDED from the percentage, linked or not. `linked` counts the linked ones among the
    others, so the percentage is `linked / (matches - unknown_team)`.
    """

    matches: int
    linked: int
    unknown_team: int


def coverage_of(
    candidates: Sequence[LinkCandidate],
    league_key: str,
    *,
    now: datetime,
    horizon: timedelta,
    known_team_ids: Collection[str],
    linked_match_ids: Collection[str],
) -> LeagueCoverage:
    """Count the candidates of `league_key` with `now <= kickoff <= now + horizon`."""
    matches = linked = unknown = 0
    for candidate in candidates:
        if candidate.league_key != league_key or not now <= candidate.kickoff <= now + horizon:
            continue
        matches += 1
        teams = (candidate.home_team_id, candidate.away_team_id)
        if any(team_id not in known_team_ids for team_id in teams):
            unknown += 1
        elif candidate.match_id in linked_match_ids:
            linked += 1
    return LeagueCoverage(matches, linked, unknown)


def _linked_match_ids(linking: LeagueLinking) -> set[str]:
    """The matches that carry a link after this run's save."""
    linked = set(linking.links.by_match)
    if linking.written is not None:
        lost = set(linking.written.conflicts)
        linked |= {match for game, match in new_links_of(linking.result) if game not in lost}
    return linked


def _league_summary(report: LeagueLinkReport, coverage: LeagueCoverage) -> dict[str, int]:
    """The command's counts. A flag code or a rare count appears only when it is not zero."""
    written = report.written
    counts = {
        "games_read": report.games_read,
        "linked_new": 0 if written is None else written.inserted,
        "already_linked": report.count(LinkAction.NO_CHANGE),
        "skipped": len(report.skipped),
        "conflicts": report.conflict_total,
        "coverage_matches": coverage.matches,
        "coverage_linked": coverage.linked,
        "coverage_unknown_team": coverage.unknown_team,
    }
    for code in LinkFlagCode:
        number = report.flag_count(code)
        if number:
            counts[f"flag_{code.value}"] = number
    if written is not None and written.already_present:
        counts["stored_during_run"] = written.already_present
    if report.write_conflicts:
        counts["write_conflicts"] = len(report.write_conflicts)
    return counts


def links_job_result(
    leagues: Sequence[tuple[LeagueLinkReport, LeagueCoverage]], *, retry_after_seconds: float
) -> JobResult:
    """Counts and flag codes only. A league that failed with a source error asks for a retry."""
    summary: dict[str, int | str] = {}
    errors: list[str] = []
    source_failed = False
    for report, coverage in leagues:
        for name, value in _league_summary(report, coverage).items():
            summary[f"{report.league_key}.{name}"] = value
        failure = report.failure
        if failure is not None:
            errors.append(f"{report.league_key}: [{failure.stage.value}] {failure.error_type}")
            source_failed = source_failed or failure.stage is FailureStage.SOURCE
    return JobResult(
        JobOutcome.FAILED if errors else JobOutcome.OK,
        summary,
        tuple(errors),
        retry_after_seconds if source_failed else None,
    )


class LinksRefresh:
    """The handler of the `links_refresh` kind. It holds no state between runs."""

    def __init__(
        self,
        *,
        database: LoadDatabase,
        adapter: LinkSource,
        match_settings: MatchLinkSettings,
        links_settings: LinksSettings,
        load_aliases: Callable[[Connection], Awaitable[Sequence[AliasRow]]] = list_aliases,
        hooks: LinkHooks = LINK_JOB_HOOKS,
        league_keys: Sequence[str] = LEAGUE_KEYS,
        timer: Callable[[], float] = time.monotonic,
    ) -> None:
        if adapter.source is not LINK_SOURCE:
            raise ValueError("the link job reads the games of 365Scores only")
        self._database = database
        self._adapter = adapter
        self._match_settings = match_settings
        self._horizon = timedelta(days=links_settings.links_coverage_horizon_days)
        self._retry = links_settings.links_retry_interval_seconds
        self._load_aliases = load_aliases
        self._hooks = hooks
        self._league_keys = tuple(league_keys)
        self._timer = timer

    async def __call__(self, context: JobContext) -> JobResult:
        now = context.now
        day = today_at_source(now)
        aliases: tuple[AliasMatcher, frozenset[str]] | None = None
        leagues: list[tuple[LeagueLinkReport, LeagueCoverage]] = []
        # TEMPORARY (step 3 adds error isolation): an error leaves this loop unchanged.
        for league_key in self._league_keys:
            started = self._timer()
            parsed = await self._adapter.fetch_fixtures(league_key, day)  # the ONE request
            if aliases is None:
                aliases = await self._read_aliases()
            matcher, known_team_ids = aliases
            linking = await link_games(
                league_key,
                parsed.records,
                database=self._database,
                matcher=matcher,
                mode=LoadMode.WRITE,
                moment=now,
                settings=self._match_settings,
                hooks=self._hooks,
            )
            report = league_report(
                league_key,
                len(parsed.records),
                {game.match_id: game for game in parsed.records},
                linking.result,
                linking.written,
                self._timer() - started,
            )
            coverage = coverage_of(
                linking.candidates,
                league_key,
                now=now,
                horizon=self._horizon,
                known_team_ids=known_team_ids,
                linked_match_ids=_linked_match_ids(linking),
            )
            leagues.append((report, coverage))
        return links_job_result(leagues, retry_after_seconds=self._retry)

    async def _read_aliases(self) -> tuple[AliasMatcher, frozenset[str]]:
        """(b): one query gives the matcher and the ids of the teams it knows for 365Scores."""
        async with self._database.connection() as conn:
            rows = await self._load_aliases(conn)
        known = frozenset(row.team_id for row in rows if row.source is LINK_SOURCE)
        return AliasMatcher(rows), known


def build_links_refresh_handler(
    *,
    database: LoadDatabase,
    adapter: LinkSource,
    match_settings: MatchLinkSettings | None = None,
    links_settings: LinksSettings | None = None,
) -> LinksRefresh:
    """The factory: the shared pool, the adapter and the settings give the handler.
    Settings not given are read from the environment."""
    return LinksRefresh(
        database=database,
        adapter=adapter,
        match_settings=load_match_link_settings() if match_settings is None else match_settings,
        links_settings=load_links_settings() if links_settings is None else links_settings,
    )
