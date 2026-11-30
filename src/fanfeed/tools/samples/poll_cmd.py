"""`poll`: poll ONE known request about once a minute and save every response (docs/06 item 7).

The sampler reads a request file made by `make-request`, fetches its one URL, and writes each
response body exactly as received (after curl_cffi's normal decoding of the transfer encoding)
into tests/fixtures/<source>/ as `<what>_poll_<YYYYMMDD-HHMMSS>.<json|html|txt>`. The time is the
UTC time the response was received. If that name is taken, `-2`, `-3`... is added after the
time (the same tie-break as `save`); a file is never overwritten.

Rules the loop keeps (D12, never bypass blocks):
- never faster than once per 30 seconds, never catching up after a delay;
- 403, 429 or a CAPTCHA-looking page: the response is saved, the next poll waits longer (twice,
  then four times the interval, or the server's Retry-After if that is longer), and the run
  stops at the third block in a row;
- timeouts, connection errors and every other non-success answer are logged and retried on the
  next tick; the run stops after 10 failures in a row;
- redirects are NOT followed: the 3xx answer is saved and counted as a failed poll;
- a gap (more than twice the planned wait since the previous poll, for example the PC slept)
  is written to the manifest and printed.

The clock, the sleep function, the fetch function, the stop signal and the file writer are
injected (`PollDeps`) so tests never sleep and never touch the network. The command line has no
test-only option.
"""

import argparse
import contextlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fanfeed.tools.samples.command import Command
from fanfeed.tools.samples.constants import POLL_STATE, TIMESTAMP_FORMAT
from fanfeed.tools.samples.fixtures_dir import FixturesDirError, resolve_fixtures_dir
from fanfeed.tools.samples.headers import mask_for_notes, mask_url
from fanfeed.tools.samples.naming import (
    base_name,
    candidate_names,
    extension_for,
    path_too_long,
)
from fanfeed.tools.samples.notes import NOTES_NAME, scan_secrets, skeleton
from fanfeed.tools.samples.poll_fetch import (
    REQUEST_TIMEOUT_SECONDS,
    FetchError,
    FetchRequest,
    FetchResponse,
    ResolvedTarget,
    TargetError,
    TargetLister,
    curl_fetch,
    installed_targets,
    location_host,
    resolve_target,
)
from fanfeed.tools.samples.poll_request import (
    MAX_DURATION_MINUTES,
    MIN_INTERVAL_SECONDS,
    PollRequest,
    RequestFileError,
    check_effective_duration,
    load_request_file,
)

BLOCK_STATUSES = frozenset({403, 429})
MAX_BLOCKS_IN_ROW = 3
MAX_FAILURES_IN_ROW = 10
MAX_WRITE_FAILURES_IN_ROW = 5
MAX_BACKOFF_SECONDS = 3600.0
GAP_FACTOR = 2.0
MAX_MATCH_NOTE_CHARS = 300

# Words that make a page look like a CAPTCHA or a bot check. The first 64 KB of a HTML or text
# body, or of any body up to 20 KB, is searched (lower case). A real data answer that happens
# to hold one of these words is treated as a block: stopping is the safe mistake.
CAPTCHA_MARKERS: tuple[bytes, ...] = (
    b"captcha",
    b"turnstile",
    b"challenge-platform",
    b"verify you are human",
    b"are you a robot",
    b"unusual traffic",
    b"just a moment...",
)
CAPTCHA_SCAN_BYTES = 64 * 1024
CAPTCHA_SMALL_BODY_BYTES = 20 * 1024

BODY_NOTE = (
    "Each file is the response body exactly as received, after curl_cffi's normal decoding of "
    "the transfer encoding (gzip, brotli, zstd). Nothing else was changed."
)

REMINDER_LINES = (
    "Before you leave it running:",
    "  - Keep this PC awake: plugged in, sleep turned off in the Windows power settings,",
    "    and keep this window open. A sleeping PC leaves a gap in the samples.",
    "  - While it runs, write down the REAL minute of every goal, card, substitution, half time",
    "    and full time (paper or a text file). The adapters are written from these transitions.",
    "  - Stop with Ctrl+C. The summary is written when it stops.",
)


@dataclass
class PollDeps:
    """Everything the loop needs from the outside. Tests replace these; the command line cannot."""

    clock: Callable[[], datetime]
    sleep: Callable[[float], None]
    fetch: Callable[[FetchRequest], FetchResponse]
    should_stop: Callable[[], bool]
    list_targets: TargetLister
    write_file: Callable[[Path, bytes], None]


def exclusive_write(path: Path, data: bytes) -> None:
    """Create `path` and write `data`. Raises FileExistsError if it exists (never overwrites).

    A file that could not be written completely is removed again.
    """
    handle = path.open("xb")
    try:
        with handle:
            handle.write(data)
    except BaseException:
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)
        raise


def utc_now() -> datetime:
    return datetime.now(UTC)


def never_stop() -> bool:
    return False


def real_dependencies() -> PollDeps:
    return PollDeps(
        clock=utc_now,
        sleep=time.sleep,
        fetch=curl_fetch,
        should_stop=never_stop,
        list_targets=installed_targets,
        write_file=exclusive_write,
    )


@dataclass(frozen=True)
class PollOptions:
    fixtures_dir: Path
    duration_minutes: int
    match_note: str


@dataclass
class PollStats:
    polls: int = 0
    ok: int = 0
    blocked: int = 0
    failed: int = 0
    files_not_written: int = 0
    gaps: list[tuple[str, float]] = field(default_factory=list)
    first_file: str | None = None
    last_file: str | None = None


@dataclass(frozen=True)
class PollResult:
    stats: PollStats
    exit_code: int
    stop_reason: str
    manifest_path: Path
    notes_written: bool


def clean_match_note(text: str | None) -> str:
    """One line, trimmed, no secrets. Raises ValueError when the text looks like a secret."""
    note = " ".join((text or "").split())
    if len(note) > MAX_MATCH_NOTE_CHARS:
        raise ValueError(
            f"--match-note is too long ({len(note)} characters, maximum {MAX_MATCH_NOTE_CHARS})"
        )
    if note and scan_secrets(note):
        raise ValueError(
            "--match-note looks like a cookie, token or password. Notes must never hold those."
        )
    return note


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def clock_text(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%H:%M:%S") + " UTC"


def block_reason(response: FetchResponse, extension: str) -> str | None:
    """Why this answer counts as a block, or None."""
    if response.status in BLOCK_STATUSES:
        return f"status {response.status}"
    body = response.body
    if extension in {"html", "txt"} or len(body) <= CAPTCHA_SMALL_BODY_BYTES:
        head = body[:CAPTCHA_SCAN_BYTES].lower()
        if any(marker in head for marker in CAPTCHA_MARKERS):
            return "page looks like a CAPTCHA or bot check"
    return None


def retry_after_seconds(value: str | None) -> float:
    """Seconds from a numeric Retry-After header (a date form is ignored), else 0."""
    if value is None:
        return 0.0
    text = value.strip()
    return float(int(text)) if text.isdigit() and len(text) <= 7 else 0.0


def append_run_block(notes_path: Path, source: str, block: str) -> None:
    """Append one block to `_notes.md` (created from the skeleton if missing, else append-only)."""
    if not notes_path.exists():
        with notes_path.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(skeleton(source) + block)
        return
    existing = notes_path.read_text(encoding="utf-8", errors="replace")
    prefix = "" if existing.endswith("\n\n") else ("\n" if existing.endswith("\n") else "\n\n")
    with notes_path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(prefix + block)


class _Sampler:
    def __init__(
        self,
        request: PollRequest,
        target: ResolvedTarget,
        options: PollOptions,
        deps: PollDeps,
    ) -> None:
        self.request = request
        self.target = target
        self.options = options
        self.deps = deps
        self.directory = options.fixtures_dir / request.source
        self.stats = PollStats()
        self.blocks_in_row = 0
        self.failures_in_row = 0
        self.write_failures_in_row = 0
        self.manifest_failed = False
        self.stop_reason = ""
        self.exit_code = 0
        self.run_start = deps.clock()
        self.run_end = self.run_start
        self.manifest_path = self.directory / "_unset"
        self.fetch_request = FetchRequest(
            url=request.url,
            headers=dict(request.headers),
            impersonate=target.name,
            timeout_seconds=REQUEST_TIMEOUT_SECONDS,
        )

    # ------------------------------------------------------------------ files

    def _create_manifest(self) -> None:
        stamp = self.run_start.astimezone(UTC).strftime(TIMESTAMP_FORMAT)
        base = f"_poll_{self.request.what}_{stamp}"
        for name in candidate_names(base, "jsonl"):
            path = self.directory / name
            try:
                with path.open("x", encoding="utf-8", newline="\n"):
                    pass
            except FileExistsError:
                continue
            self.manifest_path = path
            return
        raise OSError("no free manifest name")

    def _manifest(self, record: dict[str, Any]) -> None:
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
        try:
            with self.manifest_path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(line)
        except OSError as exc:
            if not self.manifest_failed:
                self.manifest_failed = True
                reason = exc.strerror or str(exc)
                print(f"WARNING: cannot write the manifest ({reason}). Samples go on.")

    def _save(
        self, body: bytes, extension: str, received: datetime
    ) -> tuple[str | None, str | None]:
        """Write one body under a free name. Returns (file name, None) or (None, error text)."""
        base = base_name(self.request.what, POLL_STATE, received)
        for name in candidate_names(base, extension):
            try:
                self.deps.write_file(self.directory / name, body)
            except FileExistsError:
                continue
            except OSError as exc:
                return None, f"{type(exc).__name__}: {exc.strerror or exc}"[:200]
            return name, None
        return None, "no free file name for this second"

    # ------------------------------------------------------------------- polls

    def _wait_after_block(self, response: FetchResponse | None) -> float:
        base = self.request.interval_seconds * (2.0**self.blocks_in_row)
        extra = retry_after_seconds(response.retry_after) if response else 0.0
        return min(MAX_BACKOFF_SECONDS, max(base, extra, float(self.request.interval_seconds)))

    def _poll_once(self) -> float:
        """One poll. Returns the planned wait before the next one. May set `stop_reason`."""
        interval = float(self.request.interval_seconds)
        response: FetchResponse | None = None
        error: FetchError | None = None
        try:
            response = self.deps.fetch(self.fetch_request)
        except FetchError as exc:
            error = exc
        except Exception as exc:
            text = str(exc).replace(self.request.url, mask_url(self.request.url))
            error = FetchError("other", f"{type(exc).__name__}: {text}"[:300])
        received = self.deps.clock()
        self.stats.polls += 1
        number = self.stats.polls
        record: dict[str, Any] = {"type": "poll", "n": number, "time_utc": iso(received)}
        if response is None:
            assert error is not None
            return self._handle_no_response(error, record, received, number, interval)
        extension = extension_for(response.content_type) or "txt"
        size = len(response.body)
        reason = block_reason(response, extension)
        file_name, write_error = self._save(response.body, extension, received)
        if file_name is None:
            self.stats.files_not_written += 1
            self.write_failures_in_row += 1
            if self.write_failures_in_row >= MAX_WRITE_FAILURES_IN_ROW:
                self.stop_reason = (
                    f"stopped: {MAX_WRITE_FAILURES_IN_ROW} files in a row could not be written"
                )
                self.exit_code = 1
        else:
            self.write_failures_in_row = 0
            self.stats.first_file = self.stats.first_file or file_name
            self.stats.last_file = file_name
        record.update({"http_status": response.status, "bytes": size, "file": file_name})
        if write_error:
            record["write_error"] = write_error
        wait = interval
        redirect_host = location_host(response.location) if 300 <= response.status < 400 else None
        if reason is not None:
            self.stats.blocked += 1
            self.blocks_in_row += 1
            wait = self._wait_after_block(response)
            record.update({"outcome": "blocked", "reason": reason})
            if self.blocks_in_row >= MAX_BLOCKS_IN_ROW and not self.stop_reason:
                self.stop_reason = (
                    f"stopped: {MAX_BLOCKS_IN_ROW} blocks in a row (403, 429 or a CAPTCHA page). "
                    "The site does not want this traffic. Do not retry soon and do not try to get "
                    "around it (D12). Tell the setup chat."
                )
                self.exit_code = 1
            label = f"BLOCKED ({reason})"
        elif 200 <= response.status < 300:
            self.stats.ok += 1
            self.blocks_in_row = 0
            self.failures_in_row = 0
            record["outcome"] = "ok"
            label = ""
        else:
            self.stats.failed += 1
            self.blocks_in_row = 0
            self.failures_in_row += 1
            record.update({"outcome": "failed", "reason": f"http {response.status}"})
            if redirect_host is not None:
                record["redirect_to_host"] = redirect_host
            label = f"FAILED (http {response.status}"
            label += f", redirect to {redirect_host} not followed)" if redirect_host else ")"
            self._check_failure_limit()
        record["next_wait_seconds"] = wait
        self._manifest(record)
        self._print_poll(
            received, number, response.status, size, file_name, write_error, label, wait
        )
        return wait

    def _handle_no_response(
        self,
        error: FetchError,
        record: dict[str, Any],
        received: datetime,
        number: int,
        interval: float,
    ) -> float:
        self.stats.failed += 1
        self.blocks_in_row = 0
        self.failures_in_row += 1
        record.update(
            {
                "http_status": None,
                "bytes": None,
                "file": None,
                "outcome": "failed",
                "error": f"{error.kind}: {error.message}"[:300],
                "next_wait_seconds": interval,
            }
        )
        if error.kind == "target":
            self.stop_reason = f"stopped: the HTTP client refused the request ({error.message})"
            self.exit_code = 1
        else:
            self._check_failure_limit()
        self._manifest(record)
        label = f"FAILED ({error.kind}: {error.message[:120]})"
        self._print_poll(received, number, None, None, None, None, label, interval)
        return interval

    def _check_failure_limit(self) -> None:
        if self.failures_in_row >= MAX_FAILURES_IN_ROW and not self.stop_reason:
            self.stop_reason = f"stopped: {MAX_FAILURES_IN_ROW} failed polls in a row"
            self.exit_code = 1

    def _print_poll(
        self,
        received: datetime,
        number: int,
        status: int | None,
        size: int | None,
        file_name: str | None,
        write_error: str | None,
        label: str,
        wait: float,
    ) -> None:
        parts = [clock_text(received), f"#{number}", str(status) if status is not None else "--"]
        if size is not None:
            parts.append(f"{size:,} bytes")
        if label:
            parts.append(label)
        if file_name:
            parts.append(file_name)
        if write_error:
            parts.append(f"FILE NOT WRITTEN ({write_error})")
        if label and not self.stop_reason:
            parts.append(f"next poll in {wait:.0f} s")
        print("  ".join(parts))

    # -------------------------------------------------------------------- loop

    def run(self) -> PollResult:
        self._create_manifest()
        self._print_start()
        self._manifest(
            {
                "type": "run_start",
                "time_utc": iso(self.run_start),
                "source": self.request.source,
                "what": self.request.what,
                "interval_seconds": self.request.interval_seconds,
                "duration_minutes": self.options.duration_minutes,
                "impersonate": self.target.name,
            }
        )
        try:
            self._loop()
        except KeyboardInterrupt:
            self.stop_reason = self.stop_reason or "stopped with Ctrl+C"
        except Exception as exc:
            text = str(exc).replace(self.request.url, mask_url(self.request.url))
            self.stop_reason = f"stopped by an unexpected error: {type(exc).__name__}: {text}"[:300]
            self.exit_code = 1
        self.run_end = self.deps.clock()
        self._manifest(
            {
                "type": "run_end",
                "time_utc": iso(self.run_end),
                "reason": self.stop_reason,
                "polls": self.stats.polls,
                "ok": self.stats.ok,
                "blocked": self.stats.blocked,
                "failed": self.stats.failed,
                "files_not_written": self.stats.files_not_written,
                "gaps": len(self.stats.gaps),
            }
        )
        self._print_summary()
        notes_written = self._write_notes()
        return PollResult(
            stats=self.stats,
            exit_code=self.exit_code,
            stop_reason=self.stop_reason,
            manifest_path=self.manifest_path,
            notes_written=notes_written,
        )

    def _loop(self) -> None:
        duration = timedelta(minutes=self.options.duration_minutes)
        previous_tick: datetime | None = None
        planned_wait = float(self.request.interval_seconds)
        while True:
            if self.deps.should_stop():
                self.stop_reason = "stopped by the stop signal"
                return
            tick = self.deps.clock()
            if tick - self.run_start >= duration:
                self.stop_reason = "the planned duration is over"
                return
            if previous_tick is not None:
                gap = (tick - previous_tick).total_seconds()
                if gap > GAP_FACTOR * planned_wait:
                    self._record_gap(tick, previous_tick, gap, planned_wait)
            wait = self._poll_once()
            if self.stop_reason:
                return
            previous_tick = tick
            planned_wait = wait
            next_due = tick + timedelta(seconds=wait)
            if next_due - self.run_start >= duration:
                self.stop_reason = "the planned duration is over"
                return
            remaining = (next_due - self.deps.clock()).total_seconds()
            # Sleep at most the planned wait, and nothing if we are already late. A late poll
            # never makes the next one earlier: the next tick is measured from this one.
            sleep_for = min(max(remaining, 0.0), wait)
            if sleep_for > 0:
                self.deps.sleep(sleep_for)

    def _record_gap(
        self, tick: datetime, previous: datetime, gap: float, planned_wait: float
    ) -> None:
        self.stats.gaps.append((iso(tick), round(gap, 1)))
        self._manifest(
            {
                "type": "gap",
                "time_utc": iso(tick),
                "previous_poll_utc": iso(previous),
                "gap_seconds": round(gap, 1),
                "expected_wait_seconds": planned_wait,
            }
        )
        print(
            f"WARNING: {gap:.0f} s since the previous poll (planned wait {planned_wait:.0f} s). "
            "Did the PC sleep? The samples have a gap here; note it."
        )

    # ------------------------------------------------------------ console, notes

    def _print_start(self) -> None:
        shown = mask_for_notes(list(self.request.headers.items()))
        removed = ", ".join(self.request.removed_header_names) or "none"
        print(f"Sampler: {self.request.source} / {self.request.what}")
        print(f"  Request:  GET {mask_url(self.request.url)}")
        print(f"  Headers:  {len(shown)} sent; removed from the file: {removed}")
        print(f"  Target:   {self.target.name} ({self.target.how})")
        print(
            f"  Interval: {self.request.interval_seconds} s   "
            f"Duration: {self.options.duration_minutes} min   Folder: {self.directory}"
        )
        print(f"  Manifest: {self.manifest_path.name}")
        if self.options.match_note:
            print(f"  Match:    {self.options.match_note}")
        for line in REMINDER_LINES:
            print(line)
        print("")

    def _print_summary(self) -> None:
        stats = self.stats
        print("")
        print(f"Run finished: {self.stop_reason}")
        print(
            f"  polls {stats.polls}: ok {stats.ok}, blocked {stats.blocked}, "
            f"failed {stats.failed}; files not written {stats.files_not_written}; "
            f"gaps {len(stats.gaps)}"
        )
        print(f"  first file: {stats.first_file or 'none'}")
        print(f"  last file:  {stats.last_file or 'none'}")
        print(f"  manifest:   {self.manifest_path.name}")

    def _notes_block(self) -> str:
        stats = self.stats
        request = self.request
        stamp = self.run_start.astimezone(UTC).strftime(TIMESTAMP_FORMAT)
        sent = mask_for_notes(list(request.headers.items()))
        removed = ", ".join(request.removed_header_names) or "none"
        gaps = "; ".join(f"{when} ({seconds:g} s)" for when, seconds in stats.gaps) or "none"
        lines = [
            f"## Poll run {stamp} ({request.what})",
            f"- Sampler run, started (UTC): {iso(self.run_start)}",
            f"- Ended (UTC): {iso(self.run_end)}",
            f"- Stopped because: {self.stop_reason}",
            f"- Request URL: {mask_url(request.url)}",
            "- Method: GET",
            f"- Request headers used ({len(sent)}):",
        ]
        lines.extend(f"  - {name}: {value}" for name, value in sent)
        lines.extend(
            [
                f"- Request headers removed ({len(request.removed_header_names)}): {removed}",
                f"- Impersonation target: {self.target.name} ({self.target.how})",
                f"- Interval: {request.interval_seconds} s (never below {MIN_INTERVAL_SECONDS}). "
                f"Planned duration: {self.options.duration_minutes} min (maximum "
                f"{MAX_DURATION_MINUTES})",
                f"- First file: {stats.first_file or 'none'}",
                f"- Last file: {stats.last_file or 'none'}",
                f"- Polls: {stats.polls}. ok: {stats.ok}, blocked: {stats.blocked}, "
                f"failed: {stats.failed}. Files not written: {stats.files_not_written}",
                f"- Gaps (more than twice the planned wait): {len(stats.gaps)}: {gaps}",
                f"- Manifest: {self.manifest_path.name}",
                f"- Match note: {self.options.match_note or 'none given'}",
                f"- Body note: {BODY_NOTE}",
                "- Real minutes of goals, cards, substitutions, half time, full time (owner):",
                "",
                "",
            ]
        )
        return "\n".join(lines)

    def _write_notes(self) -> bool:
        try:
            append_run_block(self.directory / NOTES_NAME, self.request.source, self._notes_block())
        except OSError as exc:
            reason = exc.strerror or str(exc)
            print(f"WARNING: cannot write {NOTES_NAME} ({reason}). Add the run by hand.")
            return False
        print(f"  notes:      one block added to {NOTES_NAME}")
        return True


def run_poll(
    request: PollRequest, target: ResolvedTarget, options: PollOptions, deps: PollDeps
) -> PollResult:
    """Run the sampler. Raises OSError only if the folder or the manifest cannot be created."""
    sampler = _Sampler(request, target, options, deps)
    sampler.directory.mkdir(parents=True, exist_ok=True)
    longest = f"{request.what}_{POLL_STATE}_00000000-000000-99.json"
    if path_too_long(sampler.directory / longest):
        raise OSError("the fixtures folder path is too long for Windows; use a shorter path")
    return sampler.run()


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("request_file", type=Path, help="a request file made by `make-request`")
    parser.add_argument(
        "--duration-min",
        type=int,
        default=None,
        metavar="MINUTES",
        help=f"how long to poll (default: the request file's duration, maximum "
        f"{MAX_DURATION_MINUTES})",
    )
    parser.add_argument(
        "--match-note",
        default="",
        metavar="TEXT",
        help='free text for the notes, for example "Team A v Team B, kickoff 15:00"',
    )
    parser.add_argument(
        "--fixtures-dir",
        type=Path,
        default=None,
        help="fixtures folder (default tests/fixtures under the current folder)",
    )


def execute(args: argparse.Namespace, deps: PollDeps) -> int:
    try:
        fixtures = resolve_fixtures_dir(args.fixtures_dir)
        request = load_request_file(args.request_file)
        minutes = args.duration_min if args.duration_min is not None else request.duration_minutes
        check_effective_duration(minutes)
        note = clean_match_note(args.match_note)
        target = resolve_target(request.impersonate, deps.list_targets())
    except (FixturesDirError, RequestFileError, TargetError, ValueError) as exc:
        print(f"error: {exc}")
        return 1
    options = PollOptions(fixtures_dir=fixtures, duration_minutes=minutes, match_note=note)
    try:
        result = run_poll(request, target, options, deps)
    except OSError as exc:
        print(f"error: cannot start the sampler: {exc.strerror or exc}")
        return 1
    return result.exit_code


def run(args: argparse.Namespace) -> int:
    return execute(args, real_dependencies())


COMMAND = Command(
    name="poll",
    help="poll ONE request from a request file about once a minute and save every response",
    add_arguments=add_arguments,
    run=run,
)
