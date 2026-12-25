"""Flags of the cross-source match link (A18a): ONE table for codes, severity, action and text.

Same conventions as the A08a flags (`validate/fixture_flags.py`): the codes, their severity and
their fixed message live in `LINK_FLAG_RULES` and nowhere else, and each row also says which
action the flag gives. A message never holds body text, a name, an id or a value.

SEVERITY.
- `ERROR`: something is wrong and a person should look.
- `WARNING`: nothing is linked. Worth a look if it repeats.
- `INFO`: expected in normal use. Nothing to do.

THE TABLE (code, severity, action, meaning).

| code                   | severity | action   | meaning                                          |
|------------------------|----------|----------|--------------------------------------------------|
| unknown_team           | error    | skip     | a team name has no alias, never guessed          |
| link_disagrees         | error    | conflict | the stored link no longer fits, or the linked    |
|                        |          |          | match is not among the candidates                |
| match_already_linked   | error    | conflict | the match is linked to another game              |
| ambiguous_candidates   | error    | skip     | more than one match with this pair in the window |
| kickoff_outside_window | warning  | skip     | this pair exists, but not inside the window      |
| sides_swapped          | warning  | skip     | only the reversed pair is inside the window      |
| no_candidate           | info     | skip     | we hold no match with this pair                  |

The actions `link` and `no_change` carry no flag.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final


class LinkAction(StrEnum):
    """What to do with one game."""

    LINK = "link"
    NO_CHANGE = "no_change"
    SKIP = "skip"
    CONFLICT = "conflict"


class LinkFlagSeverity(StrEnum):
    """How much a flag asks of a person."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class LinkFlagCode(StrEnum):
    """Every flag a link decision can carry."""

    UNKNOWN_TEAM = "unknown_team"
    LINK_DISAGREES = "link_disagrees"
    MATCH_ALREADY_LINKED = "match_already_linked"
    AMBIGUOUS_CANDIDATES = "ambiguous_candidates"
    KICKOFF_OUTSIDE_WINDOW = "kickoff_outside_window"
    SIDES_SWAPPED = "sides_swapped"
    NO_CANDIDATE = "no_candidate"


@dataclass(frozen=True, slots=True)
class LinkFlagRule:
    """The severity, the action and the fixed message of one code."""

    severity: LinkFlagSeverity
    action: LinkAction
    message: str


LINK_FLAG_RULES: Final[Mapping[LinkFlagCode, LinkFlagRule]] = MappingProxyType(
    {
        LinkFlagCode.UNKNOWN_TEAM: LinkFlagRule(
            LinkFlagSeverity.ERROR, LinkAction.SKIP, "a team name has no match in the alias table"
        ),
        LinkFlagCode.LINK_DISAGREES: LinkFlagRule(
            LinkFlagSeverity.ERROR,
            LinkAction.CONFLICT,
            "the stored link does not agree with the game or cannot be checked",
        ),
        LinkFlagCode.MATCH_ALREADY_LINKED: LinkFlagRule(
            LinkFlagSeverity.ERROR, LinkAction.CONFLICT, "the match is linked to another game"
        ),
        LinkFlagCode.AMBIGUOUS_CANDIDATES: LinkFlagRule(
            LinkFlagSeverity.ERROR, LinkAction.SKIP, "more than one match fits the game"
        ),
        LinkFlagCode.KICKOFF_OUTSIDE_WINDOW: LinkFlagRule(
            LinkFlagSeverity.WARNING,
            LinkAction.SKIP,
            "the teams fit a match but the kickoff is outside the window",
        ),
        LinkFlagCode.SIDES_SWAPPED: LinkFlagRule(
            LinkFlagSeverity.WARNING, LinkAction.SKIP, "home and away are the other way round"
        ),
        LinkFlagCode.NO_CANDIDATE: LinkFlagRule(
            LinkFlagSeverity.INFO, LinkAction.SKIP, "no match with these teams is held"
        ),
    }
)


@dataclass(frozen=True, slots=True)
class LinkFlag:
    """One flag on one decision.

    `team_names` is set only for `unknown_team`: the raw names that matched no alias, for the
    report. `minutes` is set only for `kickoff_outside_window`: the smallest kickoff difference,
    rounded UP to whole minutes, so it is always larger than the window.
    """

    code: LinkFlagCode
    team_names: tuple[str, ...] = ()
    minutes: int | None = None

    @property
    def severity(self) -> LinkFlagSeverity:
        return LINK_FLAG_RULES[self.code].severity

    @property
    def message(self) -> str:
        return LINK_FLAG_RULES[self.code].message

    @property
    def action(self) -> LinkAction:
        return LINK_FLAG_RULES[self.code].action
