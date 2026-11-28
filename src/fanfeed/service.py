"""Composition root: builds the database (when configured) and the app, then runs the service.

This is the only place that joins the API to the database layer. `fanfeed.api` and
`fanfeed.monitoring` stay free of database code.
"""

from fanfeed.api.app import create_app
from fanfeed.api.server import serve as serve_app
from fanfeed.config.settings import Settings
from fanfeed.db.pool import Database


def serve(settings: Settings) -> None:
    """Run the service. With no DATABASE_URL it runs without a database.

    The pool is opened by the app's lifespan, in the background: a database that is down at
    start does not stop the service from starting.
    """
    database = Database(settings) if settings.database_url is not None else None
    app = create_app(
        settings,
        database_probe=None if database is None else database.probe,
        lifespan=None if database is None else database.lifespan,
    )
    serve_app(settings, app)
