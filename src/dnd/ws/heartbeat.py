"""Application-level ping/pong heartbeat and the first-message deadline.

Adapted from the toybox project (MIT), same author.

Starlette doesn't expose RFC 6455 control frames at the app layer, so the heartbeat is a small
JSON exchange:

* the server sends ``{"type": "ping", "ts": <iso>}`` every ping interval;
* the client replies ``{"type": "pong"}`` (any frame from the client counts as a sign of life);
* a connection silent for longer than the ping timeout is closed with code 1011 and its
  subscription removed.

Two environment variables tune the cadence (defaults in :mod:`dnd.config`):

* ``DND_WS_PING_INTERVAL_SEC`` - how often the server pings;
* ``DND_WS_PING_TIMEOUT_SEC`` - close-on-silence threshold, from the last frame received.

``auth_timeout_sec`` is how long the server waits for the first message (``auth``) before it
closes the socket. Tests pass tiny values so they never wait for the production defaults.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from typing import Final

from dnd.config import WS_AUTH_TIMEOUT_S, WS_PING_INTERVAL_DEFAULT_S, WS_PING_TIMEOUT_DEFAULT_S

PING_INTERVAL_ENV: Final = "DND_WS_PING_INTERVAL_SEC"
PING_TIMEOUT_ENV: Final = "DND_WS_PING_TIMEOUT_SEC"


@dataclass(frozen=True, slots=True)
class HeartbeatConfig:
    """Resolved ping, silence and first-message timings for the WebSocket server."""

    ping_interval_sec: float = WS_PING_INTERVAL_DEFAULT_S
    ping_timeout_sec: float = WS_PING_TIMEOUT_DEFAULT_S
    auth_timeout_sec: float = WS_AUTH_TIMEOUT_S


def _read_float_env(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    if not math.isfinite(value) or value <= 0:
        return default
    return value


def heartbeat_config() -> HeartbeatConfig:
    """Read the environment-tuned heartbeat config (or the defaults)."""
    return HeartbeatConfig(
        ping_interval_sec=_read_float_env(PING_INTERVAL_ENV, WS_PING_INTERVAL_DEFAULT_S),
        ping_timeout_sec=_read_float_env(PING_TIMEOUT_ENV, WS_PING_TIMEOUT_DEFAULT_S),
    )


__all__ = [
    "PING_INTERVAL_ENV",
    "PING_TIMEOUT_ENV",
    "HeartbeatConfig",
    "heartbeat_config",
]
