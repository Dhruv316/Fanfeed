"""All 365Scores samples through the raw readers (A17 step 4, part 2b): offline.

Every file of tests/fixtures/scores365 is listed below, either with the readers that read it or
as deliberately not read, with the reason. A new file in neither list fails the test. Entry counts
of each sample are also checked, sample by sample, in the three reader test files.
"""

import json
import socket
import time
import tracemalloc
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.scores365.game_detail_reader import RawGameDetail, read_game_detail
from fanfeed.sources.scores365.games_reader import RawGameEntry, read_games
from fanfeed.sources.scores365.lineup_reader import read_lineups
from tests.unit.conftest import SCORES365_SAMPLES, hash_rubiscore_samples

DAY_LIVE = "live_list_na_20261129-092659.json"
DAY_FINISHED = "fixtures_na_20261211-103835.json"
GAME_LIVE = "match_detail_live_20261129-164915.json"
GAME_FINISHED = "match_detail_finished_20261211-103835.json"

READ_BY: dict[str, tuple[Callable[[RawResponse], object], ...]] = {
    DAY_LIVE: (read_games,),
    DAY_FINISHED: (read_games,),
    GAME_LIVE: (read_game_detail, read_lineups),
    GAME_FINISHED: (read_game_detail, read_lineups),
}

NOT_READ: dict[str, str] = {
    ".gitkeep": "keeps the folder in git, not a sample",
    "_notes.md": "sample notes, not a response",
    "fixtures_na_20261211-104139.json": "LaLiga standings, not a day list",
    "unlabeled_unlabeled_20261129-092718.json": "Premier League standings",
    "unlabeled_unlabeled_20261129-092715.json": "catalogue of popular teams",
    "lineups_live_20261129-164927.json": "availability metrics, not a lineup",
    "match_detail_live_20261129-164915-2.json": "match statistics (out of scope, D18)",
    "match_detail_live_20261129-164952.json": "news",
    "match_detail_finished_20261211-103835-2.json": "match statistics (out of scope, D18)",
    "match_detail_finished_20261211-104132.json": "small statistics (out of scope, D18)",
    "match_detail_finished_20261211-103836.json": "odds teaser of other games",
    "match_detail_finished_20261211-103836-2.json": "play-by-play comments preview",
    "match_detail_finished_20261211-104008.json": "suggested games",
}

# Far below the 512 MB host and far above the measured values, so it cannot be flaky.
PEAK_LIMIT_BYTES = 64 * 1024 * 1024
SECONDS_LIMIT = 30.0


def _path(name: str) -> Path:
    path = SCORES365_SAMPLES / name
    if not path.is_file():
        pytest.skip(f"real sample {name} is absent from tests/fixtures/scores365")
    return path


def _response(body: bytes) -> RawResponse:
    return RawResponse(
        source=Source.SCORES365,
        url="https://made-up.invalid/",
        status=200,
        headers={"content-type": "application/json"},
        body=body,
        fetched_at=datetime(2026, 12, 11, 10, 0, tzinfo=UTC),
        elapsed_ms=0,
    )


def _json(name: str) -> Any:
    return json.loads(_path(name).read_bytes())


def _listed_game(name: str, game_id: int) -> RawGameEntry:
    games = read_games(_response(_path(name).read_bytes())).entries
    found = [game for game in games if game.game_id == game_id]
    assert len(found) == 1
    return found[0]


def _detail(name: str) -> RawGameDetail:
    return read_game_detail(_response(_path(name).read_bytes()))


def _names_and_scores(game: Any) -> list[tuple[object, object, object]]:
    assert game.home is not None and game.away is not None
    return [(team.id, team.name, team.score) for team in (game.home, game.away)]


def test_every_sample_file_is_read_or_deliberately_not_read() -> None:
    on_disk = {path.name for path in SCORES365_SAMPLES.glob("*") if path.is_file()}
    if not any(name.endswith(".json") for name in on_disk):
        pytest.skip("no real 365Scores samples in tests/fixtures/scores365")
    assert not READ_BY.keys() & NOT_READ.keys()
    assert not on_disk - READ_BY.keys() - NOT_READ.keys()


def test_reading_all_assigned_samples_offline_is_small_fast_and_changes_nothing() -> None:
    bodies = {name: _path(name).read_bytes() for name in READ_BY}
    before = hash_rubiscore_samples(SCORES365_SAMPLES)
    network = AssertionError("a reader tried to use the network")
    with (
        patch.object(socket.socket, "connect", side_effect=network) as connect,
        patch.object(socket, "getaddrinfo", side_effect=network) as lookup,
    ):
        tracemalloc.start()
        started = time.perf_counter()
        results = [
            (name, read, read(_response(bodies[name])))
            for name, readers in READ_BY.items()
            for read in readers
        ]
        seconds = time.perf_counter() - started
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    assert connect.call_count == 0 and lookup.call_count == 0
    for name, read, result in results:
        data = json.loads(bodies[name])
        if read is read_games:
            expected = len(data["games"])
        elif read is read_game_detail:
            expected = len(data["game"]["events"])
        else:
            sides = (data["game"]["homeCompetitor"], data["game"]["awayCompetitor"])
            members = [m for side in sides for m in side["lineups"]["members"]]
            expected = sum(m["status"] != 4 for m in members)
        entries = result.events if read is read_game_detail else result.entries  # type: ignore[attr-defined]
        assert len(entries) == expected, name
    print(f"all samples: {seconds * 1000:.1f} ms, peak {peak / 1e6:.2f} MB")
    assert peak < PEAK_LIMIT_BYTES
    assert seconds < SECONDS_LIMIT
    assert hash_rubiscore_samples(SCORES365_SAMPLES) == before


def test_the_finished_game_agrees_with_the_day_list_and_the_goals_with_the_score() -> None:
    detail = _detail(GAME_FINISHED)
    listed = _listed_game(DAY_FINISHED, detail.game.game_id)
    assert _names_and_scores(detail.game) == _names_and_scores(listed)
    events = _json(GAME_FINISHED)["game"]["events"]
    goals = Counter(e["competitorId"] for e in events if e["eventType"]["id"] == 1)
    assert goals == {team_id: score for team_id, _, score in _names_and_scores(listed)}
    read = Counter(e.competitor_id for e in detail.events if e.event_type_id == 1)
    assert read == goals


def test_the_live_game_agrees_with_the_day_list_on_identity_but_not_on_state() -> None:
    detail = _detail(GAME_LIVE)
    listed = _listed_game(DAY_LIVE, detail.game.game_id)
    live, earlier = _names_and_scores(detail.game), _names_and_scores(listed)
    assert [team[:2] for team in live] == [team[:2] for team in earlier]
    # The list was captured at 09:26 UTC, before kickoff; the game data at 16:49 UTC, in play.
    assert (listed.status_text, [team[2] for team in earlier]) == ("Scheduled", [-1.0, -1.0])
    assert (detail.game.status_text, [team[2] for team in live]) == ("1st Half", [0.0, 0.0])
