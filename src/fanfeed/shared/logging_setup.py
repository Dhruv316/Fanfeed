"""Structured JSON logging to stdout, built on structlog."""

import logging
import sys
from typing import TextIO

import structlog
from structlog.typing import Processor

from fanfeed.config.settings import LogLevel

_LEVELS: dict[str, int] = {
    "DEBUG": 10,
    "INFO": 20,
    "WARNING": 30,
    "ERROR": 40,
    "CRITICAL": 50,
}


def configure_logging(level: LogLevel, stream: TextIO | None = None) -> None:
    """Send one JSON object per log call to `stream` (default: stdout)."""
    processors: list[Processor] = [
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.format_exc_info,
        structlog.processors.JSONRenderer(),
    ]
    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(_LEVELS[level]),
        logger_factory=structlog.PrintLoggerFactory(file=stream or sys.stdout),
        cache_logger_on_first_use=False,
    )


def configure_stdlib_logging(level: LogLevel, stream: TextIO | None = None) -> None:
    """Render records of the standard `logging` module (uvicorn, later psycopg) as JSON.

    The output has the same shape as `configure_logging`: one JSON object per line with
    `event`, `level` and `timestamp`, plus `logger` (the stdlib logger name). It replaces any
    handler on the root logger, so calling it twice does not print lines twice.
    """
    shared: list[Processor] = [
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ]
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
    )
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(formatter)
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(_LEVELS[level])
