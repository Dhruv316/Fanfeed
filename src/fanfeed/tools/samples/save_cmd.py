"""`save`: write chosen response bodies from a HAR into tests/fixtures/<source>/."""

import argparse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from fanfeed.tools.samples.command import Command
from fanfeed.tools.samples.constants import (
    DEFAULT_MAX_SIZE_MB,
    SOURCES,
    STATES,
    UNLABELED,
    WHATS,
)
from fanfeed.tools.samples.fixtures_dir import FixturesDirError, resolve_fixtures_dir
from fanfeed.tools.samples.har import HarEntry, HarError, is_data_entry, load_har
from fanfeed.tools.samples.headers import (
    filter_headers,
    mask_for_notes,
    mask_url,
    suspicious_header_names,
)
from fanfeed.tools.samples.naming import (
    base_name,
    candidate_names,
    extension_for,
    path_too_long,
)
from fanfeed.tools.samples.notes import NOTES_NAME, SampleRecord, append_entry


def parse_pick(text: str) -> list[int]:
    numbers: list[int] = []
    for piece in text.split(","):
        piece = piece.strip()
        if not piece:
            continue
        if not piece.isdigit() or int(piece) < 1:
            raise argparse.ArgumentTypeError(f"not an entry number: {piece!r}")
        numbers.append(int(piece))
    if not numbers:
        raise argparse.ArgumentTypeError("give at least one entry number, for example 3,5,12")
    return sorted(set(numbers))


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("har_file", type=Path, help="the .har file exported from Chrome")
    parser.add_argument("--source", required=True, choices=SOURCES, help="which site this is")
    choose = parser.add_mutually_exclusive_group(required=True)
    choose.add_argument(
        "--pick", type=parse_pick, metavar="N,N,...", help="entry numbers from `inspect`"
    )
    choose.add_argument(
        "--all-data", action="store_true", help="every entry that can carry data (see `inspect`)"
    )
    parser.add_argument(
        "--what",
        choices=WHATS,
        help=f"what the sample is: {', '.join(WHATS)}. Not given: saved as {UNLABELED}, TODO",
    )
    parser.add_argument(
        "--state",
        choices=STATES,
        help=f"match state: {', '.join(STATES)}. Not given: saved as {UNLABELED}, TODO",
    )
    parser.add_argument(
        "--max-size-mb",
        type=float,
        default=DEFAULT_MAX_SIZE_MB,
        help=f"skip bodies larger than this (default {DEFAULT_MAX_SIZE_MB:g})",
    )
    parser.add_argument(
        "--fixtures-dir",
        type=Path,
        default=None,
        help="fixtures folder (default tests/fixtures under the current folder)",
    )


@dataclass
class Summary:
    saved: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _choose_name(
    directory: Path, base: str, extension: str, data: bytes
) -> tuple[Literal["new", "same", "full"], str]:
    """How to name the file: a free name, the name that already holds this content, or no room."""
    for name in candidate_names(base, extension):
        path = directory / name
        if not path.exists():
            return "new", name
        if path.stat().st_size == len(data) and path.read_bytes() == data:
            return "same", name
    return "full", ""


def _save_entry(
    entry: HarEntry,
    *,
    args: argparse.Namespace,
    directory: Path,
    har_name: str,
    summary: Summary,
) -> None:
    label = f"#{entry.index}"
    if entry.is_websocket:
        summary.dropped.append(
            f"{label}: WebSocket messages are not a response body. "
            "Copy them by hand and say so in the notes."
        )
        return
    body = entry.body()
    if body.data is None:
        summary.dropped.append(f"{label}: {body.problem}")
        return
    if not body.data:
        summary.dropped.append(f"{label}: the response body is empty")
        return
    moment = entry.started_utc
    if moment is None:
        summary.dropped.append(f"{label}: the HAR has no start time with a UTC offset")
        return
    extension = extension_for(entry.content_type)
    if extension is None:
        shown = entry.content_type or "none given"
        summary.dropped.append(f"{label}: not a text, JSON or HTML body (content type: {shown})")
        return
    limit = int(args.max_size_mb * 1024 * 1024)
    if len(body.data) > limit:
        megabytes = len(body.data) / (1024 * 1024)
        summary.dropped.append(
            f"{label}: {megabytes:.1f} MB is over the limit of {args.max_size_mb:g} MB "
            "(raise it with --max-size-mb)"
        )
        return
    what = args.what or UNLABELED
    state = args.state or UNLABELED
    base = base_name(what, state, moment)
    choice, name = _choose_name(directory, base, extension, body.data)
    if choice == "same":
        summary.skipped.append(f"{label}: same content already saved as {name}")
        return
    if choice == "full":
        summary.dropped.append(f"{label}: too many different samples in the same second")
        return
    path = directory / name
    if path_too_long(path):
        summary.dropped.append(f"{label}: the path would be too long for Windows")
        return
    try:
        with path.open("xb") as handle:  # exclusive create, binary: never overwrites
            handle.write(body.data)
    except FileExistsError:
        summary.dropped.append(f"{label}: {name} appeared while saving; nothing overwritten")
        return
    summary.saved.append(f"{label}: {name} ({len(body.data)} bytes)")
    request_headers = entry.request_headers
    filtered = filter_headers(request_headers)
    names = suspicious_header_names(filtered.kept)
    if names:
        summary.warnings.append(
            f"{label}: header values withheld in the notes (names look like secrets): "
            + ", ".join(names)
        )
    if mask_url(entry.url) != entry.url:
        summary.warnings.append(f"{label}: secret-looking parts of the URL withheld in the notes")
    record = SampleRecord(
        file_name=name,
        url=mask_url(entry.url),
        method=entry.method,
        status=entry.status,
        content_type=entry.content_type,
        headers_kept=mask_for_notes(filtered.kept),
        removed_names=filtered.removed_names,
        removed_count=len(filtered.removed),
        captured_utc=moment.strftime("%Y-%m-%d %H:%M:%S UTC"),
        what=what,
        state=state,
        har_name=har_name,
        har_index=entry.index,
    )
    append_entry(directory / NOTES_NAME, args.source, record)


def run(args: argparse.Namespace) -> int:
    try:
        fixtures = resolve_fixtures_dir(args.fixtures_dir)
        entries = load_har(args.har_file)
    except (HarError, FixturesDirError) as exc:
        print(f"error: {exc}")
        return 1
    by_index = {entry.index: entry for entry in entries}
    if args.all_data:
        chosen = [entry for entry in entries if is_data_entry(entry)]
    else:
        missing = [n for n in args.pick if n not in by_index]
        if missing:
            numbers = ", ".join(str(n) for n in missing)
            print(f"error: no entry numbered {numbers} in {args.har_file.name}. Nothing saved.")
            return 1
        chosen = [by_index[n] for n in args.pick]
    if not chosen:
        print("Nothing to save: no entry carries data. Try `inspect --all`.")
        return 1
    directory = fixtures / args.source
    directory.mkdir(parents=True, exist_ok=True)
    summary = Summary()
    for entry in chosen:
        _save_entry(
            entry, args=args, directory=directory, har_name=args.har_file.name, summary=summary
        )
    _print_summary(summary, directory)
    return 0 if summary.saved or summary.skipped else 1


def _print_summary(summary: Summary, directory: Path) -> None:
    print(f"Target folder: {directory}")
    counts = (len(summary.saved), len(summary.skipped), len(summary.dropped))
    print("Saved {}, skipped {}, dropped {}".format(*counts))
    for title, items in (
        ("Saved", summary.saved),
        ("Skipped (nothing changed)", summary.skipped),
        ("Dropped (not saved)", summary.dropped),
        ("Warnings", summary.warnings),
    ):
        if items:
            print(f"{title}:")
            for item in items:
                print(f"  {item}")


COMMAND = Command(
    name="save",
    help="save chosen response bodies from a HAR as sample files plus notes",
    add_arguments=add_arguments,
    run=run,
)
