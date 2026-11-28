import mmap
import time
from pathlib import Path

import pytest

from fanfeed.monitoring import ProcessStats, read_cpu_seconds, read_process_stats, read_rss_mb


def test_real_readings_are_numbers_or_none() -> None:
    stats = read_process_stats()
    assert isinstance(stats, ProcessStats)
    assert stats.rss_mb is None or stats.rss_mb > 0
    assert stats.cpu_seconds is None or stats.cpu_seconds >= 0


def test_rss_is_read_from_the_second_statm_field(tmp_path: Path) -> None:
    statm = tmp_path / "statm"
    pages = 5 * 1024 * 1024 // mmap.PAGESIZE
    statm.write_text(f"99999 {pages} 10 5 0 100 0\n", encoding="ascii")
    assert read_rss_mb(statm) == 5.0


@pytest.mark.parametrize("content", ["", "100", "abc def", "1 x 3"])
def test_rss_is_none_for_unusable_content(tmp_path: Path, content: str) -> None:
    statm = tmp_path / "statm"
    statm.write_text(content, encoding="ascii")
    assert read_rss_mb(statm) is None


def test_rss_is_none_when_the_file_is_missing_or_a_directory(tmp_path: Path) -> None:
    assert read_rss_mb(tmp_path / "does-not-exist") is None
    assert read_rss_mb(tmp_path) is None


def test_cpu_seconds_is_a_non_negative_number() -> None:
    value = read_cpu_seconds()
    assert value is not None
    assert value >= 0


def test_cpu_failure_gives_none_and_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken() -> float:
        raise OSError("no clock")

    monkeypatch.setattr(time, "process_time", broken)
    assert read_cpu_seconds() is None
    assert read_process_stats().cpu_seconds is None
