"""The WebSocket endpoint, the pub/sub hub and the topic list, through the FastAPI app.

Every socket here is a real WebSocket handshake through the app (TestClient's WebSocket support),
so the Host middleware, the Origin check, the auth message and the hub all run as in production.
Test names carry the id of the coverage case they prove (C9..C18, C14 for the topic list).

Sentinel: a socket "received nothing" when the reply to a deliberately malformed message
(``{"type": "probe"}`` -> ``{"type": "error"}``) is the next thing it reads.
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from dnd import main as main_module
from dnd.api.host_guard import allowed_hosts
from dnd.config import (
    REPO_ROOT,
    WS_LOOPBACK_RESERVED_CONNECTIONS,
    WS_LOOPBACK_RESERVED_UNAUTHENTICATED,
    WS_MAX_CONNECTIONS,
    WS_MAX_CONNECTIONS_PER_TOKEN,
    WS_MAX_SIZE_BYTES,
    WS_MAX_UNAUTHENTICATED,
    WS_MAX_UNAUTHENTICATED_PER_PEER,
    Settings,
)
from dnd.core import pubsub as pubsub_module
from dnd.core.auth import DEFAULT_TOKEN_TTL, TOKEN_HEADER, TokenScope, hash_token, issue_token
from dnd.core.auth import revoke_token as revoke
from dnd.core.pairing import PairRateLimiter
from dnd.core.pubsub import PubSub
from dnd.db import connect
from dnd.game import engine as engine_module
from dnd.game.engine import Engine
from dnd.storage.paths import DataPaths
from dnd.ws import envelope as envelope_module
from dnd.ws import server as server_module
from dnd.ws import topics as topics_module
from dnd.ws.envelope import build_envelope
from dnd.ws.heartbeat import HeartbeatConfig
from dnd.ws.server import (
    CLOSE_POLICY,
    CLOSE_SILENT,
    CLOSE_TOO_BIG,
    CLOSE_TRY_AGAIN,
    MAX_MESSAGE_CHARS,
    ConnectionLimits,
)
from dnd.ws.topics import (
    NOTICE_LEVELS,
    NOTICE_SOURCES,
    TOPIC_SCOPES,
    Topic,
    notice_payload,
    topics_for_scope,
)
from helpers import (
    EIGHT_PLAYERS,
    FakeMonotonic,
    FakeNow,
    append_event,
    local_client,
    make_app,
    open_session,
)

LOOPBACK = ("127.0.0.1", 50000)
CHILD_PEER = ("192.168.1.30", 50000)
LAN_IP = "192.168.1.20"
SERVER_ORIGIN = "http://127.0.0.1:8420"
DEV_ORIGIN = "http://127.0.0.1:4420"
LAN_ORIGIN = f"http://{LAN_IP}:8420"
# TestClient dials ws://testserver (not an allowed Host), so every handshake names its Host.
SERVER_HOST = "127.0.0.1:8420"
PLAN_TOPICS = ("session.state", "transcript", "suggestions", "images.pending", "picks", "notices")
TYPES_TS = REPO_ROOT / "frontend" / "src" / "shared" / "types.ts"
CHILD_WS_TS = REPO_ROOT / "frontend" / "src" / "child" / "ws.ts"
PARENT_WS_TS = REPO_ROOT / "frontend" / "src" / "parent" / "ws.ts"
SHARED_WS_TS = REPO_ROOT / "frontend" / "src" / "shared" / "wsClient.ts"
FAST = HeartbeatConfig(ping_interval_sec=30.0, ping_timeout_sec=60.0, auth_timeout_sec=1.0)


# --- fixtures and helpers ----------------------------------------------------------------------


@pytest.fixture
def now() -> FakeNow:
    return FakeNow()


@pytest.fixture
def lan_settings(settings: Settings) -> Settings:
    return replace(settings, lan_ip=LAN_IP)


@pytest.fixture
def app(lan_settings: Settings, fake_clock: Callable[[], str], now: FakeNow) -> FastAPI:
    application = make_app(lan_settings, fake_clock, auth_now=now)
    application.state.pair_limiter = PairRateLimiter(clock=FakeMonotonic())
    application.state.ws_heartbeat = FAST
    return application


def _token(app: FastAPI, now: FakeNow, scope: TokenScope = TokenScope.parent, **bound: str) -> str:
    conn = connect(app.state.db_path)
    try:
        return issue_token(conn, scope, now=now(), **bound).token  # type: ignore[arg-type]
    finally:
        conn.close()


@pytest.fixture
def parent(app: FastAPI, now: FakeNow) -> Iterator[TestClient]:
    with local_client(app, client=LOOPBACK) as test_client:
        test_client.headers[TOKEN_HEADER] = _token(app, now)
        yield test_client


@pytest.fixture
def session(parent: TestClient) -> tuple[str, str]:
    # Two players, so seats p1 and p2 can be paired.
    return open_session(parent, players=EIGHT_PLAYERS[:2])


def _pair(app: FastAPI, parent: TestClient, seat: str = "p1") -> str:
    code = parent.post("/api/auth/pairing-codes", json={"seat": seat}).json()["code"]
    device = local_client(app, client=CHILD_PEER)
    response = device.post("/api/auth/pair", json={"code": code})
    assert response.status_code == 200, response.text
    return str(response.json()["token"])


def _connect(
    client: TestClient,
    *,
    origin: str | None = SERVER_ORIGIN,
    host: str = SERVER_HOST,
    path: str = "/ws",
) -> WebSocketTestSession:
    headers = {"host": host}
    if origin is not None:
        headers["origin"] = origin
    return client.websocket_connect(path, headers=headers)


@contextmanager
def authed(
    client: TestClient,
    token: str,
    topics: list[str] | None = None,
    *,
    origin: str = SERVER_ORIGIN,
    host: str = SERVER_HOST,
) -> Iterator[WebSocketTestSession]:
    """An authenticated socket; subscribed to ``topics`` when given."""
    with _connect(client, origin=origin, host=host) as ws:
        ws.send_json({"type": "auth", "token": token})
        ready = ws.receive_json()
        assert ready["type"] == "ready", ready
        assert ready["topics"] == []
        if topics is not None:
            ws.send_json({"type": "subscribe", "topics": topics})
            reply = ws.receive_json()
            assert reply["type"] == "subscribed", reply
        yield ws


def assert_nothing_pending(ws: WebSocketTestSession) -> None:
    ws.send_json({"type": "probe"})
    reply = ws.receive_json()
    assert reply["type"] == "error", f"expected nothing pending, got {reply}"
    assert reply["code"] == "bad_message"


def assert_closed(ws: WebSocketTestSession, code: int, within: float = 10.0) -> None:
    """The socket closes with ``code``; only pings may arrive first (until ``within`` seconds)."""
    deadline = time.monotonic() + within
    with pytest.raises(WebSocketDisconnect) as info:
        while True:
            message = ws.receive_json()
            assert message.get("type") == "ping", f"expected a close, got {message}"
            assert time.monotonic() < deadline, "the socket was not closed in time"
    assert info.value.code == code


def _subscribers(app: FastAPI) -> int:
    hub = app.state.pubsub
    assert isinstance(hub, PubSub)
    return hub.subscriber_count


def wait_until(condition: Callable[[], bool], what: str, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, what
        time.sleep(0.01)


def wait_for_subscribers(app: FastAPI, expected: int, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while _subscribers(app) != expected:
        assert time.monotonic() < deadline, f"subscribers={_subscribers(app)} != {expected}"
        time.sleep(0.01)


def refused_on_handshake(client: TestClient, **kwargs: Any) -> int:
    """The close code when the server refuses before accepting (the handshake fails)."""
    with pytest.raises(WebSocketDisconnect) as info, _connect(client, **kwargs):
        pass
    return info.value.code


def _publish(client: TestClient, envelope: Any, session: tuple[str, str] | None) -> None:
    hub = client.app.state.pubsub  # type: ignore[attr-defined]
    assert client.portal is not None
    client.portal.call(lambda: hub.publish(envelope, session=session))


# --- C9: Origin allow-list -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "origin",
    [
        "http://evil.example",
        "http://evil.example:8420",
        "http://127.0.0.1:9999",
        "https://127.0.0.1:8420",
        "http://127.0.0.1:8420/",
        "http://127.0.0.1",
        "ws://127.0.0.1:8420",
        "null",
        "",
        f"http://{LAN_IP}:4420",  # the dev port is never paired with the LAN address
        "http://192.168.1.99:8420",
        "http://localhost.evil.example:8420",
        "http://127.0.0.1:8420.evil.example",
    ],
)
def test_c9_origin_outside_the_allow_list_is_refused_before_accept(
    app: FastAPI, parent: TestClient, origin: str
) -> None:
    assert refused_on_handshake(parent, origin=origin) == CLOSE_POLICY
    assert _subscribers(app) == 0


def test_c9_missing_origin_is_refused(app: FastAPI, parent: TestClient) -> None:
    assert refused_on_handshake(parent, origin=None) == CLOSE_POLICY


@pytest.mark.parametrize(
    "origin",
    [
        SERVER_ORIGIN,
        "http://localhost:8420",
        "http://[::1]:8420",
        DEV_ORIGIN,
        "http://localhost:4420",
        "http://[::1]:4420",
        LAN_ORIGIN,
        "HTTP://LOCALHOST:8420",
    ],
)
def test_c9_allowed_origins_connect(
    app: FastAPI, parent: TestClient, now: FakeNow, origin: str
) -> None:
    with authed(parent, _token(app, now), ["session.state"], origin=origin) as ws:
        assert_nothing_pending(ws)


def test_c9_lan_origin_with_the_lan_host_is_accepted(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    host = f"{LAN_IP}:8420"
    with authed(parent, _token(app, now), ["session.state"], origin=LAN_ORIGIN, host=host) as ws:
        assert_nothing_pending(ws)


def test_c9_origins_are_derived_from_the_host_allow_list(
    app: FastAPI, lan_settings: Settings
) -> None:
    hosts = allowed_hosts(
        lan_settings.port,
        lan_ip=lan_settings.lan_ip,
        bind_host=lan_settings.host,
        dev_port=lan_settings.dev_port,
    )
    assert app.state.ws_origins == frozenset(f"http://{h}" for h in hosts)
    assert {SERVER_ORIGIN, DEV_ORIGIN, LAN_ORIGIN} <= app.state.ws_origins
    # No hand-kept list in the server module: no port numbers or loopback names in its code.
    source = (REPO_ROOT / "src" / "dnd" / "ws" / "server.py").read_text(encoding="utf-8")
    code = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("#"))
    code = re.sub(r'"""(.*?)"""', "", code, flags=re.DOTALL)
    for literal in ("8420", "4420", "127.0.0.1", "localhost", "::1", "http://"):
        assert literal not in code, literal


def test_c9_changing_the_ports_changes_the_origins(
    settings: Settings, fake_clock: Callable[[], str], now: FakeNow
) -> None:
    custom = replace(settings, port=9100, dev_port=5555)
    app = make_app(custom, fake_clock, auth_now=now)
    app.state.ws_heartbeat = FAST
    with local_client(app, client=LOOPBACK) as client:
        token = _token(app, now)
        with authed(client, token, [], origin="http://127.0.0.1:5555", host="127.0.0.1:9100") as ws:
            assert_nothing_pending(ws)
        for origin in (DEV_ORIGIN, SERVER_ORIGIN):
            assert refused_on_handshake(client, origin=origin, host="127.0.0.1:9100") == 1008


# --- C10: Host guard on the handshake ------------------------------------------------------------


@pytest.mark.parametrize(
    "host", ["evil.example", "evil.example:8420", "192.168.1.99:8420", "127.0.0.1:9999", ""]
)
def test_c10_handshake_with_a_disallowed_host_is_refused(
    app: FastAPI, parent: TestClient, host: str
) -> None:
    assert refused_on_handshake(parent, origin=SERVER_ORIGIN, host=host) == CLOSE_POLICY
    assert _subscribers(app) == 0


def test_c10_anchor_the_same_handshake_with_an_allowed_host_connects(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    with authed(parent, _token(app, now), [], host="127.0.0.1:8420") as ws:
        assert_nothing_pending(ws)


# --- C11: first-message auth ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "first",
    [
        {"type": "subscribe", "topics": ["session.state"]},
        {"type": "pong"},
        {"type": "auth"},
        {"type": "auth", "token": ""},
        {"type": "auth", "token": 123},
        {"type": "auth", "token": None},
        {"type": "auth", "token": "abc"},
        {"type": "auth", "token": "A" * 43},
        {"type": "AUTH", "token": "A" * 43},
        ["auth"],
        "auth",
    ],
)
def test_c11_anything_but_a_valid_auth_message_closes_the_socket(
    app: FastAPI, parent: TestClient, first: Any
) -> None:
    with _connect(parent) as ws:
        ws.send_text(json.dumps(first))
        assert_closed(ws, CLOSE_POLICY)
    wait_for_subscribers(app, 0)


# --- C25: a valid token in a first message that is not ``auth`` -----------------------------------


@pytest.mark.parametrize(
    "first",
    [
        {"type": "subscribe", "topics": ["session.state"]},
        {"type": "ping"},
        {"type": "pong"},
        {},
        {"type": None},
        {"type": "Auth"},
    ],
)
@pytest.mark.parametrize("scope", ["parent", "child"])
def test_c25_a_valid_token_in_a_first_message_that_is_not_auth_is_refused(
    app: FastAPI,
    parent: TestClient,
    session: tuple[str, str],
    now: FakeNow,
    first: dict[str, Any],
    scope: str,
) -> None:
    token = _token(app, now) if scope == "parent" else _pair(app, parent)
    with _connect(parent) as ws:
        ws.send_json({**first, "token": token})
        assert_closed(ws, CLOSE_POLICY)
    wait_for_subscribers(app, 0)
    # Anchor: the same token in an auth message is accepted.
    with authed(parent, token, ["session.state"]) as ws:
        assert_nothing_pending(ws)


@pytest.mark.parametrize("raw", ["not json", "{", ""])
def test_c11_non_json_first_message_closes(parent: TestClient, raw: str) -> None:
    with _connect(parent) as ws:
        ws.send_text(raw)
        assert_closed(ws, CLOSE_POLICY)


def test_c11_binary_and_oversized_first_messages_close(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    token = _token(app, now)
    with _connect(parent) as ws:
        ws.send_bytes(json.dumps({"type": "auth", "token": token}).encode())
        assert_closed(ws, CLOSE_POLICY)


# --- C28: frame and message size -----------------------------------------------------------------


def test_c28_an_oversized_first_message_closes_with_1009(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    token = _token(app, now)
    with _connect(parent) as ws:
        ws.send_text(json.dumps({"type": "auth", "token": token, "pad": "x" * MAX_MESSAGE_CHARS}))
        assert_closed(ws, CLOSE_TOO_BIG)
    with _connect(parent) as ws:
        ws.send_bytes(b"x" * (MAX_MESSAGE_CHARS + 1))
        assert_closed(ws, CLOSE_TOO_BIG)
    # Boundary: exactly MAX_MESSAGE_CHARS characters is a normal (here: wrong) first message.
    with _connect(parent) as ws:
        ws.send_text("x" * MAX_MESSAGE_CHARS)
        assert_closed(ws, CLOSE_POLICY)
    wait_for_subscribers(app, 0)


def test_c28_an_oversized_binary_message_after_auth_closes_with_1009(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    with authed(parent, _token(app, now)) as ws:
        ws.send_bytes(b"x" * (MAX_MESSAGE_CHARS + 1))
        assert_closed(ws, CLOSE_TOO_BIG)


def test_c28_uvicorn_is_started_with_the_frame_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(main_module.uvicorn, "run", lambda app, **kw: calls.append(kw))
    main_module.main(["--host", "127.0.0.1", "--port", "8421"])
    assert len(calls) == 1
    assert calls[0]["ws_max_size"] == WS_MAX_SIZE_BYTES
    # Small, yet comfortably above the message cap (4 UTF-8 bytes per character at most).
    assert MAX_MESSAGE_CHARS * 4 <= WS_MAX_SIZE_BYTES <= 64 * 1024


def test_c11_silence_closes_the_socket_after_the_deadline(app: FastAPI, parent: TestClient) -> None:
    app.state.ws_heartbeat = replace(FAST, auth_timeout_sec=0.2)
    started = time.monotonic()
    with _connect(parent) as ws:
        assert_closed(ws, CLOSE_POLICY)
    assert time.monotonic() - started < 5


def test_c11_nothing_is_delivered_before_auth(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    app.state.ws_heartbeat = replace(FAST, auth_timeout_sec=0.5)
    with _connect(parent) as ws:
        append_event(parent, *session, "scene_set", {"title": "Cave", "detail": ""})
        # The next thing on the socket is the close, not the session.state signal.
        assert_closed(ws, CLOSE_POLICY)


def test_c11_the_token_is_never_taken_from_the_url(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    token = _token(app, now)
    with _connect(parent, path=f"/ws?token={token}") as ws:
        ws.send_json({"type": "subscribe", "topics": ["session.state"]})
        assert_closed(ws, CLOSE_POLICY)
    with _connect(parent, path=f"/ws?token={token}&topics=session.state") as ws:
        ws.send_json({"type": "auth", "token": "A" * 43})
        assert_closed(ws, CLOSE_POLICY)


def test_c11_c20_auth_then_subscribe_sent_back_to_back_works(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    # The frontend clients send both messages at once, without waiting for "ready".
    with _connect(parent) as ws:
        ws.send_json({"type": "auth", "token": _token(app, now)})
        ws.send_json({"type": "subscribe", "topics": ["session.state"]})
        assert ws.receive_json()["type"] == "ready"
        assert ws.receive_json()["topics"] == ["session.state"]
        event = append_event(parent, *session, "scene_set", {"title": "Cave", "detail": ""})
        assert ws.receive_json()["payload"] == {"version": event.seq}


def test_c20_frontend_ws_path_matches_the_backend() -> None:
    api_ts = (REPO_ROOT / "frontend" / "src" / "shared" / "api.ts").read_text(encoding="utf-8")
    match = re.search(r'export const WS_PATH = "([^"]+)";', api_ts)
    assert match and match.group(1) == server_module.WS_PATH
    shared = SHARED_WS_TS.read_text(encoding="utf-8")
    assert "wsUrl()" in shared  # the default URL is the shared builder (no token, no query)
    assert "assertCleanWsUrl" in shared
    for path in (PARENT_WS_TS, CHILD_WS_TS):
        assert 'from "../shared/wsClient"' in path.read_text(encoding="utf-8")


def test_c11_anchor_a_valid_auth_message_is_accepted(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    with authed(parent, _token(app, now)) as ws:
        assert_nothing_pending(ws)
    wait_for_subscribers(app, 0)


# --- C12: scoped subscribe -----------------------------------------------------------------------


def test_c12_a_parent_may_subscribe_to_every_topic(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    with authed(parent, _token(app, now)) as ws:
        ws.send_json({"type": "subscribe", "topics": list(PLAN_TOPICS)})
        reply = ws.receive_json()
        assert reply == {"type": "subscribed", "topics": sorted(PLAN_TOPICS), "rejected": []}


def test_c12_a_child_may_subscribe_only_to_session_state(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    child = _pair(app, parent)
    with _connect(parent) as ws:
        ws.send_json({"type": "auth", "token": child})
        ready = ws.receive_json()
        assert ready["allowed"] == ["session.state"]
        assert (ready["scope"], ready["seat"]) == ("child", "p1")
        ws.send_json({"type": "subscribe", "topics": [*PLAN_TOPICS, "system", "bogus"]})
        reply = ws.receive_json()
        assert reply["topics"] == ["session.state"]
        assert reply["rejected"] == [t for t in PLAN_TOPICS if t != "session.state"] + [
            "system",
            "bogus",
        ]


@pytest.mark.parametrize("topic", [t for t in PLAN_TOPICS if t != "session.state"])
def test_c12_a_child_subscribing_to_a_parent_topic_receives_nothing(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow, topic: str
) -> None:
    child = _pair(app, parent)
    with (
        authed(parent, _token(app, now), [topic]) as parent_ws,
        authed(parent, child) as child_ws,
    ):
        child_ws.send_json({"type": "subscribe", "topics": [topic]})
        assert child_ws.receive_json() == {"type": "subscribed", "topics": [], "rejected": [topic]}
        _publish(parent, build_envelope(Topic(topic), {"x": 1}), session)
        # Anchor: the parent subscribed to the same topic does receive it.
        assert parent_ws.receive_json()["topic"] == topic
        assert_nothing_pending(child_ws)


def test_c12_unknown_topics_are_refused_for_parents_too(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    with authed(parent, _token(app, now)) as ws:
        ws.send_json({"type": "subscribe", "topics": ["system", "SESSION.STATE", "session.state "]})
        assert ws.receive_json() == {
            "type": "subscribed",
            "topics": [],
            "rejected": ["system", "SESSION.STATE", "session.state "],
        }


def test_c12_no_subscription_means_no_delivery(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    with authed(parent, _token(app, now)) as ws:
        append_event(parent, *session, "scene_set", {"title": "Cave", "detail": ""})
        assert_nothing_pending(ws)
        # Unsubscribing everything (an empty list) stops delivery again.
        ws.send_json({"type": "subscribe", "topics": ["session.state"]})
        ws.receive_json()
        ws.send_json({"type": "subscribe", "topics": []})
        assert ws.receive_json()["topics"] == []
        append_event(parent, *session, "scene_set", {"title": "Lake", "detail": ""})
        assert_nothing_pending(ws)


@pytest.mark.parametrize(
    "message",
    [
        {"type": "subscribe"},
        {"type": "subscribe", "topics": "session.state"},
        {"type": "subscribe", "topics": [1]},
        {"type": "subscribe", "topics": ["session.state"] * 33},
        {"type": "subscribe", "topics": None},
        {"type": "auth", "token": "A" * 43},
    ],
)
def test_c12_malformed_subscribe_is_answered_and_changes_nothing(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow, message: Any
) -> None:
    with authed(parent, _token(app, now), ["session.state"]) as ws:
        ws.send_json(message)
        assert ws.receive_json()["type"] == "error"
        append_event(parent, *session, "scene_set", {"title": "Cave", "detail": ""})
        assert ws.receive_json()["topic"] == "session.state"


def test_c12_an_oversized_message_after_auth_closes(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    with authed(parent, _token(app, now)) as ws:
        ws.send_text(json.dumps({"type": "pong", "pad": "x" * MAX_MESSAGE_CHARS}))
        assert_closed(ws, CLOSE_TOO_BIG)
    wait_for_subscribers(app, 0)


# --- C13: a child sees only its own session ------------------------------------------------------


def test_presence_ignores_unbound_and_revoked_subscribers():
    hub = PubSub()
    key = ("zulven", "session-001")
    other = ("mavora", "session-001")
    parent = hub.subscribe([Topic.session_state])
    parent.seen(None, "first")
    assert parent.qsize() == 0
    child = hub.subscribe(session=key)
    child.seen("p1", "first")
    child.seen("p1", "second")
    assert parent.qsize() == 1
    assert hub.devices(other, ["p1"], [])["p1"] == {
        "paired": False,
        "connected": False,
        "last_seen": None,
    }
    hub.revoke_session(key)
    child.seen("p1", "late")
    assert hub.devices(key, ["p1"], [])["p1"] == {
        "paired": False,
        "connected": False,
        "last_seen": None,
    }
    child.close()
    parent.close()
    assert parent.qsize() == 1


def test_parent_sees_pair_connect_and_disconnect_without_informing_siblings(
    app, parent, session, now
):
    app.state.ws_heartbeat = replace(FAST, ping_interval_sec=3.0)
    sibling = _pair(app, parent, "p2")
    with (
        authed(parent, sibling, ["session.state"]) as sibling_ws,
        authed(parent, _token(app, now), ["session.state"]) as parent_ws,
    ):
        child = _pair(app, parent)
        assert parent_ws.receive_json()["payload"] == {"devices_changed": True}
        devices = parent.get("/api/sessions/current").json()["devices"]
        assert devices["p1"] == {"paired": True, "connected": False, "last_seen": None}
        assert devices["p2"]["connected"] is True
        with authed(parent, child, ["session.state"]) as tablet:
            assert parent_ws.receive_json()["payload"] == {"devices_changed": True}
            devices = parent.get("/api/sessions/current").json()["devices"]
            assert devices["p1"]["connected"] is True and devices["p1"]["last_seen"]
            before = devices["p1"]["last_seen"]
            now.advance(seconds=1)
            tablet.send_json({"type": "pong"})
            assert_nothing_pending(tablet)
            seen = parent.get("/api/sessions/current").json()["devices"]["p1"]["last_seen"]
            assert seen > before
        assert parent_ws.receive_json()["payload"] == {"devices_changed": True}
        devices = parent.get("/api/sessions/current").json()["devices"]
        assert devices["p1"] == {"paired": True, "connected": False, "last_seen": seen}
        assert devices["p2"]["connected"] is True
        assert_nothing_pending(sibling_ws)
        headers = {TOKEN_HEADER: sibling}
        assert parent.get("/api/sessions/current", headers=headers).status_code == 403
        assert "devices" not in parent.get("/api/child/view", headers=headers).json()


def test_c13_a_child_receives_session_state_only_for_its_session(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    child = _pair(app, parent)
    other = (session[0], "session-009")
    with (
        authed(parent, _token(app, now), ["session.state"]) as parent_ws,
        authed(parent, child, ["session.state"]) as child_ws,
    ):
        assert parent_ws.receive_json()["payload"] == {"devices_changed": True}
        _publish(parent, build_envelope(Topic.session_state, {"version": 99}), other)
        _publish(parent, build_envelope(Topic.session_state, {"version": 98}), None)
        assert parent_ws.receive_json()["payload"] == {"version": 99}
        assert parent_ws.receive_json()["payload"] == {"version": 98}
        assert_nothing_pending(child_ws)
        _publish(parent, build_envelope(Topic.session_state, {"version": 7}), session)
        assert child_ws.receive_json()["payload"] == {"version": 7}


# --- C14: envelope and the one topic list --------------------------------------------------------


def _ts_list(path: Any, pattern: str) -> tuple[str, ...]:
    text = path.read_text(encoding="utf-8")
    match = re.search(pattern, text, re.DOTALL)
    assert match, f"{pattern} not found in {path}"
    return tuple(re.findall(r'"([^"]+)"', match.group(1)))


def test_c14_the_topic_enum_is_plan_section_6() -> None:
    assert tuple(t.value for t in Topic) == PLAN_TOPICS
    assert set(TOPIC_SCOPES) == set(Topic)
    assert topics_for_scope(TokenScope.parent) == frozenset(Topic)
    assert topics_for_scope(TokenScope.child) == frozenset({Topic.session_state})


def test_c14_envelope_pubsub_and_engine_import_the_one_topic_enum() -> None:
    assert envelope_module.Topic is topics_module.Topic
    assert pubsub_module.Topic is topics_module.Topic
    assert engine_module.Topic is topics_module.Topic
    assert server_module.Topic is topics_module.Topic


def test_c14_frontend_topic_lists_match_the_backend() -> None:
    assert _ts_list(TYPES_TS, r"export const TOPICS = \[(.*?)\] as const;") == PLAN_TOPICS
    child = _ts_list(CHILD_WS_TS, r"export const CHILD_TOPICS: readonly Topic\[\] = \[(.*?)\];")
    assert set(child) == {t.value for t in topics_for_scope(TokenScope.child)}
    parent_text = PARENT_WS_TS.read_text(encoding="utf-8")
    assert "export const PARENT_TOPICS: readonly Topic[] = TOPICS;" in parent_text
    assert set(PLAN_TOPICS) == {t.value for t in topics_for_scope(TokenScope.parent)}


def test_c27_frontend_notice_lists_match_the_backend() -> None:
    levels = _ts_list(TYPES_TS, r"export const NOTICE_LEVELS = \[(.*?)\] as const;")
    sources = _ts_list(TYPES_TS, r"export const NOTICE_SOURCES = \[(.*?)\] as const;")
    assert (levels, sources) == (NOTICE_LEVELS, NOTICE_SOURCES)
    assert "pairing" in NOTICE_SOURCES
    assert notice_payload("warn", "pairing", "m") == {
        "level": "warn",
        "source": "pairing",
        "message": "m",
    }
    with pytest.raises(ValueError):
        notice_payload("warn", "bogus", "m")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        notice_payload("error", "pairing", "m")  # type: ignore[arg-type]


def test_c14_every_topic_message_is_an_envelope(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    with authed(parent, _token(app, now), ["session.state"]) as ws:
        append_event(parent, *session, "scene_set", {"title": "Cave", "detail": ""})
        message = ws.receive_json()
    assert set(message) == {"topic", "ts", "payload", "schema_version"}
    assert message["topic"] == "session.state"
    assert message["schema_version"] == 1
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z", message["ts"])


# --- C15: the integration test: parent and child both get session.state ---------------------------


def test_c15_parent_and_child_sockets_both_receive_session_state_after_an_append(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    child = _pair(app, parent)
    with (
        authed(parent, _token(app, now), ["session.state"]) as parent_ws,
        authed(parent, child, ["session.state"], origin=LAN_ORIGIN) as child_ws,
    ):
        assert parent_ws.receive_json()["payload"] == {"devices_changed": True}
        event = append_event(parent, *session, "scene_set", {"title": "Cave", "detail": ""})
        for ws in (parent_ws, child_ws):
            message = ws.receive_json()
            assert message["topic"] == "session.state"
            assert message["payload"] == {"version": event.seq}
        # Signals follow the log order.
        second = append_event(parent, *session, "npc_added", {"name": "Owl", "detail": ""})
        third = append_event(parent, *session, "npc_removed", {"name": "Owl"})
        for ws in (parent_ws, child_ws):
            versions = [ws.receive_json()["payload"]["version"] for _ in range(2)]
            assert versions == [second.seq, third.seq]
    wait_for_subscribers(app, 0)


# --- C16: bounded queues --------------------------------------------------------------------------


def test_c16_a_stalled_subscriber_drops_its_oldest_and_never_blocks() -> None:
    async def run() -> None:
        hub = PubSub(max_per_subscriber=32)
        stalled = hub.subscribe([Topic.session_state])
        reader = hub.subscribe([Topic.session_state])
        seen: list[int] = []
        for version in range(1, 201):
            hub.publish(build_envelope(Topic.session_state, {"version": version}))
            seen.append(reader.get_nowait().payload["version"])
        assert seen == list(range(1, 201))  # the other subscriber missed nothing
        assert stalled.qsize() == 32
        kept = [stalled.get_nowait().payload["version"] for _ in range(32)]
        assert kept == list(range(169, 201))  # the newest are kept, the oldest dropped
        assert stalled.state.dropped == 168

    asyncio.run(run())


def test_c16_appends_are_not_held_up_by_a_subscriber_that_never_reads(
    paths: DataPaths, fake_clock: Callable[[], str]
) -> None:
    from dnd.storage.campaigns import create_campaign
    from dnd.storage.sessions import SessionOptions

    async def run() -> None:
        hub = PubSub(max_per_subscriber=4)
        engine = Engine(paths, clock=fake_clock, pubsub=hub)
        stalled = hub.subscribe([Topic.session_state])
        campaign = await asyncio.to_thread(create_campaign, paths, "Adventure 1", fake_clock())
        cid = campaign["id"]
        record = await engine.create_session(
            cid, "Session 1", SessionOptions(whisper=False, players=1, view_mode="party")
        )
        for i in range(50):
            await asyncio.wait_for(
                engine.append(cid, record["id"], "steer_note", {"text": f"n{i}"}), timeout=5
            )
        assert stalled.qsize() == 4
        assert [stalled.get_nowait().payload["version"] for _ in range(4)] == [47, 48, 49, 50]

    asyncio.run(run())


def test_c16_a_disconnect_removes_the_subscriber(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    assert _subscribers(app) == 0
    with authed(parent, _token(app, now), ["session.state"]):
        assert _subscribers(app) == 1
    wait_for_subscribers(app, 0)
    for _ in range(5):
        with authed(parent, _token(app, now), ["session.state"]):
            pass
    wait_for_subscribers(app, 0)


def test_c16_publish_skips_closed_subscribers() -> None:
    async def run() -> None:
        hub = PubSub()
        sub = hub.subscribe([Topic.session_state])
        sub.close()
        sub.close()  # idempotent
        hub.publish(build_envelope(Topic.session_state, {"version": 1}))
        assert sub.qsize() == 0
        assert hub.subscriber_count == 0

    asyncio.run(run())
    with pytest.raises(ValueError):
        PubSub(max_per_subscriber=0)


# --- C17: heartbeat -------------------------------------------------------------------------------


def test_c17_pings_answered_keep_the_socket_open(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    app.state.ws_heartbeat = HeartbeatConfig(
        ping_interval_sec=0.05, ping_timeout_sec=0.4, auth_timeout_sec=1.0
    )
    with authed(parent, _token(app, now), ["session.state"]) as ws:
        started = time.monotonic()
        pings = 0
        while time.monotonic() - started < 1.0:
            message = ws.receive_json()
            assert message["type"] == "ping"
            assert isinstance(message["ts"], str)
            pings += 1
            ws.send_json({"type": "pong"})
        assert pings >= 5
        assert _subscribers(app) == 1


def test_c17_a_silent_connection_is_closed_and_unsubscribed(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    app.state.ws_heartbeat = HeartbeatConfig(
        ping_interval_sec=0.05, ping_timeout_sec=0.3, auth_timeout_sec=1.0
    )
    with authed(parent, _token(app, now), ["session.state"]) as ws:
        started = time.monotonic()
        assert_closed(ws, CLOSE_SILENT)
        assert time.monotonic() - started < 5
    wait_for_subscribers(app, 0)


# --- C7 / C18: dead and revoked child tokens on the WebSocket ------------------------------------


def test_c7_a_child_token_of_an_ended_session_cannot_connect(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    child = _pair(app, parent)
    append_event(parent, *session, "session_ended")
    with _connect(parent) as ws:
        ws.send_json({"type": "auth", "token": child})
        assert_closed(ws, CLOSE_POLICY)
    wait_for_subscribers(app, 0)


def test_c7_a_child_token_of_a_session_that_is_not_open_cannot_connect(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    stray = _token(app, now, TokenScope.child, campaign_id=session[0], session_id="session-002")
    with _connect(parent) as ws:
        ws.send_json({"type": "auth", "token": stray})
        assert_closed(ws, CLOSE_POLICY)
    wait_for_subscribers(app, 0)


def test_c7_revoked_and_expired_tokens_cannot_connect(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    revoked = _pair(app, parent, "p1")
    expiring = _pair(app, parent, "p2")
    parent_token = _token(app, now)
    conn = connect(app.state.db_path)
    try:
        revoke(conn, hash_token(revoked))
    finally:
        conn.close()
    with _connect(parent) as ws:
        ws.send_json({"type": "auth", "token": revoked})
        assert_closed(ws, CLOSE_POLICY)
    now.advance(seconds=DEFAULT_TOKEN_TTL.total_seconds())
    for token in (expiring, parent_token):
        with _connect(parent) as ws:
            ws.send_json({"type": "auth", "token": token})
            assert_closed(ws, CLOSE_POLICY)


def test_new_code_replaces_only_the_chosen_seat_during_play(app, parent, session):
    _, sid = session
    parent.post(
        f"/api/sessions/{sid}/players/p1/character", json={"character_name": "Velmip"}
    ).raise_for_status()
    old = _pair(app, parent)
    other = _pair(app, parent, "p2")
    parent.post(f"/api/sessions/{sid}/start").raise_for_status()
    with authed(parent, old) as old_ws, authed(parent, other) as other_ws:
        result = parent.post("/api/auth/pairing-codes", json={"seat": "p1"})
        result.raise_for_status()
        assert_closed(old_ws, 1008)
        assert parent.get("/api/child/view", headers={"X-Dnd-Token": old}).status_code == 401
        other_view = parent.get("/api/child/view", headers={"X-Dnd-Token": other}).json()
        assert other_view["me"]["seat"] == "p2"
        other_ws.send_json({"type": "subscribe", "topics": ["session.state"]})
        assert other_ws.receive_json()["topics"] == ["session.state"]
        device = local_client(app, client=CHILD_PEER)
        replacement = device.post("/api/auth/pair", json={"code": result.json()["code"]}).json()
        device.headers["X-Dnd-Token"] = replacement["token"]
        me = device.get("/api/child/view").json()["me"]
        assert (me["seat"], me["name"]) == ("p1", "Velmip")
        assert device.post("/api/auth/pairing-codes", json={"seat": "p2"}).status_code == 403


def test_c18_an_open_child_socket_is_closed_when_its_session_ends(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    child = _pair(app, parent)
    with (
        authed(parent, _token(app, now), ["session.state"]) as parent_ws,
        authed(parent, child, ["session.state"]) as child_ws,
    ):
        assert parent_ws.receive_json()["payload"] == {"devices_changed": True}
        event = append_event(parent, *session, "session_ended")
        # The child gets the close, not the last signal; the parent gets the signal.
        assert_closed(child_ws, CLOSE_POLICY)
        assert parent_ws.receive_json()["payload"] == {"version": event.seq}
        wait_for_subscribers(app, 1)
        assert_nothing_pending(parent_ws)


def test_end_route_closes_child_socket_during_summary(app, parent, session, monkeypatch):
    child = _pair(app, parent)
    entered, release = threading.Event(), threading.Event()

    def slow(*args):
        entered.set()
        assert release.wait(10)
        return "Zinvrel returned."

    monkeypatch.setattr(app.state.suggester.providers["claude"], "generate", slow)
    with authed(parent, child, ["session.state"]) as socket, ThreadPoolExecutor(1) as pool:
        end = pool.submit(parent.post, f"/api/sessions/{session[1]}/end")
        try:
            assert entered.wait(5)
            assert_closed(socket, 1008)
        finally:
            release.set()
        end.result(5).raise_for_status()


def test_c18_a_failing_session_ended_hook_does_not_fail_the_append(
    paths: DataPaths, fake_clock: Callable[[], str], caplog: pytest.LogCaptureFixture
) -> None:
    from dnd.storage.campaigns import create_campaign
    from dnd.storage.sessions import SessionOptions

    calls: list[tuple[str, str]] = []

    def broken(cid: str, sid: str) -> None:
        calls.append((cid, sid))
        raise RuntimeError("boom")

    async def run() -> None:
        engine = Engine(paths, clock=fake_clock, pubsub=PubSub())
        engine.add_session_ended_hook(broken)
        cid = create_campaign(paths, "Adventure 1", fake_clock())["id"]
        record = await engine.create_session(
            cid, "Session 1", SessionOptions(whisper=False, players=1, view_mode="party")
        )
        event = await engine.append(cid, record["id"], "session_ended", {})
        assert event.type == "session_ended"
        assert calls == [(cid, record["id"])]

    asyncio.run(run())
    assert "session-ended hook failed" in caplog.text


# --- C21: a socket never outlives its token ------------------------------------------------------

TICK = HeartbeatConfig(ping_interval_sec=0.2, ping_timeout_sec=60.0, auth_timeout_sec=1.0)
# One heartbeat interval plus scheduling slack (the check itself runs in a worker thread).
WITHIN_ONE_TICK_S = TICK.ping_interval_sec + 1.0


def _revoke(app: FastAPI, token: str) -> None:
    conn = connect(app.state.db_path)
    try:
        assert revoke(conn, hash_token(token))
    finally:
        conn.close()


def test_c21_a_parent_socket_whose_token_expires_is_closed_within_one_tick(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    app.state.ws_heartbeat = TICK
    with authed(parent, _token(app, now), ["session.state"]) as ws:
        now.advance(seconds=DEFAULT_TOKEN_TTL.total_seconds())
        started = time.monotonic()
        assert_closed(ws, CLOSE_POLICY)
        assert time.monotonic() - started < WITHIN_ONE_TICK_S
    wait_for_subscribers(app, 0)


def test_c21_an_expired_token_gets_no_further_delivery(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    # Ticks far apart, so only the delivery-time check can stop this envelope.
    app.state.ws_heartbeat = replace(TICK, ping_interval_sec=30.0)
    with authed(parent, _token(app, now), ["session.state"]) as ws:
        now.advance(seconds=DEFAULT_TOKEN_TTL.total_seconds())
        append_event(parent, *session, "scene_set", {"title": "Cave", "detail": ""})
        assert_closed(ws, CLOSE_POLICY)  # the close, not the signal
    wait_for_subscribers(app, 0)


def test_c21_a_revoked_parent_token_is_closed_within_one_tick(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    app.state.ws_heartbeat = TICK
    token = _token(app, now)
    with authed(parent, token, ["session.state"]) as ws:
        _revoke(app, token)
        started = time.monotonic()
        assert_closed(ws, CLOSE_POLICY)
        assert time.monotonic() - started < WITHIN_ONE_TICK_S
    wait_for_subscribers(app, 0)


def test_c21_a_revoked_or_expiring_child_token_is_closed_within_one_tick(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    app.state.ws_heartbeat = TICK
    revoked = _pair(app, parent, "p1")
    expiring = _pair(app, parent, "p2")
    with authed(parent, revoked, ["session.state"]) as ws:
        _revoke(app, revoked)
        assert_closed(ws, CLOSE_POLICY)
    with authed(parent, expiring, ["session.state"]) as ws:
        now.advance(seconds=DEFAULT_TOKEN_TTL.total_seconds())
        assert_closed(ws, CLOSE_POLICY)
    wait_for_subscribers(app, 0)


def test_c21_the_tick_rechecks_the_child_session_like_http(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    # A child token whose session stops being the open one while the token itself stays valid in
    # the database: the hub's cut-off and the session-ended hook (which revokes the token) are
    # both bypassed, so only the tick's child-session check can close the socket.
    app.state.ws_heartbeat = TICK
    child = _pair(app, parent)
    hub = app.state.pubsub
    engine = app.state.engine
    with authed(parent, child, ["session.state"]) as ws:
        assert parent.portal is not None
        parent.portal.call(lambda: setattr(hub, "revoke_session", lambda key: 0))
        parent.portal.call(lambda: setattr(engine, "revoke_session_tokens", None))
        event = append_event(parent, *session, "session_ended")
        # With the hub's cut-off bypassed the last signal still arrives; then the tick closes it.
        assert ws.receive_json()["payload"] == {"version": event.seq}
        assert_closed(ws, CLOSE_POLICY)
    wait_for_subscribers(app, 0)
    # The token was never revoked: the child-session half of the check closed the socket.
    assert server_module._validate(app.state.db_path, child, now) is not None


def test_c21_anchor_a_valid_token_stays_open_across_ticks(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    app.state.ws_heartbeat = replace(TICK, ping_interval_sec=0.05)
    with authed(parent, _token(app, now), ["session.state"]) as ws:
        now.advance(seconds=DEFAULT_TOKEN_TTL.total_seconds() - 60)
        deadline = time.monotonic() + 0.6
        while time.monotonic() < deadline:
            message = ws.receive_json()
            assert message["type"] == "ping"
            ws.send_json({"type": "pong"})
        event = append_event(parent, *session, "scene_set", {"title": "Cave", "detail": ""})
        while (message := ws.receive_json()).get("type") == "ping":
            pass
        assert message["payload"] == {"version": event.seq}
        assert _subscribers(app) == 1


def test_c18_a_revoked_subscriber_gets_no_further_delivery() -> None:
    async def run() -> None:
        hub = PubSub()
        key = ("adventure-1", "session-001")
        child = hub.subscribe([Topic.session_state], session=key)
        parent = hub.subscribe([Topic.session_state])
        assert hub.revoke_session(key) == 1
        assert hub.revoke_session(key) == 0
        hub.publish(build_envelope(Topic.session_state, {"version": 1}), session=key)
        assert child.revoked
        assert child.qsize() == 0
        assert parent.qsize() == 1

    asyncio.run(run())


# --- C29: publishing from another thread ----------------------------------------------------------


def test_c29_publish_threadsafe_from_a_real_thread_reaches_a_subscriber() -> None:
    async def run() -> None:
        hub = PubSub()
        hub.bind_loop(asyncio.get_running_loop())
        sub = hub.subscribe([Topic.notices])
        results: list[bool] = []
        envelope = build_envelope(Topic.notices, dict(notice_payload("info", "mic", "hello")))
        worker = threading.Thread(target=lambda: results.append(hub.publish_threadsafe(envelope)))
        worker.start()
        received = await asyncio.wait_for(sub.get(), timeout=5)
        worker.join(timeout=5)
        assert results == [True]
        assert received.payload["message"] == "hello"

    asyncio.run(run())


def test_c29_publish_threadsafe_without_a_running_loop_drops_and_says_so(
    caplog: pytest.LogCaptureFixture,
) -> None:
    hub = PubSub()
    envelope = build_envelope(Topic.notices, dict(notice_payload("info", "mic", "x")))
    assert hub.publish_threadsafe(envelope) is False
    loop = asyncio.new_event_loop()
    loop.close()
    hub.bind_loop(loop)
    assert hub.publish_threadsafe(envelope) is False
    assert "message dropped" in caplog.text


def test_c29_the_app_binds_its_loop_so_a_worker_thread_reaches_a_socket(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    hub = app.state.pubsub
    envelope = build_envelope(Topic.notices, dict(notice_payload("warn", "image", "slow")))
    with authed(parent, _token(app, now), ["notices"]) as ws:
        worker = threading.Thread(target=hub.publish_threadsafe, args=(envelope,))
        worker.start()
        worker.join(timeout=5)
        message = ws.receive_json()
        assert (message["topic"], message["payload"]["message"]) == ("notices", "slow")


# --- C30: connection caps -------------------------------------------------------------------------


def test_c30_the_app_uses_the_configured_caps(app: FastAPI) -> None:
    limits = app.state.ws_limits
    assert (
        limits.max_unauthenticated,
        limits.max_total,
        limits.max_unauthenticated_per_peer,
        limits.loopback_reserved_unauthenticated,
        limits.loopback_reserved_total,
    ) == (
        WS_MAX_UNAUTHENTICATED,
        WS_MAX_CONNECTIONS,
        WS_MAX_UNAUTHENTICATED_PER_PEER,
        WS_LOOPBACK_RESERVED_UNAUTHENTICATED,
        WS_LOOPBACK_RESERVED_CONNECTIONS,
    )
    assert (WS_MAX_UNAUTHENTICATED, WS_MAX_CONNECTIONS) == (16, 64)
    assert (WS_MAX_UNAUTHENTICATED_PER_PEER, WS_LOOPBACK_RESERVED_UNAUTHENTICATED) == (4, 4)
    assert WS_LOOPBACK_RESERVED_CONNECTIONS == 8


def test_c30_unauthenticated_sockets_are_capped(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    app.state.ws_heartbeat = replace(FAST, auth_timeout_sec=10.0)
    limits = ConnectionLimits(max_unauthenticated=2, max_total=10)
    app.state.ws_limits = limits
    with ExitStack() as stack:
        first = stack.enter_context(_connect(parent))
        stack.enter_context(_connect(parent))
        assert (limits.unauthenticated, limits.total) == (2, 2)
        assert refused_on_handshake(parent) == CLOSE_TRY_AGAIN
        # A valid token is refused too while the unauthenticated cap is full.
        assert refused_on_handshake(parent) == CLOSE_TRY_AGAIN
        assert (limits.unauthenticated, limits.total) == (2, 2)
        # One of them authenticates: room for one more.
        first.send_json({"type": "auth", "token": _token(app, now)})
        assert first.receive_json()["type"] == "ready"
        wait_until(lambda: limits.unauthenticated == 1, "auth did not free a slot")
        stack.enter_context(_connect(parent))
        assert refused_on_handshake(parent) == CLOSE_TRY_AGAIN
    wait_until(lambda: (limits.unauthenticated, limits.total) == (0, 0), "slots leaked")


def test_c30_total_sockets_are_capped(app: FastAPI, parent: TestClient, now: FakeNow) -> None:
    limits = ConnectionLimits(max_unauthenticated=10, max_total=3)
    app.state.ws_limits = limits
    token = _token(app, now)
    with ExitStack() as stack:
        for _ in range(3):
            stack.enter_context(authed(parent, token))
        assert (limits.unauthenticated, limits.total) == (0, 3)
        assert refused_on_handshake(parent) == CLOSE_TRY_AGAIN
        stack.close()
        wait_until(lambda: limits.total == 0, "closed sockets were not released")
        with authed(parent, token) as ws:
            assert_nothing_pending(ws)
    # Refused, timed-out and badly authenticated sockets release their slots as well.
    app.state.ws_heartbeat = replace(FAST, auth_timeout_sec=0.2)
    with _connect(parent) as ws:
        assert_closed(ws, CLOSE_POLICY)
    with _connect(parent) as ws:
        ws.send_json({"type": "auth", "token": "A" * 43})
        assert_closed(ws, CLOSE_POLICY)
    wait_until(lambda: (limits.unauthenticated, limits.total) == (0, 0), "slots leaked")


# --- C31: no one peer can exhaust the caps --------------------------------------------------------


def _peer_client(app: FastAPI, parent: TestClient, host: str) -> TestClient:
    """A client at network address ``host`` whose sockets run on the parent client's event loop
    (the one loop the server runs on), without starting the app a second time."""
    client = local_client(app, client=(host, 50000))
    client.portal = parent.portal
    return client


def _fill(stack: ExitStack, client: TestClient) -> int:
    """Open unauthenticated sockets from ``client`` until one is refused; how many opened."""
    opened = 0
    while True:
        try:
            stack.enter_context(_connect(client))
        except WebSocketDisconnect as refused:
            assert refused.code == CLOSE_TRY_AGAIN
            return opened
        opened += 1
        assert opened <= WS_MAX_CONNECTIONS, "never refused"


def test_c31_lan_peers_filling_every_share_cannot_lock_out_the_loopback_parent(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    app.state.ws_heartbeat = replace(FAST, auth_timeout_sec=10.0)
    limits = app.state.ws_limits
    token = _token(app, now)
    remote_share = WS_MAX_UNAUTHENTICATED - WS_LOOPBACK_RESERVED_UNAUTHENTICATED
    with ExitStack() as stack:
        # One device opening as many sockets as it can gets its per-peer share and no more,
        # including when it rotates its IPv6 address inside its /64.
        assert _fill(stack, _peer_client(app, parent, "192.168.1.40")) == (
            WS_MAX_UNAUTHENTICATED_PER_PEER
        )
        v6 = [_peer_client(app, parent, f"fd00:1:2:3::{n}") for n in range(1, 6)]
        assert sum(_fill(stack, device) for device in v6) == WS_MAX_UNAUTHENTICATED_PER_PEER
        # Further devices fill the whole non-loopback share; the next device is refused.
        n = 50
        while limits.unauthenticated < remote_share:
            assert _fill(stack, _peer_client(app, parent, f"192.168.1.{n}")) > 0
            n += 1
        assert limits.unauthenticated == remote_share
        assert refused_on_handshake(_peer_client(app, parent, "192.168.1.99")) == CLOSE_TRY_AGAIN
        # The parent on the host computer still connects and authenticates.
        with authed(parent, token, ["session.state"]) as ws:
            assert_nothing_pending(ws)
        # Loopback may use the reserve plus any free slot, up to the global cap itself.
        assert _fill(stack, parent) == WS_LOOPBACK_RESERVED_UNAUTHENTICATED
        assert limits.unauthenticated == WS_MAX_UNAUTHENTICATED
    wait_until(lambda: (limits.unauthenticated, limits.total) == (0, 0), "slots leaked")
    assert (limits.remote_unauthenticated, limits.remote_total) == (0, 0)
    assert limits.unauthenticated_by_peer == {}


def test_c31_a_second_lan_peer_connects_while_the_first_holds_its_maximum(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    app.state.ws_heartbeat = replace(FAST, auth_timeout_sec=10.0)
    first = _peer_client(app, parent, "192.168.1.40")
    second = _peer_client(app, parent, "192.168.1.41")
    with ExitStack() as stack:
        assert _fill(stack, first) == WS_MAX_UNAUTHENTICATED_PER_PEER
        assert refused_on_handshake(first) == CLOSE_TRY_AGAIN
        with authed(second, _token(app, now)) as ws:
            assert_nothing_pending(ws)


def test_c31_lan_peers_cannot_fill_the_loopback_share_of_the_total_cap(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    limits = ConnectionLimits(
        max_unauthenticated=6,
        max_total=6,
        max_unauthenticated_per_peer=2,
        loopback_reserved_unauthenticated=2,
        loopback_reserved_total=2,
    )
    app.state.ws_limits = limits
    with ExitStack() as stack:
        # A token per socket: one token alone may hold only WS_MAX_CONNECTIONS_PER_TOKEN.
        for host in ("192.168.1.40", "192.168.1.40", "192.168.1.41", "192.168.1.42"):
            stack.enter_context(authed(_peer_client(app, parent, host), _token(app, now)))
        assert (limits.remote_total, limits.total) == (4, 4)
        assert refused_on_handshake(_peer_client(app, parent, "192.168.1.43")) == CLOSE_TRY_AGAIN
        stack.enter_context(authed(parent, _token(app, now)))
        stack.enter_context(authed(parent, _token(app, now)))
        assert refused_on_handshake(parent) == CLOSE_TRY_AGAIN
    wait_until(lambda: (limits.total, limits.remote_total) == (0, 0), "slots leaked")


def test_c31_the_per_peer_count_is_released_on_close_on_the_deadline_and_on_abort(
    app: FastAPI, parent: TestClient
) -> None:
    app.state.ws_heartbeat = replace(FAST, auth_timeout_sec=10.0)
    limits = app.state.ws_limits
    host = "192.168.1.40"
    device = _peer_client(app, parent, host)
    with ExitStack() as stack:
        # Close: one of the device's sockets closes, and the device may open one more.
        with _connect(device):
            assert _fill(stack, device) == WS_MAX_UNAUTHENTICATED_PER_PEER - 1
        wait_until(
            lambda: limits.unauthenticated_by_peer.get(host) == WS_MAX_UNAUTHENTICATED_PER_PEER - 1,
            "close did not release",
        )
        assert _fill(stack, device) == 1
    wait_until(lambda: host not in limits.unauthenticated_by_peer, "close did not release")
    # Deadline: silent sockets are closed by the server and release their count.
    app.state.ws_heartbeat = replace(FAST, auth_timeout_sec=0.2)
    with ExitStack() as stack:
        sockets = [stack.enter_context(_connect(device)) for _ in range(2)]
        for ws in sockets:
            assert_closed(ws, CLOSE_POLICY)
        wait_until(lambda: host not in limits.unauthenticated_by_peer, "deadline did not release")
    # Abort: the connection drops with no close handshake.
    app.state.ws_heartbeat = replace(FAST, auth_timeout_sec=10.0)
    for _ in range(WS_MAX_UNAUTHENTICATED_PER_PEER + 1):
        _drive_raw(parent, (host, 50000), [{"type": "websocket.disconnect", "code": 1006}])
    assert host not in limits.unauthenticated_by_peer
    assert (limits.unauthenticated, limits.total) == (0, 0)


# --- C32: a peer that drops before auth ends quietly ----------------------------------------------


def _drive_raw(
    parent: TestClient,
    peer: tuple[str, int],
    messages: list[dict[str, Any]],
    *,
    origin: str = SERVER_ORIGIN,
    fail_accept: bool = False,
) -> list[dict[str, Any]]:
    """Run one ``/ws`` connection through the ASGI app on its own loop, as a server would.

    The client sends ``messages`` after connecting and then is gone: every later receive is a
    1006 disconnect, and every send after the accept raises ``OSError`` (as uvicorn's send does
    once the peer has dropped). Returns the messages the app managed to send.
    """
    app = parent.app
    scope: dict[str, Any] = {
        "type": "websocket",
        "asgi": {"version": "3.0"},
        "scheme": "ws",
        "path": "/ws",
        "raw_path": b"/ws",
        "root_path": "",
        "query_string": b"",
        "headers": [(b"host", SERVER_HOST.encode()), (b"origin", origin.encode())],
        "client": peer,
        "server": ("127.0.0.1", 8420),
        "subprotocols": [],
        "state": {},
        "extensions": {},
    }
    inbox = [{"type": "websocket.connect"}, *messages]
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        if inbox:
            return inbox.pop(0)
        return {"type": "websocket.disconnect", "code": 1006}

    async def send(message: dict[str, Any]) -> None:
        accepted = any(m["type"] == "websocket.accept" for m in sent)
        if accepted or (fail_accept and message["type"] == "websocket.accept"):
            raise OSError("the peer is gone")
        if message["type"] == "websocket.close":
            raise OSError("the peer is gone")
        sent.append(message)

    async def run() -> None:
        await app(scope, receive, send)  # type: ignore[arg-type]

    assert parent.portal is not None
    parent.portal.call(run)
    return sent


@pytest.mark.parametrize(
    ("messages", "origin", "fail_accept"),
    [
        ([{"type": "websocket.disconnect", "code": 1006}], SERVER_ORIGIN, False),
        (
            [{"type": "websocket.receive", "text": "x" * (MAX_MESSAGE_CHARS + 1)}],
            SERVER_ORIGIN,
            False,
        ),
        (
            [{"type": "websocket.receive", "text": '{"type": "auth", "token": "AAAA"}'}],
            SERVER_ORIGIN,
            False,
        ),
        ([{"type": "websocket.receive", "text": "not json"}], SERVER_ORIGIN, False),
        ([], "http://evil.example", False),
        ([], SERVER_ORIGIN, True),
    ],
    ids=["drop-before-auth", "oversized", "bad-token", "not-auth", "origin-refused", "accept"],
)
def test_c32_a_peer_that_drops_before_auth_ends_quietly_and_releases_its_slot(
    app: FastAPI,
    parent: TestClient,
    caplog: pytest.LogCaptureFixture,
    messages: list[dict[str, Any]],
    origin: str,
    fail_accept: bool,
) -> None:
    limits = app.state.ws_limits
    host = "192.168.1.40"
    caplog.set_level("ERROR")
    for _ in range(WS_MAX_UNAUTHENTICATED_PER_PEER + 1):
        _drive_raw(parent, (host, 50000), messages, origin=origin, fail_accept=fail_accept)
    assert [r for r in caplog.records if r.levelname in ("ERROR", "CRITICAL")] == []
    assert (limits.unauthenticated, limits.total) == (0, 0)
    assert limits.unauthenticated_by_peer == {}


def test_c32_a_refusal_over_the_cap_to_a_dropped_peer_ends_quietly(
    app: FastAPI, parent: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    app.state.ws_limits = ConnectionLimits(max_unauthenticated=0)
    caplog.set_level("ERROR")
    _drive_raw(parent, ("192.168.1.40", 50000), [])
    assert [r for r in caplog.records if r.levelname in ("ERROR", "CRITICAL")] == []


# --- Step 4 C15: signed-in sockets per token ------------------------------------------------------


def test_s4_c15_the_app_caps_signed_in_sockets_per_token_at_four(app: FastAPI) -> None:
    assert WS_MAX_CONNECTIONS_PER_TOKEN == 4
    assert app.state.ws_limits.max_per_token == WS_MAX_CONNECTIONS_PER_TOKEN
    # One token can never fill the total cap.
    assert WS_MAX_CONNECTIONS_PER_TOKEN < WS_MAX_CONNECTIONS - WS_LOOPBACK_RESERVED_CONNECTIONS


@pytest.mark.parametrize("scope", ["parent", "child"])
def test_s4_c15_a_fifth_socket_with_one_token_is_refused_and_close_releases_the_count(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow, scope: str
) -> None:
    limits = app.state.ws_limits
    token = _token(app, now) if scope == "parent" else _pair(app, parent)
    key = hash_token(token)
    origin = SERVER_ORIGIN if scope == "parent" else LAN_ORIGIN
    with ExitStack() as stack:
        for _ in range(WS_MAX_CONNECTIONS_PER_TOKEN - 1):
            stack.enter_context(authed(parent, token, origin=origin))
        with authed(parent, token, ["session.state"], origin=origin) as fourth:
            assert limits.by_token == {key: WS_MAX_CONNECTIONS_PER_TOKEN}
            with _connect(parent, origin=origin) as fifth:
                fifth.send_json({"type": "auth", "token": token})
                assert_closed(fifth, CLOSE_TRY_AGAIN)
            assert limits.by_token == {key: WS_MAX_CONNECTIONS_PER_TOKEN}
            # The refused socket left no count behind, and the open ones still work.
            wait_until(lambda: limits.unauthenticated == 0, "the refused socket leaked")
            event = append_event(parent, *session, "scene_set", {"title": "Cave", "detail": ""})
            assert fourth.receive_json()["payload"] == {"version": event.seq}
            # Another token is not affected.
            with authed(parent, _token(app, now)) as other:
                assert_nothing_pending(other)
        wait_until(
            lambda: limits.by_token.get(key) == WS_MAX_CONNECTIONS_PER_TOKEN - 1,
            "close did not release the token's count",
        )
        # Room for one again.
        with authed(parent, token, origin=origin) as again:
            assert_nothing_pending(again)
    wait_until(lambda: (limits.by_token, limits.total) == ({}, 0), "token counts leaked")


def test_s4_c15_a_socket_refused_by_the_token_cap_releases_every_count(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    limits = ConnectionLimits(max_per_token=1)
    app.state.ws_limits = limits
    token = _token(app, now)
    with authed(parent, token):
        for _ in range(3):
            with _connect(parent) as ws:
                ws.send_json({"type": "auth", "token": token})
                assert_closed(ws, CLOSE_TRY_AGAIN)
        wait_until(lambda: (limits.total, limits.unauthenticated) == (1, 0), "refusals leaked")
    wait_until(lambda: (limits.by_token, limits.total) == ({}, 0), "token counts leaked")


# --- Step 4 C16: a peer that drops right after auth; the frame limit ------------------------------


@pytest.mark.parametrize("scope", ["parent", "child"])
def test_s4_c16_a_peer_that_drops_after_auth_ends_quietly_and_releases_everything(
    app: FastAPI,
    parent: TestClient,
    session: tuple[str, str],
    now: FakeNow,
    caplog: pytest.LogCaptureFixture,
    scope: str,
) -> None:
    # The auth message is valid; the peer is gone before the ``ready`` reply can be sent, so
    # Starlette raises WebSocketDisconnect from that send: the post-auth disconnect handler.
    limits = app.state.ws_limits
    token = _token(app, now) if scope == "parent" else _pair(app, parent)
    caplog.set_level("ERROR")
    auth = {"type": "websocket.receive", "text": json.dumps({"type": "auth", "token": token})}
    for _ in range(WS_MAX_CONNECTIONS_PER_TOKEN + 1):
        sent = _drive_raw(parent, ("192.168.1.40", 50000), [auth])
        assert [m["type"] for m in sent] == ["websocket.accept"]
    assert [r for r in caplog.records if r.levelname in ("ERROR", "CRITICAL")] == []
    assert (limits.unauthenticated, limits.total, limits.by_token) == (0, 0, {})
    assert _subscribers(app) == 0


def test_s4_c16_the_frame_limit_holds_any_message_within_the_character_cap() -> None:
    worst = "\U0001f600" * MAX_MESSAGE_CHARS  # 4 UTF-8 bytes per character
    assert len(worst) == MAX_MESSAGE_CHARS
    assert len(worst.encode("utf-8")) <= WS_MAX_SIZE_BYTES
    assert WS_MAX_SIZE_BYTES >= 4 * MAX_MESSAGE_CHARS
