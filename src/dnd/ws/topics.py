"""WebSocket topic registry and who may subscribe to each topic (plan section 6).

Adapted from the toybox project (MIT), same author: the same :class:`Topic` string-enum interface
that ``ws/envelope.py`` and ``core/pubsub.py`` import, with this project's topics.

The dotted string values are the on-the-wire identifiers used in every envelope. Member names use
underscores so they stay valid Python identifiers; the wire shape always goes through ``.value``.
``frontend/src/shared/types.ts`` mirrors the list (``TOPICS``) and ``frontend/src/child/ws.ts``
mirrors the child's topics; ``tests/test_ws.py`` checks both.

Every topic is a "something changed" signal or a small parent-only feed:

* ``session.state`` (parent, child): ``{version}``; re-fetch your view.
* ``transcript`` (parent): ``{ts, text, confidence}``.
* ``suggestions`` (parent): ``{visible: [...]}``.
* ``images.pending`` (parent): ``{pending: [{image_id, purpose, seat}]}``.
* ``picks`` (parent): ``{action_set_id, picks: {seat: choice_index}}``.
* ``notices`` (parent): ``{level, source, message}`` (:class:`NoticePayload`).

``frontend/src/shared/types.ts`` also mirrors the notice levels and sources (``NOTICE_LEVELS``,
``NOTICE_SOURCES``); ``tests/test_ws.py`` checks them.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final, Literal, TypedDict, get_args

from dnd.core.auth import TokenScope


class Topic(StrEnum):
    """Canonical WebSocket topic identifiers, in plan section 6 order."""

    session_state = "session.state"
    transcript = "transcript"
    suggestions = "suggestions"
    images_pending = "images.pending"
    picks = "picks"
    notices = "notices"


_PARENT: Final = frozenset({TokenScope.parent})
_PARENT_AND_CHILD: Final = frozenset({TokenScope.parent, TokenScope.child})

# Who may subscribe to each topic. Every topic has a row (a test checks it), so a new topic
# cannot be added without deciding who sees it.
TOPIC_SCOPES: Final[Mapping[Topic, frozenset[TokenScope]]] = MappingProxyType(
    {
        Topic.session_state: _PARENT_AND_CHILD,
        Topic.transcript: _PARENT,
        Topic.suggestions: _PARENT,
        Topic.images_pending: _PARENT,
        Topic.picks: _PARENT,
        Topic.notices: _PARENT,
    }
)


def topics_for_scope(scope: TokenScope) -> frozenset[Topic]:
    """The topics a token of ``scope`` may subscribe to (empty for an unknown scope)."""
    return frozenset(topic for topic, scopes in TOPIC_SCOPES.items() if scope in scopes)


# --- the ``notices`` payload ---------------------------------------------------------------------

NoticeLevel = Literal["info", "warn"]
# ``pairing``: pairing codes were cancelled after repeated wrong codes (``api/auth.py``).
NoticeSource = Literal["text", "image", "mic", "pairing"]
NOTICE_LEVELS: Final[tuple[str, ...]] = get_args(NoticeLevel)
NOTICE_SOURCES: Final[tuple[str, ...]] = get_args(NoticeSource)


class NoticePayload(TypedDict):
    """The payload of a ``notices`` envelope."""

    level: NoticeLevel
    source: NoticeSource
    message: str


def notice_payload(level: NoticeLevel, source: NoticeSource, message: str) -> NoticePayload:
    """A ``notices`` payload, checked against the level and source lists at run time too."""
    if level not in NOTICE_LEVELS:
        raise ValueError(f"unknown notice level: {level!r}")
    if source not in NOTICE_SOURCES:
        raise ValueError(f"unknown notice source: {source!r}")
    return NoticePayload(level=level, source=source, message=message)


__all__ = [
    "NOTICE_LEVELS",
    "NOTICE_SOURCES",
    "TOPIC_SCOPES",
    "NoticeLevel",
    "NoticePayload",
    "NoticeSource",
    "Topic",
    "notice_payload",
    "topics_for_scope",
]
