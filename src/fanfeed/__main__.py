"""Entry point: `python -m fanfeed` loads settings, sets up logging and runs the service."""

import sys

import structlog

from fanfeed.api.server import HOST, serve
from fanfeed.config.settings import SettingsError, load_settings
from fanfeed.shared.logging_setup import configure_logging


def main() -> int:
    try:
        settings = load_settings()
    except SettingsError as exc:
        print(f"fanfeed: {exc}", file=sys.stderr)
        return 2
    configure_logging(settings.log_level)
    structlog.get_logger("fanfeed").info(
        "startup",
        environment=settings.environment,
        log_level=settings.log_level,
        host=HOST,
        port=settings.port,
    )
    serve(settings)
    return 0


if __name__ == "__main__":
    sys.exit(main())
