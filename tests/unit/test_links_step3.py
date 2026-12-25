"""The link job, A18b step 3: error isolation, summary and log line. Offline, on fakes.

Every team, match, game and error text is MADE UP. The fakes are the ones of step 2.
"""

import asyncio
import json
from collections.abc import MutableMapping
from datetime import timedelta
from typing import Any

import pytest
from structlog.testing import capture_logs

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import (
    DatabaseTimeoutError,
    SourceBlockedError,
    SourceCoolDownError,
    SourceEmptyResultError,
    SourceError,
    SourceFormatError,
    SourceTimeoutError,
    SourceUnavailableError,
)
from fanfeed.pipeline.links_job import LinksRefresh
from fanfeed.scheduler.jobs import MAX_SUMMARY_ITEMS, JobOutcome
from tests.unit.test_links_handler import (
    LL,
    NOW,
    PL,
    SECRET,
    Repository,
    alias,
    game,
    handler,
    match,
    run,
    two_leagues,
)

TEXT = f"https://made-up.invalid/?token={SECRET} MADE UP Club 1"
FORBIDDEN = (SECRET, "made-up.invalid", "http", "Club", "MADE UP", "made-up-team", "g-", "g9")


def source_error(kind: type[SourceError]) -> SourceError:
    if kind is SourceCoolDownError:
        return SourceCoolDownError(Source.SCORES365, TEXT, NOW + timedelta(hours=1), 3600.0)
    return kind(Source.SCORES365, TEXT)


def assert_clean(value: object) -> None:
    text = json.dumps(value, default=str)
    for word in FORBIDDEN:
        assert word not in text, word


# ---- error isolation -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "code"),
    [
        (SourceTimeoutError, "timeout"),
        (SourceFormatError, "changed_format"),
        (SourceEmptyResultError, "empty"),
        (SourceUnavailableError, "other"),  # a source error without its own word
    ],
)
@pytest.mark.parametrize("failing", [PL, LL])
async def test_a_source_error_fails_only_its_league(
    kind: type[SourceError], code: str, failing: str
) -> None:
    other = LL if failing == PL else PL
    repository, games = two_leagues()
    games[failing] = source_error(kind)
    job, adapter = handler(repository, games)
    result = await run(job)
    assert [league for league, _ in adapter.calls] == [PL, LL]  # never retried in the run
    assert repository.writes == [[(f"g-{other}-0", f"m-{other}-0")]]
    assert result.summary[f"{failing}.errors_{code}"] == 1
    assert [key for key in result.summary if key.startswith(f"{failing}.")] == [
        f"{failing}.errors_{code}"
    ]
    assert result.summary[f"{other}.linked_new"] == 1
    assert result.outcome is JobOutcome.OK
    assert result.retry_after_seconds == 1800.0
    assert_clean([dict(result.summary), result.errors])


@pytest.mark.parametrize(
    ("kind", "code"), [(SourceBlockedError, "blocked"), (SourceCoolDownError, "cooldown")]
)
async def test_blocked_and_cool_down_stop_the_rest_of_the_run(
    kind: type[SourceError], code: str
) -> None:
    repository, games = two_leagues()
    games[PL] = source_error(kind)
    job, adapter = handler(repository, games)
    result = await run(job)
    assert [league for league, _ in adapter.calls] == [PL]
    assert repository.writes == []
    assert result.summary[f"{PL}.errors_{code}"] == 1
    assert result.summary[f"{LL}.skipped_error"] == 1
    assert result.outcome is JobOutcome.FAILED  # no league succeeded
    assert result.retry_after_seconds == 1800.0


async def test_blocked_on_the_last_league_skips_nothing_and_keeps_the_first() -> None:
    repository, games = two_leagues()
    games[LL] = source_error(SourceBlockedError)
    job, _ = handler(repository, games)
    result = await run(job)
    assert repository.links == {f"g-{PL}-0": f"m-{PL}-0"}
    assert not [key for key in result.summary if key.endswith("skipped_error")]
    assert result.outcome is JobOutcome.OK


async def test_two_failed_leagues_end_the_run_as_failed() -> None:
    repository, games = two_leagues()
    games[PL] = source_error(SourceTimeoutError)
    games[LL] = source_error(SourceFormatError)
    job, _ = handler(repository, games)
    result = await run(job)
    assert result.outcome is JobOutcome.FAILED
    assert repository.writes == []


async def test_an_unexpected_error_is_other_and_the_next_league_runs_without_a_hint() -> None:
    repository, games = two_leagues()
    games[PL] = KeyError(TEXT)
    job, _ = handler(repository, games)
    result = await run(job)
    assert result.summary[f"{PL}.errors_other"] == 1
    assert result.summary[f"{LL}.linked_new"] == 1
    assert result.retry_after_seconds is None
    assert_clean([dict(result.summary), result.errors])


async def test_cancellation_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    repository, games = two_leagues()
    job, adapter = handler(repository, games)

    async def cancelled(*args: object) -> Any:
        raise asyncio.CancelledError

    monkeypatch.setattr(adapter, "fetch_fixtures", cancelled)
    with pytest.raises(asyncio.CancelledError):
        await run(job)
    assert repository.writes == []


@pytest.mark.parametrize("step", ["load_aliases", "read_candidates", "read_links", "add_links"])
async def test_a_database_error_fails_the_run_safely_without_a_hint(
    step: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, games = two_leagues()

    async def broken(*args: object, **kwargs: object) -> Any:
        raise DatabaseTimeoutError(TEXT)

    monkeypatch.setattr(repository, step, broken)
    job, adapter = handler(repository, games)
    with capture_logs() as logs:
        result = await run(job)
    assert result.outcome is JobOutcome.FAILED
    assert result.errors == ("link job failed: database error (DatabaseTimeoutError)",)
    assert result.retry_after_seconds is None
    assert len(adapter.calls) == 1  # the run ends: the second league is not tried
    assert repository.links == {}
    assert repository.open_connections == 0
    assert [line["event"] for line in logs] == ["links_refresh_activity"]
    assert_clean([logs, dict(result.summary), result.errors])


async def test_a_database_error_in_the_second_league_keeps_what_the_first_saved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository, games = two_leagues()
    real = repository.add_links

    async def second_fails(*args: Any) -> Any:
        if repository.links:
            raise DatabaseTimeoutError("MADE UP")
        return await real(*args)

    monkeypatch.setattr(repository, "add_links", second_fails)
    job, _ = handler(repository, games)
    result = await run(job)
    assert repository.links == {f"g-{PL}-0": f"m-{PL}-0"}
    assert result.summary[f"{PL}.linked_new"] == 1
    assert result.outcome is JobOutcome.FAILED


# ---- the summary ---------------------------------------------------------------------------------


def mixed() -> tuple[LinksRefresh, Repository]:
    """PL: 1 new, 1 known, 1 conflict, 1 unknown team, 1 unlinked match. LL: a timeout."""
    repository = Repository(
        matches=[match("m1", 1, 2), match("m3", 3, 4), match("m5", 5, 6)],
        aliases=[alias(i) for i in range(1, 7)],
        links={"g1": "m1"},
    )
    listed = [game("g1", 1, 2), game("g3", 3, 4), game("g3b", 3, 4), game("g9", 8, 9)]
    job, _ = handler(repository, {PL: listed, LL: source_error(SourceTimeoutError)})
    return job, repository


async def test_the_summary_has_the_counts_coverage_and_totals() -> None:
    job, _ = mixed()
    result = await run(job)
    summary = result.summary
    assert summary[f"{LL}.errors_timeout"] == 1
    assert summary[f"{PL}.coverage_matches"] == 3
    assert summary["total.games_read"] == summary[f"{PL}.games_read"] == 4
    assert summary["total.already_linked"] == 1
    assert summary["total.skipped_unknown_team"] == 1
    assert summary["total.linked_new"] == summary[f"{PL}.linked_new"]
    assert summary["total.conflicts"] == summary[f"{PL}.conflicts"]
    linked = summary[f"{PL}.coverage_linked"]
    assert type(linked) is int
    assert summary[f"{PL}.coverage_percent"] == 100 * linked // 3
    assert_clean([dict(summary), result.errors])


async def test_no_percent_without_a_match_to_cover() -> None:
    job, _ = handler(Repository(), {})
    result = await run(job)
    assert not [key for key in result.summary if key.endswith("coverage_percent")]


async def test_the_largest_summary_fits_the_limit() -> None:
    """Every per-league and total key at once, built from the public key list."""
    from fanfeed.scheduler.health_report import LINKS_SUMMARY_KEYS

    one_error_each = {
        key for key in LINKS_SUMMARY_KEYS if ".errors_" not in key and "skipped_error" not in key
    }
    assert len(one_error_each) <= MAX_SUMMARY_ITEMS


# ---- the log line --------------------------------------------------------------------------------


async def logged(job: LinksRefresh) -> list[MutableMapping[str, Any]]:
    with capture_logs() as logs:
        await run(job)
    assert_clean(logs)
    return logs


async def test_nothing_is_logged_when_nothing_changed_and_all_is_linked() -> None:
    repository, games = two_leagues()
    job, _ = handler(repository, games)
    first = await logged(job)
    assert [line["event"] for line in first] == ["links_refresh_activity"]
    assert first[0]["log_level"] == "info"
    assert first[0]["leagues"][0]["match_ids"] == [f"m-{PL}-0"]
    assert await logged(job) == []


async def test_one_line_for_conflicts_and_errors_on_every_run_that_has_them() -> None:
    job, _ = mixed()
    for _ in range(2):
        (line,) = await logged(job)
        assert line["log_level"] == "warning"
        by_league = {entry["league"]: entry for entry in line["leagues"]}
        assert by_league[PL]["conflicts"] == 1
        assert by_league[PL]["flags"]["match_already_linked"] == 1
        assert by_league[LL] == {"league": LL, "error": "timeout"}


async def test_the_coverage_warning_is_logged_only_when_the_number_changes() -> None:
    repository = Repository(
        matches=[match("m1", 1, 2), match("m3", 3, 4)], aliases=[alias(i) for i in range(1, 7)]
    )
    job, adapter = handler(repository, {})
    (line,) = await logged(job)
    assert line["leagues"][0]["unlinked"] == 2
    assert line["leagues"][0]["match_ids"] == ["m1", "m3"]
    assert await logged(job) == []
    adapter.games[PL] = source_error(SourceTimeoutError)
    (failed,) = await logged(job)  # the error is logged; the remembered number stays
    assert failed["leagues"] == [{"league": PL, "error": "timeout"}]
    adapter.games[PL] = []
    assert await logged(job) == []
    repository.matches.append(match("m5", 5, 6))
    (changed,) = await logged(job)
    assert changed["leagues"][0]["unlinked"] == 3


async def test_a_disagreeing_link_is_logged() -> None:
    moved = match("m2", 1, 2, kickoff=NOW + timedelta(days=1, hours=3))
    repository = Repository(matches=[moved], aliases=[alias(1), alias(2)], links={"g2": "m2"})
    job, _ = handler(repository, {PL: [game("g2", 1, 2)]})
    (line,) = await logged(job)
    assert line["leagues"][0]["flags"] == {"link_disagrees": 1}
    assert line["leagues"][0]["match_ids"] == ["m2"]
