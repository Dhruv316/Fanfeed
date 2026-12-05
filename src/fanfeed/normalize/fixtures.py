"""The fixtures normalizer (A08a part 1): parsed Flashscore fixtures in, fixtures ready to save out.

`normalize_fixtures` takes an A06b parse result of fixture records, the alias matcher (A08: the
class is `AliasMatcher`), the league key that was asked for with the map of league keys to internal
league ids, the match lookup (a protocol, see `lookup.py`) and the current time. It returns a
`NormalizedFixtures`: the fixtures ready to save, the HELD fixtures with their flags, every flag,
and counts. It writes nothing and fetches nothing.

PURE EXCEPT THE LOOKUP. Same input and same answers from the lookup give the same output. The
function never reads the clock: `now` must be timezone-aware and its ONLY use is the field
`normalized_at` of the result. The input parse result is never changed.

STEPS FOR EACH RECORD, in the order of the page:
1. Checks that need no lookup: `league_mismatch`, `unknown_team`, `same_team`,
   `status_score_mismatch`. The record keeps going through all of them, so a held fixture lists
   every reason. Any ERROR flag holds it. A held record is never looked up.
2. `duplicate_in_batch`, against the fixtures kept so far: the same natural key (internal league,
   home, away, kickoff) with another source id, or the same source match id. The first stays.
3. RESOLUTION ORDER for a record that is still kept (the lookup is asked only for these):
   a) a mapping exists for (source, match, source match id): that internal match is used. If the
      kickoff differs from the stored one the fixture is marked `kickoff_changed` and gets the
      warning of the same name (A08b uses it to change the kickoff);
   b) otherwise a match with the exact natural key exists: it is used, and a mapping must be
      added (`needs_mapping`);
   c) otherwise the fixture is new.
   Never by fuzzy criteria and never by a time window (cross-source linking is A18).
4. After all records: `suspect_pair` (same league, same ordered pair of teams, kickoffs at most 14
   days apart, different source ids). Both stay and both get the warning.

WHAT THE PARSER ALREADY CHECKS AND IS NOT REPEATED HERE: the same raw name or source team id for
home and away (a parse error), a kickoff more than 365 days from the fetch time (a parser
warning), a repeated source match id (dropped, with a parser warning), missing fields and unknown
statuses (errors). The parser's `skipped` and its number of warnings are carried in the counts.

NO INVENTED VALUES. A score is copied only if the record has one. There is no minute. A status is
the record's status.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from fanfeed.domain.enums import Source
from fanfeed.matching.alias_matcher import AliasMatcher, TeamMatch
from fanfeed.normalize.lookup import MatchLookup, MatchNaturalKey
from fanfeed.pipeline.fixture_model import FixtureToSave, HeldFixture, MatchResolution
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.validate.fixture_flags import (
    FixtureFlag,
    FlagCode,
    has_status_score_mismatch,
    is_suspect_pair_distance,
)


@dataclass(frozen=True, slots=True)
class NormalizeCounts:
    """Numbers for logs and tests. `received` = `to_save` + `held` always."""

    received: int
    to_save: int
    held: int
    mapped: int
    by_natural_key: int
    new: int
    kickoff_changed: int
    warning_flags: int
    parser_skipped: int
    parser_warnings: int


@dataclass(frozen=True, slots=True)
class NormalizedFixtures:
    """The result of `normalize_fixtures`. `normalized_at` is the `now` that was given."""

    source: Source
    league_key: str
    league_id: str
    fetched_at: datetime
    body_sha256: str
    normalized_at: datetime
    to_save: tuple[FixtureToSave, ...]
    held: tuple[HeldFixture, ...]
    flags: tuple[FixtureFlag, ...]
    counts: NormalizeCounts


@dataclass(frozen=True, slots=True)
class _Kept:
    """A record that passed the checks without a lookup: its position, the record and its key."""

    index: int
    record: FixtureRecord
    key: MatchNaturalKey


def _check_aware(now: datetime) -> None:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")


def _record_flags(
    record: FixtureRecord, league_key: str, matcher: AliasMatcher
) -> tuple[list[FixtureFlag], tuple[str, str] | None]:
    """The flags of the checks that need no lookup, and the team ids if both teams matched."""
    flags: list[FixtureFlag] = []
    match_id = record.match_id
    if record.league_name != league_key:
        flags.append(FixtureFlag(FlagCode.LEAGUE_MISMATCH, match_id))
    home = matcher.match(record.source, record.home_team_name)
    away = matcher.match(record.source, record.away_team_name)
    team_ids: tuple[str, str] | None = None
    if isinstance(home, TeamMatch) and isinstance(away, TeamMatch):
        team_ids = (home.team_id, away.team_id)
        if home.team_id == away.team_id:
            flags.append(FixtureFlag(FlagCode.SAME_TEAM, match_id))
    else:
        flags.append(FixtureFlag(FlagCode.UNKNOWN_TEAM, match_id))
    if has_status_score_mismatch(record.status, record.home_score, record.away_score):
        flags.append(FixtureFlag(FlagCode.STATUS_SCORE_MISMATCH, match_id))
    return flags, team_ids


def _holds(flags: list[FixtureFlag]) -> bool:
    return any(flag.holds for flag in flags)


async def _resolve(
    record: FixtureRecord, key: MatchNaturalKey, lookup: MatchLookup
) -> tuple[MatchResolution, str | None, datetime | None]:
    """Resolution order a), b), c). Returns the resolution, the match id and the stored kickoff."""
    mapped = await lookup.find_mapped_match(record.source, record.match_id)
    if mapped is not None:
        return MatchResolution.MAPPED, mapped.match_id, mapped.kickoff
    existing = await lookup.find_match_by_natural_key(key)
    if existing is not None:
        return MatchResolution.NATURAL_KEY, existing, None
    return MatchResolution.NEW, None, None


def _suspect_indexes(kept: list[_Kept]) -> set[int]:
    """The `index` of every kept record that has a suspect partner (same league, same ordered pair,
    kickoffs at most 14 days apart). Duplicates are gone by now, so every partner has another id.
    """
    groups: dict[tuple[str, str, str], list[_Kept]] = {}
    for item in kept:
        pair = (item.key.league_id, item.key.home_team_id, item.key.away_team_id)
        groups.setdefault(pair, []).append(item)
    found: set[int] = set()
    for group in groups.values():
        for position, first in enumerate(group):
            for second in group[position + 1 :]:
                if is_suspect_pair_distance(first.key.kickoff, second.key.kickoff):
                    found.add(first.index)
                    found.add(second.index)
    return found


async def normalize_fixtures(
    result: ParseResult[FixtureRecord],
    *,
    league_key: str,
    league_ids: Mapping[str, str],
    matcher: AliasMatcher,
    lookup: MatchLookup,
    now: datetime,
) -> NormalizedFixtures:
    """Normalize one league's fixtures. See the module text for the steps and their order.

    Raises `ValueError` for a wiring mistake: a naive `now`, or a `league_key` without an entry in
    `league_ids`. Errors of the lookup pass through unchanged.
    """
    _check_aware(now)
    if league_key not in league_ids:
        raise ValueError(f"no internal league id was given for the league key {league_key!r}")
    league_id = league_ids[league_key]

    flags_by_index: list[list[FixtureFlag]] = []
    held_records: dict[int, HeldFixture] = {}
    kept: list[_Kept] = []
    seen_keys: set[MatchNaturalKey] = set()
    seen_source_ids: set[str] = set()
    for index, record in enumerate(result.records):
        flags, team_ids = _record_flags(record, league_key, matcher)
        flags_by_index.append(flags)
        if team_ids is not None and not _holds(flags):
            key = MatchNaturalKey(league_id, team_ids[0], team_ids[1], record.kickoff)
            if key in seen_keys or record.match_id in seen_source_ids:
                flags.append(FixtureFlag(FlagCode.DUPLICATE_IN_BATCH, record.match_id))
            else:
                seen_keys.add(key)
                seen_source_ids.add(record.match_id)
                kept.append(_Kept(index, record, key))
        if _holds(flags):
            held_records[index] = HeldFixture(record, tuple(flags))

    suspects = _suspect_indexes(kept)
    to_save: list[FixtureToSave] = []
    for item in kept:
        record = item.record
        resolution, match_id, stored_kickoff = await _resolve(record, item.key, lookup)
        changed = stored_kickoff is not None and stored_kickoff != record.kickoff
        if changed:
            flags_by_index[item.index].append(
                FixtureFlag(FlagCode.KICKOFF_CHANGED, record.match_id)
            )
        if item.index in suspects:
            flags_by_index[item.index].append(FixtureFlag(FlagCode.SUSPECT_PAIR, record.match_id))
        to_save.append(
            FixtureToSave(
                source=record.source,
                source_match_id=record.match_id,
                league_id=league_id,
                home_team_id=item.key.home_team_id,
                away_team_id=item.key.away_team_id,
                kickoff=record.kickoff,
                status=record.status,
                fetched_at=record.fetched_at,
                resolution=resolution,
                match_id=match_id,
                kickoff_changed=changed,
                stored_kickoff=stored_kickoff,
                home_score=record.home_score,
                away_score=record.away_score,
            )
        )

    all_flags = tuple(flag for per_record in flags_by_index for flag in per_record)
    held = tuple(held_records[index] for index in sorted(held_records))
    counts = NormalizeCounts(
        received=len(result.records),
        to_save=len(to_save),
        held=len(held),
        mapped=sum(1 for f in to_save if f.resolution is MatchResolution.MAPPED),
        by_natural_key=sum(1 for f in to_save if f.resolution is MatchResolution.NATURAL_KEY),
        new=sum(1 for f in to_save if f.resolution is MatchResolution.NEW),
        kickoff_changed=sum(1 for f in to_save if f.kickoff_changed),
        warning_flags=sum(1 for flag in all_flags if not flag.holds),
        parser_skipped=result.skipped,
        parser_warnings=len(result.warnings),
    )
    return NormalizedFixtures(
        source=result.source,
        league_key=league_key,
        league_id=league_id,
        fetched_at=result.fetched_at,
        body_sha256=result.body_sha256,
        normalized_at=now.astimezone(UTC),
        to_save=tuple(to_save),
        held=held,
        flags=all_flags,
        counts=counts,
    )
