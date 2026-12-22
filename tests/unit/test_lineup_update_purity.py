"""The lineup rules are pure and their flag table is complete (A14a)."""

import ast
import copy
import inspect
import socket
import time
from datetime import datetime
from pathlib import Path

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.validate import (
    lineup_identity,
    lineup_update,
    lineup_update_flags,
    lineup_update_types,
)
from fanfeed.validate.fixture_flags import FlagSeverity
from fanfeed.validate.lineup_update_flags import (
    LINEUP_FLAG_RULES,
    LineupFlag,
    LineupFlagCode,
)
from fanfeed.validate.lineup_update_types import LineupDecision, LineupHoldState
from tests.unit.lineup_update_helpers import (
    at,
    context,
    decide,
    edited,
    find,
    official,
    replace_one,
    stored_after,
    without,
)

MODULES = (lineup_identity, lineup_update, lineup_update_flags, lineup_update_types)
BANNED_IMPORTS = {"socket", "http", "urllib", "requests", "curl_cffi", "psycopg", "random", "time"}


def test_the_pure_modules_import_no_network_database_clock_or_random() -> None:
    for module in MODULES:
        tree = ast.parse(Path(inspect.getfile(module)).read_text(encoding="utf-8"))
        names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module.split(".")[0])
        assert not names & BANNED_IMPORTS, module.__name__
        text = Path(inspect.getfile(module)).read_text(encoding="utf-8")
        assert "datetime.now" not in text and "utcnow" not in text, module.__name__


def test_the_rules_never_touch_the_network_or_the_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_: object, **__: object) -> None:
        raise AssertionError("the rules must not use the network or the clock")

    stored = stored_after(official().records)
    gone = find(official().records, "Arsenal", official().records[0].role.BENCH, 0)
    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(time, "time", forbidden)
    monkeypatch.setattr(time, "monotonic", forbidden)
    result = decide(without(official().records, gone), stored, when=at(1))
    assert result.counts.held == 1


def test_the_inputs_are_never_changed_and_the_output_is_deterministic() -> None:
    records = official().records
    stored = stored_after(records)
    gone = find(records, "Arsenal", records[0].role.BENCH, 1)
    out = find(records, "Manchester Utd", records[0].role.STARTER, 2)
    poll = replace_one(without(records, gone), out, edited(out, shirt_number=88))
    first = decide(poll, stored, when=at(1))
    state = first.hold_state
    snapshot = copy.deepcopy((stored, state, poll))
    one = decide(poll, stored, state=state, when=at(2))
    two = decide(poll, stored, state=state, when=at(2))
    assert one == two
    assert (stored, state, poll) == snapshot


def test_a_decision_may_not_be_built_in_a_wrong_shape() -> None:
    with pytest.raises(ValueError, match="at least one flag"):
        LineupDecision("t", "k", lineup_update_types.LineupAction.HOLD)
    with pytest.raises(ValueError, match="at least one changed"):
        LineupDecision("t", "k", lineup_update_types.LineupAction.UPDATE)
    with pytest.raises(ValueError, match="no changes"):
        LineupDecision(
            "t",
            "k",
            lineup_update_types.LineupAction.NO_CHANGE,
            changes=(
                lineup_update_types.LineupFieldChange(lineup_update_types.LineupField.ROLE, None),
            ),
        )
    with pytest.raises(ValueError, match="sorted"):
        LineupHoldState(holds=())  # an empty state is fine
        lineup_update_types.PendingLineupHold(
            "m", Source.FLASHSCORE, "t", ("b", "a"), (LineupFlagCode.LINEUP_MASS_REMOVAL,), at(0), 1
        )


def test_the_flag_table_is_complete_with_safe_messages() -> None:
    assert set(LINEUP_FLAG_RULES) == set(LineupFlagCode)
    for code in LineupFlagCode:
        flag = LineupFlag(code)
        assert flag.message and len(flag.message) < 100
        assert flag.severity in FlagSeverity
        assert flag.creates_hold is (flag.severity is FlagSeverity.ERROR)
    holds = {c for c in LineupFlagCode if LineupFlag(c).creates_hold}
    assert holds == {
        LineupFlagCode.LINEUP_PLAYER_MISSING,
        LineupFlagCode.LINEUP_MASS_REMOVAL,
        LineupFlagCode.LINEUP_SHRANK_AFTER_KICKOFF,
    }


def test_every_flag_code_is_documented_and_tested_by_some_rule_test() -> None:
    text = Path(inspect.getfile(lineup_update_flags)).read_text(encoding="utf-8")
    rules = Path("tests/unit/test_lineup_update_rules.py").read_text(encoding="utf-8")
    for code in LineupFlagCode:
        assert f"`{code.value}`" in text, code
        assert f"Code.{code.name}" in rules, code


def test_an_unstarted_match_context_helper_is_really_not_started() -> None:
    assert context().status is MatchStatus.NOT_STARTED
    assert isinstance(at(0), datetime)
