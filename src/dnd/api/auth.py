"""Auth routes: ``GET /api/auth/status``, ``POST /api/auth/pin/setup`` and ``/pin/login``.

Adapted from the toybox project (MIT), same author. The PIN check order: a lockout wins over
PIN correctness, a wrong PIN records a failure, a missing stored hash is ``pin_not_set``. One
client's login attempts run one at a time (:meth:`KeyedPinRateLimiter.attempt`), so the lock
check, the slow verify and the failure record cannot interleave: a burst of simultaneous wrong
PINs gets at most the budgeted number of verifications per lockout.

Client identity is the connection's peer address (``request.client.host``) only. Request
headers such as ``X-Forwarded-For``, ``Forwarded``, ``X-Real-IP`` or ``Host`` are never read, and
``dnd.main`` starts uvicorn with ``proxy_headers=False`` so uvicorn does not rewrite the peer
address from them either.

Failed attempts log at WARNING with counts only - never the attempted PIN or the stored hash.
"""

from __future__ import annotations

import ipaddress
import logging
import math
import sqlite3
from typing import Annotated, Final

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, StrictStr

from dnd.api.auth_dep import AuthDb
from dnd.core.auth import TokenScope, issue_token, prune_tokens
from dnd.core.errors import (
    PinAlreadySetError,
    PinFormatInvalidError,
    PinInvalidError,
    PinLockedError,
    PinNotSetError,
    PinSetupLoopbackOnlyError,
)
from dnd.core.pin import (
    PIN_MAX_LENGTH,
    PinFormatError,
    get_pin_hash,
    pin_is_set,
    set_first_pin_hash,
    validate_pin_format,
    verify_pin,
)
from dnd.core.pin_rate_limit import KeyedPinRateLimiter, PinRateLimiter, client_key

router = APIRouter(prefix="/api/auth", tags=["auth"])

_logger = logging.getLogger(__name__)

# Bodies longer than this are refused by validation before any hashing work. The PIN format rule
# itself (4-12 ASCII digits) is checked by ``validate_pin_format``.
_PIN_FIELD_MAX: Final = 64
UNKNOWN_PEER: Final = "unknown"


class PinBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pin: Annotated[StrictStr, Field(max_length=_PIN_FIELD_MAX)]


def peer_address(request: Request) -> str:
    """The socket peer address of this request (never a header)."""
    client = request.client
    if client is None or not client.host:
        return UNKNOWN_PEER
    return client.host


def is_loopback_peer(host: str) -> bool:
    """True only for a literal loopback IP (``127.0.0.0/8``, ``::1``, or IPv4-mapped loopback)."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped.is_loopback
    return address.is_loopback


def get_pin_limiter(request: Request) -> KeyedPinRateLimiter:
    limiter = request.app.state.pin_limiter
    assert isinstance(limiter, KeyedPinRateLimiter)
    return limiter


PinLimiter = Annotated[KeyedPinRateLimiter, Depends(get_pin_limiter)]


def _seconds_until_unlock_int(seconds: float) -> int:
    """Round ``seconds`` up so a partial-second lock still reports at least 1."""
    return max(0, math.ceil(seconds))


def _locked(seconds: float) -> PinLockedError:
    whole = max(1, _seconds_until_unlock_int(seconds))
    return PinLockedError(
        f"too many wrong PINs; try again in {whole} seconds",
        headers={"Retry-After": str(whole)},
    )


def enforce_pin_check(pin: str, conn: sqlite3.Connection, rate_limiter: PinRateLimiter) -> None:
    """Check ``pin`` against the stored hash and this client's limiter, or raise.

    * A lockout takes precedence over PIN correctness: even a correct PIN gets 423.
    * A wrong PIN records a failure: 401 ``pin_invalid``, or 423 ``pin_locked`` when that
      failure engaged the lock.
    * No stored hash: 412 ``pin_not_set``.
    """
    if rate_limiter.is_locked():
        raise _locked(rate_limiter.seconds_until_unlock())

    stored = get_pin_hash(conn)
    if stored is None:
        raise PinNotSetError("no parent PIN is set yet")

    if not verify_pin(pin, stored):
        status = rate_limiter.record_failed_attempt()
        _logger.warning(
            "parent pin verification failed (attempts=%d, attempts_remaining=%d, locked=%s)",
            status.attempts,
            status.attempts_remaining,
            status.locked,
        )
        if status.locked:
            raise _locked(status.seconds_until_unlock)
        raise PinInvalidError(f"wrong PIN; {status.attempts_remaining} attempts remaining")


def _sign_in(conn: sqlite3.Connection) -> str:
    """Drop expired and revoked token rows, then issue a parent token."""
    prune_tokens(conn)
    return issue_token(conn, TokenScope.parent).token


@router.get("/status")
def get_status(conn: AuthDb) -> dict[str, bool]:
    """Pre-token probe: whether a parent PIN exists (and nothing else)."""
    return {"pin_set": pin_is_set(conn)}


@router.post("/pin/setup")
def post_pin_setup(request: Request, body: PinBody, conn: AuthDb) -> dict[str, str]:
    """First-run PIN setup, accepted only from the host itself and only while no PIN exists."""
    if not is_loopback_peer(peer_address(request)):
        raise PinSetupLoopbackOnlyError("the PIN can only be set on the host computer")
    if pin_is_set(conn):
        raise PinAlreadySetError("a parent PIN is already set")
    try:
        validate_pin_format(body.pin, max_length=PIN_MAX_LENGTH)
    except PinFormatError as exc:
        raise PinFormatInvalidError(str(exc)) from exc
    if not set_first_pin_hash(conn, body.pin):
        # Another setup request stored a PIN between the check above and this write.
        raise PinAlreadySetError("a parent PIN is already set")
    _logger.info("parent pin set")
    return {"token": _sign_in(conn)}


@router.post("/pin/login")
def post_pin_login(
    request: Request, body: PinBody, conn: AuthDb, limiter: PinLimiter
) -> dict[str, str]:
    """Issue a parent token after verifying the PIN; wrong PINs are rate limited per client."""
    with limiter.attempt(client_key(peer_address(request))) as rate_limiter:
        enforce_pin_check(body.pin, conn, rate_limiter)
        rate_limiter.record_successful_attempt()
    return {"token": _sign_in(conn)}


__all__ = [
    "UNKNOWN_PEER",
    "PinBody",
    "enforce_pin_check",
    "get_pin_limiter",
    "is_loopback_peer",
    "peer_address",
    "router",
]
