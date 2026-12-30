"""The wall clock, kept at the boundary so game logic stays pure and tests can replace it."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

Clock = Callable[[], str]
# The auth clock (token and pairing-code expiry); tests replace it to move time forward.
AuthClock = Callable[[], datetime]


def utc_now_iso() -> str:
    """Current UTC time as ISO 8601 with a ``Z`` suffix, millisecond precision."""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def utc_now() -> datetime:
    """Current UTC time as an aware :class:`datetime` (the default auth clock)."""
    return datetime.now(UTC)
