"""The lineups poll in the wiring, in `/health` and on the dev switch (A14b). Offline."""

import json
import shutil
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from fanfeed.api import create_app
from fanfeed.config.lineups_poll import LineupsPollSettings
from fanfeed.config.service import load_wiring_config
from fanfeed.config.settings import Settings, SettingsError
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.domain.errors import SourceEmptyResultError, SourceTimeoutError
from fanfeed.pipeline.load_fixtures_command import (
    SAMPLE_LINEUPS,
    CommandError,
    build_samples_lineups,
)
from fanfeed.scheduler.due_jobs import JobKind
from fanfeed.scheduler.health_report import (
    LINEUPS_SUMMARY_KEYS,
    SourceTelemetry,
    build_scheduler_report,
)
from fanfeed.scheduler.service_status import SchedulerState, SchedulerStatusHolder
from fanfeed.sources.parsing import LineupAvailability
from fanfeed.sources.records import SourceMatchRef
from tests.fakes.lineups_fakes import Rig, made_up, official_answer
from tests.fakes.runner_fakes import START, FixedRandom, made_up_match, make_runner
from tests.fakes.service_fakes import asgi_get
from tests.unit.conftest import FIXTURES

FLASHSCORE = FIXTURES / "flashscore"
SECRET = "SECRETTOKEN-4c1d"


def samples_present() -> bool:
    return all((FLASHSCORE / name).is_file() for _, name in SAMPLE_LINEUPS)


needs_samples = pytest.mark.skipif(not samples_present(), reason="real lineup samples are absent")


def test_a_wrong_lineups_setting_stops_the_start_only_with_the_scheduler_on() -> None:
    bad = {"FANFEED_LINEUPS_MAX_MATCHES_PER_RUN": "0"}
    assert load_wiring_config("local", bad).lineups is None
    with pytest.raises(SettingsError, match="FANFEED_LINEUPS_MAX_MATCHES_PER_RUN"):
        load_wiring_config("local", bad | {"FANFEED_SCHEDULER_ENABLED": "true"})


@needs_samples
async def test_health_lists_the_lineups_poll_with_counts_only() -> None:
    soon = START + timedelta(hours=1)  # MADE UP, on the runner's clock
    matches = [made_up(1, kickoff=soon), made_up(2, kickoff=soon)]
    rig = Rig(matches, default=official_answer())
    rig.clock.advance((START - rig.clock.now()).total_seconds())
    rig.adapter.answers["fs02"] = SourceTimeoutError(
        Source.FLASHSCORE, f"https://made-up.invalid/?token={SECRET} Arsenal"
    )
    upcoming = made_up_match(
        "m1", status=MatchStatus.NOT_STARTED, kickoff=START + timedelta(hours=1)
    )
    setup = make_runner(
        {JobKind.LINEUPS_POLL: rig.handler},
        matches=[upcoming],
        rng=FixedRandom(0.0),
        lineups_settings=LineupsPollSettings(),
    )
    await setup.runner.run_once()
    status = SchedulerStatusHolder(SchedulerState.RUNNING)
    status.watch_runner(setup.runner)
    app = create_app(
        Settings(),
        scheduler_reader=lambda: build_scheduler_report(
            enabled=True, status=status, telemetry=SourceTelemetry()
        ),
    )
    code, body = await asgi_get(app)
    assert code == 200
    text = json.dumps(body)
    job: dict[str, Any] = json.loads(text)["scheduler"]["jobs"]["lineups_poll"]
    assert job["ok"] == 1
    assert job["summary"]["in_window"] == 2 and job["summary"]["errors_timeout"] == 1
    assert set(job["summary"]) <= LINEUPS_SUMMARY_KEYS
    for secret in (SECRET, "made-up.invalid", "Arsenal", "Manchester", "fs0", "m-0"):
        assert secret not in text, secret


async def test_health_leaves_the_job_out_without_a_handler() -> None:
    setup = make_runner({}, matches=[])
    await setup.runner.start()
    status = SchedulerStatusHolder(SchedulerState.RUNNING)
    status.watch_runner(setup.runner)
    report = build_scheduler_report(enabled=True, status=status, telemetry=SourceTelemetry())
    assert "lineups_poll" not in report.model_dump(mode="json")["jobs"]
    await setup.runner.shutdown()


@needs_samples
async def test_the_dev_switch_serves_each_sample_for_its_own_id_only() -> None:
    adapter, close = build_samples_lineups(FIXTURES)

    def ref(event_id: str) -> SourceMatchRef:
        return SourceMatchRef(source=Source.FLASHSCORE, match_id=event_id)

    official = await adapter.fetch_lineups(ref("byL7b0nn"), "Arsenal", "Manchester Utd")
    assert official.availability is LineupAvailability.OFFICIAL and len(official.records) == 40
    predicted = await adapter.fetch_lineups(ref("OK3mBwWi"), "Liverpool", "Tottenham")
    assert predicted.availability is LineupAvailability.PREDICTED and predicted.records == ()
    with pytest.raises(SourceEmptyResultError):
        await adapter.fetch_lineups(ref("tUkaf7Sj"), "Atl. Madrid", "Betis")
    await close()


@needs_samples
def test_the_sample_event_ids_match_the_saved_notes_and_page() -> None:
    notes = (FLASHSCORE / "_notes.md").read_text(encoding="utf-8")
    assert "eventId=byL7b0nn" in notes
    page = FLASHSCORE / "lineups_lineup_unpublished_20261219-151849.html"
    assert "mid=OK3mBwWi" in page.read_text(encoding="utf-8", errors="replace")


def test_the_dev_switch_without_samples_says_so(tmp_path: Path) -> None:
    (tmp_path / "flashscore").mkdir()
    with pytest.raises(CommandError, match="lineups sample"):
        build_samples_lineups(tmp_path)


@needs_samples
async def test_the_dev_switch_works_with_only_one_sample(tmp_path: Path) -> None:
    (tmp_path / "flashscore").mkdir()
    name = SAMPLE_LINEUPS[0][1]
    shutil.copyfile(FLASHSCORE / name, tmp_path / "flashscore" / name)
    _, close = build_samples_lineups(tmp_path)
    await close()


def test_production_still_refuses_the_dev_switch() -> None:
    with pytest.raises(SettingsError, match="development switch"):
        load_wiring_config("production", {"FANFEED_SOURCES_FROM_SAMPLES": "true"})
