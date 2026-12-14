"""Flashscore raw day feed reader (A10 step 3): the day feed, read as raw match entries.

A pure function from the A06b `RawResponse` to every match of the feed. No I/O, no network, no
clock, no logging. Nothing is mapped, converted, trimmed or judged here: every value is the text
exactly as the sample has it (a number is still text such as "4"). No status mapping, no time
conversion, no minute derivation, no score conversion: those are A10a.

WHAT THE SAMPLE LOOKS LIKE (observed in samples: the two day feeds, 2026-12-13, see
docs/BUILD_LOG.md, "Flashscore day feed: where the fields sit"). The whole body is the text:

    SA÷1¬~ZA÷ENGLAND: EPL¬ZEE÷..¬ZE÷SY30SsKF¬ZC÷CfoA8Dmm¬...¬~AA÷Op5wFtYI¬AD÷..¬...¬~AA÷..¬~
    ZA÷...next tournament...¬~AA÷...¬~...~QA÷1¬QB÷..¬QC÷..|¬...¬~~A1÷<hash>¬~

Records are separated by `~`, fields by `¬`, a field is `KEY÷value` (see `text_feed`). Per
tournament one header record `ZA÷...` is followed by the match records `AA÷...` of that
tournament; then one `QA` record, and a closing `A1` record. The first record is `SA÷1`.

WHAT THE READER DOES
- A record starting `ZA÷` opens a tournament section. A record starting `AA÷` is a match entry,
  and belongs to the latest section before it. Any other non-empty record (observed: `SA`, `QA`,
  `A1`) is a skipped non-match marker and is only counted. Empty records are nothing.
- A match entry keeps the values of the keys listed in `RawDayFeedMatch`, as text. A key that
  is missing stays None (never an empty text, never a guess). If a key repeats in one record the
  first one is kept, except `AS` and `AZ`, which DO repeat in the samples and keep every value.
- A section keeps its own raw values (`RawDayFeedTournament`). Matches of one section share the
  one section object (no copy). A section with no match is kept in `tournaments`.
- `position` is the index among the match entries, in source order (0, 1, 2...).
- It returns ALL matches: choosing our leagues is the caller's job (`select_matches_for_league`).

WHEN IT RAISES
`SourceFormatError` (through `changed_format`, never the body or a piece of it) only when the
overall structure is not recognised: the body is not UTF-8 text, or it holds no tournament
section and no match record at all. A feed with sections and zero matches gives an empty result.
Detailed handling of single broken entries, truncation and partial results is A10b, not here.
A match record without its `AA` is impossible by construction (it is what makes it a match).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from fanfeed.sources.fetch.models import RawResponse
from fanfeed.sources.flashscore.config import FlashscoreLeague
from fanfeed.sources.flashscore.fixtures_reader import KEY_VALUE_SEPARATOR
from fanfeed.sources.flashscore.text_feed import decode_feed_text, field_pairs, iter_records
from fanfeed.sources.parsing import changed_format

# Observed in samples: the first key of a match record and of a tournament header record.
MATCH_FIRST_FIELD: Final = "AA" + KEY_VALUE_SEPARATOR
TOURNAMENT_FIRST_FIELD: Final = "ZA" + KEY_VALUE_SEPARATOR
# Observed in samples: these two keys repeat inside one match record (once per team group), with
# values like "0", "1" or "2". The meaning (a winner flag?) is UNVERIFIED, so all values are kept.
_REPEATING_KEYS: Final = ("AS", "AZ")


@dataclass(frozen=True, slots=True)
class RawDayFeedTournament:
    """One tournament section: its header record `ZA÷...`. Every value is text as in the sample.

    All keys sit in the header record, as the field `KEY÷value`. All "observed in samples"
    (present in all 252 headers of both feeds). None means the key was not in the record.
    """

    # Index among the sections, in source order.
    position: int
    # ZA: section name such as "ENGLAND: EPL". Never matched on: ids below are used instead.
    za: str
    # ZEE: an id of the section (meaning UNVERIFIED).
    zee: str | None
    # ZE: tournament id. Equals the A07 `tournament_id` for our two leagues.
    ze: str | None
    # ZC: stage id. Equals the A07 `stage_id` for our two leagues.
    zc: str | None
    # ZY: country text such as "England".
    zy: str | None
    # ZL: the path of the league page such as "/football/england/epl/".
    zl: str | None


@dataclass(frozen=True, slots=True)
class RawDayFeedMatch:
    """One match record `AA÷...`. Every value is text exactly as in the sample.

    Each name is the sample's own key in lower case. Where it sits: in the match record, as the
    field `KEY÷value` (so `ad` is the field `AD÷...`). The order of the fields inside a record
    is NOT fixed in the samples (for example `AF` can come before `AE`). Meanings come from the
    step 1 study; the home and away reading of `AE` and `AF` is a SUPPORTED reading, not proven.
    None means the key was not in the record.
    """

    # Index among the match entries of the feed, in source order.
    position: int
    # The section this match sits in (None only if a match came before any `ZA` section).
    tournament: RawDayFeedTournament | None
    # AA: match id (8 characters in the samples). Always the first field of the record.
    aa: str
    # AE: home team name. AF: away team name.
    ae: str | None
    af: str | None
    # AD: kickoff, 10 digits (a Unix timestamp in seconds: UNVERIFIED here, not converted).
    # ADE: equal to AD in all entries of the samples.
    ad: str | None
    ade: str | None
    # AB: status class (1, 2 or 3 in the samples). CR: equal to AB. AC: detailed status code.
    # What each value means is the step 1 study; nothing is mapped here.
    ab: str | None
    ac: str | None
    cr: str | None
    # AI: present as "y" exactly when AB is "2" in the samples.
    ai: str | None
    # AO: start of the current stage (a Unix timestamp in seconds, kept as text). With AD it is
    # what the step 1 study found for the minute; present in most entries, absent in many.
    ao: str | None
    # AM: free text (postponement, neutral venue, first leg).
    am: str | None
    # AG: home score, AH: away score (current or final). Absent when not started or postponed.
    ag: str | None
    ah: str | None
    # AT, AU: equal to AG, AH except in some extra time or penalty entries (UNVERIFIED).
    at: str | None
    au: str | None
    # BC, BD: second half goals of home and away (step 1 study).
    bc: str | None
    bd: str | None
    # AS, AZ: every value in source order. They repeat inside a record (observed: once per team
    # group, one or two values). Which team group a value belongs to is UNVERIFIED.
    as_values: tuple[str, ...]
    az_values: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RawDayFeed:
    """What the reader returns."""

    # Every match of the feed, in source order.
    matches: tuple[RawDayFeedMatch, ...]
    # Every tournament section, in source order (also those without a match).
    tournaments: tuple[RawDayFeedTournament, ...]
    # Non-empty records that are neither a section nor a match (observed: `SA`, `QA`, `A1`).
    skipped_markers: int


def _tournament(position: int, record: str) -> RawDayFeedTournament:
    values: dict[str, str] = {}
    for key, value in field_pairs(record):
        values.setdefault(key, value)
    return RawDayFeedTournament(
        position=position,
        za=values["ZA"],
        zee=values.get("ZEE"),
        ze=values.get("ZE"),
        zc=values.get("ZC"),
        zy=values.get("ZY"),
        zl=values.get("ZL"),
    )


def _match(position: int, tournament: RawDayFeedTournament | None, record: str) -> RawDayFeedMatch:
    values: dict[str, str] = {}
    repeated: dict[str, list[str]] = {key: [] for key in _REPEATING_KEYS}
    for key, value in field_pairs(record):
        values.setdefault(key, value)
        if key in repeated:
            repeated[key].append(value)
    return RawDayFeedMatch(
        position=position,
        tournament=tournament,
        aa=values["AA"],
        ae=values.get("AE"),
        af=values.get("AF"),
        ad=values.get("AD"),
        ade=values.get("ADE"),
        ab=values.get("AB"),
        ac=values.get("AC"),
        cr=values.get("CR"),
        ai=values.get("AI"),
        ao=values.get("AO"),
        am=values.get("AM"),
        ag=values.get("AG"),
        ah=values.get("AH"),
        at=values.get("AT"),
        au=values.get("AU"),
        bc=values.get("BC"),
        bd=values.get("BD"),
        as_values=tuple(repeated["AS"]),
        az_values=tuple(repeated["AZ"]),
    )


def read_raw_day_feed(raw: RawResponse) -> RawDayFeed:
    """Read the raw matches of a Flashscore day feed. Pure: see the module text.

    Raises `SourceFormatError` only when the overall structure is not recognised.
    """
    text = decode_feed_text(raw.source, raw.body, "the day feed")
    matches: list[RawDayFeedMatch] = []
    tournaments: list[RawDayFeedTournament] = []
    skipped = 0
    current: RawDayFeedTournament | None = None
    for record in iter_records(text):
        if record.startswith(MATCH_FIRST_FIELD):
            matches.append(_match(len(matches), current, record))
        elif record.startswith(TOURNAMENT_FIRST_FIELD):
            current = _tournament(len(tournaments), record)
            tournaments.append(current)
        else:
            skipped += 1
    if not matches and not tournaments:
        raise changed_format(raw.source, "the day feed holds no tournament section or match")
    return RawDayFeed(
        matches=tuple(matches), tournaments=tuple(tournaments), skipped_markers=skipped
    )


def select_matches_for_league(
    matches: Iterable[RawDayFeedMatch], league: FlashscoreLeague
) -> tuple[RawDayFeedMatch, ...]:
    """The matches whose section is the given league, in source order. Pure; maps nothing else.

    A section belongs to the league when its `ZE` equals the league's `tournament_id` AND its
    `ZC` equals the league's `stage_id` (the A07 identifiers; never the section name).
    """
    return tuple(
        match
        for match in matches
        if match.tournament is not None
        and match.tournament.ze == league.tournament_id
        and match.tournament.zc == league.stage_id
    )
