"""LAN-binding startup guard.

Exposing the backend on a non-loopback host without a parent PIN configured
would leak the family-private API to any device on the LAN. This module
refuses such configurations at startup, with a stable error code so the
frontend (and operators) can detect the failure mode.

Adapted from the toybox project (MIT), same author. The PIN check is
:func:`dnd.core.pin.pin_is_set`. The host check is an exact match against three
loopback spellings; anything else (``0.0.0.0``, ``::``, a LAN address, an empty
string, any other name) needs a PIN. A bind address that is not known at all
(``None``: the app was started by a runner other than ``dnd.main``) also needs a
PIN, so the guard fails closed.
"""

from __future__ import annotations

import sqlite3

from .pin import pin_is_set as _pin_is_set

# Hosts that do not expose the service to the LAN.
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

# Process exit status when the guard refuses to start (EX_CONFIG from BSD sysexits).
EXIT_LAN_BIND_REQUIRES_PIN = 78


class BindGuardError(RuntimeError):
    """Raised when the configured bind host requires a PIN that is not set."""

    code = "lan_bind_requires_pin"

    def __init__(self, host: str | None) -> None:
        self.host = host
        if host is None:
            reason = (
                "refusing to start: the bind address is unknown (start the server with "
                "`python -m dnd.main`) and no parent PIN is set"
            )
        else:
            reason = f"refusing to bind on non-loopback host {host!r} without a parent PIN"
        super().__init__(f"{reason} (code={self.code})")


def is_loopback(host: str | None) -> bool:
    """Return True iff ``host`` is one of the loopback aliases we trust."""
    return host is not None and host in LOOPBACK_HOSTS


def check_bind_safe(host: str | None, *, pin_set: bool) -> None:
    """Raise :class:`BindGuardError` if ``host`` is non-loopback (or unknown) and no PIN is set.

    Returns ``None`` on success so the call site can use it as a startup
    invariant: ``check_bind_safe(host, pin_set=settings.pin_set)``.
    """
    if is_loopback(host):
        return
    if pin_set:
        return
    raise BindGuardError(host)


def pin_is_set(conn: sqlite3.Connection) -> bool:
    """Re-export of :func:`dnd.core.pin.pin_is_set`.

    Kept here so the bind-guard call site in :mod:`dnd.main` only
    has to import this module: ``check_bind_safe(host, pin_set=pin_is_set(conn))``
    reads as a single startup invariant.
    """
    return _pin_is_set(conn)


__all__ = [
    "EXIT_LAN_BIND_REQUIRES_PIN",
    "LOOPBACK_HOSTS",
    "BindGuardError",
    "check_bind_safe",
    "is_loopback",
    "pin_is_set",
]
