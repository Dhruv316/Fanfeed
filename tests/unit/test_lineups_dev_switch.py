"""A14b step 2: the lineups DEV SWITCH (`FANFEED_SOURCES_FROM_SAMPLES`). Offline.

The two real lineup samples are only READ; tests that need them skip with a reason when one is
absent, and a hash check proves no test changed a sample. Nothing touches the network.
"""

import hashlib
from collections.abc import Iterator
from pathlib import Path

import pytest

from fanfeed.config.service import load_service_settings
from fanfeed.config.settings import Settings, SettingsError, load_settings
from fanfeed.domain.errors import SourceEmptyResultError
from fanfeed.pipeline.load_fixtures_command import (
    OFFICIAL_LINEUPS_SAMPLE,
    PREDICTED_LINEUPS_EVENT_ID,
    PREDICTED_LINEUPS_SAMPLE,
    CommandError,
    build_samples_lineups,
)
from fanfeed.scheduler.service_wiring import build_source_side
from fanfeed.sources.capabilities import LineupsProvider
from fanfeed.sources.parsing import LineupAvailability, ParseResult
from fanfeed.sources.records import LineupEntryRecord, SourceMatchRef
from tests.unit.conftest import FIXTURES

FOLDER = FIXTURES / "flashscore"
OFFICIAL_ID = "byL7b0nn"  # the eventId of the official sample's URL in _notes.md
PREDICTED_PAGE = "lineups_lineup_unpublished_20261219-151849.html"
needs_samples = pytest.mark.skipif(
    not all(
        (FOLDER / name).is_file()
        for name in (OFFICIAL_LINEUPS_SAMPLE, PREDICTED_LINEUPS_SAMPLE, "_notes.md")
    ),
    reason="the real lineup samples (official byL7b0nn, predicted OK3mBwWi) are not present",
)


def hash_tree(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture(autouse=True)
def samples_stay_unchanged() -> Iterator[None]:
    before = hash_tree(FIXTURES)
    yield
    assert hash_tree(FIXTURES) == before, "a real sample file changed"


@pytest.fixture(autouse=True)
def no_network_client(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("a network client was created")

    monkeypatch.setattr("fanfeed.sources.fetch.curl_fetcher.CurlFetcher", refuse)


@pytest.fixture
def settings() -> Settings:
    return load_settings({"DATABASE_URL": "postgresql://u:pw-made-up-5@db.invalid:5432/postgres"})


async def ask(
    adapter: LineupsProvider, event_id: str, home: str, away: str
) -> ParseResult[LineupEntryRecord]:
    from fanfeed.sources.flashscore.lineups_adapter import FlashscoreLineupsAdapter

    assert isinstance(adapter, FlashscoreLineupsAdapter)
    return await adapter.fetch_lineups(
        SourceMatchRef(source=adapter.source, match_id=event_id), home, away
    )


@needs_samples
async def test_the_official_id_is_served_the_official_sample() -> None:
    adapter, close = build_samples_lineups(FIXTURES)
    result = await ask(adapter, OFFICIAL_ID, "Arsenal", "Manchester Utd")
    assert result.availability is LineupAvailability.OFFICIAL
    assert len(result.records) == 40
    assert {r.team_name for r in result.records} == {"Arsenal", "Manchester Utd"}
    await close()


@needs_samples
async def test_the_predicted_id_is_served_the_predicted_sample() -> None:
    adapter, close = build_samples_lineups(FIXTURES)
    result = await ask(adapter, PREDICTED_LINEUPS_EVENT_ID, "Liverpool", "Tottenham")
    assert result.availability is LineupAvailability.PREDICTED
    assert not result.records
    await close()


@needs_samples
@pytest.mark.parametrize("event_id", ["tUkaf7Sj", "Y1N6nuy1", "zzzzzzzz"])
async def test_any_other_id_gets_the_empty_result_error(event_id: str) -> None:
    # tUkaf7Sj and Y1N6nuy1 have saved answers with lineups too, but are not one of the two.
    adapter, close = build_samples_lineups(FIXTURES)
    with pytest.raises(SourceEmptyResultError):
        await ask(adapter, event_id, "Home", "Away")
    await close()


@pytest.mark.skipif(not (FOLDER / PREDICTED_PAGE).is_file(), reason="the match page is absent")
def test_the_predicted_id_is_the_one_of_the_saved_match_page() -> None:
    page = (FOLDER / PREDICTED_PAGE).read_text(encoding="utf-8")
    assert f'"eventId":"{PREDICTED_LINEUPS_EVENT_ID}"' in page
    assert f"?mid={PREDICTED_LINEUPS_EVENT_ID}" in page


@needs_samples
async def test_the_samples_side_holds_the_lineups_adapter_beside_an_unchanged_events_one(
    settings: Settings,
) -> None:
    side = build_source_side(settings, from_samples=True, samples_dir=FIXTURES)
    assert side.lineups is not None
    assert side.events is not None
    result = await ask(side.lineups, OFFICIAL_ID, "Arsenal", "Manchester Utd")
    assert result.availability is LineupAvailability.OFFICIAL
    # The events replay is its own: the predicted id stays unknown to it, the real one known.
    events_ref = SourceMatchRef(source=side.events.source, match_id=PREDICTED_LINEUPS_EVENT_ID)
    with pytest.raises(SourceEmptyResultError):
        await side.events.fetch_events(events_ref, "Liverpool", "Tottenham")
    finished = SourceMatchRef(source=side.events.source, match_id="tUkaf7Sj")
    assert (await side.events.fetch_events(finished, "Atl. Madrid", "Betis")).records
    await side.aclose()
    await side.aclose()


def test_missing_samples_are_a_clear_error(tmp_path: Path) -> None:
    with pytest.raises(CommandError, match="FANFEED_SOURCES_FROM_SAMPLES"):
        build_samples_lineups(tmp_path)


def test_production_still_refuses_the_switch() -> None:
    with pytest.raises(SettingsError, match="FANFEED_SOURCES_FROM_SAMPLES"):
        load_service_settings("production", {"FANFEED_SOURCES_FROM_SAMPLES": "true"})
