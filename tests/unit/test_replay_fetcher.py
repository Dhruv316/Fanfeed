"""`ReplayFetcher` (A06b-2a). Every file and every URL here is MADE UP (hosts end in .invalid)."""

import asyncio
import hashlib
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceError
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.fetch.protocol import Fetcher
from fanfeed.sources.replay import (
    ReplayError,
    ReplayExhaustedError,
    ReplayFetcher,
    ReplaySampleNotFoundError,
    ReplaySelection,
)

SOURCE = Source.FLASHSCORE
URL = "https://example.invalid/made-up"
OTHER_URL = "https://example.invalid/other"


def request(url: str = URL, source: Source = SOURCE) -> FetchRequest:
    return FetchRequest(source=source, url=url)


def put(fixtures: Path, name: str, body: bytes, source: Source = SOURCE) -> Path:
    folder = fixtures / source.value
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(body)
    return path


def snapshot(folder: Path) -> dict[str, tuple[str, int, int]]:
    """Name -> (sha256, size, modification time in ns) of every file under `folder`."""
    result: dict[str, tuple[str, int, int]] = {}
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            stat = path.stat()
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            result[path.relative_to(folder).as_posix()] = (digest, stat.st_size, stat.st_mtime_ns)
    return result


@pytest.fixture
def fixtures(tmp_path: Path) -> Path:
    folder = tmp_path / "fixtures"
    folder.mkdir()
    return folder


@pytest.fixture
def live_series(fixtures: Path) -> Path:
    """Three made-up live samples of one match, written in a mixed-up order."""
    put(fixtures, "match_detail_live_20261130-150200.json", b'{"minute": 2}')
    put(fixtures, "match_detail_live_20261130-150000.json", b'{"minute": 0}')
    put(fixtures, "match_detail_live_20261130-150100.json", b'{"minute": 1}')
    return fixtures


# ---- the response -------------------------------------------------------------------------------


async def test_a_sample_is_served_as_a_raw_response_with_the_bytes_unchanged(
    fixtures: Path,
) -> None:
    body = b'\xef\xbb\xbf{\r\n  "made": "up",\r\n  "n": "caf\xc3\xa9"\r\n}\r\n\x00\xff'
    put(fixtures, "fixtures_na_20261130-093005.json", body)
    fetcher: Fetcher = ReplayFetcher(fixtures, SOURCE, ReplaySelection(what="fixtures"))
    response = await fetcher.fetch(request())
    assert isinstance(response, RawResponse)
    assert response.body == body
    assert response.source is SOURCE
    assert response.url == URL  # the URL that was asked for: nothing was fetched or redirected
    assert response.status == 200
    assert dict(response.headers) == {"content-type": "application/json"}
    assert response.elapsed_ms == 0 and response.redirects == 0


async def test_fetched_at_is_the_time_in_the_file_name_in_utc(fixtures: Path) -> None:
    put(fixtures, "fixtures_na_20261130-093005.json", b"{}")
    fetcher = ReplayFetcher(fixtures, SOURCE, ReplaySelection(what="fixtures"))
    response = await fetcher.fetch(request())
    assert response.fetched_at == datetime(2026, 11, 30, 9, 30, 5, tzinfo=UTC)
    assert response.fetched_at.utcoffset() == datetime(2026, 1, 1, tzinfo=UTC).utcoffset()
    # the time zone of the machine does not matter
    assert response.fetched_at.tzinfo is not None


async def test_the_tie_breaker_number_does_not_change_the_time(fixtures: Path) -> None:
    put(fixtures, "fixtures_na_20261130-093005.json", b"first")
    put(fixtures, "fixtures_na_20261130-093005-2.json", b"second")
    selection = ReplaySelection(what="fixtures", all_in_order=True)
    fetcher = ReplayFetcher(fixtures, SOURCE, selection)
    first = await fetcher.fetch(request())
    second = await fetcher.fetch(request())
    assert (first.body, second.body) == (b"first", b"second")
    assert first.fetched_at == second.fetched_at == datetime(2026, 11, 30, 9, 30, 5, tzinfo=UTC)


@pytest.mark.parametrize(
    ("extension", "content_type"),
    [("json", "application/json"), ("html", "text/html"), ("txt", "text/plain")],
)
async def test_the_content_type_follows_the_file_extension(
    fixtures: Path, extension: str, content_type: str
) -> None:
    put(fixtures, f"fixtures_na_20261130-093005.{extension}", b"made up")
    fetcher = ReplayFetcher(fixtures, SOURCE, ReplaySelection(what="fixtures"))
    response = await fetcher.fetch(request())
    assert response.headers == {"content-type": content_type}


# ---- selection ----------------------------------------------------------------------------------


async def test_the_latest_sample_wins_by_the_time_in_the_name_not_the_file_time(
    fixtures: Path,
) -> None:
    older = put(fixtures, "fixtures_na_20261101-100000.json", b"older")
    newer = put(fixtures, "fixtures_na_20261102-100000.json", b"newer")
    os.utime(older, (2_000_000_000, 2_000_000_000))  # the older sample has the newest file time
    os.utime(newer, (1_000_000_000, 1_000_000_000))
    fetcher = ReplayFetcher(fixtures, SOURCE, ReplaySelection(what="fixtures"))
    for _ in range(3):  # the same sample every time
        assert (await fetcher.fetch(request())).body == b"newer"


async def test_selection_by_file_name_serves_exactly_that_file(live_series: Path) -> None:
    fetcher = ReplayFetcher(
        live_series, SOURCE, ReplaySelection(file_name="match_detail_live_20261130-150100.json")
    )
    assert (await fetcher.fetch(request())).body == b'{"minute": 1}'
    assert fetcher.served_files == ("match_detail_live_20261130-150100.json",)


async def test_selection_by_what_and_by_state_picks_the_latest_of_those(fixtures: Path) -> None:
    put(fixtures, "fixtures_na_20261130-100000.json", b"fixtures")
    put(fixtures, "match_detail_live_20261130-100100.json", b"detail live")
    put(fixtures, "match_detail_finished_20261130-100200.json", b"detail finished")
    put(fixtures, "lineups_live_20261130-100300.json", b"lineups live")

    async def served(selection: ReplaySelection) -> bytes:
        return (await ReplayFetcher(fixtures, SOURCE, selection).fetch(request())).body

    assert await served(ReplaySelection(what="match_detail")) == b"detail finished"
    assert await served(ReplaySelection(state="live")) == b"lineups live"
    assert await served(ReplaySelection(what="match_detail", state="live")) == b"detail live"
    assert await served(ReplaySelection()) == b"lineups live"  # any what, any state: the newest


async def test_all_samples_are_served_in_time_order_one_per_call(live_series: Path) -> None:
    selection = ReplaySelection(what="match_detail", state="live", all_in_order=True)
    fetcher = ReplayFetcher(live_series, SOURCE, selection)
    bodies = [(await fetcher.fetch(request())).body for _ in range(3)]
    assert bodies == [b'{"minute": 0}', b'{"minute": 1}', b'{"minute": 2}']
    assert fetcher.served_files == (
        "match_detail_live_20261130-150000.json",
        "match_detail_live_20261130-150100.json",
        "match_detail_live_20261130-150200.json",
    )


async def test_when_the_samples_run_out_the_default_is_an_error(live_series: Path) -> None:
    selection = ReplaySelection(what="match_detail", all_in_order=True)
    fetcher = ReplayFetcher(live_series, SOURCE, selection)
    for _ in range(3):
        await fetcher.fetch(request())
    with pytest.raises(ReplayExhaustedError, match="3 samples"):
        await fetcher.fetch(request())
    with pytest.raises(ReplayExhaustedError):
        await fetcher.fetch(request())  # and it stays an error


async def test_when_the_samples_run_out_the_last_one_can_repeat(live_series: Path) -> None:
    selection = ReplaySelection(what="match_detail", all_in_order=True)
    fetcher = ReplayFetcher(live_series, SOURCE, selection, on_exhausted="repeat_last")
    bodies = [(await fetcher.fetch(request())).body for _ in range(5)]
    assert bodies[2:] == [b'{"minute": 2}'] * 3


async def test_two_fetches_at_the_same_time_never_get_the_same_sample(live_series: Path) -> None:
    selection = ReplaySelection(what="match_detail", all_in_order=True)
    fetcher = ReplayFetcher(live_series, SOURCE, selection)
    responses = await asyncio.gather(*(fetcher.fetch(request()) for _ in range(3)))
    assert sorted(r.body for r in responses) == [
        b'{"minute": 0}',
        b'{"minute": 1}',
        b'{"minute": 2}',
    ]


async def test_polling_samples_are_not_served_unless_asked_for(fixtures: Path) -> None:
    put(fixtures, "match_detail_live_20261130-100000.json", b"normal")
    put(fixtures, "match_detail_poll_20261130-100100.json", b"poll one")
    put(fixtures, "match_detail_poll_20261130-100200.json", b"poll two")
    default = ReplayFetcher(fixtures, SOURCE, ReplaySelection(what="match_detail"))
    assert (await default.fetch(request())).body == b"normal"  # the poll files are newer
    polls = ReplayFetcher(fixtures, SOURCE, ReplaySelection(state="poll", all_in_order=True))
    assert [(await polls.fetch(request())).body for _ in range(2)] == [b"poll one", b"poll two"]


async def test_a_sample_can_be_named_even_when_it_is_a_polling_sample(fixtures: Path) -> None:
    put(fixtures, "match_detail_poll_20261130-100100.json", b"poll one")
    name = "match_detail_poll_20261130-100100.json"
    fetcher = ReplayFetcher(fixtures, SOURCE, ReplaySelection(file_name=name))
    assert (await fetcher.fetch(request())).body == b"poll one"


async def test_only_the_folder_of_its_own_source_is_read(fixtures: Path) -> None:
    put(fixtures, "fixtures_na_20261130-100000.json", b"flashscore", Source.FLASHSCORE)
    put(fixtures, "fixtures_na_20261130-110000.json", b"rubiscore", Source.RUBISCORE)
    fetcher = ReplayFetcher(fixtures, Source.FLASHSCORE, ReplaySelection(what="fixtures"))
    assert (await fetcher.fetch(request())).body == b"flashscore"
    other = ReplayFetcher(fixtures, Source.RUBISCORE, ReplaySelection(what="fixtures"))
    response = await other.fetch(request(source=Source.RUBISCORE))
    assert (response.body, response.source) == (b"rubiscore", Source.RUBISCORE)


# ---- routes (a different sample for a different URL) --------------------------------------------


async def test_a_route_gives_a_url_its_own_sample_and_the_default_serves_the_rest(
    fixtures: Path,
) -> None:
    put(fixtures, "fixtures_na_20261130-100000.json", b"fixtures")
    put(fixtures, "live_list_na_20261130-100000.json", b"live list")
    fetcher = ReplayFetcher(
        fixtures,
        SOURCE,
        ReplaySelection(what="fixtures"),
        routes={OTHER_URL: ReplaySelection(what="live_list")},
    )
    assert (await fetcher.fetch(request(OTHER_URL))).body == b"live list"
    assert (await fetcher.fetch(request(URL))).body == b"fixtures"
    assert (await fetcher.fetch(request(OTHER_URL + "?x=1"))).body == b"fixtures"  # exact match


async def test_a_url_without_a_route_and_without_a_default_is_an_error(fixtures: Path) -> None:
    put(fixtures, "live_list_na_20261130-100000.json", b"live list")
    fetcher = ReplayFetcher(fixtures, SOURCE, routes={OTHER_URL: ReplaySelection(what="live_list")})
    assert (await fetcher.fetch(request(OTHER_URL))).body == b"live list"
    with pytest.raises(ReplayError, match="no route"):
        await fetcher.fetch(request(URL))


async def test_every_route_has_its_own_place_in_its_series(live_series: Path) -> None:
    series = ReplaySelection(what="match_detail", all_in_order=True)
    fetcher = ReplayFetcher(live_series, SOURCE, series, routes={OTHER_URL: series})
    assert (await fetcher.fetch(request(URL))).body == b'{"minute": 0}'
    assert (await fetcher.fetch(request(URL))).body == b'{"minute": 1}'
    assert (await fetcher.fetch(request(OTHER_URL))).body == b'{"minute": 0}'
    assert (await fetcher.fetch(request(URL))).body == b'{"minute": 2}'


# ---- wrong setups are refused -------------------------------------------------------------------


def test_a_selection_that_matches_nothing_fails_when_the_fetcher_is_built(fixtures: Path) -> None:
    put(fixtures, "fixtures_na_20261130-100000.json", b"{}")
    with pytest.raises(ReplaySampleNotFoundError, match="ratings"):
        ReplayFetcher(fixtures, SOURCE, ReplaySelection(what="ratings"))
    with pytest.raises(ReplaySampleNotFoundError):
        ReplayFetcher(fixtures, Source.RUBISCORE, ReplaySelection(what="fixtures"))
    with pytest.raises(ReplaySampleNotFoundError):  # a route that matches nothing counts too
        ReplayFetcher(
            fixtures,
            SOURCE,
            ReplaySelection(what="fixtures"),
            routes={URL: ReplaySelection(state="finished")},
        )


def test_a_polling_only_folder_matches_nothing_for_a_normal_selection(fixtures: Path) -> None:
    put(fixtures, "match_detail_poll_20261130-100000.json", b"{}")
    with pytest.raises(ReplaySampleNotFoundError):
        ReplayFetcher(fixtures, SOURCE, ReplaySelection(what="match_detail"))


def test_a_vocabulary_typo_is_an_error(fixtures: Path) -> None:
    put(fixtures, "fixtures_na_20261130-100000.json", b"{}")
    with pytest.raises(ValueError, match="sample kind"):
        ReplayFetcher(fixtures, SOURCE, ReplaySelection(what="fixture"))


def test_a_file_name_must_exist_follow_the_rule_and_not_be_ignored(fixtures: Path) -> None:
    put(fixtures, "fixtures_na_20261130-100000.json", b"{}")
    put(fixtures, "HANDMADE_fixtures.json", b"{}")
    put(fixtures, "_notes.md", b"notes")
    put(fixtures, "other.json", b"{}")
    with pytest.raises(ReplaySampleNotFoundError, match="no sample file"):
        ReplayFetcher(
            fixtures, SOURCE, ReplaySelection(file_name="fixtures_na_20261130-100001.json")
        )
    for bad in ("HANDMADE_fixtures.json", "_notes.md", "other.json"):
        with pytest.raises(ReplaySampleNotFoundError, match="naming rule"):
            ReplayFetcher(fixtures, SOURCE, ReplaySelection(file_name=bad))


def test_a_file_in_another_sources_folder_cannot_be_named(fixtures: Path) -> None:
    put(fixtures, "fixtures_na_20261130-100000.json", b"{}", Source.RUBISCORE)
    with pytest.raises(ReplaySampleNotFoundError, match="no sample file"):
        ReplayFetcher(
            fixtures, SOURCE, ReplaySelection(file_name="fixtures_na_20261130-100000.json")
        )


@pytest.mark.parametrize(
    "bad",
    ["", "../fixtures_na_20261130-100000.json", "a/b.json", "a\\b.json", "/fixtures.json"],
)
def test_a_file_name_is_a_plain_name_and_not_a_path(bad: str) -> None:
    with pytest.raises(ValueError, match="plain file name"):
        ReplaySelection(file_name=bad)


def test_a_file_name_cannot_be_mixed_with_the_other_choices() -> None:
    name = "fixtures_na_20261130-100000.json"
    with pytest.raises(ValueError, match="cannot be combined"):
        ReplaySelection(file_name=name, what="fixtures")
    with pytest.raises(ValueError, match="cannot be combined"):
        ReplaySelection(file_name=name, state="na")
    with pytest.raises(ValueError, match="cannot be combined"):
        ReplaySelection(file_name=name, all_in_order=True)


def test_the_fetcher_needs_a_selection_or_a_route(fixtures: Path) -> None:
    with pytest.raises(ValueError, match="default selection, routes"):
        ReplayFetcher(fixtures, SOURCE)
    with pytest.raises(ValueError, match="default selection, routes"):
        ReplayFetcher(fixtures, SOURCE, routes={})


def test_on_exhausted_is_checked(fixtures: Path) -> None:
    put(fixtures, "fixtures_na_20261130-100000.json", b"{}")
    forever: Any = "forever"
    with pytest.raises(ValueError, match="on_exhausted"):
        ReplayFetcher(fixtures, SOURCE, ReplaySelection(what="fixtures"), on_exhausted=forever)


async def test_a_request_for_another_source_is_refused(fixtures: Path) -> None:
    put(fixtures, "fixtures_na_20261130-100000.json", b"{}")
    fetcher = ReplayFetcher(fixtures, SOURCE, ReplaySelection(what="fixtures"))
    with pytest.raises(ValueError, match="serves flashscore, not rubiscore"):
        await fetcher.fetch(request(source=Source.RUBISCORE))
    assert fetcher.served_files == ()


async def test_a_file_that_disappears_after_the_build_is_a_replay_error(fixtures: Path) -> None:
    path = put(fixtures, "fixtures_na_20261130-100000.json", b"{}")
    fetcher = ReplayFetcher(fixtures, SOURCE, ReplaySelection(what="fixtures"))
    path.unlink()
    with pytest.raises(ReplayError, match="could not read"):
        await fetcher.fetch(request())
    assert fetcher.served_files == ()


def test_replay_errors_are_not_source_errors() -> None:
    # A wrong test setup must never be counted as a failure of the source by the fetch layers.
    assert not issubclass(ReplayError, SourceError)
    assert issubclass(ReplaySampleNotFoundError, ReplayError)
    assert issubclass(ReplayExhaustedError, ReplayError)


# ---- bookkeeping and closing --------------------------------------------------------------------


async def test_requests_and_served_files_are_recorded_in_order(live_series: Path) -> None:
    selection = ReplaySelection(what="match_detail", all_in_order=True)
    fetcher = ReplayFetcher(live_series, SOURCE, selection)
    first, second = request(URL), request(OTHER_URL)
    await fetcher.fetch(first)
    await fetcher.fetch(second)
    assert fetcher.requests == (first, second)
    assert fetcher.served_files == (
        "match_detail_live_20261130-150000.json",
        "match_detail_live_20261130-150100.json",
    )
    assert fetcher.source is SOURCE


async def test_a_closed_fetcher_refuses_to_fetch_and_closing_twice_is_fine(
    fixtures: Path,
) -> None:
    put(fixtures, "fixtures_na_20261130-100000.json", b"{}")
    fetcher = ReplayFetcher(fixtures, SOURCE, ReplaySelection(what="fixtures"))
    await fetcher.fetch(request())
    await fetcher.aclose()
    await fetcher.aclose()
    with pytest.raises(ReplayError, match="closed"):
        await fetcher.fetch(request())


# ---- files are only read ------------------------------------------------------------------------


async def test_replaying_never_changes_a_file(live_series: Path) -> None:
    put(live_series, "fixtures_na_20261130-100000.html", b"<html>\r\n</html>\r\n")
    put(live_series, "_notes.md", b"notes")
    put(live_series, "HANDMADE_x.json", b"{}")
    (live_series / "tool_tests").mkdir()
    put(live_series, "HANDMADE_small.json", b"{}", Source.RUBISCORE)
    before = snapshot(live_series)
    fetchers = [
        ReplayFetcher(live_series, SOURCE, ReplaySelection(what="match_detail", all_in_order=True)),
        ReplayFetcher(live_series, SOURCE, ReplaySelection(what="fixtures")),
        ReplayFetcher(
            live_series, SOURCE, ReplaySelection(file_name="match_detail_live_20261130-150100.json")
        ),
    ]
    for fetcher in fetchers:
        for _ in range(3):
            await fetcher.fetch(request())
        await fetcher.aclose()
    assert snapshot(live_series) == before
    assert {p.name for p in (live_series / SOURCE.value).iterdir()} == {
        "match_detail_live_20261130-150000.json",
        "match_detail_live_20261130-150100.json",
        "match_detail_live_20261130-150200.json",
        "fixtures_na_20261130-100000.html",
        "_notes.md",
        "HANDMADE_x.json",
    }
