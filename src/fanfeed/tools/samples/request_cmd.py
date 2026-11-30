"""`make-request`: write a request file from one HAR entry, for the sampler (A05a).

Request file format, version 1 (JSON, UTF-8). Fields the sampler reads:

    format            always "fanfeed-request-file"
    version           1
    source            "flashscore" | "rubiscore" | "scores365"
    what              a `what` label (not "unlabeled"); the sampler names its files with it
    url               the request URL, exactly as captured (may hold query secrets: keep the file
                      in samples_inbox/, which git ignores)
    method            always "GET"
    headers           object: header name -> value (duplicates joined with ", ")
    interval_seconds  seconds between requests (default 60)
    duration_minutes  how long to keep polling (default 120)

Optional field the sampler reads (`make-request` does not write it; add it by hand if needed):

    impersonate       the curl_cffi impersonation target name. Missing: the sampler chooses the
                      newest chrome target of the installed curl_cffi (see poll_fetch)

Informational fields the sampler ignores: `captured_utc`, `har_entry`, `dropped_headers`.
"""

import argparse
import json
from pathlib import Path
from typing import Any

from fanfeed.tools.samples.command import Command
from fanfeed.tools.samples.console import write_text_file
from fanfeed.tools.samples.constants import (
    DEFAULT_DURATION_MINUTES,
    DEFAULT_INTERVAL_SECONDS,
    REQUEST_FILE_FORMAT,
    REQUEST_FILE_VERSION,
    SOURCES,
    WHATS,
)
from fanfeed.tools.samples.har import HarError, load_har
from fanfeed.tools.samples.headers import filter_headers, suspicious_header_names


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("har_file", type=Path, help="the .har file exported from Chrome")
    parser.add_argument("--pick", type=int, required=True, metavar="N", help="entry number")
    parser.add_argument("--source", required=True, choices=SOURCES, help="which site this is")
    parser.add_argument(
        "--what", required=True, choices=WHATS, help=f"what it returns: {', '.join(WHATS)}"
    )
    parser.add_argument("--out", required=True, type=Path, metavar="FILE", help="request file")
    parser.add_argument(
        "--interval-seconds", type=int, default=DEFAULT_INTERVAL_SECONDS, help="default 60"
    )
    parser.add_argument(
        "--duration-minutes", type=int, default=DEFAULT_DURATION_MINUTES, help="default 120"
    )


def _join_duplicates(headers: list[tuple[str, str]]) -> dict[str, str]:
    joined: dict[str, str] = {}
    for name, value in headers:
        joined[name] = f"{joined[name]}, {value}" if name in joined else value
    return joined


def run(args: argparse.Namespace) -> int:
    if args.interval_seconds < 1 or args.duration_minutes < 1:
        print("error: --interval-seconds and --duration-minutes must be at least 1")
        return 1
    try:
        entries = load_har(args.har_file)
    except HarError as exc:
        print(f"error: {exc}")
        return 1
    entry = next((e for e in entries if e.index == args.pick), None)
    if entry is None:
        print(f"error: no entry numbered {args.pick} in {args.har_file.name}")
        return 1
    if entry.method != "GET":
        print(f"error: entry {entry.index} is a {entry.method}. Only GET is supported.")
        return 1
    if entry.has_request_body:
        print(f"error: entry {entry.index} has a request body. Only GET without a body works.")
        return 1
    if not entry.url:
        print(f"error: entry {entry.index} has no URL")
        return 1
    filtered = filter_headers(entry.request_headers, request_file=True)
    moment = entry.started_utc
    document: dict[str, Any] = {
        "format": REQUEST_FILE_FORMAT,
        "version": REQUEST_FILE_VERSION,
        "source": args.source,
        "what": args.what,
        "url": entry.url,
        "method": "GET",
        "headers": _join_duplicates(filtered.kept),
        "interval_seconds": args.interval_seconds,
        "duration_minutes": args.duration_minutes,
        "captured_utc": moment.strftime("%Y-%m-%d %H:%M:%S UTC") if moment else None,
        "har_entry": entry.index,
        "dropped_headers": [{"name": n, "reason": r} for n, r in filtered.removed],
    }
    write_text_file(args.out, json.dumps(document, indent=2, ensure_ascii=False) + "\n")
    print(f"Request file written: {args.out}")
    print(f"  {entry.method} {entry.url}")
    print(f"  headers kept: {len(filtered.kept)}  dropped: {len(filtered.removed)}")
    for name, reason in filtered.removed:
        print(f"  dropped {name}: {reason}")
    secrets = suspicious_header_names(filtered.kept)
    if secrets:
        names = ", ".join(secrets)
        print(f"  WARNING: these kept headers have names that look like secrets: {names}")
    print("  The file holds the full URL and the kept headers. Keep it in samples_inbox/.")
    print("  Never commit it or paste it into a chat.")
    return 0


COMMAND = Command(
    name="make-request",
    help="write a request file (for the sampler, A05a) from one GET entry of a HAR",
    add_arguments=add_arguments,
    run=run,
)
