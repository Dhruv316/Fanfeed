"""The widened live read of A12 step 2: the SAME single query can also return every stored live
or half-time match. Repository functions on the recording fake connection; made-up rows."""

from datetime import UTC, datetime
from typing import Any

from fanfeed.db import live_matches
from fanfeed.db.live_matches import get_live_states
from fanfeed.db.live_store import DatabaseLiveStore
from fanfeed.domain.enums import Source
from fanfeed.pipeline.save_live import read_live_inputs
from tests.fakes.recording_connection import RecordingConnection, as_connection

KICKOFF = datetime(2026, 12, 13, 14, 0, tzinfo=UTC)


def row(match_id: str, status: str = "live") -> dict[str, Any]:
    return {
        "id": match_id,
        "kickoff": KICKOFF,
        "status": status,
        "minute": None,
        "added_time": None,
        "home_score": 0,
        "away_score": 0,
        "source": "flashscore",
    }


async def test_the_default_read_is_unchanged_and_makes_no_query_for_an_empty_list() -> None:
    fake = RecordingConnection([row("a")])
    assert await get_live_states(as_connection(fake), []) == {}
    assert fake.calls == []
    await get_live_states(as_connection(fake), ["a"])
    assert fake.calls[0].query == live_matches._GET_LIVE_STATES
    assert "half_time" not in fake.calls[0].query


async def test_include_live_is_still_one_query_with_the_ids_bound_and_fixed_statuses() -> None:
    fake = RecordingConnection([row("a"), row("b", "half_time")])
    found = await get_live_states(as_connection(fake), ["a"], include_live=True)
    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call.query == live_matches._GET_LIVE_STATES_AND_ALL_LIVE
    assert call.params == (["a"],)  # only the ids are a parameter
    assert "'live'" in call.query and "'half_time'" in call.query
    assert set(found) == {"a", "b"}  # a live match that was not asked for comes back too


async def test_include_live_runs_even_for_an_empty_id_list() -> None:
    fake = RecordingConnection([row("a")])
    found = await get_live_states(as_connection(fake), [], include_live=True)
    assert len(fake.calls) == 1 and set(found) == {"a"}


async def test_read_live_inputs_without_the_option_keeps_the_step_1_behavior() -> None:
    fake = RecordingConnection()
    store = DatabaseLiveStore(as_connection(fake))
    inputs = await read_live_inputs(store, Source.FLASHSCORE, [])
    assert fake.calls == [] and not inputs.stored
    inputs = await read_live_inputs(store, Source.FLASHSCORE, [], include_live=True)
    assert len(fake.calls) == 1  # the live read only: there was nothing to map
