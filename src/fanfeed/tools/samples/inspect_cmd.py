"""`inspect`: list what is in a HAR so the data can be found without knowing the site."""

import argparse
from pathlib import Path

from fanfeed.tools.samples.command import Command
from fanfeed.tools.samples.console import write_text_file
from fanfeed.tools.samples.har import (
    NO_BODIES_MESSAGE,
    HarEntry,
    HarError,
    is_data_entry,
    load_har,
)
from fanfeed.tools.samples.listing import HEADER_ROW, format_row

DEFAULT_URL_WIDTH = 70


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("har_file", type=Path, help="the .har file exported from Chrome")
    parser.add_argument(
        "--all",
        action="store_true",
        help="show everything, including images, fonts, stylesheets and scripts",
    )
    parser.add_argument(
        "--contains",
        metavar="TEXT",
        help="keep entries whose URL or response body contains TEXT (case-insensitive). "
        "JSON may write accents as \\uXXXX, so search for plain letters (a team name)",
    )
    parser.add_argument(
        "--out", type=Path, metavar="FILE", help="also write the same listing to this text file"
    )
    parser.add_argument(
        "--width",
        type=int,
        default=DEFAULT_URL_WIDTH,
        help=f"URL width in characters (default {DEFAULT_URL_WIDTH})",
    )


def _matches(entry: HarEntry, needle: str) -> bool:
    return needle in entry.url.casefold() or needle in entry.search_text().casefold()


def run(args: argparse.Namespace) -> int:
    try:
        entries = load_har(args.har_file)
    except HarError as exc:
        print(f"error: {exc}")
        return 1
    shown: list[HarEntry] = []
    for entry in entries:
        if not args.all and not is_data_entry(entry):
            continue
        if args.contains and not _matches(entry, args.contains.casefold()):
            continue
        shown.append(entry)
    hidden = len(entries) - len(shown)
    has_any_body = any(entry.body_size() for entry in entries)
    lines = [f"HAR: {args.har_file.name}  entries: {len(entries)}  shown: {len(shown)}"]
    if not entries:
        lines.append("This HAR has no entries.")
    if not has_any_body and entries:
        lines.append("")
        lines.extend(NO_BODIES_MESSAGE.splitlines())
    lines.append("")
    lines.append(HEADER_ROW)
    lines.extend(format_row(entry, args.width) for entry in shown)
    if not shown:
        lines.append("(nothing matches)")
    if hidden and not args.all and not args.contains:
        lines.append(f"{hidden} entries hidden (images, fonts, styles, scripts). Use --all.")
    elif hidden:
        lines.append(f"{hidden} entries not shown.")
    lines.append("Numbers are stable. Save with: save FILE --source NAME --pick N,N")
    for line in lines:
        print(line)
    if args.out is not None:
        write_text_file(args.out, "\n".join(lines) + "\n")
        print(f"Listing also written to {args.out}")
    return 0 if has_any_body or not entries else 1


COMMAND = Command(
    name="inspect",
    help="list the entries of a HAR file (find the data without knowing the site)",
    add_arguments=add_arguments,
    run=run,
)
