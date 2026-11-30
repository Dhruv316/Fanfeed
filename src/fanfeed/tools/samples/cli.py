"""Command line for `python -m fanfeed.tools.samples`.

A new command (like the sampler's `poll`, added in A05a) is one module that exposes a `Command`
plus one entry in `COMMANDS`. Nothing else here changes.
"""

import argparse
from collections.abc import Sequence

from fanfeed.tools.samples import check_cmd, inspect_cmd, poll_cmd, request_cmd, save_cmd
from fanfeed.tools.samples.command import Command
from fanfeed.tools.samples.console import make_console_safe

COMMANDS: tuple[Command, ...] = (
    inspect_cmd.COMMAND,
    save_cmd.COMMAND,
    request_cmd.COMMAND,
    check_cmd.COMMAND,
    poll_cmd.COMMAND,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m fanfeed.tools.samples",
        description="Sample helper tools for the owner (not part of the live service).",
    )
    subparsers = parser.add_subparsers(dest="command", required=True, metavar="command")
    for command in COMMANDS:
        sub = subparsers.add_parser(command.name, help=command.help, description=command.help)
        command.add_arguments(sub)
        sub.set_defaults(run=command.run)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    make_console_safe()
    args = build_parser().parse_args(argv)
    return int(args.run(args))
