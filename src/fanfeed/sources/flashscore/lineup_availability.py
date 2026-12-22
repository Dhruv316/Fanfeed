"""Flashscore lineup availability (A13d): official, predicted or absent. A pure function.

THE RULE (A13a, docs/BUILD_LOG.md, "A13d: the availability rule", tightened in A13e). Per event
participant, in this order:
1. PREDICTED: it has a `predictedLineup` block (an object), OR any of its blocks carries a
   predicted marker (`__typename` "PredictedLineup" or a `PREDICTED_STARTERS` group). A13e: a
   body that mixes predicted and official markers ends here, the safest result (not official,
   no records). A13d let the official block win; that decision is reversed.
2. OFFICIAL: else, it has a `lineup` block (an object) with a non-empty `players` list.
3. ABSENT: else (no block, or a `lineup` block without players).
The answer has the state that ALL its participants have, with one exception (A13e): if ANY
participant is predicted, the whole answer is PREDICTED, so a predicted marker next to an
official one can never give records. No participant, or participants in other different states
(official with absent), is a shape no sample shows: `SourceFormatError` naming the positions
(never a value). A predicted lineup is never taken for an official one.

Observed in samples: O, F and L (official: both participants rule 2), P (predicted: both rule
1, no `lineup` key), the missing-players answer (`lineup` without `players`: rule 3). Not
observed: a `dlie2` answer of a match whose lineup is not published (see the log).
"""

from typing import Final

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.flashscore.lineup_mapping import PREDICTED_STARTERS_GROUP
from fanfeed.sources.flashscore.lineups_reader import (
    RawLineupBlock,
    RawLineupEntries,
    RawLineupParticipant,
)
from fanfeed.sources.parsing import LineupAvailability, changed_format

# Observed in samples: the `__typename` of the block under `predictedLineup` (sample P).
PREDICTED_TYPENAME: Final = "PredictedLineup"


def has_predicted_marker(block: RawLineupBlock) -> bool:
    """True when the block says it is predicted: its type name or one of its group types."""
    if block.typename == PREDICTED_TYPENAME:
        return True
    return any(group.group_type == PREDICTED_STARTERS_GROUP for group in block.groups or ())


def participant_availability(participant: RawLineupParticipant) -> LineupAvailability:
    """The state of one participant by the rule above."""
    official = participant.official
    if participant.predicted is not None or (
        official is not None and has_predicted_marker(official)
    ):
        return LineupAvailability.PREDICTED
    if official is not None and official.players_count:
        return LineupAvailability.OFFICIAL
    return LineupAvailability.ABSENT


def _undecidable(what: str) -> SourceFormatError:
    return changed_format(Source.FLASHSCORE, f"the lineup availability cannot be decided: {what}")


def classify_lineup_availability(reading: RawLineupEntries) -> LineupAvailability:
    """The availability of a read answer. Raises `SourceFormatError` when it cannot be decided."""
    if not reading.participants:
        raise _undecidable("the answer has no event participants")
    states = [participant_availability(p) for p in reading.participants]
    if LineupAvailability.PREDICTED in states:
        return LineupAvailability.PREDICTED
    if len(set(states)) > 1:
        detail = ", ".join(f"position {i} is {state.value}" for i, state in enumerate(states))
        raise _undecidable(f"the participants disagree ({detail})")
    return states[0]
