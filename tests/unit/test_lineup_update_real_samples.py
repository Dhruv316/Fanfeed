"""The rules on the real saved lineups (read only)."""

import hashlib
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import pytest

from fanfeed.domain.enums import LineupRole, Source
from fanfeed.sources.flashscore.lineups_parser import parse_lineups
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import LineupEntryRecord
from fanfeed.sources.scores365.lineups_parser import parse_scores365_lineups
from fanfeed.validate.lineup_update_flags import LineupFlagCode
from fanfeed.validate.lineup_update_types import LineupAction
from tests.unit.lineup_update_helpers import Run
from tests.unit.test_lineup_identity import response

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
OFFICIAL = ("lineups_not_started_20261220-153544.json", "Arsenal", "Manchester Utd")
FINISHED = ("lineups_finished_20261207-105333.json", "Atl. Madrid", "Betis")
PREDICTED = ("lineups_lineup_unpublished_20261219-151852.json", "Liverpool", "Tottenham")
SCORES = ("match_detail_finished_20261211-103835.json", "match_detail_live_20261129-164915.json")
PATHS = [FIXTURES / "flashscore" / s[0] for s in (OFFICIAL, FINISHED, PREDICTED)] + [
    FIXTURES / "scores365" / name for name in SCORES
]


def digests() -> list[str]:
    return [hashlib.sha256(p.read_bytes()).hexdigest() for p in PATHS if p.is_file()]


@pytest.fixture(scope="module", autouse=True)
def samples_stay_unchanged() -> Iterator[None]:
    before = digests()
    yield
    assert digests() == before


def need(path: Path) -> Path:
    if not path.is_file():
        pytest.skip(f"real sample {path.name} is absent")
    return path


def flashscore(sample: tuple[str, str, str]) -> ParseResult[LineupEntryRecord]:
    name, home, away = sample
    raw = response(Source.FLASHSCORE, need(FIXTURES / "flashscore" / name))
    return parse_lineups(raw, match_id="x", home_team_name=home, away_team_name=away)


def scores365(name: str) -> ParseResult[LineupEntryRecord]:
    return parse_scores365_lineups(response(Source.SCORES365, need(FIXTURES / "scores365" / name)))


def run_for(result: ParseResult[LineupEntryRecord], home: str = "", away: str = "") -> Run:
    names = list(dict.fromkeys(r.team_name for r in result.records))
    run = Run()
    run.context = run.context.__class__(
        "m1",
        run.context.status,
        run.context.kickoff_utc,
        "home",
        "away",
        home or names[0],
        away or names[1],
    )
    return run


def feed(run: Run, result: ParseResult[LineupEntryRecord]):  # type: ignore[no-untyped-def]
    return run.poll(result.records, result.availability)


@pytest.mark.parametrize("sample", [OFFICIAL, FINISHED])
def test_a_real_flashscore_lineup_inserts_once(sample: tuple[str, str, str]) -> None:
    parsed = flashscore(sample)
    run = run_for(parsed, sample[1], sample[2])
    first = feed(run, parsed)
    assert [d.action for d in first.decisions] == [LineupAction.INSERT] * len(parsed.records)
    entries = [d.entry for d in first.decisions if d.entry]
    assert [e.player_name for e in entries] == [r.player_name for r in parsed.records]
    starters = Counter(e.team_id for e in entries if e.role is LineupRole.STARTER)
    assert starters == {"home": 11, "away": 11}
    bench = Counter(r.team_name for r in parsed.records if r.role is LineupRole.BENCH)
    assert Counter(e.team_id for e in entries if e.role is LineupRole.BENCH) == {
        "home": bench[sample[1]],
        "away": bench[sample[2]],
    }
    again = feed(run, parsed)
    assert {d.action for d in again.decisions} == {LineupAction.NO_CHANGE}
    assert not again.flags


def test_the_real_predicted_lineup_writes_nothing() -> None:
    predicted = flashscore(PREDICTED)
    empty = run_for(predicted, PREDICTED[1], PREDICTED[2])
    result = feed(empty, predicted)
    assert result.decisions == () and empty.stored == []
    assert result.flags == (LineupFlagCode.NOT_OFFICIAL,)
    official = flashscore(OFFICIAL)
    full = run_for(official, OFFICIAL[1], OFFICIAL[2])
    feed(full, official)
    before = list(full.stored)
    result = feed(full, predicted)
    assert {d.action for d in result.decisions} == {LineupAction.NO_CHANGE}
    assert full.stored == before


@pytest.mark.parametrize("name", SCORES)
def test_a_real_365scores_lineup_goes_through_the_same_rules(name: str) -> None:
    parsed = scores365(name)
    assert parsed.availability is None
    run = run_for(parsed)
    assert feed(run, parsed).counts.inserted == len(parsed.records) > 0
    assert feed(run, parsed).counts.unchanged == len(parsed.records)
    none = run.poll([], None)
    assert LineupFlagCode.NOT_OFFICIAL in none.flags and none.counts.removed == 0


def test_two_sources_give_independent_decisions() -> None:
    one, two = flashscore(OFFICIAL), scores365(SCORES[0])
    first = run_for(one, OFFICIAL[1], OFFICIAL[2])
    feed(first, one)
    second = run_for(two)
    second.stored = list(first.stored)
    result = feed(second, two)
    assert result.counts.inserted == len(two.records)
    assert result.counts.ignored == len(one.records)
    assert [e for e in second.stored if e.source is Source.FLASHSCORE] == first.stored
