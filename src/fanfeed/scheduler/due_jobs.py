"""Pure due-job planning (A09 part 2): which jobs are due now, and the new schedule state.

No I/O, no clock reads, no database, nothing is executed. `now` is a parameter and must be
timezone-aware. The input state and the input windows are never changed. The max-jobs-at-once
setting is NOT applied here (A09a does that); it is only passed through in the result.

THE RULES
- Job kinds: `fixtures_refresh` (Flashscore, one per schedule, no match), `live_poll`
  (Flashscore, ONE per source, no match) and `ratings_poll` (Rubiscore, one per open window).
- A job key is kind + match id + source. The fixtures refresh and the live poll have no match:
  their match id is None (A12 step 1: the Flashscore day feed holds every match, so one request
  serves all of them and one job per match would repeat the same request).
- The live_poll key exists while AT LEAST ONE window is open (any open window: a not-started
  match inside its lead time, a live match, a finished match inside its grace time). With no open
  window it is DROPPED from the state. ratings_poll exists only for open windows, one per match.
  A key whose window is closed (or no longer given) is DROPPED from the state. The fixtures
  refresh key is always kept.
- A key with no history gets a random phase: its first due time is `now + u * interval` with `u`
  drawn from [0, 1), where `interval` is the longest step of that kind (live: base + jitter,
  ratings: interval + jitter). So matches that open together do not all fire in the same second.
  A new poll is therefore normally NOT due in the call that first sees it.
- The fixtures refresh has no phase: with no history it is due at once ("never run").
- A key is due when `now >= next_due_at`. It is reported once, with `due_at = next_due_at`.
- The next due time is `due_at + step`, where step is the interval plus jitter. If that is not
  after `now` (a long gap, for example after a restart or a slow cycle), it is `now + step`
  instead: the job fires ONCE, never a burst of catch-up runs, and is never due in the past.
- Steps: live = base + u * jitter (default 15 to 20 s). Ratings = interval * (1 + (2u - 1) *
  fraction) (default 270 to 330 s: plus or minus 10 %, as the A09 prompt states it). Fixtures
  refresh = its interval exactly, no jitter.
- An empty state is valid. Discarding the state (a restart) gives a valid plan: every open key
  gets a new phase, the fixtures refresh is due at once. Polling is idempotent, so nothing is lost.
- Deterministic: same input and same random source (same draws in the same order) give the same
  output. Keys are processed in sorted order and one draw is made per new key and one per fired
  jitter job. The fixtures refresh draws nothing.
- Output order: sorted by due time, then by job key (kind, match id, source).
- Enabled kinds (A09a): the optional `enabled_kinds` parameter limits the plan to the kinds that
  have a handler. Without it (the default) every kind is planned, as in A09.
- `events_poll` (A14d step 1, Flashscore, ONE per source, no match id, like `live_poll`): the
  events of each match are one request each, so one run polls the matches in turn (the handler is
  step 2). It exists only when the optional `events` input is given (the events settings and the
  ids of the matches that have a Flashscore mapping) AND `events_enabled` is true AND an open
  window of a MAPPED match is live or half time (phase LIVE) or finished inside the grace time
  (phase FINISHED). A not-started window never counts. Its step is the live step (base plus up to
  the jitter, the A09 live settings) in phase LIVE and the finished interval (no jitter, no draw)
  in phase FINISHED. A key that is more than one longest live step away when the phase turns to
  LIVE is moved to `now` plus that longest step (no draw), so a match going live is not kept
  waiting for a slow finished-phase step. Without `events` (the default) the kind is never
  planned: every plan of A09 and A12 stays exactly as it was.
- `lineups_poll` (A14b, Flashscore, ONE per source, no match id): it exists only when the optional
  `lineups` input is given, `lineups_enabled` is true and AT LEAST ONE lineup window
  (`lineup_windows.py`) is open. Its step is the search interval plus up to the jitter fraction of
  it (default 120 to 132 s). The planner does not know which matches already have a lineup: the
  handler decides what to request. Without `lineups` (the default) the kind is never planned.
- `links_refresh` (A18b, 365Scores, ONE per source, no match id): a standing job like the
  fixtures refresh, independent of the windows. It exists only when the optional `links` input is
  given and `links_enabled` is true. With no history it is due after the start delay (no draw),
  then at the interval plus up to the jitter fraction of it.
"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol

from fanfeed.domain.enums import Source
from fanfeed.scheduler.windows import WindowReason

if TYPE_CHECKING:
    from fanfeed.config.events_poll import EventsPollSettings
    from fanfeed.config.lineups_poll import LineupsPollSettings
    from fanfeed.config.links import LinksSettings
    from fanfeed.config.scheduler import SchedulerSettings
    from fanfeed.scheduler.lineup_windows import LineupWindow
    from fanfeed.scheduler.windows import WatchWindow


class JobKind(StrEnum):
    """The kinds of job the scheduler plans."""

    FIXTURES_REFRESH = "fixtures_refresh"
    LIVE_POLL = "live_poll"
    RATINGS_POLL = "ratings_poll"
    EVENTS_POLL = "events_poll"
    LINEUPS_POLL = "lineups_poll"
    LINKS_REFRESH = "links_refresh"


# The source each kind reads from (A09 prompt: Flashscore for fixtures and live, Rubiscore ratings).
JOB_SOURCE: dict[JobKind, Source] = {
    JobKind.FIXTURES_REFRESH: Source.FLASHSCORE,
    JobKind.LIVE_POLL: Source.FLASHSCORE,
    JobKind.RATINGS_POLL: Source.RUBISCORE,
    JobKind.EVENTS_POLL: Source.FLASHSCORE,
    JobKind.LINEUPS_POLL: Source.FLASHSCORE,
    JobKind.LINKS_REFRESH: Source.SCORES365,
}


class RandomSource(Protocol):
    """The only thing the planner needs from a random generator: a float in [0, 1)."""

    def random(self) -> float: ...


@dataclass(frozen=True, slots=True, order=True)
class JobKey:
    """Kind + match id + source. `match_id` is None only for the fixtures refresh.

    Ordering is by (kind text, match id text, source text), so it is stable and total.
    """

    kind: str
    match_id: str
    source: str

    @classmethod
    def of(cls, kind: JobKind, match_id: str | None, source: Source) -> "JobKey":
        text = "" if match_id is None else match_id
        return cls(kind=kind.value, match_id=text, source=source.value)


@dataclass(frozen=True, slots=True)
class JobState:
    """Schedule state of one key. `last_due_at` is None until the job was reported due once."""

    key: JobKey
    last_due_at: datetime | None
    next_due_at: datetime


@dataclass(frozen=True, slots=True)
class ScheduleState:
    """The whole schedule state: a plain immutable value, sorted by key, no handles.

    An empty state (`ScheduleState()`) is always valid.
    """

    jobs: tuple[JobState, ...] = ()

    def __post_init__(self) -> None:
        keys = [job.key for job in self.jobs]
        if len(set(keys)) != len(keys):
            raise ValueError("schedule state has a duplicate job key")
        for job in self.jobs:
            if job.next_due_at.tzinfo is None or (
                job.last_due_at is not None and job.last_due_at.tzinfo is None
            ):
                raise ValueError("schedule state times must be timezone-aware")

    def get(self, key: JobKey) -> JobState | None:
        for job in self.jobs:
            if job.key == key:
                return job
        return None


@dataclass(frozen=True, slots=True)
class EventsPlanning:
    """What the planner needs to plan `events_poll` (A14d step 1).

    `mapped_match_ids` holds the internal ids of the matches that have a Flashscore mapping (the
    window carries no mapping, so the runner passes it from the match list read).
    """

    settings: "EventsPollSettings"
    mapped_match_ids: frozenset[str]


@dataclass(frozen=True, slots=True)
class LineupPlanning:
    """What the planner needs to plan `lineups_poll` (A14b): the settings and the lineup windows."""

    settings: "LineupsPollSettings"
    windows: tuple["LineupWindow", ...]

    @property
    def wanted(self) -> bool:
        """True when the job should exist: switched on and at least one window open."""
        return self.settings.lineups_enabled and any(window.is_open for window in self.windows)


class EventsPhase(StrEnum):
    """Which interval the events poll follows: live (any live or half time match) or finished."""

    LIVE = "live"
    FINISHED = "finished"


_EVENTS_LIVE_REASONS = frozenset({WindowReason.LIVE, WindowReason.LIVE_PAST_CAP})


def events_phase(
    windows: Iterable["WatchWindow"], mapped_match_ids: Collection[str]
) -> EventsPhase | None:
    """The phase of the events poll, or None when it has no work (pure).

    Only OPEN windows of matches with a Flashscore mapping count. LIVE: one of them is live or at
    half time (also past the cap). FINISHED: none is live but one is finished inside the grace
    time. A not-started window never counts.
    """
    finished = False
    for window in windows:
        if not window.is_open or window.match_id not in mapped_match_ids:
            continue
        if window.reason in _EVENTS_LIVE_REASONS:
            return EventsPhase.LIVE
        if window.reason is WindowReason.FINISHED_IN_GRACE:
            finished = True
    return EventsPhase.FINISHED if finished else None


@dataclass(frozen=True, slots=True)
class DueJob:
    """A job that is due now. `due_at` is the moment it was scheduled for (not later than now)."""

    key: JobKey
    due_at: datetime


@dataclass(frozen=True, slots=True)
class DuePlan:
    """Result of one planning call. `max_concurrent_jobs` is the setting, passed on unchanged."""

    due: tuple[DueJob, ...]
    state: ScheduleState
    max_concurrent_jobs: int


def _require_aware(now: datetime) -> None:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")


def _draw(rng: RandomSource) -> float:
    value = rng.random()
    if not 0.0 <= value < 1.0:
        raise ValueError("random source must return a float in [0, 1)")
    return value


def _desired_keys(
    windows: Iterable["WatchWindow"],
    enabled_kinds: frozenset[JobKind] | None,
    events_phase_now: EventsPhase | None = None,
    lineups_wanted: bool = False,
    links_wanted: bool = False,
) -> set[JobKey]:
    """The keys that should exist. A kind that is not enabled gets no key (None: all enabled)."""

    def wanted(kind: JobKind) -> bool:
        return enabled_kinds is None or kind in enabled_kinds

    keys: set[JobKey] = set()
    if wanted(JobKind.FIXTURES_REFRESH):
        keys.add(JobKey.of(JobKind.FIXTURES_REFRESH, None, JOB_SOURCE[JobKind.FIXTURES_REFRESH]))
    any_open = False
    for window in windows:
        if not window.is_open:
            continue
        any_open = True
        if wanted(JobKind.RATINGS_POLL):
            keys.add(
                JobKey.of(JobKind.RATINGS_POLL, window.match_id, JOB_SOURCE[JobKind.RATINGS_POLL])
            )
    if any_open and wanted(JobKind.LIVE_POLL):
        # One job for the whole source: no match id (the day feed covers every match).
        keys.add(JobKey.of(JobKind.LIVE_POLL, None, JOB_SOURCE[JobKind.LIVE_POLL]))
    if events_phase_now is not None and wanted(JobKind.EVENTS_POLL):
        # One job for the whole source: no match id (one run polls the matches in turn).
        keys.add(JobKey.of(JobKind.EVENTS_POLL, None, JOB_SOURCE[JobKind.EVENTS_POLL]))
    if lineups_wanted and wanted(JobKind.LINEUPS_POLL):
        keys.add(JobKey.of(JobKind.LINEUPS_POLL, None, JOB_SOURCE[JobKind.LINEUPS_POLL]))
    if links_wanted and wanted(JobKind.LINKS_REFRESH):
        keys.add(JobKey.of(JobKind.LINKS_REFRESH, None, JOB_SOURCE[JobKind.LINKS_REFRESH]))
    return keys


def _max_step_seconds(
    kind: str,
    settings: "SchedulerSettings",
    events: EventsPlanning | None = None,
    phase: EventsPhase | None = None,
    lineups: LineupPlanning | None = None,
) -> float:
    """The longest step of a kind: the span the first-due phase is spread over."""
    if kind == JobKind.LINEUPS_POLL.value and lineups is not None:
        config = lineups.settings
        return config.lineups_search_interval_seconds * (1 + config.lineups_search_jitter_fraction)
    if kind == JobKind.EVENTS_POLL.value:
        return _events_max_step(settings, events, phase)
    if kind == JobKind.LIVE_POLL.value:
        return settings.live_poll_base_seconds + settings.live_poll_jitter_seconds
    if kind == JobKind.RATINGS_POLL.value:
        return settings.ratings_poll_interval_seconds * (1 + settings.ratings_poll_jitter_fraction)
    return settings.fixtures_refresh_interval_seconds


def _events_max_step(
    settings: "SchedulerSettings", events: EventsPlanning | None, phase: EventsPhase | None
) -> float:
    if phase is EventsPhase.FINISHED and events is not None:
        return events.settings.events_finished_interval_seconds
    return settings.live_poll_base_seconds + settings.live_poll_jitter_seconds


def _step_seconds(
    kind: str,
    settings: "SchedulerSettings",
    rng: RandomSource,
    events: EventsPlanning | None = None,
    phase: EventsPhase | None = None,
    lineups: LineupPlanning | None = None,
    links: "LinksSettings | None" = None,
) -> float:
    if kind == JobKind.LINKS_REFRESH.value and links is not None:
        return links.links_interval_seconds * (1 + _draw(rng) * links.links_jitter_fraction)
    if kind == JobKind.LINEUPS_POLL.value and lineups is not None:
        config = lineups.settings
        extra = _draw(rng) * config.lineups_search_jitter_fraction
        return config.lineups_search_interval_seconds * (1 + extra)
    if kind == JobKind.EVENTS_POLL.value:
        if phase is EventsPhase.FINISHED and events is not None:
            return events.settings.events_finished_interval_seconds
        return settings.live_poll_base_seconds + _draw(rng) * settings.live_poll_jitter_seconds
    if kind == JobKind.LIVE_POLL.value:
        return settings.live_poll_base_seconds + _draw(rng) * settings.live_poll_jitter_seconds
    if kind == JobKind.RATINGS_POLL.value:
        spread = (2 * _draw(rng) - 1) * settings.ratings_poll_jitter_fraction
        return settings.ratings_poll_interval_seconds * (1 + spread)
    return settings.fixtures_refresh_interval_seconds


def plan_due_jobs(
    now: datetime,
    windows: Iterable["WatchWindow"],
    settings: "SchedulerSettings",
    state: ScheduleState,
    rng: RandomSource,
    enabled_kinds: Collection[JobKind] | None = None,
    events: EventsPlanning | None = None,
    lineups: LineupPlanning | None = None,
    links: "LinksSettings | None" = None,
) -> DuePlan:
    """The jobs due at `now` and the updated state. See the module text for the rules.

    `enabled_kinds` (added in A09a) limits the plan to the kinds that have a handler: a kind
    that is not in it gets no key, so it is never due and uses up no schedule and no random
    draw. The default None means every kind, which is the A09 behavior.

    Raises `ValueError` if `now` is not timezone-aware. Nothing is executed or read.
    """
    _require_aware(now)
    enabled = None if enabled_kinds is None else frozenset(enabled_kinds)
    window_list = tuple(windows)
    phase: EventsPhase | None = None
    if events is not None and events.settings.events_enabled:
        phase = events_phase(window_list, events.mapped_match_ids)
    desired = _desired_keys(
        window_list,
        enabled,
        phase,
        lineups is not None and lineups.wanted,
        links is not None and links.links_enabled,
    )
    known = {job.key: job for job in state.jobs}

    due: list[DueJob] = []
    new_jobs: list[JobState] = []
    for key in sorted(desired):
        entry = known.get(key)
        if entry is None:
            if key.kind == JobKind.FIXTURES_REFRESH.value:
                first_due = now
            elif key.kind == JobKind.LINKS_REFRESH.value and links is not None:
                first_due = now + timedelta(seconds=links.links_start_delay_seconds)
            else:
                spread = _max_step_seconds(key.kind, settings, events, phase, lineups)
                first_due = now + timedelta(seconds=_draw(rng) * spread)
            entry = JobState(key=key, last_due_at=None, next_due_at=first_due)
        elif key.kind == JobKind.EVENTS_POLL.value and phase is EventsPhase.LIVE:
            # The phase turned to live: do not wait for a slow finished-phase step.
            latest = now + timedelta(seconds=_events_max_step(settings, events, phase))
            if entry.next_due_at > latest:
                entry = replace(entry, next_due_at=latest)
        if entry.next_due_at > now:
            new_jobs.append(entry)
            continue
        due_at = entry.next_due_at
        step = timedelta(
            seconds=_step_seconds(key.kind, settings, rng, events, phase, lineups, links)
        )
        next_due = due_at + step
        if next_due <= now:
            next_due = now + step
        due.append(DueJob(key=key, due_at=due_at))
        new_jobs.append(JobState(key=key, last_due_at=due_at, next_due_at=next_due))

    due.sort(key=lambda job: (job.due_at, job.key))
    return DuePlan(
        due=tuple(due),
        state=ScheduleState(jobs=tuple(new_jobs)),
        max_concurrent_jobs=settings.max_concurrent_jobs,
    )
