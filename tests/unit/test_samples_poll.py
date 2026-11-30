"""The sampler (`poll`) against injected fakes. Nothing sleeps for real, nothing uses a network.

Every URL is MADE UP (hosts end in .invalid). Everything is written to temporary folders.
"""

import ast
import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from fanfeed.tools.samples import poll_cmd
from fanfeed.tools.samples.check_cmd import build_reports
from fanfeed.tools.samples.cli import build_parser, main
from fanfeed.tools.samples.naming import parse_sample_name
from fanfeed.tools.samples.notes import NOTES_NAME, scan_secrets
from fanfeed.tools.samples.poll_cmd import (
    PollDeps,
    PollOptions,
    PollResult,
    block_reason,
    clean_match_note,
    exclusive_write,
    execute,
    retry_after_seconds,
    run_poll,
)
from fanfeed.tools.samples.poll_fetch import (
    FetchError,
    FetchRequest,
    FetchResponse,
    ResolvedTarget,
    TargetError,
    curl_fetch,
    newest_chrome,
    resolve_target,
)
from fanfeed.tools.samples.poll_request import (
    PollRequest,
    RequestFileError,
    load_request_file,
)

START = datetime(2026, 11, 29, 10, 0, 0, tzinfo=UTC)
TARGETS = frozenset(
    {"chrome99", "chrome146", "chrome99_android", "chrome131_android", "chrome133a", "safari260"}
)
URL = "https://api.example.invalid/v1/matches?league=demo"
JSON_TYPE = "application/json; charset=utf-8"

Step = FetchResponse | FetchError


def answer(
    body: bytes = b'{"made":"up"}',
    *,
    status: int = 200,
    content_type: str = JSON_TYPE,
    location: str | None = None,
    retry_after: str | None = None,
) -> FetchResponse:
    return FetchResponse(status, content_type, body, location, retry_after)


@dataclass
class World:
    """A fake clock, fake sleep, scripted fetch and stop signal."""

    script: list[Step] = field(default_factory=list)
    default: Step = field(default_factory=answer)
    latency: float = 0.0
    now: datetime = START
    jump_after_sleep: dict[int, float] = field(default_factory=dict)  # sleep no. -> extra seconds
    interrupt_on_sleep: int | None = None
    stop_after_fetches: int | None = None
    sleeps: list[float] = field(default_factory=list)
    fetch_times: list[datetime] = field(default_factory=list)
    requests: list[FetchRequest] = field(default_factory=list)

    def clock(self) -> datetime:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        extra = self.jump_after_sleep.get(len(self.sleeps), 0.0)
        self.now += timedelta(seconds=seconds + extra)
        if self.interrupt_on_sleep == len(self.sleeps):
            raise KeyboardInterrupt

    def fetch(self, request: FetchRequest) -> FetchResponse:
        self.requests.append(request)
        self.fetch_times.append(self.now)
        self.now += timedelta(seconds=self.latency)
        step = self.script.pop(0) if self.script else self.default
        if isinstance(step, FetchError):
            raise step
        return step

    def should_stop(self) -> bool:
        limit = self.stop_after_fetches
        return limit is not None and len(self.fetch_times) >= limit

    def deps(self, writer: Callable[[Path, bytes], None] = exclusive_write) -> PollDeps:
        return PollDeps(
            clock=self.clock,
            sleep=self.sleep,
            fetch=self.fetch,
            should_stop=self.should_stop,
            list_targets=lambda: TARGETS,
            write_file=writer,
        )


def make_request(
    *,
    interval: int = 60,
    duration: int = 120,
    what: str = "live_list",
    source: str = "flashscore",
    url: str = URL,
    headers: dict[str, str] | None = None,
    removed: list[str] | None = None,
) -> PollRequest:
    return PollRequest(
        source=source,
        what=what,
        url=url,
        headers=headers if headers is not None else {"accept": "application/json"},
        removed_header_names=removed or [],
        interval_seconds=interval,
        duration_minutes=duration,
        impersonate=None,
    )


CHOSEN = ResolvedTarget("chrome146", "chosen automatically (test)")


def go(
    tmp_path: Path,
    world: World,
    *,
    request: PollRequest | None = None,
    duration: int = 120,
    note: str = "",
    writer: Callable[[Path, bytes], None] = exclusive_write,
) -> tuple[PollResult, Path]:
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir(parents=True, exist_ok=True)
    chosen = request or make_request()
    options = PollOptions(fixtures_dir=fixtures, duration_minutes=duration, match_note=note)
    result = run_poll(chosen, CHOSEN, options, world.deps(writer))
    return result, fixtures / chosen.source


def sample_files(directory: Path) -> list[str]:
    return sorted(p.name for p in directory.iterdir() if not p.name.startswith("_"))


def read_manifest(directory: Path) -> list[dict[str, Any]]:
    paths = sorted(directory.glob("_poll_*.jsonl"))
    assert len(paths) == 1
    return [json.loads(line) for line in paths[0].read_text(encoding="utf-8").splitlines()]


def stamp_at(seconds: float) -> str:
    return (START + timedelta(seconds=seconds)).strftime("%Y%m%d-%H%M%S")


# ------------------------------------------------------------ successful polls and bytes


def test_successful_polls_save_the_exact_bytes_with_the_poll_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bodies = [
        b'{"home":"Z\xc3\xbcrich","score":"1-0"}\r\n',  # non-ASCII (UTF-8) and CRLF
        b"line one\r\nline two\r\n\r\n",
        b'{"no":"final newline"}',
    ]
    world = World(script=[answer(body) for body in bodies])
    result, directory = go(tmp_path, world, duration=3)
    assert result.exit_code == 0
    assert result.stats.ok == 3
    names = [f"live_list_poll_{stamp_at(s)}.json" for s in (0, 60, 120)]
    assert sample_files(directory) == names
    for name, body in zip(names, bodies, strict=True):
        assert (directory / name).read_bytes() == body
    assert result.stats.first_file == names[0]
    assert result.stats.last_file == names[2]
    assert world.sleeps == [60.0, 60.0]
    out = capsys.readouterr().out
    assert "#1" in out and "#3" in out and "200" in out and names[0] in out


def test_names_use_the_received_time_and_the_content_type_for_the_extension(
    tmp_path: Path,
) -> None:
    world = World(
        script=[
            answer(b"<html>x</html>", content_type="text/html; charset=utf-8"),
            answer(b"plain", content_type="text/plain"),
            answer(b"\x00\x01binary", content_type="application/octet-stream"),
            answer(b"none", content_type=""),
        ],
        latency=2.0,
    )
    _result, directory = go(tmp_path, world, duration=4)
    # The time in the name is when the response was received (start + 2 s latency).
    assert sample_files(directory) == [
        f"live_list_poll_{stamp_at(2)}.html",
        f"live_list_poll_{stamp_at(62)}.txt",
        f"live_list_poll_{stamp_at(122)}.txt",
        f"live_list_poll_{stamp_at(182)}.txt",
    ]
    assert (directory / f"live_list_poll_{stamp_at(122)}.txt").read_bytes() == b"\x00\x01binary"


def test_poll_names_follow_the_naming_rule_that_check_knows(tmp_path: Path) -> None:
    _result, directory = go(tmp_path, World(), duration=2)
    for name in sample_files(directory):
        parsed = parse_sample_name(name)
        assert parsed is not None
        assert (parsed.what, parsed.state, parsed.extension) == ("live_list", "poll", "json")


def test_a_taken_name_gets_a_number_and_nothing_is_overwritten(tmp_path: Path) -> None:
    fixtures = tmp_path / "fixtures"
    directory = fixtures / "flashscore"
    directory.mkdir(parents=True)
    first = directory / f"live_list_poll_{stamp_at(0)}.json"
    second = directory / f"live_list_poll_{stamp_at(0)}-2.json"
    first.write_bytes(b"EARLIER ONE")
    second.write_bytes(b"EARLIER TWO")
    result, _ = go(tmp_path, World(script=[answer(b'{"new":1}')]), duration=1)
    assert first.read_bytes() == b"EARLIER ONE"
    assert second.read_bytes() == b"EARLIER TWO"
    third = directory / f"live_list_poll_{stamp_at(0)}-3.json"
    assert third.read_bytes() == b'{"new":1}'
    assert result.stats.first_file == third.name
    parsed = parse_sample_name(third.name)
    assert parsed is not None and parsed.discriminator == 3


def test_exclusive_write_never_overwrites(tmp_path: Path) -> None:
    target = tmp_path / "a.json"
    exclusive_write(target, b"one")
    with pytest.raises(FileExistsError):
        exclusive_write(target, b"two")
    assert target.read_bytes() == b"one"


def test_a_file_that_cannot_be_written_completely_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_open = Path.open

    class FullDisk:
        def __init__(self, inner: Any) -> None:
            self.inner = inner

        def __enter__(self) -> "FullDisk":
            return self

        def __exit__(self, *exc: object) -> None:
            self.inner.close()

        def write(self, data: bytes) -> int:
            raise OSError(28, "No space left on device")

    def fake_open(self: Path, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        handle = real_open(self, mode, *args, **kwargs)
        return FullDisk(handle) if mode == "xb" else handle

    monkeypatch.setattr(Path, "open", fake_open)
    target = tmp_path / "partial.json"
    with pytest.raises(OSError):
        exclusive_write(target, b"data")
    assert not target.exists()


# ------------------------------------------------------------------------------ blocks


def test_three_blocks_in_a_row_stop_the_run_after_saving_them_and_back_off(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blocked = answer(b"<html>slow down</html>", status=429, content_type="text/html")
    world = World(script=[blocked, blocked, blocked])
    result, directory = go(tmp_path, world)
    assert result.exit_code == 1
    assert result.stats.polls == 3
    assert result.stats.blocked == 3
    assert len(world.fetch_times) == 3  # no fourth request
    assert world.sleeps == [120.0, 240.0]  # longer each time, never shorter than the interval
    assert sample_files(directory) == [
        f"live_list_poll_{stamp_at(0)}.html",
        f"live_list_poll_{stamp_at(120)}.html",
        f"live_list_poll_{stamp_at(360)}.html",
    ]
    assert "3 blocks in a row" in result.stop_reason
    assert "D12" in result.stop_reason
    out = capsys.readouterr().out
    assert "BLOCKED (status 429)" in out
    assert "next poll in 120 s" in out


def test_a_block_that_clears_resets_the_count(tmp_path: Path) -> None:
    forbidden = answer(b"no", status=403, content_type="text/plain")
    world = World(script=[forbidden, forbidden, answer(), forbidden, forbidden, answer()])
    result, _ = go(tmp_path, world, duration=30)
    assert result.exit_code == 0
    assert result.stats.blocked == 4
    assert world.sleeps[:2] == [120.0, 240.0]
    assert world.sleeps[3] == 120.0  # the back-off starts again after a success


def test_retry_after_can_lengthen_the_wait_but_never_shorten_it(tmp_path: Path) -> None:
    long_wait = answer(b"x", status=429, content_type="text/plain", retry_after="500")
    short_wait = answer(b"x", status=429, content_type="text/plain", retry_after="5")
    world = World(script=[long_wait, short_wait])
    go(tmp_path, world, duration=60)
    assert world.sleeps[0] == 500.0
    assert world.sleeps[1] == 240.0  # 5 s asked, but never below the back-off (4 x 60)
    assert retry_after_seconds("120") == 120.0
    assert retry_after_seconds("Wed, 21 Oct 2026 07:28:00 GMT") == 0.0
    assert retry_after_seconds(None) == 0.0


def test_a_captcha_looking_page_counts_as_a_block_and_is_saved(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    page = b"<html><body>Please solve the CAPTCHA to continue</body></html>"
    world = World(script=[answer(page, content_type="text/html")])
    result, directory = go(tmp_path, world, duration=3)
    assert result.stats.blocked == 1
    assert (directory / f"live_list_poll_{stamp_at(0)}.html").read_bytes() == page
    assert "looks like a CAPTCHA" in capsys.readouterr().out
    assert world.sleeps[0] == 120.0


def test_block_reason_rules() -> None:
    assert block_reason(answer(status=403), "json") == "status 403"
    assert block_reason(answer(status=429), "json") == "status 429"
    assert block_reason(answer(b"<p>reCAPTCHA</p>"), "html") is not None
    assert block_reason(answer(b'{"error":"captcha required"}'), "json") is not None
    assert block_reason(answer(b"Just a moment..."), "txt") is not None
    assert block_reason(answer(b'{"home":"A","away":"B"}'), "json") is None
    big_json = b'{"note":"captcha",' + b'"x":"' + b"a" * 30000 + b'"}'
    assert block_reason(answer(big_json), "json") is None  # a big data answer is not scanned
    assert block_reason(answer(status=500), "json") is None  # a 5xx is a failure, not a block


# ----------------------------------------------------------------------------- failures


def test_failures_are_retried_on_the_next_tick_and_the_run_recovers(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    script: list[Step] = [
        FetchError("timeout", "timed out"),
        FetchError("connection", "connection refused"),
        answer(b"oops", status=503, content_type="text/plain"),
        FetchError("timeout", "timed out"),
        answer(),
    ]
    world = World(script=script)
    result, directory = go(tmp_path, world, duration=8)
    assert result.exit_code == 0
    assert result.stats.polls == 8
    assert result.stats.failed == 4
    assert result.stats.ok == 4
    assert set(world.sleeps) == {60.0}  # no back-off, and never shorter: the next tick
    outcomes = [r["outcome"] for r in read_manifest(directory) if r["type"] == "poll"]
    assert outcomes == ["failed"] * 4 + ["ok"] * 4
    # The 503 answer was received, so it was saved; the errors had no answer to save.
    assert len(sample_files(directory)) == 5
    assert "FAILED (timeout" in capsys.readouterr().out


def test_ten_failures_in_a_row_stop_the_run(tmp_path: Path) -> None:
    world = World(script=[FetchError("connection", "refused")] * 10)
    result, _ = go(tmp_path, world)
    assert result.exit_code == 1
    assert result.stats.polls == 10
    assert len(world.fetch_times) == 10
    assert "10 failed polls in a row" in result.stop_reason


def test_nine_failures_then_a_success_do_not_stop_the_run(tmp_path: Path) -> None:
    timeout: Step = FetchError("timeout", "t")
    script: list[Step] = [timeout] * 9 + [answer()] + [timeout] * 9
    world = World(script=script)
    result, _ = go(tmp_path, world, duration=40)
    assert result.exit_code == 0
    assert result.stats.polls == 40


def test_a_redirect_is_not_followed_and_counts_as_a_failed_poll(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    moved = answer(
        b"", status=302, content_type="text/html", location="https://other.invalid/x?token=abc12345"
    )
    world = World(script=[moved])
    result, directory = go(tmp_path, world, duration=2)
    assert result.stats.failed == 1
    assert len(world.requests) == 2  # one request per tick, always the one URL
    assert {r.url for r in world.requests} == {URL}
    line = next(r for r in read_manifest(directory) if r["type"] == "poll")
    assert line["outcome"] == "failed"
    assert line["redirect_to_host"] == "other.invalid"
    out = capsys.readouterr().out
    assert "redirect to other.invalid not followed" in out
    assert "abc12345" not in out  # only the host of a redirect is ever shown


def test_a_refused_impersonation_target_stops_at_once(tmp_path: Path) -> None:
    world = World(script=[FetchError("target", "the target is not known")])
    result, _ = go(tmp_path, world)
    assert result.exit_code == 1
    assert result.stats.polls == 1
    assert "refused the request" in result.stop_reason


# -------------------------------------------------------------- duration, interval, stop


def test_the_maximum_duration_is_accepted_and_ends_the_run(tmp_path: Path) -> None:
    world = World()
    result, _ = go(tmp_path, world, duration=240)
    assert result.exit_code == 0
    assert result.stats.polls == 240
    assert result.stop_reason == "the planned duration is over"


def test_duration_above_240_is_refused_before_anything_happens(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    request_file = write_request_file(tmp_path)
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    world = World()
    args = build_parser().parse_args(
        ["poll", str(request_file), "--duration-min", "241", "--fixtures-dir", str(fixtures)]
    )
    assert execute(args, world.deps()) == 1
    assert "maximum of 240" in capsys.readouterr().out
    assert world.requests == []
    assert list(fixtures.iterdir()) == []


def test_the_duration_comes_from_the_file_unless_given(tmp_path: Path) -> None:
    request_file = write_request_file(tmp_path, duration_minutes=2)
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    world = World()
    args = build_parser().parse_args(["poll", str(request_file), "--fixtures-dir", str(fixtures)])
    assert execute(args, world.deps()) == 0
    assert len(world.fetch_times) == 2
    world_two = World()
    args = build_parser().parse_args(
        ["poll", str(request_file), "--duration-min", "3", "--fixtures-dir", str(fixtures)]
    )
    assert execute(args, world_two.deps()) == 0
    assert len(world_two.fetch_times) == 3


def test_a_file_duration_above_240_can_be_overridden_but_not_used(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    request_file = write_request_file(tmp_path, duration_minutes=300)
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    args = build_parser().parse_args(["poll", str(request_file), "--fixtures-dir", str(fixtures)])
    assert execute(args, World().deps()) == 1
    assert "maximum of 240" in capsys.readouterr().out
    args = build_parser().parse_args(
        ["poll", str(request_file), "--duration-min", "1", "--fixtures-dir", str(fixtures)]
    )
    assert execute(args, World().deps()) == 0


def test_ctrl_c_during_the_wait_stops_cleanly_with_summary_manifest_and_notes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    world = World(interrupt_on_sleep=2)
    result, directory = go(tmp_path, world, note="Team A v Team B, kickoff 15:00")
    assert result.exit_code == 0
    assert result.stats.polls == 2
    assert "Ctrl+C" in result.stop_reason
    out = capsys.readouterr().out
    assert "Run finished: stopped with Ctrl+C" in out
    assert "first file:" in out and "last file:" in out
    assert read_manifest(directory)[-1]["type"] == "run_end"
    notes = (directory / NOTES_NAME).read_text(encoding="utf-8")
    assert "Stopped because: stopped with Ctrl+C" in notes
    assert result.notes_written


def test_the_injected_stop_signal_stops_the_run(tmp_path: Path) -> None:
    world = World(stop_after_fetches=2)
    result, _ = go(tmp_path, world)
    assert result.stats.polls == 2
    assert result.exit_code == 0
    assert result.stop_reason == "stopped by the stop signal"


def test_a_stop_signal_that_is_already_set_polls_nothing(tmp_path: Path) -> None:
    world = World(stop_after_fetches=0)
    result, directory = go(tmp_path, world)
    assert result.stats.polls == 0
    assert world.requests == []
    assert sample_files(directory) == []


def test_polls_are_never_closer_than_the_interval_even_after_delays(tmp_path: Path) -> None:
    slow = World(latency=25.0)  # each answer takes 25 s, the interval is 30 s
    go(tmp_path / "slow", slow, request=make_request(interval=30), duration=5)
    late = World(latency=45.0)  # each answer takes longer than the interval
    go(tmp_path / "late", late, request=make_request(interval=30), duration=5)
    for world in (slow, late):
        gaps = [
            (b - a).total_seconds()
            for a, b in zip(world.fetch_times, world.fetch_times[1:], strict=False)
        ]
        assert gaps
        assert min(gaps) >= 30.0
        assert max(world.sleeps, default=0.0) <= 30.0
    assert slow.sleeps and set(slow.sleeps) == {5.0}  # the wait is measured from the tick
    assert late.sleeps == []  # already late: no sleep, and no extra poll to catch up


def test_there_is_no_wait_before_the_first_poll(tmp_path: Path) -> None:
    world = World()
    go(tmp_path, world, duration=1)
    assert world.fetch_times[0] == START
    assert world.sleeps == []


# ------------------------------------------------------------------------------- gaps


def test_a_gap_is_written_to_the_manifest_and_warned_about(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    world = World(jump_after_sleep={2: 3600.0})  # the PC "sleeps" for an hour in the 2nd wait
    result, directory = go(tmp_path, world, duration=150)
    assert len(result.stats.gaps) == 1
    gap = next(r for r in read_manifest(directory) if r["type"] == "gap")
    assert gap["gap_seconds"] == 3660.0
    assert gap["expected_wait_seconds"] == 60.0
    assert gap["previous_poll_utc"].endswith("Z")
    out = capsys.readouterr().out
    assert "WARNING: 3660 s since the previous poll" in out
    # No catch-up: after the gap the spacing is normal again, never shorter than the interval.
    times = world.fetch_times
    spacings = [(b - a).total_seconds() for a, b in zip(times, times[1:], strict=False)]
    assert min(spacings) >= 60.0
    assert "Gaps (more than twice the planned wait): 1" in (directory / NOTES_NAME).read_text(
        encoding="utf-8"
    )


def test_the_deliberate_back_off_is_not_reported_as_a_gap(tmp_path: Path) -> None:
    blocked = answer(b"x", status=429, content_type="text/plain")
    world = World(script=[blocked, blocked])
    result, _ = go(tmp_path, world, duration=30)
    assert result.stats.gaps == []


# ------------------------------------------------------------------------ write failures


def test_a_write_failure_for_one_file_is_recorded_and_the_run_continues(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = {"n": 0}

    def flaky(path: Path, data: bytes) -> None:
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError(28, "No space left on device")
        exclusive_write(path, data)

    result, directory = go(tmp_path, World(), duration=4, writer=flaky)
    assert result.exit_code == 0
    assert result.stats.polls == 4
    assert result.stats.files_not_written == 1
    assert len(sample_files(directory)) == 3
    lines = [r for r in read_manifest(directory) if r["type"] == "poll"]
    assert lines[1]["file"] is None
    assert "No space left" in lines[1]["write_error"]
    assert lines[1]["http_status"] == 200  # the answer came; only the file failed
    assert "FILE NOT WRITTEN" in capsys.readouterr().out


def test_a_disk_that_keeps_failing_stops_the_run(tmp_path: Path) -> None:
    calls = {"n": 0}

    def dying(path: Path, data: bytes) -> None:
        calls["n"] += 1
        if calls["n"] > 1:
            raise OSError(5, "Input/output error")
        exclusive_write(path, data)

    result, _ = go(tmp_path, World(), writer=dying)
    assert result.exit_code == 1
    assert result.stats.polls == 6
    assert "could not be written" in result.stop_reason


# ----------------------------------------------------------------------------- manifest


def test_the_manifest_has_one_line_per_poll_with_the_documented_fields(tmp_path: Path) -> None:
    script: list[Step] = [
        answer(b"abc"),
        FetchError("timeout", "timed out"),
        answer(b"<html>captcha</html>", content_type="text/html"),
    ]
    world = World(script=script)
    result, directory = go(tmp_path, world, duration=3)
    manifest = read_manifest(directory)
    assert [r["type"] for r in manifest] == ["run_start", "poll", "poll", "poll", "run_end"]
    start, first, second, third, end = manifest
    assert start["source"] == "flashscore"
    assert start["interval_seconds"] == 60
    assert start["impersonate"] == "chrome146"
    assert first["n"] == 1
    assert first["time_utc"] == "2026-11-29T10:00:00.000Z"
    assert first["http_status"] == 200
    assert first["bytes"] == 3
    assert first["file"] == f"live_list_poll_{stamp_at(0)}.json"
    assert first["outcome"] == "ok"
    assert second["http_status"] is None
    assert second["file"] is None
    assert second["error"].startswith("timeout")
    assert third["outcome"] == "blocked"
    assert third["reason"] == "page looks like a CAPTCHA or bot check"
    assert end["polls"] == 3 and end["ok"] == 1 and end["failed"] == 1 and end["blocked"] == 1
    assert result.manifest_path.name == "_poll_live_list_20261129-100000.jsonl"
    assert result.manifest_path.read_bytes().endswith(b"\n")
    assert b"\r" not in result.manifest_path.read_bytes()


def test_a_second_run_in_the_same_second_gets_its_own_manifest(tmp_path: Path) -> None:
    go(tmp_path, World(), duration=1)
    _result, directory = go(tmp_path, World(), duration=1)
    names = sorted(p.name for p in directory.glob("_poll_*"))
    assert names == [
        "_poll_live_list_20261129-100000-2.jsonl",
        "_poll_live_list_20261129-100000.jsonl",
    ]


# ------------------------------------------------------------------------------- notes


def test_the_notes_block_is_created_from_the_skeleton_and_holds_the_run(tmp_path: Path) -> None:
    request = make_request(
        headers={"accept": "application/json", "x-demo-sign": "MADEUP-SIGN-1"},
        removed=["cookie", "user-agent"],
        url="https://api.example.invalid/v1/matches?league=demo&api_key=SECRETVALUE123",
    )
    world = World(script=[answer(), answer(b"x", status=429, content_type="text/plain")])
    note = "Team A v Team B 15:00"
    _result, directory = go(tmp_path, world, request=request, duration=3, note=note)
    text = (directory / NOTES_NAME).read_text(encoding="utf-8")
    assert text.startswith("# Sample notes: flashscore")
    block = text[text.index("## Poll run") :]
    assert "## Poll run 20261129-100000 (live_list)" in block
    assert "Request URL: https://api.example.invalid/v1/matches?league=demo&api_key=<w" in block
    assert "SECRETVALUE123" not in text
    assert "  - accept: application/json" in block
    assert "  - x-demo-sign: MADEUP-SIGN-1" in block
    assert "Request headers removed (2): cookie, user-agent" in block
    assert "Impersonation target: chrome146 (chosen automatically (test))" in block
    assert "Interval: 60 s" in block
    assert f"First file: live_list_poll_{stamp_at(0)}.json" in block
    assert f"Last file: live_list_poll_{stamp_at(60)}.txt" in block
    assert "Polls: 2. ok: 1, blocked: 1, failed: 0. Files not written: 0" in block
    assert "Match note: Team A v Team B 15:00" in block
    assert "exactly as received" in block
    assert scan_secrets(text) == []


def test_the_notes_block_counts_ok_blocked_and_failed(tmp_path: Path) -> None:
    script: list[Step] = [
        answer(),
        answer(b"x", status=429, content_type="text/plain"),
        FetchError("timeout", "t"),
    ]
    _result, directory = go(tmp_path, World(script=script), duration=40)
    text = (directory / NOTES_NAME).read_text(encoding="utf-8")
    # 1 ok, 1 block (waits 120 s), 1 timeout, then 36 ok polls until the 40 minutes are over
    assert "- Polls: 39. ok: 37, blocked: 1, failed: 1." in text


def test_suspicious_header_values_are_withheld_in_the_notes(tmp_path: Path) -> None:
    request = make_request(headers={"accept": "*/*", "x-session-token": "TOPSECRETTOKEN99"})
    _result, directory = go(tmp_path, World(), request=request, duration=1)
    text = (directory / NOTES_NAME).read_text(encoding="utf-8")
    assert "TOPSECRETTOKEN99" not in text
    assert "x-session-token: <withheld" in text


def test_the_notes_file_is_only_appended_to(tmp_path: Path) -> None:
    directory = tmp_path / "fixtures" / "flashscore"
    directory.mkdir(parents=True)
    old = b"# Sample notes: flashscore\r\nwritten by hand, CRLF\r\nno final newline"
    (directory / NOTES_NAME).write_bytes(old)
    go(tmp_path, World(), duration=1)
    first = (directory / NOTES_NAME).read_bytes()
    assert first.startswith(old)
    assert b"## Poll run" in first[len(old) :]
    go(tmp_path, World(), duration=1)
    second = (directory / NOTES_NAME).read_bytes()
    assert second.startswith(first)  # the first run's block was not touched
    assert second.count(b"## Poll run") == 2


def test_the_console_and_files_never_hold_secret_url_parts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    request = make_request(url="https://u:pw@api.example.invalid/v1/x?token=ABCDEF123456&a=1")
    _result, directory = go(tmp_path, World(), request=request, duration=2)
    out = capsys.readouterr().out
    manifest_text = next(directory.glob("_poll_*.jsonl")).read_text(encoding="utf-8")
    notes = (directory / NOTES_NAME).read_text(encoding="utf-8")
    for text in (out, manifest_text, notes):
        assert "ABCDEF123456" not in text
        assert "u:pw@" not in text


def test_start_and_end_output_has_the_reminders_and_the_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(tmp_path, World(), duration=2, note="Team A v Team B")
    out = capsys.readouterr().out
    assert "Keep this PC awake" in out
    assert "REAL minute of every goal, card, substitution, half time" in out
    assert "Ctrl+C" in out
    assert "Match:    Team A v Team B" in out
    assert "Target:   chrome146" in out
    assert "Run finished: the planned duration is over" in out
    assert "polls 2: ok 2, blocked 0, failed 0" in out


def test_match_note_is_one_clean_line_and_never_a_secret() -> None:
    assert clean_match_note("  Team A\nv  Team B\t15:00 ") == "Team A v Team B 15:00"
    assert clean_match_note(None) == ""
    with pytest.raises(ValueError):
        clean_match_note("cookie: sessionid=ABCDEF1234567890")
    with pytest.raises(ValueError):
        clean_match_note("x" * 301)


# ------------------------------------------------- request files, A05's make-request


def write_request_file(folder: Path, **changes: Any) -> Path:
    document: dict[str, Any] = {
        "format": "fanfeed-request-file",
        "version": 1,
        "source": "flashscore",
        "what": "live_list",
        "url": URL,
        "method": "GET",
        "headers": {"accept": "application/json"},
        "interval_seconds": 60,
        "duration_minutes": 120,
    }
    document.update(changes)
    path = folder / "request.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_a_request_file_from_make_request_is_accepted_and_polled(
    handmade_har: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "from_har.request.json"
    code = main(
        [
            "make-request",
            str(handmade_har),
            "--pick=1",
            "--source=flashscore",
            "--what=live_list",
            "--out",
            str(target),
        ]
    )
    assert code == 0
    capsys.readouterr()
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    world = World()
    args = build_parser().parse_args(
        ["poll", str(target), "--duration-min", "2", "--fixtures-dir", str(fixtures)]
    )
    assert execute(args, world.deps()) == 0
    sent = world.requests[0]
    assert sent.url == "https://api.example.invalid/v1/matches?league=demo"
    assert sent.impersonate == "chrome146"  # the newest chrome<number> of the listed targets
    names = {name.lower() for name in sent.headers}
    assert "x-demo-sign" in names and "accept" in names
    assert not names & {"user-agent", "cookie", "authorization", "sec-fetch-mode", ":authority"}
    assert len(sample_files(fixtures / "flashscore")) == 2
    check_code = main(["check", "--fixtures-dir", str(fixtures)])
    out = capsys.readouterr().out
    assert check_code == 0
    assert "polled samples: 2" in out
    assert "live_list_poll_" in out
    assert "No rule violations" in out
    reports = build_reports(fixtures)
    assert len(reports[0].polled) == 2
    assert reports[0].real == []


def test_the_made_up_request_file_in_the_repo_is_valid_and_uses_a_fake_host() -> None:
    tool_tests = Path(__file__).resolve().parents[1] / "fixtures" / "tool_tests"
    path = tool_tests / "HANDMADE_poll.request.json"
    request = load_request_file(path)
    assert request.url.startswith("https://api.example.invalid/")
    assert request.interval_seconds == 30
    assert request.duration_minutes == 1


def test_removals_are_applied_again_when_the_file_is_read(tmp_path: Path) -> None:
    path = write_request_file(
        tmp_path,
        headers={
            "Accept": "application/json",
            "Cookie": "session=ABCDEF123456",
            "Authorization": "Bearer ABCDEFGHIJKLMNOP",
            "User-Agent": "MadeUp/1.0",
            "sec-ch-ua": '"Made";v="1"',
            "X-Demo-Sign": "MADEUP-1",
        },
    )
    request = load_request_file(path)
    assert request.headers == {"Accept": "application/json", "X-Demo-Sign": "MADEUP-1"}
    assert request.removed_header_names == ["cookie", "authorization", "user-agent", "sec-ch-ua"]


def test_a_request_file_with_every_field_ok_is_read(tmp_path: Path) -> None:
    request = load_request_file(
        write_request_file(tmp_path, interval_seconds=30, impersonate="chrome146")
    )
    assert request.interval_seconds == 30
    assert request.impersonate == "chrome146"
    assert (request.source, request.what, request.url) == ("flashscore", "live_list", URL)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"version": 2}, "unsupported request file version 2"),
        ({"version": "1"}, "unsupported request file version '1'"),
        ({"format": "something-else"}, "not a request file"),
        ({"interval_seconds": 29}, "below the minimum of 30 seconds"),
        ({"interval_seconds": 5}, "below the minimum of 30 seconds"),
        ({"interval_seconds": "60"}, "whole number"),
        ({"interval_seconds": True}, "whole number"),
        ({"method": "POST"}, "only GET is supported"),
        ({"method": None}, "only GET is supported"),
        ({"source": "somewhere"}, "'source' must be one of"),
        ({"what": "unlabeled"}, "'what' must be one of"),
        ({"url": "ftp://example.invalid/x"}, "http or https"),
        ({"url": "https:///nohost"}, "http or https"),
        ({"url": ""}, "'url' is missing"),
        ({"headers": ["a"]}, "'headers' must be an object"),
        ({"headers": {"bad name": "x"}}, "not a valid header name"),
        ({"headers": {"a": "x\r\nInjected: 1"}}, "one line of text"),
        ({"duration_minutes": 0}, "'duration_minutes'"),
        ({"impersonate": "chrome 146!"}, "'impersonate'"),
    ],
)
def test_bad_request_files_are_rejected_with_a_clear_message(
    tmp_path: Path, changes: dict[str, Any], message: str
) -> None:
    path = write_request_file(tmp_path, **changes)
    with pytest.raises(RequestFileError) as caught:
        load_request_file(path)
    assert message in str(caught.value)


def test_a_missing_or_broken_request_file_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(RequestFileError) as missing:
        load_request_file(tmp_path / "nope.json")
    assert "cannot read" in str(missing.value)
    broken = tmp_path / "broken.json"
    broken.write_bytes(b"{not json")
    with pytest.raises(RequestFileError) as bad_json:
        load_request_file(broken)
    assert "not valid UTF-8 JSON" in str(bad_json.value)
    listy = tmp_path / "list.json"
    listy.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(RequestFileError) as not_object:
        load_request_file(listy)
    assert "not a JSON object" in str(not_object.value)


def test_a_bad_request_file_gives_exit_code_one_and_touches_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    world = World()
    for changes in ({"version": 9}, {"interval_seconds": 10}, {"method": "POST"}):
        path = write_request_file(tmp_path, **changes)
        args = build_parser().parse_args(["poll", str(path), "--fixtures-dir", str(fixtures)])
        assert execute(args, world.deps()) == 1
        assert capsys.readouterr().out.startswith("error: ")
    assert world.requests == []
    assert list(fixtures.iterdir()) == []


def test_the_minimum_interval_is_exactly_30_seconds(tmp_path: Path) -> None:
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    path = write_request_file(tmp_path, interval_seconds=30)
    world = World()
    args = build_parser().parse_args(
        ["poll", str(path), "--duration-min", "2", "--fixtures-dir", str(fixtures)]
    )
    assert execute(args, world.deps()) == 0
    assert len(world.fetch_times) == 4
    assert set(world.sleeps) == {30.0}


# -------------------------------------------------------------- impersonation target


def test_the_default_target_is_the_newest_chrome_by_number_not_by_text() -> None:
    assert newest_chrome(TARGETS) == "chrome146"
    assert newest_chrome(frozenset({"chrome99", "chrome100"})) == "chrome100"
    assert newest_chrome(frozenset({"safari260", "chrome131_android", "chrome133a"})) is None
    resolved = resolve_target(None, TARGETS)
    assert resolved.name == "chrome146"
    assert "newest chrome target" in resolved.how


def test_a_named_target_is_checked_against_the_installed_list() -> None:
    assert resolve_target("safari260", TARGETS).name == "safari260"
    assert "checked against" in resolve_target("safari260", TARGETS).how
    alias = resolve_target("chrome", TARGETS)
    assert alias.name == "chrome" and "generic name" in alias.how
    with pytest.raises(TargetError) as unknown:
        resolve_target("chrome147", TARGETS)
    text = str(unknown.value)
    assert "'chrome147'" in text and "not supported" in text and "chrome146" in text


def test_when_the_library_cannot_list_targets_a_named_one_is_trusted_and_none_is_refused() -> None:
    named = resolve_target("chrome146", None)
    assert named.name == "chrome146" and "NOT checked" in named.how
    with pytest.raises(TargetError) as refused:
        resolve_target(None, None)
    assert "did not list its targets" in str(refused.value)
    with pytest.raises(TargetError):
        resolve_target(None, frozenset({"safari260"}))


def test_an_unsupported_target_in_the_file_fails_clearly_before_any_request(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_request_file(tmp_path, impersonate="chrome12345")
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    world = World()
    args = build_parser().parse_args(["poll", str(path), "--fixtures-dir", str(fixtures)])
    assert execute(args, world.deps()) == 1
    out = capsys.readouterr().out
    assert "not supported by the installed curl_cffi" in out
    assert world.requests == []
    assert list(fixtures.iterdir()) == []


def test_a_target_named_in_the_file_is_the_one_sent_to_the_fetcher(tmp_path: Path) -> None:
    path = write_request_file(tmp_path, impersonate="safari260")
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    world = World()
    args = build_parser().parse_args(
        ["poll", str(path), "--duration-min", "1", "--fixtures-dir", str(fixtures)]
    )
    assert execute(args, world.deps()) == 0
    assert world.requests[0].impersonate == "safari260"
    notes = (fixtures / "flashscore" / NOTES_NAME).read_text(encoding="utf-8")
    assert "Impersonation target: safari260 (named in the request file" in notes


# ------------------------------------------------------------------ command line, code


def test_the_poll_command_line_has_no_test_only_option(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as stopped:
        main(["poll", "--help"])
    assert stopped.value.code == 0
    help_text = capsys.readouterr().out
    options = set(re.findall(r"--[a-z][a-z-]*", help_text))
    assert options == {"--help", "--duration-min", "--match-note", "--fixtures-dir"}


def test_a_match_note_that_looks_like_a_secret_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_request_file(tmp_path)
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    world = World()
    note = "token=ABCDEFGH12345678"
    args = build_parser().parse_args(
        ["poll", str(path), "--match-note", note, "--fixtures-dir", str(fixtures)]
    )
    assert execute(args, world.deps()) == 1
    assert "never hold those" in capsys.readouterr().out
    assert world.requests == []


def test_a_missing_fixtures_folder_is_reported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_request_file(tmp_path)
    args = build_parser().parse_args(
        ["poll", str(path), "--fixtures-dir", str(tmp_path / "does_not_exist")]
    )
    assert execute(args, World().deps()) == 1
    assert "fixtures folder not found" in capsys.readouterr().out


def test_the_source_folder_is_created_when_it_is_missing(tmp_path: Path) -> None:
    _result, directory = go(tmp_path, World(), duration=1, request=make_request(source="scores365"))
    assert directory.name == "scores365"
    assert len(sample_files(directory)) == 1


def test_the_real_dependencies_are_wired_to_the_real_helpers() -> None:
    deps = poll_cmd.real_dependencies()
    assert deps.fetch is curl_fetch
    assert deps.write_file is exclusive_write
    assert deps.should_stop() is False
    assert deps.clock().tzinfo is not None


def test_poll_modules_import_no_third_party_package_at_module_level() -> None:
    root = Path(__file__).resolve().parents[2] / "src" / "fanfeed" / "tools" / "samples"
    allowed = {"fanfeed"} | set(sys.stdlib_module_names)
    for name in ("poll_cmd.py", "poll_fetch.py", "poll_request.py"):
        tree = ast.parse((root / name).read_text(encoding="utf-8"))
        for node in tree.body:
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            for module in modules:
                assert module.split(".")[0] in allowed, f"{name}: {module}"
