"""Find naive datetimes anywhere inside a parser result (A06b-2b part 2, used by rule 4).

A datetime is NAIVE when it has no time zone, or has a time zone that gives no offset. The
project stores every time as timezone-aware UTC, so one naive time anywhere in a result is a bug.

WHAT IS WALKED, from the object you give it, down to any depth:
- pydantic models: every declared field, and the extra fields a model allows;
- dataclasses (`ParseResult` is one): every field;
- `dict` (keys and values), `list`, `tuple`, `set` and `frozenset`.
Strings, numbers, enums and every other kind of object are leaves. A datetime that hides inside
some other kind of object (a plain class with its own attributes) is not seen; the records of
this project are pydantic models, so this covers them.

Each finding is a PATH made of field names and positions only, for example
`result.records[2].inner.at`. A dictionary key or a value from the data is never written into a
path: a dictionary entry is shown as `{value}` or `{key}`. So a failure message names WHERE the
naive time is and never WHAT it is.
"""

import dataclasses
from datetime import datetime
from typing import Any, Final

from pydantic import BaseModel

_MAX_DEPTH: Final = 40


def is_naive(value: datetime) -> bool:
    """True when `value` has no time zone, or a time zone that gives no offset."""
    return value.tzinfo is None or value.utcoffset() is None


def find_naive_datetimes(value: Any, path: str = "result") -> list[str]:
    """The paths of every naive datetime inside `value`, in the order they are met.

    `path` is the name of `value` itself, the start of every returned path. A cycle in the data
    is followed once; a structure deeper than 40 levels is not followed further.
    """
    found: list[str] = []
    _walk(value, path, found, set(), 0)
    return found


def _walk(value: Any, path: str, found: list[str], active: set[int], depth: int) -> None:
    if isinstance(value, datetime):
        if is_naive(value):
            found.append(path)
        return
    if depth >= _MAX_DEPTH or id(value) in active:
        return
    if isinstance(value, BaseModel):
        children = [(f"{path}.{name}", getattr(value, name)) for name in type(value).model_fields]
        extra = value.model_extra or {}
        children.extend((f"{path}.{name}", item) for name, item in extra.items())
    elif dataclasses.is_dataclass(value) and not isinstance(value, type):
        children = [
            (f"{path}.{field.name}", getattr(value, field.name))
            for field in dataclasses.fields(value)
        ]
    elif isinstance(value, dict):
        children = []
        for key, item in value.items():
            children.append((f"{path}{{key}}", key))
            children.append((f"{path}{{value}}", item))
    elif isinstance(value, list | tuple):
        children = [(f"{path}[{index}]", item) for index, item in enumerate(value)]
    elif isinstance(value, set | frozenset):
        children = [(f"{path}[]", item) for item in value]
    else:
        return
    active.add(id(value))
    for child_path, child in children:
        _walk(child, child_path, found, active, depth + 1)
    active.discard(id(value))
