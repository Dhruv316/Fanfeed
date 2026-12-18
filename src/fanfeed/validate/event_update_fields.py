"""Field views of an event (A14 step 2): what a record says and what is stored, field by field.

Pure helpers for `decide_event_updates`. Both views are a mapping from `EventField` to a value
for ALL nine fields; a field that does not belong to the kind is `None`. That makes a change of
kind a plain difference: the new kind's fields appear and the old kind's fields become `None`.
"""

from collections.abc import Mapping

from fanfeed.domain.enums import CardColour, EventType
from fanfeed.sources.records import CardRecord, EventRecord, GoalRecord, SubstitutionRecord
from fanfeed.validate.event_identity import EventIdentityError
from fanfeed.validate.event_update_types import (
    EVENT_FIELD_ORDER,
    FIELDS_OF_KIND,
    EventField,
    EventFieldChange,
    MatchContext,
    StoredEvent,
)

type FieldValue = EventType | CardColour | str | int | None
type FieldView = Mapping[EventField, FieldValue]


def record_view(context: MatchContext, record: EventRecord) -> FieldView:
    """All nine fields of a record. Raises `EventIdentityError` for an unknown team name."""
    try:
        team_id = context.team_id_of(record.team_name)
    except ValueError as exc:
        raise EventIdentityError("the team of the event is neither side of the match") from exc
    view: dict[EventField, FieldValue] = dict.fromkeys(EVENT_FIELD_ORDER)
    view[EventField.TYPE] = record.type
    view[EventField.MINUTE] = record.minute
    view[EventField.ADDED_TIME] = record.added_time
    view[EventField.TEAM_ID] = team_id
    if isinstance(record, GoalRecord):
        view[EventField.PLAYER_NAME] = record.player_name
        view[EventField.ASSIST_PLAYER_NAME] = record.assist_player_name
    elif isinstance(record, CardRecord):
        view[EventField.PLAYER_NAME] = record.player_name
        view[EventField.COLOUR] = record.colour
    elif isinstance(record, SubstitutionRecord):
        view[EventField.PLAYER_ON_NAME] = record.player_on_name
        view[EventField.PLAYER_OFF_NAME] = record.player_off_name
    return view


def stored_view(event: StoredEvent) -> FieldView:
    """All nine fields of a stored event."""
    return {field: getattr(event, field.value) for field in EVENT_FIELD_ORDER}


def insert_changes(view: FieldView) -> tuple[EventFieldChange, ...]:
    """Every field of the record's kind, in the fixed order (what an `insert` lists)."""
    kind = view[EventField.TYPE]
    assert isinstance(kind, EventType)
    return tuple(EventFieldChange(field, view[field]) for field in FIELDS_OF_KIND[kind])


def differences(stored: StoredEvent, view: FieldView) -> tuple[EventFieldChange, ...]:
    """The fields whose value differs, in the fixed order, with the record's value."""
    before = stored_view(stored)
    return tuple(
        EventFieldChange(field, view[field])
        for field in EVENT_FIELD_ORDER
        if before[field] != view[field]
    )


def changes_kind(changes: tuple[EventFieldChange, ...]) -> bool:
    """True when the differences include the event kind."""
    return any(change.field is EventField.TYPE for change in changes)
