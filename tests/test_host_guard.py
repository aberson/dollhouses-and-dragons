"""The Host-header allow-list runs before every route (C25: DNS-rebinding defense).

C31: the Vite dev proxy's Host passes; C32: a wildcard bind without ``DND_LAN_IP`` warns.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any

import pytest
from fastapi import WebSocket
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from dnd.api.host_guard import HostAllowListMiddleware, allowed_hosts, lan_access_warning
from dnd.app import create_app
from dnd.config import Settings, load_settings
from dnd.core.pin import set_pin_hash
from dnd.db import connect, db_path, init_db
from helpers import local_client, make_app

PIN = "97531864"
LOOPBACK = ("127.0.0.1", 50000)


def _err(response: Any) -> tuple[int, str]:
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    return response.status_code, body["error"]["code"]


@pytest.fixture
def host_client(settings: Settings, fake_clock: Callable[[], str]) -> Iterator[TestClient]:
    with local_client(make_app(settings, fake_clock), client=LOOPBACK) as test_client:
        yield test_client


def test_c25_rebinding_probe_cannot_set_the_pin(host_client: TestClient) -> None:
    # The reviewers' probe: a loopback peer, but the browser addressed the attacker's name.
    response = host_client.post(
        "/api/auth/pin/setup", json={"pin": PIN}, headers={"Host": "evil.example"}
    )
    assert _err(response) == (400, "host_not_allowed")
    assert host_client.get("/api/auth/status").json() == {"pin_set": False}


# One row per class of Host value: (Host header, DND_LAN_IP or None, allowed?). The app runs on
# the default ports: server 8420, Vite dev server 4420.
LAN = "192.168.1.20"
HOST_TABLE = [
    # allowed forms: loopback names with the server port, any case
    ("127.0.0.1:8420", None, True),
    ("localhost:8420", None, True),
    ("[::1]:8420", None, True),
    ("LOCALHOST:8420", None, True),
    # C31: loopback names with the dev port (the Vite proxy forwards the browser's Host)
    ("127.0.0.1:4420", None, True),
    ("localhost:4420", None, True),
    ("[::1]:4420", None, True),
    # the dev port with any other name, even the configured LAN address
    (f"{LAN}:4420", LAN, False),
    ("evil.example:4420", None, False),
    ("0.0.0.0:4420", None, False),
    # LAN address: only when configured, and only that one
    (f"{LAN}:8420", LAN, True),
    (f"{LAN}:8420", None, False),
    ("192.168.1.21:8420", LAN, False),
    # wrong port; no port (8420 is not the scheme default)
    ("127.0.0.1:9999", None, False),
    ("localhost", None, False),
    # another name, a lookalike, a trailing dot, userinfo, a wildcard address
    ("evil.example", None, False),
    ("evil.example:8420", None, False),
    ("localhost.evil.example:8420", None, False),
    ("localhost.:8420", None, False),
    ("user@127.0.0.1:8420", None, False),
    ("0.0.0.0:8420", None, False),
    # TestClient's default name and an empty value
    ("testserver", None, False),
    ("", None, False),
]


@pytest.mark.parametrize(("host", "lan_ip", "allowed"), HOST_TABLE)
def test_c25_c31_host_table(
    settings: Settings, fake_clock: Callable[[], str], host: str, lan_ip: str | None, allowed: bool
) -> None:
    app = make_app(replace(settings, lan_ip=lan_ip), fake_clock)
    with local_client(app, client=LOOPBACK) as test_client:
        api = test_client.get("/api/auth/status", headers={"Host": host})
        page = test_client.get("/parent", headers={"Host": host})
    if allowed:
        assert api.status_code == 200
        assert _err(page) == (404, "frontend_not_built")  # the page route itself answered
    else:
        # 400 rather than the route's own answer (200, 404): the check runs before any route.
        assert _err(api) == (400, "host_not_allowed")
        assert _err(page) == (400, "host_not_allowed")


def test_c31_dev_proxy_host_reaches_pin_setup(host_client: TestClient) -> None:
    # The documented dev flow: the browser on 127.0.0.1:4420, Vite proxying /api to 8420.
    response = host_client.post(
        "/api/auth/pin/setup", json={"pin": PIN}, headers={"Host": "127.0.0.1:4420"}
    )
    assert response.status_code == 200
    assert host_client.get("/api/auth/status").json() == {"pin_set": True}


def test_c25_c31_allowed_set() -> None:
    loopback = {"localhost:8420", "127.0.0.1:8420", "[::1]:8420"}
    dev = {"localhost:4420", "127.0.0.1:4420", "[::1]:4420"}
    assert allowed_hosts(8420, lan_ip=None, bind_host="127.0.0.1") == loopback
    # A specific bind address and the LAN address are IP literals, which DNS cannot rebind;
    # neither is ever paired with the dev port.
    assert allowed_hosts(8420, lan_ip="fd00::5", bind_host="192.168.1.5", dev_port=4420) == (
        loopback | dev | {"[fd00::5]:8420", "192.168.1.5:8420"}
    )
    # A wildcard or unknown bind adds nothing.
    for bind_host in ("0.0.0.0", "::", None, "my-computer"):
        assert allowed_hosts(8420, lan_ip=None, bind_host=bind_host, dev_port=4420) == (
            loopback | dev
        )
    # Without a port only when that port is the scheme default.
    assert "localhost" in allowed_hosts(80, lan_ip=None, bind_host=None)
    assert "localhost" in allowed_hosts(8420, lan_ip=None, bind_host=None, dev_port=80)
    assert "localhost" not in allowed_hosts(8080, lan_ip=None, bind_host=None, dev_port=4420)


def test_c31_dev_port_comes_from_settings(
    settings: Settings, fake_clock: Callable[[], str]
) -> None:
    app = make_app(replace(settings, dev_port=5555), fake_clock)
    with local_client(app) as test_client:
        assert test_client.get("/api/auth/status", headers={"Host": "localhost:5555"}).is_success
        refused = test_client.get("/api/auth/status", headers={"Host": "localhost:4420"})
        assert _err(refused) == (400, "host_not_allowed")


# --- C32: a wildcard bind without DND_LAN_IP says why LAN devices are refused -------------------


def _set_pin(settings: Settings) -> None:
    path = db_path(settings.data_dir)
    init_db(path)
    conn = connect(path)
    try:
        set_pin_hash(conn, PIN)
    finally:
        conn.close()


def _startup_warnings(
    settings: Settings, bind_host: str, caplog: pytest.LogCaptureFixture
) -> list[str]:
    app = create_app(settings, bind_host=bind_host)
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="dnd.app"), local_client(app):
        pass
    return [r.getMessage() for r in caplog.records if "DND_LAN_IP" in r.getMessage()]


@pytest.mark.parametrize("bind_host", ["0.0.0.0", "::"])
def test_c32_wildcard_bind_without_lan_address_warns_at_startup(
    settings: Settings, bind_host: str, caplog: pytest.LogCaptureFixture
) -> None:
    _set_pin(settings)
    warnings = _startup_warnings(replace(settings, host=bind_host), bind_host, caplog)
    assert len(warnings) == 1
    assert "host_not_allowed" in warnings[0]
    assert bind_host in warnings[0]


@pytest.mark.parametrize(
    ("bind_host", "lan_ip"),
    [("0.0.0.0", LAN), ("::", "fd00::5"), ("127.0.0.1", None), ("192.168.1.5", None)],
)
def test_c32_no_warning_when_lan_devices_are_allowed_or_none_can_connect(
    settings: Settings, bind_host: str, lan_ip: str | None, caplog: pytest.LogCaptureFixture
) -> None:
    _set_pin(settings)
    settings = replace(settings, host=bind_host, lan_ip=lan_ip)
    assert _startup_warnings(settings, bind_host, caplog) == []


def test_c32_warning_rule() -> None:
    assert lan_access_warning("0.0.0.0", None) is not None
    assert lan_access_warning("my-computer", None) is not None  # a hostname bind adds no name
    for bind_host, lan_ip in [("0.0.0.0", LAN), ("localhost", None), ("::1", None), (None, None)]:
        assert lan_access_warning(bind_host, lan_ip) is None


async def _ok_app(scope: Any, receive: Any, send: Any) -> None:
    await send({"type": "http.response.start", "status": 204, "headers": []})
    await send({"type": "http.response.body", "body": b""})


async def _call(headers: list[tuple[bytes, bytes]]) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    guard = HostAllowListMiddleware(_ok_app, allowed=frozenset({"127.0.0.1:8420"}))
    scope = {"type": "http", "method": "GET", "path": "/", "headers": headers}
    await guard(scope, receive, send)
    return sent


@pytest.mark.parametrize(
    "headers",
    [
        [],  # no Host at all (HTTP/1.0)
        [(b"host", b"127.0.0.1:8420"), (b"host", b"evil.example")],  # repeated
        [(b"host", "127.0.0.1:8420\u00e9".encode())],  # not ASCII
    ],
)
def test_c25_missing_repeated_or_odd_host_is_refused(headers: list[tuple[bytes, bytes]]) -> None:
    import anyio

    sent = anyio.run(_call, headers)
    assert sent[0]["status"] == 400
    assert b"host_not_allowed" in sent[1]["body"]


def test_c25_good_host_reaches_the_app() -> None:
    import anyio

    sent = anyio.run(_call, [(b"host", b"127.0.0.1:8420")])
    assert sent[0]["status"] == 204


def test_c25_websocket_handshake_from_another_host_is_closed(
    settings: Settings, fake_clock: Callable[[], str]
) -> None:
    app = make_app(settings, fake_clock)

    @app.websocket("/ws-probe")
    async def probe(websocket: WebSocket) -> None:
        await websocket.accept()
        await websocket.send_text("hello")
        await websocket.close()

    with local_client(app) as test_client:
        # TestClient always dials ws://testserver (refused), so the good case names the host.
        good = {"Host": "127.0.0.1:8420"}
        with test_client.websocket_connect("/ws-probe", headers=good) as ws:
            assert ws.receive_text() == "hello"
        with (
            pytest.raises(WebSocketDisconnect) as info,
            test_client.websocket_connect("/ws-probe", headers={"Host": "evil.example"}),
        ):
            pass
        assert info.value.code == 1008


@pytest.mark.parametrize("raw", ["not-an-ip", "my-computer", "0.0.0.0", "::"])
def test_c25_lan_address_setting_must_be_a_specific_ip(
    raw: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DND_LAN_IP", raw)
    with pytest.raises(ValueError, match="DND_LAN_IP"):
        load_settings()


def test_c25_lan_address_setting_is_normalized(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DND_LAN_IP", " 192.168.1.20 ")
    assert load_settings().lan_ip == "192.168.1.20"
