"""The fixtures normalizer on MADE UP data (A08a part 1). Offline, no database, no clock.

Every value here is invented and proves nothing about the real site. The REAL samples are used in
`test_normalize_fixtures_real_samples.py`. The lookup is the in-memory fake of `tests/fakes`.
"""

import copy
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.normalize.fixtures import NormalizedFixtures, normalize_fixtures
from fanfeed.normalize.lookup import MappedMatch, MatchLookup, MatchNaturalKey
from fanfeed.pipeline.fixture_model import MatchResolution
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.validate.fixture_flags import FLAG_RULES, FlagCode, FlagSeverity
from tests.fakes.made_up_fixtures import (
    ALPHA,
    ALPHA_ID,
    ALPHA_SHORT,
    BETA,
    BETA_ID,
    GAMMA,
    KICKOFF,
    LATER,
    LEAGUE_ID,
    LEAGUE_IDS,
    LEAGUE_KEY,
    NOW,
    OTHER_LEAGUE_KEY,
    UNKNOWN,
    made_up_matcher,
    made_up_record,
    made_up_result,
)
from tests.fakes.match_lookup import InMemoryMatchLookup

OLD_KICKOFF = KICKOFF - timedelta(days=2)


async def _run(
    result: ParseResult[FixtureRecord],
    lookup: MatchLookup | None = None,
    now: datetime = NOW,
    league_key: str = LEAGUE_KEY,
) -> NormalizedFixtures:
    return await normalize_fixtures(
        result,
        league_key=league_key,
        league_ids=LEAGUE_IDS,
        matcher=made_up_matcher(),
        lookup=lookup if lookup is not None else InMemoryMatchLookup(),
        now=now,
    )


def _key(home_id: str, away_id: str, kickoff: datetime = KICKOFF) -> MatchNaturalKey:
    return MatchNaturalKey(LEAGUE_ID, home_id, away_id, kickoff)


def _codes(result: NormalizedFixtures) -> list[FlagCode]:
    return [flag.code for flag in result.flags]


# ---- resolution order (MADE UP) -------------------------------------------------------------


async def test_made_up_a_mapping_and_a_changed_kickoff_keep_the_match_and_flag_it() -> None:
    lookup = InMemoryMatchLookup()
    lookup.add_mapping(Source.FLASHSCORE, "m1", "match-1", OLD_KICKOFF)
    out = await _run(made_up_result(made_up_record("m1", ALPHA, BETA)), lookup)
    (fixture,) = out.to_save
    assert fixture.resolution is MatchResolution.MAPPED
    assert fixture.match_id == "match-1"
    assert fixture.kickoff_changed is True
    assert fixture.stored_kickoff == OLD_KICKOFF
    assert fixture.kickoff == KICKOFF
    assert fixture.needs_mapping is False
    assert _codes(out) == [FlagCode.KICKOFF_CHANGED]
    assert out.flags[0].severity is FlagSeverity.WARNING
    assert out.counts.kickoff_changed == 1
    assert out.counts.mapped == 1
    assert out.held == ()


async def test_made_up_a_mapping_and_the_same_kickoff_gives_no_flag() -> None:
    lookup = InMemoryMatchLookup()
    lookup.add_mapping(Source.FLASHSCORE, "m1", "match-1", KICKOFF)
    out = await _run(made_up_result(made_up_record("m1", ALPHA, BETA)), lookup)
    (fixture,) = out.to_save
    assert fixture.resolution is MatchResolution.MAPPED
    assert fixture.match_id == "match-1"
    assert fixture.kickoff_changed is False
    assert out.flags == ()
    assert out.counts.kickoff_changed == 0


async def test_made_up_no_mapping_but_the_natural_key_exists_reuses_the_match() -> None:
    lookup = InMemoryMatchLookup()
    lookup.add_match(_key(ALPHA_ID, BETA_ID), "match-9")
    out = await _run(made_up_result(made_up_record("m1", ALPHA, BETA)), lookup)
    (fixture,) = out.to_save
    assert fixture.resolution is MatchResolution.NATURAL_KEY
    assert fixture.match_id == "match-9"
    assert fixture.needs_mapping is True
    assert fixture.kickoff_changed is False
    assert out.flags == ()
    assert out.counts.by_natural_key == 1


async def test_made_up_neither_a_mapping_nor_a_match_makes_a_new_fixture() -> None:
    out = await _run(made_up_result(made_up_record("m1", ALPHA, BETA)))
    (fixture,) = out.to_save
    assert fixture.resolution is MatchResolution.NEW
    assert fixture.match_id is None
    assert fixture.needs_mapping is True
    assert out.flags == ()
    assert out.counts.new == 1


async def test_made_up_a_mapping_wins_over_a_natural_key_match() -> None:
    lookup = InMemoryMatchLookup()
    lookup.add_mapping(Source.FLASHSCORE, "m1", "match-from-mapping", KICKOFF)
    lookup.add_match(_key(ALPHA_ID, BETA_ID), "match-from-key")
    out = await _run(made_up_result(made_up_record("m1", ALPHA, BETA)), lookup)
    assert out.to_save[0].match_id == "match-from-mapping"
    # The natural key is not even asked when a mapping answered.
    assert lookup.natural_key_questions == []


async def test_made_up_the_natural_key_is_exact_there_is_no_time_window() -> None:
    lookup = InMemoryMatchLookup()
    lookup.add_match(_key(ALPHA_ID, BETA_ID, KICKOFF + timedelta(minutes=1)), "match-near")
    lookup.add_match(_key(BETA_ID, ALPHA_ID), "match-reversed")
    out = await _run(made_up_result(made_up_record("m1", ALPHA, BETA)), lookup)
    assert out.to_save[0].resolution is MatchResolution.NEW
    assert out.to_save[0].match_id is None


async def test_made_up_the_lookup_gets_the_internal_ids_and_the_source_id() -> None:
    lookup = InMemoryMatchLookup()
    await _run(made_up_result(made_up_record("m1", ALPHA_SHORT, BETA)), lookup)
    assert lookup.mapping_questions == [(Source.FLASHSCORE, "m1")]
    assert lookup.natural_key_questions == [_key(ALPHA_ID, BETA_ID)]


async def test_made_up_a_fixture_keeps_its_status_ids_and_no_invented_values() -> None:
    out = await _run(made_up_result(made_up_record("m1", ALPHA, BETA)))
    (fixture,) = out.to_save
    assert fixture.source is Source.FLASHSCORE
    assert fixture.source_match_id == "m1"
    assert fixture.league_id == LEAGUE_ID
    assert fixture.home_team_id == ALPHA_ID
    assert fixture.away_team_id == BETA_ID
    assert fixture.status is MatchStatus.NOT_STARTED
    assert fixture.home_score is None
    assert fixture.away_score is None
    assert not hasattr(fixture, "minute")


async def test_made_up_a_score_is_copied_only_when_the_record_has_one() -> None:
    finished = made_up_record(
        "m1", ALPHA, BETA, status=MatchStatus.FINISHED, home_score=2, away_score=0
    )
    out = await _run(made_up_result(finished))
    assert (out.to_save[0].home_score, out.to_save[0].away_score) == (2, 0)
    assert out.flags == ()


# ---- each flag (MADE UP) --------------------------------------------------------------------


async def test_made_up_an_unknown_home_team_is_held() -> None:
    lookup = InMemoryMatchLookup()
    record = made_up_record("m1", UNKNOWN, BETA)
    out = await _run(made_up_result(record), lookup)
    assert out.to_save == ()
    (held,) = out.held
    assert held.source_match_id == "m1"
    assert held.raw_team_names == (UNKNOWN, BETA)
    assert [flag.code for flag in held.flags] == [FlagCode.UNKNOWN_TEAM]
    assert _codes(out) == [FlagCode.UNKNOWN_TEAM]
    assert lookup.mapping_questions == []
    assert lookup.natural_key_questions == []


async def test_made_up_an_unknown_away_team_is_held() -> None:
    out = await _run(made_up_result(made_up_record("m1", ALPHA, UNKNOWN)))
    assert out.to_save == ()
    assert out.held[0].raw_team_names == (ALPHA, UNKNOWN)
    assert _codes(out) == [FlagCode.UNKNOWN_TEAM]


async def test_made_up_two_spellings_of_one_team_are_held_as_same_team() -> None:
    out = await _run(made_up_result(made_up_record("m1", ALPHA, ALPHA_SHORT)))
    assert out.to_save == ()
    assert _codes(out) == [FlagCode.SAME_TEAM]
    assert out.held[0].flags[0].holds is True


async def test_made_up_a_league_mismatch_is_held() -> None:
    record = made_up_record("m1", ALPHA, BETA, league=OTHER_LEAGUE_KEY)
    out = await _run(made_up_result(record))
    assert out.to_save == ()
    assert _codes(out) == [FlagCode.LEAGUE_MISMATCH]


async def test_made_up_a_held_fixture_lists_every_reason() -> None:
    record = made_up_record("m1", UNKNOWN, BETA, league=OTHER_LEAGUE_KEY)
    out = await _run(made_up_result(record))
    assert _codes(out) == [FlagCode.LEAGUE_MISMATCH, FlagCode.UNKNOWN_TEAM]
    assert [flag.code for flag in out.held[0].flags] == _codes(out)


async def test_made_up_a_duplicate_in_the_batch_keeps_the_first_and_holds_the_later() -> None:
    first = made_up_record("first", ALPHA, BETA)
    later = made_up_record("later", ALPHA_SHORT, BETA)
    lookup = InMemoryMatchLookup()
    out = await _run(made_up_result(first, later), lookup)
    assert [fixture.source_match_id for fixture in out.to_save] == ["first"]
    assert [held.source_match_id for held in out.held] == ["later"]
    assert _codes(out) == [FlagCode.DUPLICATE_IN_BATCH]
    assert out.flags[0].source_match_id == "later"
    # The held duplicate is never looked up.
    assert lookup.mapping_questions == [(Source.FLASHSCORE, "first")]


async def test_made_up_the_same_source_id_twice_holds_the_later_one() -> None:
    first = made_up_record("same", ALPHA, BETA)
    later = made_up_record("same", ALPHA, GAMMA)
    out = await _run(made_up_result(first, later))
    assert [fixture.away_team_id for fixture in out.to_save] == [BETA_ID]
    assert _codes(out) == [FlagCode.DUPLICATE_IN_BATCH]


async def test_made_up_a_record_held_for_another_reason_does_not_start_a_duplicate() -> None:
    held_first = made_up_record("a", UNKNOWN, BETA)
    kept = made_up_record("b", ALPHA, BETA)
    out = await _run(made_up_result(held_first, kept))
    assert [fixture.source_match_id for fixture in out.to_save] == ["b"]
    assert _codes(out) == [FlagCode.UNKNOWN_TEAM]


async def test_made_up_the_same_pair_twice_within_fourteen_days_is_a_warning_for_both() -> None:
    first = made_up_record("a", ALPHA, BETA, KICKOFF)
    second = made_up_record("b", ALPHA, BETA, KICKOFF + timedelta(days=3))
    out = await _run(made_up_result(first, second))
    assert [fixture.source_match_id for fixture in out.to_save] == ["a", "b"]
    assert out.held == ()
    assert [(flag.code, flag.source_match_id) for flag in out.flags] == [
        (FlagCode.SUSPECT_PAIR, "a"),
        (FlagCode.SUSPECT_PAIR, "b"),
    ]
    assert all(flag.severity is FlagSeverity.WARNING for flag in out.flags)
    assert out.counts.warning_flags == 2


async def test_made_up_suspect_pair_boundary_exactly_fourteen_days_is_flagged() -> None:
    first = made_up_record("a", ALPHA, BETA, KICKOFF)
    second = made_up_record("b", ALPHA, BETA, KICKOFF + timedelta(days=14))
    out = await _run(made_up_result(first, second))
    assert _codes(out) == [FlagCode.SUSPECT_PAIR, FlagCode.SUSPECT_PAIR]
    assert len(out.to_save) == 2


async def test_made_up_suspect_pair_boundary_just_over_fourteen_days_is_not_flagged() -> None:
    first = made_up_record("a", ALPHA, BETA, KICKOFF)
    second = made_up_record("b", ALPHA, BETA, KICKOFF + timedelta(days=14, seconds=1))
    out = await _run(made_up_result(first, second))
    assert out.flags == ()
    assert len(out.to_save) == 2


async def test_made_up_the_reversed_pair_is_not_a_suspect_pair() -> None:
    first = made_up_record("a", ALPHA, BETA, KICKOFF)
    second = made_up_record("b", BETA, ALPHA, KICKOFF + timedelta(days=3))
    out = await _run(made_up_result(first, second))
    assert out.flags == ()


async def test_made_up_a_suspect_pair_is_flagged_once_per_fixture_even_with_two_partners() -> None:
    records = [
        made_up_record("a", ALPHA, BETA, KICKOFF),
        made_up_record("b", ALPHA, BETA, KICKOFF + timedelta(days=5)),
        made_up_record("c", ALPHA, BETA, KICKOFF + timedelta(days=9)),
    ]
    out = await _run(made_up_result(*records))
    assert [flag.source_match_id for flag in out.flags] == ["a", "b", "c"]
    assert len(out.to_save) == 3


async def test_made_up_a_not_started_fixture_with_a_score_is_held() -> None:
    record = made_up_record("m1", ALPHA, BETA, home_score=1, away_score=0)
    out = await _run(made_up_result(record))
    assert out.to_save == ()
    assert _codes(out) == [FlagCode.STATUS_SCORE_MISMATCH]


async def test_made_up_a_finished_fixture_without_a_score_is_held() -> None:
    record = made_up_record("m1", ALPHA, BETA, status=MatchStatus.FINISHED)
    out = await _run(made_up_result(record))
    assert out.to_save == ()
    assert _codes(out) == [FlagCode.STATUS_SCORE_MISMATCH]


async def test_made_up_a_held_item_never_appears_in_the_to_save_list() -> None:
    records = [
        made_up_record("ok-1", ALPHA, BETA),
        made_up_record("bad-team", UNKNOWN, BETA),
        made_up_record("bad-same", ALPHA, ALPHA_SHORT),
        made_up_record("bad-league", ALPHA, GAMMA, league=OTHER_LEAGUE_KEY),
        made_up_record("ok-2", BETA, GAMMA),
        made_up_record("bad-dup", BETA, GAMMA),
        made_up_record("bad-score", GAMMA, ALPHA, home_score=0, away_score=0),
    ]
    out = await _run(made_up_result(*records))
    saved = {fixture.source_match_id for fixture in out.to_save}
    held = {item.source_match_id for item in out.held}
    assert saved == {"ok-1", "ok-2"}
    assert held == {"bad-team", "bad-same", "bad-league", "bad-dup", "bad-score"}
    assert saved.isdisjoint(held)
    assert out.counts.received == 7
    assert out.counts.to_save == 2
    assert out.counts.held == 5
    assert out.counts.to_save + out.counts.held == out.counts.received
    # Held items keep the order of the page.
    assert [item.source_match_id for item in out.held] == [
        "bad-team",
        "bad-same",
        "bad-league",
        "bad-dup",
        "bad-score",
    ]


async def test_made_up_no_flag_message_holds_body_text() -> None:
    odd_name = "MADE UP Secret-Body-Text-777"
    records = [
        made_up_record("secret-id-555", odd_name, BETA),
        made_up_record("other-id-666", ALPHA, ALPHA_SHORT),
    ]
    out = await _run(made_up_result(*records))
    assert len(out.flags) == 2
    allowed = {rule.message for rule in FLAG_RULES.values()}
    for flag in out.flags:
        assert flag.message in allowed
        for text in ("Secret", "777", "555", "666"):
            assert text not in flag.message


# ---- the whole function (MADE UP) -----------------------------------------------------------


async def test_made_up_an_empty_parse_result_gives_an_empty_answer() -> None:
    out = await _run(made_up_result())
    assert out.to_save == ()
    assert out.held == ()
    assert out.flags == ()
    assert out.counts.received == 0
    assert out.counts.to_save == 0


async def test_made_up_the_parser_numbers_are_carried_in_the_counts() -> None:
    result = made_up_result(
        made_up_record("m1", ALPHA, BETA), skipped=2, warnings=("MADE UP warning",)
    )
    out = await _run(result)
    assert out.counts.parser_skipped == 2
    assert out.counts.parser_warnings == 1
    assert out.counts.received == 1


async def test_made_up_the_result_says_where_it_came_from() -> None:
    result = made_up_result(made_up_record("m1", ALPHA, BETA))
    out = await _run(result)
    assert out.source is Source.FLASHSCORE
    assert out.league_key == LEAGUE_KEY
    assert out.league_id == LEAGUE_ID
    assert out.fetched_at == result.fetched_at
    assert out.body_sha256 == result.body_sha256


async def test_made_up_running_twice_gives_the_same_result() -> None:
    lookup = InMemoryMatchLookup()
    lookup.add_mapping(Source.FLASHSCORE, "m1", "match-1", OLD_KICKOFF)
    result = made_up_result(
        made_up_record("m1", ALPHA, BETA),
        made_up_record("m2", UNKNOWN, BETA),
        made_up_record("m3", BETA, GAMMA),
    )
    assert await _run(result, lookup) == await _run(result, lookup)


async def test_made_up_the_input_is_not_changed() -> None:
    result = made_up_result(
        made_up_record("m1", ALPHA, BETA),
        made_up_record("m2", UNKNOWN, BETA),
    )
    before = copy.deepcopy(result)
    await _run(result)
    assert result == before
    assert result.records == before.records


async def test_made_up_the_clock_is_not_read_only_normalized_at_follows_now() -> None:
    lookup = InMemoryMatchLookup()
    lookup.add_mapping(Source.FLASHSCORE, "m1", "match-1", OLD_KICKOFF)
    result = made_up_result(
        made_up_record("m1", ALPHA, BETA),
        made_up_record("m2", UNKNOWN, BETA),
    )
    early = await _run(result, lookup, now=NOW)
    late = await _run(result, lookup, now=LATER)
    assert early.normalized_at == NOW
    assert late.normalized_at == LATER
    assert early != late
    # Documented: `now` is used for `normalized_at` and for nothing else.
    assert replace(late, normalized_at=NOW) == early


async def test_made_up_now_in_another_timezone_is_stored_in_utc() -> None:
    plus_five = timezone(timedelta(hours=5, minutes=30))
    out = await _run(made_up_result(), now=NOW.astimezone(plus_five))
    assert out.normalized_at == NOW
    assert out.normalized_at.utcoffset() == timedelta(0)


async def test_made_up_a_naive_now_is_refused() -> None:
    with pytest.raises(ValueError, match="now"):
        await _run(made_up_result(), now=datetime(2026, 12, 6, 10, 0))


async def test_made_up_a_league_key_without_a_league_id_is_refused() -> None:
    with pytest.raises(ValueError, match="league"):
        await _run(made_up_result(), league_key="made-up-unlisted-league")


class _BrokenLookup:
    async def find_mapped_match(self, source: Source, source_match_id: str) -> MappedMatch | None:
        raise RuntimeError("MADE UP lookup failure")

    async def find_match_by_natural_key(self, key: MatchNaturalKey) -> str | None:
        raise RuntimeError("MADE UP lookup failure")


async def test_made_up_a_lookup_error_is_not_hidden() -> None:
    with pytest.raises(RuntimeError, match="MADE UP lookup failure"):
        await _run(made_up_result(made_up_record("m1", ALPHA, BETA)), _BrokenLookup())


async def test_made_up_kickoffs_are_utc_aware_in_every_fixture() -> None:
    plus_two = timezone(timedelta(hours=2))
    record = made_up_record("m1", ALPHA, BETA, KICKOFF.astimezone(plus_two))
    out = await _run(made_up_result(record))
    assert out.to_save[0].kickoff == KICKOFF
    assert out.to_save[0].kickoff.utcoffset() == timedelta(0)
