import json

import pytest
import structlog

from fanfeed.__main__ import main
from fanfeed.config.settings import Settings


@pytest.fixture(autouse=True)
def _reset_structlog() -> None:
    structlog.reset_defaults()


def test_main_writes_startup_line_then_serves_and_returns_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # CHANGED in A03: `main` now starts the service, which never returns on its own. The test
    # replaces `serve` with a recorder. The intent is unchanged: one JSON startup line.
    served: list[Settings] = []
    monkeypatch.setattr("fanfeed.__main__.serve", served.append)
    monkeypatch.delenv("FANFEED_ENVIRONMENT", raising=False)
    monkeypatch.delenv("FANFEED_LOG_LEVEL", raising=False)
    monkeypatch.delenv("PORT", raising=False)
    assert main() == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["event"] == "startup"
    assert record["environment"] == "local"
    assert record["log_level"] == "INFO"
    assert record["port"] == 8000
    assert len(served) == 1
    assert served[0].port == 8000


def test_main_returns_two_on_invalid_settings(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("FANFEED_LOG_LEVEL", "LOUD")
    assert main() == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "FANFEED_LOG_LEVEL" in captured.err


def test_main_returns_two_on_invalid_port_and_does_not_serve(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def must_not_run(settings: Settings) -> None:
        raise AssertionError("serve must not be called with invalid settings")

    monkeypatch.setattr("fanfeed.__main__.serve", must_not_run)
    monkeypatch.setenv("PORT", "not-a-port")
    assert main() == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "PORT" in captured.err
