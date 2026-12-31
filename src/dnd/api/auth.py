"""Auth routes: status, PIN setup and login, and child-device pairing.

``GET /api/auth/status``, ``POST /api/auth/pin/setup``, ``POST /api/auth/pin/login``,
``POST /api/auth/pairing-codes`` (parent token: a code for a seat of the open session that has a
player, or for ``party`` when the session's view mode is ``party``; :func:`check_pairable`) and
``POST /api/auth/pair`` (no token: trade a code for a child token; rate limited with lockout,
``core/pairing.py``).

Adapted from the toybox project (MIT), same author. The PIN check order: a lockout wins over
PIN correctness, a wrong PIN records a failure, a missing stored hash is ``pin_not_set``. One
client's login attempts run one at a time (:meth:`KeyedPinRateLimiter.attempt`), so the lock
check, the slow verify and the failure record cannot interleave: a burst of simultaneous wrong
PINs gets at most the budgeted number of verifications per lockout.

Client identity is the connection's peer address (``request.client.host``) only. Request
headers such as ``X-Forwarded-For``, ``Forwarded``, ``X-Real-IP`` or ``Host`` are never read, and
``dnd.main`` starts uvicorn with ``proxy_headers=False`` so uvicorn does not rewrite the peer
address from them either.

Failed attempts log at WARNING with counts only - never the attempted PIN or code, the stored
hash or a pairing code.

Pairing follows the PIN login's order: cancelled codes, the global cap or a lockout win over code
correctness, a wrong (or used, expired or ended-session) code records a failure against the peer,
the global cap and the cancel count, and every attempt holds :meth:`PairRateLimiter.attempt` from
the lock check to the record. When the cancel count is reached every live code is dropped, pairing
answers 409 ``pair_codes_cancelled`` until the parent issues a new code, and parents get a
``notices`` message (``level: "warn"``, ``source: "pairing"``) through the hub's thread-safe entry.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import math
import sqlite3
from typing import Annotated, Final

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, StrictStr
from starlette.requests import HTTPConnection

from dnd.api.auth_dep import AuthDb, AuthNow, Parent
from dnd.api.deps import EngineDep
from dnd.clock import AuthClock
from dnd.core.auth import TokenScope, issue_token, prune_tokens
from dnd.core.errors import (
    NoOpenSessionError,
    PairCodeInvalidError,
    PairCodesCancelledError,
    PairLockedError,
    PairRateLimitedError,
    PinAlreadySetError,
    PinFormatInvalidError,
    PinInvalidError,
    PinLockedError,
    PinNotSetError,
    PinSetupLoopbackOnlyError,
    SeatNotPairableError,
)
from dnd.core.pairing import (
    PAIR_SEAT_RE,
    PARTY_SEAT,
    IssuedCode,
    PairRateLimiter,
    cancel_live_codes,
    format_time,
    issue_code,
    redeem_code,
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
from dnd.core.pubsub import PubSub
from dnd.game.engine import Engine
from dnd.game.views import VIEW_MODE_PARTY, seat_fits_view_mode, session_view_mode
from dnd.storage.sessions import read_session
from dnd.ws.envelope import build_envelope
from dnd.ws.topics import Topic, notice_payload

router = APIRouter(prefix="/api/auth", tags=["auth"])

_logger = logging.getLogger(__name__)

# Bodies longer than this are refused by validation before any hashing work. The PIN format rule
# itself (4-12 ASCII digits) is checked by ``validate_pin_format``.
_PIN_FIELD_MAX: Final = 64
# A code body longer than this is refused by validation; any shorter string that is not four
# digits is a wrong code (and counts against the client's budget).
_CODE_FIELD_MAX: Final = 16
UNKNOWN_PEER: Final = "unknown"
CODES_CANCELLED_NOTICE: Final = (
    "Pairing codes were cancelled because of repeated wrong codes. Issue new codes to pair devices."
)


class PinBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pin: Annotated[StrictStr, Field(max_length=_PIN_FIELD_MAX)]


class SeatBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seat: Annotated[StrictStr, Field(pattern=PAIR_SEAT_RE.pattern)]


class CodeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Annotated[StrictStr, Field(max_length=_CODE_FIELD_MAX)]


def peer_address(request: HTTPConnection) -> str:
    """The socket peer address of this request or WebSocket (never a header)."""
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


def get_pair_limiter(request: Request) -> PairRateLimiter:
    limiter = request.app.state.pair_limiter
    assert isinstance(limiter, PairRateLimiter)
    return limiter


PairLimiter = Annotated[PairRateLimiter, Depends(get_pair_limiter)]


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


def _retry_after(seconds: float) -> dict[str, str]:
    return {"Retry-After": str(max(1, _seconds_until_unlock_int(seconds)))}


def _pair_locked(seconds: float) -> PairLockedError:
    headers = _retry_after(seconds)
    return PairLockedError(
        f"too many wrong codes; try again in {headers['Retry-After']} seconds", headers=headers
    )


def _pair_rate_limited(seconds: float) -> PairRateLimitedError:
    headers = _retry_after(seconds)
    return PairRateLimitedError(
        f"too many wrong codes on this network; try again in {headers['Retry-After']} seconds",
        headers=headers,
    )


def _codes_cancelled() -> PairCodesCancelledError:
    return PairCodesCancelledError(
        "pairing codes were cancelled after repeated wrong codes; ask for a new code"
    )


def _cancel_codes(request: Request, conn: sqlite3.Connection) -> None:
    """Drop every live code and tell the parent (runs in the threadpool, so publish thread-safe)."""
    dropped = cancel_live_codes(conn)
    _logger.warning("pairing codes cancelled after repeated wrong codes (dropped=%d)", dropped)
    hub = request.app.state.pubsub
    assert isinstance(hub, PubSub)
    payload = notice_payload("warn", "pairing", CODES_CANCELLED_NOTICE)
    hub.publish_threadsafe(build_envelope(Topic.notices, dict(payload)))


def _sign_in(conn: sqlite3.Connection, now: AuthClock) -> str:
    """Drop expired and revoked token rows, then issue a parent token."""
    issued_at = now()
    prune_tokens(conn, now=issued_at)
    return issue_token(conn, TokenScope.parent, now=issued_at).token


@router.get("/status")
def get_status(conn: AuthDb) -> dict[str, bool]:
    """Pre-token probe: whether a parent PIN exists (and nothing else)."""
    return {"pin_set": pin_is_set(conn)}


@router.post("/pin/setup")
def post_pin_setup(request: Request, body: PinBody, conn: AuthDb, now: AuthNow) -> dict[str, str]:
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
    return {"token": _sign_in(conn, now)}


@router.post("/pin/login")
def post_pin_login(
    request: Request, body: PinBody, conn: AuthDb, limiter: PinLimiter, now: AuthNow
) -> dict[str, str]:
    """Issue a parent token after verifying the PIN; wrong PINs are rate limited per client."""
    with limiter.attempt(client_key(peer_address(request))) as rate_limiter:
        enforce_pin_check(body.pin, conn, rate_limiter)
        rate_limiter.record_successful_attempt()
    return {"token": _sign_in(conn, now)}


def check_pairable(engine: Engine, session: tuple[str, str], seat: str) -> None:
    """Refuse (409 ``seat_not_pairable``) a code nobody could use (blocking: reads files).

    A per-child session pairs one device per seat that has a player; a party session pairs one
    shared screen (``party``) and no seat devices.
    """
    view_mode = session_view_mode(read_session(engine.paths, *session))
    state = engine.peek_state(*session)
    if seat_fits_view_mode(state, view_mode, seat):
        return
    if seat == PARTY_SEAT:
        message = "this session has one device per child; pair each player's seat instead"
    elif view_mode == VIEW_MODE_PARTY:
        message = "this session uses one shared screen; pair it as the party screen"
    else:
        message = f"no player sits in seat {seat}; add the player first"
    raise SeatNotPairableError(message)


# Keep SQLite and the session lookup on a worker, and notify sockets on the event loop.
@router.post("/pairing-codes")
async def post_pairing_code(
    request: Request,
    _: Parent,
    body: SeatBody,
    conn: AuthDb,
    engine: EngineDep,
    limiter: PairLimiter,
    now: AuthNow,
) -> dict[str, str]:
    """A 4-digit code a child device trades for a token bound to ``seat`` of the open session.

    Issuing reopens pairing after a cancellation (:meth:`PairRateLimiter.issuing`); it resets
    the wrong-code count only when no other code is live.
    """

    def issue() -> IssuedCode:
        with engine.pairing_lock:
            current = engine.current_session_snapshot()
            if current is None:
                raise NoOpenSessionError("no session is open; open one before pairing devices")
            check_pairable(engine, current, body.seat)
            with limiter.issuing() as issue_round:
                issued = issue_code(
                    conn, campaign_id=current[0], session_id=current[1], seat=body.seat, now=now()
                )
                issue_round.other_live_codes = issued.other_live_codes
            return issued

    issued = await asyncio.to_thread(issue)
    if issued.revoked_tokens:
        hub = request.app.state.pubsub
        hub.revoke_tokens(issued.revoked_tokens)
        hub.publish(build_envelope(Topic.session_state, {"devices_changed": True}))
    _logger.info("pairing code issued for seat %s", body.seat)
    return {"code": issued.code, "expires_at": format_time(issued.expires_at)}


@router.post("/pair")
def post_pair(
    request: Request,
    body: CodeBody,
    conn: AuthDb,
    engine: EngineDep,
    limiter: PairLimiter,
    now: AuthNow,
) -> dict[str, str]:
    """Trade a live pairing code for a child token; wrong codes are rate limited with lockout."""
    with engine.pairing_lock:
        open_session = engine.current_session_snapshot
        with limiter.attempt(client_key(peer_address(request))) as (peer, global_cap):
            if limiter.codes_cancelled:
                raise _codes_cancelled()
            if global_cap.is_locked():
                raise _pair_rate_limited(global_cap.seconds_until_unlock())
            if peer.is_locked():
                raise _pair_locked(peer.seconds_until_unlock())
            redeemed = redeem_code(
                conn,
                body.code,
                now=now(),
                session_is_open=lambda cid, sid: open_session() == (cid, sid),
            )
            if redeemed is None:
                status = peer.record_failed_attempt()
                global_status = global_cap.record_failed_attempt()
                _logger.warning(
                    "pairing failed (attempts=%d, attempts_remaining=%d, locked=%s, "
                    "network_failures=%d)",
                    status.attempts,
                    status.attempts_remaining,
                    status.locked,
                    global_status.attempts,
                )
                if limiter.record_network_failure():
                    _cancel_codes(request, conn)
                if status.locked:
                    raise _pair_locked(status.seconds_until_unlock)
                raise PairCodeInvalidError(
                    f"that code did not work; {status.attempts_remaining} attempts remaining"
                )
            peer.record_successful_attempt()
        issued = issue_token(
            conn,
            TokenScope.child,
            campaign_id=redeemed.campaign_id,
            session_id=redeemed.session_id,
            seat=redeemed.seat,
            now=now(),
        )
    request.app.state.pubsub.publish_threadsafe(
        build_envelope(Topic.session_state, {"devices_changed": True})
    )
    _logger.info("device paired for seat %s", redeemed.seat)
    return {"token": issued.token, "seat": redeemed.seat}


__all__ = [
    "UNKNOWN_PEER",
    "CodeBody",
    "PinBody",
    "SeatBody",
    "check_pairable",
    "enforce_pin_check",
    "get_pair_limiter",
    "get_pin_limiter",
    "is_loopback_peer",
    "peer_address",
    "router",
]
