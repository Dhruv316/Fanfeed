"""The day at the source when the computer's time zone data lacks the old name (A18a step 4)."""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest

from fanfeed.pipeline import link_fixtures_command as command
from fanfeed.pipeline.load_fixtures_command import CommandError

# 20:00 UTC is already the next day at UTC+05:30.
LATE_UTC = datetime(2026, 12, 11, 20, 0, tzinfo=UTC)


def test_the_day_is_found_when_only_the_new_zone_name_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def without_the_old_name(key: str) -> ZoneInfo:
        if key == "Asia/Calcutta":
            raise ZoneInfoNotFoundError(key)
        return ZoneInfo(key)

    monkeypatch.setattr(command, "ZoneInfo", without_the_old_name)
    assert command.today_at_source(LATE_UTC) == date(2026, 12, 12)


def test_no_zone_data_at_all_is_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def nothing(key: str) -> ZoneInfo:
        raise ZoneInfoNotFoundError(key)

    monkeypatch.setattr(command, "ZoneInfo", nothing)
    with pytest.raises(CommandError, match="time zone data is missing"):
        command.today_at_source(LATE_UTC)
