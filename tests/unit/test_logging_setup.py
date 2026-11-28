import io
import json
import logging
from collections.abc import Iterator

import pytest
import structlog

from fanfeed.shared.logging_setup import configure_logging, configure_stdlib_logging


@pytest.fixture(autouse=True)
def _reset_structlog() -> Iterator[None]:
    yield
    structlog.reset_defaults()


def test_output_is_one_json_object_per_line() -> None:
    stream = io.StringIO()
    configure_logging("INFO", stream=stream)
    structlog.get_logger("test").info("hello", match_id=7)
    lines = stream.getvalue().splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["event"] == "hello"
    assert record["level"] == "info"
    assert record["match_id"] == 7
    assert "timestamp" in record


def test_info_level_hides_debug_and_shows_warning() -> None:
    stream = io.StringIO()
    configure_logging("INFO", stream=stream)
    log = structlog.get_logger("test")
    log.debug("hidden")
    log.warning("shown")
    events = [json.loads(line)["event"] for line in stream.getvalue().splitlines()]
    assert events == ["shown"]


def test_debug_level_shows_debug() -> None:
    stream = io.StringIO()
    configure_logging("DEBUG", stream=stream)
    structlog.get_logger("test").debug("visible")
    assert json.loads(stream.getvalue())["event"] == "visible"


def test_error_level_hides_warning() -> None:
    stream = io.StringIO()
    configure_logging("ERROR", stream=stream)
    log = structlog.get_logger("test")
    log.warning("hidden")
    log.error("shown")
    events = [json.loads(line)["event"] for line in stream.getvalue().splitlines()]
    assert events == ["shown"]


@pytest.fixture
def _restore_root_logger() -> Iterator[None]:
    root = logging.getLogger()
    handlers = list(root.handlers)
    level = root.level
    yield
    root.handlers = handlers
    root.setLevel(level)


@pytest.mark.usefixtures("_restore_root_logger")
def test_stdlib_records_are_json_with_the_same_core_keys() -> None:
    stream = io.StringIO()
    configure_stdlib_logging("INFO", stream=stream)
    logging.getLogger("uvicorn.error").info("Started server process [%d]", 1)
    lines = stream.getvalue().splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["event"] == "Started server process [1]"
    assert record["level"] == "info"
    assert record["logger"] == "uvicorn.error"
    assert "timestamp" in record


@pytest.mark.usefixtures("_restore_root_logger")
def test_stdlib_level_filter_applies() -> None:
    stream = io.StringIO()
    configure_stdlib_logging("WARNING", stream=stream)
    log = logging.getLogger("fanfeed.level_filter_test")
    log.info("hidden")
    log.warning("shown")
    events = [json.loads(line)["event"] for line in stream.getvalue().splitlines()]
    assert events == ["shown"]


@pytest.mark.usefixtures("_restore_root_logger")
def test_configuring_stdlib_logging_twice_does_not_duplicate_lines() -> None:
    first = io.StringIO()
    second = io.StringIO()
    configure_stdlib_logging("INFO", stream=first)
    configure_stdlib_logging("INFO", stream=second)
    logging.getLogger("x").info("once")
    assert first.getvalue() == ""
    assert len(second.getvalue().splitlines()) == 1
