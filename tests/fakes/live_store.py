"""An in-memory `LiveStore` for the live save step tests (A12 step 1). It lives under tests/.

It extends the fixture fake (`InMemoryFixtureStore`), so ONE made-up database serves both the
live save step and the fixtures refresh. It keeps what the fixture fake does not: the minute, the
added time and the source of the last update. All data is MADE UP by the tests.

`apply_live_updates` follows the SQL of `db/live_matches.py`: only the listed columns are
written, a row is written only when a listed column really differs, `updated_at` and `source`
move only with a real change. It counts the queries a real database would run (`queries`: a step
on an empty list is no query) and the rows written (`write_rows`). `fixture_update_matches` of
the parent follows the fixtures guard of the real SQL. It proves nothing about PostgreSQL (the
integration tests do that).
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from fanfeed.db.live_matches import LiveRowUpdate
from fanfeed.db.repositories import StoredMatchState
from fanfeed.domain.enums import MatchStatus, Source
from fanfeed.validate.live_update_types import LiveField, StoredLiveState
from tests.fakes.fixture_store import InMemoryFixtureStore


@dataclass(slots=True)
class Extras:
    minute: int | None = None
    added_time: int | None = None
    source: Source = Source.FLASHSCORE


class InMemoryLiveStore(InMemoryFixtureStore):
    def __init__(self) -> None:
        super().__init__()
        self.extras: dict[str, Extras] = {}
        self.live_calls: list[str] = []

    def put_live(self, state: StoredMatchState, extras: Extras | None = None) -> None:
        self.extras[state.id] = extras if extras is not None else Extras()

    def live_view(self, match_id: str) -> StoredLiveState:
        match = self.matches[match_id]
        extra = self.extras.setdefault(match_id, Extras())
        return StoredLiveState(
            match_id=match_id,
            status=match.status,
            kickoff_utc=match.kickoff,
            source=extra.source,
            minute=extra.minute,
            added_time=extra.added_time,
            home_score=match.home_score,
            away_score=match.away_score,
        )

    def full_snapshot(self) -> tuple[object, ...]:
        import copy

        return copy.deepcopy((self.matches, self.updated_at, self.mappings, self.extras))

    # ---- the LiveStore ---------------------------------------------------------------------

    async def read_id_map(self, source: Source, source_match_ids: Sequence[str]) -> dict[str, str]:
        self.live_calls.append("read_id_map")
        if not source_match_ids:
            return {}
        self.queries += 1
        return {sid: self.mappings[sid] for sid in source_match_ids if sid in self.mappings}

    async def read_live_states(
        self, match_ids: Sequence[str], *, include_live: bool = False
    ) -> dict[str, StoredLiveState]:
        self.live_calls.append("read_live_states")
        if not match_ids and not include_live:
            return {}
        self.queries += 1
        wanted = {mid for mid in match_ids if mid in self.matches}
        if include_live:
            live = (MatchStatus.LIVE, MatchStatus.HALF_TIME)
            wanted |= {mid for mid, match in self.matches.items() if match.status in live}
        return {mid: self.live_view(mid) for mid in sorted(wanted)}

    async def apply_live_updates(self, updates: Sequence[LiveRowUpdate]) -> int:
        self.live_calls.append("apply_live_updates")
        if not updates:
            return 0
        self.queries += 1
        ids = [update.match_id for update in updates]
        assert len(set(ids)) == len(ids), "the fake got a match id twice"
        written = 0
        for update in updates:
            if update.match_id not in self.matches:
                continue
            match = self.matches[update.match_id]
            extra = self.extras.setdefault(update.match_id, Extras())
            new_match = match
            new_extra = replace(extra)
            for change in update.changes:
                value = change.value
                if change.field is LiveField.STATUS:
                    assert isinstance(value, MatchStatus)
                    new_match = replace(new_match, status=value)
                elif change.field is LiveField.MINUTE:
                    assert not isinstance(value, MatchStatus)
                    new_extra.minute = value
                elif change.field is LiveField.ADDED_TIME:
                    assert not isinstance(value, MatchStatus)
                    new_extra.added_time = value
                elif change.field is LiveField.HOME_SCORE:
                    assert not isinstance(value, MatchStatus)
                    new_match = replace(new_match, home_score=value)
                else:
                    assert not isinstance(value, MatchStatus)
                    new_match = replace(new_match, away_score=value)
            if new_match == match and new_extra == extra:
                continue  # IS DISTINCT FROM: nothing differs, nothing is written
            new_extra.source = update.source
            self.matches[update.match_id] = new_match
            self.extras[update.match_id] = new_extra
            self.updated_at[update.match_id] = update.updated_at
            written += 1
        self.write_rows += written
        return written
