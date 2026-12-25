"""The link job handler (A18b): the job kind `links_refresh`, one run per refresh.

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

ERROR ISOLATION (A18b step 3). A failed league has nothing written and no coverage.
    typed source error (blocked, timeout, changed format, empty result, cool-down): counted under
        its code for that league; the other league goes on. Never retried in the run.
    blocked, cool-down: both leagues use the same source, so the REST of the run stops (D12) and
        the remaining leagues are counted as `skipped_error`.
    any other unexpected exception: counted as `other` for that league, the other one goes on.
    a DATABASE error fails the run with a safe text; each save is one transaction, so nothing is
        half written, and what an earlier league saved stays.
    cancellation is NOT caught: it propagates (the runner's shutdown depends on it).
A league that failed with a source error sets the retry-sooner hint. A database or other error
does not. A run in which no league succeeded ends as `failed`, any other run as `ok`.

LOGGING. The runner writes its one line per run. This handler adds ONE line
(`links_refresh_activity`) only when a run linked new games, found a conflict, hit an error, or
has a coverage warning: internal match ids, counts, error codes and flag codes only. A coverage
warning is due when a league has unlinked matches (teams known, within the horizon) and their
NUMBER differs from the one of the previous run of this handler instance.

THE ONLY STATE kept between runs is that number per league, in memory, used for logging only. A
restart loses it, so the warning is logged once more. Linking is idempotent and state lives in the
database. The handler never creates a match, a team or an alias and never changes or removes a
link. A conflict (including `link_disagrees`) is counted and writes nothing.

It is built by a factory and registered under `links_refresh` by the service wiring and by the
`run` command, only when `FANFEED_LINKS_ENABLED` is true.
"""

import time
from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from functools import partial
from typing import Any, Final, Protocol

import structlog

from fanfeed.config.links import LinksSettings, load_links_settings
from fanfeed.config.match_link import MatchLinkSettings, load_match_link_settings
from fanfeed.db.match_links import get_link_candidates
from fanfeed.db.repositories import Connection, list_aliases
from fanfeed.domain.enums import Source
from fanfeed.domain.errors import DatabaseError, SourceError
from fanfeed.matching.alias_matcher import AliasMatcher, AliasRow
from fanfeed.matching.match_link_flags import LINK_FLAG_RULES, LinkAction, LinkFlagCode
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
from fanfeed.pipeline.load_fixtures import (
    FailureStage,
    LoadDatabase,
    LoadMode,
)
from fanfeed.scheduler.jobs import JobContext, JobOutcome, JobResult
from fanfeed.scheduler.source_error_codes import ERROR_CODES, STOPPING_CODES, error_code

# The statements of one run.
ALIAS_READ_QUERIES: Final = 1
CANDIDATE_READ_QUERIES_PER_LEAGUE: Final = 1
LINK_READ_QUERIES_PER_LEAGUE: Final = 1
MAX_WRITE_TRANSACTIONS_PER_LEAGUE: Final = 1
MAX_LOGGED_MATCH_IDS: Final = 20
OTHER_ERROR: Final = "other"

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
    unlinked_ids: tuple[str, ...] = ()  # our match ids, for the log only

    @property
    def unlinked(self) -> int:
        return self.matches - self.unknown_team - self.linked

    @property
    def percent(self) -> int | None:
        """Linked among the matches with known teams, rounded DOWN. None when there is none."""
        eligible = self.matches - self.unknown_team
        return None if eligible == 0 else 100 * self.linked // eligible


@dataclass(frozen=True, slots=True)
class LeagueError:
    """A league that failed: a fixed code and a class name, never a text of the error."""

    league_key: str
    code: str
    error_type: str
    from_source: bool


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
    unlinked: list[str] = []
    for candidate in candidates:
        if candidate.league_key != league_key or not now <= candidate.kickoff <= now + horizon:
            continue
        matches += 1
        teams = (candidate.home_team_id, candidate.away_team_id)
        if any(team_id not in known_team_ids for team_id in teams):
            unknown += 1
        elif candidate.match_id in linked_match_ids:
            linked += 1
        else:
            unlinked.append(candidate.match_id)
    return LeagueCoverage(matches, linked, unknown, tuple(unlinked))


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
    if coverage.percent is not None:
        counts["coverage_percent"] = coverage.percent
    return counts


def _totals(reports: Sequence[LeagueLinkReport]) -> dict[str, int]:
    """The counts of the leagues that did not fail, added up."""
    totals = {
        "games_read": sum(report.games_read for report in reports),
        "linked_new": sum(0 if r.written is None else r.written.inserted for r in reports),
        "already_linked": sum(report.count(LinkAction.NO_CHANGE) for report in reports),
        "conflicts": sum(report.conflict_total for report in reports),
    }
    for code in LinkFlagCode:
        if LINK_FLAG_RULES[code].action is LinkAction.SKIP:
            number = sum(report.flag_count(code) for report in reports)
            if number:
                totals[f"skipped_{code.value}"] = number
    return totals


def links_job_result(
    leagues: Sequence[tuple[LeagueLinkReport, LeagueCoverage]],
    *,
    retry_after_seconds: float,
    failed: Sequence[LeagueError] = (),
    skipped: Sequence[str] = (),
    database_error: str | None = None,
) -> JobResult:
    """Counts and flag codes only. A league that failed with a source error asks for a retry.

    `failed` are the leagues that raised, `skipped` those not tried after a blocked or cool-down
    error, `database_error` the class name of the error that ended the run.
    """
    summary: dict[str, int | str] = {}
    failures = list(failed)
    done: list[LeagueLinkReport] = []
    for report, coverage in leagues:
        if report.failure is not None:
            from_source = report.failure.stage is FailureStage.SOURCE
            error_type = report.failure.error_type
            failures.append(LeagueError(report.league_key, OTHER_ERROR, error_type, from_source))
            continue
        done.append(report)
        for name, value in _league_summary(report, coverage).items():
            summary[f"{report.league_key}.{name}"] = value
    errors: list[str] = []
    for failure in failures:
        code = failure.code if failure.code in ERROR_CODES else OTHER_ERROR
        summary[f"{failure.league_key}.errors_{code}"] = 1
        errors.append(f"{failure.league_key}: {code} ({failure.error_type})")
    for league_key in skipped:
        summary[f"{league_key}.skipped_error"] = 1
    summary.update({f"total.{name}": value for name, value in _totals(done).items()})
    if database_error is not None:
        errors.append(f"link job failed: database error ({database_error})")
    nothing_worked = not done and bool(failures or skipped)
    return JobResult(
        JobOutcome.FAILED if database_error is not None or nothing_worked else JobOutcome.OK,
        summary,
        tuple(errors),
        retry_after_seconds if any(failure.from_source for failure in failures) else None,
    )


@dataclass(slots=True)
class _Run:
    """The tally of ONE run."""

    done: list[tuple[LeagueLinkReport, LeagueCoverage]] = field(default_factory=list)
    failed: list[LeagueError] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    new_ids: dict[str, list[str]] = field(default_factory=dict)
    conflict_ids: dict[str, list[str]] = field(default_factory=dict)


def _new_match_ids(linking: LeagueLinking) -> list[str]:
    if linking.written is None:
        return []
    lost = set(linking.written.conflicts)
    return [match for game, match in new_links_of(linking.result) if game not in lost]


def _conflict_match_ids(linking: LeagueLinking) -> list[str]:
    found = {
        decision.match_id
        for decision in linking.result.decisions
        if decision.action is LinkAction.CONFLICT and decision.match_id is not None
    }
    if linking.written is not None:
        lost = set(linking.written.conflicts)
        found |= {match for game, match in new_links_of(linking.result) if game in lost}
    return sorted(found)


class LinksRefresh:
    """The handler of the `links_refresh` kind. Its only state is what was last warned about."""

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
        self._unlinked: dict[str, int] = {}  # for the coverage warning only
        self._log = structlog.get_logger("fanfeed.links")

    async def __call__(self, context: JobContext) -> JobResult:
        run = _Run()
        database_error: str | None = None
        try:
            await self._link_leagues(context.now, run)
        except DatabaseError as error:
            database_error = type(error).__name__
        self._log_activity(run, database_error)
        return links_job_result(
            run.done,
            retry_after_seconds=self._retry,
            failed=run.failed,
            skipped=run.skipped,
            database_error=database_error,
        )

    async def _link_leagues(self, now: datetime, run: _Run) -> None:
        """Each league in turn. An error stays with its league; a database error leaves."""
        day = today_at_source(now)
        aliases: tuple[AliasMatcher, frozenset[str]] | None = None
        for index, league_key in enumerate(self._league_keys):
            try:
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
            except DatabaseError:
                raise
            except Exception as error:  # CancelledError is not an Exception: it propagates
                code = error_code(error)
                from_source = isinstance(error, SourceError)
                run.failed.append(LeagueError(league_key, code, type(error).__name__, from_source))
                if code in STOPPING_CODES:
                    run.skipped.extend(self._league_keys[index + 1 :])
                    return
                continue
            run.done.append((report, coverage))
            run.new_ids[league_key] = _new_match_ids(linking)
            run.conflict_ids[league_key] = _conflict_match_ids(linking)

    def _log_activity(self, run: _Run, database_error: str | None) -> None:
        """ONE line, only when there is something to say. A failed league keeps its last count."""
        entries: list[dict[str, Any]] = []
        warned = False
        for report, coverage in run.done:
            league_key = report.league_key
            entry: dict[str, Any] = {}
            ids: list[str] = []
            new = run.new_ids[league_key]
            if new:
                entry["linked_new"] = len(new)
                ids += new
            if report.conflict_total:
                entry["conflicts"] = report.conflict_total
                ids += run.conflict_ids[league_key]
            unlinked = coverage.unlinked
            if unlinked and unlinked != self._unlinked.get(league_key):
                warned = True
                entry["unlinked"] = unlinked
                entry["coverage_percent"] = coverage.percent
                ids += coverage.unlinked_ids
            self._unlinked[league_key] = unlinked
            if not entry:
                continue
            flags = {c.value: report.flag_count(c) for c in LinkFlagCode if report.flag_count(c)}
            unique = list(dict.fromkeys(ids))
            entries.append(
                {
                    "league": league_key,
                    **entry,
                    "flags": flags,
                    "match_ids": unique[:MAX_LOGGED_MATCH_IDS],
                    "match_ids_more": max(0, len(unique) - MAX_LOGGED_MATCH_IDS),
                }
            )
        entries += [{"league": f.league_key, "error": f.code} for f in run.failed]
        entries += [{"league": key, "skipped_error": 1} for key in run.skipped]
        if database_error is not None:
            entries.append({"error": "database", "error_type": database_error})
        if not entries:
            return
        trouble = warned or run.failed or database_error or any("conflicts" in e for e in entries)
        write = self._log.warning if trouble else self._log.info
        write("links_refresh_activity", leagues=entries)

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
