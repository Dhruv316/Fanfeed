"""Where the samples live."""

from pathlib import Path

DEFAULT_FIXTURES = Path("tests") / "fixtures"


class FixturesDirError(Exception):
    """The fixtures folder cannot be found."""


def resolve_fixtures_dir(given: Path | None) -> Path:
    """The fixtures folder: `--fixtures-dir`, or `tests/fixtures` under the current folder."""
    folder = given if given is not None else DEFAULT_FIXTURES
    if not folder.is_dir():
        raise FixturesDirError(
            f"fixtures folder not found: {folder}. Run the command from the project folder, "
            "or pass --fixtures-dir."
        )
    return folder
