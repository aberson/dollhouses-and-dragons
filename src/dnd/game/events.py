"""The event type list and the suggestion kind list: each defined here once.

The writer (``game/engine.py``), the fold (``game/state.py``), the event-log reader
(``storage/eventlog.py``) and later the prompt builder and validator import these tuples; tests
assert identity (``is``). ``frontend/src/shared/types.ts`` mirrors both lists by hand and a test
compares them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

EVENT_TYPES: Final[tuple[str, ...]] = (
    "session_started",
    "player_added",
    "character_set",
    "avatar_approved",
    "scene_set",
    "activity_set",
    "npc_added",
    "enemy_added",
    "npc_removed",
    "enemy_removed",
    "suggestion_offered",
    "suggestion_approved",
    "suggestion_dismissed",
    "action_set_shown",
    "action_picked",
    "action_resolved",
    "action_reopened",
    "image_requested",
    "image_ready",
    "image_failed",
    "image_approved",
    "shelf_image_shown",
    "image_rejected",
    "encounter_started",
    "turn_advanced",
    "encounter_ended",
    "steer_note",
    "session_ended",
)

SUGGESTION_KINDS: Final[tuple[str, ...]] = (
    "scene",
    "activity",
    "npc",
    "enemy",
    "action_set",
    "character",
)

# An action set shows 2 to 4 buttons (plan section 3, ``action_set_shown``). The writer, the play
# route and the frontend editor (``frontend/src/shared/types.ts``, checked by a test) use these.
MIN_ACTION_CHOICES: Final = 2
MAX_ACTION_CHOICES: Final = 4

_EVENT_TYPE_SET: Final = frozenset(EVENT_TYPES)


def is_event_type(value: object) -> bool:
    return isinstance(value, str) and value in _EVENT_TYPE_SET


@dataclass(frozen=True)
class Event:
    """One line of ``events.jsonl``: ``{seq, ts, type, data}``."""

    seq: int
    ts: str
    type: str
    data: dict[str, Any]

    def to_record(self) -> dict[str, Any]:
        return {"seq": self.seq, "ts": self.ts, "type": self.type, "data": self.data}


def event_from_record(record: object) -> Event:
    """Validate the top-level shape of a decoded line and build an :class:`Event`.

    Raises :class:`ValueError` when the shape is wrong or the type is not in ``EVENT_TYPES``.
    Per-type ``data`` contents are not validated here.
    """
    if not isinstance(record, dict):
        raise ValueError("event must be a JSON object")
    if set(record) != {"seq", "ts", "type", "data"}:
        raise ValueError("event must have exactly seq, ts, type and data")
    seq = record["seq"]
    ts = record["ts"]
    event_type = record["type"]
    data = record["data"]
    if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
        raise ValueError("seq must be a positive integer")
    if not isinstance(ts, str) or not ts:
        raise ValueError("ts must be a non-empty string")
    if not is_event_type(event_type):
        raise ValueError(f"unknown event type: {event_type!r}")
    if not isinstance(data, dict):
        raise ValueError("data must be a JSON object")
    return Event(seq=seq, ts=ts, type=event_type, data=data)
