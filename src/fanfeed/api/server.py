"""Run the app with uvicorn: configuration and the blocking `serve` call."""

import uvicorn

from fanfeed.api.app import create_app
from fanfeed.config.settings import Settings
from fanfeed.shared.logging_setup import configure_stdlib_logging

# Inside a container the app must listen on all interfaces, or the platform cannot reach it.
# Render documents this; see docs/BUILD_LOG.md (build 5) for what was and was not checked.
HOST = "0.0.0.0"
GRACEFUL_SHUTDOWN_SECONDS = 5


def build_uvicorn_config(settings: Settings) -> uvicorn.Config:
    """Lightest uvicorn setup: plain asyncio loop and h11, no optional extras.

    `log_config=None` stops uvicorn installing its own (non-JSON) logging. Its records go
    through the standard `logging` module, which `configure_stdlib_logging` renders as JSON.
    """
    return uvicorn.Config(
        create_app(settings),
        host=HOST,
        port=settings.port,
        loop="asyncio",
        http="h11",
        log_config=None,
        log_level=settings.log_level.lower(),
        server_header=False,
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_SECONDS,
    )


def serve(settings: Settings) -> None:
    """Run the service until SIGTERM or SIGINT, then shut down cleanly."""
    configure_stdlib_logging(settings.log_level)
    uvicorn.Server(build_uvicorn_config(settings)).run()
