"""The wall clock, kept at the boundary so game logic stays pure and tests can replace it."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

Clock = Callable[[], str]


def utc_now_iso() -> str:
    """Current UTC time as ISO 8601 with a ``Z`` suffix, millisecond precision."""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
