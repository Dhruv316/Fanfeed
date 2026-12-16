"""A11 step 2: the whole function stays pure, fast enough, and the modules stay free of I/O.

MADE UP data. Pure = no network, no clock, no randomness, inputs never changed (deep copies are
compared before and after, `HoldState` included).
"""

import copy
import re
import socket
import statistics
import time
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import Source
from fanfeed.sources.records import LiveStateRecord
from fanfeed.validate.live_update import decide_live_update
from fanfeed.validate.live_update_flags import LiveFlagCode
from fanfeed.validate.live_update_types import (
    AbsenceCount,
    HoldState,
    LiveAction,
    LiveField,
    PendingHold,
    StoredLiveState,
)
from tests.unit.live_update_helpers import NOW, SETTINGS, change, record, stored
from tests.unit.live_update_sim import other


def _busy_call() -> tuple[object, ...]:
    """Every path at once: apply, hold, confirm, clear, restart, expire, unmapped, absent, other."""
    states = {
        "apply": stored(match_id="apply", home_score=0, away_score=0),
        "hold": stored(match_id="hold", home_score=2, away_score=1),
        "confirm": stored(match_id="confirm", home_score=4, away_score=1),
        "clear": stored(match_id="clear", home_score=4, away_score=1),
        "restart": stored(match_id="restart", home_score=4, away_score=1),
        "expire": stored(match_id="expire", home_score=4, away_score=1),
        "gone": stored(match_id="gone"),
        "other": stored(match_id="other", home_score=4, away_score=1),
    }

    def hold(key: str, value: int, age: float = 15.0, polls: int = 1) -> PendingHold:
        return PendingHold(
            match_id=key,
            changes=(change(LiveField.HOME_SCORE, value),),
            flags=(LiveFlagCode.SCORE_DECREASE,),
            since=NOW - timedelta(seconds=age),
            agreeing_polls=polls,
            source=Source.FLASHSCORE,
        )

    records = [
        record(match_id="s-apply", home_score=1, away_score=0),
        record(match_id="s-hold", home_score=0, away_score=0),
        record(match_id="s-confirm", home_score=3, away_score=1),
        record(match_id="s-clear", home_score=4, away_score=1),
        record(match_id="s-restart", home_score=1, away_score=1),
        record(match_id="s-expire", home_score=3, away_score=1),
        record(match_id="s-stranger"),
    ]
    confirming = [other(match_id="o-other", home_score=3, away_score=1)]
    pending = (
        hold("clear", 3),
        hold("confirm", 3),
        hold("expire", 3, age=999),
        hold("other", 3),
        hold("restart", 3),
    )
    ids = {f"s-{key}": key for key in states} | {"o-other": "other"}
    state = HoldState(holds=pending, absences=(AbsenceCount("gone", 2),))
    return states, records, ids, state, confirming, NOW, SETTINGS


def test_every_path_in_one_call_and_the_result_is_deterministic() -> None:
    args = _busy_call()
    before = copy.deepcopy(args)
    first = decide_live_update(*args)  # type: ignore[arg-type]
    second = decide_live_update(*args)  # type: ignore[arg-type]
    assert first == second
    assert args == before  # nothing mutated: stored, records, mapping, HoldState, confirming
    actions = {d.source_match_id: d.action for d in first.decisions}
    assert actions["s-apply"] is LiveAction.APPLY
    assert actions["s-hold"] is LiveAction.HOLD
    assert actions["s-confirm"] is LiveAction.APPLY  # the second agreeing poll
    assert actions["s-clear"] is LiveAction.NO_CHANGE
    assert actions["s-restart"] is LiveAction.HOLD
    assert actions["s-expire"] is LiveAction.HOLD  # a fresh hold after the expiry
    assert actions["s-stranger"] is LiveAction.SKIP
    assert actions["o-other"] is LiveAction.APPLY  # confirmed by the other source alone
    assert [m.match_id for m in first.missing_live] == ["gone"]
    counts = first.counts
    assert (counts.confirmed, counts.cleared, counts.expired, counts.missing_live) == (2, 1, 1, 1)


def test_an_empty_feed_call_does_not_mutate_either() -> None:
    args = list(_busy_call())
    args[1] = []
    before = copy.deepcopy(args)
    decide_live_update(*args)  # type: ignore[arg-type]
    assert args == before


def test_no_network_and_no_clock_in_the_busy_call() -> None:
    def boom(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("the decision function must not use the network or a clock")

    with (
        patch.object(socket, "socket", boom),
        patch.object(time, "time", boom),
        patch.object(time, "monotonic", boom),
        patch.object(time, "perf_counter", boom),
    ):
        result = decide_live_update(*_busy_call())  # type: ignore[arg-type]
    assert len(result.decisions) == 8


def test_all_rule_modules_import_no_io_clock_or_random() -> None:
    root = Path(__file__).resolve().parents[2] / "src" / "fanfeed"
    names = [
        "validate/live_update.py",
        "validate/live_update_absence.py",
        "validate/live_update_types.py",
        "validate/live_update_flags.py",
        "validate/live_status_order.py",
    ]
    forbidden = re.compile(
        r"^\s*(import|from)\s+(time|random|socket|asyncio|psycopg|sqlite3|secrets|os|requests)\b"
        r"|\.now\(|\.utcnow\(|\.today\(",
        re.MULTILINE,
    )
    for name in names:
        assert forbidden.search((root / name).read_text(encoding="utf-8")) is None, name


# ---- speed ------------------------------------------------------------------------------


def _many(count: int) -> tuple[object, ...]:
    """`count` live matches, a quarter of them with a held change, a tenth missing. MADE UP."""
    states: dict[str, StoredLiveState] = {}
    records: list[LiveStateRecord] = []
    holds: list[PendingHold] = []
    for number in range(count):
        key = f"m{number}"
        states[key] = stored(match_id=key, home_score=2, away_score=1, minute=60)
        if number % 10 == 0:
            continue  # absent from the feed
        suspicious = number % 4 == 0
        records.append(
            record(
                match_id=f"s{number}", home_score=1 if suspicious else 3, away_score=1, minute=61
            )
        )
        if suspicious and number % 8 == 0:
            holds.append(
                PendingHold(
                    key,
                    (change(LiveField.HOME_SCORE, 1),),
                    (LiveFlagCode.SCORE_DECREASE,),
                    NOW - timedelta(seconds=15),
                    1,
                    Source.FLASHSCORE,
                )
            )
    ids = {f"s{number}": f"m{number}" for number in range(count)}
    return states, records, ids, HoldState(holds=tuple(holds)), [], NOW, SETTINGS


def _best_of(args: tuple[object, ...], runs: int) -> float:
    times = []
    for _ in range(runs):
        started = time.perf_counter()
        decide_live_update(*args)  # type: ignore[arg-type]
        times.append(time.perf_counter() - started)
    print(
        f"timings {len(args[1])} records: best {min(times) * 1000:.2f} ms, "  # type: ignore[arg-type]
        f"median {statistics.median(times) * 1000:.2f} ms"
    )
    return min(times)


@pytest.mark.parametrize(("count", "limit_seconds"), [(20, 1.0), (1000, 5.0)])
def test_one_call_is_far_inside_one_tick(count: int, limit_seconds: float) -> None:
    # GENEROUS limits: a tick is 15 s. The measured times are in docs/BUILD_LOG.md.
    assert _best_of(_many(count), runs=5) < limit_seconds


def test_the_cost_grows_roughly_with_the_number_of_matches() -> None:
    small = _best_of(_many(100), runs=5)
    large = _best_of(_many(1000), runs=5)
    assert large < max(small, 0.0005) * 60  # 10x the matches, far less than 60x the time
