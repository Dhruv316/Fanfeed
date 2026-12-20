"""Flashscore lineup availability (A13d): official, predicted or absent. A pure function.

THE RULE (A13a, docs/BUILD_LOG.md, "A13d: the availability rule"). Per event participant:
1. OFFICIAL: it has a `lineup` block (an object) with a non-empty `players` list.
2. PREDICTED: else, it has a `predictedLineup` block (an object).
3. ABSENT: else (no block, or a `lineup` block without players).
The answer has the state that ALL its participants have. No participant, or participants in
different states, is a shape no sample shows: `SourceFormatError` naming the positions (never a
value). Official wins over predicted, so a predicted lineup can never turn an official one
into something less, and a predicted lineup is never taken for an official one.

Observed in samples: O, F and L (official: both participants rule 1), P (predicted: both rule
2, no `lineup` key), the missing-players answer (`lineup` without `players`: rule 3). Not
observed: a `dlie2` answer of a match whose lineup is not published (see the log).
"""

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import SourceFormatError
from fanfeed.sources.flashscore.lineups_reader import RawLineupEntries, RawLineupParticipant
from fanfeed.sources.parsing import LineupAvailability, changed_format


def participant_availability(participant: RawLineupParticipant) -> LineupAvailability:
    """The state of one participant by the rule above."""
    official = participant.official
    if official is not None and official.players_count:
        return LineupAvailability.OFFICIAL
    if participant.predicted is not None:
        return LineupAvailability.PREDICTED
    return LineupAvailability.ABSENT


def _undecidable(what: str) -> SourceFormatError:
    return changed_format(Source.FLASHSCORE, f"the lineup availability cannot be decided: {what}")


def classify_lineup_availability(reading: RawLineupEntries) -> LineupAvailability:
    """The availability of a read answer. Raises `SourceFormatError` when it cannot be decided."""
    if not reading.participants:
        raise _undecidable("the answer has no event participants")
    states = [participant_availability(p) for p in reading.participants]
    if len(set(states)) > 1:
        detail = ", ".join(f"position {i} is {state.value}" for i, state in enumerate(states))
        raise _undecidable(f"the participants disagree ({detail})")
    return states[0]
