"""The parser contract test kit (A06b-2b). Import from here:

    from tests.contract_kit import check_parser_contract

One entry point, `check_parser_contract(parser, capability, samples)`, runs the named rules in
`rules.RULES` on every real sample. See `runner.py` for how to call it and `rules.py` for how to
add a rule. All of it is test code: nothing under `src/` imports it.
"""

from tests.contract_kit.datetimes import find_naive_datetimes, is_naive
from tests.contract_kit.network import NetworkAccessError, NetworkGuard, network_blocked
from tests.contract_kit.outcome import Outcome, describe_difference, run_parser
from tests.contract_kit.rules import RULES, Rule, RuleCase, RuleCheck
from tests.contract_kit.runner import (
    DEFAULT_URL,
    ContractKitSetupError,
    ContractReport,
    ContractViolation,
    RuleFailure,
    check_parser_contract,
)

__all__ = [
    "DEFAULT_URL",
    "RULES",
    "ContractKitSetupError",
    "ContractReport",
    "ContractViolation",
    "NetworkAccessError",
    "NetworkGuard",
    "Outcome",
    "Rule",
    "RuleCase",
    "RuleCheck",
    "RuleFailure",
    "check_parser_contract",
    "describe_difference",
    "find_naive_datetimes",
    "is_naive",
    "network_blocked",
    "run_parser",
]
