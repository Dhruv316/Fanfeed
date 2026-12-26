"""The health adapter fed by the REAL job handlers (A19 step 1): their own summaries and lines.

The handlers run on the MADE UP fakes of their own tests: every match, id, time and error is made
up. This proves the adapter reads what the handlers write today, not anything about a live site.
"""

from datetime import timedelta

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    SourceBlockedError,
    SourceError,
    SourceFormatError,
    SourceTimeoutError,
)
from fanfeed.scheduler.capability_health import (
    CapabilityHealth,
    CapabilityName,
    HealthErrorCode,
    JobRun,
    build_capability_health,
)
from fanfeed.scheduler.jobs import JobResult
from tests.fakes.events_poll_fakes import MadeUpMatch
from tests.fakes.events_rig import Rig as EventsRig
from tests.fakes.lineups_fakes import Rig as LineupsRig
from tests.fakes.lineups_fakes import made_up
from tests.unit.live_update_helpers import NOW
from tests.unit.test_live_handler import FakeAdapter, context, handler_for, make_store, rec

FLASH = Source.FLASHSCORE
ERRORS = [
    (SourceBlockedError(FLASH, "made up"), HealthErrorCode.BLOCKED),
    (SourceTimeoutError(FLASH, "made up"), HealthErrorCode.TIMEOUT),
    (SourceFormatError(FLASH, "made up"), HealthErrorCode.CHANGED_FORMAT),
]


def health_of(capability: CapabilityName, result: JobResult) -> CapabilityHealth:
    update = build_capability_health(
        capability=capability,
        source=FLASH,
        previous=None,
        snapshot=None,
        run=JobRun.from_result(result),
        work_open=True,
        now=NOW,
    )
    assert update.warnings == ("no_health_snapshot",)  # every summary field was found
    return update.health


def assert_success(health: CapabilityHealth) -> None:
    assert (health.consecutive_successes, health.consecutive_failures) == (1, 0)
    assert health.last_error is HealthErrorCode.NONE


def assert_failed(health: CapabilityHealth, code: HealthErrorCode) -> None:
    assert (health.consecutive_successes, health.consecutive_failures) == (0, 1)
    assert health.last_error is code


async def test_the_live_job_success() -> None:
    adapter = FakeAdapter(today=([rec(1)],))
    result = await handler_for(make_store(), adapter)(context())
    assert_success(health_of(CapabilityName.LIVE_STATE, result))


@pytest.mark.parametrize(("error", "code"), ERRORS)
async def test_the_live_job_failure(error: SourceError, code: HealthErrorCode) -> None:
    result = await handler_for(make_store(), FakeAdapter(today=(error,)))(context())
    assert_failed(health_of(CapabilityName.LIVE_STATE, result), code)


async def test_the_events_job_success() -> None:
    result = await EventsRig([MadeUpMatch(1)], []).run()
    assert_success(health_of(CapabilityName.EVENTS, result))


@pytest.mark.parametrize(("error", "code"), ERRORS)
async def test_the_events_job_failure(error: SourceError, code: HealthErrorCode) -> None:
    rig = EventsRig([MadeUpMatch(1)], [])
    rig.adapter.answer_all(error)
    assert_failed(health_of(CapabilityName.EVENTS, await rig.run()), code)


async def test_the_lineups_job_success() -> None:
    result = await LineupsRig([made_up(1)]).run()
    assert_success(health_of(CapabilityName.LINEUPS, result))


@pytest.mark.parametrize(("error", "code"), ERRORS)
async def test_the_lineups_job_failure(error: SourceError, code: HealthErrorCode) -> None:
    result = await LineupsRig([made_up(1)], default=error).run()
    assert_failed(health_of(CapabilityName.LINEUPS, result), code)


async def test_the_lineups_job_with_nothing_to_do_counts_nothing() -> None:
    rig = LineupsRig([made_up(1, kickoff=NOW + timedelta(days=1), mapped=False)])
    health = health_of(CapabilityName.LINEUPS, await rig.run())
    assert health == CapabilityHealth(CapabilityName.LINEUPS, FLASH, work_open=True)
