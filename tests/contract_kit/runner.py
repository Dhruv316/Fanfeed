"""`check_parser_contract`: the ONE entry point of the contract test kit (A06b-2b part 1).

HOW A PARSER TEST CALLS IT (the same way for every parser, A07 and later)

    samples = list_samples(FIXTURES, Source.FLASHSCORE, what="fixtures")
    if not samples:
        pytest.skip("no real flashscore fixtures sample yet")
    check_parser_contract(parse_fixtures, Capability.FIXTURES, samples)

It returns a `ContractReport` when every rule passes on every sample, and raises
`ContractViolation` (an `AssertionError`, so pytest shows it as a failed test) otherwise. The
message names every failed rule and the sample file it failed on, for example

    rule 1 (same input twice gives equal output) failed on flashscore/fixtures_na_20261130-
    120000.json: record 3 differs between the two calls in: match_id

WHAT IT DOES
- Each sample is replayed unchanged through `ReplayFetcher` (the file's bytes, the time in its
  name as `fetched_at`). The files are only read.
- Every rule of `rules.RULES` runs on every sample, each on a fresh replay and each with the
  network guard on. All failures are collected, so one run shows everything that is wrong.
- It works from a plain test and from inside a running event loop (the replay never waits for
  anything, so it is driven by hand and never needs `asyncio.run`).

Giving no samples is an error and not a pass (a source without samples is skipped by the test,
with a reason). All samples must belong to one source, the source of the parser.
"""

from collections.abc import Coroutine, Sequence
from dataclasses import dataclass
from typing import Any, Final

from fanfeed.domain.enums import Source
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.parsing import Capability, Parser
from fanfeed.sources.records import SourceRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection
from fanfeed.sources.sample_listing import SampleFile
from tests.contract_kit.network import network_blocked
from tests.contract_kit.rules import RULES, Rule, RuleCase

# The replay puts this URL in the response. It is a placeholder (`.invalid` never resolves), not a
# URL of any source. A parser must work from the body, so the URL must not matter.
DEFAULT_URL: Final = "https://replay.invalid/contract-kit"


class ContractKitSetupError(ValueError):
    """The kit was called wrongly (no samples, mixed sources, bad rule list). The parser is not
    judged: this is a mistake in the test."""


@dataclass(frozen=True)
class RuleFailure:
    """One rule that failed on one sample. `message` is one line, free of data values."""

    rule: Rule
    sample_name: str
    source: Source
    message: str

    def line(self) -> str:
        return f"{self.rule.label} failed on {self.source.value}/{self.sample_name}: {self.message}"


@dataclass(frozen=True)
class ContractReport:
    """What a kit run covered. `checks` is the number of (rule, sample) pairs that were run."""

    source: Source
    capability: Capability
    sample_names: tuple[str, ...]
    rule_numbers: tuple[int, ...]
    failures: tuple[RuleFailure, ...]

    @property
    def checks(self) -> int:
        return len(self.sample_names) * len(self.rule_numbers)

    @property
    def passed(self) -> bool:
        return not self.failures


class ContractViolation(AssertionError):
    """A parser broke at least one rule. `report` holds every failure."""

    def __init__(self, report: ContractReport) -> None:
        self.report = report
        self.failures = report.failures
        count = len(report.failures)
        head = (
            f"parser contract: {count} of {report.checks} checks failed "
            f"({report.source.value}, {report.capability.value})"
        )
        super().__init__("\n".join([head, *(f"  {failure.line()}" for failure in report.failures)]))


def _finish[T](coroutine: Coroutine[Any, Any, T]) -> T:
    """Run a coroutine that never waits (the replay fetch) to its end, without an event loop."""
    try:
        coroutine.send(None)
    except StopIteration as done:
        value: T = done.value
        return value
    coroutine.close()
    raise RuntimeError("the replay fetch waited; the kit expects it to finish at once")


def _replay(sample: SampleFile, url: str) -> RawResponse:
    """The sample as a `RawResponse`, through `ReplayFetcher` (`<fixtures>/<source>/<file>`)."""
    fetcher = ReplayFetcher(
        sample.path.parent.parent, sample.source, ReplaySelection(file_name=sample.name)
    )
    return _finish(fetcher.fetch(FetchRequest(source=sample.source, url=url)))


def _check_setup(samples: Sequence[SampleFile], rules: Sequence[Rule]) -> Source:
    if not samples:
        raise ContractKitSetupError(
            "no sample files were given: there is nothing to check. A test for a source "
            "without samples should be skipped, with a reason, before it calls the kit"
        )
    sources = {sample.source for sample in samples}
    if len(sources) != 1:
        raise ContractKitSetupError("all samples must belong to one source (the parser's source)")
    names = [sample.name for sample in samples]
    if len(set(names)) != len(names):
        raise ContractKitSetupError("a sample was given twice")
    if not rules:
        raise ContractKitSetupError("no rules were given")
    numbers = [rule.number for rule in rules]
    if len(set(numbers)) != len(numbers):
        raise ContractKitSetupError("two rules have the same number")
    if len({rule.name for rule in rules}) != len(rules):
        raise ContractKitSetupError("two rules have the same name")
    return next(iter(sources))


def check_parser_contract[R: SourceRecord](
    parser: Parser[R],
    capability: Capability,
    samples: Sequence[SampleFile],
    *,
    rules: Sequence[Rule] = RULES,
    url: str = DEFAULT_URL,
) -> ContractReport:
    """Run every rule on every sample. Return the report, or raise `ContractViolation`.

    `parser`: the pure parse function. `capability`: what it parses (fixtures, live state, ...).
    `samples`: its real sample files, for example from `list_samples`. `rules` (default: all of
    `rules.RULES`) is for the kit's own tests; a parser test never passes it. `url` is the
    placeholder URL the replay puts into the response.
    """
    source = _check_setup(samples, rules)
    failures: list[RuleFailure] = []
    for rule in rules:
        for sample in samples:
            raw = _replay(sample, url)
            with network_blocked() as guard:
                message = rule.check(RuleCase(parser, capability, sample, raw, guard))
            if message is not None:
                failures.append(RuleFailure(rule, sample.name, source, message))
    report = ContractReport(
        source=source,
        capability=capability,
        sample_names=tuple(sample.name for sample in samples),
        rule_numbers=tuple(rule.number for rule in rules),
        failures=tuple(failures),
    )
    if failures:
        raise ContractViolation(report)
    return report
