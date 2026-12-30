"""Typed WebSocket envelope.

Adapted from the toybox project (MIT), same author.

Every topic message shares this shape, ``{topic, ts, payload, schema_version}``, so the hub and
the frontend clients parse it without per-topic dispatch. ``schema_version`` is reserved for
future changes; every message of v0 carries ``1``. Control messages of the socket protocol
(``ready``, ``subscribed``, ``ping``) are not topic messages and carry a ``type`` instead.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Final

from pydantic import BaseModel, ConfigDict, Field

from dnd.ws.topics import Topic

SCHEMA_VERSION: Final = 1


class Envelope(BaseModel):
    """Wire shape for every WebSocket topic message."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    topic: Topic
    ts: datetime
    payload: dict[str, Any]
    schema_version: int = Field(default=SCHEMA_VERSION, ge=1)


def build_envelope(
    topic: Topic,
    payload: dict[str, Any],
    ts: datetime | None = None,
) -> Envelope:
    """Construct an :class:`Envelope` with a UTC timestamp default."""
    return Envelope(
        topic=topic,
        ts=ts if ts is not None else datetime.now(UTC),
        payload=payload,
    )


__all__ = ["SCHEMA_VERSION", "Envelope", "build_envelope"]
