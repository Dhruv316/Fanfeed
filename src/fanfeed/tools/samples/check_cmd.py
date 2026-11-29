"""`check`: report on tests/fixtures (coverage of the docs/06 checklist and rule violations).

Missing items are only reported (exit code 0). Rule violations make the exit code 1: names that
break the naming rule, JSON files that are not valid JSON, and secret-like text in `_notes.md`.
Cookie or token values are never printed: a finding shows only a line number and a kind.
"""

import argparse
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from fanfeed.tools.samples.command import Command
from fanfeed.tools.samples.constants import (
    POLL_ITEM_TEXT,
    POLL_STATE,
    SOURCES,
    UNLABELED,
    ChecklistItem,
    checklist_for,
)
from fanfeed.tools.samples.fixtures_dir import FixturesDirError, resolve_fixtures_dir
from fanfeed.tools.samples.naming import ParsedName, parse_sample_name
from fanfeed.tools.samples.notes import NOTES_NAME, scan_secrets, sections

LIST_WHATS = ("fixtures", "live_list")  # lists: their state does not describe a match
_TODO_RE = re.compile(r"\bTODO\b")
MAX_LISTED = 10


@dataclass(frozen=True)
class Sample:
    name: str
    parsed: ParsedName
    size: int


@dataclass
class SourceReport:
    source: str
    folder_exists: bool = True
    real: list[Sample] = field(default_factory=list)
    polled: list[Sample] = field(default_factory=list)
    ignored: int = 0
    bad_names: list[str] = field(default_factory=list)
    invalid_json: list[str] = field(default_factory=list)
    unlabeled: list[str] = field(default_factory=list)
    todo_notes: list[str] = field(default_factory=list)
    no_notes: list[str] = field(default_factory=list)
    secrets: list[tuple[int, str]] = field(default_factory=list)
    coverage: list[tuple[ChecklistItem, int]] = field(default_factory=list)
    total_bytes: int = 0

    @property
    def violations(self) -> int:
        return len(self.bad_names) + len(self.invalid_json) + len(self.secrets)


def is_ignored_name(name: str) -> bool:
    """Hand-made files, underscore files (like `_notes.md`) and dotfiles are never samples."""
    return name.startswith(("HANDMADE_", "_", "."))


def _covers(item: ChecklistItem, sample: Sample) -> bool:
    parsed = sample.parsed
    if item.what is None:
        if parsed.what in LIST_WHATS or parsed.what == UNLABELED:
            return False
    elif parsed.what != item.what:
        return False
    return parsed.state in item.states


def _is_valid_json(path: Path) -> bool:
    try:
        json.loads(path.read_bytes())
    except (ValueError, OSError):
        return False
    return True


def build_source_report(fixtures: Path, source: str) -> SourceReport:
    report = SourceReport(source=source)
    directory = fixtures / source
    if not directory.is_dir():
        report.folder_exists = False
        report.coverage = [(item, 0) for item in checklist_for(source)]
        return report
    for path in sorted(directory.iterdir()):
        if not path.is_file():
            continue
        if is_ignored_name(path.name):
            report.ignored += 1
            continue
        parsed = parse_sample_name(path.name)
        if parsed is None:
            report.bad_names.append(path.name)
            continue
        sample = Sample(path.name, parsed, path.stat().st_size)
        report.total_bytes += sample.size
        if parsed.state == POLL_STATE:
            report.polled.append(sample)
        else:
            report.real.append(sample)
        if parsed.extension == "json" and not _is_valid_json(path):
            report.invalid_json.append(path.name)
    notes_path = directory / NOTES_NAME
    entries: dict[str, str] = {}
    if notes_path.is_file():
        text = notes_path.read_text(encoding="utf-8", errors="replace")
        entries = sections(text)
        report.secrets = scan_secrets(text)
    for sample in report.real:
        if sample.parsed.what == UNLABELED or sample.parsed.state == UNLABELED:
            report.unlabeled.append(sample.name)
        entry = entries.get(sample.name)
        if entry is None:
            report.no_notes.append(sample.name)
        elif _TODO_RE.search(entry):
            report.todo_notes.append(sample.name)
    for item in checklist_for(source):
        report.coverage.append((item, sum(1 for s in report.real if _covers(item, s))))
    return report


def build_reports(fixtures: Path) -> list[SourceReport]:
    return [build_source_report(fixtures, source) for source in SOURCES]


def _listed(names: list[str]) -> list[str]:
    if not names:
        return ["    none"]
    lines = [f"    {name}" for name in names[:MAX_LISTED]]
    if len(names) > MAX_LISTED:
        lines.append(f"    ... and {len(names) - MAX_LISTED} more")
    return lines


def _size_text(size: int) -> str:
    return f"{size / (1024 * 1024):.2f} MB" if size >= 1024 * 1024 else f"{size / 1024:.1f} KB"


def render(reports: list[SourceReport]) -> list[str]:
    lines: list[str] = []
    for report in reports:
        lines.append(f"== {report.source} ==")
        if not report.folder_exists:
            lines.extend(["  folder not found (create it by saving a sample)", ""])
            continue
        lines.append(
            f"  real samples: {len(report.real)}   polled samples: {len(report.polled)}   "
            f"total size: {_size_text(report.total_bytes)}   ignored files: {report.ignored}"
        )
        lines.append("  coverage of docs/06 (from the what and state labels):")
        for item, count in report.coverage:
            status = "present" if count else "missing" if item.required else "missing (optional)"
            lines.append(f"    {status:<18} {item.text}  [{count}]")
        lines.append(f"    {'see sampler':<18} {POLL_ITEM_TEXT}  [{len(report.polled)}]")
        sections_to_show = (
            ("samples still labeled unlabeled", report.unlabeled),
            ("samples with TODO in their notes entry", report.todo_notes),
            ("samples without a notes entry (polled samples are not checked)", report.no_notes),
            ("files that break the naming rule  (RULE VIOLATION)", report.bad_names),
            ("JSON files that are not valid JSON  (RULE VIOLATION)", report.invalid_json),
            ("polled samples (apart, not in the checklist)", [s.name for s in report.polled]),
        )
        for title, names in sections_to_show:
            lines.append(f"  {title}:")
            lines.extend(_listed(names))
        lines.append(f"  secret-like text in {NOTES_NAME}  (RULE VIOLATION):")
        if report.secrets:
            lines.extend(f"    line {number}: looks like {kind}" for number, kind in report.secrets)
        else:
            lines.append("    none")
        lines.append("")
    return lines


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--fixtures-dir",
        type=Path,
        default=None,
        help="fixtures folder (default tests/fixtures under the current folder)",
    )


def run(args: argparse.Namespace) -> int:
    try:
        fixtures = resolve_fixtures_dir(args.fixtures_dir)
    except FixturesDirError as exc:
        print(f"error: {exc}")
        return 1
    reports = build_reports(fixtures)
    for line in render(reports):
        print(line)
    problems = sum(report.violations for report in reports)
    if problems:
        print(f"RULE VIOLATIONS: {problems}. Fix them (see the lines marked above).")
        return 1
    print("No rule violations. Missing items are only a report, not an error.")
    return 0


COMMAND = Command(
    name="check",
    help="report on tests/fixtures: coverage of the docs/06 checklist and rule violations",
    add_arguments=add_arguments,
    run=run,
)
