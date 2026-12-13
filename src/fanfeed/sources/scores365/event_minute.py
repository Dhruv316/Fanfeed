"""365Scores event minute (A17b step 1): raw gameTime, addedTime, display -> minute.

`gameTime` and `gameTimeDisplay` follow the rule of `read_game_minute`. `addedTime` is a
separate whole number: 0 means no added time. The display does not show added time.
"""

from fanfeed.domain.enums import Source
from fanfeed.sources.scores365.game_minute import (
    Scores365Minute,
    Scores365MinuteError,
    read_game_minute,
)


def read_event_minute(
    game_time: int | float | None,
    added_time: int | None,
    game_time_display: str | None,
    position: int,
) -> Scores365Minute:
    """The minute of the event at `position`. Pure. Never invents a value.

    Raises `Scores365MinuteError`, which names the position and never holds the values.
    """
    base = read_game_minute(game_time, game_time_display, position)
    if type(added_time) is not int or added_time < 0:
        message = f"the added time of entry {position} is missing or not a valid number"
        raise Scores365MinuteError(Source.SCORES365, message, position)
    return Scores365Minute(minute=base.minute, added_time=added_time or None)
