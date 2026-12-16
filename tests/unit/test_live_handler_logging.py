"""The live handler's log line (A12 step 2). All data is MADE UP; record shapes are real.

The runner writes its own one line per job run (tested in the runner tests). The handler adds ONE
more line (`live_poll_activity`) only when a run applied, held or confirmed a change or raised a
flag worth reading. A run that changed nothing logs nothing. No secret, body, name or URL appears.
"""

import json
from collections.abc import MutableMapping, Sequence
from datetime import timedelta
from typing import Any

from structlog.testing import capture_logs

from fanfeed.domain.enums import MatchStatus
from tests.unit.live_update_helpers import NOW, record
from tests.unit.test_live_handler import (
    SECRET,
    FakeAdapter,
    context,
    handler_for,
    make_store,
    rec,
    stored_match,
)

S = MatchStatus
EVENT = "live_poll_activity"


def activity(logs: Sequence[MutableMapping[str, Any]]) -> list[MutableMapping[str, Any]]:
    return [entry for entry in logs if entry["event"] == EVENT]


async def test_made_up_a_run_that_changed_nothing_logs_nothing_at_all() -> None:
    store = make_store(stored_match(0, S.LIVE, 1, 0), stored_match(1, S.NOT_STARTED, None, None))
    unknown = record(match_id=f"unknown-{SECRET}", status=S.LIVE, home_score=0, away_score=0)
    feed = [rec(0, S.LIVE, 1, 0), rec(1, S.NOT_STARTED, None, None), unknown]
    adapter = FakeAdapter(today=[feed])
    handler = handler_for(store, adapter)
    with capture_logs() as logs:
        for step in range(5):
            result = await handler(context(step))
    assert logs == []  # not even for `minute_unavailable` or the unmapped record
    assert result.summary["flag_minute_unavailable"] == 1
    assert result.summary["unmapped"] == 1


async def test_made_up_a_run_that_applied_a_change_logs_one_line_with_the_match_id() -> None:
    store = make_store(stored_match(0), stored_match(1))
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 1, 0), rec(1, S.LIVE, 0, 0)]])
    with capture_logs() as logs:
        await handler_for(store, adapter)(context())
    lines = activity(logs)
    assert len(lines) == 1 and len(logs) == 1
    line = lines[0]
    assert line["match_ids"] == ["made-up-m0"]
    assert (line["applied"], line["held"], line["flagged"]) == (1, 0, 0)
    assert line["flags"] == []


async def test_made_up_a_held_change_logs_one_line_with_the_flag_codes() -> None:
    store = make_store(stored_match(0, S.LIVE, 2, 1))
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 1, 1)]])
    with capture_logs() as logs:
        await handler_for(store, adapter)(context())
    (line,) = activity(logs)
    assert line["match_ids"] == ["made-up-m0"]
    assert (line["held"], line["applied"]) == (1, 0)
    assert "score_decrease" in line["flags"]
    assert "minute_unavailable" not in line["flags"]


async def test_made_up_a_confirmed_change_logs_one_line_and_the_flag_is_named() -> None:
    store = make_store(stored_match(0, S.LIVE, 2, 1))
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 1, 1)]])
    handler = handler_for(store, adapter)
    with capture_logs() as logs:
        await handler(context(0))
        await handler(context(1))
    first, second = activity(logs)
    assert first["held"] == 1
    assert (second["applied"], second["confirmed"]) == (1, 1)
    assert "score_decrease" in second["flags"]  # what was accepted is in the line


async def test_made_up_a_flag_that_stays_on_is_logged_when_it_appears_not_at_every_poll() -> None:
    old = NOW - timedelta(hours=6)  # a live status for a kickoff too long ago: `kickoff_suspect`
    store = make_store(stored_match(0, S.LIVE, 1, 0, kickoff=old))
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 1, 0)]])
    handler = handler_for(store, adapter)
    with capture_logs() as logs:
        results = [await handler(context(step)) for step in range(6)]
    (line,) = activity(logs)  # once, not six times
    assert line["flags"] == ["kickoff_suspect"] and line["match_ids"] == ["made-up-m0"]
    assert all(result.summary["flag_kickoff_suspect"] == 1 for result in results)


async def test_made_up_a_match_missing_from_the_feed_is_logged_once() -> None:
    store = make_store(stored_match(0), stored_match(1))
    adapter = FakeAdapter(today=[[rec(0, S.LIVE, 0, 0)]], previous=[[]])
    handler = handler_for(store, adapter)
    with capture_logs() as logs:
        for step in range(8):
            await handler(context(step))
    lines = activity(logs)
    assert len(lines) == 1  # the third absent poll reports it; later polls stay quiet
    assert lines[0]["flags"] == ["missing_from_feed"]
    assert lines[0]["match_ids"] == ["made-up-m1"]


async def test_made_up_an_empty_feed_flag_is_logged_without_a_match_id() -> None:
    store = make_store(stored_match(0))
    adapter = FakeAdapter(today=[[]], previous=[[]])
    with capture_logs() as logs:
        await handler_for(store, adapter)(context())
    (line,) = activity(logs)
    assert line["flags"] == ["empty_feed"] and line["match_ids"] == []


async def test_made_up_no_secret_body_name_or_url_reaches_any_log_line() -> None:
    store = make_store(stored_match(0, S.LIVE, 2, 1), stored_match(1), stored_match(2))
    unknown = record(match_id=f"unknown-{SECRET}", status=S.LIVE, home_score=9, away_score=9)
    adapter = FakeAdapter(
        today=[
            [rec(0, S.LIVE, 0, 0), rec(1, S.LIVE, 1, 0), unknown],
            [rec(0, S.LIVE, 0, 0), rec(1, S.LIVE, 1, 0)],
        ],
        previous=[[]],
    )
    handler = handler_for(store, adapter)
    with capture_logs() as logs:
        for step in range(4):
            await handler(context(step))
    assert activity(logs)  # something was logged, so the check below means something
    text = json.dumps(logs, default=str)
    for forbidden in (SECRET, "http", "postgresql", "password", "unknown-", "src-"):
        assert forbidden not in text
    for line in activity(logs):
        assert set(line) <= {
            "event",
            "log_level",
            "applied",
            "held",
            "confirmed",
            "flagged",
            "match_ids",
            "match_ids_more",
            "flags",
        }
