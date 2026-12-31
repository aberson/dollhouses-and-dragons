"""WebSocket endpoint ``/ws``: Origin check, first-message auth, scoped subscribe, fan-out.

Adapted from the toybox project (MIT), same author. Changes: the Origin allow-list is
``app.state.ws_origins``, derived once at startup from the Host allow-list
(:func:`dnd.api.host_guard.allowed_origins` of :func:`dnd.api.host_guard.allowed_hosts`), never a
second hand-kept list; the token comes only from the first message (never the URL); the first
message has a deadline; a subscriber starts with no topics and a forbidden or unknown topic is
refused, never replaced by defaults; a child token is bound to its session and is cut off when that
session ends. The hub, database, engine, heartbeat timings and auth clock come from
``app.state`` (set by :func:`dnd.app.create_app`).

Before the upgrade (refused, so the client sees a refused handshake):

* the ``Host`` header must be allowed (``HostAllowListMiddleware``, which runs first);
* the ``Origin`` header must be in the allow-list (a missing ``Origin`` is refused too): 1008;
* the connection caps (:class:`ConnectionLimits`): at most
  :data:`dnd.config.WS_MAX_UNAUTHENTICATED` sockets that have not yet authenticated and
  :data:`dnd.config.WS_MAX_CONNECTIONS` sockets in all, at most
  :data:`dnd.config.WS_MAX_UNAUTHENTICATED_PER_PEER` unauthenticated per non-loopback peer, and
  a share of both global caps reserved for loopback peers; over a cap: 1013 (try again later).

After a valid auth message, one token may hold at most
:data:`dnd.config.WS_MAX_CONNECTIONS_PER_TOKEN` signed-in sockets (keyed by the token's hash), so
one token cannot fill the total cap; the next socket with that token is closed with 1013 and the
count drops when a socket closes.

A peer that drops at any point (a close on a dead connection included) ends the handler quietly
and releases its slot.

Wire protocol after the upgrade:

1. The client's first message must be ``{"type": "auth", "token": "<token>"}`` within the auth
   deadline. Anything else, a bad token, a child token whose session is no longer open, or silence
   closes the socket with 1008. Nothing is sent before auth succeeds.
2. The server replies ``{"type": "ready", "scope", "seat", "topics": [], "allowed": [...]}``.
3. The client sends ``{"type": "subscribe", "topics": [...]}``; the server replaces the topic set
   with the requested topics this scope may see and replies
   ``{"type": "subscribed", "topics": [...], "rejected": [...]}`` (``rejected``: unknown topics
   and topics the scope may not see; they deliver nothing).
4. The server pushes envelopes ``{topic, ts, payload, schema_version}`` for subscribed topics.
5. The server sends ``{"type": "ping", "ts"}`` every ping interval; the client replies
   ``{"type": "pong"}``. A connection silent past the ping timeout is closed with 1011.
6. When a child token's session ends the socket is closed with 1008.
7. A socket never outlives its token: every ping interval the token is checked again exactly as
   HTTP checks it (unknown, expired, revoked; for a child, its session still open), and each
   delivery first checks the token's expiry time. A token that is no longer valid closes the
   socket with 1008 and removes its subscription. Parent and child alike.

A malformed message after auth gets ``{"type": "error", "code": "bad_message"}``. A message longer
than :data:`MAX_MESSAGE_CHARS` (characters of a text frame, bytes of a binary one) closes the
socket with 1009, before auth as well as after; uvicorn itself refuses a frame larger than
:data:`dnd.config.WS_MAX_SIZE_BYTES` (``dnd.main`` passes it as ``ws_max_size``).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from fastapi import APIRouter, WebSocket, status
from fastapi.websockets import WebSocketDisconnect

from dnd.api.auth import is_loopback_peer, peer_address
from dnd.api.auth_dep import child_session_is_open
from dnd.clock import AuthClock, utc_now
from dnd.config import (
    WS_LOOPBACK_RESERVED_CONNECTIONS,
    WS_LOOPBACK_RESERVED_UNAUTHENTICATED,
    WS_MAX_CONNECTIONS,
    WS_MAX_CONNECTIONS_PER_TOKEN,
    WS_MAX_UNAUTHENTICATED,
    WS_MAX_UNAUTHENTICATED_PER_PEER,
)
from dnd.core.auth import TokenError, TokenScope, TokenSubject, hash_token, validate_token
from dnd.core.pin_rate_limit import client_key
from dnd.core.pubsub import PubSub, Subscriber
from dnd.db import connect
from dnd.game.engine import Engine
from dnd.ws.envelope import Envelope
from dnd.ws.heartbeat import HeartbeatConfig
from dnd.ws.topics import Topic, topics_for_scope

_logger = logging.getLogger(__name__)

WS_PATH: Final = "/ws"
CLOSE_POLICY: Final = status.WS_1008_POLICY_VIOLATION
CLOSE_TOO_BIG: Final = status.WS_1009_MESSAGE_TOO_BIG
CLOSE_SILENT: Final = status.WS_1011_INTERNAL_ERROR
CLOSE_TRY_AGAIN: Final = status.WS_1013_TRY_AGAIN_LATER
# Client messages are tiny (auth, subscribe, pong); anything longer is refused.
MAX_MESSAGE_CHARS: Final = 4096
MAX_SUBSCRIBE_TOPICS: Final = 32


class _HeartbeatTimeout(Exception):
    pass


class _Revoked(Exception):
    pass


class _MessageTooBig(Exception):
    pass


@dataclass(slots=True)
class ConnectionLimits:
    """Counts of open ``/ws`` sockets, with the caps that refuse new ones.

    Event-loop only (every handler runs on the one loop), so plain counters suffice. A socket
    counts as unauthenticated from accept until its auth message is accepted.

    So that no one network peer can lock the others out: a non-loopback peer (keyed by
    :func:`dnd.core.pin_rate_limit.client_key`, as the PIN limiter keys it) holds at most
    ``max_unauthenticated_per_peer`` unauthenticated sockets, and non-loopback peers together
    leave ``loopback_reserved_unauthenticated`` unauthenticated and ``loopback_reserved_total``
    total slots to loopback peers (the parent on the host computer). A loopback peer is refused
    only when a global cap itself is full.
    """

    max_unauthenticated: int = WS_MAX_UNAUTHENTICATED
    max_total: int = WS_MAX_CONNECTIONS
    max_unauthenticated_per_peer: int = WS_MAX_UNAUTHENTICATED_PER_PEER
    loopback_reserved_unauthenticated: int = WS_LOOPBACK_RESERVED_UNAUTHENTICATED
    loopback_reserved_total: int = WS_LOOPBACK_RESERVED_CONNECTIONS
    max_per_token: int = WS_MAX_CONNECTIONS_PER_TOKEN
    unauthenticated: int = 0
    total: int = 0
    # Non-loopback sockets only: in all, unauthenticated, and unauthenticated per peer key.
    remote_total: int = 0
    remote_unauthenticated: int = 0
    unauthenticated_by_peer: dict[str, int] = field(default_factory=dict)
    # Signed-in sockets per token hash.
    by_token: dict[str, int] = field(default_factory=dict)

    def try_open(self, peer: str) -> ConnectionSlot | None:
        """Count a new, unauthenticated socket from address ``peer``; ``None`` when refused."""
        if self.total >= self.max_total or self.unauthenticated >= self.max_unauthenticated:
            return None
        if is_loopback_peer(peer):
            key = None
        else:
            key = client_key(peer)
            if (
                self.remote_total >= self.max_total - self.loopback_reserved_total
                or self.remote_unauthenticated
                >= self.max_unauthenticated - self.loopback_reserved_unauthenticated
                or self.unauthenticated_by_peer.get(key, 0) >= self.max_unauthenticated_per_peer
            ):
                return None
            self.remote_total += 1
            self.remote_unauthenticated += 1
            self.unauthenticated_by_peer[key] = self.unauthenticated_by_peer.get(key, 0) + 1
        self.total += 1
        self.unauthenticated += 1
        return ConnectionSlot(self, key)

    def _drop_unauthenticated(self, key: str | None) -> None:
        self.unauthenticated -= 1
        if key is None:
            return
        self.remote_unauthenticated -= 1
        left = self.unauthenticated_by_peer.get(key, 0) - 1
        if left > 0:
            self.unauthenticated_by_peer[key] = left
        else:
            self.unauthenticated_by_peer.pop(key, None)

    def _drop_token(self, token_key: str) -> None:
        left = self.by_token.get(token_key, 0) - 1
        if left > 0:
            self.by_token[token_key] = left
        else:
            self.by_token.pop(token_key, None)


class ConnectionSlot:
    """One counted socket: :meth:`authenticate` once auth succeeds, :meth:`release` at the end.

    ``key`` is the peer key of a non-loopback socket, ``None`` for a loopback one.
    """

    def __init__(self, limits: ConnectionLimits, key: str | None = None) -> None:
        self._limits = limits
        self._key = key
        self._token_key: str | None = None
        self._authenticated = False
        self._released = False

    def authenticate(self, token_key: str) -> bool:
        """Count the socket as signed in with the token whose hash is ``token_key``.

        ``False`` (and nothing changes) when that token already holds ``max_per_token`` sockets.
        """
        if self._authenticated or self._released:
            return self._authenticated
        limits = self._limits
        held = limits.by_token.get(token_key, 0)
        if held >= limits.max_per_token:
            return False
        limits.by_token[token_key] = held + 1
        self._token_key = token_key
        self._authenticated = True
        limits._drop_unauthenticated(self._key)
        return True

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        self._limits.total -= 1
        if self._key is not None:
            self._limits.remote_total -= 1
        if not self._authenticated:
            self._limits._drop_unauthenticated(self._key)
        elif self._token_key is not None:
            self._limits._drop_token(self._token_key)


@dataclass(frozen=True, slots=True)
class WsContext:
    """What the endpoint needs from ``app.state``."""

    pubsub: PubSub
    db_path: Path
    engine: Engine
    origins: frozenset[str]
    heartbeat: HeartbeatConfig
    auth_now: AuthClock
    limits: ConnectionLimits


def _context(ws: WebSocket) -> WsContext:
    state = ws.app.state
    return WsContext(
        pubsub=state.pubsub,
        db_path=state.db_path,
        engine=state.engine,
        origins=state.ws_origins,
        heartbeat=state.ws_heartbeat,
        auth_now=getattr(state, "auth_now", utc_now),
        limits=state.ws_limits,
    )


def origin_allowed(origin: str | None, allow_list: frozenset[str]) -> bool:
    """Exact match against the allow-list; a missing Origin is refused."""
    if origin is None:
        return False
    return origin.lower() in allow_list


def _validate(db_path: Path, token: str, now: AuthClock) -> TokenSubject | None:
    """Blocking: the token's subject, or ``None`` when it is not valid."""
    conn = connect(db_path)
    try:
        return validate_token(conn, token, now=now())
    except TokenError:
        return None
    finally:
        conn.close()


def token_still_valid(db_path: Path, engine: Engine, token: str, now: AuthClock) -> bool:
    """Blocking: the same check HTTP makes (``RequireScope``), for an open socket's token."""
    subject = _validate(db_path, token, now)
    if subject is None:
        return False
    return subject.scope is not TokenScope.child or child_session_is_open(engine, subject)


def _session_of(subject: TokenSubject) -> tuple[str, str] | None:
    if subject.scope is TokenScope.child:
        return (subject.campaign_id or "", subject.session_id or "")
    return None


async def _safe_close(ws: WebSocket, code: int) -> None:
    # The client may have torn the socket down already: a second close raises RuntimeError, a
    # close on a dropped connection raises WebSocketDisconnect (after accept) or the server's
    # OSError (before accept). The peer is gone either way; nothing to report.
    with contextlib.suppress(RuntimeError, WebSocketDisconnect, OSError):
        await ws.close(code=code)


async def _receive_text(ws: WebSocket) -> str | None:
    """The next text frame (``None`` for a binary frame); raises on disconnect or oversize."""
    message = await ws.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message.get("code", status.WS_1000_NORMAL_CLOSURE))
    text = message.get("text")
    if not isinstance(text, str):
        data = message.get("bytes")
        if isinstance(data, bytes) and len(data) > MAX_MESSAGE_CHARS:
            raise _MessageTooBig
        return None
    if len(text) > MAX_MESSAGE_CHARS:
        raise _MessageTooBig
    return text


def _parse(text: str | None) -> dict[str, Any] | None:
    if text is None:
        return None
    try:
        message = json.loads(text)
    except ValueError:
        return None
    return message if isinstance(message, dict) else None


async def _read_auth_token(ws: WebSocket, timeout: float) -> str | None:
    """The token of a first message ``{"type": "auth", "token"}`` within ``timeout``, or None.

    Raises :class:`_MessageTooBig` for an oversized first message (the caller closes with 1009).
    """
    try:
        text = await asyncio.wait_for(_receive_text(ws), timeout)
    except (TimeoutError, WebSocketDisconnect):
        return None
    message = _parse(text)
    if message is None or message.get("type") != "auth":
        return None
    token = message.get("token")
    return token if isinstance(token, str) and token else None


def resolve_subscription(scope: TokenScope, requested: list[str]) -> tuple[set[Topic], list[str]]:
    """``(topics granted, names rejected)``: unknown names and topics ``scope`` may not see are
    rejected and never replaced by defaults."""
    allowed = topics_for_scope(scope)
    granted: set[Topic] = set()
    rejected: list[str] = []
    for raw in requested:
        try:
            topic = Topic(raw)
        except ValueError:
            rejected.append(raw)
            continue
        if topic in allowed:
            granted.add(topic)
        else:
            rejected.append(raw)
    return granted, rejected


async def _send_envelope(ws: WebSocket, envelope: Envelope) -> None:
    await ws.send_text(envelope.model_dump_json())


async def _serve(
    ws: WebSocket,
    *,
    subject: TokenSubject,
    sub: Subscriber,
    heartbeat: HeartbeatConfig,
    still_valid: Callable[[], Awaitable[bool]],
    now: AuthClock,
) -> None:
    """Serve an authenticated socket until a task ends it.

    Teardown cancels the remaining tasks and waits for them with :func:`asyncio.wait`, not
    ``gather``: when the server itself is being cancelled during this teardown, awaiting
    ``gather`` over already-cancelled children let a cancellation escape the server's cancel
    scope about 1 time in 30 (seen under the test client).
    """
    allowed = topics_for_scope(subject.scope)
    sub.seen(subject.seat, now().isoformat())
    await ws.send_json(
        {
            "type": "ready",
            "scope": subject.scope.value,
            "seat": subject.seat,
            "topics": [],
            "allowed": sorted(t.value for t in allowed),
        }
    )
    loop = asyncio.get_running_loop()
    last_seen = loop.time()

    def _expired() -> bool:
        return subject.expires_at is not None and now() >= subject.expires_at

    async def _send_loop() -> None:
        while True:
            envelope = await sub.get()
            # Cheap checks before every delivery; revocation is caught by _validity_loop.
            if sub.revoked or _expired():
                raise _Revoked
            await _send_envelope(ws, envelope)

    async def _handle(message: dict[str, Any] | None) -> None:
        kind = message.get("type") if message is not None else None
        if kind == "pong":
            return
        if kind == "subscribe" and message is not None:
            raw = message.get("topics")
            if (
                isinstance(raw, list)
                and len(raw) <= MAX_SUBSCRIBE_TOPICS
                and all(isinstance(t, str) for t in raw)
            ):
                granted, rejected = resolve_subscription(subject.scope, raw)
                sub.set_topics(granted)
                await ws.send_json(
                    {
                        "type": "subscribed",
                        "topics": sorted(t.value for t in granted),
                        "rejected": rejected,
                    }
                )
                return
        await ws.send_json(
            {"type": "error", "code": "bad_message", "message": "expected subscribe or pong"}
        )

    async def _recv_loop() -> None:
        nonlocal last_seen
        while True:
            text = await _receive_text(ws)
            last_seen = loop.time()
            sub.seen(subject.seat, now().isoformat())
            await _handle(_parse(text))

    async def _heartbeat_loop() -> None:
        while True:
            await asyncio.sleep(heartbeat.ping_interval_sec)
            await ws.send_json({"type": "ping", "ts": datetime.now(UTC).isoformat()})

    async def _timeout_loop() -> None:
        check_interval = max(heartbeat.ping_timeout_sec / 4.0, 0.01)
        while True:
            await asyncio.sleep(check_interval)
            if loop.time() - last_seen > heartbeat.ping_timeout_sec:
                raise _HeartbeatTimeout

    async def _revoke_loop() -> None:
        await sub.wait_revoked()
        raise _Revoked

    async def _validity_loop() -> None:
        # As often as the heartbeat: the token is re-checked against the database.
        while True:
            await asyncio.sleep(heartbeat.ping_interval_sec)
            if _expired() or not await still_valid():
                raise _Revoked

    tasks = (
        asyncio.create_task(_send_loop(), name="ws-send"),
        asyncio.create_task(_recv_loop(), name="ws-recv"),
        asyncio.create_task(_heartbeat_loop(), name="ws-ping"),
        asyncio.create_task(_timeout_loop(), name="ws-timeout"),
        asyncio.create_task(_revoke_loop(), name="ws-revoke"),
        asyncio.create_task(_validity_loop(), name="ws-validity"),
    )
    try:
        done, pending = await asyncio.wait(set(tasks), return_when=asyncio.FIRST_EXCEPTION)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.wait(pending)
        close_code: int | None = None
        fatal: BaseException | None = None
        for task in done:
            exc = task.exception()
            if exc is None or isinstance(exc, WebSocketDisconnect):
                continue
            if isinstance(exc, _Revoked):
                close_code = CLOSE_POLICY
            elif isinstance(exc, _HeartbeatTimeout):
                close_code = close_code or CLOSE_SILENT
            elif isinstance(exc, _MessageTooBig):
                close_code = close_code or CLOSE_TOO_BIG
            else:
                _logger.warning("ws task %s raised %s", task.get_name(), exc, exc_info=exc)
                fatal = fatal or exc
        if close_code is not None:
            await _safe_close(ws, close_code)
            return
        if fatal is not None:
            raise fatal
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.wait(tasks)
        sub.close()


def build_router() -> APIRouter:
    """The router exposing ``WS /ws``."""
    router = APIRouter()

    @router.websocket(WS_PATH)
    async def ws_endpoint(ws: WebSocket) -> None:
        ctx = _context(ws)
        origin = ws.headers.get("origin")
        if not origin_allowed(origin, ctx.origins):
            # Closing before accept refuses the handshake: the page never sees an open socket.
            _logger.warning(
                "ws origin refused: %r (allowed origins follow the Host allow-list; set "
                "DND_LAN_IP for devices on the home network)",
                (origin or "")[:200],
            )
            await _safe_close(ws, CLOSE_POLICY)
            return
        peer = peer_address(ws)
        slot = ctx.limits.try_open(peer)
        if slot is None:
            _logger.warning(
                "ws connection refused: %d unauthenticated of %d, %d open of %d; peer %s holds "
                "%d unauthenticated of %d",
                ctx.limits.unauthenticated,
                ctx.limits.max_unauthenticated,
                ctx.limits.total,
                ctx.limits.max_total,
                client_key(peer),
                ctx.limits.unauthenticated_by_peer.get(client_key(peer), 0),
                ctx.limits.max_unauthenticated_per_peer,
            )
            await _safe_close(ws, CLOSE_TRY_AGAIN)
            return
        try:
            await _accept_and_serve(ws, ctx, slot)
        finally:
            slot.release()

    return router


async def _accept_and_serve(ws: WebSocket, ctx: WsContext, slot: ConnectionSlot) -> None:
    """Accept, authenticate (first message) and serve one counted socket."""
    try:
        await ws.accept()
    except OSError:
        # The peer dropped before the handshake completed.
        return
    try:
        token = await _read_auth_token(ws, ctx.heartbeat.auth_timeout_sec)
    except _MessageTooBig:
        await _safe_close(ws, CLOSE_TOO_BIG)
        return
    if token is None:
        await _safe_close(ws, CLOSE_POLICY)
        return
    subject = await asyncio.to_thread(_validate, ctx.db_path, token, ctx.auth_now)
    if subject is None or not topics_for_scope(subject.scope):
        await _safe_close(ws, CLOSE_POLICY)
        return
    if not slot.authenticate(hash_token(token)):
        _logger.warning(
            "ws connection refused: this token already holds %d signed-in sockets",
            ctx.limits.max_per_token,
        )
        await _safe_close(ws, CLOSE_TRY_AGAIN)
        return

    # Subscribe (with no topics) before checking the child's session, so a session that ends
    # after the check still reaches this subscriber through PubSub.revoke_session.
    sub = ctx.pubsub.subscribe(session=_session_of(subject))
    try:
        if subject.scope is TokenScope.child:
            is_open = await asyncio.to_thread(child_session_is_open, ctx.engine, subject)
            if not is_open:
                await _safe_close(ws, CLOSE_POLICY)
                return

        async def still_valid() -> bool:
            return await asyncio.to_thread(
                token_still_valid, ctx.db_path, ctx.engine, token, ctx.auth_now
            )

        await _serve(
            ws,
            subject=subject,
            sub=sub,
            heartbeat=ctx.heartbeat,
            still_valid=still_valid,
            now=ctx.auth_now,
        )
    except WebSocketDisconnect:
        # The peer dropped after auth, before or while the ``ready`` reply went out (Starlette
        # turns a send on a dropped connection into this; tests/test_ws.py covers it).
        return
    except Exception:  # pragma: no cover - defensive
        _logger.exception("ws handler crashed")
        await _safe_close(ws, CLOSE_SILENT)
    finally:
        sub.close()


__all__ = [
    "CLOSE_POLICY",
    "CLOSE_SILENT",
    "CLOSE_TOO_BIG",
    "CLOSE_TRY_AGAIN",
    "MAX_MESSAGE_CHARS",
    "MAX_SUBSCRIBE_TOPICS",
    "WS_PATH",
    "ConnectionLimits",
    "ConnectionSlot",
    "WsContext",
    "build_router",
    "origin_allowed",
    "resolve_subscription",
    "token_still_valid",
]
