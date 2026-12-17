"""Entry point: `python -m fanfeed` loads settings, sets up logging and runs the service."""

import sys

import structlog

from fanfeed.api.server import HOST
from fanfeed.config.service import load_wiring_config
from fanfeed.config.settings import SettingsError, load_settings
from fanfeed.pipeline.load_fixtures_command import CommandError
from fanfeed.service import check_samples_available, serve
from fanfeed.shared.logging_setup import configure_logging


def main() -> int:
    try:
        settings = load_settings()
        wiring = load_wiring_config(settings.environment)
        check_samples_available(settings, wiring)
    except (SettingsError, CommandError) as exc:
        print(f"fanfeed: {exc}", file=sys.stderr)
        return 2
    configure_logging(settings.log_level)
    structlog.get_logger("fanfeed").info(
        "startup",
        environment=settings.environment,
        log_level=settings.log_level,
        host=HOST,
        port=settings.port,
        database_configured=settings.database_url is not None,
        scheduler_enabled=wiring.service.scheduler_enabled,
    )
    serve(settings)
    return 0


if __name__ == "__main__":
    sys.exit(main())
